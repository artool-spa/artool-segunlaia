#!/usr/bin/env python
"""DDL de D3: tablas `recomendacion_veredictos` y `recomendacion_decision` y
vista `recomendacion_consenso_vigente` (tres jueces, mayoría y decisión
humana). **Seco por defecto.**

    # seco: imprime el SQL y el estado actual (solo lectura)
    PYTHONPATH=. python -m scripts.recomendacion_ddl
    # regenera el archivo versionado de scripts/ddl/
    PYTHONPATH=. python -m scripts.recomendacion_ddl --escribir-sql
    # aplica (lo corre el operador con autorización)
    PYTHONPATH=. python -m scripts.recomendacion_ddl --ejecutar

`CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe; `CREATE OR
REPLACE VIEW` reemplaza la vista, que lee las dos tablas: van antes que ella.
Ninguno escribe filas. El texto sale de
`segunlaia.scoring.recomendacion_bq`; `tests/scoring/test_recomendacion_juez.py`
falla si el archivo versionado se desvía del generador.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from scripts import _destino
from segunlaia.scoring import recomendacion_bq as RB

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
ARCHIVO = (pathlib.Path(__file__).resolve().parent / "ddl"
           / "2026-10-26_recomendacion_decision_humana.sql")

_ENCABEZADO = f"""-- NO EJECUTADO. D3: tabla de veredictos, tabla de
-- decisiones humanas y vista de consenso. La vista cuenta los votos de los
-- tres jueces de base en todas las superficies, decide por mayoria (con dos
-- votos, unanimidad) y, sin mayoria, aplica la decision humana vigente.
-- `recomendacion_veredictos` ya existe y `CREATE TABLE IF NOT EXISTS` no la
-- toca; `recomendacion_decision` es nueva y va ANTES de la vista, que la lee.
-- No hacen falta votos nuevos: con la tabla de decisiones vacia, `etiqueta`
-- es la misma que da la vista de hoy; se agregan `etiqueta_juez` y
-- `decidida_por`. Lo aplica el operador con autorización:
--   PYTHONPATH=. python -m scripts.recomendacion_ddl --ejecutar
--
-- Generado por `scripts/recomendacion_ddl.py --escribir-sql` desde
-- `segunlaia.scoring.recomendacion_bq`. No escribe filas.
--
-- Verificacion despues:
--   SELECT column_name FROM `{PROJECT}.{DATASET}.INFORMATION_SCHEMA.COLUMNS`
--   WHERE table_name IN ('{RB.TABLA}', '{RB.TABLA_DECISION}', '{RB.VISTA}')
--   ORDER BY table_name;
--   SELECT decidida_por, COUNT(*) FROM `{PROJECT}.{DATASET}.{RB.VISTA}`
--   WHERE run_id = 'alpha-v1-20260919' GROUP BY 1;  -- todo 'consenso'
"""


def sentencias(project: str = PROJECT, dataset: str = DATASET) -> list[str]:
    """El DDL aplicado el 2026-10-26, con la lente de `primera-aparicion`
    (`RJ.juez_version_primera`). La vista de `respuesta-completa` la genera
    `scripts/ddl/generar_vista_respuesta_completa.py`, que exige el corte de
    decisiones."""
    from segunlaia.scoring import recomendacion_juez as RJ
    return [RB.create_table_sql(project, dataset),
            RB.create_decision_sql(project, dataset),
            RB.create_view_sql(project, dataset, jueces=RJ.lente(
                RJ.juez_version_primera)).strip()]


def generar() -> str:
    return _ENCABEZADO + "\n" + ";\n\n".join(sentencias()) + ";\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--escribir-sql", action="store_true",
                    help="regenera el archivo de scripts/ddl/ y sale")
    ap.add_argument("--ejecutar", action="store_true",
                    help="aplica el DDL en BigQuery. Sin esto, seco.")
    args = ap.parse_args(argv)

    if args.escribir_sql:
        ARCHIVO.write_text(generar(), encoding="utf-8")
        print(f"escrito {ARCHIVO}")
        return 0

    sql = sentencias(args.project, args.dataset)
    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)
    existentes = {t.table_id for t in client.list_tables(
        f"{args.project}.{args.dataset}")}
    for nombre in (RB.TABLA, RB.TABLA_DECISION, RB.VISTA):
        print(f"antes: {nombre} {'EXISTE' if nombre in existentes else 'no existe'}")
    from segunlaia.scoring import recomendacion_juez as RJ
    print(f"jueces de la vista: {RJ.lente(RJ.juez_version_primera)}")
    for s in sql:
        print("\n" + s)
    if not args.ejecutar:
        print("\nSECO: no se ejecutó nada. Para aplicar: --ejecutar.")
        return 0
    for s in sql:
        client.query(s).result()
        print(f"OK {s.strip().splitlines()[0]}")
    for tabla in (RB.TABLA, RB.TABLA_DECISION):
        t = client.get_table(f"{args.project}.{args.dataset}.{tabla}")
        print(f"después: {tabla} con {len(t.schema)} columnas y "
              f"{t.num_rows} filas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
