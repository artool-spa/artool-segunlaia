"""Genera `2026-10-16_polaridad_revision_coordenadas.sql`: las cinco columnas
NULLABLE que `polaridad_revision` gana (C11 § 2). **No ejecuta nada**: solo
escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_revision_coordenadas

El texto sale de `segunlaia.scoring.polaridad_bq` (`REVISION_SCHEMA` y
`REVISION_DESCRIPCIONES`); `tests/scoring/test_atribucion.py` falla si el
archivo y el generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import pathlib

from segunlaia.scoring import polaridad_bq as B

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
ARCHIVO = pathlib.Path(__file__).with_name(
    "2026-10-16_polaridad_revision_coordenadas.sql")

_ENCABEZADO = f"""-- NO EJECUTADO. `polaridad_revision` gana cinco columnas NULLABLE: las
-- coordenadas legibles del ancla, el largo de una mencion asignada por una
-- persona y el ancla par de una accion de dos filas.
-- Lo aplica el operador con autorización.
--
-- Generado por `scripts/ddl/generar_revision_coordenadas.py` desde
-- `segunlaia.scoring.polaridad_bq`; `tests/scoring/test_atribucion.py` falla
-- si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_revision_coordenadas
--
-- `ADD COLUMN IF NOT EXISTS`: solo metadatos. No reescribe, no borra ni
-- actualiza filas; las existentes quedan con NULL en las cinco columnas.
-- Repetirlo no hace nada.
--
-- Conteo antes = despues (correr las dos veces y comparar):
--   SELECT COUNT(*) AS filas, COUNT(DISTINCT ancla_id) AS anclas
--   FROM `{PROYECTO}.{DATASET}.{B.TABLA_REVISION}`;
--
-- Despues, las cinco columnas con descripcion:
--   SELECT column_name, data_type, is_nullable
--   FROM `{PROYECTO}.{DATASET}.INFORMATION_SCHEMA.COLUMNS`
--   WHERE table_name = '{B.TABLA_REVISION}'
--     AND column_name IN ({", ".join(f"'{c}'" for c in B.COLUMNAS_COORDENADAS_REVISION)});
--
-- Las vistas `polaridad_consenso*` no cambian: no nombran estas columnas.
"""


def _columna(nombre: str) -> str:
    campo = next(f for f in B.REVISION_SCHEMA if f["name"] == nombre)
    assert campo["mode"] == "NULLABLE", nombre
    descripcion = B.REVISION_DESCRIPCIONES[nombre]
    assert '"""' not in descripcion
    return (f"  ADD COLUMN IF NOT EXISTS {nombre} {campo['type']}\n"
            f'    OPTIONS (description = """{descripcion}""")')


def generar() -> str:
    columnas = ",\n".join(_columna(c) for c in B.COLUMNAS_COORDENADAS_REVISION)
    return (_ENCABEZADO
            + f"ALTER TABLE `{PROYECTO}.{DATASET}.{B.TABLA_REVISION}`\n"
            + columnas + ";\n")


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
