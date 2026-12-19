"""Genera `2026-10-09_menciones_dudosa_tipo.sql`, el DDL de la columna
`dudosa_tipo` de `segunlaia.menciones` (clase de duda, C10).
**No ejecuta nada**: solo escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_tipo

El `.sql` se versiona para que el equipo lo revise y lo aplique; la descripción sale
de `segunlaia.scoring.menciones_bq` (una sola fuente) y un test falla si el
archivo y el generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import pathlib

from segunlaia.scoring import menciones_bq as B

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
ARCHIVO = pathlib.Path(__file__).with_name("2026-10-09_menciones_dudosa_tipo.sql")

_ENCABEZADO = """-- NO EJECUTADO. Clase de duda: `menciones` gana la columna
-- `dudosa_tipo` ('nombre_largo' | 'alias_compartido'; NULL sin duda). Lo aplica
-- una persona autorizada, en la sesion que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_menciones_dudosa_tipo.py` desde
-- `segunlaia.scoring.menciones_bq`; `tests/scoring/test_dudosa_tipo.py` falla
-- si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_tipo
--
-- ORDEN: DESPUES de 2026-10-08_menciones_dudosa_por.sql (o junto con el, en la
-- misma sesion) y ANTES de poblar con `alias-v6`, que escribe las dos
-- columnas y falla antes de cargar nada si falta alguna. `alias-v4` y
-- `alias-v5` no nombran ninguna: NO lo necesitan. La vista
-- 2026-10-08_vista_dudosa_por.sql lee esta columna: aplicar la columna antes.
--
-- Columna NULLABLE nueva: no reescribe ni toca ninguna fila. Las existentes
-- quedan en NULL, que se lee como 'tipo desconocido' si dudosa_por no es NULL.
"""


def generar() -> str:
    d = B.DESCRIPCIONES_V6["dudosa_tipo"]
    assert '"""' not in d
    return (_ENCABEZADO
            + f"ALTER TABLE `{PROYECTO}.{DATASET}.{B.TABLA}`\n"
            + "  ADD COLUMN IF NOT EXISTS dudosa_tipo STRING\n"
            + f'  OPTIONS (description = """{d}""");\n')


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
