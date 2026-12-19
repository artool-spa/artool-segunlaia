"""`error_message` va a BigQuery: no puede llevar credenciales.

Lo que estos tests defienden no es la lista de patrones de hoy, sino las dos
propiedades que la hacen útil: que el secreto NO sobreviva, y que el
diagnóstico SÍ. Un saneo que borre el texto entero pasa la primera y falla la
segunda, y cambia un problema de seguridad por uno de depuración.
"""
from __future__ import annotations

import pytest

from segunlaia.models import (HarvestOutcome, HarvestTask, build_row,
                              sanear_error_message)

SECRETOS = [
    ("api_key en la query de SerpApi",
     "serpapi/google_ai_mode: ConnectError en "
     "https://serpapi.com/search?api_key=abc123SECRETO&q=bancos", "abc123SECRETO"),
    ("bearer en un header",
     "chatgpt/api: 401 Authorization: Bearer sk-proj-ABCDEF12345678", "sk-proj-ABCDEF12345678"),
    ("token= en una URL",
     "agotados 3 intentos: timeout en https://api.x.com/v1?token=zzz999SECRETO", "zzz999SECRETO"),
    ("api-key con guion y mayúsculas",
     "fallo: https://h.io/s?API-KEY=OtroSecreto123&q=x", "OtroSecreto123"),
]


@pytest.mark.parametrize("nombre,texto,secreto",
                         SECRETOS, ids=[c[0] for c in SECRETOS])
def test_el_secreto_no_sobrevive(nombre, texto, secreto):
    assert secreto not in sanear_error_message(texto)


@pytest.mark.parametrize("nombre,texto,secreto",
                         SECRETOS, ids=[c[0] for c in SECRETOS])
def test_el_diagnostico_si_sobrevive(nombre, texto, secreto):
    """Borrar el texto entero «arregla» la fuga y rompe la columna."""
    salida = sanear_error_message(texto)
    assert "***REDACTADO***" in salida
    primera = texto.split(":")[0]
    assert primera in salida, "se perdió qué proveedor falló"
    assert len(salida) > 20, "quedó un texto inútil para depurar"


def test_un_mensaje_sin_secretos_no_se_toca():
    """Control positivo: sin esto, un saneo que devolviera siempre la cadena
    vacía pasaría todos los tests de arriba."""
    limpio = "Anthropic refusal (category=cyber)"
    assert sanear_error_message(limpio) == limpio


@pytest.mark.parametrize("v", [None, ""])
def test_vacios_pasan_sin_romper(v):
    assert sanear_error_message(v) == v


def test_build_row_sanea_antes_de_persistir():
    """EL TEST QUE IMPORTA: el saneo tiene que estar en el BORDE.

    Si alguien sanea en cada provider en vez de acá, este test se cae — y es
    el que garantiza que un provider nuevo no pueda saltárselo.
    """
    task = HarvestTask(
        run_id="r", method="api", platform="google_ai_mode", locale="none",
        level="category", brand_id=None, category_id="bancos",
        prompt_id="P1", prompt_text="x", run_index=1)
    outcome = HarvestOutcome(
        status="error",
        error_message="serpapi: fallo en https://serpapi.com/s?api_key=FUGA123&q=x")
    fila = build_row(task, outcome, "2026-10-05T00:00:00Z")
    assert "FUGA123" not in fila["error_message"]
    assert "***REDACTADO***" in fila["error_message"]
