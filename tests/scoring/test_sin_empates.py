"""Puesto estricto por puntaje: `vis-f4`, `conf-f4`, `rec-f2`.

Solo comparten puesto los puntajes idénticos (al redondeo con que se
publican), puesto de competencia 1, 1, 3. Sin margen de ruido, sin umbral y
sin «empatada con» por ruido. Sin red."""
from __future__ import annotations

import argparse
import datetime as dt
from dataclasses import replace

import pytest

from segunlaia.config import DATA_DIR
from segunlaia.scoring import atribucion as ATR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import formula as F
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring.ranking import ficha_categoria, puestos_por_puntaje
from segunlaia.scoring.visibilidad import ErrorVisibilidad, Respuesta
from scripts import dimension_alpha as DA


# --- la regla -------------------------------------------------------------

def test_puesto_de_competencia():
    # 100, 100, 50, 0, 0 → 1, 1, 3, 4, 4
    pos, comp, pct = puestos_por_puntaje(
        {"a": 100.0, "b": 100.0, "c": 50.0, "d": 0.0, "e": 0.0}, decimales=4)
    assert pos == {"a": 1, "b": 1, "c": 3, "d": 4, "e": 4}
    assert comp == {"a": ["b"], "b": ["a"], "c": [], "d": ["e"], "e": ["d"]}
    # Hazen con rango medio: n=5; a,b rango 1,5 → 80; c 3 → 50; d,e 4,5 → 20
    assert pct == pytest.approx({"a": 80, "b": 80, "c": 50, "d": 20, "e": 20})


def test_identico_es_al_redondeo_publicado():
    pos, comp, _ = puestos_por_puntaje(
        {"a": 33.33333331, "b": 33.33333334, "c": 33.3334}, decimales=4)
    assert pos == {"c": 1, "a": 2, "b": 2}
    assert comp["a"] == ["b"] and comp["c"] == []


def test_una_diferencia_minima_no_es_empate():
    # Con margen de ruido, 0,01 puntos empataban; ahora no.
    pos, comp, _ = puestos_por_puntaje({"a": 50.01, "b": 50.0}, decimales=4)
    assert pos == {"a": 1, "b": 2} and comp == {"a": [], "b": []}


def test_negativos_ordenan_por_valor():
    pos, _, _ = puestos_por_puntaje({"a": -10.0, "b": 0.0, "c": -50.0}, 4)
    assert pos == {"b": 1, "a": 2, "c": 3}


# --- las fórmulas -----------------------------------------------------------

@pytest.mark.parametrize("nueva, base, nombre", [
    (F.vis_f4, F.vis_f3, "vis-f4"), (F.conf_f4, F.conf_f3, "conf-f4"),
    (F.rec_f2, F.rec_f1, "rec-f2")])
def test_formulas_nuevas(nueva, base, nombre):
    f = nueva("D")
    assert f.version.startswith(nombre + "+f-")
    assert f.regla_puesto == F.PUESTO_COMPETENCIA
    assert replace(f, nombre=base("D").nombre, regla_puesto=None) == base("D")
    assert "regla_puesto" in f.canonico()
    assert "regla_puesto" not in base("D").canonico()
    assert f.con_escenario("A").regla_puesto == F.PUESTO_COMPETENCIA


def test_de_dimension_calcula_las_nuevas():
    assert F.de_dimension("visibilidad").nombre == "vis-f5"
    assert F.de_dimension("confiabilidad").nombre == "conf-f8"
    assert F.de_dimension("recomendacion_espontanea").nombre == "rec-f7"


def test_las_publicadas_conservan_su_rotulo():
    # Pines del panel y filas escritas (escenario D).
    assert F.vis_f3("D").version == "vis-f3+f-97d64e2c418a"
    assert F.conf_f3("D").version == "conf-f3+f-c1a24da6bc26"
    assert F.rec_f1("D").version == "rec-f1+f-2fd48eb19d5e"
    # Los pines del panel de hoy (store.py) no se mueven con conf-f5 y rec-f4.
    assert F.conf_f4("D").version == "conf-f4+f-c92fac43d34e"
    assert F.rec_f3("D").version == "rec-f3+f-6a81101735bc"


# --- la ficha ---------------------------------------------------------------

def _rs():
    # a 1.ª en todas (100); b 1.ª en la mitad (50); c nunca (0); d nunca (0)
    sup = ("chatgpt", "claude", "copilot", "gemini", "google_ai_mode",
           "perplexity")
    out = []
    for s in sup:
        out.append(Respuesta(f"{s}-1", s, {"a": 1, "b": 5}))
        out.append(Respuesta(f"{s}-2", s, {"b": 1, "a": 5}))
    return out


def test_ficha_sin_umbral():
    f = ficha_categoria(_rs(), ["a", "b", "c", "d"], None,
                        formula=F.vis_f4("D"))
    assert {b: x.posicion_categoria for b, x in f.items()} == {
        "a": 1, "b": 1, "c": 3, "d": 3}
    assert f["c"].empatada_con == ["d"] and f["a"].empatada_con == ["b"]
    assert {x.umbral_empate_categoria for x in f.values()} == {None}
    assert {x.sensibilidad_alta for x in f.values()} == {None}


def test_ficha_f4_con_umbral_levanta():
    with pytest.raises(ErrorVisibilidad):
        ficha_categoria(_rs(), ["a", "b"], 5.0, formula=F.vis_f4("D"))


def test_ficha_f3_sin_umbral_levanta():
    with pytest.raises(ErrorVisibilidad):
        ficha_categoria(_rs(), ["a", "b"], None, formula=F.vis_f3("D"))


# --- la fila ----------------------------------------------------------------

def test_clave_y_fila_sin_margen():
    f = ficha_categoria(_rs(), ["a", "b"], None, formula=F.vis_f4("D"))["a"]
    f = replace(f, category_id="cat")
    k = IBQ.Clave(run_id="r", matcher_version="mv", formula=F.vis_f4("D"),
                  dimension="visibilidad", brand_id="a", category_id="cat",
                  confianza=IBQ.SIN_MARGEN)
    fila = IBQ.fila_comparable(f, k, nombre="A", calculado_at=dt.datetime.now())
    assert fila["confianza_umbral"] == "sin_margen"
    assert fila["umbral_empate_categoria"] is None
    assert fila["sensibilidad_alta"] is None
    assert fila["factor_sensibilidad"] is None
    assert fila["posicion_categoria"] == 1


@pytest.mark.parametrize("formula, confianza", [
    (F.vis_f4("D"), "90"), (F.vis_f3("D"), "sin_margen")])
def test_clave_exige_confianza_coherente(formula, confianza):
    with pytest.raises(IBQ.ErrorIndice):
        IBQ.Clave(run_id="r", matcher_version="mv", formula=formula,
                  dimension="visibilidad", brand_id="a", category_id="c",
                  confianza=confianza)


def test_schema_admite_null_en_las_columnas_del_margen():
    modos = {c["name"]: c["mode"] for c in IBQ.COMPARABLE_SCHEMA}
    for c in ("umbral_empate_categoria", "sensibilidad_alta",
              "factor_sensibilidad"):
        assert modos[c] == "NULLABLE"


def test_el_ddl_de_descripciones_es_el_del_generador():
    from scripts.ddl import generar_descripciones_puesto_estricto as G
    assert G.ARCHIVO.read_text(encoding="utf-8") == G.generar()


# --- dimension_alpha --------------------------------------------------------

def _calcular(monkeypatch, clave, confianza, formula=None):
    brands, cats = CAT.cargar_universo(DATA_DIR)
    por_cat = CAT.marcas_por_categoria(brands, cats)
    sup = ("chatgpt", "claude", "copilot", "gemini", "google_ai_mode",
           "perplexity")
    corpus = {c: [(run, Respuesta(f"{c}-{run}-{s}", s,
                                  {"bci": 1} if c == "banca" else {},
                                  reactivo_id="1.1"))
                  for run in (1, 2, 3) for s in sup] for c in por_cat}
    vacias = ATR.Decisiones(filas=(), run_id="run", leido_en="t")
    monkeypatch.setattr(DA, "cargar_corpus_con_decisiones",
                        lambda *a, **k: (corpus, vacias))
    if formula is not None:
        monkeypatch.setattr(F, "_POR_DIMENSION", {clave: formula})
    args = argparse.Namespace(project="p", dataset="d", run_id="run",
                              matcher_version="alias-v8+u-bb8ab51319ab",
                              confianza=confianza)
    return DA.calcular(None, args, clave, "D")


def test_calcular_f4_no_mide_piso(monkeypatch):
    def no(*a, **k):
        raise AssertionError("f4 no mide piso de ruido")
    monkeypatch.setattr(DA, "piso_por_categoria", no)
    r = _calcular(monkeypatch, "visibilidad", IBQ.SIN_MARGEN)
    assert r["formula"].nombre == "vis-f5"
    assert {x["confianza_umbral"] for x in r["filas"]} == {"sin_margen"}
    assert {x["umbral_empate_categoria"] for x in r["filas"]} == {None}
    banca = {x["brand_id"]: x for x in r["filas"] if x["category_id"] == "banca"}
    assert banca["bci"]["posicion_categoria"] == 1
    # las otras 10 marcas de banca, todas en 0: comparten el puesto 2
    assert {x["posicion_categoria"] for b, x in banca.items() if b != "bci"} == {2}


def test_calcular_f3_sigue_igual(monkeypatch):
    r = _calcular(monkeypatch, "visibilidad", "90", formula=F.vis_f3)
    assert r["formula"].nombre == "vis-f3"
    assert all(x["umbral_empate_categoria"] is not None for x in r["filas"])
