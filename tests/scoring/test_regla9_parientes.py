"""Reglas 8 y 9 de C10 con `alias-v9`: entre parientes se cuentan ambas
apariciones.

Parientes: ascendiente y descendiente (madre e hija, abuela y nieta, …) y
hermanas (misma `marca_madre`). La aparición de una marca contenida en la de
un pariente no se suprime, y un pariente nunca deja dudosa a otra marca. Entre
marcas que no son parientes las reglas 8 y 9 no cambian.

Partes:

* El universo real (`brands.alpha.yaml`) con textos cortos.
* Universos mínimos para la genealogía.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring.menciones import (
    CONFIGS, MATCHER_VERSION, ConfigMatcher, MatcherAlias, _parientes,
    asignar_orden, config_de_version, version_de_config,
)
from tests.marcas_universo_10_rubros import MARCAS_NUEVAS_V421

BHP, ESCONDIDA = "bhp-chile", "escondida"
COLS = ("brand_id", "pos_char", "mencion", "veces", "orden",
        "dudosa_por", "dudosa_tipo")


# --------------------------------------------------------------------------
# Universo vigente y captura real
# --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def universo_vigente():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def marcas(universo_vigente):
    """El universo con que se escribieron las 236 filas: sin las marcas
    nuevas de la batería v2 (2026-11-20 y 21). Las marcas de antes siguen
    completas, así que la guarda de minería sigue valiendo para ellas."""
    return [m for m in universo_vigente
            if m.brand_id not in MARCAS_NUEVAS_V421]


def correr(marcas, version, datos) -> dict[tuple[str, str], dict]:
    """Filas de C10 (con `orden`) por `(response_id, brand_id)`."""
    m = MatcherAlias(marcas, version)
    salida = {}
    for r in datos["respuestas"]:
        ms = m.menciones(r["response_id"], datos["predicado"]["run_id"],
                         r["answer_text"], plataforma=r["platform"],
                         sources=r["sources"], categoria_id="mineria")
        for x, orden in asignar_orden(ms):
            fila = {c: getattr(x, c, None) for c in COLS}
            fila["orden"] = orden
            salida[(r["response_id"], x.brand_id)] = fila
    return salida




def test_el_default_es_alias_v10():
    assert MATCHER_VERSION == "alias-v10"


def test_alias_v9_es_alias_v8_con_parientes_y_sin_la_lista_de_v7():
    """La excepción de la hija en el nombre de su madre queda absorbida:
    v9 no la usa."""
    assert CONFIGS["alias-v9"] == ConfigMatcher(
        **{**CONFIGS["alias-v8"].__dict__, "parientes_cuentan_ambas": True,
           "hija_en_nombre_de_madre": False})


def test_solo_alias_v9_a_v13_activan_la_perilla():
    assert [v for v, c in CONFIGS.items() if c.parientes_cuentan_ambas] == \
        ["alias-v9", "alias-v10", "alias-v11", "alias-v12", "alias-v13"]


def test_rotulo_exp_de_la_perilla_ida_y_vuelta():
    c = ConfigMatcher(parientes_cuentan_ambas=True)
    assert version_de_config(c) == "exp:parientes"
    assert config_de_version("exp:parientes") == c


# --------------------------------------------------------------------------
# Universo real, textos cortos
# --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def m9(marcas):
    return MatcherAlias(marcas, "alias-v9")


@pytest.fixture(scope="module")
def m8(marcas):
    return MatcherAlias(marcas, "alias-v8")


def filas_reales(m, texto, categoria_id):
    return {x.brand_id: x for x in m.menciones(
        "r", "x", texto, plataforma="chatgpt", categoria_id=categoria_id)}


def test_ripley_dentro_de_banco_ripley_cuenta_para_las_dos(m9):
    r = filas_reales(m9, "Banco Ripley ofrece crédito. Ripley vende ropa.",
                     "tiendas-departamento")
    assert (r["ripley"].pos_char, r["ripley"].veces) == (7, 2)
    assert r["ripley"].dudosa_por is None
    assert (r["banco-ripley"].pos_char, r["banco-ripley"].dudosa_por) == (1, None)


def test_ripley_solo_dentro_de_banco_ripley_tiene_fila(m8, m9):
    texto = "Banco Ripley ofrece crédito."
    assert "ripley" not in filas_reales(m8, texto, "banca")
    assert filas_reales(m9, texto, "banca")["ripley"].veces == 1


def test_hermanas_falabella_dentro_de_banco_falabella(m8, m9):
    """`falabella` y `banco-falabella` son hijas de `grupo-falabella`."""
    texto = "Banco Falabella presta. Falabella vende."
    assert filas_reales(m8, texto, "tiendas-departamento")[
        "falabella"].dudosa_por == "banco-falabella"
    r = filas_reales(m9, texto, "tiendas-departamento")
    assert (r["falabella"].veces, r["falabella"].dudosa_por) == (2, None)
    assert r["banco-falabella"].dudosa_por is None


def test_la_hija_en_el_nombre_de_su_madre_cuenta_para_las_dos(m9):
    """El caso que `alias-v7` resolvía con una lista: ahora la aparición
    dentro del nombre de la madre también es de la hija."""
    r = filas_reales(m9, "Grupo Falabella creció. Falabella abrió tiendas.",
                     "tiendas-departamento")
    assert (r["falabella"].pos_char, r["falabella"].veces) == (7, 2)
    assert r["falabella"].dudosa_por is None


def test_uc_junto_a_la_pucv_sigue_dudosa(m9):
    """`uc` y `pucv` no son parientes: la regla 9 queda como en v8."""
    r = filas_reales(m9, "La Pontificia Universidad Católica de Valparaíso "
                     "destaca. La Universidad Católica también.",
                     "universidades")
    assert r["uc"].dudosa_por == "pucv"
    assert r["uc"].dudosa_tipo == "nombre_largo"
    assert r["uc"].veces == 1


def test_pares_de_parientes_que_comparten_categoria(m9):
    """Los cuatro pares de parientes con texto compartido que además
    comparten categoría."""
    for a, b in [("bhp-chile", "escondida"),
                 ("bupa-chile", "clinica-bupa-santiago"),
                 ("el-mercurio", "emol"), ("tvn", "24-horas")]:
        assert b in m9.parientes[a] and a in m9.parientes[b]


# --------------------------------------------------------------------------
# Genealogía, universos mínimos
# --------------------------------------------------------------------------

def marca(brand_id, name, aliases=(), cat="c", madre=None):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cat, segmento="B2B", riesgo_matching="bajo",
                 marca_madre=madre)


def universo():
    return [
        marca("luksic", "Luksic", ["Grupo Luksic", "LKH"]),
        marca("quinenco", "Quiñenco", ["Quiñenco Luksic"], madre="luksic"),
        marca("ccu", "CCU", ["CCU Quiñenco", "CCU Luksic"], madre="quinenco"),
        marca("cristal", "Cristal", ["Cerveza Cristal CCU", "Cristal Luksic"],
              madre="ccu"),
        marca("enex", "Enex", ["Enex Quiñenco"], madre="quinenco"),
        # hermana de `ccu`; tía de `cristal`
        marca("ccu-vinos", "Vinos CCU", ["Vinos Cristal"], madre="quinenco"),
        # no pariente que contiene a `luksic`
        marca("fundacion", "Fundación Luksic"),
        # su madre no está en el universo (las dos)
        marca("huerfana", "Huérfana CCU", madre="no-esta"),
        marca("huerfana-dos", "Huérfana CCU Dos", madre="no-esta"),
        # hija de `quinenco` cuyo nombre contiene «Quiñenco» sin ser palabra
        marca("quinencoop", "Quiñencoop", madre="quinenco"),
        # hija de `luksic` que solo comparte un alias idéntico con la madre
        marca("lk", "LK Holding", ["LKH"], madre="luksic"),
    ]


def filas(texto, version="alias-v9"):
    m = MatcherAlias(universo(), version)
    return {x.brand_id: x for x in m.menciones(
        "r", "x", texto, plataforma="chatgpt", categoria_id="c")}


def test_familias_del_arbol():
    fam = _parientes(universo())
    assert fam["cristal"] == {"ccu", "quinenco", "luksic"}
    assert fam["ccu"] == {"quinenco", "luksic", "cristal", "enex", "ccu-vinos",
                          "quinencoop"}
    assert fam["luksic"] == {"quinenco", "ccu", "cristal", "enex", "ccu-vinos",
                             "quinencoop", "lk"}
    assert fam["huerfana"] == set() and fam["fundacion"] == set()
    assert fam["huerfana-dos"] == set()


def test_madre_e_hija():
    r = filas("CCU Quiñenco informó. Quiñenco invierte.")
    assert (r["quinenco"].veces, r["quinenco"].dudosa_por) == (2, None)
    assert r["ccu"].dudosa_por is None


def test_abuela_y_nieta():
    r = filas("CCU Luksic informó. Luksic invierte.")
    assert (r["luksic"].veces, r["luksic"].dudosa_por) == (2, None)


def test_bisabuela_y_bisnieta():
    r = filas("Cristal Luksic vende. Luksic invierte.")
    assert (r["luksic"].veces, r["luksic"].dudosa_por) == (2, None)


def test_hermanas():
    r = filas("Vinos CCU creció. CCU vende cerveza.")
    assert (r["ccu"].veces, r["ccu"].dudosa_por) == (2, None)


def test_la_tia_no_es_pariente():
    r = filas("Vinos Cristal creció. Cristal vende.")
    assert (r["cristal"].veces, r["cristal"].dudosa_por) == (1, "ccu-vinos")


def test_contenedora_que_no_es_pariente_suprime_y_deja_la_duda():
    r = filas("Luksic invierte. Fundación Luksic donó.")
    assert (r["luksic"].veces, r["luksic"].dudosa_por) == (1, "fundacion")


def test_contenida_en_un_pariente_y_en_otra_marca():
    """«Luksic» dentro de «Quiñenco Luksic» (pariente) cuenta; dentro de
    «Fundación Luksic» (no pariente), se suprime y deja la duda."""
    r = filas("Luksic invierte. Quiñenco Luksic informó. Fundación Luksic donó.")
    assert r["luksic"].veces == 2
    assert r["luksic"].dudosa_por == "fundacion"


def test_madre_que_no_esta_en_el_universo_no_hace_parientes():
    r = filas("Huérfana CCU vende. CCU informa.")
    assert (r["ccu"].veces, r["ccu"].dudosa_por) == (1, "huerfana")


def test_dos_hijas_de_una_madre_ausente_no_son_hermanas():
    r = filas("Huérfana CCU Dos vende. Huérfana CCU compra.")
    assert (r["huerfana"].veces, r["huerfana"].dudosa_por) == (1, "huerfana-dos")


def test_nombre_dentro_de_otro_sin_ser_palabra_no_hace_par():
    """«Quiñenco» está dentro de «Quiñencoop» como subcadena, no como
    palabra: comparten árbol pero no texto."""
    m = MatcherAlias(universo(), "alias-v9")
    assert "quinencoop" not in m.parientes.get("quinenco", ())


def test_alias_identico_no_es_contencion():
    """`lk` y `luksic` comparten el alias «LKH» tal cual: el mismo
    tramo no está contenido en el otro (alias compartido, regla 10)."""
    m = MatcherAlias(universo(), "alias-v9")
    assert "lk" not in m.parientes.get("luksic", ())


def test_en_alias_v8_entre_parientes_sigue_la_supresion():
    r = filas("CCU Quiñenco informó. Quiñenco invierte.", version="alias-v8")
    assert (r["quinenco"].veces, r["quinenco"].dudosa_por) == (1, "ccu")


def test_pares_del_universo_de_prueba_solo_con_texto_compartido():
    m = MatcherAlias(universo(), "alias-v9")
    pares = {tuple(sorted((a, b))) for a, s in m.parientes.items() for b in s}
    assert pares == {("luksic", "quinenco"), ("ccu", "quinenco"),
                     ("ccu", "luksic"), ("cristal", "luksic"),
                     ("ccu", "cristal"), ("enex", "quinenco"),
                     ("ccu", "ccu-vinos")}
