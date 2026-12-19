"""La precarga del panel (`static/precarga.js`).

Un punto que se transforma en los logos de las IA, al centro de la página,
mientras la vista espera datos. Dos mitades:

* **Archivos**: `index.html` la carga una vez, antes de `app.js` (tiene que
  envolver `fetch` antes del primer pedido), y no queda nada del adaptador de
  la réplica de diseño.
* **Ejecutada** (`precarga_arnes.mjs`, con `node`): el archivo tal cual se
  sirve, contra un DOM y un reloj de juguete. Aparece al arrancar y tras
  140 ms de un pedido a `/api` mientras la vista dice «Cargando…»; se retira
  cuando la vista tiene contenido y emite `precarga-fuera` una vez; no tapa el
  login; no cuenta lo que no es `/api`; deja pasar el token intacto.

Sin `node` el test se salta diciendo por qué; `PANEL_PRECARGA=exigir` lo
vuelve fallo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[3]
ESTATICOS = RAIZ / "segunlaia" / "api" / "panel" / "static"
PRECARGA = ESTATICOS / "precarga.js"
ARNES = Path(__file__).parent / "precarga_arnes.mjs"
EXIGIR = os.environ.get("PANEL_PRECARGA") == "exigir"


def test_index_carga_la_precarga_una_vez_y_antes_de_la_app():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert html.count('<script src="/static/precarga.js"></script>') == 1
    assert html.index("/static/precarga.js") < html.index("/static/app.js")


def test_no_queda_nada_del_adaptador_de_la_replica():
    for f in ESTATICOS.glob("*.*"):
        if f.suffix not in {".js", ".css", ".html"}:
            continue
        t = f.read_text(encoding="utf-8")
        assert not re.search(r"\bHP\.|window\.HP\b|#hp\b|\.hp\b|getElementById\(\"hp\"\)", t), f.name


@pytest.fixture(scope="module")
def visto() -> dict:
    node = shutil.which("node")
    if not node:
        if EXIGIR:
            pytest.fail("PANEL_PRECARGA=exigir y no hay node")
        pytest.skip("sin node no se puede ejecutar precarga.js")
    r = subprocess.run([node, str(ARNES), str(PRECARGA)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_al_arrancar_tapa_y_se_queda_mientras_hay_pedido(visto):
    a = visto["arranque"]
    assert a["alArrancar"] and a["conPedido"], a


def test_se_retira_tras_un_respiro_cuando_la_vista_tiene_contenido(visto):
    a = visto["arranque"]
    assert a["antesDelRespiro"] is True and a["alFinal"] is False, a


def test_al_retirarse_avisa_una_vez(visto):
    assert visto["arranque"]["fuera"] == 1
    assert visto["navegar"]["fuera"] == 1


def test_el_pedido_llega_con_su_token_intacto(visto):
    a = visto["arranque"]
    assert a["url"] == "/api/categorias/orden"
    assert a["init"] == {"headers": {"Authorization": "Bearer T"}}


def test_al_navegar_aparece_pasados_140_ms_y_no_antes(visto):
    n = visto["navegar"]
    assert n == {"quieta": False, "a100": False, "a200": True, "alFinal": False, "fuera": 1}


def test_un_pedido_secundario_no_tapa_lo_que_ya_se_ve(visto):
    assert visto["secundario"] == {"visible": False, "montada": False}


def test_lo_que_no_es_api_no_cuenta(visto):
    s = visto["no_api"]
    assert s["pedidos"] == 2, "los pedidos ajenos igual salen"
    assert s["tras_arranque"] is False and s["visible"] is False, s


def test_no_tapa_el_login(visto):
    s = visto["login"]
    assert s["alArrancar"] is False and s["conPedido"] is False, s
    assert s["alCerrarLogin"] is True, "cerrado el login, el pedido pendiente sí se espera"


def test_un_pedido_que_falla_la_retira_y_el_error_sigue(visto):
    assert visto["falla"] == {"durante": True, "error": "red", "alFinal": False, "sinPedidos": False}


def test_expone_su_api(visto):
    assert visto["api"]["tiene"] == ["function", "function", "function"]


def test_el_punto_del_logo_no_se_rompe_con_el_primer_cuadro(visto):
    """Chrome pasa al cuadro la hora en que empezó, que puede ser anterior a la
    creación del punto: sin tope la vuelta era −1 y el dibujo lanzaba un error."""
    assert visto["punto"] == {"error": None}


def test_terminado_el_fundido_se_saca_del_todo_y_vuelve_al_mostrarse(visto):
    """Si el navegador se salta el último cuadro del fundido, la precarga no puede quedar pintada encima."""
    assert visto["fundido"] == {"durante": "", "enElFundido": "", "tras": "none", "deNuevo": "", "visibleDeNuevo": True}


def test_una_vista_marcada_ocupada_tambien_espera(visto):
    assert visto["ocupada"] == {"ocupada": True, "alSoltar": False}
