"""El techo del modo seco SIN `--contar-tokens` ni salida medida es un techo:
no queda por debajo del costo real.

Cifras reales: `tests/fixtures/cualitativa/piloto_costo_real.json` (totales
del piloto) y `tests/fixtures/cualitativa/salida_por_marca_real.json` (salida
por marca de la medición publicada)."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("extractor_cualitativo_techo",
                                               RAIZ / "scripts" / "extractor_cualitativo.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

FIX = RAIZ / "tests/fixtures/cualitativa"
PILOTO = json.loads((FIX / "piloto_costo_real.json").read_text(encoding="utf-8"))["piloto"]
MARCAS = json.loads((FIX / "salida_por_marca_real.json").read_text(encoding="utf-8"))["marcas"]


def _repartir(total: int, n: int) -> list[int]:
    base, resto = divmod(total, n)
    return [base + (1 if i < resto else 0) for i in range(n)]


@pytest.mark.parametrize("m", MARCAS, ids=lambda m: m["marca"])
def test_la_salida_supuesta_mas_alta_cubre_la_real_de_cada_marca(m):
    tokens = [c / E.CHARS_POR_TOKEN_SUPUESTO for c in _repartir(m["caracteres_respuesta"], m["n"])]
    assert max(E.salida_supuesta(tokens).values()) >= m["tokens_salida"]


def test_la_salida_supuesta_central_no_infla_el_total():
    """El escenario del medio queda cerca de lo real (no es un techo inflado a ciegas)."""
    tokens = [m["caracteres_respuesta"] / m["n"] / E.CHARS_POR_TOKEN_SUPUESTO
              for m in MARCAS for _ in range(m["n"])]
    central = sorted(E.salida_supuesta(tokens).values())[1]
    real = sum(m["tokens_salida"] for m in MARCAS)
    assert central == pytest.approx(real, rel=0.10)


def _plan_del_piloto():
    n = PILOTO["respuestas"]
    mensajes = _repartir(PILOTO["caracteres_mensaje"], n)
    respuestas = _repartir(PILOTO["caracteres_respuesta"], n)
    pets = [{"params": {"messages": [{"content": "x" * c}]}} for c in mensajes]
    resps = [NS(answer_text="x" * c, reactivo_id="2.1") for c in respuestas]
    args = NS(contar_tokens=0, run_id="piloto")
    return E.plan(args, resps, pets, None)


def test_el_techo_por_lotes_cubre_el_costo_real_del_piloto():
    assert E.costo_techo(_plan_del_piloto(), False) >= PILOTO["costo_usd"]


def test_el_techo_sincrono_cubre_el_costo_real_del_piloto_a_tarifa_completa():
    real_sincrono = PILOTO["costo_usd"] / E.costo.DESCUENTO_BATCH
    assert E.costo_techo(_plan_del_piloto(), True) >= real_sincrono


def test_la_salida_del_plan_cubre_la_salida_real_del_piloto():
    p = _plan_del_piloto()
    assert max(p["tokens_salida"].values()) >= PILOTO["tokens_salida"]


def test_los_supuestos_de_entrada_son_los_que_midio_la_api_de_conteo():
    """Sin `--contar-tokens`, los caracteres por token y el esquema con su
    envoltura son los que midió la API de conteo en el piloto."""
    conteo = json.loads((FIX / "piloto_costo_real.json").read_text(encoding="utf-8"))["conteo_api"]
    assert E.CHARS_POR_TOKEN_SUPUESTO == conteo["caracteres_por_token"]
    assert E.FIJO_SUPUESTO == conteo["esquema_y_envoltura"]
