"""Un rubro que la lista no muestra no se publica; uno listado abre su desglose.

* El servidor: `/api/categorias/orden?categoria=X` trae ese rubro si está
  listado, con la misma forma; uno no listado o inexistente responde 404. Sin
  el parámetro la lista sigue siendo la de siempre.
* La pantalla (Chrome): `#/categoria/<listado>` pinta el desglose nuevo, con
  sus tres columnas; `#/categoria/<no-listado>` dice que el enlace no lleva a
  nada, sin errores en la consola.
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
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "rubro_oculto_arnes_panel.mjs"


def _app(listadas=(F.CID,), servir_front=False, con_dimensiones=True):
    return create_panel_app(
        PanelStoreEstatico(F.datos(), categorias_listadas=listadas), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        servir_front=servir_front, jerarquia=F.jerarquia(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad()) if con_dimensiones else None,
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion()) if con_dimensiones else None)


def _pedir(app, ruta):
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer x"})
    return c.get(ruta)


def _get(app, ruta):
    return _pedir(app, ruta).json()


def test_la_lista_sigue_trayendo_solo_los_listados() -> None:
    assert [c["category_id"] for c in _get(_app(), "/api/categorias/orden")["categorias"]] == [F.CID]


def test_un_rubro_listado_se_pide_por_su_id_con_las_tres_dimensiones() -> None:
    d = _get(_app(), f"/api/categorias/orden?categoria={F.CID}")
    assert [c["category_id"] for c in d["categorias"]] == [F.CID]
    marcas = d["categorias"][0]["marcas"]
    assert marcas and all({"visibilidad", "recomendacion", "confiabilidad"} <= set(m) for m in marcas)
    assert "nombres_de_dimension" in d


@pytest.mark.parametrize("cid", [F.UCID, "no-existe"])
def test_un_rubro_no_listado_o_inexistente_responde_404(cid) -> None:
    assert _pedir(_app(), f"/api/categorias/orden?categoria={cid}").status_code == 404
    assert _pedir(_app(), f"/api/categoria/{cid}").status_code == 404


def test_un_rubro_sin_dimensiones_publicadas_viaja_con_null() -> None:
    marcas = _get(_app(con_dimensiones=False),
                  f"/api/categorias/orden?categoria={F.CID}")["categorias"][0]["marcas"]
    assert marcas and all(m["confiabilidad"] is None and m["recomendacion"] is None for m in marcas)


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
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node") or not _chrome():
        pytest.skip("falta node o Chrome")
    args = ["--capturas", os.environ["RUBRO_OCULTO_CAPTURAS"]] if os.environ.get("RUBRO_OCULTO_CAPTURAS") else []
    with _servidor(_app(servir_front=True)) as url:
        r = correr(
            ["node", str(ARNES), url, _chrome(), f"#/categoria/{F.CID},#/categoria/{F.UCID}", *args],
            cwd=RAIZ, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


def test_el_rubro_listado_abre_la_vista_nueva(visto) -> None:
    v = visto[f"#/categoria/{F.CID}"]
    assert v["nuevo"], v["texto"][:400]
    assert [c["titulo"] for c in v["columnas"]] == [
        "Visibilidad", "Confiabilidad", "Recomendación espontánea"], v["columnas"]
    assert all(c["filas"] > 0 for c in v["columnas"])
    assert "empatada" not in v["texto"] and "le gana" not in v["texto"]


def test_el_rubro_no_listado_dice_que_el_enlace_no_lleva_a_nada(visto) -> None:
    v = visto[f"#/categoria/{F.UCID}"]
    assert not v["nuevo"] and not v["columnas"]
    assert "No se encontró lo que pide el enlace" in v["texto"], v["texto"][:400]


def test_sin_errores_en_consola(visto) -> None:
    assert visto["errores"] == []
