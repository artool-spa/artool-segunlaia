"""Nombre de los lugares de las tarjetas de Google AI Mode.

Cuando Google AI Mode recomienda lugares, cada tarjeta llega sin el nombre:
solo trae los links «Llamar», «Cómo llegar» y «Sitio web». El link «Cómo
llegar» es un `google.com/maps/dir/…` que lleva el lugar de destino como
`!1s<data_id>`, con `data_id = 0x<hex>:0x<hex>`. El nombre de cada lugar se
consultó en Google Maps y vive en `data/lugares_ai_mode.alpha.yaml`, una
entrada por data_id.

Los nombres son solo para mostrar. No cuentan como mención ni atribuyen la
tarjeta a una marca, y no cambian las respuestas guardadas.

El módulo es puro: no llama a ninguna API y no depende de scoring ni del
panel. `scripts/lugares_ai_mode.py` produce el archivo.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse

import yaml

#: El archivo versionado de lugares de la batería Alpha.
ARCHIVO = Path(__file__).resolve().parents[1] / "data" / "lugares_ai_mode.alpha.yaml"

#: Un data_id de Google Maps: dos enteros hexadecimales separados por «:».
_DATA_ID = re.compile(r"0x[0-9a-f]+:0x[0-9a-f]+")
#: El lugar dentro del `data=` de un link de Maps: `!1s<data_id>`.
_LUGAR = re.compile(r"!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)")
#: `google.com`, `www.google.cl`, `maps.google.com.ar`…
_HOST_GOOGLE = re.compile(r"(?:[a-z0-9-]+\.)*google\.[a-z]{2,3}(?:\.[a-z]{2})?")


def data_id_de_enlace(url: str | None) -> str | None:
    """El data_id del lugar de un link «Cómo llegar» de Google Maps, en
    minúsculas; `None` si el link no es de Maps o no trae data_id.

    Con varios lugares en el link (origen y destino), devuelve el último,
    que es el destino."""
    if not url:
        return None
    partes = urlparse(url)
    if not _HOST_GOOGLE.fullmatch((partes.hostname or "").lower()):
        return None
    if not partes.path.startswith("/maps"):
        return None
    lugares = _LUGAR.findall(unquote(partes.path))
    return lugares[-1].lower() if lugares else None


@lru_cache(maxsize=None)
def cargar(ruta: Path) -> dict[str, dict]:
    """El archivo de lugares, `{data_id: {nombre, place_id, …}}`. Se lee una
    vez por proceso y ruta."""
    with open(ruta, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _campo(data_id: str | None, campo: str) -> str | None:
    if not data_id:
        return None
    entrada = cargar(ARCHIVO).get(data_id.lower())
    return (entrada or {}).get(campo) or None


def nombre_de_lugar(data_id: str | None) -> str | None:
    """El nombre de Google Maps del lugar, o `None` si no está en el archivo
    o Maps no lo encontró."""
    return _campo(data_id, "nombre")


def pais_de_lugar(data_id: str | None) -> str | None:
    """El país del lugar según Google Maps, en español («Chile», «Estados
    Unidos»), o `None` si no está en el archivo o Maps no lo trae."""
    return _campo(data_id, "pais")
