"""Las 10 marcas que se sumaron al universo después de la batería v2: ocho
aerolíneas, la app de delivery Justo y el supermercado regional Cugat.

Tres cosas: cada marca está donde se la quiso y con su madre (solo Avianca la
tiene: Abra Group, como SKY); ningún nombre ni alias nuevo choca con otra marca
de la MISMA categoría; y el matcher las reconoce sin tomar palabras comunes
(«delta», «copa», «dap», «lo justo»).
"""
from __future__ import annotations

from collections import defaultdict

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MATCHER_VERSION, MatcherAlias

#: brand_id -> (categoría, marca_madre, riesgo_matching)
NUEVAS = {
    "aerovias-dap": ("aerolineas", None, "alto"),
    "aerolineas-argentinas": ("aerolineas", None, "bajo"),
    "copa-airlines": ("aerolineas", None, "bajo"),
    "american-airlines": ("aerolineas", None, "bajo"),
    "avianca": ("aerolineas", "abra-group", "bajo"),
    "iberia": ("aerolineas", None, "medio"),
    "air-france": ("aerolineas", None, "bajo"),
    "delta-air-lines": ("aerolineas", None, "bajo"),
    "justo": ("delivery", None, "alto"),
    "cugat": ("supermercados", None, "medio"),
}

#: Palabras sueltas que NO pueden ser alias de una marca nueva.
PROHIBIDAS_SUELTAS = {"delta", "copa", "american", "air", "justo",
                      "francia", "argentina"}


@pytest.fixture(scope="module")
def marcas():
    cats = load_alpha_categories(DATA_DIR / "categories.alpha.yaml")
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml", cats)


@pytest.fixture(scope="module")
def por_id(marcas):
    return {m.brand_id: m for m in marcas}


@pytest.fixture(scope="module")
def matcher(marcas):
    return MatcherAlias(marcas, MATCHER_VERSION)


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_categoria_madre_y_riesgo(por_id, bid):
    cat, madre, riesgo = NUEVAS[bid]
    m = por_id[bid]
    assert m.category_ids == (cat,)
    assert m.marca_madre == madre
    assert m.riesgo_matching == riesgo
    assert m.tipo_entidad == "empresa"


def test_avianca_es_del_mismo_grupo_que_sky(por_id):
    assert (por_id["avianca"].grupo, por_id["avianca"].marca_madre) == (
        por_id["sky-airline"].grupo, por_id["sky-airline"].marca_madre) == (
        "Abra Group", "abra-group")


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_ningun_alias_es_una_palabra_comun_suelta(por_id, bid):
    m = por_id[bid]
    for alias in m.aliases:
        assert alias.casefold() not in PROHIBIDAS_SUELTAS, (bid, alias)
    # Una variante que ES una palabra común (el nombre «Justo», la sigla «DAP»)
    # exige riesgo alto: R1 pide mayúscula en el tramo.
    for v in (m.name, *m.aliases):
        if v.casefold() in PROHIBIDAS_SUELTAS:
            assert m.riesgo_matching == "alto", (bid, v)


def test_ningun_nombre_o_alias_choca_con_otra_marca_de_la_misma_categoria(
        marcas):
    por_cat = defaultdict(lambda: defaultdict(set))
    for m in marcas:
        for c in m.category_ids:
            for v in [m.name, *m.aliases]:
                por_cat[c][v.casefold()].add(m.brand_id)
    choques = [(c, v, sorted(ids)) for c, d in por_cat.items()
               for v, ids in d.items() if len(ids) > 1 and ids & set(NUEVAS)]
    assert not choques, choques


def _ids(matcher, texto, categoria):
    ms = matcher.menciones("r", "run", texto, plataforma="chatgpt",
                           sources=[], categoria_id=categoria)
    return {m.brand_id for m in ms}


@pytest.mark.parametrize("texto,categoria,esperadas", [
    ("Aerovías DAP, Aerolíneas Argentinas, Copa Airlines, American Airlines, "
     "Avianca, Iberia, Air France y Delta Air Lines.", "aerolineas",
     set(NUEVAS) - {"justo", "cugat"}),
    ("DAP vuela a Punta Arenas; también Aerolineas Argentinas, Delta Airlines "
     "y AirFrance.", "aerolineas",
     {"aerovias-dap", "aerolineas-argentinas", "delta-air-lines",
      "air-france"}),
    ("Copa Airlines Chile conecta con Panamá.", "aerolineas",
     {"copa-airlines"}),
    ("Las apps: Justo, Rappi y PedidosYa.", "delivery", {"justo"}),
    ("Justo App y Justo Chile reparten supermercado.", "delivery", {"justo"}),
    ("Cugat y Supermercados Cugat.", "supermercados", {"cugat"}),
])
def test_el_matcher_las_reconoce(matcher, texto, categoria, esperadas):
    assert esperadas <= _ids(matcher, texto, categoria)


@pytest.mark.parametrize("texto,categoria,prohibida", [
    ("El dap como fertilizante.", "aerolineas", "aerovias-dap"),
    ("Una delta del río y el delta del Ebro.", "aerolineas", "delta-air-lines"),
    ("Una copa de vino y la copa del mundo.", "aerolineas", "copa-airlines"),
    ("Jugó American football en el aire de Francia.", "aerolineas",
     "american-airlines"),
    ("Es lo justo y necesario, y un precio justo.", "delivery", "justo"),
    ("Pidió justo ahora en la app.", "delivery", "justo"),
])
def test_el_matcher_no_toma_palabras_comunes(matcher, texto, categoria,
                                             prohibida):
    assert prohibida not in _ids(matcher, texto, categoria)


def test_los_nombres_no_se_cruzan_entre_las_marcas_nuevas(matcher):
    """Air France no es Delta, ni American, ni Aerolíneas Argentinas."""
    assert _ids(matcher, "Air France.", "aerolineas") == {"air-france"}
    assert _ids(matcher, "Delta Air Lines.", "aerolineas") == {
        "delta-air-lines"}
    assert _ids(matcher, "American Airlines.", "aerolineas") == {
        "american-airlines"}
