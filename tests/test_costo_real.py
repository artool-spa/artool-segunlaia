"""Costo real por fila (`segunlaia/costo_real.py`), base del tope de gasto v2.

Los casos de este archivo arman el `raw_item` a mano con el `usage` de cada
proveedor y comprueban la tarifa que se le aplica.
"""
import json
from pathlib import Path

import pytest

from segunlaia import alpha_checkpoint as ck
from segunlaia.costo_real import (
    costo_real_de_fila,
    costo_real_de_filas,
    tarifa_de,
)
from segunlaia.providers.api_providers import CLAVE_USOS_PAUSE_TURN


def _fila(platform, raw, status="ok", method="api", captured_at="2026-11-20T03:00:00Z"):
    return {"platform": platform, "method": method, "status": status,
            "captured_at": captured_at,
            "raw_item": raw if raw is None or isinstance(raw, str) else json.dumps(raw)}


def test_chatgpt_a_mano():
    raw = {"model": "gpt-6.2-sol",
           "usage": {"input_tokens": 10_000, "output_tokens": 1_000,
                     "input_tokens_details": {"cached_tokens": 4_000}},
           "output": [{"type": "web_search_call"}, {"type": "web_search_call"},
                      {"type": "message"}]}
    # 6.000 × 2/M + 4.000 × 0,10/M + 1.000 × 10/M + 2 × 0,01
    assert costo_real_de_fila(_fila("chatgpt", raw))[0] == pytest.approx(
        0.012 + 0.0004 + 0.01 + 0.02)


def test_gemini_razonamiento_se_cobra_como_salida_y_grounding_por_consulta():
    raw = {"model_version": "gemini-3.8-flash",
           "usage_metadata": {"prompt_token_count": 1_000, "tool_use_prompt_token_count": 0,
                              "candidates_token_count": 1_000, "thoughts_token_count": 2_000},
           "candidates": [{"grounding_metadata": {"web_search_queries": ["a", "b"]}}]}
    # 1.000 × 0,75/M + 3.000 × 3,75/M + 2 × 0,014
    assert costo_real_de_fila(_fila("gemini", raw))[0] == pytest.approx(
        0.00075 + 0.01125 + 0.028)


def test_gemini_flash_cambia_de_tarifa_el_2027():
    assert tarifa_de("gemini-3.8-flash", "2026-12-31").entrada == 0.75
    assert tarifa_de("gemini-3.8-flash", "2027-01-01").entrada == 1.50
    assert tarifa_de("models/gemini-3.8-flash", "2026-11-20").salida == 3.75


def test_prefijo_mas_largo_gana():
    assert tarifa_de("gpt-6.2-sol-2026-10-01", "2026-11-20").entrada == 2.00
    assert tarifa_de("modelo-desconocido", "2026-11-20") is None


def test_ai_mode_es_el_precio_por_busqueda_de_serpapi():
    assert costo_real_de_fila(_fila("google_ai_mode", "{}")) == (0.01, "serpapi")


def test_sin_raw_item_y_ok_usa_la_tarifa_estimada_nunca_cero():
    usd, fuente = costo_real_de_fila(_fila("claude", None))
    assert fuente == "tabla" and usd == ck.costo_por_llamada("claude", "api") > 0


def test_error_sin_raw_item_cuesta_cero():
    assert costo_real_de_fila(_fila("claude", None, status="error")) == (0.0, "sin_respuesta")


def test_raw_item_ilegible_usa_la_estimada():
    usd, fuente = costo_real_de_fila(_fila("gemini", "no es json"))
    assert fuente == "tabla" and usd == ck.costo_por_llamada("gemini", "api")


def test_scrapeado_usa_la_estimada():
    usd, fuente = costo_real_de_fila(_fila("copilot", "{}", method="scraped"))
    assert fuente == "tabla" and usd == ck.costo_por_llamada("copilot", "scraped")


def test_registrar_usd_dispara_umbrales_igual_que_registrar():
    acc = ck.AcumuladorDeGasto(umbral_usd=10)
    assert acc.registrar_usd(9.99) is False
    assert acc.registrar_usd(0.02) is True
    assert acc.registrar_usd(25) is True     # cruza dos umbrales: dispara una vez
    assert acc.checkpoints_hechos == 3


