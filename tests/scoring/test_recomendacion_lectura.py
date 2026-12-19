"""Lectura de D3: de dónde sale la etiqueta, el reactivo de cada respuesta,
el alcance de categorías y las filas de `dimension_marca`. Sin red."""
from __future__ import annotations

import argparse
from types import SimpleNamespace

import pytest

from segunlaia.config import DATA_DIR
from segunlaia.scoring import atribucion as ATR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import formula as F
from segunlaia.scoring import recomendacion_juez as RJ
from segunlaia.scoring.visibilidad import Respuesta
from scripts import dimension_alpha as DA
from scripts import visibilidad_alpha as VA


def test_d3_lee_la_etiqueta_de_su_vista():
    sql = DA.consulta_polaridades("p", "d", F.rec_f1())
    assert "`p.d.recomendacion_consenso_vigente`" in sql
    assert "etiqueta AS polaridad" in sql
    assert "run_id = @run_id" in sql and "reactivo_id IN UNNEST(@reactivos)" in sql
    assert "mencion_eliminada" in sql


def test_d2_sigue_leyendo_la_polaridad():
    for f in (None, F.conf_f3()):
        sql = DA.consulta_polaridades("p", "d", f)
        assert "`p.d.polaridad_consenso_vigente`" in sql
        assert "recomendacion" not in sql


def test_alcance():
    datos = {c: [c] for c in RJ.CATEGORIAS + ("otra",)}
    assert set(DA.alcance(datos, F.rec_f1())) == set(RJ.CATEGORIAS_REC_F1)
    assert DA.alcance(datos, F.conf_f3()) is datos
    with pytest.raises(ValueError):
        DA.alcance({"banca": []}, F.rec_f1())


class _Cliente:
    def __init__(self, filas):
        self.filas = filas
        self.sql = []

    def query(self, sql, job_config=None):
        self.sql.append(sql)
        return SimpleNamespace(result=lambda: self.filas)


def test_el_corpus_trae_el_reactivo_de_cada_respuesta():
    filas = [SimpleNamespace(response_id="r1", platform="chatgpt",
                             category_id="banca", run_index=1,
                             answer_text="Bci", reactivo_id="1.4",
                             brand_id="bci", pos_char=1, largo_mencion=3),
             SimpleNamespace(response_id="r2", platform="chatgpt",
                             category_id="banca", run_index=1,
                             answer_text="nada", reactivo_id="1.2",
                             brand_id=None, pos_char=None, largo_mencion=None)]
    c = _Cliente(filas)
    corpus = VA.cargar_corpus(c, "p", "d", "run", "alias-v8+u-bb8ab51319ab",
                              F.rec_f1())
    assert "r.reactivo_id" in c.sql[0]
    por_id = {r.response_id: r for _, r in corpus["banca"]}
    assert por_id["r1"].reactivo_id == "1.4"
    assert por_id["r2"].reactivo_id == "1.2"


def test_calcular_d3_solo_en_sus_categorias_y_con_etiquetas(monkeypatch):
    """`calcular` de punta a punta con un corpus sintético: una respuesta por
    reactivo, superficie y corrida en todas las categorías del universo; en
    banca, `bci` primera a considerar en 1.4 y nombrada en 1.2. Con `rec-f3`,
    donde la neutra vale 0 (`rec-f4`, que la saca del promedio, está en
    `test_formula_neutras_fuera.py`)."""
    monkeypatch.setitem(F._POR_DIMENSION, "recomendacion_espontanea", F.rec_f3)
    brands, cats = CAT.cargar_universo(DATA_DIR)
    por_cat = CAT.marcas_por_categoria(brands, cats)
    sup = ("chatgpt", "claude", "copilot", "gemini", "google_ai_mode",
           "perplexity")
    corpus = {}
    for cat in por_cat:
        lista = []
        for run in (1, 2, 3):
            for reac in RJ.REACTIVOS:
                for s in sup:
                    men = {"bci": 1} if cat == "banca" else {}
                    lista.append((run, Respuesta(
                        response_id=f"{cat}-{run}-{reac}-{s}", platform=s,
                        menciones=men, reactivo_id=reac)))
        corpus[cat] = lista
    leidas = []

    def polaridades(client, project, dataset, run_id, formula):
        leidas.append(formula.nombre)
        return [{"response_id": r.response_id, "brand_id": "bci",
                 "pos_char": 1, "mencion_eliminada": False,
                 "polaridad": "considerar" if r.reactivo_id == "1.4"
                 else "neutra"}
                for _, r in corpus["banca"]]

    vacias = ATR.Decisiones(filas=(), run_id="run", leido_en="t")
    monkeypatch.setattr(DA, "cargar_corpus_con_decisiones",
                        lambda *a, **k: (corpus, vacias))
    monkeypatch.setattr(DA, "cargar_polaridades", polaridades)
    args = argparse.Namespace(project="p", dataset="d", run_id="run",
                              matcher_version="alias-v8+u-bb8ab51319ab",
                              confianza="sin_margen")
    r = DA.calcular(None, args, "recomendacion_espontanea", "D")
    assert leidas == ["rec-f3"]
    # las 12 categorías juzgadas
    assert {x["category_id"] for x in r["filas"]} == set(RJ.CATEGORIAS)
    assert {x["dimension"] for x in r["filas"]} == {"recomendacion_espontanea"}
    assert {x["formula_version"] for x in r["filas"]} == {F.rec_f3("D").version}
    bci = next(x for x in r["filas"] if x["brand_id"] == "bci")
    # 1.4: 1.ª de considerar en todas las superficies → 100; 1.2: neutra → 0
    assert bci["puntaje"] == pytest.approx(50)
    assert {s["puntaje"] for s in bci["superficies"]} == {50}
    assert {s["respuestas"] for s in bci["superficies"]} == {6}
    otra = next(x for x in r["filas"]
                if x["category_id"] == "banca" and x["brand_id"] != "bci")
    assert otra["puntaje"] == 0
