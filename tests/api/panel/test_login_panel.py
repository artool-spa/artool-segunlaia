"""El proxy de `/__/auth/*` montado en el panel: público, sin indexar y
contra el destino fijo."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.store import PanelStoreEstatico


def test_el_proxy_esta_montado_es_publico_y_no_se_indexa():
    vistos = []

    def destino(req: httpx.Request) -> httpx.Response:
        vistos.append(req)
        return httpx.Response(200, text="<html>handler</html>",
                              headers={"content-type": "text/html"})

    app = create_panel_app(PanelStoreEstatico({}),
                           transporte_de_login=httpx.MockTransport(destino))
    c = TestClient(app, base_url="https://segunlaia.mi-dominio.example")
    r = c.get("/__/auth/handler?apiKey=k")
    assert r.status_code == 200 and r.text == "<html>handler</html>"
    assert r.headers["x-robots-tag"] == "noindex"
    assert str(vistos[0].url) == (
        "https://mi-proyecto.firebaseapp.com/__/auth/handler?apiKey=k")
    assert c.post("/__/auth/handler", content=b"a=1").status_code == 200


def test_sin_front_no_hay_proxy():
    app = create_panel_app(PanelStoreEstatico({}), servir_front=False)
    assert TestClient(app).get("/__/auth/handler").status_code == 404
