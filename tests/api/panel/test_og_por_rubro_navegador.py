"""`/rubro/<id>`, la dirección que se comparte de un rubro, MIRADA en Chrome.

* Abre el panel directamente en el desglose de ese rubro, y la barra queda en
  la dirección de siempre (`/panel#/categoria/<id>`), lista para navegar.
* Con un fragmento propio (`/rubro/<id>#/marca/<b>`), manda el fragmento.
* La página trae la `og:url` del rubro.
* Sin errores en la consola.

El arnés cierra Chrome siempre (`finally`, señales) y `correr` mata el grupo.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "og_rubro_arnes_panel.mjs"


def _app():
    listadas = (F.CID,)
    return create_panel_app(
        PanelStoreEstatico(F.datos(), categorias_listadas=listadas), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        servir_front=True, jerarquia=F.jerarquia(), portada_publica=True,
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad(), categorias_listadas=listadas),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion(), categorias_listadas=listadas))


@contextmanager
def _servidor(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while not (server.started and server.servers):
            if time.monotonic() > limite:  # pragma: no cover
                raise RuntimeError("uvicorn no arrancó")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


DIRECTA = f"/rubro/{F.CID}"
CON_FRAGMENTO = f"/rubro/{F.CID}#/marca/{F.BID}"


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node") or not _chrome():
        pytest.skip("falta node o Chrome")
    with _servidor(_app()) as origen:
        r = correr(["node", str(ARNES), origen, _chrome(), f"{DIRECTA},{CON_FRAGMENTO}"],
                   cwd=RAIZ, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


def test_abre_el_panel_en_el_rubro(visto) -> None:
    v = visto[DIRECTA]
    assert v["desglose"], v["texto"]
    assert v["titulo"], v
    assert v["direccion"] == f"/panel#/categoria/{F.CID}"


def test_la_pagina_trae_la_url_del_rubro(visto) -> None:
    assert visto[DIRECTA]["ogUrl"].endswith(f"/rubro/{F.CID}")


def test_un_fragmento_propio_manda(visto) -> None:
    v = visto[CON_FRAGMENTO]
    assert v["direccion"].startswith(f"/panel#/marca/{F.BID}"), v
    assert not v["desglose"]


def test_sin_errores_en_consola(visto) -> None:
    assert visto["errores"] == []
