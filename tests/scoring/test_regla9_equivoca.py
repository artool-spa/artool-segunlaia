"""Regla 9 de C10 con `alias-v8`: una fila es dudosa por nombre
largo solo si TODAS sus apariciones vivas son equívocas, es decir, si su texto
cabe como palabra completa en el nombre o en algún alias de alguna marca que
contuvo a sus apariciones suprimidas en esa respuesta.

Universos mínimos para los casos de borde.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.marcas_bateria_v2 import MARCAS_BATERIA_V2
from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import formula as F
from segunlaia.scoring import listas as LISTAS
from segunlaia.scoring.menciones import (
    CONFIGS, MATCHER_VERSION, ConfigMatcher, MatcherAlias, asignar_orden,
    config_de_version, version_de_config,
)
from segunlaia.scoring.visibilidad import Respuesta, visibilidad_categoria

PUC, UCH, PUCV = "uc", "universidad-de-chile", "pucv"
COLS = ("brand_id", "pos_char", "mencion", "veces", "orden",
        "dudosa_por", "dudosa_tipo")


# --------------------------------------------------------------------------
# Universo vigente y captura real
# --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def universo_vigente():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


def test_la_huella_del_universo_es_la_de_la_fixture(universo_vigente):
    """La huella vigente del YAML. La de la fixture era `u-bb8ab51319ab`; el
    universo cambió por Novandino (minería) y los
    rubros eléctricos, las 57 marcas de diciembre y las marcas de comercio
    electrónico (2026-12-03) sin tocar a las universidades, y que siga igual lo prueba la regresión de las 162 filas
    de abajo, no esta huella."""
    assert MatcherAlias(universo_vigente, "alias-v7").matcher_version == \
        "alias-v7+u-fc4e80278f08"




# --------------------------------------------------------------------------
# Versión y config
# --------------------------------------------------------------------------

def test_el_default_conserva_la_perilla():
    assert CONFIGS[MATCHER_VERSION].duda_solo_si_equivoca


def test_alias_v8_es_alias_v7_con_la_perilla():
    v7c, v8c = CONFIGS["alias-v7"], CONFIGS["alias-v8"]
    assert not v7c.duda_solo_si_equivoca and v8c.duda_solo_si_equivoca
    assert ConfigMatcher(**{**v7c.__dict__, "duda_solo_si_equivoca": True}) == v8c


def test_solo_alias_v8_a_v13_activan_la_perilla():
    assert [v for v, c in CONFIGS.items() if c.duda_solo_si_equivoca] == [
        "alias-v8", "alias-v9", "alias-v10", "alias-v11", "alias-v12",
        "alias-v13"]


def test_rotulo_exp_de_la_perilla_ida_y_vuelta():
    c = ConfigMatcher(suprimir_solapes=True, duda_solo_si_equivoca=True)
    v = version_de_config(c)
    assert v == "exp:solapes+equivoca"
    assert config_de_version(v) == c


# --------------------------------------------------------------------------
# Casos de borde, universos mínimos
# --------------------------------------------------------------------------

def marca(brand_id, name, aliases=(), cat="c", madre=None):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cat, segmento="B2C", riesgo_matching="bajo",
                 marca_madre=madre)


def universo():
    return [
        marca("falabella", "Falabella", ["Tiendas Falabella"], cat="retail",
              madre="grupo-falabella"),
        marca("banco-falabella", "Banco Falabella", cat="banca"),
        marca("grupo-falabella", "Grupo Falabella", cat="grupos-holdings"),
        marca("uc", "Pontificia Universidad Católica de Chile",
              ["PUC", "UC", "Universidad Católica", "Católica"],
              cat="universidades"),
        marca("duoc", "Duoc", ["Duoc UC"], cat="educacion-tecnica"),
        marca("pucv", "Pontificia Universidad Católica de Valparaíso",
              cat="universidades"),
        marca("club-puc", "Club PUC", cat="deportes"),
        marca("mar", "Mar", ["Marina"], cat="c"),
        marca("banco-mar", "Banco Mar Azul", ["Marinabank"], cat="banca"),
        marca("copec", "Copec", cat="combustibles", madre="empresas-copec"),
        marca("empresas-copec", "Empresas Copec", cat="grupos-holdings"),
    ]


def filas(texto, version="alias-v8"):
    m = MatcherAlias(universo(), version)
    return {x.brand_id: x for x in m.menciones("r", "x", texto,
                                                plataforma="chatgpt")}


@pytest.mark.parametrize("version", ["alias-v7", "alias-v8"])
def test_falabella_suelta_junto_a_banco_falabella_sigue_dudosa(version):
    r = filas("Banco Falabella ofrece crédito. Falabella vende ropa.", version)
    assert r["falabella"].dudosa_por == "banco-falabella"
    assert r["falabella"].dudosa_tipo == "nombre_largo"
    assert r["falabella"].mencion == "Falabella"


def test_alias_exclusivo_vivo_salva_la_fila():
    """«Tiendas Falabella» no cabe en «Banco Falabella»."""
    texto = "Banco Falabella ofrece crédito. Tiendas Falabella vende ropa."
    assert filas(texto, "alias-v7")["falabella"].dudosa_por == "banco-falabella"
    assert filas(texto, "alias-v8")["falabella"].dudosa_por is None


def test_puc_junto_a_la_pucv_no_es_dudosa_en_v8_y_si_en_v7():
    texto = ("La PUC y la Pontificia Universidad Católica de Valparaíso "
             "lideran.")
    assert filas(texto, "alias-v7")["uc"].dudosa_por == PUCV
    v8 = filas(texto, "alias-v8")["uc"]
    assert v8.dudosa_por is None and v8.dudosa_tipo is None


def test_catolica_sola_junto_a_la_pucv_sigue_dudosa():
    texto = "La Católica y la Pontificia Universidad Católica de Valparaíso."
    assert filas(texto)["uc"].dudosa_por == PUCV


def test_una_viva_inequivoca_basta_aunque_la_primera_sea_equivoca():
    texto = ("La Católica y la Pontificia Universidad Católica de Valparaíso; "
             "después, la PUC.")
    r = filas(texto)["uc"]
    assert r.dudosa_por is None
    assert r.mencion == "Católica" and r.veces == 2   # ancla: la primera viva


def test_cabe_en_un_alias_de_la_contenedora_aunque_no_en_su_nombre():
    """«UC» no cabe en «Duoc», sí en su alias «Duoc UC»."""
    r = filas("Duoc UC forma técnicos. La UC investiga.")["uc"]
    assert r.dudosa_por == "duoc" and r.mencion == "UC"


def test_solo_cuentan_las_variantes_de_las_contenedoras():
    """«PUC» cabe en «Club PUC», pero Club PUC no contuvo a la PUC aquí."""
    texto = "La PUC y la Pontificia Universidad Católica de Valparaíso."
    assert "club-puc" not in filas(texto)
    assert filas(texto)["uc"].dudosa_por is None


def test_cabe_como_palabra_completa_no_como_subcadena():
    """«Marina» está dentro de «Marinabank» como subcadena, no como palabra."""
    texto = "Banco Mar Azul presta. Marina es otra cosa."
    assert filas(texto, "alias-v7")["mar"].dudosa_por == "banco-mar"
    assert filas(texto, "alias-v8")["mar"].dudosa_por is None


def test_una_viva_igual_al_texto_suprimido_es_equivoca():
    texto = "Banco Mar Azul presta. Mar es otra cosa."
    assert filas(texto)["mar"].dudosa_por == "banco-mar"


@pytest.mark.parametrize("version", ["alias-v7", "alias-v8"])
def test_la_excepcion_de_la_madre_directa_no_cambia(version):
    r = filas("Empresas Copec controla Copec. Copec vende combustible.",
              version)
    assert r["copec"].dudosa_por is None
    assert r["copec"].veces == 2


@pytest.mark.parametrize("version", ["alias-v7", "alias-v8"])
def test_hija_en_un_alias_de_otra_marca_sigue_dudosa(version):
    """La madre de Falabella es Grupo Falabella; Banco Falabella no lo es."""
    r = filas("Grupo Falabella y Banco Falabella. Falabella vende.", version)
    assert r["falabella"].dudosa_por == "banco-falabella"


def test_la_ficha_hereda_la_regla_por_separar_solapes():
    """`ficha._apariciones_aceptadas` llama a `MatcherAlias._separar_solapes`:
    la duda de `alias-v8` sale de ahí, con las mismas vivas que `alias-v7`."""
    texto = "La PUC y la Pontificia Universidad Católica de Valparaíso."
    salida = {}
    for version in ("alias-v7", "alias-v8"):
        m = MatcherAlias(universo(), version)
        t, _ = m._normalizar(texto)
        todos = {b: list(p.finditer(t)) for b, p in m._patrones.items()}
        vivas, dudosas = m._separar_solapes({b: x for b, x in todos.items() if x})
        salida[version] = ({b: [x.span() for x in xs] for b, xs in vivas.items()},
                           dudosas)
    assert salida["alias-v7"][0] == salida["alias-v8"][0]
    assert salida["alias-v7"][1] == {"uc": PUCV}
    assert salida["alias-v8"][1] == {}
