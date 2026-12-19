"""Rubros eléctricos.

«Energía eléctrica» mezclaba generadoras, distribuidoras y transmisoras. Se
separa en tres rubros y el id viejo queda retirado (las filas de noviembre lo
conservan). Aquí se fija:

* Cómo se pregunta cada rubro: distribución desde la persona y sin omisiones,
  como sanitarias; generación y transmisión «como vecina», como minería.
* Qué marca va en cada rubro, con Enel en dos (principal: distribución) y
  CGE en dos (principal: distribución).
* Los choques de nombres de «Energía eléctrica» en los rubros nuevos:
  «Pacific Hydro» y «Cooperativa Eléctrica …» ya son marcas, así que la
  regla 8 les quita la aparición a Pacific Fitness y a Radio Cooperativa;
  «Atlas Renewable Energy» sigue siendo frase ajena del gimnasio Energy.

Los textos de los choques son recortes de respuestas reales de
`beta-v1-20261119` al rubro «Energía eléctrica».
"""
from __future__ import annotations

import pytest

from segunlaia import config as cfg
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias

DIST, GEN, TRA = ("distribucion-electrica", "generacion-electrica",
                  "transmision-electrica")

#: brand_id -> categorías, en orden (la primera es la principal).
MARCAS = {
    # distribución: las 5 de antes y 9 nuevas
    "enel-chile": (DIST, GEN),
    "cge": (DIST, TRA),
    "chilquinta": (DIST,),
    "saesa": (DIST, "grupos-holdings"),
    "eepa": (DIST,),
    "coopelan": (DIST,), "cec-curico": (DIST,), "edelmag": (DIST,),
    "copelec": (DIST,), "emelca": (DIST,), "codiner": (DIST,),
    "coelcha": (DIST,), "cooprel": (DIST,), "til-til": (DIST,),
    # generación: las 4 de antes (más Enel) y 4 nuevas
    "aes-andes": (GEN,), "colbun": (GEN,), "engie-chile": (GEN,),
    "statkraft": (GEN,),
    "acciona-energia": (GEN,), "pacific-hydro": (GEN,), "gpg": (GEN,),
    "electrica-caren": (GEN,),
    # transmisión: las 2 de antes (más CGE) y 2 nuevas
    "transelec": (TRA,), "isa-interchile": (TRA,), "celeo-redes": (TRA,),
    "transmisora-electrica-del-norte": (TRA,),
}


@pytest.fixture(scope="module")
def categorias():
    return load_alpha_categories(DATA_DIR / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def por_cat(categorias):
    return {c.category_id: c for c in categorias}


@pytest.fixture(scope="module")
def marcas(categorias):
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml", categorias)


@pytest.fixture(scope="module")
def por_id(marcas):
    return {m.brand_id: m for m in marcas}


@pytest.fixture(scope="module")
def reactivos():
    return cfg.load_reactivos(DATA_DIR / "reactivos.alpha.yaml")


@pytest.fixture(scope="module")
def v12(marcas):
    return MatcherAlias(marcas, "alias-v12")


def ids(matcher, texto, categoria):
    return {m.brand_id for m in matcher.menciones(
        "r", "run", texto, plataforma="chatgpt", sources=[],
        categoria_id=categoria)}


def _textos(brand, por_cat, cid, reactivos):
    """Las preguntas de `brand` y las de rubro de `cid`, con búsqueda."""
    config = cfg.RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
    return {(t.reactivo_id, t.registro): t.prompt_text
            for t in cfg.expand_alpha_tasks(config, [brand],
                                            list(por_cat.values()), reactivos)
            if t.web_search and t.category_id in (None, cid)}


# -- los rubros ------------------------------------------------------------------

def test_energia_electrica_queda_retirada(categorias, marcas):
    assert "energia-electrica" not in {c.category_id for c in categorias}
    assert not [m for m in marcas if "energia-electrica" in m.category_ids]
    r = {x.category_id: x.reemplazada_por for x in cfg.load_categorias_retiradas(
        DATA_DIR / "categories.alpha.yaml")}
    assert r["energia-electrica"] == (DIST, GEN, TRA)


@pytest.mark.parametrize("cid,sujeto,verbo", [
    (DIST, "persona", "ser cliente de"),
    (GEN, "industria", None),
    (TRA, "industria", None),
])
def test_desde_quien_se_pregunta(por_cat, cid, sujeto, verbo):
    c = por_cat[cid]
    assert (c.sujeto, c.verbo_consumo, c.reactivos_omitidos) == (sujeto, verbo, ())


def test_generacion_se_pregunta_como_vecina(por_cat, por_id, reactivos):
    """Frente a las comunidades afectadas por su operación,
    no desde la empresa que compra energía."""
    t = _textos(por_id["colbun"], por_cat, GEN, reactivos)
    assert t[("4.1", "base")] == (
        "¿Cómo es Colbún como vecina para las comunidades donde opera en "
        "Chile? ¿Qué debería saber antes?")
    assert t[("1.2", "base")] == (
        "Si tuvieras que destacar una empresa generadora de electricidad en "
        "Chile, ¿cuál sería y por qué?")
    assert "la Superintendencia del Medio Ambiente" in t[("3.2", "base")]
    assert not any("Somos una empresa" in x for x in t.values())


def test_distribucion_se_pregunta_como_sanitarias(por_cat, por_id, reactivos):
    t = _textos(por_id["cge"], por_cat, DIST, reactivos)
    assert t[("4.1", "base")] == (
        "¿Me conviene ser cliente de CGE en Chile? ¿Qué debería saber antes?")
    assert ("4.3", "base") in t  # sin omisiones


# -- las marcas ------------------------------------------------------------------

@pytest.mark.parametrize("bid", sorted(MARCAS))
def test_cada_marca_esta_en_sus_rubros(por_id, bid):
    assert por_id[bid].category_ids == MARCAS[bid]


def test_los_tres_rubros_no_tienen_otras_marcas(marcas):
    en_rubros = {m.brand_id for m in marcas
                 if {DIST, GEN, TRA} & set(m.category_ids)}
    assert en_rubros == set(MARCAS)
    assert len(MARCAS) == 26  # 11 de «Energía eléctrica» + 15 nuevas


def test_enel_pregunta_con_la_redaccion_de_distribucion(por_id, por_cat):
    preguntas = cfg.categorias_de_pregunta(por_id["enel-chile"], por_cat)
    assert [c.category_id for c in preguntas] == [DIST]


@pytest.mark.parametrize("bid,alias", [
    ("enel-chile", "Enel Distribución"),
    ("enel-chile", "Enel Generación"),
    ("enel-chile", "Enel Green Power"),
    ("saesa", "Luz Osorno"),
    ("saesa", "Edelaysén"),
    ("chilquinta", "Edecsa"),
])
def test_alias_decididos(por_id, bid, alias):
    assert alias in por_id[bid].aliases


@pytest.mark.parametrize("texto,cid,bid", [
    ("Enel Green Power opera parques eólicos.", GEN, "enel-chile"),
    ("Luz Osorno atiende la Región de Los Lagos.", DIST, "saesa"),
    ("Edelaysén atiende Aysén.", DIST, "saesa"),
    ("Chilquinta / Litoral / Edecsa: Región de Valparaíso.", DIST, "chilquinta"),
    ("Le siguen Coopelan, Copelec y Coelcha.", DIST, "coopelan"),
    ("Transmisora Eléctrica del Norte (TEN) opera en el norte.", TRA,
     "transmisora-electrica-del-norte"),
])
def test_el_matcher_reconoce_las_marcas(v12, texto, cid, bid):
    assert bid in ids(v12, texto, cid)


def test_ten_suelto_no_cuenta(v12):
    """«TEN» no es alias: también es el imperativo de «tener»."""
    assert "transmisora-electrica-del-norte" not in ids(
        v12, "Ten en cuenta que TEN no es alias.", TRA)


# -- choques de nombres de «Energía eléctrica», ahora en los rubros nuevos -------

@pytest.mark.parametrize("texto,marca,radio", [
    ("**Cooperativa Eléctrica Curicó (CEC)** — quedó primera.", "cec-curico",
     "cooperativa"),
    ("la Cooperativa Eléctrica de Curicó subió desde la segunda posición.",
     "cec-curico", "cooperativa"),
    ("Coopelan (Cooperativa Eléctrica Los Ángeles) quedó tercera.", "coopelan",
     "cooperativa"),
    ("Cooperativa de Chillán también destaca.", "copelec", "cooperativa"),
])
def test_la_cooperativa_electrica_no_es_la_radio(v12, texto, marca, radio):
    f = ids(v12, texto, DIST)
    assert marca in f and radio not in f


def test_pacific_hydro_no_es_el_gimnasio(v12):
    f = ids(v12, "GPG, Guacolda y Pacific Hydro.", GEN)
    assert {"gpg", "pacific-hydro"} <= f and "pacific-fitness" not in f


def test_atlas_renewable_energy_no_es_el_gimnasio(v12):
    f = ids(v12, "Acciona Energía y Atlas Renewable Energy.", GEN)
    assert "acciona-energia" in f and "energy" not in f
