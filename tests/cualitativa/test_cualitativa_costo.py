"""Tarifa y escenarios de costo (C19)."""
import pytest

from segunlaia.cualitativa import costo


def test_tarifa_batch_es_la_mitad():
    assert costo.costo_usd(entrada=1_000_000, salida=0) == pytest.approx(1.0)
    assert costo.costo_usd(entrada=0, salida=1_000_000) == pytest.approx(5.0)
    assert costo.costo_usd(entrada=1_000_000, salida=0, batch=False) == pytest.approx(2.0)


def test_cache():
    assert costo.costo_usd(entrada=0, salida=0, cache_lectura=1_000_000) == pytest.approx(0.1)
    assert costo.costo_usd(entrada=0, salida=0, cache_escritura=1_000_000, ttl="5m") == pytest.approx(1.25)
    assert costo.costo_usd(entrada=0, salida=0, cache_escritura=1_000_000, ttl="1h") == pytest.approx(2.0)


def test_escenario_sin_cache_paga_el_prefijo_en_cada_peticion():
    assert costo.escenario(n=10, sistema=1000, variable=0, salida=0, aciertos=0) == \
        pytest.approx(costo.costo_usd(entrada=10_000, salida=0))


def test_escenario_con_aciertos():
    # 10 peticiones, 9 leen y 1 escribe (5 min)
    esperado = costo.costo_usd(entrada=500, salida=200, cache_escritura=1000,
                               cache_lectura=9000, ttl="5m")
    assert costo.escenario(n=10, sistema=1000, variable=500, salida=200,
                           aciertos=0.9, ttl="5m") == pytest.approx(esperado)


def test_aciertos_fuera_de_rango():
    with pytest.raises(ValueError):
        costo.escenario(n=1, sistema=1, variable=1, salida=1, aciertos=1.5)


def test_desglose_suma_el_total():
    d = costo.escenario_desglose(n=10, sistema=1000, variable=500, salida=200, aciertos=0.9, ttl="5m")
    assert d["total"] == pytest.approx(d["entrada"] + d["cache_escritura"] + d["cache_lectura"] + d["salida"])
    assert d["entrada"] == pytest.approx(500 * 1e-6)
    assert d["cache_escritura"] == pytest.approx(1000 * 1.25e-6)
    assert d["cache_lectura"] == pytest.approx(9000 * 0.1e-6)
    assert d["salida"] == pytest.approx(200 * 5e-6)
    s = costo.escenario_desglose(n=10, sistema=1000, variable=500, salida=200, aciertos=0)
    assert s["cache_escritura"] == s["cache_lectura"] == 0 and s["entrada"] == pytest.approx(10500e-6)
