"""Fórmula de D3 (`rec-f1`): posición entre las marcas de la misma etiqueta,
signo de la etiqueta, 1.2 y 1.4 a partes iguales. Sin red.

Cada número esperado está calculado a mano en el comentario del caso, con la
tabla de tramos D49 (100 · 80 · 60 · 40 dentro de 1.000 caracteres · 20 más
allá con presencia 0 · 0 ausente).
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Respuesta, visibilidad_categoria)

REC = F.rec_f1()


def _r(rid, reactivo, men, etq, plataforma="chatgpt", grupos=()):
    return Respuesta(response_id=rid, platform=plataforma, menciones=men,
                     grupos_lista=tuple(frozenset(g) for g in grupos),
                     polaridades=etq, reactivo_id=reactivo)


def _q(respuestas, marcas="abcd", pesos=None, formula=REC):
    return visibilidad_categoria(respuestas, list(marcas), pesos=pesos,
                                 formula=formula)


def test_la_posicion_se_cuenta_dentro_de_la_etiqueta():
    # 1.4: a@10 considerar (1.º de considerar → 100), b@20 evitar (1.º de
    #      evitar → −100), c@30 considerar (2.º → 80), d ausente → 0.
    # 1.2: a@5 recomendada (100), b@50 neutra (1.º de neutra → 100 × 0 = 0).
    # D3 = promedio de los dos reactivos:
    #   a (100+100)/2 = 100 · b (−100+0)/2 = −50 · c (80+0)/2 = 40 · d 0
    # Presencia (tramo de la posición dentro de la etiqueta):
    #   a 100 · b 100 · c (100+0)/2 = 50 · d 0 → prominencia c = 40/50×100 = 80
    q = _q([
        _r("r14", "1.4", {"a": 10, "b": 20, "c": 30},
           {"a": "considerar", "b": "evitar", "c": "considerar"}),
        _r("r12", "1.2", {"a": 5, "b": 50},
           {"a": "recomendada", "b": "neutra"}),
    ])
    assert {k: v.visibilidad for k, v in q.items()} == pytest.approx(
        {"a": 100, "b": -50, "c": 40, "d": 0})
    assert {k: v.presencia_efectiva for k, v in q.items()} == pytest.approx(
        {"a": 100, "b": 100, "c": 50, "d": 0})
    assert q["c"].prominencia == pytest.approx(80)
    assert q["d"].prominencia is None


def test_la_primera_a_evitar_vale_menos_100_aunque_este_al_final():
    # Cuatro considerar al inicio; la evitada está en el carácter 1.500.
    # Con posición global sería 5.ª y más allá de 1.000 → 20 × −1 = −20.
    # Dentro de su etiqueta es la 1.ª → −100. Sus tres compañeras siguientes
    # de evitar: 2.ª −80, 3.ª −60, 4.ª más allá de 1.000 → −20 (presencia 0).
    men = {"a": 1, "b": 2, "c": 3, "d": 4,
           "e": 1500, "f": 1600, "g": 1700, "h": 1800}
    etq = {**{x: "considerar" for x in "abcd"}, **{x: "evitar" for x in "efgh"}}
    q = _q([_r("r14", "1.4", men, etq),
            _r("r12", "1.2", {}, {})], marcas="abcdefgh")
    # 1.2 no nombra a nadie: aporta 0 a todas → D3 = puntaje de 1.4 / 2.
    assert q["e"].visibilidad == pytest.approx(-50)
    assert q["f"].visibilidad == pytest.approx(-40)
    assert q["g"].visibilidad == pytest.approx(-30)
    assert q["h"].visibilidad == pytest.approx(-10)
    assert q["h"].presencia_efectiva == pytest.approx(0)
    # d es la 4.ª de considerar, dentro de 1.000 → 40 / 2 = 20
    assert q["d"].visibilidad == pytest.approx(20)


def test_pendiente_queda_fuera_del_promedio_y_no_ocupa_posicion():
    # 1.4, dos respuestas de chatgpt:
    #   r1: b@5 pendiente, a@10 considerar, c@30 considerar → a 1.º (100),
    #       c 2.º (80); b no se promedia ni le quita el primer puesto a a.
    #   r2: a@10 considerar → 100; b y c ausentes → 0.
    # 1.4: a (100+100)/2 = 100 · b solo r2 → 0 · c (80+0)/2 = 40
    # 1.2: nadie → 0. D3: a 50 · b 0 · c 20
    q = _q([
        _r("r1", "1.4", {"b": 5, "a": 10, "c": 30},
           {"b": "pendiente", "a": "considerar", "c": "considerar"}),
        _r("r2", "1.4", {"a": 10}, {"a": "considerar"}),
        _r("r3", "1.2", {}, {}),
    ])
    assert q["a"].visibilidad == pytest.approx(50)
    assert q["b"].visibilidad == pytest.approx(0)
    assert q["c"].visibilidad == pytest.approx(20)


def test_la_lista_promedia_solo_entre_las_de_la_misma_etiqueta():
    # Lista {a, b, c}: a y c considerar, b evitar.
    # considerar: a 1.º (100), c 2.º (80) → la lista los iguala en 90.
    # evitar: b 1.º → −100 (sola en su etiqueta, la lista no la toca).
    # 1.2 vacía → D3 = mitad: a 45 · c 45 · b −50.
    q = _q([_r("r14", "1.4", {"a": 10, "b": 20, "c": 30},
               {"a": "considerar", "b": "evitar", "c": "considerar"},
               grupos=[{"a", "b", "c"}]),
            _r("r12", "1.2", {}, {})])
    assert q["a"].visibilidad == pytest.approx(45)
    assert q["c"].visibilidad == pytest.approx(45)
    assert q["b"].visibilidad == pytest.approx(-50)


def test_pesos_por_superficie_dentro_de_cada_reactivo():
    # a: 1.2 chatgpt recomendada 1.º (100), 1.2 claude ausente (0);
    #    1.4 chatgpt ausente (0), 1.4 claude evitar 1.º (−100).
    # pesos chatgpt 3, claude 1 → 1.2: (3·100 + 0)/4 = 75 ; 1.4: (0 − 100)/4 = −25
    # D3 = (75 − 25)/2 = 25
    q = _q([_r("1", "1.2", {"a": 1}, {"a": "recomendada"}, "chatgpt"),
            _r("2", "1.2", {}, {}, "claude"),
            _r("3", "1.4", {}, {}, "chatgpt"),
            _r("4", "1.4", {"a": 1}, {"a": "evitar"}, "claude")],
           marcas="ab", pesos={"chatgpt": 3, "claude": 1})
    assert q["a"].visibilidad == pytest.approx(25)


def test_una_marca_de_otra_categoria_no_ocupa_posicion():
    # x no está en el universo {a, b}: a es 1.ª de considerar aunque x vaya
    # antes con la misma etiqueta.
    q = _q([_r("r14", "1.4", {"x": 1, "a": 10},
               {"x": "considerar", "a": "considerar"}),
            _r("r12", "1.2", {}, {})], marcas="ab")
    assert q["a"].visibilidad == pytest.approx(50)


def test_etiqueta_del_otro_reactivo_levanta():
    with pytest.raises(ErrorVisibilidad):
        _q([_r("r14", "1.4", {"a": 1}, {"a": "recomendada"}),
            _r("r12", "1.2", {}, {})])


def test_mencion_sin_etiqueta_levanta():
    with pytest.raises(ErrorVisibilidad):
        _q([_r("r14", "1.4", {"a": 1}, {}), _r("r12", "1.2", {}, {})])


def test_un_reactivo_sin_respuestas_levanta():
    # «a partes iguales» no se puede cumplir con un solo reactivo.
    with pytest.raises(ErrorVisibilidad):
        _q([_r("r14", "1.4", {"a": 1}, {"a": "considerar"})])


def test_reactivo_ajeno_levanta():
    with pytest.raises(ErrorVisibilidad):
        _q([_r("r13", "1.3", {}, {}), _r("r14", "1.4", {}, {}),
            _r("r12", "1.2", {}, {})])


# --- rótulo ------------------------------------------------------------

def test_rotulo_y_huella():
    assert REC.version.startswith("rec-f1+f-")
    assert REC.reactivos == ("1.2", "1.4")
    assert REC.regla_atribucion == F.ATRIBUCION_C11
    assert REC.regla_signo is None
    assert "regla_etiqueta" in REC.canonico()
    # la etiqueta y las categorías mueven la huella
    from dataclasses import replace
    otra = replace(REC.regla_etiqueta, categorias=("banca",))
    assert replace(REC, regla_etiqueta=otra).huella != REC.huella


def test_las_formulas_sin_etiqueta_conservan_su_huella():
    # Si la clave nueva entrara con None, cambiaría la huella de las filas
    # publicadas de conf-f3 y vis-f3.
    assert "regla_etiqueta" not in F.conf_f3().canonico()
    assert "regla_etiqueta" not in F.vis_f3().canonico()


def test_de_dimension_cruza_contra_el_yaml():
    f = F.de_dimension("recomendacion_espontanea")
    assert f == F.rec_f7()
    # rec-f3: misma regla que rec-f1 salvo la lista, fuera de la huella
    from dataclasses import replace
    assert replace(REC.regla_etiqueta, categorias=()) == F.rec_f3().regla_etiqueta


def test_con_escenario_conserva_la_regla():
    assert F.rec_f1("A").regla_etiqueta == REC.regla_etiqueta
    assert REC.con_escenario("A").regla_etiqueta == REC.regla_etiqueta
