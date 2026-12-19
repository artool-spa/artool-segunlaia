"""Los archivos estáticos salen con su `Content-Type`, sin depender del sistema.

`python:3.12-slim` no trae `/etc/mime.types`, y la tabla interna de `mimetypes`
no conoce `.webp` ni `.woff2`: un `FileResponse` los serviría como
`application/octet-stream`. Estos tests vacían la tabla (el contenedor) antes
de construir la app, así que en un Mac con `mime.types` tampoco pasan en falso.
"""
from __future__ import annotations

import mimetypes

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import ESTATICOS, create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS


@pytest.fixture(autouse=True)
def tabla_de_contenedor(monkeypatch):
    """La tabla de un contenedor slim: solo lo que trae Python, sin archivos."""
    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes(filenames=()))
    assert mimetypes.guess_type("x.webp")[0] is None      # el punto de partida


def _cliente(**kw) -> TestClient:
    app = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=kw.pop("token_verifier", lambda _t: {}),
        **kw)
    return TestClient(app, base_url="https://testserver")






def test_las_fuentes_woff2_del_panel_salen_como_font_woff2():
    fuentes = sorted(p.name for p in ESTATICOS.glob("*.woff2"))
    assert fuentes
    c = _cliente()
    for nombre in fuentes:
        assert c.get(f"/static/{nombre}").headers["content-type"] == "font/woff2"
