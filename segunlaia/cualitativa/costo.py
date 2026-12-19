"""Tarifas y estimación de costo del extractor (C19).

Tarifa de `claude-sonnet-5-5` en la API de Anthropic (US$ por millón de
tokens, tabla de modelos del 2026-10-06): entrada 2,00 · salida 10,00. La
API de Message Batches cobra la mitad de todo. Caché: escribir cuesta 1,25×
la entrada con duración de 5 minutos y 2× con una hora; leer, 0,1×.
"""
from __future__ import annotations

ENTRADA = 2.00
SALIDA = 10.00
DESCUENTO_BATCH = 0.5
ESCRITURA_CACHE = {"5m": 1.25, "1h": 2.0}
LECTURA_CACHE = 0.1


def desglose_usd(*, entrada: int, salida: int, cache_escritura: int = 0,
                 cache_lectura: int = 0, ttl: str = "1h",
                 batch: bool = True) -> dict[str, float]:
    """Costo por componente: entrada sin caché, escritura y lectura de caché,
    salida y total. `entrada` son los tokens de entrada SIN caché (como
    `usage.input_tokens`)."""
    m = 1e-6 * (DESCUENTO_BATCH if batch else 1.0)
    d = {"entrada": m * entrada * ENTRADA,
         "cache_escritura": m * cache_escritura * ENTRADA * ESCRITURA_CACHE[ttl],
         "cache_lectura": m * cache_lectura * ENTRADA * LECTURA_CACHE,
         "salida": m * salida * SALIDA}
    d["total"] = sum(d.values())
    return d


def costo_usd(**k) -> float:
    """Costo total de una petición (o de una suma de peticiones)."""
    return desglose_usd(**k)["total"]


def escenario(*, n: int, sistema: int, variable: int, salida: int,
              aciertos: float, ttl: str = "1h") -> float:
    return escenario_desglose(n=n, sistema=sistema, variable=variable,
                              salida=salida, aciertos=aciertos, ttl=ttl)["total"]


def escenario_desglose(*, n: int, sistema: int, variable: int, salida: int,
                       aciertos: float, ttl: str = "1h") -> dict[str, float]:
    """Costo de `n` peticiones batch que comparten un prefijo de `sistema`
    tokens, con `variable` tokens propios en total y `salida` tokens de
    salida en total; `aciertos` es la fracción de peticiones que leen el
    prefijo de la caché (0 = sin caché). Con caché, la primera escritura de
    cada petición que no acierta se paga como escritura."""
    if not 0.0 <= aciertos <= 1.0:
        raise ValueError("aciertos fuera de [0, 1]")
    if aciertos == 0.0:
        return desglose_usd(entrada=n * sistema + variable, salida=salida)
    leen = round(n * aciertos)
    escriben = n - leen
    return desglose_usd(entrada=variable, salida=salida,
                     cache_escritura=escriben * sistema,
                     cache_lectura=leen * sistema, ttl=ttl)
