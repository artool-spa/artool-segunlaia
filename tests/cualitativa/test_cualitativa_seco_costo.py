"""El modo seco contra el costo REAL del piloto (fixture con los totales que
devolvió la API: `tests/fixtures/cualitativa/piloto_costo_real.json`)."""
import importlib.util
import json
from pathlib import Path

import pytest

from segunlaia.cualitativa import costo

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("extractor_cualitativo_seco",
                                               RAIZ / "scripts" / "extractor_cualitativo.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

FIX = json.loads((RAIZ / "tests/fixtures/cualitativa/piloto_costo_real.json").read_text(encoding="utf-8"))
P, CONTEO = FIX["piloto"], FIX["conteo_api"]


def _seco(aciertos):
    prefijo, variable = E.componer_tokens(
        n=P["respuestas"], sistema=CONTEO["prefijo_sistema"], esquema=CONTEO["esquema_y_envoltura"],
        caracteres=P["caracteres_mensaje"], caracteres_por_token=CONTEO["caracteres_por_token"])
    return costo.escenario(n=P["respuestas"], sistema=prefijo, variable=variable,
                           salida=P["tokens_salida"], aciertos=aciertos, ttl="5m")


def test_el_seco_con_aciertos_medidos_reproduce_el_costo_real_del_piloto():
    aciertos = P["con_lectura_de_cache"] / P["respuestas"]
    assert _seco(aciertos) == pytest.approx(P["costo_usd"], rel=0.03)


def test_el_prefijo_en_cache_incluye_el_esquema():
    prefijo, _ = E.componer_tokens(n=1, sistema=CONTEO["prefijo_sistema"],
                                   esquema=CONTEO["esquema_y_envoltura"], caracteres=0,
                                   caracteres_por_token=1)
    leido = P["tokens_cache_lectura"] / P["con_lectura_de_cache"]
    assert prefijo == pytest.approx(leido, rel=0.01)


def test_la_parte_variable_es_solo_el_mensaje():
    _, variable = E.componer_tokens(n=P["respuestas"], sistema=0, esquema=CONTEO["esquema_y_envoltura"],
                                    caracteres=P["caracteres_mensaje"],
                                    caracteres_por_token=CONTEO["caracteres_por_token"])
    assert variable == pytest.approx(P["tokens_entrada"], rel=0.05)


def test_contar_el_esquema_fuera_de_la_cache_sobreestimaba():
    """El defecto que corrige `componer_tokens`, con las cifras del piloto."""
    n = P["respuestas"]
    malo = costo.escenario(n=n, sistema=CONTEO["prefijo_sistema"],
                           variable=round(P["caracteres_mensaje"] / CONTEO["caracteres_por_token"])
                           + n * CONTEO["esquema_y_envoltura"],
                           salida=P["tokens_salida"], aciertos=P["con_lectura_de_cache"] / n, ttl="5m")
    assert malo > P["costo_usd"] * 1.10
