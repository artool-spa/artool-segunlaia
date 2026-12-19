"""Sobre el YAML REAL: Quillayes y Surlat son una sola marca, y
«Cenco Costanera» es alias de Cenco Malls.

Nacen verdes salvo lo marcado: se escriben contra el YAML ya cambiado. Los
tests que fijan la huella o el conteo de marcas (476, u-bb8ab51319ab) NO se
tocan acá: los actualiza quien cierre la generación (ver el PR).
"""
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
    return MatcherAlias(marcas, "alias-v7")


def _ids(matcher, texto, categoria):
    return {m.brand_id for m in matcher.menciones(
        "r", "x", texto, plataforma="chatgpt", categoria_id=categoria)}


def test_quedan_una_sola_marca_y_surlat_se_retira(marcas):
    por_id = {m.brand_id: m for m in marcas}
    assert "surlat" not in por_id
    q = por_id["quillayes"]
    assert q.name == "Quillayes Surlat"
    assert sorted(q.aliases) == ["Quillayes", "Surlat"]
    assert q.category_ids == ("lacteos",)


def test_ninguna_marca_cita_a_surlat(marcas):
    assert not [m.brand_id for m in marcas if m.marca_madre == "surlat"]
    assert not [m.brand_id for m in marcas if m.grupo == "Surlat"]


@pytest.mark.parametrize("texto", [
    "Quillayes es una marca de leche.", "Prefiero Surlat.",
    "Quillayes Surlat lidera el sur."])
def test_cada_forma_acredita_a_quillayes(matcher, texto):
    assert _ids(matcher, texto, "lacteos") == {"quillayes"}


def test_cenco_costanera_calza_para_cenco_malls(matcher):
    assert "cenco-malls" in _ids(
        matcher, "Visité Cenco Costanera el sábado.", "centros-comerciales")


def test_paz_suelto_no_es_alias_de_paz_corp(marcas):
    paz = next(m for m in marcas if m.brand_id == "paz-corp")
    assert sorted(paz.aliases) == ["Inmobiliaria Paz", "Paz Corp"]
