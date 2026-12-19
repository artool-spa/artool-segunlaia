"""Tests del registro de corridas."""
from __future__ import annotations

import pytest

from segunlaia.scoring.corridas import (
    ALPHA, CORRIDAS, CORRIDAS_DE_MEDICION, CORRIDAS_TECNICAS, CorridaDesconocida,
    CorridaNoComparable, MEDICION, TECNICA, comparables, corrida, es_tecnica,
    exigir_bateria_alpha, exigir_medicion,
)

ALPHA_REAL = "alpha-v1-20260919"
POC_REAL = "run-poc-20260829-1"
TECNICA_REAL = "ensayo-gemini-2"


class TestRegistro:
    def test_estan_las_diez_corridas(self):
        assert len(CORRIDAS) == 10

    def test_cada_corrida_se_declara_a_si_misma(self):
        for run_id, c in CORRIDAS.items():
            assert c.run_id == run_id

    def test_tipos_y_baterias_validos(self):
        for c in CORRIDAS.values():
            assert c.tipo in (MEDICION, TECNICA)
            assert c.bateria in ("alpha", "beta", "poc", "experimento")
            assert c.nota.strip(), f"{c.run_id} sin nota"

    def test_las_tres_tecnicas(self):
        assert CORRIDAS_TECNICAS == {
            "ensayo-gemini-2", "lente-smoke-20260912-1903",
            "sonda-scraped-20260922"}

    def test_tecnicas_y_medicion_particionan_el_registro(self):
        assert CORRIDAS_TECNICAS | CORRIDAS_DE_MEDICION == set(CORRIDAS)
        assert not (CORRIDAS_TECNICAS & CORRIDAS_DE_MEDICION)

    def test_una_corrida_desconocida_levanta(self):
        """No se asume un default: una corrida nueva que aparece sin declarar
        es justo el momento de decidir si entra a las métricas."""
        with pytest.raises(CorridaDesconocida):
            corrida("run-que-no-existe")

    def test_el_mensaje_dice_donde_declararla(self):
        with pytest.raises(CorridaDesconocida, match="corridas.py"):
            corrida("run-nuevo")


class TestCompuertas:
    def test_una_tecnica_no_pasa_a_metricas(self):
        for run_id in CORRIDAS_TECNICAS:
            assert es_tecnica(run_id)
            with pytest.raises(CorridaNoComparable):
                exigir_medicion(run_id)

    def test_una_medicion_pasa(self):
        assert exigir_medicion(ALPHA_REAL).tipo == MEDICION
        assert not es_tecnica(ALPHA_REAL)

    def test_visibilidad_solo_sobre_la_bateria_alpha(self):
        assert exigir_bateria_alpha(ALPHA_REAL).bateria == ALPHA

    def test_visibilidad_rechaza_la_poc(self):
        """Sobre una corrida de la POC saldría un número que no significa
        nada comparable, y el código no se caería solo."""
        with pytest.raises(CorridaNoComparable, match="denominador"):
            exigir_bateria_alpha(POC_REAL)

    def test_visibilidad_rechaza_el_experimento(self):
        with pytest.raises(CorridaNoComparable):
            exigir_bateria_alpha("lente-full-20260912")

    def test_visibilidad_rechaza_una_tecnica_de_bateria_alpha(self):
        """`ensayo-gemini-2` usa la batería Alpha y aun así no entra: es un
        ensayo de una superficie. La compuerta de medición va primero."""
        assert CORRIDAS[TECNICA_REAL].bateria == ALPHA
        with pytest.raises(CorridaNoComparable, match="infraestructura"):
            exigir_bateria_alpha(TECNICA_REAL)

    def test_la_compuerta_devuelve_la_corrida_para_poder_declararla(self):
        c = exigir_bateria_alpha(ALPHA_REAL)
        assert c.marcas == 427 and c.categorias == 55


class TestBeta:
    def test_la_beta_pasa_la_compuerta_del_indice(self):
        from segunlaia.scoring.corridas import exigir_bateria_del_indice
        assert exigir_bateria_del_indice("beta-v1-20261119").bateria == "beta"
        assert exigir_bateria_del_indice(ALPHA_REAL).bateria == ALPHA
        with pytest.raises(CorridaNoComparable):
            exigir_bateria_del_indice(POC_REAL)

    def test_la_cola_del_backoffice_sigue_solo_en_la_alpha(self):
        with pytest.raises(CorridaNoComparable):
            exigir_bateria_alpha("beta-v1-20261119")

    def test_la_beta_no_es_comparable_con_la_alpha(self):
        assert not comparables(ALPHA_REAL, "beta-v1-20261119")

    def test_la_beta_no_pregunta_carnes_ni_lacteos_y_los_puntua_en_alimentos(self):
        from segunlaia.scoring.corridas import puntuadas_en
        assert puntuadas_en("beta-v1-20261119") == {
            "carnes-avicola": "alimentos", "lacteos": "alimentos"}
        assert puntuadas_en(ALPHA_REAL) == {}
        assert puntuadas_en("run-sin-registrar") == {}


class TestComparabilidad:
    def test_el_unico_par_comparable_son_los_dos_brazos_de_la_poc_11(self):
        runs = sorted(CORRIDAS)
        pares = [(a, b) for a in runs for b in runs if a < b]
        assert [p for p in pares if comparables(*p)] == [
            ("run-poc11-api-nosearch-1", "run-poc11-api-search-1")]

    def test_para_la_bateria_alpha_no_hay_ningun_par(self):
        """`alpha-v1-20260919` es la única MEDICIÓN con ese instrumento, así
        que no hay serie de tiempo posible todavía. La primera es contra
        Alpha v2."""
        alpha = [r for r, c in CORRIDAS.items()
                 if c.bateria == ALPHA and c.tipo == MEDICION]
        assert alpha == [ALPHA_REAL]

    def test_una_corrida_es_comparable_consigo_misma(self):
        assert comparables(ALPHA_REAL, ALPHA_REAL)

    def test_las_tecnicas_nunca_son_comparables(self):
        assert not comparables(TECNICA_REAL, TECNICA_REAL)

    def test_no_alcanza_con_compartir_bateria(self):
        """Las dos corridas de la POC 1.1 comparten batería y universo; las
        de la POC 1.0 comparten batería pero NO universo (3 y 14 categorías)."""
        assert comparables("run-poc11-api-search-1", "run-poc11-api-nosearch-1")
        assert not comparables("run-poc-20260829-1", "run-poc11-api-search-1")


class TestComparabilidadConCorridasSinteticas:
    """La batería es parte del predicado, pero hoy ninguna pareja del
    registro real difiere SOLO en batería, así que el mutante que borra esa
    condición sobrevive contra el dato de hoy. Estas corridas sintéticas lo
    matan — y describen un caso perfectamente posible: una Alpha v2 acotada a
    20 marcas y 14 categorías compararía contra la POC 1.1 si la batería no
    contara."""

    @pytest.fixture
    def registro(self, monkeypatch):
        from segunlaia.scoring import corridas as mod
        from segunlaia.scoring.corridas import Corrida
        falso = {
            "alpha-chica": Corrida("alpha-chica", MEDICION, ALPHA, 20, 14, 3, "x"),
            "poc-igual": Corrida("poc-igual", MEDICION, "poc", 20, 14, 3, "x"),
            "alpha-gemela": Corrida("alpha-gemela", MEDICION, ALPHA, 20, 14, 3, "x"),
        }
        monkeypatch.setattr(mod, "CORRIDAS", falso)
        return mod

    def test_mismo_universo_y_distinta_bateria_NO_es_comparable(self, registro):
        assert not registro.comparables("alpha-chica", "poc-igual")

    def test_mismo_universo_y_misma_bateria_si(self, registro):
        assert registro.comparables("alpha-chica", "alpha-gemela")
