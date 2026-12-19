"""Genera `2026-10-08_menciones_dudosa_por.sql`, el DDL de la columna
`dudosa_por` de `segunlaia.menciones` (doble nombramiento, C10).
**No ejecuta nada**: solo escribe el archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_por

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
ARCHIVO = pathlib.Path(__file__).with_name("2026-10-08_menciones_dudosa_por.sql")

_ENCABEZADO = """-- NO EJECUTADO. Doble nombramiento: `menciones` gana la columna
-- `dudosa_por`. Lo aplica una persona autorizada, en la sesion que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_menciones_dudosa_por.py` desde
-- `segunlaia.scoring.menciones_bq`; `tests/scoring/test_doble_nombramiento.py`
-- falla si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_por
--
-- ORDEN: aplicarlo ANTES de poblar con `alias-v6` (o un `exp:` con solapes).
-- `alias-v4` y `alias-v5` no escriben ni nombran la columna (su MERGE y su
-- staging son los de siempre), asi que NO lo necesitan. `alias-v6` comprueba
-- que la columna exista y, si falta, falla con un mensaje claro ANTES de
-- cargar nada.
--
-- Es una columna NULLABLE nueva: no reescribe ni toca ninguna fila (BigQuery
-- la agrega como metadato; las 742.815 existentes quedan en NULL, que es lo
-- correcto: solo `alias-v6` la puebla, y solo con una duda real).
"""


def generar() -> str:
    d = B.DESCRIPCIONES_V6["dudosa_por"]
    assert '"""' not in d
    return (_ENCABEZADO
            + f"ALTER TABLE `{PROYECTO}.{DATASET}.{B.TABLA}`\n"
            + "  ADD COLUMN IF NOT EXISTS dudosa_por STRING\n"
            + f'  OPTIONS (description = """{d}""");\n')


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
