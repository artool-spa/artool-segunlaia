"""Filas scrapeadas (Apify): el provider anota `_costo_apify_usd` en `raw_item`
y `costo_real_de_fila` lo usa en vez de la tarifa por llamada."""
import json

import pytest

from segunlaia.costo_real import costo_real_de_fila


def _fila(platform, raw, status="ok", method="scraped"):
    return {"platform": platform, "method": method, "status": status,
            "captured_at": "2026-11-20T03:00:00Z",
            "raw_item": raw if raw is None or isinstance(raw, str) else json.dumps(raw)}


def test_usa_el_costo_anotado_y_la_fuente_apify():
    assert costo_real_de_fila(_fila("copilot", {"query": "q", "_costo_apify_usd": 0.0111})) \
        == (0.0111, "apify")


def test_fila_vacia_cobrada_cuenta():
    fila = _fila("copilot", {"status": "unavailable", "_costo_apify_usd": 0.0055}, status="empty")
    assert costo_real_de_fila(fila) == (0.0055, "apify")


def test_error_con_costo_anotado_cuenta_y_sin_el_sigue_en_cero():
    assert costo_real_de_fila(_fila("copilot", {"_costo_apify_usd": 0.01}, status="error")) \
        == (0.01, "apify")
    assert costo_real_de_fila(_fila("copilot", None, status="error")) == (0.0, "sin_respuesta")


@pytest.mark.parametrize("malo", ["texto", -1, True, None])
def test_valor_invalido_cae_a_la_tarifa_estimada(malo):
    usd, fuente = costo_real_de_fila(_fila("copilot", {"_costo_apify_usd": malo}))
    assert fuente == "tabla" and usd > 0


def test_la_clave_no_se_lee_fuera_de_scraped():
    usd, fuente = costo_real_de_fila(_fila("perplexity", {"_costo_apify_usd": 99}, method="api"))
    assert usd != 99 and fuente != "apify"


# --- Costo arrastrado de la fila 'error' reemplazada ------------------------

def test_el_costo_arrastrado_se_suma_al_propio():
    fila = _fila("copilot", {"text": "r", "_costo_apify_usd": 0.0055,
                             "_costo_intentos_previos_usd": 0.30})
    assert costo_real_de_fila(fila) == (pytest.approx(0.3055), "apify")


def test_un_raw_item_con_solo_el_arrastre_no_cae_a_la_tarifa():
    """Fila 'error' de una API, sin respuesta, que reemplazó a otra 'error'
    con costo: cuenta lo arrastrado y nada más (sin tarifa inventada)."""
    fila = _fila("chatgpt", {"_costo_intentos_previos_usd": 0.2}, status="error", method="api")
    assert costo_real_de_fila(fila) == (pytest.approx(0.2), "sin_respuesta")




@pytest.mark.parametrize("malo", ["texto", -1, True])
def test_arrastre_invalido_no_suma(malo):
    fila = _fila("copilot", {"_costo_apify_usd": 0.01, "_costo_intentos_previos_usd": malo})
    assert costo_real_de_fila(fila) == (0.01, "apify")
