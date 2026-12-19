"""Los SDK de proveedores van fijados EXACTO en `pyproject.toml`.

Sin fijar, cada imagen nueva de la captura trae el SDK del día, y el SDK
cambia el contrato con el proveedor sin que cambie una línea del repo: con
`anthropic` 2.x (que manda `anthropic-version: 2026-10-21`) el 100 % de
Claude fallaba con el código de main (prueba de modelos, 2026-11-18). Este
test hace visible que alguien afloje un pin.
"""
from __future__ import annotations

import re
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]

#: Distribuciones que hablan con un proveedor de la captura.
SDK_DE_PROVEEDORES = ("anthropic", "openai", "google-genai", "apify-client", "httpx")


def _dependencias() -> dict[str, str]:
    datos = tomllib.loads((RAIZ / "pyproject.toml").read_text())
    salida = {}
    for dep in datos["project"]["dependencies"]:
        nombre = re.split(r"[<>=!~;\[ ]", dep, maxsplit=1)[0].strip().lower()
        salida[nombre] = dep
    return salida


@pytest.mark.parametrize("sdk", SDK_DE_PROVEEDORES)
def test_sdk_de_proveedor_fijado_exacto(sdk):
    deps = _dependencias()
    assert sdk in deps, f"{sdk} no está en las dependencias"
    especificacion = deps[sdk]
    assert re.fullmatch(rf"{re.escape(sdk)}==\d+(\.\d+)*", especificacion.replace(" ", "")), (
        f"{especificacion!r}: un SDK de proveedor va con '==' exacto")


@pytest.mark.parametrize("sdk", SDK_DE_PROVEEDORES)
def test_el_entorno_tiene_la_version_fijada(sdk):
    """El venv que corre la suite es el que declara el pin: si no, la suite
    estaría probando otro SDK y su verde no diría nada de la imagen."""
    fijada = _dependencias()[sdk].split("==", 1)[1].strip()
    assert metadata.version(sdk) == fijada
