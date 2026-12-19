#!/usr/bin/env python
"""Imprime el pin del panel para una corrida ya calculada: las variables que
hay que declarar para que el panel sirva esa medición.

    BQ_PROJECT=<proyecto> BQ_DATASET=<dataset> python -m scripts.pin_de_la_corrida \\
        --run-id <run_id> [--escenario E]

Lee `dimension_marca` (solo lectura) y busca las filas de Visibilidad que el
panel pide: el escenario de pesos, la fórmula que el código calcula para ese
escenario y el puesto estricto (`sin_margen`). Si hay una sola combinación de
`matcher_version` y `supresiones_version`, imprime:

    RUN_ID=…
    MATCHER_VERSION=…
    ESCENARIO_PESOS=…
    SUPRESIONES_VERSION=…   (NULL si la columna es nula)

Si no hay filas, o hay más de una combinación, lo dice y sale con 2 sin
elegir por su cuenta.

    python -m scripts.pin_de_la_corrida --matcher-del-arbol

imprime, sin consultar BigQuery, el `MATCHER_VERSION` que corresponde al
`data/brands.alpha.yaml` actual (`alias-v…+u-<huella>`): el que piden
`poblar_menciones`, los jueces, `crear_vistas_iniciales` y `poblar_indice`.
"""
from __future__ import annotations

import argparse
import sys

from scripts import _destino

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROYECTO, DATASET = _destino.destino()

CONFIANZA = "sin_margen"
DIMENSION = "visibilidad"

SQL = """
SELECT matcher_version, supresiones_version, COUNT(*) AS filas
FROM `{p}.{d}.dimension_marca`
WHERE run_id = @run_id AND dimension = '{dim}'
  AND escenario_pesos = @escenario AND formula_version = @formula_version
  AND confianza_umbral = @confianza
GROUP BY 1, 2
ORDER BY 1, 2
"""


def matcher_del_arbol() -> str:
    """`<versión del matcher>+<huella del YAML de marcas actual>`."""
    from segunlaia.config import DATA_DIR
    from segunlaia.scoring import categorias as CAT
    from segunlaia.scoring.menciones import MATCHER_VERSION
    from segunlaia.universo_version import huella_universo
    return f"{MATCHER_VERSION}+{huella_universo(CAT.cargar_universo(DATA_DIR)[0])}"


def correr(client, project: str, dataset: str, run_id: str,
           escenario: str) -> int:
    from google.cloud import bigquery
    from segunlaia.scoring import formula as F
    formula = F.de_dimension(DIMENSION, escenario).version
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
        bigquery.ScalarQueryParameter("escenario", "STRING", escenario),
        bigquery.ScalarQueryParameter("formula_version", "STRING", formula),
        bigquery.ScalarQueryParameter("confianza", "STRING", CONFIANZA)])
    filas = [dict(f) for f in client.query(
        SQL.format(p=project, d=dataset, dim=DIMENSION), job_config=cfg).result()]
    if not filas:
        print(f"No hay filas de {DIMENSION} para run_id={run_id}, escenario "
              f"{escenario}, fórmula {formula} y confianza {CONFIANZA}. "
              f"Corra scripts.poblar_indice con --confianza {CONFIANZA} y "
              f"--escenario {escenario} antes de fijar el pin.")
        return 2
    if len(filas) > 1:
        print(f"run_id={run_id} tiene {len(filas)} combinaciones; elija una y "
              f"declárela a mano:")
        for f in filas:
            print(f"  matcher_version={f['matcher_version']} "
                  f"supresiones_version={f['supresiones_version'] or 'NULL'} "
                  f"({f['filas']} filas)")
        return 2
    f = filas[0]
    print(f"# {f['filas']} filas de {DIMENSION} con la fórmula {formula}")
    print(f"RUN_ID={run_id}")
    print(f"MATCHER_VERSION={f['matcher_version']}")
    print(f"ESCENARIO_PESOS={escenario}")
    print(f"SUPRESIONES_VERSION={f['supresiones_version'] or 'NULL'}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    que = ap.add_mutually_exclusive_group(required=True)
    que.add_argument("--run-id")
    que.add_argument("--matcher-del-arbol", action="store_true",
                     help="solo el MATCHER_VERSION del YAML de marcas actual")
    ap.add_argument("--escenario", default="E")
    a = ap.parse_args(argv)
    if a.matcher_del_arbol:
        print(f"MATCHER_VERSION={matcher_del_arbol()}")
        return 0
    from google.cloud import bigquery
    return correr(bigquery.Client(project=PROYECTO), PROYECTO, DATASET,
                  a.run_id, a.escenario)


if __name__ == "__main__":
    sys.exit(main())
