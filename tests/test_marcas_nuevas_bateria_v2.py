"""Las 22 marcas que la batería v2 sumó al universo.

Tres cosas: cada marca está donde el equipo la quiso y con el tipo de entidad
decidido; ningún nombre ni alias nuevo choca con otra marca de la MISMA
categoría (un choque mueve un ranking, C9); y el matcher las reconoce como
las nombran las IA en Chile sin tomar palabras comunes («mundo», «ideal»,
«security»).
"""
from __future__ import annotations

from collections import defaultdict

import pytest

from tests.marcas_bateria_v2 import MARCAS_BATERIA_V2
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias, config_de_version
from segunlaia.scoring.menciones import MATCHER_VERSION

#: brand_id -> (categoría, tipo_entidad, marca_madre)
NUEVAS = {
    "mayorista-10": ("supermercados", "empresa", "smu"),
    "central-mayorista": ("supermercados", "empresa", "walmart"),
    "erbi": ("supermercados", "empresa", None),
    "mundo": ("telecomunicaciones", "empresa", None),
    "virgin-mobile": ("telecomunicaciones", "empresa", None),
    "starlink": ("telecomunicaciones", "empresa", None),
    "directv": ("telecomunicaciones", "empresa", None),
    "cial-alimentos": ("alimentos", "empresa", None),
    "ideal": ("alimentos", "empresa", None),
    "mall-paseo-costanera": ("centros-comerciales", "empresa", None),
    "casacostanera": ("centros-comerciales", "empresa", None),
    "mall-sport": ("centros-comerciales", "empresa", None),
    "chubb": ("seguros", "empresa", None),
    "bnp-paribas-cardif": ("seguros", "empresa", None),
    "reale-seguros": ("seguros", "empresa", None),
    "banco-security": ("banca", "empresa", "grupo-matte"),
    "banco-internacional": ("banca", "empresa", None),
    "clinica-sanatorio-aleman": ("clinicas", "empresa", None),
    "clinica-ciudad-del-mar": ("clinicas", "empresa", "empresas-banmedica"),
    "universidad-austral-de-chile": ("universidades", "sin_fines_de_lucro", None),
    "universidad-de-la-frontera": ("universidades", "sin_fines_de_lucro", None),
    "redfarma": ("farmacias", "empresa", None),
}

#: Palabras sueltas que NO pueden ser nombre ni alias de una marca nueva.
PROHIBIDAS_SUELTAS = {"mundo", "ideal", "security", "internacional", "cial",
                      "austral", "frontera", "costanera", "sport", "mayorista"}


@pytest.fixture(scope="module")
def categorias():
    return load_alpha_categories(DATA_DIR / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def marcas(categorias):
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml", categorias)


@pytest.fixture(scope="module")
def por_id(marcas):
    return {m.brand_id: m for m in marcas}


@pytest.fixture(scope="module")
def matcher(marcas):
    return MatcherAlias(marcas, MATCHER_VERSION)


def test_son_22_y_estan_todas(por_id):
    assert len(NUEVAS) == 22
    assert set(NUEVAS) == MARCAS_BATERIA_V2
    assert not set(NUEVAS) - set(por_id)


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_categoria_tipo_y_madre(por_id, bid):
    cat, tipo, madre = NUEVAS[bid]
    m = por_id[bid]
    assert m.category_ids == (cat,)
    assert m.tipo_entidad == tipo
    assert m.marca_madre == madre


def test_toda_universidad_nueva_es_sin_fines_de_lucro_como_las_demas(por_id):
    """Misma regla que `test_toda_universidad_es_sin_fines_de_lucro`: también
    las estatales (la de La Frontera, como la de Chile y la de Santiago)."""
    assert por_id["universidad-de-chile"].tipo_entidad == "sin_fines_de_lucro"
    assert por_id["universidad-de-la-frontera"].tipo_entidad == \
        por_id["universidad-de-chile"].tipo_entidad


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_ninguna_variante_es_una_palabra_comun_suelta(por_id, bid):
    m = por_id[bid]
    for v in [m.name, *m.aliases]:
        assert v.casefold() not in PROHIBIDAS_SUELTAS or v == m.name, (bid, v)
    # El nombre mismo solo puede ser una palabra común si la marca es de riesgo
    # alto (R1 exige mayúscula inicial en el tramo).
    if m.name.casefold() in PROHIBIDAS_SUELTAS:
        assert m.riesgo_matching == "alto", bid


def test_ningun_nombre_o_alias_choca_con_otra_marca_de_la_misma_categoria(
        marcas):
    """C9: un alias que colisiona en la misma categoría no se agrega."""
    por_cat = defaultdict(lambda: defaultdict(set))
    for m in marcas:
        for c in m.category_ids:
            for v in [m.name, *m.aliases]:
                por_cat[c][v.casefold()].add(m.brand_id)
    nuevas = set(NUEVAS)
    choques = [(c, v, sorted(ids)) for c, d in por_cat.items()
               for v, ids in d.items() if len(ids) > 1 and ids & nuevas]
    assert not choques, choques


def _ids(matcher, texto, categoria):
    ms = matcher.menciones("r", "run", texto, plataforma="chatgpt",
                           sources=[], categoria_id=categoria)
    return {m.brand_id for m in ms}


@pytest.mark.parametrize("texto,categoria,esperadas", [
    ("Los operadores son Movistar, Mundo y WOM.", "telecomunicaciones",
     {"mundo", "movistar", "wom"}),
    ("**Mundo Pacífico** crece en fibra; también Virgin Mobile y Starlink.",
     "telecomunicaciones", {"mundo", "virgin-mobile", "starlink"}),
    ("DIRECTV y DirecTV Chile ofrecen TV satelital.", "telecomunicaciones",
     {"directv"}),
    ("Mayorista 10 (SMU) y Central Mayorista (Walmart).", "supermercados",
     {"mayorista-10", "central-mayorista"}),
    ("Erbi opera en la Región Metropolitana.", "supermercados", {"erbi"}),
    ("Cial Alimentos y Panadería Ideal (Grupo Bimbo).", "alimentos",
     {"cial-alimentos", "ideal"}),
    ("Casacostanera, Mall Paseo Costanera y Mall Sport.",
     "centros-comerciales",
     {"casacostanera", "mall-paseo-costanera", "mall-sport"}),
    ("Casa Costanera y Paseo Costanera.", "centros-comerciales",
     {"casacostanera", "mall-paseo-costanera"}),
    ("Chubb Seguros, BNP Paribas Cardif y Reale Seguros.", "seguros",
     {"chubb", "bnp-paribas-cardif", "reale-seguros"}),
    ("Cardif y Reale Chile.", "seguros", {"bnp-paribas-cardif", "reale-seguros"}),
    ("Banco Security, Banco Internacional y Banco BICE.", "banca",
     {"banco-security", "banco-internacional", "bice"}),
    ("La Clínica Sanatorio Alemán y la Clínica Ciudad del Mar.", "clinicas",
     {"clinica-sanatorio-aleman", "clinica-ciudad-del-mar"}),
    ("El Sanatorio Alemán de Concepción.", "clinicas",
     {"clinica-sanatorio-aleman"}),
    ("La UACh y la UFRO lideran en regiones.", "universidades",
     {"universidad-austral-de-chile", "universidad-de-la-frontera"}),
    ("Universidad de La Frontera y Universidad Austral de Chile.",
     "universidades",
     {"universidad-austral-de-chile", "universidad-de-la-frontera"}),
    ("Redfarma agrupa farmacias independientes.", "farmacias", {"redfarma"}),
])
def test_el_matcher_las_reconoce(matcher, texto, categoria, esperadas):
    assert esperadas <= _ids(matcher, texto, categoria)


@pytest.mark.parametrize("texto,categoria,prohibida", [
    ("El mundo digital cambia rápido y el mundo entero migra a la fibra.",
     "telecomunicaciones", "mundo"),
    ("Es lo ideal para quien compara precios.", "alimentos", "ideal"),
    ("La seguridad y el security officer del banco.", "banca", "banco-security"),
    ("Un banco internacional con presencia global.", "banca",
     "banco-internacional"),
    ("Una universidad austral con sedes en el sur.", "universidades",
     "universidad-austral-de-chile"),
    ("La frontera con Argentina y el mall del sport.", "centros-comerciales",
     "mall-sport"),
])
def test_el_matcher_no_toma_palabras_comunes(matcher, texto, categoria,
                                             prohibida):
    assert prohibida not in _ids(matcher, texto, categoria)


def test_banco_security_no_se_cuenta_como_bice_ni_al_reves(matcher):
    """«Grupo Security» es alias de `bice`; «Banco Security» es marca propia."""
    ids = _ids(matcher, "Banco Security opera aparte del Grupo Security.",
               "banca")
    assert ids == {"banco-security", "bice"}
    assert _ids(matcher, "El Grupo Security.", "banca") == {"bice"}


def test_los_otros_alias_con_costanera_no_se_cruzan(matcher):
    assert _ids(matcher, "Costanera Center, en Providencia.",
                "centros-comerciales") == {"cenco-malls"}


def test_la_cerveza_austral_cede_ante_la_universidad(matcher):
    ids = _ids(matcher, "La Universidad Austral de Chile, en Valdivia.",
               "universidades")
    assert "universidad-austral-de-chile" in ids
    assert "cerveza-austral" not in ids


def test_el_matcher_vigente_es_el_de_la_config(matcher):
    assert config_de_version(matcher.matcher_version) is not None


def test_banco_security_es_del_grupo_de_bice_y_marca_aparte(por_id):
    """Misma pertenencia que `bice`: madre `grupo-matte`, grupo «Grupo Matte»."""
    bs, bice = por_id["banco-security"], por_id["bice"]
    assert (bs.marca_madre, bs.grupo) == (bice.marca_madre, bice.grupo) == (
        "grupo-matte", "Grupo Matte")
    assert "Grupo Security" in bice.aliases and not bs.aliases


def test_clinica_sanatorio_aleman_recibe_las_preguntas_con_fines_de_lucro(
        por_id):
    """`empresa` no usa `texto_financiero_sfl`: tiene el texto financiero de
    las empresas, como el resto de las clínicas con fines de lucro."""
    from segunlaia.config import TIPOS_ENTIDAD_SOLIDEZ
    m = por_id["clinica-sanatorio-aleman"]
    assert m.tipo_entidad == "empresa"
    assert m.tipo_entidad not in TIPOS_ENTIDAD_SOLIDEZ
