"""Favicon e imagen para compartir (Open Graph) de la portada y el panel.

Se mide sobre la respuesta HTTP con el directorio REAL del landing y los
estáticos reales: es lo que ve el navegador y lo que lee quien arma la
vista previa de un enlace (WhatsApp, LinkedIn, X).

Decisión del equipo: todo el sitio (`/`, «Próximamente» y `/panel`) comparte
`og-panel.png` («Esto dice la IA sobre las marcas chilenas»). El favicon va
en todas las páginas.
"""
from __future__ import annotations

import re
import struct

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import app as app_mod
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.identidad import HUECO_ORIGEN
from segunlaia.api.panel.logos import CatalogoLogos
from tests.api.panel.datos_panel import _verificador_falso, store  # noqa: F401

HTML = {"accept": "text/html"}

#: (rel, href, type) de cada ícono que toda página declara.
ICONOS = (
    ("icon", "/static/favicon.svg", "image/svg+xml"),
    ("icon", "/static/favicon-32.png", "image/png"),
    ("icon", "/static/icono-512.png", "image/png"),
    ("apple-touch-icon", "/static/apple-touch-icon.png", "image/png"),
)

OG_PANEL = "og-panel.png"


def _app(store, publica: bool):
    return create_panel_app(store, logos=CatalogoLogos(),
                            token_verifier=_verificador_falso,
                            portada_publica=publica)


@pytest.fixture
def pub(store):
    return TestClient(_app(store, True))


@pytest.fixture
def protegida(store):
    return TestClient(_app(store, False))


def _links(html: str) -> list[tuple[str, str]]:
    return [(m.group("rel"), m.group("href")) for m in re.finditer(
        r'<link rel="(?P<rel>[^"]+)" href="(?P<href>[^"]+)"', html)]


def _meta(html: str, clave: str) -> str | None:
    m = re.search(
        rf'<meta (?:property|name)="{re.escape(clave)}" content="([^"]*)"', html)
    return m.group(1) if m else None


def _paginas(pub, protegida) -> dict[str, str]:
    return {
        "panel": pub.get("/panel").text,
    }


def test_toda_pagina_declara_el_favicon(pub, protegida):
    for nombre, html in _paginas(pub, protegida).items():
        links = _links(html)
        for rel, href, _tipo in ICONOS:
            assert (rel, href) in links, (nombre, rel, href)


def test_ninguna_pagina_deja_el_hueco_del_origen(pub, protegida):
    for nombre, html in _paginas(pub, protegida).items():
        assert HUECO_ORIGEN not in html, nombre




#: La portada declara su `og:url` como su `canonical` (los escribe el frente
#: del landing y `test_landing_estatico.py` los fija): no se compara aquí.
@pytest.mark.parametrize("pagina,imagen,url", [
    ("panel", OG_PANEL, "/panel"),
])
def test_cada_pagina_comparte_su_imagen(pub, protegida, pagina, imagen, url,
                                        monkeypatch):
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS",
                       "sitio.ejemplo.cl,previa.sitio.ejemplo.cl")
    html = _paginas(pub, protegida)[pagina]
    assert _meta(html, "og:image") == f"https://sitio.ejemplo.cl/static/{imagen}"
    if url is not None:
        assert _meta(html, "og:url") == f"https://sitio.ejemplo.cl{url}"
    assert _meta(html, "og:image:width") == "1200"
    assert _meta(html, "og:image:height") == "630"
    assert _meta(html, "og:type") == "website"
    assert _meta(html, "twitter:card") == "summary_large_image"
    assert _meta(html, "og:title") and _meta(html, "og:description")
    assert "og-portada" not in html


def test_el_panel_se_comparte_con_su_titulo(pub):
    html = pub.get("/panel").text
    assert _meta(html, "og:title") == "Esto dice la IA sobre las marcas chilenas"
    assert "{{" not in html


def test_el_origen_lo_elige_el_host_entre_los_dominios_declarados(
        pub, monkeypatch):
    """El `Host` solo elige entre los dominios del servicio: la vista previa
    se comparte con la suya y un host ajeno (la URL de Cloud Run, uno
    inventado) cae en el primero, el de producción."""
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS",
                       "sitio.ejemplo.cl,previa.sitio.ejemplo.cl")
    previa = pub.get("/panel", headers={"host": "previa.sitio.ejemplo.cl"}).text
    assert _meta(previa, "og:image") == (
        f"https://previa.sitio.ejemplo.cl/static/{OG_PANEL}")
    ajeno = pub.get("/panel", headers={"host": "malo.ejemplo.com"}).text
    assert _meta(ajeno, "og:image") == f"https://sitio.ejemplo.cl/static/{OG_PANEL}"


@pytest.mark.parametrize("host,esperado", [
    ("panel.ejemplo.run.app", "https://panel.ejemplo.run.app"),
    ("panel.ejemplo.run.app:8080", "https://panel.ejemplo.run.app"),
    ("localhost:8000", "http://localhost:8000"),
    ("127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("mal host/x", ""),
    ("a.b.c\"><script>", ""),
])
def test_sin_dominios_declarados_el_origen_es_https_del_host(
        pub, monkeypatch, host, esperado):
    """Cloud Run entrega la petición por http: el esquema público no sale de
    ella. Solo el modo local queda en http."""
    monkeypatch.delenv("FIREBASE_AUTH_DOMINIOS", raising=False)
    html = pub.get("/panel", headers={"host": host}).text
    assert _meta(html, "og:image") == f"{esperado}/static/{OG_PANEL}"


def test_con_dominios_declarados_el_origen_es_https_aunque_llegue_por_http(
        pub, monkeypatch):
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS", "sitio.ejemplo.cl")
    html = pub.get("/panel", headers={"host": "panel.ejemplo.run.app:8080"}).text
    assert _meta(html, "og:image") == f"https://sitio.ejemplo.cl/static/{OG_PANEL}"


@pytest.mark.parametrize("archivo,tipo", [
    *[(href.rsplit("/", 1)[1], tipo) for _rel, href, tipo in ICONOS],
    (OG_PANEL, "image/png"),
])
@pytest.mark.parametrize("publica", [True, False])
def test_los_archivos_se_sirven_sin_sesion_con_su_tipo(store, archivo, tipo,
                                                       publica):
    """Sin sesión y con la portada protegida también: quien arma la vista
    previa de un enlace no tiene cookie."""
    r = TestClient(_app(store, publica)).get(f"/static/{archivo}")
    assert r.status_code == 200, archivo
    assert r.headers["content-type"].split(";")[0] == tipo, archivo
    assert r.content == (app_mod.ESTATICOS / archivo).read_bytes()


@pytest.mark.parametrize("archivo", [OG_PANEL])
def test_las_imagenes_para_compartir_miden_1200_por_630(archivo):
    datos = (app_mod.ESTATICOS / archivo).read_bytes()
    assert datos[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", datos[16:24]) == (1200, 630)
