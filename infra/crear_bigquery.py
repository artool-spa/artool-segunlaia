"""Crea el dataset de BigQuery y sus tablas a partir de infra/esquemas/.

Idempotente: lo que ya existe no se recrea (recrear borraría filas). Si una
tabla existe con otro esquema, lo informa y no la toca.

    python3 infra/crear_bigquery.py --proyecto mi-proyecto --dataset segunlaia
    python3 infra/crear_bigquery.py --proyecto mi-proyecto --dataset segunlaia --ejecutar

Sin --ejecutar solo informa qué falta. Usa las credenciales por omisión de la
máquina (`gcloud auth application-default login`).

Cada archivo de infra/esquemas/ es la definición de una tabla tal como la
devuelve la API de BigQuery (esquema con descripciones, partición, cluster).
Las vistas no van acá: las crean los scripts del pipeline, porque se
generan desde el código y deben seguirlo.

Permisos que deja, por cuenta:
  captura:    escribe en el dataset.
  panel:      lee el dataset y edita feedback_panel.
  backoffice: lee el dataset y edita polaridad_revision, polaridad_decision
              y recomendacion_decision (las decisiones humanas del backoffice).

Por omisión las cuentas son `captura-sa`, `panel-sa` y `backoffice-sa` del
proyecto, que tienen que existir. Cada una se cambia con `--cuenta-captura`,
`--cuenta-panel` y `--cuenta-backoffice`: un nombre corto (cuenta de servicio
del proyecto), un correo completo (cuenta de servicio o persona) o `ninguna`.
`--sin-permisos` no da ninguno: sirve cuando todo se corre con la credencial
de quien administra el proyecto.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ESQUEMAS = Path(__file__).resolve().parent / "esquemas"

#: Por cuenta: nombre por omisión, acceso al dataset y tablas que edita.
CUENTAS = {
    "captura": ("captura-sa", "WRITER", ()),
    "panel": ("panel-sa", "READER", ("feedback_panel",)),
    "backoffice": ("backoffice-sa", "READER", (
        "polaridad_revision", "polaridad_decision", "recomendacion_decision")),
}
NINGUNA = "ninguna"


def _sa(nombre: str, proyecto: str) -> str:
    return f"{nombre}@{proyecto}.iam.gserviceaccount.com"


def correo_de(valor: str, proyecto: str) -> str | None:
    """Nombre corto → cuenta de servicio del proyecto; correo → tal cual;
    `ninguna` → `None`."""
    valor = valor.strip()
    if valor.lower() == NINGUNA:
        return None
    return valor if "@" in valor else _sa(valor, proyecto)


def miembro_iam(correo: str) -> str:
    tipo = ("serviceAccount" if correo.endswith(".gserviceaccount.com")
            else "user")
    return f"{tipo}:{correo}"


def permisos(cuentas: dict[str, str | None]):
    """`(acceso al dataset {correo: rol}, editores {tabla: [correo]})`."""
    acceso: dict[str, str] = {}
    editores: dict[str, list[str]] = {}
    for clave, correo in cuentas.items():
        if correo is None:
            continue
        _, rol, tablas = CUENTAS[clave]
        acceso[correo] = rol
        for t in tablas:
            editores.setdefault(t, []).append(correo)
    return acceso, editores


def _forma(campos) -> list:
    """Nombre, tipo, modo y subcampos: lo que define el esquema."""
    return [(f.name, f.field_type, f.mode, _forma(f.fields)) for f in campos]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--proyecto", required=True)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--region", default="southamerica-west1")
    ap.add_argument("--ejecutar", action="store_true", help="crea lo que falta")
    for clave, (nombre, _, _) in CUENTAS.items():
        ap.add_argument(f"--cuenta-{clave}", default=nombre,
                        help=f"nombre corto, correo o '{NINGUNA}' "
                             f"(por omisión {nombre})")
    ap.add_argument("--sin-permisos", action="store_true",
                    help="no da acceso a ninguna cuenta")
    a = ap.parse_args(argv)
    cuentas = {clave: None if a.sin_permisos else
               correo_de(getattr(a, f"cuenta_{clave}"), a.proyecto)
               for clave in CUENTAS}
    acceso, editores_de_tabla = permisos(cuentas)

    from google.api_core.exceptions import NotFound
    from google.cloud import bigquery

    cli = bigquery.Client(project=a.proyecto)
    ref_ds = f"{a.proyecto}.{a.dataset}"
    pendientes = 0

    try:
        ds = cli.get_dataset(ref_ds)
        print(f"dataset {ref_ds}: existe ({ds.location})")
        if ds.location != a.region:
            print(f"  OJO: está en {ds.location}, no en {a.region}")
    except NotFound:
        ds = None
        pendientes += 1
        print(f"dataset {ref_ds}: FALTA (se crea en {a.region})")
        if a.ejecutar:
            nuevo = bigquery.Dataset(ref_ds)
            nuevo.location = a.region
            nuevo.description = "Según la IA: respuestas crudas, menciones y scoring"
            ds = cli.create_dataset(nuevo)
            print("  creado")

    if ds is not None:
        entradas = list(ds.access_entries)
        actuales = {(e.role, e.entity_id) for e in entradas}
        faltan = [(rol, quien) for quien, rol in acceso.items()
                  if (rol, quien) not in actuales]
        for rol, quien in faltan:
            pendientes += 1
            print(f"  acceso al dataset: FALTA {rol} para {quien}")
        if faltan and a.ejecutar:
            entradas += [bigquery.AccessEntry(rol, "userByEmail", quien) for rol, quien in faltan]
            ds.access_entries = entradas
            cli.update_dataset(ds, ["access_entries"])
            print("  accesos agregados")

    for archivo in sorted(ESQUEMAS.glob("*.json")):
        foto = json.loads(archivo.read_text())
        nombre = foto["tableId"]
        ref = f"{ref_ds}.{nombre}"
        cuerpo = {k: v for k, v in foto.items() if k != "tableId"}
        cuerpo["tableReference"] = {"projectId": a.proyecto, "datasetId": a.dataset,
                                    "tableId": nombre}
        deseada = bigquery.Table.from_api_repr(cuerpo)
        try:
            viva = cli.get_table(ref)
            if _forma(viva.schema) == _forma(deseada.schema):
                print(f"tabla {nombre}: existe, esquema igual")
            else:
                print(f"tabla {nombre}: existe con OTRO esquema; no se toca")
            tabla = viva
        except NotFound:
            tabla = None
            pendientes += 1
            print(f"tabla {nombre}: FALTA ({len(deseada.schema)} columnas)")
            if a.ejecutar and ds is not None:
                tabla = cli.create_table(deseada)
                print("  creada")
        for sa in editores_de_tabla.get(nombre, []):
            miembro = miembro_iam(sa)
            if tabla is None:
                print(f"  editor {sa}: pendiente (la tabla no existe)")
                continue
            pol = cli.get_iam_policy(ref)
            ya = any(b["role"] == "roles/bigquery.dataEditor" and miembro in b["members"]
                     for b in pol.bindings)
            if ya:
                continue
            pendientes += 1
            print(f"  editor {sa}: FALTA")
            if a.ejecutar:
                pol.bindings.append({"role": "roles/bigquery.dataEditor", "members": {miembro}})
                cli.set_iam_policy(ref, pol)
                print("  agregado")

    estado = "ejecutado" if a.ejecutar else "seco: nada se escribió"
    print(f"\n{pendientes} cambio(s) pendiente(s) al empezar ({estado})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
