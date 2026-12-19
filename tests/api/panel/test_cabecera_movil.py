"""La cabecera del panel en un teléfono: ninguna pieza sobre otra, TAMBIÉN en el ingreso.

**Qué falló.** En un iPhone, en la pantalla de ingreso, «Ver metodología»
quedaba sobre el logo y el selector de tema sobre «mi-dominio.example». La cabecera
móvil junta esas piezas en un botón de menú (`menuDeCabecera`), pero `app.js`
solo la armaba DESPUÉS de entrar: antes de la sesión el teléfono mostraba la
cabecera ancha, que a 390 px no cabe. Con sesión se veía bien, así que quien
mirara solo el panel armado no lo notaba.

Se mide con un navegador de verdad (la cascada CSS manda) y con cajas reales:
ninguna pieza de la cabecera se cruza con otra a 360, 390 y 430 px, en los dos
estados. Sin `node` o sin Chrome el salto dice por qué; `PANEL_GATE_VISIBLE=exigir`
lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "cabecera_movil_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_GATE_VISIBLE") == "exigir"
ANCHOS = ("360", "390", "430")


def _verificador_local(_token):
    return {"email": "local@ejemplo.org", "email_verified": True}


@contextmanager
def _servidor(*, auth_desactivada: bool):
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        token_verifier=_verificador_local if auth_desactivada else None,
        servir_front=True,
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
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
def cajas():
    def falta(que):
        msg = f"No se pudo MIRAR la cabecera: falta {que}."
        if EXIGIR:
            pytest.fail(msg)
        pytest.skip(msg)

    if not shutil.which("node"):
        falta("`node` en el PATH")
    if not _chrome():
        falta("un Chrome/Chromium instalado")
    with _servidor(auth_desactivada=False) as con_gate, _servidor(auth_desactivada=True) as con_sesion:
        proc = correr(
            ["node", str(ARNES), con_gate, con_sesion, _chrome(), *ANCHOS],
            cwd=RAIZ, capture_output=True, text=True, timeout=240,
        )
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la cabecera:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


@pytest.mark.parametrize("ancho", ANCHOS)
@pytest.mark.parametrize("estado", ["ingreso", "sesion"])
class TestLaCabeceraMovilNoSeMonta:
    def test_ninguna_pieza_queda_sobre_otra(self, cajas, ancho, estado):
        v = cajas[ancho][estado]
        assert v["choques"] == [], (
            f"a {ancho} px, en «{estado}», la cabecera se monta sobre sí misma: {v['choques']}")

    def test_solo_el_logo_y_el_boton_de_menu_a_la_vista(self, cajas, ancho, estado):
        """Los enlaces y el tema van DENTRO del menú: a la vista queda el logo y el botón."""
        v = cajas[ancho][estado]
        assert "sia-menu-btn" in v["piezas"], f"sin botón de menú a {ancho} px en «{estado}»: {v['piezas']}"
        sueltas = {"sia-metodologia", "sia-historia", "sia-web-empresa", "tema", "btn-salir"} & set(v["piezas"])
        assert not sueltas, f"quedaron sueltas fuera del menú: {sorted(sueltas)}"

    def test_nada_se_sale_de_la_pantalla(self, cajas, ancho, estado):
        v = cajas[ancho][estado]
        assert v["fuera"] == [] and v["desborde"] is False, v
