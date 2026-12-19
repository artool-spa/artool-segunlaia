"""DDL de las tablas de C19 (`extraccion_respuestas`, `extraccion_items`).

**Seco por defecto**: imprime el DDL, dice qué tablas existen y qué columnas
les faltan, y lo valida con dry_run de BigQuery. Crear o migrar exige
`--ejecutar` y lo corre el operador con autorización. `CREATE TABLE IF NOT EXISTS` y
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`: nunca recrea una tabla
(recrearla borraría las extracciones pagadas y sus descripciones).

    PYTHONPATH=. .venv/bin/python scripts/ddl_extracciones_cualitativas.py
    PYTHONPATH=. .venv/bin/python scripts/ddl_extracciones_cualitativas.py --ejecutar
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from segunlaia.cualitativa import bq as XB  # noqa: E402
from scripts import _destino  # noqa: E402

# `XB.PROJECT` cae al proyecto anterior si falta la variable: aquí se exige.
_destino.destino()

TABLAS = (XB.T_RESPUESTAS, XB.T_ITEMS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ejecutar", action="store_true", help="ESCRIBE: crea las tablas")
    ap.add_argument("--sin-bq", action="store_true",
                    help="solo imprime el DDL, sin consultar BigQuery")
    args = ap.parse_args(argv)
    client = None
    if not args.sin_bq:
        from google.cloud import bigquery
        client = bigquery.Client(project=XB.PROJECT)
    pendientes: list[str] = []
    for t in TABLAS:
        existe = XB.tabla_existe(client, t) if client else None
        estado = {True: "existe", False: "no existe", None: "?"}[existe]
        print(f"-- {XB.PROJECT}.{XB.DATASET}.{t}: {estado}")
        if existe:
            faltan = [n for n, *_ in XB.ESQUEMAS[t] if n not in XB.columnas_reales(client, t)]
            sql = [a for a in XB.ddl_migracion(t) if any(f" {n} " in a for n in faltan)]
            otras = [n for n in faltan if n not in XB.AGREGADAS.get(t, ())]
            if otras:
                print(f"-- ATENCIÓN: faltan columnas que no son migraciones declaradas: {otras}")
                return 2
            print("-- columnas que faltan: " + (", ".join(faltan) if faltan else "ninguna"))
        else:
            sql = [XB.ddl(t)]
        for q in sql:
            print(q)
            if client is not None:
                from google.cloud import bigquery
                client.query(q, job_config=bigquery.QueryJobConfig(dry_run=True)).result()
                print("-- validado por BigQuery en modo dry_run (no cambia nada)")
        pendientes += sql
        print()
    if not args.ejecutar:
        print(f"--seco: no se cambió nada ({len(pendientes)} sentencias pendientes)")
        return 0
    if client is None:
        ap.error("--ejecutar necesita BigQuery")
    for q in pendientes:
        client.query(q).result()
        print(f"aplicada: {q.splitlines()[0][:100]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
