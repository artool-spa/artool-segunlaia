"""Genera `2026-10-08_vista_dudosa_por.sql`, la definición de la vista de
consenso con `dudosa_por` (doble nombramiento). **No ejecuta nada**:
solo escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_vista_dudosa_por

El texto sale de `segunlaia.scoring.polaridad_bq.create_view_sql(
con_dudosa=True)` (una sola fuente) y un test falla si el archivo y el
generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import pathlib

from segunlaia.scoring import polaridad_bq as B

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
ARCHIVO = pathlib.Path(__file__).with_name("2026-10-08_vista_dudosa_por.sql")

_ENCABEZADO = """-- NO EJECUTADO. Doble nombramiento: la vista de consenso expone
-- `dudosa_por`/`dudosa_tipo` y una aparicion con duda entra como 'sospecha' (Atribucion) aunque
-- los jueces no la hayan sospechado; mientras nadie decida NO cuenta como
-- recomendacion para la marca corta. Lo aplica una persona autorizada, en la sesion
-- que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_vista_dudosa_por.py` desde
-- `segunlaia.scoring.polaridad_bq`; `tests/scoring/test_doble_nombramiento.py`
-- falla si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_vista_dudosa_por
--
-- ORDEN: 1) scripts/ddl/2026-10-08_menciones_dudosa_por.sql y
-- scripts/ddl/2026-10-09_menciones_dudosa_tipo.sql (las dos columnas);
-- 2) este archivo; 3) en el PR que lo registre, subir
-- `LA_VISTA_TRAE_DUDOSA_POR` en la cola de revisión. Antes
-- de 1) la vista no se puede crear; antes de 2) la bandera tiene que seguir
-- en False o la cola de Atribucion nombra una columna que no existe.
--
-- OJO: la definicion del repo ya incluye el Deshacer de Atribucion
-- Aplicar esto deja a las dos vistas leyendo
-- `estado = 'retirada'`; la bandera `LA_VISTA_HONRA_LA_RETIRADA_DE_ATRIBUCION`
-- sigue impidiendo escribir una retirada.
--
-- Cambia, respecto de la vista de hoy: (a) tres columnas al final,
-- `dudosa_por`, `dudosa_tipo` (nombre_largo | alias_compartido) y
-- `ancla_hermana_id` (la fila de la otra marca de un alias compartido);
-- (b) `estado_revision` suma `OR dudosa_por IS NOT NULL`; (c)
-- `cuenta_como_recomendacion` exige, con `dudosa_por`, que la persona haya
-- dicho 'rechazado' (si es la marca); (d) las descripciones de esas tres.
"""

_PIE = """
-- La vista vigente (`polaridad_consenso_vigente`) es el MISMO SQL con el
-- filtro `juez_version IN (...)` de los jueces de produccion. Esa lista no
-- esta en el repo: se lee del `view_query` vivo y la recrea
-- `polaridad_bq.migrar_vista_dudosa(client, project, dataset, escribir=True)`
-- (seca por defecto; comprueba antes que exista la columna de `menciones`).
-- Aplicar las dos juntas: con una sola migrada las dos vistas leen distinto.
"""


def generar() -> str:
    return (_ENCABEZADO
            + B.create_view_sql(PROYECTO, DATASET, con_dudosa=True).strip()
            + ";\n" + _PIE)


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
