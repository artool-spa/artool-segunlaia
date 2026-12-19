"""Lo que la página de respuestas necesita del static del panel, sin navegador.

1. El sprite de íconos es del PANEL (`/static/iconos.svg`) y sale como
   `image/svg+xml` aun en un contenedor sin `mime.types`: si saliera como
   `application/octet-stream`, `<use href>` no pintaría ningún ícono.
2. Trae los seis símbolos que `respuestas.js` nombra.
3. `index.html` carga `respuestas.js` después de `app.js`, del que usa las
   utilidades.
4. Los textos de pantalla no traen nombres internos ni voseo: la página es
   para personas ajenas al desarrollo.
"""
from __future__ import annotations

import mimetypes
import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import ESTATICOS
from tests.api.panel import datos_ficha as F

JS = (ESTATICOS / "respuestas.js").read_text(encoding="utf-8")


@pytest.fixture
def cliente(monkeypatch) -> TestClient:
    # La tabla de un contenedor slim: solo lo que trae Python.
    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes(filenames=()))
    return TestClient(F.servidor_de_ficha(True, False))


def test_el_sprite_del_panel_sale_como_svg(cliente):
    r = cliente.get("/static/iconos.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml"), r.headers["content-type"]


def test_el_sprite_trae_los_simbolos_que_la_pagina_nombra():
    svg = (ESTATICOS / "iconos.svg").read_text(encoding="utf-8")
    simbolos = set(re.findall(r'<symbol id="([\w-]+)"', svg))
    mapa = re.search(r"const ICONO_DE_PLATAFORMA = \{(.*?)\};", JS, re.S).group(1)
    nombrados = set(re.findall(r':\s*"([\w-]+)"', mapa)) | {"generico"}
    assert nombrados <= simbolos, f"símbolos que faltan en el sprite: {sorted(nombrados - simbolos)}"


def test_index_carga_la_pagina_despues_de_app_js():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert html.index('src="/static/app.js"') < html.index('src="/static/respuestas.js"')


def _textos_de_pantalla(js: str) -> list[str]:
    sin_comentarios = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    return re.findall(r'"([^"\n]*[a-záéíóúñ ]{4,}[^"\n]*)"|`([^`\n]*)`', sin_comentarios)


PROHIBIDAS = [r"\breactivo", r"\bregistro\b", r"run_index", r"\bDEC-", r"\bcorrida\b",
              r"\btenés\b", r"\bpodés\b", r"\bmirá\b", r"\belegí\b", r"\bleé\b"]


@pytest.mark.parametrize("patron", PROHIBIDAS)
def test_los_textos_de_pantalla_no_traen_jerga_ni_voseo(patron):
    textos = [a or b for a, b in _textos_de_pantalla(JS)]
    malos = [t for t in textos if re.search(patron, t, re.I)]
    assert not malos, f"{patron}: {malos}"


def test_respuestas_js_se_pide_con_la_huella_de_su_contenido() -> None:
    """Un despliegue con otro `respuestas.js` pide otra dirección: sin la
    huella, un navegador con el viejo en caché mezclaría páginas."""
    import re

    from segunlaia.api.panel import app as panel_app

    assert "respuestas.js" in panel_app.ARCHIVOS_VERSIONADOS
    huella = panel_app.version_de_estatico("respuestas.js")
    assert huella and re.fullmatch(r"[0-9a-f]{12}", huella)


def test_cada_plataforma_del_selector_tiene_su_icono_propio_y_pintable():
    """Gemini perdió el ícono: su relleno apuntaba a un degradado (`url(#g-gem)`)
    del mismo archivo, que desde un `<use>` externo no se resuelve."""
    from segunlaia.api.panel import vocabulario

    svg = (ESTATICOS / "iconos.svg").read_text(encoding="utf-8")
    mapa = dict(re.findall(r'(\w+):\s*"([\w-]+)"', re.search(
        r"const ICONO_DE_PLATAFORMA = \{(.*?)\};", JS, re.S).group(1)))
    for p in vocabulario.plataformas_en_orden():
        assert p["id"] in mapa, f"{p['id']} cae al ícono genérico"
        assert f'<symbol id="{mapa[p["id"]]}"' in svg
    for simbolo in re.findall(r"<symbol .*?</symbol>", svg, re.S):
        assert "url(#" not in simbolo, simbolo[:40]
