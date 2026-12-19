"""Genera `2026-10-23_dimension_marca_descripciones.sql`: las descripciones de
las columnas del margen de ruido de `dimension_marca`, que nombraban solo
`rec-f2` como fórmula de puesto estricto y ahora dicen «vis-f4; conf-f4 y
siguientes; rec-f2 y siguientes». **No ejecuta nada**: solo escribe el
archivo.

    PYTHONPATH=. python -m scripts.ddl.generar_descripciones_puesto_estricto

El texto sale de `segunlaia.scoring.indice_bq`; `tests/scoring/
test_sin_empates.py` falla si el archivo y el generador se desvían.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import pathlib

from segunlaia.scoring import indice_bq as I

PROYECTO = proyecto_gcp()
DATASET = "segunlaia"
ARCHIVO = pathlib.Path(__file__).with_name(
    "2026-10-23_dimension_marca_descripciones.sql")

#: Columnas cuya descripción nombra las fórmulas de puesto estricto.
DESCRITAS = ("confianza_umbral", "posicion_categoria", "empatada_con",
             "umbral_empate_categoria", "sensibilidad_alta",
             "factor_sensibilidad")

_ENCABEZADO = f"""-- NO EJECUTADO. `{I.TABLA_COMPARABLE}`: descripciones de las columnas del
-- margen de ruido (puesto estricto: vis-f4; conf-f4 y siguientes; rec-f2 y
-- siguientes). Lo aplica el operador con autorización.
--
-- Generado por `scripts/ddl/generar_descripciones_puesto_estricto.py` desde
-- `segunlaia.scoring.indice_bq`. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_descripciones_puesto_estricto
--
-- Solo metadatos: no reescribe ni borra filas. Es UNA sentencia: BigQuery
-- limita las actualizaciones seguidas de una tabla. Se puede repetir.
--
-- Despues:
--   SELECT column_name, description
--   FROM `{PROYECTO}.{DATASET}.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS`
--   WHERE table_name = '{I.TABLA_COMPARABLE}'
--     AND column_name IN ({", ".join(f"'{c}'" for c in DESCRITAS)});
"""


def generar() -> str:
    tabla = f"`{PROYECTO}.{DATASET}.{I.TABLA_COMPARABLE}`"
    acciones = [
        f"ALTER COLUMN {c}\n  SET OPTIONS (description = "
        f"{I._lit(I.DESCRIPCIONES_COMPARABLE[c])})" for c in DESCRITAS]
    return (_ENCABEZADO + f"\nALTER TABLE {tabla}\n"
            + ",\n".join(acciones) + ";\n")


if __name__ == "__main__":
    ARCHIVO.write_text(generar(), encoding="utf-8")
    print(f"escrito {ARCHIVO} (no se ejecutó nada)")
