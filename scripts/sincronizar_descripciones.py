#!/usr/bin/env python
"""Sincroniza las descripciones de columna de las tablas de scoring.

Gasto cero y **sin recrear nada**: `update_table(..., ["schema"])` es una
operación de metadatos. Verificado contra una tabla de prueba con campos
anidados — mismo `created`, mismos datos, y el `MERGE` sigue funcionando
después; las descripciones le sobreviven porque el `MERGE` escribe filas, no
schema.

Por qué existe: **la gente lee el schema.** Una advertencia que vive solo en
La documentación no existe para quien hace un `DESCRIBE` o abre la consola, que
es la mitad de los lectores.

    python -m scripts.sincronizar_descripciones                  # seco: imprime el diff, no escribe
    python -m scripts.sincronizar_descripciones --ejecutar       # escribe
    python -m scripts.sincronizar_descripciones --solo menciones # una tabla

**Seco por defecto.** Sin `--ejecutar` no hay ninguna llamada de escritura.
Solo cambia descripciones: `_aplicar` reconstruye cada campo con su tipo, modo
y anidamiento vivos, y `verificar_metadatos` comprueba después que la tabla
no se recreó ni cambió de filas.
"""
from __future__ import annotations

import argparse
import sys

from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring import juez_bq as JBQ
from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring import polaridad_bq as PBQ
from segunlaia.scoring import ranking_bq as RBQ
from scripts.visibilidad_alpha import DATASET, PROJECT

#: Las cuatro de polaridad salen de `PBQ.tablas_descritas()` y no de una lista
#: escrita acá: **esta es la herramienta que repara el destrozo**, y una
#: herramienta de reparación que no conoce una tabla es peor que no tenerla.
#: Pasó: la migración de `estado` recreó `polaridad_decision`, se llevó
#: puestas las siete descripciones en silencio, y este script no la miraba.
#: `menciones` con `con_dudosa=True`: `dudosa_por` y `dudosa_tipo` ya existen en
#: la tabla viva (DDL aplicado el 2026-10-10, C11) y hay que mantenerles la
#: descripción; con `False` el script las trataba como «campos ajenos».
TABLAS = ([(MBQ.TABLA, lambda: MBQ.schema_api(con_dudosa=True)),
           (RBQ.TABLA, RBQ.schema_congelada),
           (JBQ.TABLA, JBQ.schema_api)]
          + [(t, fn) for t, _, fn in PBQ.tablas_descritas()]
          + [(IBQ.TABLA_COMPARABLE, IBQ.schema_comparable),
             (IBQ.TABLA_DETALLE, IBQ.schema_detalle)])


class TablaRecreada(RuntimeError):
    """La operación tenía que ser de metadatos y no lo fue."""


def verificar_metadatos(tabla: str, antes_creada, antes_filas,
                        despues_creada, despues_filas) -> None:
    """Comprueba que actualizar el schema NO recreó la tabla ni movió datos.

    Es la guarda que importa: la tabla ya tiene un consumidor conectado, y
    `update_table` es metadatos **por diseño de BigQuery**, no por algo que
    controlemos. Si alguna vez dejara de serlo, hay que enterarse acá y no
    por un consumidor que ve la tabla vacía.
    """
    if despues_creada != antes_creada:
        raise TablaRecreada(
            f"{tabla}: la tabla se RECREÓ — created pasó de {antes_creada} a "
            f"{despues_creada}. Los datos anteriores ya no están.")
    if despues_filas != antes_filas:
        raise TablaRecreada(
            f"{tabla}: cambió el número de filas, de {antes_filas} a "
            f"{despues_filas}. Actualizar descripciones no puede tocar datos.")


def _aplicar(campos_vivos, deseados, bigquery, prefijo=""):
    """Reconstruye el schema conservando tipo y modo, cambiando solo la
    descripción. Nunca toca la forma: si un campo vivo no está en el schema
    declarado, se deja como está y se reporta.

    Devuelve `(schema, cambios, ajenos)`; cada cambio es
    `(nombre, descripcion_viva, descripcion_nueva)`."""
    por_nombre = {f["name"]: f for f in deseados}
    salida, cambios, ajenos = [], [], []
    for f in campos_vivos:
        d = por_nombre.get(f.name)
        if d is None:
            ajenos.append(prefijo + f.name)
            salida.append(f)
            continue
        sub = ()
        if f.field_type == "RECORD":
            sub, c2, a2 = _aplicar(f.fields, d.get("fields", []), bigquery,
                                   f"{prefijo}{f.name}.")
            cambios += c2
            ajenos += a2
        nueva = d.get("description")
        if nueva != f.description:
            cambios.append((f"{prefijo}{f.name}", f.description, nueva))
        salida.append(bigquery.SchemaField(
            f.name, f.field_type, mode=f.mode, description=nueva, fields=sub))
    return salida, cambios, ajenos


def _sin_vivo(deseados, campos_vivos, prefijo=""):
    """Campos que el schema declarado nombra y la tabla viva NO tiene. Un
    `update_table` de descripciones no puede agregarlos, y una descripción que
    habla de una columna inexistente (p. ej. «alias de presencia_efectiva»)
    sería falsa en la tabla que se lee."""
    vivos = {f.name: f for f in campos_vivos}
    faltan = []
    for d in deseados:
        f = vivos.get(d["name"])
        if f is None:
            faltan.append(prefijo + d["name"])
        elif d.get("fields") and f.field_type == "RECORD":
            faltan += _sin_vivo(d["fields"], f.fields, f"{prefijo}{d['name']}.")
    return faltan


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--ejecutar", action="store_true",
                    help="escribe las descripciones (sin esto es seco)")
    ap.add_argument("--dry-run", action="store_true",
                    help="compatibilidad: es el comportamiento por defecto")
    ap.add_argument("--solo", action="append", metavar="TABLA",
                    help="limita a esa tabla; se puede repetir")
    return ap


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    seco = args.dry_run or not args.ejecutar
    tablas = TABLAS
    if args.solo:
        conocidas = {t for t, _ in TABLAS}
        raras = sorted(set(args.solo) - conocidas)
        if raras:
            print(f"✗ tablas desconocidas: {raras}; conocidas: {sorted(conocidas)}")
            return 2
        tablas = [(t, f) for t, f in TABLAS if t in args.solo]
    print("MODO SECO: no se escribe nada (usa --ejecutar)." if seco
          else "MODO EJECUTAR: se actualizan descripciones.")

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)

    sin_reparar: list[str] = []
    for tabla, schema_fn in tablas:
        ref = f"{args.project}.{args.dataset}.{tabla}"
        tb = client.get_table(ref)
        antes_creada, antes_filas = tb.created, tb.num_rows
        declarado = schema_fn()
        nuevo, cambios, ajenos = _aplicar(tb.schema, declarado, bigquery)
        print(f"\n{tabla}: {antes_filas} filas · {len(cambios)} descripciones "
              f"a actualizar")
        if ajenos:
            print(f"  ⚠ campos vivos que el schema declarado no conoce: {ajenos}")
        sin_vivo = _sin_vivo(declarado, tb.schema)
        if sin_vivo:
            print(f"  ⚠ el schema declarado nombra columnas que la tabla viva "
                  f"NO tiene: {sin_vivo}. Sus descripciones no se pueden "
                  f"aplicar, y las demás pueden hablar de ellas: revisar el "
                  f"diff antes de --ejecutar.")
        if not cambios:
            print("  ya está al día")
            continue
        if seco:
            for nombre, vivo, nueva in cambios:
                print(f"  ~ {nombre}")
                print(f"    - {vivo or '(sin descripción)'}")
                print(f"    + {nueva}")
            continue
        tb.schema = nuevo
        client.update_table(tb, ["schema"])
        despues = client.get_table(ref)
        verificar_metadatos(tabla, antes_creada, antes_filas,
                            despues.created, despues.num_rows)
        n = sum(1 for f in despues.schema if f.description)
        print(f"  actualizada · misma tabla (created={despues.created}) · "
              f"{despues.num_rows} filas · {n} campos de primer nivel con "
              f"descripción")
        faltan = [f.name for f in despues.schema
                  if not (f.description or "").strip()]
        if faltan:
            # **No se calla.** El modo de falla que trajo este script acá fue
            # exactamente éste: columnas sin descripción y ninguna llamada
            # fallando. Si quedan, es que el schema declarado no las conoce.
            print(f"  ⚠ SIGUEN SIN DESCRIPCIÓN: {faltan}")
            sin_reparar.extend(f"{tabla}.{c}" for c in faltan)

    if sin_reparar:
        print(f"\n✗ quedaron {len(sin_reparar)} columnas sin descripción: "
              f"{sin_reparar}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
