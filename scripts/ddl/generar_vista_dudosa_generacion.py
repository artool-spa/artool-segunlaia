"""Genera `2026-10-16_vista_dudosa_generacion.sql`: la vista de consenso con
la duda (`dudosa_por`, `dudosa_tipo`, `ancla_hermana_id`) tomada SOLO de una
generación de `menciones`. **No ejecuta nada**: solo escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_vista_dudosa_generacion \
        [--matcher-version alias-v7+u-bb8ab51319ab]

Cada vez que se mueve la generación publicada hay que regenerarla y
aplicarla con el rótulo nuevo. El texto sale de
`segunlaia.scoring.polaridad_bq.create_view_sql(con_dudosa=True,
matcher_version=…)`; `tests/scoring/test_atribucion.py` falla si el archivo
(con la generación por defecto) y el generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import argparse
import pathlib

from segunlaia.scoring import polaridad_bq as B

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
#: La generación publicada hoy (`segunlaia/api/panel/store.py`).
GENERACION = "alias-v7+u-bb8ab51319ab"
ARCHIVO = pathlib.Path(__file__).with_name(
    "2026-10-16_vista_dudosa_generacion.sql")


def _encabezado(mv: str) -> str:
    return f"""-- NO EJECUTADO. Vista de consenso con la duda de UNA generacion de
-- `menciones`: {mv}. Lo aplica el operador con autorización.
--
-- Generado por `scripts/ddl/generar_vista_dudosa_generacion.py` desde
-- `segunlaia.scoring.polaridad_bq`. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_vista_dudosa_generacion \\
--       --matcher-version <generacion publicada>
--
-- Que cambia: el CTE `dudosas` filtra `matcher_version = '{mv}'`. Sin el
-- filtro toma `dudosa_por` de cualquier generacion con fila en el ancla
-- (ANY_VALUE): una duda que la generacion publicada ya no marca sigue
-- alimentando `estado_revision` ('sospecha') y `cuenta_como_recomendacion`.
-- Columnas, nombres y orden: sin cambio. Filas: una por ancla juzgada, sin
-- cambio (el CTE entra por LEFT JOIN).
--
-- Comprobar antes y despues (vigente; misma consulta sobre la cruda):
--   SELECT COUNT(*) AS filas, COUNTIF(dudosa_por IS NOT NULL) AS dudosas,
--          COUNTIF(estado_revision = 'sospecha') AS sospechas,
--          COUNTIF(cuenta_como_recomendacion) AS recomiendan
--   FROM `{PROYECTO}.{DATASET}.{B.VISTA_VIGENTE}`
--   WHERE run_id = 'alpha-v1-20260919';
--   `filas` igual antes y despues; `dudosas` baja en las anclas cuya duda
--   solo existe en otra generacion.
--
-- 1) La vista cruda:
"""


_PIE = """
-- 2) La vista vigente (`polaridad_consenso_vigente`) es el MISMO SQL con el
--    filtro `juez_version IN (...)` de los jueces de produccion, que no esta
--    en el repo. La genera y aplica
--    `polaridad_bq.migrar_vista_generacion(client, project, dataset,
--    '<generacion>', escribir=True)` (seca por defecto; comprueba antes que la
--    generacion tenga filas en `menciones`). Aplicar las dos juntas.
"""


def generar(mv: str = GENERACION) -> str:
    return (_encabezado(mv)
            + B.create_view_sql(PROYECTO, DATASET, con_dudosa=True,
                                matcher_version=mv).strip()
            + ";\n" + _PIE)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--matcher-version", default=GENERACION)
    a = ap.parse_args()
    destino = (ARCHIVO if a.matcher_version == GENERACION else
               ARCHIVO.with_name(f"vista_dudosa_generacion_{a.matcher_version}.sql"))
    destino.write_text(generar(a.matcher_version), encoding="utf-8")
    print(f"escrito {destino} (no se ejecutó nada)")
