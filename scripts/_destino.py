"""El proyecto y el dataset donde corre un script del pipeline: del entorno, sin omisión.

`segunlaia/entorno.py` resuelve `BQ_PROJECT` (o `GCP_PROJECT`) y `BQ_DATASET`, y
cuando faltan devuelve el proyecto anterior (`mi-proyecto`): eso conviene a
un servicio ya desplegado, pero no a un script que se corre a mano. Un script
del pipeline que se lanza sin las variables y cae en el proyecto anterior lee y
ESCRIBE en producción sin que nadie lo haya decidido. Aquí falta la variable y
el script se detiene antes de abrir ningún cliente.

Se importa al cargar el módulo del script (`PROJECT, DATASET = destino()`), no
en `main()`: así ningún camino llega a una consulta sin haber pasado por aquí,
tampoco el de un script que importa las constantes de otro. Los tests lo
declaran en `tests/conftest.py`.
"""
from __future__ import annotations

import os
from typing import Mapping

from segunlaia import entorno


class DestinoSinDeclarar(SystemExit):
    """Falta `BQ_PROJECT`/`GCP_PROJECT` o `BQ_DATASET`: el script no arranca."""


def _falta(que: str, variables: str) -> DestinoSinDeclarar:
    return DestinoSinDeclarar(
        f"falta {que}: declara {variables} en el entorno (los scripts del "
        "pipeline no tienen proyecto ni dataset por omisión, para no escribir "
        "en uno que nadie eligió). Ejemplo: "
        "BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.<nombre>")


def proyecto(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    v = entorno._leer(env, "BQ_PROJECT", "GCP_PROJECT")
    if not v:
        raise _falta("el proyecto de GCP", "BQ_PROJECT (o GCP_PROJECT)")
    return v


def dataset(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    v = entorno._leer(env, "BQ_DATASET")
    if not v:
        raise _falta("el dataset de BigQuery", "BQ_DATASET")
    return v


def destino(env: Mapping[str, str] | None = None) -> tuple[str, str]:
    """`(proyecto, dataset)`, ambos obligatorios."""
    return proyecto(env), dataset(env)
