"""Relaja a NULLABLE los campos de `superficies[]` que pueden quedar sin
número: `dimension_marca.superficies.puntaje` y
`detalle_presencia.superficies.presencia_efectiva`. Una superficie sin
ninguna observación que cuente (todas las menciones de la marca neutrales o
pendientes) se escribe con NULL; con REQUIRED, el MERGE de
`poblar_indice` la rechaza.

    PYTHONPATH=. python -m scripts.ddl.relajar_superficies_sin_dato            # seco
    PYTHONPATH=. python -m scripts.ddl.relajar_superficies_sin_dato --ejecutar

**Seco por omisión**: lee el schema vivo, imprime qué cambia y no escribe
nada. Lo ejecuta el operador con autorización.

**No es un `ALTER TABLE`.** BigQuery no acepta `ALTER COLUMN … DROP NOT
NULL` sobre un campo anidado (`superficies.puntaje` da «Syntax error:
Unexpected "."»). El cambio va por `tables.patch` (`update_table` con el
schema): el schema vivo entero, idéntico salvo el modo y la descripción de
esos dos campos. Es relajación (REQUIRED → NULLABLE), la única que BigQuery
hace en el lugar: no reescribe ni borra filas. La vista
`dimension_marca_publica` es `SELECT *` y la toma sola. Se puede repetir:
lo que ya está NULLABLE no se toca.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import argparse
import copy
import json
import sys

from segunlaia.scoring import indice_bq as I

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"

#: tabla → (campo dentro de `superficies`, su descripción declarada)
CAMPOS = {
    I.TABLA_COMPARABLE: ("puntaje",
                         I.DESCRIPCIONES_COMPARABLE["superficies.puntaje"]),
    I.TABLA_DETALLE: ("presencia_efectiva",
                      I.DESCRIPCIONES_DETALLE["superficies.presencia_efectiva"]),
}


class ErrorRelajar(ValueError):
    pass


def relajar(schema: list[dict], campo: str, descripcion: str
            ) -> tuple[list[dict], list[str]]:
    """El schema (forma de la API) con `superficies.<campo>` en NULLABLE y su
    descripción declarada, y la lista de cambios. Todo lo demás, igual."""
    nuevo = copy.deepcopy(schema)
    sup = [f for f in nuevo if f["name"] == "superficies"]
    if len(sup) != 1 or sup[0].get("type") not in ("RECORD", "STRUCT"):
        raise ErrorRelajar("la tabla no tiene un `superficies` RECORD")
    hijos = [g for g in sup[0].get("fields", []) if g["name"] == campo]
    if len(hijos) != 1:
        raise ErrorRelajar(f"`superficies.{campo}` no existe")
    g = hijos[0]
    cambios = []
    modo = g.get("mode", "NULLABLE")
    if modo == "REQUIRED":
        g["mode"] = "NULLABLE"
        cambios.append(f"superficies.{campo}: modo REQUIRED -> NULLABLE")
    elif modo != "NULLABLE":
        raise ErrorRelajar(f"`superficies.{campo}` es {modo}: no se relaja")
    if g.get("description") != descripcion:
        g["description"] = descripcion
        cambios.append(f"superficies.{campo}: descripción -> {descripcion!r}")
    return nuevo, cambios


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ejecutar", action="store_true",
                    help="aplica el cambio (sin esto, solo imprime)")
    args = ap.parse_args(argv)
    from google.cloud import bigquery
    client = bigquery.Client(project=PROYECTO)
    print("Modo:", "EJECUTAR" if args.ejecutar else "seco (no escribe nada)")
    print(f"Vista `{I.VISTA_PUBLICA}`: SELECT * sobre "
          f"`{I.TABLA_COMPARABLE}`, sin acción.")
    pendientes = []
    for tabla, (campo, desc) in CAMPOS.items():
        ref = f"{PROYECTO}.{DATASET}.{tabla}"
        t = client.get_table(ref)
        vivo = [f.to_api_repr() for f in t.schema]
        nuevo, cambios = relajar(vivo, campo, desc)
        print(f"\n`{ref}` ({t.num_rows} filas): "
              + ("sin cambios" if not cambios else "tables.patch del schema"))
        for c in cambios:
            print("  ·", c)
        if cambios:
            sup = next(f for f in nuevo if f["name"] == "superficies")
            print("  superficies después:")
            print("   ", json.dumps(sup, ensure_ascii=False))
            pendientes.append((t, nuevo, campo))
    if not args.ejecutar or not pendientes:
        return 0
    for t, nuevo, campo in pendientes:
        t.schema = [bigquery.SchemaField.from_api_repr(f) for f in nuevo]
        client.update_table(t, ["schema"])
        vuelto = client.get_table(t.reference)
        sup = next(f for f in vuelto.schema if f.name == "superficies")
        modo = next(g.mode for g in sup.fields if g.name == campo)
        print(f"`{t.table_id}`: superficies.{campo} queda {modo}")
        if modo != "NULLABLE":
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
