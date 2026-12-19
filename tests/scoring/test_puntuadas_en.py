"""Categorías que una corrida no pregunta y puntúa en otro rubro
(`Corrida.puntuadas_en`). La beta pregunta solo `alimentos`, y las marcas de
`carnes-avicola` y `lacteos` se puntúan en él: el rubro tiene 22 marcas y su
corpus son sus propias respuestas. La alpha pregunta las tres por separado.
Sin red."""
from __future__ import annotations

import argparse
import pytest

from segunlaia.config import DATA_DIR
from segunlaia.scoring import atribucion as ATR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring.visibilidad import Respuesta
from scripts import dimension_alpha as DA

ALIMENTOS = ("alimentos", "carnes-avicola", "lacteos")
BETA = "beta-v1-20261119"
PE = {"carnes-avicola": "alimentos", "lacteos": "alimentos"}


# --- la corrida -----------------------------------------------------------

def test_la_beta_puntua_carnes_y_lacteos_en_alimentos():
    assert CORR.puntuadas_en(BETA) == PE
    assert CORR.puntuadas_en("alpha-v1-20260919") == {}


# --- `con_puntuadas_en`, pura ---------------------------------------------

def test_el_universo_de_alimentos_en_la_beta_tiene_22_marcas():
    brands, cats = CAT.cargar_universo(DATA_DIR)
    base = CAT.marcas_por_categoria(brands, cats)
    con = CAT.con_puntuadas_en(base, PE)
    assert con["alimentos"] == (base["alimentos"] + base["carnes-avicola"]
                                + base["lacteos"])
    # 21 menos surlat, más Cial Alimentos e Ideal (batería v2)
    assert len(con["alimentos"]) == 22
    assert "carnes-avicola" not in con and "lacteos" not in con
    assert {k: v for k, v in con.items() if k != "alimentos"} == {
        k: v for k, v in base.items() if k not in ALIMENTOS}


def test_una_marca_en_dos_categorias_entra_una_vez():
    d = {"alimentos": ["a", "b"], "carnes-avicola": ["b"], "lacteos": ["c"]}
    assert CAT.con_puntuadas_en(d, PE)["alimentos"] == ["a", "b", "c"]


def test_sin_puntuadas_en_el_universo_no_cambia():
    d = {"alimentos": ["a"], "lacteos": ["c"]}
    assert CAT.con_puntuadas_en(d, {}) == d


def test_un_rubro_de_destino_ausente_levanta():
    with pytest.raises(ValueError, match="alimentos"):
        CAT.con_puntuadas_en({"lacteos": ["c"], "banca": ["b"]}, PE)


def test_una_no_preguntada_ausente_no_levanta():
    # un cálculo acotado a otros rubros no trae nada de alimentos
    assert CAT.con_puntuadas_en({"banca": [1]}, PE) == {"banca": [1]}


def test_no_altera_la_entrada():
    d = {"alimentos": ["a"], "lacteos": ["c"]}
    CAT.con_puntuadas_en(d, PE)
    assert d == {"alimentos": ["a"], "lacteos": ["c"]}


def test_rubros_del_universo_suma_solo_las_de_los_rubros_pedidos():
    assert DA.rubros_del_universo(None, PE) is None
    assert DA.rubros_del_universo(["alimentos", "banca"], PE) == {
        "alimentos", "banca", "carnes-avicola", "lacteos"}
    assert DA.rubros_del_universo(["banca"], PE) == {"banca"}


# --- dimension_alpha ------------------------------------------------------

def _corpus_sintetico(por_cat, reactivos, menciones):
    """Una respuesta por reactivo, superficie y corrida en cada categoría;
    `menciones(cat)` da `{brand: pos}` de esa categoría."""
    sup = ("chatgpt", "claude", "copilot", "gemini", "google_ai_mode",
           "perplexity")
    return {cat: [(run, Respuesta(
        response_id=f"{cat}-{run}-{reac}-{s}", platform=s,
        menciones=menciones(cat), reactivo_id=reac))
        for run in (1, 2, 3) for reac in reactivos for s in sup]
        for cat in por_cat}


def _men_alpha(cat):
    return {"carnes-avicola": {"agrosuper": 1},
            "lacteos": {"colun": 1, "nestle-chile": 5},
            "alimentos": {"colun": 1}}.get(cat, {})


def test_alpha_las_tres_categorias_son_rubros_propios(monkeypatch):
    brands, cats = CAT.cargar_universo(DATA_DIR)
    corpus = _corpus_sintetico(CAT.marcas_por_categoria(brands, cats),
                               ("1.1",), _men_alpha)
    vacias = ATR.Decisiones(filas=(), run_id="run", leido_en="t")
    monkeypatch.setattr(DA, "cargar_corpus_con_decisiones",
                        lambda *a, **k: (corpus, vacias))
    args = argparse.Namespace(project="p", dataset="d",
                              run_id="alpha-v1-20260919",
                              matcher_version="alias-v8+u-bb8ab51319ab",
                              confianza="sin_margen")
    r = DA.calcular(None, args, "visibilidad", "D")
    por = {}
    for x in r["filas"]:
        por.setdefault(x["category_id"], {})[x["brand_id"]] = x
    assert set(por) == set(corpus)
    assert len(por["carnes-avicola"]) == 6 and len(por["lacteos"]) == 4
    assert por["lacteos"]["colun"]["puntaje"] == pytest.approx(100)
    assert por["carnes-avicola"]["agrosuper"]["puntaje"] == pytest.approx(100)
    # nestle-chile es de alimentos: su mención en lácteos no cuenta allí
    assert por["alimentos"]["nestle-chile"]["puntaje"] == 0
    # cada respuesta, una vez
    assert r["n_resp"] == sum(len(v) for v in corpus.values())


def _men_beta(cat):
    # agrosuper (carnes) y colun (lácteos) nombradas en la pregunta de
    # alimentos: cuentan en alimentos, donde se puntúan.
    return {"alimentos": {"agrosuper": 1, "colun": 50}}.get(cat, {})


def _calcular_beta(monkeypatch, clave, reactivos, rubros):
    brands, cats = CAT.cargar_universo(DATA_DIR)
    corpus = _corpus_sintetico(CAT.marcas_por_categoria(brands, cats),
                               reactivos, _men_beta)
    corpus = {c: v for c, v in corpus.items() if c in ("alimentos", "banca")}
    vacias = ATR.Decisiones(filas=(), run_id=BETA, leido_en="t")
    monkeypatch.setattr(DA, "cargar_corpus_con_decisiones",
                        lambda *a, **k: (corpus, vacias))
    monkeypatch.setattr(DA, "cargar_polaridades", lambda *a, **k: [
        {"response_id": r.response_id, "brand_id": b, "pos_char": p,
         "mencion_eliminada": False,
         "polaridad": "considerar" if r.reactivo_id == "1.4" else "recomendada"}
        for v in corpus.values() for _, r in v
        for b, p in r.menciones.items()])
    args = argparse.Namespace(project="p", dataset="d", run_id=BETA,
                              matcher_version="alias-v13+u-fc4e80278f08",
                              confianza="sin_margen", rubros=rubros)
    return DA.calcular(None, args, clave, "D")


def test_beta_alimentos_tiene_22_marcas_y_solo_su_pregunta(monkeypatch):
    r = _calcular_beta(monkeypatch, "visibilidad", ("1.1",),
                       ["alimentos", "banca"])
    assert {x["category_id"] for x in r["filas"]} == {"alimentos", "banca"}
    ali = {x["brand_id"]: x for x in r["filas"]
           if x["category_id"] == "alimentos"}
    assert len(ali) == 22
    assert {x["categoria_marcas"] for x in ali.values()} == {22}
    assert ali["agrosuper"]["puntaje"] == pytest.approx(100, abs=1e-4)
    assert ali["agrosuper"]["posicion_categoria"] == 1
    assert ali["colun"]["posicion_categoria"] == 2
    assert r["n_resp"] == 2 * 18


def test_beta_rubro_pedido_sin_datos_levanta(monkeypatch):
    with pytest.raises(ValueError, match="sin datos"):
        _calcular_beta(monkeypatch, "visibilidad", ("1.1",),
                       ["alimentos", "banca", "afp"])


def test_beta_sin_rubros_levanta_por_las_no_capturadas(monkeypatch):
    with pytest.raises(ValueError, match="sin respuestas"):
        _calcular_beta(monkeypatch, "visibilidad", ("1.1",), None)


def test_beta_d3_acotada_a_los_rubros(monkeypatch):
    r = _calcular_beta(monkeypatch, "recomendacion_espontanea",
                       ("1.2", "1.4"), ["alimentos", "banca"])
    assert {x["category_id"] for x in r["filas"]} == {"alimentos", "banca"}
    ali = {x["brand_id"]: x for x in r["filas"]
           if x["category_id"] == "alimentos"}
    assert len(ali) == 22
    assert ali["agrosuper"]["posicion_categoria"] == 1


def test_beta_la_guardia_exige_juicio_de_las_marcas_puntuadas_en_alimentos(
        monkeypatch):
    # agrosuper (carnes) en una respuesta de alimentos: en la beta es del
    # universo del rubro, así que su ancla tiene que estar juzgada.
    corpus = {c: [] for c in CAT.marcas_por_categoria(
        *CAT.cargar_universo(DATA_DIR))}
    corpus["alimentos"] = [(1, Respuesta("r", "chatgpt", {"agrosuper": 5},
                                         reactivo_id="1.3"))]
    monkeypatch.setattr(DA, "cargar_corpus", lambda *a, **k: dict(corpus))
    monkeypatch.setattr(DA, "cargar_polaridades", lambda *a, **k: [])
    faltan, _ = DA.anclas_faltantes(None, "p", "d", BETA,
                                    "alias-v13+u-fc4e80278f08",
                                    rubros=["alimentos"])
    assert faltan == [("r", "agrosuper", 5)]


def test_poblar_solo_la_categoria_pedida():
    from scripts.poblar_indice import solo_categorias
    filas = [{"category_id": "alimentos", "x": 1},
             {"category_id": "banca", "x": 2}]
    assert solo_categorias(filas, None) == filas
    assert solo_categorias(filas, ["alimentos"]) == [filas[0]]
    with pytest.raises(SystemExit):
        solo_categorias(filas, ["no-existe"])
