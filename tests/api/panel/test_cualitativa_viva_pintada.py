"""La zona cualitativa PINTADA con el dato vivo (solo lectura).

Abre en Chrome la ficha de `banco-de-chile` servida por la app real sobre el
almacén de BigQuery del pin (como Artool) y comprueba que se pintan «Cómo
describen a la marca» y «Atributos y defectos», con citas que abren la
respuesta completa. Es la prueba de que el front y la ruta `/cualitativa`
hablan el mismo idioma con datos de verdad y no solo con fixtures.

Sin BigQuery, `node` o Chrome se salta diciendo por qué;
`PANEL_DIMENSION_VIVA=exigir` lo convierte en fallo. Solo `SELECT`.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "cualitativa_viva_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _saltar("no hay `node` para ejecutar el arnés")
    if not _chrome():
        _saltar("no hay Chrome/Chromium")
    try:
        from google.cloud import bigquery

        cli = bigquery.Client(project="mi-proyecto")
        list(cli.query("SELECT 1").result())
    except Exception as e:  # noqa: BLE001
        _saltar(f"no se pudo abrir BigQuery: {e!r}")
    app = create_panel_app(
        BigQueryPanelStore(cli), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True}, servir_front=True,
        jerarquia=Jerarquia.desde_yaml(RAIZ / "data" / "brands.alpha.yaml", RAIZ / "data" / "categories.alpha.yaml"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite and not (server.started and server.servers):
            time.sleep(0.05)
        url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
        proc = correr(["node", str(ARNES), url, _chrome(), "banco-de-chile"],
                              cwd=RAIZ, capture_output=True, text=True, timeout=300)
    finally:
        server.should_exit = True
        hilo.join(timeout=20)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la ficha viva:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def test_se_pintan_como_describen_y_atributos_con_citas(visto) -> None:
    assert visto["hayFicha"], "la ficha no se pintó"
    assert "Lo que dicen las IA" in visto["secciones"]
    assert "Atributos y defectos" in visto["secciones"]
    assert "Cómo describen a la marca" in visto["texto"]
    assert visto["citas"] > 10, visto["citas"]
    assert all(t.strip() for t in visto["textosDeCita"])
    assert [p for p in visto["pestanas"]][:3] == ["Perfil ciudadano", "Perfil financiero", "Perfil laboral"]


def test_como_artool_se_pinta_tambien_la_zona_privada(visto) -> None:
    for s in ("Episodios y sanciones", "Quejas recurrentes", "Ficha según las IA"):
        assert s in visto["secciones"], s


def test_una_cita_abre_la_respuesta_completa_viva(visto) -> None:
    m = visto["modal"]
    assert m["abierto"] and m["titulo"].startswith("Banco de Chile"), m
    assert m["cuerpo"].strip()
