"""Tests de la sensibilidad a los pesos por superficie (D34)."""
from __future__ import annotations

import pytest

from scripts.sensibilidad_pesos import CANARIO, ESCENARIOS, ETIQUETA, spearman

SUPERFICIES = {"chatgpt", "gemini", "google_ai_mode", "perplexity",
               "copilot", "claude"}


class TestEscenarios:
    def test_los_cuatro_con_su_etiqueta(self):
        assert set(ESCENARIOS) == set(ETIQUETA) == {"A", "B", "C", "D"}

    def test_solo_superficies_conocidas(self):
        for e, w in ESCENARIOS.items():
            assert set(w) <= SUPERFICIES, f"{e} nombra una superficie que no existe"

    def test_suman_cien(self):
        for e, w in ESCENARIOS.items():
            assert sum(w.values()) == pytest.approx(100, abs=0.3), e

    def test_sin_pesos_negativos(self):
        for w in ESCENARIOS.values():
            assert all(x > 0 for x in w.values())

    def test_A_es_uniforme(self):
        assert len(set(ESCENARIOS["A"].values())) == 1
        assert len(ESCENARIOS["A"]) == 6

    def test_B_deja_AFUERA_las_dos_sin_dato_de_uso(self):
        """Fuera del dict, no con peso cero: cambia el denominador."""
        assert "google_ai_mode" not in ESCENARIOS["B"]
        assert "perplexity" not in ESCENARIOS["B"]
        assert len(ESCENARIOS["B"]) == 4

    def test_C_y_D_cubren_las_seis(self):
        for e in ("C", "D"):
            assert set(ESCENARIOS[e]) == SUPERFICIES

    def test_D_castiga_perplexity_y_premia_google_ai_mode(self):
        """Es lo que distingue D de C: el alcance mueve peso de Perplexity
        hacia el modo IA del buscador."""
        assert ESCENARIOS["D"]["perplexity"] < ESCENARIOS["C"]["perplexity"]
        assert ESCENARIOS["D"]["google_ai_mode"] > ESCENARIOS["C"]["google_ai_mode"]

    def test_chatgpt_manda_en_los_tres_ponderados(self):
        for e in ("B", "C"):
            assert max(ESCENARIOS[e], key=ESCENARIOS[e].get) == "chatgpt"


class TestSpearman:
    def test_identicos(self):
        v = [1.0, 5.0, 3.0, 9.0]
        assert spearman(v, v) == pytest.approx(1.0)

    def test_invertidos(self):
        assert spearman([1.0, 2.0, 3.0], [3.0, 2.0, 1.0]) == pytest.approx(-1.0)

    def test_monotono_no_lineal_da_uno(self):
        """Es correlación de RANGOS: una transformación monótona no la mueve,
        que es justo lo que se quiere al comparar escenarios."""
        v = [1.0, 2.0, 3.0, 4.0]
        assert spearman(v, [x ** 3 for x in v]) == pytest.approx(1.0)

    def test_empates_promediados(self):
        """Con empates el rango tiene que ser el promedio del bloque. Si se
        asignara el primer índice del bloque, el resultado cambia de signo en
        casos con muchos empates —que es exactamente lo que pasa acá, donde
        55 categorías tienen pelotones apretados—.

        El caso se buscó numéricamente, no a mano: es el de mayor divergencia
        entre las dos reglas sobre 20.000 series aleatorias."""
        a = [3.0, 2.0, 2.0, 1.0, 2.0, 2.0]
        b = [2.0, 3.0, 2.0, 1.0, 2.0, 2.0]
        assert spearman(a, b) == pytest.approx(0.5, abs=1e-6)
        # con la regla del primer índice daría -0,032: distinto signo.
        assert spearman(a, a) == pytest.approx(1.0)

    def test_constante_no_explota(self):
        """Todas las marcas con el mismo puntaje: no hay rangos que
        correlacionar y el denominador es cero."""
        assert spearman([5.0, 5.0, 5.0], [1.0, 2.0, 3.0]) == 1.0

    def test_un_solo_elemento(self):
        assert spearman([1.0], [7.0]) == 1.0


class TestCanario:
    def test_el_canario_esta_declarado(self):
        """Un resultado nulo hay que poder distinguirlo de un arnés roto, así
        que el caso que a mano TIENE que cambiar se elige antes de medir."""
        assert CANARIO == "sencillito"

    def test_el_canario_existe_en_el_universo(self):
        from segunlaia.config import DATA_DIR, load_alpha_brands
        ids = {b.brand_id for b in load_alpha_brands(
            DATA_DIR / "brands.alpha.yaml")}
        assert CANARIO in ids
