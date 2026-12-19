#!/usr/bin/env python
"""Crea, desde el código, las vistas que lee el panel en un dataset que no las tiene.

    # seco (por omisión): qué vistas faltan
    BQ_PROJECT=<proyecto> BQ_DATASET=<dataset> python -m scripts.crear_vistas_iniciales \\
        --matcher-version alias-v10+u-<huella>
    # crea las que faltan
    ... --ejecutar

Las cuatro vistas:

* `fuentes`: las citas con su URL resuelta (`segunlaia.vista_fuentes`);
* `polaridad_consenso_p6` y `recomendacion_consenso_p6`: el consenso de los
  jueces P6 (`polaridad_bq`, `recomendacion_bq`);
* `dimension_marca_publica`: las filas públicas del índice (`indice_bq`).

Es para un dataset nuevo. Los scripts que mantienen estas vistas
(`aplicar_vista_fuentes`, `ddl/generar_vista_respuesta_completa`) parten de la
vista ya desplegada y fallan si no existe. Este no lee ninguna vista: crea
solo las que faltan y **nunca reemplaza una existente**.

`--matcher-version` es el rótulo de las menciones (`alias-v10+u-<huella>`) que
leen las vistas P6; tiene que traer la huella del `data/brands.alpha.yaml`
actual. `--decisiones-desde` es el corte de las decisiones humanas que aplican
las vistas P6: sin back-office no hay decisiones y el valor por omisión
(1970) las aplica todas.
"""
from __future__ import annotations

import argparse
import sys

from scripts import _destino

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROYECTO, DATASET = _destino.destino()

DESDE_SIEMPRE = "1970-01-01T00:00:00+00:00"
VISTAS = ("fuentes", "polaridad_consenso_p6", "recomendacion_consenso_p6",
          "dimension_marca_publica")


def ddl_de_vistas(project: str, dataset: str, matcher_version: str,
                  decisiones_desde: str) -> dict[str, str]:
    """`{vista: CREATE OR REPLACE VIEW …}` con las mismas opciones que las
    vistas P6 de producción (`con_dudosa`, la generación de menciones)."""
    from segunlaia import vista_fuentes as V
    from segunlaia.scoring import indice_bq as IBQ
    from segunlaia.scoring import polaridad as P
    from segunlaia.scoring import polaridad_bq as PB
    from segunlaia.scoring import recomendacion_bq as RB
    from segunlaia.scoring import recomendacion_juez as RJ
    return {
        V.VISTA: V.ddl(project, dataset),
        PB.VISTA_P6: PB.create_view_vigente_sql(
            project, dataset, P.lente_p6(), vista=PB.VISTA_P6,
            decisiones_desde=decisiones_desde, con_dudosa=True,
            matcher_version=matcher_version),
        RB.VISTA_P6: RB.create_view_sql(
            project, dataset, jueces=RJ.lente_p6(), vista=RB.VISTA_P6,
            decisiones_desde=decisiones_desde, etiquetas=RJ.ETIQUETAS_P6,
            signos=RJ.SIGNO_P6),
        IBQ.VISTA_PUBLICA: IBQ.ddl_vista_publica(project, dataset),
    }


def correr(client, project: str, dataset: str, matcher_version: str,
           decisiones_desde: str, *, ejecutar: bool, salida=print) -> list[str]:
    """Crea (con `ejecutar`) las vistas que faltan; devuelve cuáles faltaban."""
    from google.api_core.exceptions import NotFound
    from segunlaia.config import DATA_DIR
    from segunlaia.scoring import categorias as CAT
    from segunlaia.universo_version import (
        UniversoNoCalza, exigir_universo_del_rotulo)
    try:
        exigir_universo_del_rotulo(matcher_version,
                                   CAT.cargar_universo(DATA_DIR)[0])
    except UniversoNoCalza as e:
        raise SystemExit(f"NO SE CREA NADA: {e}")
    sql = ddl_de_vistas(project, dataset, matcher_version, decisiones_desde)
    assert set(sql) == set(VISTAS)
    faltan = []
    for vista in VISTAS:
        ref = f"{project}.{dataset}.{vista}"
        try:
            client.get_table(ref)
            salida(f"{vista}: existe; no se toca")
            continue
        except NotFound:
            faltan.append(vista)
        if not ejecutar:
            salida(f"{vista}: FALTA")
            continue
        client.query(sql[vista]).result()
        salida(f"{vista}: creada")
    if not ejecutar:
        salida("SECO: no se creó nada. Para crear las que faltan: --ejecutar.")
    return faltan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--matcher-version", required=True,
                    help="alias-v10+u-<huella del YAML de marcas actual>")
    ap.add_argument("--decisiones-desde", default=DESDE_SIEMPRE,
                    help="ISO 8601 con zona (por omisión, todas las decisiones)")
    ap.add_argument("--ejecutar", action="store_true")
    a = ap.parse_args(argv)
    from google.cloud import bigquery
    correr(bigquery.Client(project=PROYECTO), PROYECTO, DATASET,
           a.matcher_version, a.decisiones_desde, ejecutar=a.ejecutar)
    return 0


if __name__ == "__main__":
    sys.exit(main())
