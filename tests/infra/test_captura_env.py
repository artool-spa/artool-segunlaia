"""`infra/captura.env`: la configuración de la captura de la medición
publicada, versionada en el repositorio.

Vivía solo en el job de Cloud Run. Con los valores por omisión del código una
medición propia no es la publicada: `API_TEMPERATURE` es `0` (ChatGPT y Claude
responden 400) y Copilot corre con el actor oficial, que devuelve 0 ítems.
"""
from __future__ import annotations

import pathlib

import pytest

from segunlaia import alpha_job
from segunlaia.providers.apify_provider import ACTORES_ALTERNATIVOS

RAIZ = pathlib.Path(__file__).resolve().parents[2]
ARCHIVO = RAIZ / "infra" / "captura.env"


def _leer() -> dict[str, str]:
    out = {}
    for linea in ARCHIVO.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        nombre, _, valor = linea.partition("=")
        out[nombre.strip()] = valor.strip()
    return out


@pytest.fixture(scope="module")
def env():
    return _leer()


def test_omite_la_temperatura(env):
    for p in ("chatgpt", "claude", "gemini", "perplexity"):
        assert alpha_job.temperatura_de(p, env) is None


def test_copilot_va_con_el_actor_que_responde_y_build_fijo(env):
    assert env["APIFY_ACTOR_COPILOT"] in ACTORES_ALTERNATIVOS["copilot"]
    assert env["APIFY_BUILD_COPILOT"]


def test_repeticiones_y_locale_de_la_medicion(env):
    assert alpha_job.repeticiones_de(env) == (3, 1)
    assert env["API_LOCALE"] == "cl"


def test_no_trae_claves_ni_proyecto(env):
    for nombre in env:
        assert not nombre.endswith(("_API_KEY", "_TOKEN")), nombre
    assert not {"GCP_PROJECT", "BQ_PROJECT", "BQ_DATASET", "RUN_ID"} & set(env)


def test_cada_variable_la_lee_la_captura(env):
    """Una variable que el job no lee sería una promesa falsa."""
    fuente = (RAIZ / "segunlaia" / "alpha_job.py").read_text(encoding="utf-8")
    for nombre in env:
        raiz = nombre.rsplit("_", 1)[0] + "_" if nombre.startswith("APIFY_") else nombre
        assert raiz in fuente, nombre
