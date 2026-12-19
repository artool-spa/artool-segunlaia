"""Las citas de la ficha PINTADAS: sin markdown ni escapes a la vista.

Abre en Chrome la ficha de ejemplo servida por la app real, con las citas
cambiadas por fragmentos reales de las IA (los de las capturas del equipo) y uno de
inyección, y mira dos lugares de la pantalla:

* las tarjetas por IA de «Cómo describen a la marca» (el carrusel);
* el detalle de un punto de «Atributos y defectos».

Lo que se asevera es lo que ve el lector: el texto sin `**`, sin `\\(` y sin
las marcas `[Highlight start]` de Google; las negritas y cursivas como
`strong`/`em` reales; la cursiva dentro de la cita (que ya va en cursiva) en
estilo normal; y que nada del texto de la IA se vuelva HTML.

Sin `node` o Chrome se salta diciendo por qué; `PANEL_CITAS_FORMATO=exigir`
lo vuelve fallo. `PANEL_CITAS_FORMATO_CAPTURAS=<dir>` guarda las capturas
(`PANEL_CITAS_FORMATO_SUFIJO` se agrega al nombre del archivo).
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
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "citas_formato_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_CITAS_FORMATO") == "exigir"
CAPTURAS = os.environ.get("PANEL_CITAS_FORMATO_CAPTURAS")
SUFIJO = os.environ.get("PANEL_CITAS_FORMATO_SUFIJO", "")

#: La primera oración de cada IA, tal como llegó en las capturas del equipo.
PRIMERA_ORACION = {
    "google_ai_mode": ("Aerovías DAP \\(Desarrollo Aéreo Patagónico\\) \\[Highlight start\\] es una "
                       "emblemática aerolínea privada chilena \\[Highlight end\\] , fundada en 1980…"),
    "chatgpt": "**Lipigas es una empresa chilena de energía…**",
    "gemini": "**Lipigas** (formalmente parte de *Empresas Lipiandes S.A.*) es…",
    # Inyección: el texto de una IA es dato no confiable.
    "claude": '**<img src=x onerror="window.__xss=1">Banco** de \\_Chile\\_ y [su sitio](https://bancochile.cl)',
    # Cortado a la mitad de un marcador, con encabezado.
    "perplexity": "## **Lipigas es la distribuidora de gas…",
}
CITA_DE_ATRIBUTO = "La principal fortaleza de Lipigas en Chile es **su red de distribución nacional**."


def _datos_con_citas_reales() -> dict:
    d = F.datos()
    _resp, items = d["extraccion"][F.BID]
    for it in items:
        if it["seccion"] == "descripcion" and it["campo"] == "primera_oracion" and it["registro"] == "base":
            it["cita"] = it["valor"] = PRIMERA_ORACION[it["platform"]]
        elif it["seccion"] == "atributo":
            it["cita"] = it["valor"] = CITA_DE_ATRIBUTO
    return d


def _app():
    return create_panel_app(
        PanelStoreEstatico(_datos_con_citas_reales()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas(()),
        servir_front=True, jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad()),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion()))


def _falta(que: str):
    msg = f"No se pudieron MIRAR las citas: falta {que}. PANEL_CITAS_FORMATO=exigir lo convierte en fallo."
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
        args = ["node", str(ARNES), url, _chrome(), F.BID]
        if CAPTURAS:
            Path(CAPTURAS).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", CAPTURAS, SUFIJO]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar las citas:\n{proc.stderr[-3000:]}")
    v = json.loads(proc.stdout)
    assert v["listo"], "la ficha no llegó a pintar sus citas"
    return v


def _tarjeta(visto, ia: str) -> dict:
    t = next((t for t in visto["describen"] if t["ia"] == ia), None)
    assert t is not None, f"no hay tarjeta de {ia}: {[t['ia'] for t in visto['describen']]}"
    return t


def test_la_pagina_no_lanza_errores(visto) -> None:
    assert visto["errores"] == []


def test_ninguna_tarjeta_muestra_markdown_ni_escapes(visto) -> None:
    assert len(visto["describen"]) == 5, visto["describen"]
    for t in visto["describen"]:
        for crudo in ("**", "\\", "Highlight", "##", "](", "*Empresas"):
            assert crudo not in t["texto"], (
                f"la tarjeta de {t['ia']} muestra «{crudo}» crudo al lector: {t['texto']!r}")


def test_ai_mode_sin_marcas_de_destacado_ni_barras(visto) -> None:
    t = _tarjeta(visto, "Google AI Mode")
    assert t["texto"] == ("Aerovías DAP (Desarrollo Aéreo Patagónico) es una emblemática aerolínea "
                          "privada chilena, fundada en 1980…"), t["texto"]


def test_cita_envuelta_entera_en_negrita_va_sin_negrita(visto) -> None:
    t = _tarjeta(visto, "ChatGPT")
    assert t["texto"] == "Lipigas es una empresa chilena de energía…", t["texto"]
    assert t["negritas"] == [], "una cita entera en negrita no se marca: se ve igual que las demás"


def test_negrita_y_cursiva_internas_son_reales(visto) -> None:
    t = _tarjeta(visto, "Gemini")
    assert t["texto"] == "Lipigas (formalmente parte de Empresas Lipiandes S.A.) es…", t["texto"]
    assert t["negritas"] == ["Lipigas"], t
    assert t["cursivas"] == ["Empresas Lipiandes S.A."], t


def test_la_cursiva_dentro_de_la_cita_se_ve_recta(visto) -> None:
    """La cita va en cursiva: la cursiva del modelo se distingue yendo recta."""
    t = _tarjeta(visto, "Gemini")
    assert t["estiloCita"]["estilo"] == "italic", t["estiloCita"]
    assert [e["estilo"] for e in t["estiloCursiva"]] == ["normal"], t["estiloCursiva"]
    assert all(int(e["peso"]) >= 600 for e in t["estiloNegrita"]), t["estiloNegrita"]


def test_marcador_sin_cerrar_y_encabezado_no_dejan_rastro(visto) -> None:
    t = _tarjeta(visto, "Perplexity")
    assert t["texto"] == "Lipigas es la distribuidora de gas…", t["texto"]
    assert t["negritas"] == [], t


def test_inyeccion_queda_como_texto(visto) -> None:
    t = _tarjeta(visto, "Claude")
    assert t["texto"] == '<img src=x onerror="window.__xss=1">Banco de _Chile_ y su sitio', t["texto"]
    assert t["negritas"] == ['<img src=x onerror="window.__xss=1">Banco'], t
    assert set(t["elementos"]) <= {"strong", "em"}, t["elementos"]
    assert visto["seguridad"] == {"imagenesEnCitas": 0, "ejecutado": False}, visto["seguridad"]


def test_detalle_de_atributo_con_negrita_real(visto) -> None:
    a = visto["atributo"]
    assert a is not None, "elegir un punto no mostró su cita"
    assert a["texto"] == "La principal fortaleza de Lipigas en Chile es su red de distribución nacional.", a["texto"]
    assert a["negritas"] == ["su red de distribución nacional"], a
