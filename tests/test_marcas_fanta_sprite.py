"""Fanta y Sprite como marcas del universo, medidas aparte de Coca-Cola.

Cuatro cosas: las dos están en «Bebidas y cervezas», son preguntables y no
cuelgan de Coca-Cola en el árbol de `marca_madre` (Coca-Cola no es madre:
no está en «Grupos o Holdings»); ninguna variante choca con otra marca de la
misma categoría; el matcher las reconoce; y no las confunde con palabras
que las contienen o que se escriben igual: «Fanta» no sale de
«Fantasilandia» ni de «fantasía», y «sprite» en minúscula (el término de
videojuegos y CSS) no cuenta, porque Sprite es de riesgo alto y R1 pide
mayúscula.
"""
from __future__ import annotations

from collections import defaultdict

import pytest

from segunlaia import config as cfg
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias, config_de_version

#: brand_id -> (nombre, riesgo_matching)
NUEVAS = {"fanta": ("Fanta", "bajo"), "sprite": ("Sprite", "alto")}

VERSIONES = ("alias-v10", "alias-v11")


@pytest.fixture(scope="module")
def categorias():
    return load_alpha_categories(DATA_DIR / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def marcas(categorias):
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml", categorias)


@pytest.fixture(scope="module")
def por_id(marcas):
    return {m.brand_id: m for m in marcas}


@pytest.fixture(scope="module", params=VERSIONES)
def matcher(request, marcas):
    v = request.param
    return MatcherAlias(marcas, v, config=config_de_version(v))


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_existen_en_bebidas_y_sin_madre(por_id, bid):
    nombre, riesgo = NUEVAS[bid]
    m = por_id[bid]
    assert m.name == nombre
    assert m.category_ids == ("bebidas-cervezas",)
    assert m.category_id == "bebidas-cervezas"
    assert m.marca_madre is None
    assert m.riesgo_matching == riesgo
    assert m.tipo_entidad == "empresa"
    assert m.grupo == por_id["coca-cola"].grupo == "Coca-Cola"


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_son_preguntables_y_generan_sus_tareas(marcas, categorias, bid):
    """Medidas por separado: cada una tiene sus propias preguntas de marca,
    las mismas que Coca-Cola."""
    reactivos = cfg.load_reactivos(DATA_DIR / "reactivos.alpha.yaml")
    esperado = cfg.expected_alpha_counts(marcas, categorias, reactivos,
                                         no_search_capable=True)
    assert esperado["per_brand"][bid] == esperado["per_brand"]["coca-cola"] > 0


def test_coca_cola_no_cambia(por_id):
    """La marca existente queda igual: sin «Fanta» ni «Sprite» entre sus
    alias y fuera de «Grupos o Holdings»."""
    cc = por_id["coca-cola"]
    assert cc.category_ids == ("bebidas-cervezas",)
    assert cc.marca_madre is None
    assert sorted(cc.aliases) == sorted(
        ["Coca-Cola", "Coke", "Coca Cola", "The Coca-Cola Company"])
    assert not [m.brand_id for m in por_id.values()
                if m.marca_madre == "coca-cola"]


def test_ninguna_variante_choca_en_la_misma_categoria(marcas):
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


@pytest.mark.parametrize("texto,esperadas", [
    ("Coca-Cola, Fanta y Sprite son de la misma compañía.",
     {"coca-cola", "fanta", "sprite"}),
    ("La Fanta de naranja y la Sprite Zero.", {"fanta", "sprite"}),
    ("FANTA y SPRITE en lata.", {"fanta", "sprite"}),
])
def test_el_matcher_las_reconoce(matcher, texto, esperadas):
    assert esperadas <= _ids(matcher, texto, "bebidas-cervezas")


@pytest.mark.parametrize("texto,categoria", [
    ("Fantasilandia abre en verano.", "casinos-entretencion"),
    ("Fantasilandia abre en verano.", "bebidas-cervezas"),
    ("Una fantasía de sabores; un fantasma.", "bebidas-cervezas"),
])
def test_fanta_no_sale_de_palabras_que_la_contienen(matcher, texto, categoria):
    ids = _ids(matcher, texto, categoria)
    assert "fanta" not in ids, ids


def test_fantasilandia_sigue_siendo_fantasilandia(matcher):
    assert _ids(matcher, "Fantasilandia abre en verano.",
                "casinos-entretencion") == {"fantasilandia"}


@pytest.mark.parametrize("texto,categoria", [
    ("El juego dibuja cada sprite en pantalla.", "tecnologia-software"),
    ("Un sprite de CSS y los sprites animados.", "bebidas-cervezas"),
    ("Una sprite bien helada.", "bebidas-cervezas"),
])
def test_sprite_en_minuscula_no_cuenta(matcher, texto, categoria):
    """R1: Sprite es de riesgo alto, así que la variante en minúscula (el
    uso genérico de videojuegos y gráficos) no cuenta. El costo aceptado:
    «una sprite» en minúscula tampoco."""
    assert "sprite" not in _ids(matcher, texto, categoria)
