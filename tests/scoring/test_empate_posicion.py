"""Empate de posición dentro de una respuesta (`ReglaEmpate`, rango medio).

Con `alias-v9` madre e hija pueden empezar en el mismo `pos_char` («BHP» y
«BHP Escondida»), y un alias compartido también. Las fórmulas con
`EMPATE_RANGO_MEDIO` (`vis-f5`, `conf-f6`, `rec-f5`) les dan a las marcas
empatadas el promedio de los puntos y la presencia de los puestos que ocupan
juntas; las anteriores desempatan por `brand_id`.

Tramos de `vis-f4`/`vis-f5` (D49): puesto 1 → 100, 2 → 80, 3 → 60, 4+ → 40
dentro de los primeros caracteres. Sin BigQuery.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring.recomendacion import evaluar_por_etiqueta
from segunlaia.scoring.visibilidad import (Respuesta, evaluar_respuesta,
                                           visibilidad_categoria)

UNIVERSO = {"codelco", "bhp-chile", "escondida", "sqm"}


def respuesta(menciones, grupos=(), polaridades=None, reactivo="1.1"):
    return Respuesta(response_id="r", platform="chatgpt", menciones=menciones,
                     grupos_lista=grupos, polaridades=polaridades or {},
                     reactivo_id=reactivo)


#: Codelco primero; BHP y Escondida empiezan en el mismo carácter; SQM después.
EMPATE = {"codelco": 1, "bhp-chile": 30, "escondida": 30, "sqm": 60}


def puntos(formula, r, universo=UNIVERSO):
    return {b: p for b, (p, _) in evaluar_respuesta(r, universo, formula).items()}


def test_vis_f5_madre_e_hija_en_el_mismo_caracter_reciben_el_rango_medio():
    p = puntos(F.vis_f5(), respuesta(EMPATE))
    assert p["bhp-chile"] == p["escondida"] == (80 + 60) / 2, (
        "las dos ocupan los puestos 2 y 3: cada una recibe el promedio, no "
        "el que le toca por orden alfabético del brand_id")
    assert (p["codelco"], p["sqm"]) == (100, 40)


def test_vis_f5_conserva_el_total_de_la_respuesta():
    r = respuesta(EMPATE)
    assert sum(puntos(F.vis_f5(), r).values()) == sum(puntos(F.vis_f4(), r).values())


def test_vis_f4_sigue_desempatando_por_brand_id():
    """Las filas publicadas con `vis-f4` se reproducen igual."""
    p = puntos(F.vis_f4(), respuesta(EMPATE))
    assert (p["bhp-chile"], p["escondida"]) == (80, 60)


def test_sin_empate_vis_f5_es_vis_f4():
    r = respuesta({"codelco": 1, "bhp-chile": 30, "escondida": 31, "sqm": 60})
    assert puntos(F.vis_f5(), r) == puntos(F.vis_f4(), r)


def test_la_presencia_tambien_se_promedia():
    """Puestos 3 y 4 más allá del carácter 1000: el 3 vale (60, 100) y el 4
    (20, 0), así que la presencia difiere y el promedio se nota."""
    r = respuesta({"codelco": 1, "sqm": 2, "bhp-chile": 5000, "escondida": 5000})
    ev4 = evaluar_respuesta(r, UNIVERSO, F.vis_f4())
    assert (ev4["bhp-chile"], ev4["escondida"]) == ((60, 100), (20, 0))
    ev = evaluar_respuesta(r, UNIVERSO, F.vis_f5())
    assert ev["bhp-chile"] == ev["escondida"] == (40, 50)


def test_tres_empatadas_reparten_tres_puestos():
    r = respuesta({"codelco": 10, "bhp-chile": 10, "escondida": 10, "sqm": 60})
    p = puntos(F.vis_f5(), r)
    assert p["codelco"] == p["bhp-chile"] == p["escondida"] == (100 + 80 + 60) / 3
    assert p["sqm"] == 40


def test_marca_fuera_del_universo_no_ocupa_puesto_ni_empata():
    r = respuesta({"codelco": 1, "bhp-chile": 30, "fuera": 30, "sqm": 60})
    p = puntos(F.vis_f5(), r, {"codelco", "bhp-chile", "sqm"})
    assert p["bhp-chile"] == 80


def test_empate_de_posicion_y_lista_juntos_conservan_el_total():
    """El rango medio va antes que el promedio de la lista (D50): los dos
    conservan el total."""
    r = respuesta(EMPATE, grupos=(frozenset({"escondida", "sqm"}),))
    p5, p4 = puntos(F.vis_f5(), r), puntos(F.vis_f4(), r)
    assert sum(p5.values()) == sum(p4.values())
    assert p5["escondida"] == p5["sqm"] == ((80 + 60) / 2 + 40) / 2
    assert p5["bhp-chile"] == (80 + 60) / 2


def test_conf_f6_aplica_el_rango_medio_antes_del_signo():
    pol = {"codelco": "positivo", "bhp-chile": "positivo",
           "escondida": "negativo", "sqm": "positivo"}
    r = respuesta(EMPATE, polaridades=pol, reactivo="1.3")
    q = visibilidad_categoria([r], sorted(UNIVERSO), formula=F.conf_f6())
    assert q["bhp-chile"].visibilidad == pytest.approx(70.0)
    assert q["escondida"].visibilidad == pytest.approx(-70.0)


def test_rec_f5_aplica_el_rango_medio_dentro_de_la_etiqueta():
    pol = {"codelco": "recomendada", "bhp-chile": "recomendada",
           "escondida": "recomendada", "sqm": "recomendada"}
    r = respuesta(EMPATE, polaridades=pol, reactivo="1.2")
    p = evaluar_por_etiqueta(r, UNIVERSO, F.rec_f5())
    assert p["bhp-chile"][0] == p["escondida"][0] == (80 + 60) / 2
    p4 = evaluar_por_etiqueta(r, UNIVERSO, F.rec_f4())
    assert (p4["bhp-chile"][0], p4["escondida"][0]) == (80, 60)


def test_de_dimension_calcula_las_formulas_con_rango_medio():
    assert [F.de_dimension(k).nombre for k in
            ("visibilidad", "confiabilidad", "recomendacion_espontanea")] == \
        ["vis-f5", "conf-f8", "rec-f7"]


def test_la_regla_entra_en_la_huella_y_solo_cuando_existe():
    assert F.vis_f5().huella != F.vis_f4().huella
    assert "regla_empate" in F.vis_f5().canonico()
    assert "regla_empate" not in F.vis_f4().canonico()


def test_regla_de_empate_desconocida_levanta():
    with pytest.raises(F.ErrorFormula):
        F.ReglaEmpate(tipo="brand_id")
