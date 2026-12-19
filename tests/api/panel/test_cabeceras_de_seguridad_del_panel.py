"""Las cabeceras de seguridad del panel, y la excepción del proxy de login.

Toda respuesta del panel lleva `CABECERAS_DE_SEGURIDAD`, salvo `/__/auth/*`:
ese proxy reenvía las del handler de Firebase, que se abre como iframe
oculto desde este mismo origen para el login por popup. Con nuestro
`frame-ancestors 'none'` o `X-Frame-Options: DENY` encima, el login se
rompería sin que ningún test de la API lo notara.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import CABECERAS_DE_SEGURIDAD, create_panel_app
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, _verificador_falso

#: Lo que el handler de Firebase manda de verdad, en las cabeceras que el
#: proxy reenvía (`CABECERAS_DE_VUELTA`). La CSP es la suya: permite
#: encuadrarlo desde el origen del panel.
CABECERAS_DE_FIREBASE = {
    "content-type": "text/html; charset=utf-8",
    "cache-control": "public, max-age=1800",
    "content-security-policy": "frame-ancestors 'self'",
    "x-content-type-options": "nosniff",
}


def _cliente(destino=None) -> TestClient:
    def responder(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>handler</html>",
                              headers=CABECERAS_DE_FIREBASE)

    app = create_panel_app(
        PanelStoreEstatico(DATOS), token_verifier=_verificador_falso,
        transporte_de_login=httpx.MockTransport(destino or responder))
    return TestClient(app, base_url="https://segunlaia.mi-dominio.example")


def test_las_cabeceras_son_las_pedidas() -> None:
    """La lista exacta: un cambio acá se discute, no se cuela."""
    assert CABECERAS_DE_SEGURIDAD == {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Strict-Transport-Security": "max-age=31536000",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": (
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'self'"),
    }


def test_la_csp_no_restringe_los_scripts() -> None:
    """El panel tiene scripts en línea, Firebase desde gstatic y GA4 desde
    googletagmanager: una `script-src` (o una `default-src`, que la
    reemplaza) los bloquearía."""
    csp = CABECERAS_DE_SEGURIDAD["Content-Security-Policy"]
    assert "script-src" not in csp and "default-src" not in csp
    assert "connect-src" not in csp and "img-src" not in csp


@pytest.mark.parametrize("ruta, autenticada", [
    ("/", False), ("/acceso", False), ("/panel", False), ("/health", False),
    ("/auth/config", False), ("/static/app.js", False),
    ("/api/grilla", True), ("/api/grilla", False),
    ("/api/marca/no-existe", True), ("/ruta-que-no-existe", False),
])
def test_toda_respuesta_del_panel_lleva_las_cabeceras(ruta, autenticada) -> None:
    c = _cliente()
    if autenticada:
        c.headers.update({"Authorization": "Bearer token-de-prueba"})
    r = c.get(ruta, headers={"accept": "text/html"})
    faltan = {k: v for k, v in CABECERAS_DE_SEGURIDAD.items()
              if r.headers.get(k) != v}
    assert not faltan, (ruta, r.status_code, faltan)


@pytest.mark.parametrize("ruta", ["/__/auth/handler", "/__/auth/iframe",
                                  "/__/auth/iframe.js"])
def test_el_proxy_de_login_lleva_las_cabeceras_de_firebase_y_no_las_nuestras(
        ruta) -> None:
    """El login por popup abre `/__/auth/iframe` como iframe oculto desde el
    panel. Si llevara `frame-ancestors 'none'` o `X-Frame-Options: DENY`,
    el navegador no lo cargaría y el popup no devolvería la credencial."""
    r = _cliente().get(ruta + "?apiKey=k")
    assert r.status_code == 200 and r.text == "<html>handler</html>"
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert "x-frame-options" not in r.headers
    assert "strict-transport-security" not in r.headers
    assert "referrer-policy" not in r.headers
    # La que Firebase sí manda llega igual (y una sola vez).
    assert r.headers.get_list("x-content-type-options") == ["nosniff"]
    assert r.headers.get_list("content-security-policy") == [
        "frame-ancestors 'self'"]


def test_un_handler_sin_csp_no_recibe_la_nuestra() -> None:
    def sin_cabeceras(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="ok", headers={"content-type": "text/html"})

    r = _cliente(sin_cabeceras).get("/__/auth/iframe")
    assert r.status_code == 200
    for k in CABECERAS_DE_SEGURIDAD:
        assert k.lower() not in r.headers, k


def test_una_ruta_parecida_al_proxy_si_lleva_las_cabeceras() -> None:
    """La excepción es el prefijo exacto `/__/auth/`, no cualquier cosa que
    empiece parecido."""
    r = _cliente().get("/__/authx", headers={"accept": "text/html"})
    assert r.headers.get("x-frame-options") == "DENY", r.status_code


def test_una_cabecera_que_la_ruta_ya_puso_no_se_pisa() -> None:
    """Si una ruta necesita otra política (p. ej. dejarse encuadrar por su
    propio origen), la suya manda; el middleware completa, no reemplaza."""
    from fastapi import Response

    c = _cliente()
    c.app.add_api_route(
        "/prueba-propia",
        lambda: Response("ok", headers={"X-Frame-Options": "SAMEORIGIN"}))
    r = c.get("/prueba-propia")
    assert r.headers.get_list("x-frame-options") == ["SAMEORIGIN"]
    assert r.headers["x-content-type-options"] == "nosniff"
