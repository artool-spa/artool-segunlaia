"""Tests de `alias-v5`: matcher de alias + enmascarado del ruido de Copilot
(variante E de la limpieza de Copilot).

Sin BigQuery: los textos son literales o los ítems de ejemplo de Copilot,
escritos a mano con la forma de la sonda
(`tests/fixtures/apify/microsoft-copilot-search-scraper/*.ejemplo.json`), y las filas
de BigQuery se simulan con dobles. Las 660 respuestas de la propuesta no están
en el repo y no se verifican aquí.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.models import normalize_sources
from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring import ruido
from segunlaia.scoring.menciones import (
    CONFIGS, MATCHER_VERSION, PLATAFORMA_RUIDO, RUIDO_VERSION_DE_ALIAS_V5,
    ConfigMatcher, MatcherAlias, config_de_version, rotulo_de_version,
    version_de_config,
)
from segunlaia.universo_version import huella_universo

SONDA = (Path(__file__).resolve().parents[1] / "fixtures" / "apify"
         / "microsoft-copilot-search-scraper")

TITULO = "Qué son las cajas de compensación | BioBioChile"
#: Tarjeta real en forma: `ETIQUETA+NETIQUETA. TÍTULO`, pegada al texto citado.
TEXTO = ("Las cajas dan beneficios a sus afiliados."
         "BioBioChile+2BioBioChile. " + TITULO +
         "\nLa mejor valorada es Falabella en el sur.")
SOURCES = [{"title": TITULO, "url": "https://www.biobiochile.cl/x"}]


def marca(brand_id, name, aliases=(), riesgo="bajo"):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id="c", segmento="B2C", riesgo_matching=riesgo)


@pytest.fixture(scope="module")
def universo():
    return [marca("biobiochile", "BioBioChile"), marca("falabella", "Falabella")]


@pytest.fixture(scope="module")
def alpha():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


def v5(universo):
    return MatcherAlias(universo, "alias-v5")


def v4(universo):
    return MatcherAlias(universo, "alias-v4")


def por_marca(menciones):
    return {m.brand_id: m for m in menciones}


# --------------------------------------------------------------------------
# La configuración y el rótulo
# --------------------------------------------------------------------------

class TestRotulo:
    def test_alias_v5_esta_publicada_y_alias_v4_sigue_igual(self):
        assert CONFIGS["alias-v5"] == ConfigMatcher(
            r1_refinada=True, enmascarar_ruido=True)
        assert CONFIGS["alias-v4"] == ConfigMatcher(r1_refinada=True)
        assert CONFIGS["alias-v4"].enmascarar_ruido is False

    def test_el_default_ya_no_es_alias_v4(self):
        """El cambio único pasó el default a `alias-v6` a
        `alias-v7` a `alias-v8`, la madre en su hija a `alias-v9` y
        AI Mode sin fuentes a `alias-v10`; todos incluyen el enmascarado de
        v5; v4 sigue pudiéndose pedir por nombre."""
        assert MATCHER_VERSION == "alias-v10"
        assert rotulo_de_version(MatcherAlias([marca("x", "X")], "alias-v4").matcher_version) \
            == "alias-v4"

    def test_matcher_version_se_compone_con_la_huella(self, universo):
        m = v5(universo)
        assert m.matcher_version == "alias-v5+" + huella_universo(universo)
        assert m.config.enmascarar_ruido is True

    def test_rotulo_y_config_son_inversos(self, universo):
        m = v5(universo)
        assert config_de_version(m.matcher_version) == CONFIGS["alias-v5"]
        assert version_de_config(CONFIGS["alias-v5"]) == "alias-v5"

    def test_v4_y_v5_no_comparten_rotulo(self, universo):
        assert v4(universo).matcher_version != v5(universo).matcher_version

    def test_una_config_con_ruido_fuera_de_la_tabla_se_rotula_exp(self):
        """Dos configs distintas no pueden compartir rótulo: el `exp:` lleva
        el token `ruido`, y su inversa lo recupera."""
        c = ConfigMatcher(aplicar_r1=False, aplicar_r2=False,
                          r1_refinada=True, enmascarar_ruido=True)
        r = version_de_config(c)
        assert r == "exp:sinr1+sinr2+r1refinada+ruido"
        assert config_de_version(r) == c

    def test_alias_v5_esta_atado_a_la_version_de_la_regla_de_ruido(self):
        """Si `ruido.VERSION` cambia, `alias-v5` ya no describe lo que corre:
        hay que publicar un rótulo nuevo en vez de reescribir esta constante."""
        assert ruido.VERSION == RUIDO_VERSION_DE_ALIAS_V5 == "copilot-ruido-v1"


# --------------------------------------------------------------------------
# Comportamiento
# --------------------------------------------------------------------------

class TestEnmascaradoEnCopilot:
    def test_v4_ve_la_marca_dentro_de_la_tarjeta(self, universo):
        """Control: sin enmascarar, `BioBioChile` aparece (en la etiqueta y en
        el título). Si esto fallara, el test de v5 no probaría nada."""
        assert "biobiochile" in por_marca(v4(universo).menciones("r", "run", TEXTO))

    def test_v5_no_detecta_la_marca_que_solo_esta_en_la_tarjeta(self, universo):
        got = por_marca(v5(universo).menciones(
            "r", "run", TEXTO, plataforma="copilot", sources=SOURCES))
        assert "biobiochile" not in got

    def test_v5_si_detecta_la_marca_fuera_de_la_tarjeta(self, universo):
        got = por_marca(v5(universo).menciones(
            "r", "run", TEXTO, plataforma="copilot", sources=SOURCES))
        assert "falabella" in got

    def test_pos_char_de_lo_que_queda_no_cambia(self, universo):
        antes = por_marca(v4(universo).menciones("r", "run", TEXTO))
        despues = por_marca(v5(universo).menciones(
            "r", "run", TEXTO, plataforma="copilot", sources=SOURCES))
        assert despues["falabella"].pos_char == antes["falabella"].pos_char
        assert despues["falabella"].mencion == antes["falabella"].mencion

    def test_la_invariante_substr_de_c10_se_mantiene(self, universo):
        for m in v5(universo).menciones(
                "r", "run", TEXTO, plataforma="copilot", sources=SOURCES):
            assert TEXTO[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] \
                == m.mencion

    def test_marca_nombrada_en_el_texto_y_en_la_tarjeta_conserva_la_del_texto(
            self, universo):
        """La primera aparición era ruido: `pos_char` pasa a la aparición real
        (el caso de los «53 pares movidos» de la propuesta)."""
        texto = TEXTO + " Y BioBioChile lo confirma."
        antes = por_marca(v4(universo).menciones("r", "run", texto))
        despues = por_marca(v5(universo).menciones(
            "r", "run", texto, plataforma="copilot", sources=SOURCES))
        real = texto.index("Y BioBioChile") + 2 + 1
        assert antes["biobiochile"].pos_char < real
        assert despues["biobiochile"].pos_char == real
        assert despues["biobiochile"].veces == 1

    def test_palabra_real_pegada_a_la_tarjeta_se_recupera(self):
        """Las «8 menciones perdidas» de la propuesta: la regex de URL se
        tragaba la palabra real pegada a `salcobrand.clsalcobrand.cl`."""
        u = [marca("salcobrand", "Salcobrand")]
        titulo = "Ofertas de la semana en farmacias de Chile"
        texto = ("Puedes comprarlo en Salcobrand.salcobrand.clsalcobrand.cl. "
                 + titulo + "\nFin.")
        src = [{"title": titulo, "url": "https://salcobrand.cl"}]
        assert "salcobrand" not in por_marca(v4(u).menciones("r", "run", texto))
        got = por_marca(MatcherAlias(u, "alias-v5").menciones(
            "r", "run", texto, plataforma="copilot", sources=src))
        assert got["salcobrand"].pos_char == texto.index("Salcobrand") + 1

    def test_widget_de_mapa_no_aporta_menciones(self):
        u = [marca("tomtom", "TomTom")]
        texto = "Mira el mapa.\nUse Ctrl + scroll to zoom the map\nFin."
        assert "tomtom" not in por_marca(MatcherAlias(u, "alias-v5").menciones(
            "r", "run", "© 2026 TomTom, [© OpenStreetMap](https://x.org)\n" + texto,
            plataforma="copilot", sources=[]))

    def test_sin_sources_solo_actua_la_regla_de_widget(self, universo):
        """Sin títulos no hay tarjetas que resolver: la tarjeta queda."""
        got = por_marca(v5(universo).menciones(
            "r", "run", TEXTO, plataforma="copilot", sources=None))
        assert "biobiochile" in got


class TestOtrasPlataformasNoCambian:
    @pytest.mark.parametrize("plataforma", [
        "chatgpt", "gemini", "google_ai_mode", "perplexity", "grok"])
    def test_el_resultado_es_el_de_alias_v4(self, universo, plataforma):
        a = v4(universo).menciones("r", "run", TEXTO)
        b = v5(universo).menciones(
            "r", "run", TEXTO, plataforma=plataforma, sources=SOURCES)
        quitar = lambda ms: [(m.brand_id, m.mencion, m.pos_char, m.veces,
                              m.confianza) for m in ms]
        assert quitar(a) == quitar(b)

    def test_solo_copilot_se_enmascara(self):
        assert PLATAFORMA_RUIDO == "copilot"

    def test_alias_v5_sin_plataforma_levanta_en_vez_de_no_enmascarar(self, universo):
        with pytest.raises(ValueError, match="plataforma"):
            v5(universo).menciones("r", "run", TEXTO)

    def test_alias_v4_ignora_plataforma_y_sources(self, universo):
        a = v4(universo).menciones("r", "run", TEXTO)
        b = v4(universo).menciones("r", "run", TEXTO, plataforma="copilot",
                                   sources=SOURCES)
        assert a == b


# --------------------------------------------------------------------------
# alias-v4: regresión
# --------------------------------------------------------------------------

def _items_sonda():
    for p in sorted(SONDA.glob("*.ejemplo.json")):
        item = json.loads(p.read_text(encoding="utf-8"))
        yield p.name, item


class TestAliasV4NoCambia:
    def test_alias_v4_produce_lo_mismo_con_o_sin_los_argumentos_nuevos(self, alpha):
        """Sobre los ítems de ejemplo de Copilot y el universo Alpha entero."""
        m = MatcherAlias(alpha, "alias-v4")
        vistos = 0
        for nombre, item in _items_sonda():
            texto = item.get("text") or item.get("answer_text") or ""
            if not texto:
                continue
            srcs = normalize_sources(item["sources"])
            base = m.menciones("r", "run", texto)
            con = m.menciones("r", "run", texto, plataforma="copilot", sources=srcs)
            assert base == con, nombre
            vistos += 1
        assert vistos >= 1

    def test_v5_sobre_texto_sin_ruido_es_igual_a_v4(self, alpha):
        """Un texto sin tarjetas ni widgets da lo mismo bajo v4 y v5 (filas
        distintas solo por el rótulo): el enmascarado no toca nada más."""
        texto = ("Las AFP más grandes son Habitat, Capital y ProVida; en "
                 "retail destacan Falabella y Ripley.")
        a = MatcherAlias(alpha, "alias-v4").menciones("r", "run", texto)
        b = MatcherAlias(alpha, "alias-v5").menciones(
            "r", "run", texto, plataforma="copilot", sources=[])
        proy = lambda ms: [(m.brand_id, m.mencion, m.pos_char, m.veces)
                           for m in ms]
        assert proy(a) == proy(b) and a
        assert {m.matcher_version for m in a} != {m.matcher_version for m in b}

    def test_los_items_de_copilot_no_pierden_posiciones_fuera_del_ruido(
            self, alpha):
        """Sobre los ítems de ejemplo: lo que v5 conserva está en la misma
        posición que en v4, y lo que pierde estaba dentro de un intervalo de
        ruido."""
        m4 = MatcherAlias(alpha, "alias-v4")
        m5 = MatcherAlias(alpha, "alias-v5")
        for nombre, item in _items_sonda():
            texto = item.get("text") or item.get("answer_text") or ""
            if not texto:
                continue
            srcs = normalize_sources(item["sources"])
            iv = ruido.ruido_copilot(texto, srcs)
            a = por_marca(m4.menciones("r", "run", texto))
            b = por_marca(m5.menciones("r", "run", texto,
                                       plataforma="copilot", sources=srcs))
            for bid, men in b.items():
                assert bid in a, nombre
                dentro = any(i <= men.pos_char - 1 < f for i, f, _ in iv)
                assert not dentro, nombre
            for bid, men in a.items():
                if bid not in b:
                    # solo se pierde si TODAS sus apariciones eran ruido; la
                    # primera, al menos, lo era
                    assert any(i <= men.pos_char - 1 < f for i, f, _ in iv), \
                        (nombre, bid)
            assert ruido.analizar_ruido(texto, srcs).version == "copilot-ruido-v1"


# --------------------------------------------------------------------------
# Camino de BigQuery y job de poblado
# --------------------------------------------------------------------------

class TestLecturaDeSources:
    def test_el_sql_de_alias_v4_no_cambia(self):
        a = MBQ.respuestas_sql("p", "d", "run", None, None)
        assert a == MBQ.respuestas_sql("p", "d", "run", None, None,
                                       con_ruido=False)
        assert "platform" not in a and "sources" not in a
        assert a.startswith("SELECT r.response_id, r.run_id, r.answer_text\n")

    def test_con_ruido_pide_platform_y_sources_de_raw_responses(self):
        sql = MBQ.respuestas_sql("p", "d", "run", None, None, con_ruido=True)
        assert sql.startswith(
            "SELECT r.response_id, r.run_id, r.answer_text, r.platform, "
            "r.sources\n")
        assert "FROM `p.d.raw_responses` r" in sql
        assert "r.status = 'ok'" in sql

    def test_argumentos_vacios_si_la_config_no_enmascara(self):
        fila = SimpleNamespace(platform="copilot", sources=[{"title": "t"}])
        assert MBQ.argumentos_de_ruido(CONFIGS["alias-v4"], fila) == {}

    def test_argumentos_con_ruido_convierten_sources_a_dict(self):
        fila = SimpleNamespace(platform="copilot",
                               sources=[{"title": "t", "url": "u"}])
        got = MBQ.argumentos_de_ruido(CONFIGS["alias-v5"], fila)
        assert got == {"plataforma": "copilot",
                       "sources": [{"title": "t", "url": "u"}]}

    def test_sources_nulo_pasa_como_lista_vacia(self):
        fila = SimpleNamespace(platform="copilot", sources=None)
        assert MBQ.argumentos_de_ruido(CONFIGS["alias-v5"], fila)["sources"] == []


class TestJobDePoblado:
    class _Bq:
        class ScalarQueryParameter:
            def __init__(self, name, tipo, value):
                self.name, self.value = name, value

        class QueryJobConfig:
            def __init__(self, query_parameters=None):
                self.query_parameters = query_parameters or []

    class _Cliente:
        def __init__(self, filas):
            self.filas, self.sqls = filas, []

        def query(self, sql, job_config=None):
            self.sqls.append(sql)
            filas = self.filas

            class _R:
                def result(self_inner):
                    return filas
            return _R()

    def _correr(self, universo, filas, *argv):
        from scripts.poblar_menciones import (
            barrer_corrida, construir_matcher, parse_args)
        args = parse_args(["--dry-run", *argv])
        cli = self._Cliente(filas)
        matcher = construir_matcher(args, universo)
        prog = barrer_corrida(args, cli, matcher, self._Bq, "run")
        return matcher, cli, prog

    def _fila(self, platform="copilot"):
        return SimpleNamespace(response_id="r1", run_id="run", answer_text=TEXTO,
                               platform=platform, sources=SOURCES)

    def test_pedir_v5_prende_el_enmascarado_y_el_rotulo(self, universo):
        m, cli, prog = self._correr(universo, [self._fila()],
                                    "--matcher-version", "alias-v5")
        assert rotulo_de_version(m.matcher_version) == "alias-v5"
        assert m.config.enmascarar_ruido is True
        assert "r.sources" in cli.sqls[0]
        assert prog.menciones == 1          # solo Falabella

    def test_pedir_v4_no_lee_sources_y_cuenta_igual_que_antes(self, universo):
        m, cli, prog = self._correr(universo, [self._fila()],
                                    "--matcher-version", "alias-v4")
        assert rotulo_de_version(m.matcher_version) == "alias-v4"
        assert "sources" not in cli.sqls[0]
        assert prog.menciones == 2          # BioBioChile (tarjeta) y Falabella

    def test_sin_reglas_ambiguas_no_apaga_el_enmascarado(self, universo):
        m, _, prog = self._correr(universo, [self._fila()],
                                  "--matcher-version", "alias-v5",
                                  "--sin-reglas-ambiguas")
        assert m.matcher_version.startswith("exp:sinr1+sinr2+r1refinada+ruido")
        assert prog.menciones == 1

    def test_otra_plataforma_en_el_job_v5_no_enmascara(self, universo):
        _, _, prog = self._correr(universo, [self._fila("chatgpt")],
                                  "--matcher-version", "alias-v5")
        assert prog.menciones == 2
