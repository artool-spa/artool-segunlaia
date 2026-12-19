"""Tests del piso de ruido, global y por categoría."""
from __future__ import annotations

import math
import statistics

import pytest

from segunlaia.scoring.piso_ruido import (
    CONFIANZA_DEFAULT, ErrorPisoRuido, Z, dispersion_es_real, piso_global,
    piso_por_categoria, sigma_diferencia,
)


def serie_constante(k, valor, corridas=3):
    return {f"m{i}": [valor + i * 10.0] * corridas for i in range(k)}


class TestSigmaDiferencia:
    def test_sin_variacion_entre_corridas_el_piso_es_cero(self):
        s, df = sigma_diferencia({"a": [10, 10, 10], "b": [20, 20, 20]}, 3)
        assert s == 0.0

    def test_divide_por_raiz_de_las_corridas(self):
        """La medición real promedia las 3 corridas, así que el piso que
        aplica es σ/√3 y no la σ de una corrida sola."""
        serie = {"a": [0.0, 10.0, 20.0], "b": [0.0, 0.0, 0.0]}
        s, _ = sigma_diferencia(serie, 3)
        assert s == pytest.approx(statistics.stdev([0, 10, 20]) / math.sqrt(3))

    def test_los_df_son_por_contrastes_independientes_no_por_pares(self):
        """k marcas dan k−1 contrastes independientes, no C(k,2). Contar
        pares infla los df y hace parecer precisa una estimación que no lo es."""
        _, df = sigma_diferencia(serie_constante(6, 0.0), 3)
        assert df == (3 - 1) * (6 - 1) == 10

    def test_una_sola_marca_no_tiene_diferencia_que_medir(self):
        with pytest.raises(ErrorPisoRuido):
            sigma_diferencia({"a": [1, 2, 3]}, 3)

    def test_corridas_desparejas(self):
        with pytest.raises(ErrorPisoRuido):
            sigma_diferencia({"a": [1, 2, 3], "b": [1, 2]}, 3)

    def test_una_sola_corrida_no_mide_nada(self):
        with pytest.raises(ErrorPisoRuido):
            sigma_diferencia({"a": [1], "b": [2]}, 1)

    def test_es_simetrico_en_el_orden_de_las_marcas(self):
        a = sigma_diferencia({"x": [1, 5, 3], "y": [2, 2, 9]}, 3)
        b = sigma_diferencia({"y": [2, 2, 9], "x": [1, 5, 3]}, 3)
        assert a == b


class TestPisoGlobal:
    def test_es_la_raiz_del_promedio_de_varianzas_no_el_promedio_de_sigmas(self):
        """La distinción vale 18 % sobre el dato real. El promedio de σ
        subestima: la varianza es lo que se promedia."""
        g = piso_global({"a": 2.0, "b": 6.0})
        assert g == pytest.approx(math.sqrt((4 + 36) / 2))
        assert g > statistics.mean([2.0, 6.0])

    def test_sin_categorias(self):
        with pytest.raises(ErrorPisoRuido):
            piso_global({})


class TestEncogimiento:
    def test_una_categoria_ruidosa_se_acerca_al_global(self):
        series = {f"c{i}": serie_constante(6, 0.0) for i in range(10)}
        series["rara"] = {"a": [0.0, 40.0, 80.0], "b": [0.0, 0.0, 0.0]}
        pisos, glob = piso_por_categoria(series)
        rara = pisos["rara"]
        assert rara.sigma < rara.sigma_cruda, "la estimación cruda tiene que encogerse"
        assert rara.sigma >= glob

    def test_el_encogido_queda_entre_la_estimacion_y_el_global(self):
        series = {"a": {"x": [0.0, 6.0, 12.0], "y": [0.0, 0.0, 0.0]},
                  "b": {"x": [0.0, 1.0, 2.0], "y": [0.0, 0.0, 0.0]},
                  "c": {"x": [0.0, 3.0, 6.0], "y": [0.0, 0.0, 0.0]}}
        pisos, glob = piso_por_categoria(series)
        for q in pisos.values():
            assert min(q.sigma_cruda, glob) - 1e-9 <= q.sigma <= max(q.sigma_cruda, glob) + 1e-9

    def test_sin_senal_entre_categorias_todas_van_al_global(self):
        """Si el dato no distingue una categoría de otra, la respuesta
        correcta es usar el piso global en todas — no inventar diferencias."""
        series = {f"c{i}": {"a": [0.0, 5.0, 10.0], "b": [0.0, 0.0, 0.0]}
                  for i in range(8)}
        pisos, glob = piso_por_categoria(series)
        assert all(q.peso == pytest.approx(0.0) for q in pisos.values())
        assert all(q.sigma == pytest.approx(glob) for q in pisos.values())

    def test_mas_marcas_mas_peso_a_la_estimacion_propia(self):
        series = {"chica": {"a": [0.0, 9.0, 18.0], "b": [0.0, 0.0, 0.0]}}
        series["grande"] = {f"m{i}": [0.0, 9.0 * (i % 2), 0.0] for i in range(14)}
        for i in range(6):
            series[f"r{i}"] = serie_constante(5, 0.0)
        pisos, _ = piso_por_categoria(series)
        assert pisos["grande"].peso > pisos["chica"].peso

    def test_campos_del_resultado(self):
        pisos, _ = piso_por_categoria({"a": serie_constante(4, 0.0),
                                       "b": serie_constante(3, 0.0)})
        q = pisos["a"]
        assert q.category_id == "a" and q.marcas == 4 and q.pares == 6
        assert q.df == 2 * 3

    def test_umbral_escala_con_la_confianza(self):
        pisos, _ = piso_por_categoria({"a": {"x": [0.0, 6.0, 12.0], "y": [0.0, 0.0, 0.0]},
                                       "b": serie_constante(4, 0.0)})
        q = pisos["a"]
        assert q.umbral("95") > q.umbral("90") > q.umbral("68")
        assert q.umbral("90") == pytest.approx(Z["90"] * q.sigma)
        with pytest.raises(TypeError):
            q.umbral()   # sin default: la vara se escribe, no se hereda

    def test_sin_categorias(self):
        with pytest.raises(ErrorPisoRuido):
            piso_por_categoria({})


class TestDispersionEsReal:
    def test_pisos_iguales_no_disparan(self):
        sig = {f"c{i}": 4.0 for i in range(20)}
        dfs = {f"c{i}": 10 for i in range(20)}
        obs, esp, p = dispersion_es_real(sig, dfs, simulaciones=200)
        assert obs == 0.0
        assert p == pytest.approx(1.0)

    def test_pisos_muy_distintos_con_muchos_df_si_disparan(self):
        sig = {f"c{i}": (1.0 if i % 2 else 9.0) for i in range(20)}
        dfs = {f"c{i}": 200 for i in range(20)}
        _, _, p = dispersion_es_real(sig, dfs, simulaciones=200)
        assert p < 0.05

    def test_pocos_df_no_alcanzan_para_afirmar_diferencia(self):
        """Con 2 df la estimación es tan ruidosa que una dispersión moderada
        es lo esperable bajo un piso uniforme. El test existe para que el
        método no se pueda usar para 'demostrar' diferencias que no hay."""
        sig = {f"c{i}": (3.0 if i % 2 else 5.0) for i in range(20)}
        dfs = {f"c{i}": 2 for i in range(20)}
        _, _, p = dispersion_es_real(sig, dfs, simulaciones=400)
        assert p > 0.05

    def test_es_determinista_con_la_misma_semilla(self):
        sig = {f"c{i}": 3.0 + i for i in range(6)}
        dfs = {f"c{i}": 8 for i in range(6)}
        a = dispersion_es_real(sig, dfs, simulaciones=100, semilla=7)
        b = dispersion_es_real(sig, dfs, simulaciones=100, semilla=7)
        assert a == b

    def test_una_sola_categoria(self):
        with pytest.raises(ErrorPisoRuido):
            dispersion_es_real({"a": 1.0}, {"a": 4})
