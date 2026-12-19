"""Tests de la configuración de pesos por superficie (D34, D35)."""
from __future__ import annotations

import pytest

from segunlaia.scoring.pesos import (
    ESCENARIOS, ESTUDIO, ETIQUETA, ErrorPesos, JUICIO, PROCEDENCIA,
    PROCEDENCIA_E, VIGENTE, escenario, normalizados, procedencia,
    procedencia_de, superficies_por_juicio, vigentes,
)

SUPERFICIES = {"chatgpt", "gemini", "google_ai_mode", "perplexity",
               "copilot", "claude"}


class TestSumanUno:
    """Lo que el índice usa tiene que sumar 1, siempre."""

    @pytest.mark.parametrize("nombre", sorted(ESCENARIOS))
    def test_todo_escenario_normalizado_suma_uno(self, nombre):
        assert sum(normalizados(nombre).values()) == pytest.approx(1.0, abs=1e-12)

    def test_los_vigentes_suman_uno(self):
        assert sum(vigentes().values()) == pytest.approx(1.0, abs=1e-12)

    def test_el_vigente_D_suma_100_EXACTO(self):
        """RETIRADO el test que fijaba que los declarados NO suman 100.

        Era correcto para los pesos redondeados anteriores —A daba 100,2 y D
        daba 99,8— y existía para que nadie 'arreglara' la tabla sin saber
        qué tocaba. **Con los pesos de D48 deja de aplicar a D**, que suma
        100,00 exacto porque los seis vienen medidos de la misma ola del
        estudio. Afirmarlo sigue siendo necesario, pero al revés.

        Los otros tres escenarios siguen redondeados y siguen sin sumar 100,
        así que la normalización no se saca: lo que se retira es la
        afirmación sobre D, no la mecánica.
        """
        assert sum(escenario("D").values()) == pytest.approx(100.0, abs=1e-9)
        assert sum(escenario("A").values()) == pytest.approx(100.2, abs=0.01)
        for n in ESCENARIOS:
            assert sum(escenario(n).values()) == pytest.approx(100, abs=0.3)

    def test_normalizar_D_es_la_identidad_dividida_por_cien(self):
        """Consecuencia de que sume exacto: ya no hay que advertir que el
        30,9 % declarado es 30,96 % real. Es 30,9 %."""
        for s, pct in escenario("D").items():
            assert normalizados("D")[s] == pytest.approx(pct / 100, abs=1e-12)

    def test_normalizar_no_depende_de_la_escala(self):
        from segunlaia.scoring import pesos as mod
        original = dict(mod.ESCENARIOS["D"])
        try:
            mod.ESCENARIOS["D"] = {k: v * 7.3 for k, v in original.items()}
            assert normalizados("D") == pytest.approx(
                {k: v for k, v in normalizados_de(original).items()})
        finally:
            mod.ESCENARIOS["D"] = original


def normalizados_de(crudos):
    t = sum(crudos.values())
    return {k: v / t for k, v in crudos.items()}


class TestPesosVigentes:
    """Fija los seis valores actuales. **Está hecho para romperse cuando
    alguien los cambie**: cambiar un peso tiene que ser un acto consciente y
    no un efecto colateral."""

    def test_el_escenario_vigente_es_E(self):
        """El panel pasa de D a E."""
        assert VIGENTE == "E"

    @pytest.mark.parametrize("superficie,pct", [
        ("chatgpt", 35.3),
        ("google_ai_mode", 25.9),
        ("gemini", 23.7),
        ("copilot", 7.2),
        ("claude", 6.5),
        ("perplexity", 1.4),
    ])
    def test_los_seis_pesos_declarados(self, superficie, pct):
        assert escenario()[superficie] == pytest.approx(pct)

    def test_las_seis_superficies_y_ninguna_mas(self):
        assert set(escenario()) == SUPERFICIES

    def test_los_seis_normalizados(self):
        """E suma 100,0: normalizar es dividir por cien y nada más."""
        v = vigentes()
        assert v["chatgpt"] == pytest.approx(0.353, abs=1e-9)
        assert v["google_ai_mode"] == pytest.approx(0.259, abs=1e-9)
        assert v["gemini"] == pytest.approx(0.237, abs=1e-9)
        assert v["copilot"] == pytest.approx(0.072, abs=1e-9)
        assert v["claude"] == pytest.approx(0.065, abs=1e-9)
        assert v["perplexity"] == pytest.approx(0.014, abs=1e-9)

    def test_chatgpt_manda_solo(self):
        v = vigentes()
        assert v["chatgpt"] == max(v.values())
        assert v["google_ai_mode"] < v["chatgpt"]


class TestPesosDeD:
    """D, el vigente hasta el 2026-11-23, sigue en `ESCENARIOS` y en la
    sensibilidad con sus valores de D48."""

    @pytest.mark.parametrize("superficie,pct", [
        ("chatgpt", 30.9),
        ("google_ai_mode", 27.0),
        ("gemini", 20.8),
        ("perplexity", 4.9),
        ("copilot", 5.8),
        ("claude", 10.6),
    ])
    def test_los_seis_pesos_declarados(self, superficie, pct):
        assert escenario("D")[superficie] == pytest.approx(pct)


class TestProcedencia:
    """Un peso sin procedencia no se puede defender en una reunión."""

    def test_toda_superficie_vigente_tiene_procedencia(self):
        for s in escenario():
            assert procedencia(s).tipo in (ESTUDIO, JUICIO)
            assert procedencia(s).nota.strip()

    def test_la_procedencia_vigente_es_la_de_E(self):
        """`peso_es_juicio` se deriva de la procedencia DEL ESCENARIO de la
        fila; la de E dice su encuesta y su predicado, no los de D."""
        for s in SUPERFICIES:
            assert procedencia(s) is PROCEDENCIA_E[s]
            assert "último mes" in procedencia(s).nota
            assert "uso frecuente" not in procedencia(s).nota

    def test_cada_escenario_lee_su_procedencia(self, monkeypatch):
        """Si E declarara un juicio, solo E lo vería: D y las demás no."""
        from segunlaia.scoring import pesos as mod
        otra = dict(PROCEDENCIA_E, perplexity=mod.Procedencia(JUICIO, "x"))
        monkeypatch.setitem(mod.PROCEDENCIA_POR_ESCENARIO, "E", otra)
        assert superficies_por_juicio("E") == {"perplexity"}
        assert superficies_por_juicio() == {"perplexity"}
        assert superficies_por_juicio("D") == set()
        assert superficies_por_juicio("A") == set()

    def test_A_B_y_C_usan_la_de_D(self):
        for n in ("A", "B", "C"):
            assert procedencia_de(n) is PROCEDENCIA

    def test_escenario_desconocido_no_tiene_procedencia(self):
        with pytest.raises(ErrorPesos):
            procedencia_de("Z")

    def test_google_ai_mode_DEJO_de_ser_juicio_en_D(self):
        """**El panel deriva una etiqueta visible de este booleano.** Si el
        peso sale del estudio y `PROCEDENCIA` sigue diciendo JUICIO, el panel
        publica lo contrario de la verdad.

        El test verifica el VALOR escrito, no la intención: compara el tipo
        declarado contra el hecho de que el peso cambió a 27,0, que es el
        número que trajo la ola nueva del estudio.
        """
        p = procedencia("google_ai_mode", "D")
        assert p.tipo == ESTUDIO
        assert escenario("D")["google_ai_mode"] == pytest.approx(27.0)
        assert "uso frecuente" in p.nota

    def test_ya_no_queda_ninguna_por_juicio(self):
        assert superficies_por_juicio() == set()
        assert superficies_por_juicio("D") == set()

    def test_las_seis_de_D_salen_del_estudio(self):
        for s in SUPERFICIES:
            assert procedencia(s, "D").tipo == ESTUDIO
            assert "uso frecuente" in procedencia(s, "D").nota

    def test_una_superficie_sin_procedencia_levanta(self):
        with pytest.raises(ErrorPesos, match="procedencia"):
            procedencia("superficie-nueva")
        with pytest.raises(ErrorPesos, match="procedencia"):
            procedencia("superficie-nueva", "D")


class TestHistoricos:
    """Los pesos que CORRIERON antes de D48 no se borran: las 1.708 filas
    vigentes se calcularon con ellos."""

    def test_el_D_historico_es_el_que_escribio_las_filas_vigentes(self):
        from segunlaia.scoring.pesos import HISTORICOS
        assert HISTORICOS["D"]["google_ai_mode"] == pytest.approx(30.8)
        assert HISTORICOS["D"]["chatgpt"] == pytest.approx(30.8)
        assert sum(HISTORICOS["D"].values()) == pytest.approx(99.8, abs=0.01)

    def test_los_historicos_NO_son_escenarios_elegibles(self):
        """No se materializan: son historia, no una opción. Si entraran a
        ESCENARIOS, los escritores del índice escribirían ocho escenarios."""
        from segunlaia.scoring.pesos import HISTORICOS
        assert set(HISTORICOS) == {"A", "B", "C", "D"}
        assert set(HISTORICOS) < set(ESCENARIOS)
        assert HISTORICOS["D"] != ESCENARIOS["D"]
        with pytest.raises(ErrorPesos):
            escenario("D-historico")


class TestEscenariosConservados:
    """Los escenarios se conservan con nombre: la sensibilidad se va a
    querer repetir cuando cambie el universo o entre una superficie nueva."""

    def test_los_cinco_siguen_disponibles(self):
        assert set(ESCENARIOS) == set(ETIQUETA) == {"A", "B", "C", "D", "E"}

    def test_B_deja_fuera_las_dos_sin_dato_de_uso(self):
        assert "google_ai_mode" not in ESCENARIOS["B"]
        assert "perplexity" not in ESCENARIOS["B"]

    def test_escenario_desconocido_levanta_y_dice_cuales_hay(self):
        with pytest.raises(ErrorPesos,
                           match=r"\['A', 'B', 'C', 'D', 'E'\]"):
            escenario("Z")

    def test_escenario_devuelve_una_copia(self):
        """Mutar lo que devuelve no puede corromper la configuración."""
        e = escenario("D")
        e["chatgpt"] = 999.0
        assert escenario("D")["chatgpt"] == pytest.approx(30.9)


class TestGuardasDeConfiguracion:
    """Estados imposibles hoy, porque la tabla está bien. Las guardas existen
    para el día en que alguien la edite."""

    def test_un_escenario_que_suma_cero_levanta(self, monkeypatch):
        from segunlaia.scoring import pesos as mod
        monkeypatch.setitem(mod.ESCENARIOS, "Z", {"chatgpt": 0.0, "gemini": 0.0})
        with pytest.raises(ErrorPesos, match="suma"):
            normalizados("Z")

    def test_un_escenario_con_pesos_negativos_no_se_normaliza_en_silencio(
            self, monkeypatch):
        """Suma positiva pero con un negativo adentro: `normalizados` no lo
        atrapa —su guarda es sobre el total— y `visibilidad_categoria` sí.
        Se documenta cuál capa protege qué en vez de suponerlo."""
        from segunlaia.scoring import pesos as mod
        from segunlaia.scoring.visibilidad import (
            ErrorVisibilidad, Respuesta, visibilidad_categoria)
        monkeypatch.setitem(mod.ESCENARIOS, "Z",
                            {"chatgpt": 100.0, "gemini": -10.0})
        w = normalizados("Z")
        assert any(x < 0 for x in w.values()), "acá todavía pasa"
        with pytest.raises(ErrorVisibilidad, match="negativo"):
            visibilidad_categoria([Respuesta("r", "chatgpt", {"a": 1})],
                                  ["a"], pesos=w)
