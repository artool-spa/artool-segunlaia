"""Las dos vistas vigentes con los jueces de `respuesta-completa`:
`polaridad_consenso_vigente` y `recomendacion_consenso_vigente`. **Seco por
defecto**: lee la definición desplegada (metadatos, sin costo) e imprime las
dos sentencias.

    PYTHONPATH=. python -m scripts.ddl.generar_vista_respuesta_completa \
        --decisiones-desde 2026-11-03T00:00:00+00:00
    # aplica (lo corre el operador con autorización, DESPUÉS del juicio completo)
    ... --ejecutar

`--decisiones-desde` es obligatorio: las filas de `polaridad_decision` y
`recomendacion_decision` anteriores juzgaron la primera aparición, y la vista
solo aplica las posteriores al corte (se conservan en la tabla). Va el
instante en que se aplica esta vista, que es cuando la cola del back-office
empieza a mostrar el consenso nuevo.

`--jueces p6` arma `polaridad_consenso_p6` y `recomendacion_consenso_p6`
con los jueces P6 (`-v3`, `conf-f8` y `rec-f7`; en D3 con el dominio que
agrega `mixta`): vistas propias de esa generación, **no reemplaza las
vigentes** que lee producción. `--jueces v2` reemplaza las vigentes con los
de `conf-f7`/`rec-f6`.

De la vista de polaridad desplegada se conservan `con_dudosa` y la generación
de `menciones` (`matcher_version`, salvo que se pase `--matcher-version`);
solo cambian la lente y el corte. Aplicar
esto antes de juzgar las anclas deja a las vistas sin filas para ellas: el
cálculo de `conf-f7`/`rec-f6` levanta `FaltanJuicios`, y el de
`conf-f6`/`rec-f5` levanta `LenteDiscrepa` (`dimension_alpha`).
"""
from __future__ import annotations

import argparse
import re
import sys

from scripts import _destino
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROYECTO, DATASET = _destino.destino()


def opciones_de_la_vista(view_query: str) -> dict:
    """`con_dudosa` y `matcher_version` de una vista de polaridad desplegada."""
    m = re.search(r"AND matcher_version = '([^']+)'", view_query)
    return {"con_dudosa": "ancla_hermana_id" in view_query,
            "matcher_version": m.group(1) if m else None}


def sentencias(view_query_polaridad: str, decisiones_desde: str,
               project: str = PROYECTO, dataset: str = DATASET, *,
               jueces: str = "v2",
               matcher_version: str | None = None) -> list[str]:
    op = opciones_de_la_vista(view_query_polaridad)
    if matcher_version:
        op["matcher_version"] = matcher_version
    if jueces == "p6":
        return [
            B.create_view_vigente_sql(project, dataset, P.lente_p6(),
                                      vista=B.VISTA_P6,
                                      decisiones_desde=decisiones_desde,
                                      **op).strip(),
            RB.create_view_sql(project, dataset, jueces=RJ.lente_p6(),
                               vista=RB.VISTA_P6,
                               decisiones_desde=decisiones_desde,
                               etiquetas=RJ.ETIQUETAS_P6,
                               signos=RJ.SIGNO_P6).strip(),
        ]
    if jueces != "v2":
        raise ValueError(f"jueces {jueces!r}: 'v2' o 'p6'")
    return [
        B.create_view_vigente_sql(project, dataset, P.lente(),
                                  decisiones_desde=decisiones_desde,
                                  **op).strip(),
        RB.create_view_sql(project, dataset, jueces=RJ.lente(),
                           decisiones_desde=decisiones_desde).strip(),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--decisiones-desde", required=True,
                    help="ISO 8601 con zona; las decisiones humanas "
                         "anteriores no se aplican")
    ap.add_argument("--jueces", choices=("v2", "p6"), default="v2")
    ap.add_argument("--matcher-version", default=None,
                    help="generación de menciones de la vista de polaridad "
                         "(por omisión, la de la vista desplegada)")
    ap.add_argument("--ejecutar", action="store_true")
    args = ap.parse_args(argv)
    from google.cloud import bigquery
    client = bigquery.Client(project=PROYECTO)
    vq = client.get_table(f"{PROYECTO}.{DATASET}.{B.VISTA_VIGENTE}").view_query
    sql = sentencias(vq, args.decisiones_desde, jueces=args.jueces,
                     matcher_version=args.matcher_version)
    print(f"opciones conservadas: {opciones_de_la_vista(vq)}")
    for s in sql:
        print("\n" + s + ";")
    if not args.ejecutar:
        print("\nSECO: no se ejecutó nada. Para aplicar: --ejecutar.")
        return 0
    for s in sql:
        client.query(s).result()
        print(f"OK {s.splitlines()[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
