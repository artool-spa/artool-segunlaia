"""«ND» en el puesto de las marcas sin menciones, en la vista de rubro, MIRADO en Chrome.

Una marca que ninguna respuesta nombró en una dimensión no tiene puntaje y no
compite: va al final de la columna, sin número. Antes dejaba la celda del
puesto vacía y se leía como un error; ahora muestra «ND» (no disponible), con
`title` y `aria-label`, del tamaño y el color atenuado del número. Las demás
filas conservan su puesto.

Sin `node` o sin Chrome no se puede mirar: el salto lo dice, y
`PANEL_RUBROS=exigir` lo vuelve fallo. `PANEL_ND_CAPTURAS=<dir>` guarda la
captura (`PANEL_ND_PREFIJO` la nombra).
"""
from __future__ import annotations

import copy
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
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "puesto_nd_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RUBROS") == "exigir"
CAPTURAS = os.environ.get("PANEL_ND_CAPTURAS")
PREFIJO = os.environ.get("PANEL_ND_PREFIJO", "rubro")
TEXTO = "No disponible: sin menciones en esta dimensión"
#: Sin menciones por dimensión: Confiabilidad y Recomendación, no Visibilidad.
SIN_CONF = ["banco-ripley", "coopeuch", "banco-falabella"]
SIN_REC = ["coopeuch", "banco-falabella"]


def _con_sin(d: dict, brands: list[str]) -> dict:
    d = copy.deepcopy(d)
    d["sin_menciones"] = [[F.CID, b] for b in brands]
    return d


def _app():
    return create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=F.resolutor_del_equipo_y_altas(()),
        servir_front=True, jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(_con_sin(F.datos_de_confiabilidad(), SIN_CONF)),
        store_recomendacion=PanelStoreEstatico(_con_sin(F.datos_de_recomendacion(), SIN_REC)))


def _falta(que: str):
    msg = f"No se pudo MIRAR la vista de rubro: falta {que}. PANEL_RUBROS=exigir lo convierte en fallo."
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
def columnas() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome()]
        if CAPTURAS:
            Path(CAPTURAS).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", CAPTURAS, "--prefijo", PREFIJO]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la vista de rubro:\n{proc.stderr[-3000:]}")
    return {c["titulo"]: c["filas"] for c in json.loads(proc.stdout)["columnas"]}


def _col(columnas: dict, prefijo: str) -> list[dict]:
    return next(f for t, f in columnas.items() if t.startswith(prefijo))


@pytest.mark.parametrize("titulo,esperadas", [
    ("Visibilidad", []), ("Confiabilidad", SIN_CONF), ("Recomendación", SIN_REC)])
def test_las_filas_sin_menciones_muestran_ND_y_las_demas_su_numero(columnas, titulo, esperadas):
    filas = _col(columnas, titulo)
    assert sorted(f["marca"] for f in filas if f["sinMenciones"]) == sorted(esperadas)
    for f in filas:
        if f["sinMenciones"]:
            assert f["nd"] and f["num"] == "ND", f
            assert f["title"] == TEXTO and f["aria"] == TEXTO
        else:
            assert not f["nd"] and f["num"].rstrip("º").isdigit(), f


def test_los_puestos_con_puntaje_son_correlativos_y_ND_va_al_final(columnas):
    filas = _col(columnas, "Confiabilidad")
    nums = [f["num"] for f in filas]
    con = [int(x) for x in nums if x != "ND"]
    assert con == list(range(1, len(con) + 1))
    assert nums[len(con):] == ["ND"] * len(SIN_CONF)


def test_ND_tiene_el_tamano_y_el_color_atenuado_del_numero(columnas):
    filas = _col(columnas, "Confiabilidad")
    nd = next(f for f in filas if f["nd"])
    # El color del número que NO es medalla (4.º en adelante): el mismo atenuado.
    otro = next(f for f in filas if not f["nd"] and int(f["num"]) > 3)
    assert (nd["color"], nd["tam"]) == (otro["color"], otro["tam"])
