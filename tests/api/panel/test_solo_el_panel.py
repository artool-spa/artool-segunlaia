"""Este repositorio trae solo el panel: la raíz lleva a él y no hay portada,
política de privacidad, aviso de cookies ni widget que servir."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS


@pytest.fixture(params=[True, False], ids=["host-publico", "host-con-login"])
def cliente(request) -> TestClient:
    app = create_panel_app(PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
                           token_verifier=lambda _t: {}, portada_publica=request.param)
    return TestClient(app, follow_redirects=False)


@pytest.mark.parametrize("metodo", ["GET", "HEAD"])
def test_la_raiz_lleva_al_panel(cliente, metodo):
    r = cliente.request(metodo, "/")
    assert r.status_code == 302
    assert r.headers["location"] == "/panel"
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("ruta", ["/landing/index.html", "/landing/cookies.js", "/landing/medios/video.mp4",
                                  "/privacidad", "/acceso", "/widget"])
def test_no_hay_portada_ni_widget(cliente, ruta):
    assert cliente.get(ruta).status_code == 404


@pytest.mark.parametrize("ruta", ["/auth/portada", "/auth/portada/salir"])
def test_no_hay_cookie_de_portada(cliente, ruta):
    assert cliente.post(ruta).status_code in (404, 405)


def test_el_panel_no_pide_nada_de_la_portada(cliente):
    html = cliente.get("/panel").text
    for rastro in ("/landing/", "/privacidad", "data-cookies-abrir", 'href="/#historia"', 'href="/#metodologia"'):
        assert rastro not in html, rastro


def test_ninguna_respuesta_se_puede_encuadrar(cliente):
    for ruta in ("/panel", "/widget", "/"):
        assert cliente.get(ruta).headers.get("x-frame-options") == "DENY", ruta
