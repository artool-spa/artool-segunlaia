"""Genera `2026-10-08_polaridad_revision_retirada.sql`, el DDL del Deshacer de
Atribución. **No ejecuta nada**: solo escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_revision_retirada

El `.sql` se versiona para que el equipo lo revise y lo aplique; el texto sale del
código de `segunlaia.scoring.polaridad_bq` (una sola fuente) y un test falla
si el archivo y el generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import pathlib

from segunlaia.scoring import polaridad_bq as B

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
ARCHIVO = pathlib.Path(__file__).with_name(
    "2026-10-08_polaridad_revision_retirada.sql")

_ENCABEZADO = """-- NO EJECUTADO. Deshacer de Atribucion: `polaridad_revision`
-- gana el estado 'retirada'. Lo aplica una persona autorizada, en la sesion que lo
-- ejecuta.
--
-- Generado por `scripts/ddl/generar_revision_retirada.py` desde
-- `segunlaia.scoring.polaridad_bq`. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_revision_retirada
--
-- 1) NO hay cambio de tipo ni de modo: `polaridad_revision.estado` es STRING
--    sin restriccion de dominio, asi que 'retirada' se escribe sin ALTER.
-- 2) Cambian dos descripciones de columna (metadatos: sin costo, sin recrear):
"""

_VISTAS = """
-- 3) La vista cruda. Respecto de la anterior solo cambia la subconsulta `r`:
--    proyecta IF(estado = 'retirada', NULL, estado) y NO filtra antes del
--    ROW_NUMBER (descartar la retirada dejaria vigente la decision que se
--    queria retirar).
"""

_PIE = """
-- 4) La vista vigente (`polaridad_consenso_vigente`) es el MISMO SQL con el
--    filtro `juez_version IN (...)` de los jueces de produccion. Esa lista no
--    esta en el repo: se lee del `view_query` vivo y la recrea
--    `polaridad_bq.migrar_revision_retirada(client, project, dataset,
--    escribir=True)` (seca por defecto: sin `escribir` solo devuelve la
--    sentencia). Aplicar 3) y 4) juntas: con una sola migrada las dos vistas
--    leen distinto.
--
-- 5) Despues, en el PR que lo registre: subir
--    `LA_VISTA_HONRA_LA_RETIRADA_DE_ATRIBUCION` en la cola de revisión,
--    con la medicion pegada.
"""


def _alter(columna: str, descripcion: str) -> str:
    assert '"""' not in descripcion
    return (f"ALTER TABLE `{PROYECTO}.{DATASET}.{B.TABLA_REVISION}`\n"
            f'  ALTER COLUMN {columna} SET OPTIONS (description = """'
            f'{descripcion}""");\n')


def generar() -> str:
    d = B.REVISION_DESCRIPCIONES
    return (_ENCABEZADO + _alter("estado", d["estado"]) + "\n"
            + _alter("motivo", d["motivo"]) + _VISTAS
            + B.create_view_sql(PROYECTO, DATASET).strip() + ";\n" + _PIE)


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
