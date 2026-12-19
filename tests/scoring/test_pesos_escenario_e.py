"""Escenario E de pesos: «usado en el último mes» (encuesta de uso de plataformas).

Tres propiedades:

1. Los seis pesos se reproducen desde los porcentajes crudos guardados.
2. Agregar E no mueve la identidad de A–D: ni `formula_version` ni
   `dimension_id`. Los valores esperados son los que daba el código ANTES de
   que E existiera (calculados sobre el árbol sin E, mismas funciones).
3. Agregar E no mueve `sensibilidad_pesos`, que viaja en las filas de A–D
   sin entrar en su `dimension_id`.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.indice_bq import SIN_MARGEN, Clave

SUPERFICIES = {"chatgpt", "gemini", "google_ai_mode", "perplexity",
               "copilot", "claude"}


class TestPesosDeE:
    def test_los_crudos_son_los_publicados_por_la_encuesta(self):
        """El uso en el último mes de cada plataforma (ver `pesos.py`)."""
        assert PESOS.ENCUESTA_E == {
            "chatgpt": 49, "google_ai_mode": 36, "gemini": 33,
            "copilot": 10, "claude": 9, "perplexity": 2}
        assert PESOS.ENCUESTA_E_FUERA == {"otra": 3, "ninguna": 19}
        assert sum(PESOS.ENCUESTA_E.values()) == 139

    def test_los_pesos_son_los_declarados(self):
        assert PESOS.escenario("E") == {
            "chatgpt": 35.3, "google_ai_mode": 25.9, "gemini": 23.7,
            "copilot": 7.2, "claude": 6.5, "perplexity": 1.4}

    def test_cada_peso_se_reproduce_desde_los_crudos(self):
        total = sum(PESOS.ENCUESTA_E.values())
        assert PESOS.escenario("E") == {
            s: round(100 * v / total, 1) for s, v in PESOS.ENCUESTA_E.items()}

    def test_otra_y_ninguna_quedan_fuera_del_denominador(self):
        assert set(PESOS.ENCUESTA_E) == set(PESOS.escenario("E")) == SUPERFICIES
        assert not set(PESOS.ENCUESTA_E_FUERA) & SUPERFICIES

    def test_suma_100_exacto_y_normalizar_es_dividir_por_cien(self):
        assert sum(PESOS.escenario("E").values()) == pytest.approx(100.0,
                                                                  abs=1e-9)
        for s, pct in PESOS.escenario("E").items():
            assert PESOS.normalizados("E")[s] == pytest.approx(pct / 100,
                                                               abs=1e-12)

    def test_los_seis_salen_de_la_encuesta_y_dicen_el_predicado(self):
        assert set(PESOS.PROCEDENCIA_E) == SUPERFICIES
        for p in PESOS.PROCEDENCIA_E.values():
            assert p.tipo == PESOS.ESTUDIO
            assert "último mes" in p.nota
            assert "n=1.199" in p.nota

    def test_E_es_el_vigente_y_no_tiene_historico(self):
        assert PESOS.VIGENTE == "E"
        assert "E" not in PESOS.HISTORICOS
        assert PESOS.ETIQUETA["E"] == "Usado en el último mes"


#: `formula_version` y `dimension_id` de una clave de muestra para cada
#: (dimensión, escenario) A–D, calculados con el código sin E (be8a2790).
#: Las de D son las que el panel fijó hasta el 2026-11-23 y siguen en
#: `store.FORMULA_VERSION_OTROS_ESCENARIOS["D"]` para volver atrás.
HUELLAS_A_D = {
    ("visibilidad", "A"): ("vis-f5+f-82be98a7534d", "532328001c8c12b8ee77e71ca17949525c8af7e356abb78544d7afd07f2e4ee1"),
    ("visibilidad", "B"): ("vis-f5+f-3081cb99e11d", "8243264f3a6617f20efc2fe1ce782a2b30ce329800152620ce1363c8ec0728b1"),
    ("visibilidad", "C"): ("vis-f5+f-85ff622f7000", "ffba138a01a713c2e83de6ff4f4821182069672483ca709ad86e9c396aa10324"),
    ("visibilidad", "D"): ("vis-f5+f-50879da42341", "b9a5011548b0491c13ac77824f674d99904e255a266b9f4bb63ee91e014a6f26"),
    ("confiabilidad", "A"): ("conf-f8+f-2175a91acac4", "34870c61c2ab0b69a1ff302940664a8bee377d2f34f70ad31f7419ca71baeaa0"),
    ("confiabilidad", "B"): ("conf-f8+f-e15871d401ea", "6e3d00734e84a704267ab83136d84032bb42f081ebb8afcfd34ef81986954b63"),
    ("confiabilidad", "C"): ("conf-f8+f-2f075896e11e", "a804b966822f2f5ee19546ca1afa8f74d45f976601b44a3e502680d3ff961dff"),
    ("confiabilidad", "D"): ("conf-f8+f-0ae647e9975d", "5d1b4aafa70feebd2df80865ee0a82b0a9bd6e8bf65c1f89bb0bdd4c49237a18"),
    ("recomendacion_espontanea", "A"): ("rec-f7+f-066dadaf5cf5", "668c41b94bd6d383f570f6b3755ffb4f2a957e72c739fc3a158bbc7a90260d83"),
    ("recomendacion_espontanea", "B"): ("rec-f7+f-24575bd3aab2", "c6d42a1d0d6f966bfbde578f75f3f43ad17ff2c26a382a3465287f4c64066b3d"),
    ("recomendacion_espontanea", "C"): ("rec-f7+f-43d6b1251d89", "84427ad1b579d5f785c2b3ddcf985730693df01d2ad898751e6ebaf17b3ad087"),
    ("recomendacion_espontanea", "D"): ("rec-f7+f-410c42188682", "159f44583156e9f9758d8c7cc6e62d0e8a79f34e98d5f47572f96f186495610e"),
}


class TestIdentidadDeAaDNoSeMueve:
    @pytest.mark.parametrize("dim,esc", sorted(HUELLAS_A_D))
    def test_formula_version_y_dimension_id(self, dim, esc):
        f = F.de_dimension(dim, esc)
        clave = Clave(run_id="r", matcher_version="m", formula=f,
                      dimension=dim, brand_id="b", category_id="c",
                      confianza=SIN_MARGEN)
        assert (f.version, clave.dimension_id) == HUELLAS_A_D[(dim, esc)]

    def test_el_pin_de_D_del_panel_sigue_siendo_el_de_D(self):
        from segunlaia.api.panel import store
        for dim, fv in store.FORMULA_VERSION_OTROS_ESCENARIOS["D"].items():
            assert HUELLAS_A_D[(dim, "D")][0] == fv

    def test_el_pin_del_panel_es_E_y_lo_produce_scoring(self):
        """La huella de E que fija el panel es la que escribe scoring."""
        from segunlaia.api.panel import store
        assert store.ESCENARIO_PESOS == "E"
        fijadas = {**store.FORMULA_VERSION,
                   "recomendacion_espontanea":
                       store.FORMULA_VERSION_RECOMENDACION}
        assert set(fijadas) == {"visibilidad", "confiabilidad",
                                "recomendacion_espontanea"}
        for dim, fv in fijadas.items():
            assert F.de_dimension(dim, "E").version == fv
            assert F.de_dimension(dim).version == fv

    def test_E_tiene_su_propia_huella(self):
        """La huella lleva los pesos: E no puede colisionar con ninguna."""
        for dim in ("visibilidad", "confiabilidad",
                    "recomendacion_espontanea"):
            assert F.de_dimension(dim, "E").version not in {
                v for v, _ in HUELLAS_A_D.values()}


class TestSensibilidadNoIncluyeE:
    def test_el_rango_es_entre_A_y_D(self):
        assert PESOS.SENSIBILIDAD == ("A", "B", "C", "D")

    def test_cambiar_E_no_mueve_la_sensibilidad(self, monkeypatch):
        """Si E entrara al rango, unos pesos extremos en E lo agrandarían y
        repoblar D reescribiría `sensibilidad_pesos` bajo el mismo id."""
        from segunlaia.scoring.ranking import ficha_categoria
        from tests.scoring.test_superficie_sin_dato import CONF, _blumar
        rs, marcas = _blumar()
        antes = ficha_categoria(rs, marcas, None, formula=CONF)
        monkeypatch.setitem(PESOS.ESCENARIOS, "E", {"perplexity": 100.0})
        despues = ficha_categoria(rs, marcas, None, formula=CONF)
        for b in antes:
            assert despues[b].sensibilidad_pesos == antes[b].sensibilidad_pesos


class TestJuicioPorEscenario:
    def test_peso_es_juicio_sale_de_la_procedencia_del_escenario_de_la_fila(
            self, monkeypatch):
        """Si E declarara un peso por juicio, solo las filas de E lo dirían:
        las de D siguen con la procedencia de D. El panel muestra esa
        etiqueta, así que la fila no puede tomarla del escenario vigente."""
        from segunlaia.scoring.ranking import ficha_categoria
        from tests.scoring.test_superficie_sin_dato import _blumar
        otra = dict(PESOS.PROCEDENCIA_E,
                    chatgpt=PESOS.Procedencia(PESOS.JUICIO, "x"))
        monkeypatch.setitem(PESOS.PROCEDENCIA_POR_ESCENARIO, "E", otra)
        rs, marcas = _blumar()
        for esc, esperado in (("E", True), ("D", False)):
            fichas = ficha_categoria(rs, marcas, None,
                                     formula=F.conf_f8(esc))
            for f in fichas.values():
                s = {x.plataforma: x for x in f.superficies}
                assert s["chatgpt"].peso_es_juicio is esperado, esc
                assert s["perplexity"].peso_es_juicio is False, esc
