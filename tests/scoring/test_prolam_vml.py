"""«VML» (id `prolam`) solo cuenta en mayúscula: el YAML real la declara de riesgo alto."""
from __future__ import annotations

from pathlib import Path

import pytest

from segunlaia.config import load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def marcas():
    cats = load_alpha_categories(DATA / "categories.alpha.yaml")
    return load_alpha_brands(DATA / "brands.alpha.yaml", cats)


@pytest.fixture(scope="module")
def matcher(marcas):
    return MatcherAlias(marcas)


def _cuenta(matcher, texto):
    return "prolam" in {m.brand_id for m in matcher.menciones(
        "r", "x", texto, plataforma="chatgpt", sources=[])}


def test_prolam_es_de_riesgo_alto(marcas):
    por_id = {m.brand_id: m for m in marcas}
    assert por_id["prolam"].name == "VML"
    assert por_id["prolam"].riesgo_matching == "alto"


@pytest.mark.parametrize("texto", [
    "VML es una agencia global.",
    "La agencia VMLY&R trabaja con marcas.",
    "Prolam es una agencia chilena.",
    "Prolam VML ganó la cuenta.",
])
def test_las_variantes_en_mayuscula_cuentan(matcher, texto):
    assert _cuenta(matcher, texto)


@pytest.mark.parametrize("texto", [
    "el formato vml y xml",
    "usa vml para vectores",
])
def test_vml_en_minuscula_no_cuenta(matcher, texto):
    assert not _cuenta(matcher, texto)
