"""El proyecto de Google Cloud y el dataset de BigQuery contra los que corre todo.

No hay proyecto por omisión: cada quien replica con su propio proyecto y sus
propias claves. Si falta la variable, se falla con un mensaje que dice cuál
definir, en vez de escribir en (o leer de) un proyecto ajeno.

- `GCP_PROJECT`: el proyecto de Google Cloud (Cloud Run, Firestore, Firebase).
- `BQ_PROJECT`: el proyecto de BigQuery; si no está, se usa `GCP_PROJECT`.
- `BQ_DATASET`: el dataset; por omisión `segunlaia`.
"""
from __future__ import annotations

import os
from typing import Mapping

DATASET_POR_OMISION = "segunlaia"


class ConfiguracionFaltante(RuntimeError):
    """Falta una variable de entorno sin la cual no se sabe a qué proyecto ir."""


def _leer(nombre: str, env: Mapping[str, str] | None) -> str:
    for fuente in ((env,) if env is not None else ()) + (os.environ,):
        valor = (fuente.get(nombre) or "").strip()
        if valor:
            return valor
    return ""


def proyecto_gcp(env: Mapping[str, str] | None = None) -> str:
    """El proyecto de Google Cloud. Falla si `GCP_PROJECT` no está definido."""
    valor = _leer("GCP_PROJECT", env)
    if not valor:
        raise ConfiguracionFaltante(
            "Falta GCP_PROJECT: defina el proyecto de Google Cloud contra el "
            "que corre esto (ver .env.example).")
    return valor


def proyecto_bq(env: Mapping[str, str] | None = None) -> str:
    """El proyecto de BigQuery: `BQ_PROJECT`, o `GCP_PROJECT` si no está."""
    valor = _leer("BQ_PROJECT", env) or _leer("GCP_PROJECT", env)
    if not valor:
        raise ConfiguracionFaltante(
            "Faltan BQ_PROJECT y GCP_PROJECT: defina al menos uno con el "
            "proyecto de BigQuery (ver .env.example).")
    return valor


def dataset_bq(env: Mapping[str, str] | None = None) -> str:
    """El dataset de BigQuery: `BQ_DATASET`, o `segunlaia` si no está."""
    return _leer("BQ_DATASET", env) or DATASET_POR_OMISION
