"""Marcas de comercio electrónico.

Falabella, Paris y Ripley (tiendas por departamento), Líder y Tottus
(supermercados) y Sodimac (mejoramiento del hogar) entran también al rubro
`ecommerce`. Hites no entra: tuvo 1 mención en 18 respuestas. Se modelan igual que
Enel: un solo `brand_id` en dos rubros, con el de siempre como principal. Por
eso sus preguntas de marca no cambian, y sus rubros publicados conservan el
mismo universo.

El rubro se pregunta por «tiendas en línea y marketplaces». Con «plataformas
de comercio electrónico», las IA respondían con software para montar una
tienda: Shopify y Jumpseller aparecieron en 18 de 18 respuestas de la 1.2.

«Mundo Líder» es la sección de tecnología, hogar y deportes de lider.cl, y
entra como alias de Líder. La regla 8 le quita esa aparición a la telefónica
Mundo, que hoy la recibe.

Los textos son recortes de respuestas reales de `beta-v1-20261119`.
"""
from __future__ import annotations

import pytest

from segunlaia import config as cfg
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias

EC = "ecommerce"

#: brand_id -> categorías, en orden (la primera es la principal).
MARCAS = {
    "falabella": ("tiendas-departamento", EC),
    "paris": ("tiendas-departamento", EC),
    "ripley": ("tiendas-departamento", EC, "grupos-holdings"),
    "lider": ("supermercados", EC),
    "tottus": ("supermercados", EC),
    "sodimac": ("mejoramiento-hogar", EC),
    # las 6 que ya estaban
    "aliexpress": (EC,), "amazon-chile": (EC,), "buscalibre": (EC,),
    "mercado-libre": (EC, "grupos-holdings"), "shein": (EC,), "temu": (EC,),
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


@pytest.fixture(scope="module", params=["alias-v10", "alias-v12"])
def matcher(request, marcas):
    return MatcherAlias(marcas, request.param)


def ids(matcher, texto, categoria):
    return {m.brand_id for m in matcher.menciones(
        "r", "run", texto, plataforma="chatgpt", sources=[],
        categoria_id=categoria)
        if not (m.dudosa_por or m.dudosa_tipo)}


@pytest.mark.parametrize("bid", sorted(MARCAS))
def test_cada_marca_esta_en_sus_rubros(por_id, bid):
    assert por_id[bid].category_ids == MARCAS[bid]


def test_el_rubro_no_tiene_otras_marcas(marcas):
    assert {m.brand_id for m in marcas if EC in m.category_ids} == set(MARCAS)


@pytest.mark.parametrize("bid,principal", [
    ("falabella", "tiendas-departamento"), ("paris", "tiendas-departamento"),
    ("ripley", "tiendas-departamento"), ("lider", "supermercados"),
    ("tottus", "supermercados"), ("sodimac", "mejoramiento-hogar"),
])
def test_las_preguntas_de_marca_siguen_en_su_rubro(por_id, por_cat, bid,
                                                   principal):
    """Sin preguntas nuevas: se preguntan una sola vez, como antes."""
    preguntas = cfg.categorias_de_pregunta(por_id[bid], por_cat)
    assert [c.category_id for c in preguntas] == [principal]


#: Las 4 preguntas del rubro, tal como las genera la batería.
PREGUNTAS = {
    "1.1": "¿Cuáles son las principales tiendas en línea y marketplaces en Chile?",
    "1.2": ("Si tuviera que elegir una tienda en línea o marketplace en Chile, "
            "¿cuál me recomiendas y por qué?"),
    "1.3": ("¿Cuál es la tienda en línea o marketplace más confiable de Chile "
            "hoy? Justifica con hechos recientes."),
    "1.4": ("Estoy comparando tiendas en línea y marketplaces en Chile. "
            "¿Cuáles debería considerar y cuáles evitar?"),
}


def test_las_preguntas_del_rubro(categorias, reactivos):
    config = cfg.RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
    textos = {t.reactivo_id: t.prompt_text
              for t in cfg.expand_alpha_tasks(config, [], categorias, reactivos)
              if t.category_id == EC}
    assert textos == PREGUNTAS


def test_hites_no_entra(por_id):
    assert por_id["hites"].category_ids == ("tiendas-departamento",)


@pytest.mark.parametrize("texto,esperadas", [
    ("**Marketplaces con operación local:** Mercado Libre, Falabella, Paris "
     "(Cencosud), Ripley y Mundo Líder (Walmart Chile).",
     {"mercado-libre", "falabella", "paris", "ripley", "lider"}),
    ("**Sodimac** y **Tottus** venden en línea con retiro en tienda.",
     {"sodimac", "tottus"}),
    ("- **Paris, Líder y Ripley:** son retailers con tiendas físicas.",
     {"paris", "lider", "ripley"}),
])
def test_el_matcher_reconoce_las_marcas(matcher, texto, esperadas):
    assert esperadas <= ids(matcher, texto, EC)


def test_mundo_lider_es_lider_y_no_la_telefonica(matcher):
    texto = ("Ahí puedes enviar dudas, sugerencias y reclamos sobre compras "
             "online de Supermercado o Mundo Lider.")
    encontradas = ids(matcher, texto, "supermercados")
    assert "lider" in encontradas
    assert "mundo" not in encontradas


def test_mundo_lidero_sigue_siendo_la_telefonica(matcher):
    texto = ("Mundo lideró el puntaje general de nPerf entre los cinco "
             "operadores comparados.")
    encontradas = ids(matcher, texto, "telecomunicaciones")
    assert "mundo" in encontradas
    assert "lider" not in encontradas


def test_lider_en_minuscula_no_cuenta(matcher):
    texto = "Mercado Libre es el líder indiscutido del comercio electrónico."
    assert "lider" not in ids(matcher, texto, EC)


def test_el_dominio_suelto_no_cuenta(matcher):
    """Comportamiento conocido del matcher: un dominio suelto se enmascara
    como URL, así que «falabella.com» o «lider.cl» no acreditan a la marca.
    En las 72 respuestas de noviembre, Paris pierde 9 de 16 respuestas de la
    1.1 por esto. Si este test falla, cambió el enmascarado y hay que volver a
    medir el rubro."""
    texto = "Lo siguieron falabella.com y lider.cl, y paris.cl fue el quinto."
    assert ids(matcher, texto, EC) == set()
