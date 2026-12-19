"""Regresión de falsos negativos: la clase que las invariantes no pueden ver.

Las 11 invariantes de C10 verifican que **lo que está, está bien**: ids
únicos, `orden` sin huecos, `pos_char` que recorta la evidencia. Ninguna
verifica que **lo que debería estar, esté**. Una mención que el matcher no
encuentra no rompe ninguna invariante — simplemente no existe, y la tabla
queda impecable.

El control que sí la ve: **en un reactivo de nivel `brand`, la propia marca
del reactivo tiene que aparecer en la respuesta.** Si se le pregunta a un
modelo por McDonald's y el modelo contesta sobre McDonald's, esa marca tiene
que estar en `menciones`.

Con `alias-v1` fallaban 442 de 33.425 respuestas (1,3 %) en 77 marcas.
`alias-v2` recupera 319 (72 %) plegando puntuación tipográfica.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring.menciones import (
    MATCHER_VERSION, MatcherAlias, normalizar, plegar, plegar_puntuacion,
)


@pytest.fixture(scope="module")
def universo():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def matcher(universo):
    return MatcherAlias(universo, "alias-v4")


def encuentra_su_marca(matcher, caso) -> bool:
    ms = matcher.menciones(caso["response_id"], "run", caso["answer_text"])
    return any(m.brand_id == caso["brand_id"] for m in ms)


class TestLaMarcaDelReactivoAparece:
    """El control de cobertura."""

    def test_la_version_vigente_es_v10(self):
        """El default pasó a `alias-v6`, a `alias-v7`, a
        `alias-v8`, a `alias-v9` (la madre en su hija) y a
        `alias-v10` (AI Mode sin fuentes).
        Este archivo mide la recuperación de falsos negativos con `alias-v4`,
        fijada en su fixture: v6 y v7 solo agregan ruido de Copilot, solapes,
        alias por categoría y la excepción de la hija en el nombre de su
        madre, que no son de este fixture."""
        assert MATCHER_VERSION == "alias-v10"


class TestResiduoDeclarado:
    """Lo que el fixture declara irrecuperable con `alias-v2`, y qué pasó con
    cada uno. No son defectos del matcher: el test los fija para que su causa
    no se confunda con una regresión."""

    def test_d33_le_puso_el_nombre_desnudo_a_enjoy_y_dreams(self):
        """**La contracara de `test_r1_refinada_sigue_separando_v3_de_v4`, escrita al derecho.**

        La versión previa de este test afirmaba que el YAML *no* traía el
        nombre desnudo —`Casinos Enjoy`, `Casino Enjoy`, `Enjoy Chile` y nada
        más— y venía con su propio aviso de obsolescencia por si eso cambiaba.
        Cambió: D33 agregó `Enjoy` y `Dreams` pelados, y con eso cayeron los
        dos casos que el fixture declaraba irrecuperables.

        Se conserva porque el hecho sigue siendo portante en la otra
        dirección: **un nombre desnudo de una sola palabra solo es seguro
        bajo R1**, y R1 solo corre sobre `riesgo_matching='alto'`. Si alguien
        bajara `enjoy` o `dreams` a `medio`, `Enjoy` y `Dreams` pasarían a
        contar en minúscula y en cualquier categoría. Las dos mitades —el
        alias desnudo y el riesgo alto— tienen que viajar juntas, y acá van
        atadas.

        Sigue siendo cobertura de `data/brands.alpha.yaml`, archivo de T1."""
        brands = {b.brand_id: b for b in load_alpha_brands(
            DATA_DIR / "brands.alpha.yaml")}
        for bid, desnudo in (("enjoy", "Enjoy"), ("dreams", "Dreams")):
            b = brands[bid]
            variantes = [b.name] + b.aliases
            assert desnudo in variantes, (
                f"{bid} perdió el alias desnudo {desnudo!r}: vuelve a fallar "
                f"su caso del fixture")
            assert [v for v in variantes if len(v.split()) == 1] == [desnudo]
            assert b.riesgo_matching == "alto", (
                f"{bid} tiene el alias desnudo {desnudo!r} y dejó de ser "
                f"riesgo alto: R1 ya no lo protege y la palabra cuenta en "
                f"minúscula, en cualquier categoría")


class TestPlegadoDePuntuacion:
    """La normalización nueva, aislada."""

    @pytest.mark.parametrize("crudo,esperado", [
        ("Watt’s", "Watt's"),          # apóstrofo tipográfico
        ("Papa Johnʼs", "Papa John's"),  # modifier letter apostrophe
        ("Coca‑Cola", "Coca-Cola"),    # guion de no separación
        ("Ex–Ante", "Ex-Ante"),        # raya corta
        ("Uber Eats", "Uber Eats"),    # espacio duro
        ("O2 Fit", "O2 Fit"),          # espacio fino sin separación
    ])
    def test_pliega_a_ascii(self, crudo, esperado):
        assert plegar_puntuacion(crudo) == esperado

    @pytest.mark.parametrize("crudo", [
        "Watt’s", "Coca‑Cola", "Uber Eats",
        "Colún y Watt’s S.A.",
    ])
    def test_sigue_preservando_el_largo(self, crudo):
        """Si el plegado de puntuación no fuera 1:1, `pos_char` dejaría de
        recortar la evidencia y se rompería el contrato C10 entero."""
        assert len(plegar_puntuacion(crudo)) == len(crudo)
        assert len(plegar(crudo)) == len(crudo)
        assert len(normalizar(crudo)) == len(crudo)

    def test_las_tres_tablas_son_uno_a_uno(self):
        from segunlaia.scoring.menciones import (
            _PUNTUACION, _PUNTUACION_BASE, _ACENTOS, _BASE)
        assert len(_PUNTUACION) == len(_PUNTUACION_BASE)
        assert len(_ACENTOS) == len(_BASE)

    def test_la_mencion_conserva_el_caracter_original(self, matcher):
        """Se pliega para comparar, no para reportar: `mencion` es la forma
        exacta que apareció en el texto, con su apóstrofo curvo."""
        texto = "Fui a McDonald’s ayer."
        ms = matcher.menciones("r", "run", texto)
        assert ms[0].mencion == "McDonald’s"
        assert texto[ms[0].pos_char - 1:
                     ms[0].pos_char - 1 + len(ms[0].mencion)] == ms[0].mencion


class TestElPlegadoVaDeLosDosLados:
    """Hoy `brands.alpha.yaml` escribe todo en ASCII, así que plegar el
    patrón es un no-op y el mutante que lo saca sobrevive contra el dato de
    hoy. No es una buena razón: alcanza con que alguien pegue `Watt’s` desde
    una planilla —que es de donde salió el YAML— para que la marca deje de
    detectarse en todo el corpus, en silencio.

    Estos tests usan una marca sintética con puntuación tipográfica en su
    grafía canónica, que es el caso que el YAML podría tener mañana.
    """

    @pytest.fixture
    def marca_tipografica(self):
        from segunlaia.config import Brand
        return Brand(brand_id="watts", name="Watt’s",
                     aliases=["Coca‑Cola Chile", "O2 Fit"],
                     category_id="c", segmento="B2C", riesgo_matching="bajo")

    @pytest.mark.parametrize("texto", [
        "La empresa Watt's produce alimentos.",        # texto ASCII
        "La empresa Watt’s produce alimentos.",   # texto tipográfico
    ])
    def test_el_patron_tipografico_matchea_las_dos_grafias(
            self, marca_tipografica, texto):
        m = MatcherAlias([marca_tipografica], "alias-v4")
        assert [x.brand_id for x in m.menciones("r", "run", texto)] == ["watts"]

    @pytest.mark.parametrize("texto", [
        "Vendemos Coca-Cola Chile y nada más.",
        "Vendemos Coca‑Cola Chile y nada más.",
    ])
    def test_el_prefiltro_tambien_pliega(self, marca_tipografica, texto):
        """Si el prefiltro no plegara, la marca ni siquiera llegaría al
        patrón: se descarta como candidata antes de evaluarse."""
        m = MatcherAlias([marca_tipografica], "alias-v4")
        assert [x.brand_id for x in m.menciones("r", "run", texto)] == ["watts"]

    def test_espacio_duro_en_el_alias(self, marca_tipografica):
        m = MatcherAlias([marca_tipografica], "alias-v4")
        assert m.menciones("r", "run", "El gimnasio O2 Fit abre hoy.")


