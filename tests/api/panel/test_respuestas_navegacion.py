"""Navegación continua entre plataformas en la página de respuestas.

La lógica de «a cuál plataforma se pasa» (`plataformaVecina`) y de «qué pide un
deslizamiento» (`pasoDeDeslizar`) son funciones puras de `respuestas.js`: se
extraen del archivo y se ejecutan con node, sin navegador. Lo que cablea esa
lógica a la pantalla (flechas, teclado, toque) se mira en el texto del archivo.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from segunlaia.api.panel.app import ESTATICOS

JS = (ESTATICOS / "respuestas.js").read_text(encoding="utf-8")
ORDEN = ["chatgpt", "claude", "gemini", "google_ai_mode", "perplexity", "copilot"]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="falta node")


def _funcion(nombre: str) -> str:
    m = re.search(rf"^(?:const {nombre} = .*?;|function {nombre}\(.*?^\}})$", JS, re.S | re.M)
    assert m, f"no encuentro {nombre} en respuestas.js"
    return m.group(0)


def _js(expresion: str):
    fuente = "\n".join(_funcion(n) for n in ("preguntaDe", "hayEn", "plataformaVecina", "pasoDeDeslizar"))
    r = subprocess.run(["node", "-e", f"{fuente}\nconsole.log(JSON.stringify({expresion}));"],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


def _vecina(plataformas_con_respuesta, desde, paso, orden=ORDEN):
    cat = {"plataformas": [{"id": i} for i in orden],
           "preguntas": [{"id": "q1", "plataformas": plataformas_con_respuesta}]}
    return _js(f"plataformaVecina({json.dumps(cat)}, 'q1', {json.dumps(desde)}, {paso})")


def test_seguir_pasa_a_la_siguiente_y_volver_a_la_anterior():
    assert _vecina(ORDEN, "chatgpt", 1) == "claude"
    assert _vecina(ORDEN, "claude", -1) == "chatgpt"
    assert _vecina(ORDEN, "gemini", 1) == "google_ai_mode"


def test_respeta_el_orden_del_catalogo_y_no_el_de_la_pregunta():
    assert _vecina(["copilot", "claude", "chatgpt"], "chatgpt", 1) == "claude"


def test_los_extremos_no_tienen_vecina():
    assert _vecina(ORDEN, "chatgpt", -1) is None
    assert _vecina(ORDEN, "copilot", 1) is None


def test_salta_las_plataformas_sin_respuestas_en_esa_pregunta():
    con = ["chatgpt", "gemini", "copilot"]
    assert _vecina(con, "chatgpt", 1) == "gemini"
    assert _vecina(con, "copilot", -1) == "gemini"
    assert _vecina(con, "gemini", -1) == "chatgpt"


def test_la_vecina_se_calcula_con_la_pregunta_elegida():
    cat = {"plataformas": [{"id": i} for i in ORDEN],
           "preguntas": [{"id": "q0", "plataformas": ["chatgpt", "claude"]},
                         {"id": "q1", "plataformas": ["chatgpt", "gemini"]}]}
    assert _js(f"plataformaVecina({json.dumps(cat)}, 'q1', 'chatgpt', 1)") == "gemini"
    assert _js(f"plataformaVecina({json.dumps(cat)}, 'q0', 'chatgpt', 1)") == "claude"


def test_si_solo_quedan_vacias_mas_alla_es_un_extremo():
    assert _vecina(["chatgpt", "claude"], "claude", 1) is None
    assert _vecina(["claude", "copilot"], "claude", -1) is None


def test_desde_una_plataforma_sin_respuestas_igual_encuentra_la_vecina():
    assert _vecina(["claude", "copilot"], "gemini", 1) == "copilot"
    assert _vecina(["claude", "copilot"], "gemini", -1) == "claude"


def test_entradas_invalidas_no_tienen_vecina():
    assert _vecina(ORDEN, "no_existe", 1) is None
    assert _vecina(ORDEN, "claude", 0) is None
    cat = {"plataformas": [{"id": i} for i in ORDEN], "preguntas": []}
    assert _js(f"plataformaVecina({json.dumps(cat)}, 'q1', 'claude', 1)") is None


@pytest.mark.parametrize("dx,dy,esperado", [
    (-120, 5, 1), (120, -5, -1),        # a la izquierda sigue; a la derecha vuelve
    (-59, 0, 0), (59, 0, 0),            # bajo el umbral
    (-60, 0, 1),                        # justo en el umbral
    (-120, 100, 0), (120, -90, 0),      # más vertical que horizontal: es scroll
    (-150, 100, 1),                     # diagonal todavía claramente horizontal
    (0, 200, 0),
])
def test_paso_de_deslizar(dx, dy, esperado):
    assert _js(f"pasoDeDeslizar({dx}, {dy})") == esperado


def test_la_pantalla_cablea_el_cruce_de_plataforma():
    assert re.search(r'elegir\(\{ \.\.\.sel, plataforma: v \}, \{ entra: i < 0 \? "ultima" : "primera"', JS)
    # Las flechas solo se apagan si tampoco hay plataforma vecina.
    assert "ant.disabled = actual === 0 && !hayVecina(-1)" in JS
    assert "sig.disabled = actual === rs.length - 1 && !hayVecina(1)" in JS
    # El cambio se anuncia a los lectores de pantalla.
    assert 'setAttribute("role", "status")' in JS and "RSP.nodos.anuncio.textContent" in JS


def test_el_deslizamiento_del_dedo_cruza_solo_desde_un_extremo_y_sin_mover_el_scroll():
    for evento in ("touchstart", "touchend", "touchcancel"):
        assert f'"{evento}"' in JS
    assert "Math.abs(pista.scrollLeft - t0.izq) > 2" in JS
    assert "t0.i === rs.length - 1" in JS and "t0.i === 0" in JS
    assert "conScrollLateral(e.target)" in JS
    # Pasivos: nunca bloquean el scroll vertical.
    assert JS.count("{ passive: true }") >= 3


def test_el_teclado_no_se_captura_en_controles_de_formulario():
    teclado = JS[JS.index('document.addEventListener("keydown"'):]
    assert "select, input, textarea" in teclado
