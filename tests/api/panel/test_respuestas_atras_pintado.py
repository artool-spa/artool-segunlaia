"""Los dos «atrás» de la página de respuestas de una marca, MIRADOS en Chrome.

El botón «Volver» de la cabecera lleva a la ficha de la marca (con su rubro si
venía) y dice adónde lleva; el atrás del navegador vuelve a la página anterior,
también si se entró directo por la dirección; la miga de la marca lleva a su
ficha. `atras_respuestas_arnes_panel.mjs` hace el recorrido.

Sin `node` o sin Chrome se salta diciendo por qué; `PANEL_RESPUESTAS=exigir`
lo vuelve fallo. `PANEL_ATRAS_CAPTURAS=<dir>` guarda las capturas.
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

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "atras_respuestas_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RESPUESTAS") == "exigir"
CAPTURAS = os.environ.get("PANEL_ATRAS_CAPTURAS")
FICHA = f"#/marca/{F.BID}?categoria={F.CID}"


def _falta(que: str):
    msg = f"No se pudo MIRAR el atrás de las respuestas: falta {que}. PANEL_RESPUESTAS=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    server = uvicorn.Server(uvicorn.Config(F.servidor_de_ficha(True), host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite and not (server.started and server.servers):
            time.sleep(0.05)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome(), F.BID, F.CID]
        if CAPTURAS:
            Path(CAPTURAS).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar las respuestas:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def test_sin_errores_en_la_pagina(visto) -> None:
    assert visto["errores"] == []


def test_el_boton_de_la_cabecera_dice_que_vuelve_a_la_marca(visto) -> None:
    b = visto["directo"]["boton"]
    assert b["visible"] and b["texto"] == f"←Volver a {visto['nombre']}", b
    assert b["titulo"] == f"Volver a {visto['nombre']}", b
    assert b["nombre"] == f"Volver a {visto['nombre']}", b


def test_el_boton_lleva_a_la_ficha_con_su_rubro(visto) -> None:
    assert visto["directo"]["trasBoton"] == FICHA


def test_el_boton_sin_rubro_lleva_a_la_ficha_sin_rubro(visto) -> None:
    assert visto["sinRubro"] == f"#/marca/{F.BID}"


def test_entrando_directo_el_atras_del_navegador_vuelve_a_la_pagina_anterior(visto) -> None:
    d = visto["directo"]
    assert d["atras1"].startswith(f"#/marca/{F.BID}/respuestas"), d
    assert d["atras2"] == "about:blank", d


def test_desde_la_ficha_el_atras_del_navegador_vuelve_a_la_ficha(visto) -> None:
    d = visto["desdeFicha"]
    assert d["en"].startswith(f"#/marca/{F.BID}/respuestas"), d
    assert d["atras"] == FICHA, d


def test_la_miga_de_la_marca_lleva_a_su_ficha(visto) -> None:
    assert visto["migas"][-2:] == [visto["nombre"], "Respuestas"]
    assert visto["miga"] == FICHA


def test_fuera_de_las_respuestas_el_boton_vuelve_a_los_rubros(visto) -> None:
    assert visto["fuera"]["texto"] == "←Volver a todos los rubros", visto["fuera"]


@pytest.mark.parametrize("w", ["360", "390", "480", "768", "1024"])
def test_en_anchos_angostos_el_boton_cabe_y_sigue_diciendo_la_marca(visto, w) -> None:
    b = visto["anchos"][w]
    assert b["visible"] and b["dentro"] and b["sobra"] <= 0 and not b["pisaElLogo"], b
    # Hasta la tableta se ve «← <marca>» (bajo 400 px, solo la flecha); el nombre accesible dice adónde lleva.
    assert b["nombre"] == f"Volver a {visto['nombre']}", b
    if int(w) > 400:
        assert visto["nombre"][:5] in b["seVe"], b
