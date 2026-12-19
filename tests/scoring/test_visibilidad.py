"""Tests del indicador de Visibilidad.

Sin llamadas a APIs.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.marcas_bateria_v2 import MARCAS_BATERIA_V2
from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring.menciones import MatcherAlias
from dataclasses import replace as _replace

from segunlaia.scoring.formula import ErrorFormula, vis_f1, vis_f2
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Puntaje, Respuesta, UMBRAL_EMPATE,
    UMBRAL_HISTORICO_1_1_Y_1_3,
    agrupar_empates, percentil_hazen, percentiles_categoria, posiciones,
    posiciones_con_empate, visibilidad_categoria,
)

#: La fórmula vigente HASTA D47-D51. Los tests de esta sección fijan su
#: comportamiento porque es la vara contra la que se mide el delta: si deja de
#: reproducirse, el delta deja de significar algo.
F1 = vis_f1()
F2 = vis_f2()

TRAMOS = tuple((t.desde, t.hasta, t.puntos) for t in F1.tramos)

#: Variantes de F1 que SOLO cambian lo que antes eran parámetros sueltos.
#: Ahora viven en la huella, así que cada una es una fórmula distinta con un
#: `version` distinto — que es exactamente lo que se quiere probar.
F1_SIN_COPILOT = _replace(F1, incluir_copilot=False)
F1_PROM_DIRECTA = _replace(F1, prominencia_derivada=False)


def puntos_por_posicion(posicion):
    """La fórmula vieja no miraba el offset, así que un offset cualquiera
    reproduce exactamente su tabla."""
    return F1.evaluar(posicion, None if posicion is None else 1)[0]

def r(rid, plat, **menciones):
    return Respuesta(response_id=rid, platform=plat, menciones=dict(menciones))


def p(bid, vis):
    return Puntaje(brand_id=bid, visibilidad=vis, presencia_efectiva=100.0,
                   prominencia=vis, superficies=5, respuestas=30)


# --------------------------------------------------------------------------
# Tramos
# --------------------------------------------------------------------------

class TestTramos:
    @pytest.mark.parametrize("pos,esperado", [
        (1, 100), (2, 70), (3, 70), (4, 40), (10, 40),
        (11, 20), (99, 20), (None, 0),
    ])
    def test_tabla_completa(self, pos, esperado):
        assert puntos_por_posicion(pos) == esperado

    def test_los_bordes_de_cada_tramo(self):
        """Un off-by-one acá corre el puntaje de toda una marca."""
        for desde, hasta, puntos in TRAMOS:
            assert puntos_por_posicion(desde) == puntos
            if hasta is not None:
                assert puntos_por_posicion(hasta) == puntos
                assert puntos_por_posicion(hasta + 1) != puntos

    def test_los_tramos_no_dejan_huecos(self):
        for pos in range(1, 200):
            puntos_por_posicion(pos)   # no levanta

    def test_posicion_cero_es_error_no_cero_puntos(self):
        """Confundir 'no aparece' con 'posición 0' es un bug silencioso."""
        with pytest.raises(ErrorFormula):
            puntos_por_posicion(0)


# --------------------------------------------------------------------------
# Posiciones
# --------------------------------------------------------------------------

class TestPosiciones:
    def test_rank_por_pos_char(self):
        resp = r("x", "chatgpt", b=50, a=10, c=200)
        assert posiciones(resp, {"a", "b", "c"}) == {"a": 1, "b": 2, "c": 3}

    def test_solo_cuentan_las_marcas_del_universo(self):
        """§3.5: el universo de ranking es la categoría. Una marca de otra
        categoría no puede empujar un puesto abajo a quien sí compite."""
        resp = r("x", "chatgpt", ajena=1, a=10, b=20)
        assert posiciones(resp, {"a", "b"}) == {"a": 1, "b": 2}

    def test_desempate_por_brand_id(self):
        resp = r("x", "chatgpt", zeta=5, alfa=5)
        assert posiciones(resp, {"zeta", "alfa"}) == {"alfa": 1, "zeta": 2}


# --------------------------------------------------------------------------
# Promedio en dos etapas
# --------------------------------------------------------------------------

class TestPromedioEnDosEtapas:
    def test_una_superficie_con_pocas_respuestas_pesa_igual(self):
        """El punto entero del paso 3. `copilot` aporta 2 respuestas y las
        otras 6; promediando todo junto pesaría 6 % en vez de 1/6."""
        respuestas = [r(f"c{i}", "chatgpt", a=1) for i in range(6)]
        respuestas += [r("k1", "copilot")]        # copilot NO la menciona
        out = visibilidad_categoria(respuestas, ["a"], formula=F1)
        # dos etapas: (100 + 0) / 2 = 50. Todo junto daría 6*100/7 = 85,7.
        assert out["a"].visibilidad == pytest.approx(50.0)

    def test_copilot_ENTRA_por_default(self):
        """D24, cerrada por el equipo. La premisa de que Copilot había corrido con
        n=1 era falsa: a nivel categoría las seis superficies tienen 660
        filas con `run_index` 1, 2 y 3."""
        respuestas = [r(f"c{i}", "chatgpt", a=1) for i in range(6)]
        respuestas += [r("k1", "copilot")]
        out = visibilidad_categoria(respuestas, ["a"], formula=F1)
        assert out["a"].visibilidad == pytest.approx(50.0)
        assert out["a"].superficies == 2

    def test_incluir_copilot_vive_en_la_FORMULA_y_mueve_la_huella(self):
        """Era un parámetro con default: cambiarlo movía el puntaje de todas
        las marcas y `formula_version` salía idéntico. Ahora las dos cosas se
        mueven juntas o no se mueven."""
        respuestas = [r("c1", "chatgpt", a=1), r("k1", "copilot")]
        con = visibilidad_categoria(respuestas, ["a"], formula=F1)
        sin = visibilidad_categoria(respuestas, ["a"], formula=F1_SIN_COPILOT)
        assert con["a"].visibilidad != sin["a"].visibilidad
        assert F1.version != F1_SIN_COPILOT.version

    def test_no_se_puede_pasar_copilot_suelto(self):
        """La defensa real no es el hash: es que no existe la firma."""
        with pytest.raises(TypeError):
            visibilidad_categoria([r("c1", "chatgpt", a=1)], ["a"],
                                  formula=F1, incluir_copilot=False)


class TestPresenciaYProminencia:
    def test_marca_ausente_de_todas(self):
        out = visibilidad_categoria([r("c1", "chatgpt", b=1)], ["a", "b"], formula=F1)
        assert out["a"].visibilidad == 0.0
        assert out["a"].presencia == 0.0
        assert out["a"].prominencia is None, "prominencia indefinida, no 0"

    def test_prominencia_derivada_multiplica_exacto(self):
        """D27 opción (a): la ficha tiene que cerrar con la calculadora.

        `b=2` y no `b=0`: `pos_char` es 1-BASED en C10, así que 0 no es un
        offset que la tabla pueda contener. El test lo usaba y pasaba porque
        la fórmula vieja no miraba el offset; D49 sí, y la validación lo
        atrapó. Es un fixture que mentía, no un cambio de comportamiento.
        """
        respuestas = [r("c1", "chatgpt", a=1), r("c2", "chatgpt"),
                      r("g1", "gemini", a=1, b=2)]
        out = visibilidad_categoria(respuestas, ["a", "b"], formula=F1)
        q = out["a"]
        assert q.presencia * q.prominencia / 100 == pytest.approx(q.visibilidad)

    def test_prominencia_directa_no_cierra_y_esa_es_la_diferencia(self):
        respuestas = [r("c1", "chatgpt", a=1), r("c2", "chatgpt"),
                      r("g1", "gemini", b=1, a=2)]
        directa = visibilidad_categoria(respuestas, ["a", "b"],
                                        formula=F1_PROM_DIRECTA)["a"]
        assert (directa.presencia * directa.prominencia / 100
                != pytest.approx(directa.visibilidad))

    def test_la_definicion_de_prominencia_MUEVE_LA_HUELLA(self):
        """La condición que el operador puso antes del primer INSERT. Darla vuelta
        cambiaba `prominencia` en las 427 marcas con el mismo rótulo."""
        assert F1.version != F1_PROM_DIRECTA.version
        assert F1.prominencia_derivada is not F1_PROM_DIRECTA.prominencia_derivada

    def test_no_se_puede_pasar_prominencia_suelta(self):
        with pytest.raises(TypeError):
            visibilidad_categoria([r("c1", "chatgpt", a=1)], ["a"],
                                  formula=F1, prominencia_derivada=False)


class TestEntradasImposibles:
    def test_categoria_vacia(self):
        with pytest.raises(ErrorVisibilidad):
            visibilidad_categoria([r("c1", "chatgpt")], [])

    def test_marcas_repetidas(self):
        with pytest.raises(ErrorVisibilidad):
            visibilidad_categoria([r("c1", "chatgpt")], ["a", "a"])

    def test_sin_respuestas_utilizables(self):
        with pytest.raises(ErrorVisibilidad):
            visibilidad_categoria([r("k", "copilot", a=1)], ["a"],
                                  formula=F1_SIN_COPILOT)


# --------------------------------------------------------------------------
# Empates
# --------------------------------------------------------------------------

class TestEmpates:
    def test_agrupa_lo_que_no_se_distingue_del_ruido(self):
        g = agrupar_empates([p("a", 73.3), p("b", 73.1), p("c", 50.0)], umbral=5.31)
        assert [[x.brand_id for x in grupo] for grupo in g] == [["a", "b"], ["c"]]

    def test_banca_no_tiene_un_primer_lugar_sino_dos(self):
        """0,2 puntos es 1/16 del umbral más permisivo."""
        for umbral in UMBRAL_EMPATE.values():
            g = agrupar_empates([p("banco-de-chile", 73.3), p("bci", 73.1)], umbral)
            assert len(g) == 1

    def test_el_grupo_se_ancla_al_primero_no_al_anterior(self):
        """Sin el ancla, una cadena de casi-empates funde la categoría entera:
        100, 96, 92, 88 quedarían todos juntos con umbral 5."""
        g = agrupar_empates([p("a", 100), p("b", 96), p("c", 92), p("d", 88)],
                            umbral=5.0)
        assert [[x.brand_id for x in grupo] for grupo in g] == [
            ["a", "b"], ["c", "d"]]

    def test_umbral_cero_no_empata_nada(self):
        g = agrupar_empates([p("a", 50.0), p("b", 50.0)], umbral=0.0)
        assert len(g) == 2

    def test_umbral_negativo_es_error(self):
        with pytest.raises(ErrorVisibilidad):
            agrupar_empates([p("a", 1.0)], umbral=-1)

    def test_posiciones_estilo_deportivo(self):
        pos = posiciones_con_empate(
            [p("a", 100), p("b", 99), p("c", 50), p("d", 10)], umbral=5.0)
        assert pos == {"a": 1, "b": 1, "c": 3, "d": 4}

    def test_orden_estable_dentro_del_grupo(self):
        g = agrupar_empates([p("zeta", 50.0), p("alfa", 50.0)], umbral=5.0)
        assert [x.brand_id for x in g[0]] == ["alfa", "zeta"]


class TestPercentil:
    @pytest.mark.parametrize("n,esperado_primero", [
        (3, 83.33), (7, 92.86), (18, 97.22),
    ])
    def test_hazen_premia_ganar_en_categoria_grande(self, n, esperado_primero):
        """El textual (n−r)/(n−1) da 100 en las tres, y deja el ranking
        global arrancando con un empate de 55 marcas."""
        assert percentil_hazen(1, n) == pytest.approx(esperado_primero, abs=0.01)

    def test_nadie_queda_en_100_ni_en_0(self):
        for n in range(1, 20):
            assert 0 < percentil_hazen(1, n) < 100
            assert 0 < percentil_hazen(n, n) < 100

    def test_monotono(self):
        vals = [percentil_hazen(i, 11) for i in range(1, 12)]
        assert vals == sorted(vals, reverse=True)

    def test_posicion_fuera_de_rango(self):
        with pytest.raises(ErrorVisibilidad):
            percentil_hazen(0, 5)
        with pytest.raises(ErrorVisibilidad):
            percentil_hazen(6, 5)

    def test_el_percentil_hereda_el_empate(self):
        """Sin esto, el piso de ruido se respeta dentro de la categoría y se
        viola en el ranking global, que es donde más se mira."""
        pcts = percentiles_categoria(
            [p("a", 100), p("b", 99), p("c", 50)], umbral=5.0)
        assert pcts["a"] == pcts["b"] != pcts["c"]


# --------------------------------------------------------------------------
# Reproducción de `banca` contra dato real
# --------------------------------------------------------------------------



class TestPesosPorSuperficie:
    """El peso reemplaza el promedio simple ENTRE superficies. No toca la
    mecánica de adentro de cada una."""

    @pytest.fixture
    def respuestas(self):
        # chatgpt ve a `a` primera siempre; gemini nunca la ve.
        return ([r(f"c{i}", "chatgpt", a=1) for i in range(3)]
                + [r(f"g{i}", "gemini") for i in range(3)])

    def test_sin_pesos_es_promedio_simple(self, respuestas):
        out = visibilidad_categoria(respuestas, ["a"], formula=F1)
        assert out["a"].visibilidad == pytest.approx(50.0)

    def test_el_peso_corre_el_puntaje(self, respuestas):
        out = visibilidad_categoria(respuestas, ["a"], formula=F1,
                                    pesos={"chatgpt": 75, "gemini": 25})
        assert out["a"].visibilidad == pytest.approx(75.0)

    def test_los_pesos_se_normalizan_por_su_suma(self, respuestas):
        """Escalar todos los pesos no puede cambiar el resultado."""
        a = visibilidad_categoria(respuestas, ["a"], formula=F1,
                                  pesos={"chatgpt": 3, "gemini": 1})
        b = visibilidad_categoria(respuestas, ["a"], formula=F1,
                                  pesos={"chatgpt": 300, "gemini": 100})
        assert a["a"].visibilidad == pytest.approx(b["a"].visibilidad)

    def test_peso_cero_saca_la_superficie_del_DENOMINADOR(self, respuestas):
        """La trampa del escenario B: pesar 0 sobre un denominador de 6 no es
        lo mismo que sacar la superficie. Con gemini en 0, el puntaje es el
        de chatgpt solo — no la mitad."""
        out = visibilidad_categoria(respuestas, ["a"], formula=F1,
                                    pesos={"chatgpt": 50, "gemini": 0})
        assert out["a"].visibilidad == pytest.approx(100.0)
        assert out["a"].superficies == 1

    def test_superficie_ausente_del_dict_equivale_a_peso_cero(self, respuestas):
        con_cero = visibilidad_categoria(respuestas, ["a"], formula=F1,
                                         pesos={"chatgpt": 50, "gemini": 0})
        sin_clave = visibilidad_categoria(respuestas, ["a"], pesos={"chatgpt": 50}, formula=F1)
        assert con_cero["a"].visibilidad == sin_clave["a"].visibilidad

    def test_una_superficie_con_peso_pero_sin_dato_no_infla_el_denominador(self):
        """Si `perplexity` no corrió en esta categoría, su peso no puede
        diluir el puntaje: sale del denominador junto con su dato."""
        resp = [r("c1", "chatgpt", a=1)]
        out = visibilidad_categoria(resp, ["a"], formula=F1,
                                    pesos={"chatgpt": 30, "perplexity": 70})
        assert out["a"].visibilidad == pytest.approx(100.0)
        assert out["a"].superficies == 1

    def test_presencia_usa_los_mismos_pesos(self):
        """El VALOR de presencia, no la identidad de D27: con prominencia
        derivada, `presencia × prominencia / 100 == visibilidad` se cumple
        por construcción aunque presencia esté mal ponderada. Ese test no
        prueba nada — hay que mirar el número."""
        # chatgpt la ve en 2 de 2; gemini en 0 de 2. Presencia simple = 50 %.
        resp = [r("c1", "chatgpt", a=1), r("c2", "chatgpt", a=1),
                r("g1", "gemini"), r("g2", "gemini")]
        simple = visibilidad_categoria(resp, ["a"], formula=F1)
        assert simple["a"].presencia == pytest.approx(50.0)
        pesada = visibilidad_categoria(resp, ["a"], formula=F1,
                                       pesos={"chatgpt": 90, "gemini": 10})
        assert pesada["a"].presencia == pytest.approx(90.0)

    def test_D27_cierra_tambien_bajo_pesos(self):
        resp = ([r("c1", "chatgpt", a=1), r("c2", "chatgpt")]
                + [r("g1", "gemini", a=5, b=1)])
        q = visibilidad_categoria(resp, ["a", "b"], formula=F1,
                                  pesos={"chatgpt": 80, "gemini": 20})["a"]
        assert q.presencia * q.prominencia / 100 == pytest.approx(q.visibilidad)

    def test_pesos_negativos_son_error(self, respuestas):
        with pytest.raises(ErrorVisibilidad):
            visibilidad_categoria(respuestas, ["a"], formula=F1,
                                  pesos={"chatgpt": 1, "gemini": -1})

    def test_todos_los_pesos_en_cero_es_error(self, respuestas):
        """Lo atrapa la guarda de entrada, que dice por qué, y no el error
        genérico de más abajo."""
        with pytest.raises(ErrorVisibilidad, match="todos los pesos son cero"):
            visibilidad_categoria(respuestas, ["a"], formula=F1,
                                  pesos={"chatgpt": 0, "gemini": 0})

    def test_ninguna_superficie_con_dato_tiene_peso(self, respuestas):
        with pytest.raises(ErrorVisibilidad, match="ninguna superficie"):
            visibilidad_categoria(respuestas, ["a"], pesos={"perplexity": 100})
