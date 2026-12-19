"""`conf-f5` y `rec-f4`: la mención neutra fuera del promedio y la política de
jueces en la huella.

Sin red ni BigQuery: corpus sintéticos sobre `visibilidad_categoria`, que
delega en `recomendacion` cuando la fórmula trae `regla_etiqueta`.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_juez as RJ
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Respuesta, visibilidad_categoria)

SUP = ("chatgpt", "gemini")


def _resp(rid, s, polaridades, reactivo="1.3", menciones=None):
    menciones = menciones or {b: i * 10 + 1 for i, b in enumerate(polaridades)}
    return Respuesta(response_id=rid, platform=s, menciones=menciones,
                     reactivo_id=reactivo, polaridades=polaridades)


# ------------------------------------------------------------------ huella

def test_conf_f5_es_conf_f4_con_neutral_fuera_y_jueces_en_la_huella():
    f4, f5 = F.conf_f4("D"), F.conf_f5("D")
    assert f5.version.startswith("conf-f5+f-")
    r4, r5 = f4.regla_signo, f5.regla_signo
    assert dict(r4.signos)["neutral"] == 0 and "neutral" not in dict(r5.signos)
    assert set(r5.excluidas) == {"neutral", "pendiente"}
    assert dict(r5.signos) == {"mixto": 0, "negativo": -1, "positivo": 1}
    # Los jueces de la primera aparición, con los que se calculó.
    assert r5.jueces == P.huella_jueces(
        P.pares_elegibles(P.juez_version_primera))
    assert '"jueces"' in f5.canonico() and '"jueces"' not in f4.canonico()
    assert replace(f5, nombre="conf-f4", regla_signo=r4) == f4


def test_rec_f4_es_rec_f3_con_neutra_fuera_y_jueces_en_la_huella():
    f3, f4 = F.rec_f3("D"), F.rec_f4("D")
    assert f4.version.startswith("rec-f4+f-")
    e = f4.regla_etiqueta
    assert "neutra" in e.excluidas and "pendiente" in e.excluidas
    assert "neutra" not in dict(e.signos)
    assert e.jueces == RJ.huella_jueces(RJ.juez_version_primera)
    assert e.signo("neutra", "1.2") is None and e.signo("neutra", "1.4") is None
    assert e.signo("considerar", "1.4") == 1 and e.signo("evitar", "1.4") == -1
    assert replace(f4, nombre="rec-f3", regla_etiqueta=f3.regla_etiqueta) == f3


def test_rec_f4_lee_la_etiqueta_efectiva_con_la_decision_humana():
    """En `rec-f4` la etiqueta de una persona gana sobre el consenso
    y eso está en la huella; `rec-f1` a `rec-f3` no la llevan."""
    from segunlaia.scoring import recomendacion_bq as RB
    f4 = F.rec_f4("D")
    assert f4.regla_etiqueta.humana == RB.TABLA_DECISION
    assert '"humana"' in f4.canonico()
    for f in (F.rec_f1("D"), F.rec_f2("D"), F.rec_f3("D")):
        assert f.regla_etiqueta.humana == ""
        assert '"humana"' not in f.canonico()
    sin = replace(f4, regla_etiqueta=replace(f4.regla_etiqueta, humana=""))
    assert sin.version != f4.version


def test_el_rotulo_de_rec_f4_es_el_de_c11():
    """El rótulo que `poblar_indice` escribirá: C11 § 4 lo publica. Lleva la
    política de los tres jueces en toda superficie."""
    assert F.rec_f4("D").version == "rec-f4+f-7f79b9675f97"
    assert F.conf_f5("D").version == "conf-f5+f-5ff887f0d54a"


def test_cambiar_los_jueces_cambia_el_rotulo(monkeypatch):
    """Un juez más o menos en una superficie mueve las etiquetas: el rótulo
    tiene que moverse con ellas."""
    antes_c, antes_r = F.conf_f5("D").version, F.rec_f4("D").version
    monkeypatch.setattr(P, "JUECES_PILOTO", P.JUECES_PILOTO[:2])
    assert F.conf_f5("D").version != antes_c
    assert F.rec_f4("D").version != antes_r
    monkeypatch.undo()
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    assert F.conf_f5("D").version != antes_c
    assert F.rec_f4("D").version != antes_r


def test_la_huella_de_jueces_de_d2_y_d3_difiere_por_el_rotulo_del_juez():
    assert P.huella_jueces(P.pares_elegibles()) != RJ.huella_jueces()


# ------------------------------------------------------------- D2 conf-f5

def _conf(respuestas, marcas=("a", "b")):
    return visibilidad_categoria(respuestas, list(marcas), pesos=None,
                                 formula=F.conf_f5("D"))


def test_neutral_no_diluye_el_promedio_de_d2():
    """`a` positiva en una respuesta y neutral en otra: con conf-f4 la
    neutral promedia 0; con conf-f5 queda fuera y el puntaje es el de la
    positiva sola."""
    rs = [_resp("r1", "chatgpt", {"a": "positivo"}),
          _resp("r2", "chatgpt", {"a": "neutral"})]
    f4 = visibilidad_categoria(rs, ["a"], pesos=None, formula=F.conf_f4("D"))
    f5 = _conf(rs, ("a",))
    assert f5["a"].visibilidad == pytest.approx(2 * f4["a"].visibilidad)
    solo = visibilidad_categoria(rs[:1], ["a"], pesos=None, formula=F.conf_f5("D"))
    assert f5["a"].visibilidad == pytest.approx(solo["a"].visibilidad)


def test_la_neutral_sigue_ocupando_su_posicion_para_las_demas():
    """`a` neutral primero, `b` positiva segunda: `b` sigue segunda."""
    otra = _resp("r0", "chatgpt", {"a": "positivo"}, menciones={"a": 1})
    r = [otra, _resp("r1", "chatgpt", {"a": "neutral", "b": "positivo"})]
    con_a = _conf(r)
    sin_a = _conf([otra, _resp("r1", "chatgpt", {"b": "positivo"},
                               menciones={"b": 11})])
    assert con_a["b"].visibilidad < sin_a["b"].visibilidad


def test_mixto_sigue_valiendo_cero():
    rs = [_resp("r1", "chatgpt", {"a": "positivo"}),
          _resp("r2", "chatgpt", {"a": "mixto"})]
    f4 = visibilidad_categoria(rs, ["a"], pesos=None, formula=F.conf_f4("D"))
    assert _conf(rs, ("a",))["a"].visibilidad == pytest.approx(
        f4["a"].visibilidad)


def test_una_marca_solo_neutral_en_toda_superficie_no_tiene_numero():
    """Sin observaciones con signo no hay número: la misma regla que
    `pendiente`. Medido el 2026-10-23 en D3 (13 categorías): 0 de 520 pares
    marca-reactivo quedan así."""
    rs = [_resp(f"r{i}", s, {"a": "neutral"}) for i, s in enumerate(SUP)]
    with pytest.raises(ErrorVisibilidad):
        _conf(rs, ("a",))


# ------------------------------------------------------------- D3 rec-f4

def _rec(respuestas, marcas):
    return visibilidad_categoria(respuestas, list(marcas), pesos=None,
                                 formula=F.rec_f4("D"))


def test_neutra_no_diluye_el_promedio_de_d3():
    """1.2: `a` recomendada en r1 y neutra en r2. rec-f3 promedia la neutra
    como 0; rec-f4 la saca."""
    rs = []
    for reac, pos in (("1.2", "recomendada"), ("1.4", "considerar")):
        rs += [_resp(f"{reac}-1", "chatgpt", {"a": pos}, reactivo=reac),
               _resp(f"{reac}-2", "chatgpt", {"a": "neutra"}, reactivo=reac)]
    f3 = visibilidad_categoria(rs, ["a"], pesos=None, formula=F.rec_f3("D"))
    f4 = _rec(rs, ("a",))
    assert f4["a"].visibilidad == pytest.approx(2 * f3["a"].visibilidad)
