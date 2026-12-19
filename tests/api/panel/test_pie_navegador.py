"""El pie público del panel atribuye el proyecto, MIRADO en Chrome.

El pie dice «Basado en Según la IA, de Artool» y enlaza al sitio de la
organización que publica el código. Una instalación propia conserva ese
crédito: el enlace es normal (sin `nofollow`) y, como abre otra pestaña, lleva
`rel="noopener"`.

Sin `node` o sin Chrome no se puede mirar: el salto lo dice, y
`PANEL_RUBROS=exigir` lo vuelve fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "pie_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RUBROS") == "exigir"
#: El sitio de la organización. Se arma por partes: el dominio solo aparece
#: escrito en el README, las preguntas frecuentes y el pie del panel.
SITIO = ".".join(("www", "artool", "cl"))


def _app():
    return create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=F.resolutor_del_equipo_y_altas(()),
        servir_front=True, jerarquia=F.jerarquia(), oficiales=F.Oficiales())


def _falta(que: str):
    msg = f"No se pudo MIRAR el pie del panel: falta {que}. PANEL_RUBROS=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    server = uvicorn.Server(uvicorn.Config(_app(), host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover
            raise RuntimeError("uvicorn no arrancó")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def pie() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as url:
        proc = correr(["node", str(ARNES), url, _chrome()], cwd=RAIZ,
                      capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el pie:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def test_el_pie_se_ve_y_atribuye_el_proyecto(pie):
    assert pie["pie"] is not None and pie["visible"], pie
    assert "Basado en Según la IA, de Artool." in pie["pie"]


def test_el_credito_enlaza_al_sitio_de_la_organizacion(pie):
    enlace = pie["enlace"]
    assert enlace and enlace["visible"] and enlace["texto"] == "Artool", pie
    partes = urlsplit(enlace["href"])
    assert (partes.scheme, partes.netloc) == ("https", SITIO)


def test_el_enlace_es_normal_y_abre_otra_pestana_con_noopener(pie):
    enlace = pie["enlace"]
    assert enlace["target"] == "_blank"
    assert enlace["rel"].split() == ["noopener"]
