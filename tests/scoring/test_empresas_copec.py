"""Empresas Copec y la hija en el nombre de su madre, en el matcher, sobre el YAML REAL.

Empresas Copec reemplaza a Grupo Angelini como madre de Abastible, Arauco y
Copec; su nombre deja de ser alias de `copec` (el alias del holding
va a la madre) y «Grupo Angelini» pasa a ser alias de la madre (como
«Grupo Luksic» con Quiñenco). Con `alias-v7` eso significa:

* «Empresas Copec» en un texto acredita SOLO a `empresas-copec`: el tramo
  «Copec» queda contenido estrictamente en él y la regla 8 lo suprime;
* «Combustibles Copec» sigue siendo de `copec`;
* «Empresas Copec» y además «Copec» suelto en la misma respuesta: `copec`
  existe y NO queda dudosa (su nombre dentro del nombre de su madre
  directa); en `alias-v6` quedaba dudosa por nombre largo (regla 9).

Vistos fallar antes del cambio de datos y del matcher. Sin BigQuery.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from segunlaia.config import load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import TIPO_NOMBRE_LARGO, MatcherAlias

DATA = Path(__file__).resolve().parents[2] / "data"
PLAT = "chatgpt"
COMBUSTIBLES = "estaciones-servicio"  # era combustibles-gas en la v1


@pytest.fixture(scope="module")
def marcas():
    cats = load_alpha_categories(DATA / "categories.alpha.yaml")
    return load_alpha_brands(DATA / "brands.alpha.yaml", cats)


@pytest.fixture(scope="module")
def matcher(marcas):
    return MatcherAlias(marcas, "alias-v7")


def filas(matcher, texto, categoria_id=COMBUSTIBLES):
    return {m.brand_id: m for m in matcher.menciones(
        "r", "x", texto, plataforma=PLAT, categoria_id=categoria_id)}


def test_la_jerarquia_de_empresas_copec(marcas):
    por_id = {m.brand_id: m for m in marcas}
    assert "grupo-angelini" not in por_id
    madre = por_id["empresas-copec"]
    assert madre.name == "Empresas Copec"
    assert madre.aliases == ["Grupo Angelini"]
    assert madre.category_ids == ("grupos-holdings",)
    assert madre.marca_madre is None
    hijas = sorted(m.brand_id for m in marcas
                   if m.marca_madre == "empresas-copec")
    assert hijas == ["abastible", "arauco", "copec"]
    assert "Empresas Copec" not in por_id["copec"].aliases
    assert "Combustibles Copec" in por_id["copec"].aliases


def test_los_pares_de_dec_144_en_el_universo(matcher):
    """Hija cuyo nombre está, como palabra, en el nombre de su madre directa."""
    assert matcher.hija_en_madre == {
        "aramco-chile": ("saudi-aramco", "aramco", "saudi aramco"),
        "copec": ("empresas-copec", "copec", "empresas copec"),
        "falabella": ("grupo-falabella", "falabella", "grupo falabella"),
        "lucchetti": ("tresmontes-lucchetti", "lucchetti", "tresmontes lucchetti"),
        "turbus": ("grupo-turbus", "turbus", "grupo turbus"),
    }


@pytest.mark.parametrize("categoria", [COMBUSTIBLES, "forestal-celulosa", None])
def test_empresas_copec_acredita_solo_al_holding(matcher, categoria):
    r = filas(matcher, "Empresas Copec reportó utilidades récord.", categoria)
    assert list(r) == ["empresas-copec"]
    assert r["empresas-copec"].mencion == "Empresas Copec"
    assert r["empresas-copec"].pos_char == 1
    assert r["empresas-copec"].dudosa_por is None


def test_grupo_angelini_acredita_al_holding(matcher):
    r = filas(matcher, "El Grupo Angelini controla la forestal.",
              "forestal-celulosa")
    assert list(r) == ["empresas-copec"]
    assert r["empresas-copec"].mencion == "Grupo Angelini"


def test_combustibles_copec_sigue_siendo_de_copec(matcher):
    r = filas(matcher, "Combustibles Copec abrió una estación.")
    assert list(r) == ["copec"]
    assert r["copec"].mencion == "Combustibles Copec"
    assert r["copec"].dudosa_por is None


def test_copec_suelta_sigue_siendo_de_copec(matcher):
    r = filas(matcher, "Copec tiene la red más grande del país.")
    assert list(r) == ["copec"]
    assert r["copec"].dudosa_por is None


def test_holding_y_copec_suelta_no_dejan_a_copec_dudosa(matcher):
    """el caso medido: «Abastible, filial de Empresas Copec» y Copec
    nombrada suelta en la misma respuesta de combustibles."""
    texto = "Copec abrió 20 estaciones. Abastible es filial de Empresas Copec."
    r = filas(matcher, texto)
    assert sorted(r) == ["abastible", "copec", "empresas-copec"]
    assert all(x.dudosa_por is None and x.dudosa_tipo is None
               for x in r.values())
    # La fila de copec sale de su aparición suelta, no de la del holding.
    assert r["copec"].mencion == "Copec"
    assert r["copec"].pos_char == 1
    assert r["copec"].veces == 1


def test_en_v6_el_mismo_texto_deja_a_copec_dudosa(marcas):
    """Lo que cambia `alias-v7`, fijado del lado de `alias-v6`."""
    texto = "Copec abrió 20 estaciones. Abastible es filial de Empresas Copec."
    r = filas(MatcherAlias(marcas, "alias-v6"), texto)
    assert r["copec"].dudosa_por == "empresas-copec"
    assert r["copec"].dudosa_tipo == TIPO_NOMBRE_LARGO


def test_holding_y_hijas_por_nombre_propio_son_filas_separadas(matcher):
    r = filas(matcher, "Empresas Copec controla Abastible y Arauco.")
    assert sorted(r) == ["abastible", "arauco", "empresas-copec"]
    assert all(x.dudosa_por is None for x in r.values())


def test_el_rotulo_lleva_la_huella_del_universo_nuevo(matcher):
    from tests.test_multicategoria_madre import HUELLA_VIGENTE
    assert matcher.matcher_version == f"alias-v7+{HUELLA_VIGENTE}"
