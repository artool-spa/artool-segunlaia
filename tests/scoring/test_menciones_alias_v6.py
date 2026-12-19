"""Tests de `alias-v6`: `alias-v5` + supresión de solapes entre marcas.

Sin BigQuery. Los tres casos citados usan el YAML real (`brands.alpha.yaml`);
los bordes de la regla usan universos mínimos para que el motivo del resultado
sea legible. La regla es una propuesta pendiente del equipo (no hay DEC que la
fije): estos tests fijan lo que la config hace, no que sea la regla correcta.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring.menciones import (
    CONFIGS, MATCHER_VERSION, ConfigMatcher, MatcherAlias, config_de_version,
    rotulo_de_version, version_de_config,
)
from segunlaia.universo_version import huella_universo

PLAT = "chatgpt"


@pytest.fixture(scope="module")
def alpha():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


def marca(brand_id, name, aliases=(), riesgo="bajo", cat="c"):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cat, segmento="B2C", riesgo_matching=riesgo)


def correr(universo, version, texto):
    return {x.brand_id: x for x in MatcherAlias(universo, version).menciones(
        "r", "x", texto, plataforma=PLAT)}


def v4(u, t):
    return correr(u, "alias-v4", t)


def v5(u, t):
    return correr(u, "alias-v5", t)


def v6(u, t):
    return correr(u, "alias-v6", t)


def tuplas(universo, version, texto):
    return [(m.brand_id, m.mencion, m.pos_char, m.veces)
            for m in MatcherAlias(universo, version).menciones(
                "r", "x", texto, plataforma=PLAT)]


# --------------------------------------------------------------------------
# Rótulo y configuración
# --------------------------------------------------------------------------

class TestRotulo:
    def test_alias_v6_es_v5_mas_solapes(self):
        assert CONFIGS["alias-v6"] == ConfigMatcher(
            r1_refinada=True, enmascarar_ruido=True, suprimir_solapes=True,
            alias_por_categoria=True)
        assert CONFIGS["alias-v5"] == ConfigMatcher(
            r1_refinada=True, enmascarar_ruido=True)
        assert CONFIGS["alias-v4"] == ConfigMatcher(r1_refinada=True)
        assert CONFIGS["alias-v5"].suprimir_solapes is False
        assert CONFIGS["alias-v4"].suprimir_solapes is False
        assert CONFIGS["alias-v5"].alias_por_categoria is False
        assert CONFIGS["alias-v4"].alias_por_categoria is False

    def test_el_default_es_v10(self):
        """El default pasó a `alias-v6`, luego a `alias-v7`, luego
        a `alias-v8`; la madre en su hija, a `alias-v9`; AI Mode sin fuentes,
        a `alias-v10`. Todos desde v6 conservan la supresión de solapes."""
        assert MATCHER_VERSION == "alias-v10"
        m = MatcherAlias([marca("a", "Aa")])
        assert rotulo_de_version(m.matcher_version) == "alias-v10"
        assert m.config.suprimir_solapes is True

    def test_el_rotulo_viaja_compuesto_con_la_huella(self):
        u = [marca("a", "Aa")]
        m = MatcherAlias(u, "alias-v6")
        assert m.matcher_version == "alias-v6+" + huella_universo(u)
        assert m.config.suprimir_solapes is True
        assert config_de_version(m.matcher_version) == CONFIGS["alias-v6"]
        assert version_de_config(CONFIGS["alias-v6"]) == "alias-v6"

    def test_la_fila_lleva_el_rotulo_v6(self):
        u = [marca("a", "Aa")]
        (f,) = MatcherAlias(u, "alias-v6").menciones(
            "r", "x", "Aa", plataforma=PLAT)
        assert rotulo_de_version(f.matcher_version) == "alias-v6"
        assert f.matcher_version.startswith("alias-v6+u-")

    def test_exp_con_solapes_va_y_vuelve(self):
        c = ConfigMatcher(aplicar_r1=False, suprimir_solapes=True)
        r = version_de_config(c)
        assert r == "exp:sinr1+solapes"
        assert config_de_version(r) == c

    def test_v6_sin_plataforma_levanta_como_v5(self):
        with pytest.raises(ValueError, match="plataforma"):
            MatcherAlias([marca("a", "Aa")], "alias-v6").menciones(
                "r", "x", "Aa")

    def test_alias_v14_no_existe(self):
        with pytest.raises(ValueError):
            MatcherAlias([marca("a", "Aa")], "alias-v14")


# --------------------------------------------------------------------------
# Los tres casos citados, con el universo real
# --------------------------------------------------------------------------

class TestCasosCitados:
    def test_clinica_uandes_no_acredita_uandes(self, alpha):
        t = "Destaca la Clínica UANDES en Las Condes."
        assert set(v4(alpha, t)) == {"clinica-u-de-los-andes", "uandes"}
        assert set(v5(alpha, t)) == {"clinica-u-de-los-andes", "uandes"}
        assert set(v6(alpha, t)) == {"clinica-u-de-los-andes"}

    def test_hospital_clinico_uchile_no_acredita_universidad_de_chile(self, alpha):
        t = "El Hospital Clínico Universidad de Chile atiende pacientes."
        assert set(v4(alpha, t)) == {"hospital-clinico-uchile",
                                     "universidad-de-chile"}
        assert set(v6(alpha, t)) == {"hospital-clinico-uchile"}

    def test_club_u_catolica_no_acredita_uc(self, alpha):
        t = "Prefiero el Club Universidad Católica."
        assert set(v4(alpha, t)) == {"club-u-catolica", "uc"}
        assert set(v6(alpha, t)) == {"club-u-catolica"}

    def test_uc_dentro_de_uc_christus(self, alpha):
        t = "Clínica San Carlos de Apoquindo UC Christus es buena."
        assert set(v4(alpha, t)) == {"uc", "uc-christus"}
        assert set(v6(alpha, t)) == {"uc-christus"}

    def test_bci_dentro_de_bci_seguros(self, alpha):
        assert set(v6(alpha, "BCI Seguros es buena")) == {"bci-seguros"}


# --------------------------------------------------------------------------
# Donde las dos marcas SÍ deben contar
# --------------------------------------------------------------------------

class TestAmbasCuentan:
    def test_la_corta_aparece_tambien_suelta(self, alpha):
        t = ("El Hospital Clínico Universidad de Chile es mejor que la "
             "Universidad de Chile en docencia. La Universidad de Chile lidera.")
        r = v6(alpha, t)
        assert set(r) == {"hospital-clinico-uchile", "universidad-de-chile"}
        assert r["universidad-de-chile"].veces == 2
        assert v4(alpha, t)["universidad-de-chile"].veces == 3

    def test_pos_char_es_el_de_la_primera_aparicion_que_sobrevive(self, alpha):
        t = ("El Hospital Clínico Universidad de Chile es mejor que la "
             "Universidad de Chile en docencia.")
        u = v6(alpha, t)["universidad-de-chile"]
        assert u.pos_char == t.index("Universidad de Chile en") + 1
        assert v4(alpha, t)["universidad-de-chile"].pos_char == 21
        assert t[u.pos_char - 1:u.pos_char - 1 + len(u.mencion)] == u.mencion

    def test_club_y_universidad_en_la_misma_respuesta(self, alpha):
        t = "El Club Universidad Católica ganó; la Universidad Católica admite más."
        r = v6(alpha, t)
        assert set(r) == {"club-u-catolica", "uc"}
        assert r["uc"].veces == 1
        assert r["uc"].pos_char == t.rindex("Universidad Católica") + 1

    def test_la_contenedora_suprime_en_cada_una_de_sus_apariciones(self, alpha):
        t = ("El Club Universidad Católica ganó. Otra vez el Club "
             "Universidad Católica ganó.")
        assert set(v6(alpha, t)) == {"club-u-catolica"}

    def test_marcas_distintas_sin_contencion_no_se_tocan(self):
        u = [marca("a", "Banco Alfa"), marca("b", "Beta")]
        assert set(v6(u, "Banco Alfa y Beta compiten.")) == {"a", "b"}


# --------------------------------------------------------------------------
# Bordes de la regla
# --------------------------------------------------------------------------

class TestBordes:
    def test_mismo_tramo_exacto_de_dos_marcas_no_se_suprime(self):
        u = [marca("a", "Zeta"), marca("b", "Otra", aliases=["Zeta"])]
        assert set(v6(u, "Zeta")) == {"a", "b"}

    def test_solape_parcial_no_se_suprime(self):
        u = [marca("a", "Alfa Beta"), marca("b", "Beta Gamma")]
        assert set(v6(u, "Alfa Beta Gamma")) == {"a", "b"}

    def test_cadena_x_en_y_en_z(self):
        u = [marca("x", "Sol"), marca("y", "Gran Sol"),
             marca("z", "El Gran Sol Austral")]
        t = "El Gran Sol Austral"
        assert set(v4(u, t)) == {"x", "y", "z"}
        assert set(v6(u, t)) == {"z"}

    def test_contenedora_rechazada_por_r1_no_suprime(self):
        """`la red` en minúscula no cuenta como `La Red` (R1), así que no puede
        suprimir a la marca contenida."""
        u = [marca("red", "Red"), marca("lared", "La Red", riesgo="alto")]
        t = "una la red amplia"
        assert "lared" not in v6(u, t)
        assert "red" in v6(u, t)

    def test_markdown_dentro_del_tramo(self):
        u = [marca("cu", "Clínica UANDES"), marca("ua", "UANDES")]
        assert set(v6(u, "Destaca **Clínica UANDES** hoy.")) == {"cu"}

    def test_texto_sin_solapes_es_igual_a_v5(self, alpha):
        t = "Falabella y Jumbo compiten con Lider en Chile."
        assert tuplas(alpha, "alias-v5", t) == tuplas(alpha, "alias-v6", t)
        assert tuplas(alpha, "alias-v6", t)

    def test_invariante_substr_de_c10(self, alpha):
        t = ("**Clínica UANDES** y la UANDES; Hospital Clínico Universidad de "
             "Chile frente a la Universidad de Chile.")
        filas = MatcherAlias(alpha, "alias-v6").menciones(
            "r", "x", t, plataforma=PLAT)
        assert {m.brand_id for m in filas} >= {"clinica-u-de-los-andes",
                                               "uandes"}
        for m in filas:
            assert t[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion


# --------------------------------------------------------------------------
# Regresión: v4 y v5 siguen produciendo lo mismo
# --------------------------------------------------------------------------

class TestRegresion:
    CASOS = [
        ("Destaca la Clínica UANDES en Las Condes.",
         {"clinica-u-de-los-andes", "uandes"}),
        ("El Hospital Clínico Universidad de Chile atiende pacientes.",
         {"hospital-clinico-uchile", "universidad-de-chile"}),
        ("Prefiero el Club Universidad Católica.", {"club-u-catolica", "uc"}),
    ]

    def test_v4_y_v5_siguen_acreditando_las_dos_marcas(self, alpha):
        for t, esperado in self.CASOS:
            assert set(v4(alpha, t)) == esperado
            assert set(v5(alpha, t)) == esperado

    def test_v5_es_identica_a_v4_fuera_de_copilot(self, alpha):
        for t, _ in self.CASOS:
            a = [(m.brand_id, m.mencion, m.pos_char, m.veces)
                 for m in MatcherAlias(alpha, "alias-v4").menciones("r", "x", t)]
            assert a == tuplas(alpha, "alias-v5", t)

    def test_poblar_menciones_no_pierde_los_solapes_con_sin_reglas_ambiguas(
            self, alpha):
        from scripts import poblar_menciones as P
        args = SimpleNamespace(matcher_version="alias-v6",
                               sin_reglas_ambiguas=True)
        m = P.construir_matcher(args, alpha)
        assert m.config.suprimir_solapes is True
        assert rotulo_de_version(m.matcher_version) == \
            "exp:sinr1+sinr2+r1refinada+ruido+solapes+categoria"
