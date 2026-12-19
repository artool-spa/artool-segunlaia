"""El proxy de `/__/auth/*` hacia el handler de Firebase (`proxy_de_login.py`).

Sin red: el destino es un `httpx.MockTransport` que anota cada petición que
le llega. Lo que se prueba es lo que el proxy le manda al destino y lo que le
devuelve al navegador.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from segunlaia.api import proxy_de_login as pl

DESTINO = "https://mi-proyecto.firebaseapp.com"


class Destino:
    """El handler de Firebase, de mentira. Anota y responde lo que se le pida."""

    def __init__(self, respuesta=None, error=None):
        self.vistas: list[httpx.Request] = []
        self.respuesta = respuesta or httpx.Response(
            200, text="<html>handler</html>",
            headers={"content-type": "text/html; charset=utf-8",
                     "cache-control": "max-age=1800"})
        self.error = error

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.vistas.append(req)
        if self.error:
            raise self.error
        return self.respuesta


def _cliente(destino: Destino, proyecto="mi-proyecto") -> TestClient:
    app = FastAPI()
    pl.montar_proxy_de_login(app, proyecto_id=proyecto,
                             transport=httpx.MockTransport(destino))
    return TestClient(app, base_url="https://segunlaia.mi-dominio.example")


# ── Prefijo y destino fijo ─────────────────────────────────────────────────


@pytest.mark.parametrize("ruta", ["handler", "handler.js", "experiments.js",
                                  "iframe", "iframe.js", "links", "links.js"])
def test_reenvia_los_archivos_del_handler_al_destino_fijo(ruta):
    d = Destino()
    r = _cliente(d).get(f"/__/auth/{ruta}")
    assert r.status_code == 200
    assert [str(v.url) for v in d.vistas] == [f"{DESTINO}/__/auth/{ruta}"]


def test_la_query_viaja_tal_cual():
    d = Destino()
    q = "apiKey=k&appName=%5BDEFAULT%5D&authType=signInViaPopup&v=12.19.0"
    _cliente(d).get(f"/__/auth/handler?{q}")
    assert str(d.vistas[0].url) == f"{DESTINO}/__/auth/handler?{q}"


def test_el_host_de_la_peticion_no_mueve_el_destino():
    d = Destino()
    _cliente(d).get("/__/auth/handler", headers={"host": "atacante.example"})
    assert d.vistas[0].url.host == "mi-proyecto.firebaseapp.com"


@pytest.mark.parametrize("ruta", [
    "/__/auth/",
    "/__/auth/..%2F..%2Fsecreto",
    "/__/auth/%2e%2e/firebase/init.json",
    "/__/auth/handler/../../x",
    "/__/auth/.oculto",
    "/__/auth/a//b",
    "/__/auth/https:%2F%2Fevil.example%2Fx",
    "/__/auth/@evil.example",
])
def test_una_ruta_que_no_es_un_archivo_simple_no_sale(ruta):
    d = Destino()
    r = _cliente(d).get(ruta)
    assert r.status_code == 404
    assert d.vistas == []


@pytest.mark.parametrize("ruta", ["/__/firebase/init.json", "/__/otra",
                                  "/__/authx/handler", "/auth/handler"])
def test_fuera_del_prefijo_no_hay_proxy(ruta):
    d = Destino()
    assert _cliente(d).get(ruta).status_code == 404
    assert d.vistas == []


@pytest.mark.parametrize("metodo", ["PUT", "DELETE", "PATCH"])
def test_solo_get_y_post(metodo):
    d = Destino()
    assert _cliente(d).request(metodo, "/__/auth/handler").status_code == 405
    assert d.vistas == []


@pytest.mark.parametrize("malo", ["", "Mayus", "a.b", "x/y", "ab"])
def test_el_proyecto_tiene_que_ser_un_id_de_gcp(malo):
    with pytest.raises(ValueError):
        pl.destino_de(malo)


# ── Cabeceras y cuerpo ─────────────────────────────────────────────────────


def test_de_ida_viajan_solo_las_cabeceras_de_la_lista():
    d = Destino()
    _cliente(d).get("/__/auth/handler", headers={
        "accept": "text/html", "accept-language": "es-CL",
        "user-agent": "Navegador/1", "if-none-match": '"abc"',
        "cookie": "sesion=secreta", "authorization": "Bearer t",
        "x-forwarded-for": "1.2.3.4"})
    h = d.vistas[0].headers
    assert h["accept"] == "text/html"
    assert h["accept-language"] == "es-CL"
    assert h["user-agent"] == "Navegador/1"
    assert h["if-none-match"] == '"abc"'
    for nunca in ("cookie", "authorization", "x-forwarded-for"):
        assert nunca not in h, nunca
    assert h["host"] == "mi-proyecto.firebaseapp.com"


def test_el_post_lleva_su_cuerpo_y_su_tipo():
    d = Destino()
    r = _cliente(d).post("/__/auth/handler", content=b"code=abc&state=xyz",
                         headers={"content-type":
                                  "application/x-www-form-urlencoded"})
    assert r.status_code == 200
    v = d.vistas[0]
    assert v.method == "POST" and v.content == b"code=abc&state=xyz"
    assert v.headers["content-type"] == "application/x-www-form-urlencoded"


def test_un_cuerpo_demasiado_grande_no_sale():
    d = Destino()
    grande = b"a" * (pl.CUERPO_MAXIMO + 1)
    assert _cliente(d).post("/__/auth/handler", content=grande).status_code == 413
    assert d.vistas == []


def test_un_content_length_grande_se_rechaza_sin_leer_el_cuerpo():
    """El tope se aplica ANTES de leer: un `Content-Length` enorme no tiene
    que ocupar memoria del worker. Se llama a la app ASGI a mano para ver si
    alguien pidió el cuerpo."""
    import asyncio

    d = Destino()
    app = _cliente(d).app
    leido, enviado = [], []

    async def recibir():
        leido.append(True)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def enviar(msg):
        enviado.append(msg)

    alcance = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "https", "path": "/__/auth/handler",
        "raw_path": b"/__/auth/handler", "query_string": b"",
        "root_path": "", "server": ("segunlaia.mi-dominio.example", 443),
        "client": ("1.2.3.4", 1),
        "headers": [(b"host", b"segunlaia.mi-dominio.example"),
                    (b"content-length", str(pl.CUERPO_MAXIMO + 1).encode())],
    }
    asyncio.run(app(alcance, recibir, enviar))
    assert enviado[0]["status"] == 413
    assert leido == [] and d.vistas == []


@pytest.mark.parametrize("largo", ["abc", "-1"])
def test_un_content_length_que_no_es_un_numero_se_rechaza(largo):
    d = Destino()
    r = _cliente(d).post("/__/auth/handler", content=b"a",
                         headers={"content-length": largo})
    assert r.status_code in (400, 413)
    assert d.vistas == []


def test_un_cuerpo_justo_en_el_tope_si_sale():
    d = Destino()
    justo = b"a" * pl.CUERPO_MAXIMO
    assert _cliente(d).post("/__/auth/handler", content=justo).status_code == 200
    assert d.vistas[0].content == justo


def test_de_vuelta_el_estado_y_las_cabeceras_de_la_lista():
    d = Destino(httpx.Response(304, headers={
        "etag": '"abc"', "cache-control": "max-age=1800",
        "set-cookie": "rastreo=1", "x-served-by": "cache-scl",
        "content-security-policy": "default-src 'self'"}))
    r = _cliente(d).get("/__/auth/handler")
    assert r.status_code == 304
    assert r.headers["etag"] == '"abc"'
    assert r.headers["cache-control"] == "max-age=1800"
    assert r.headers["content-security-policy"] == "default-src 'self'"
    assert "set-cookie" not in r.headers
    assert "x-served-by" not in r.headers


@pytest.mark.parametrize("estado", [200, 404, 500])
def test_el_estado_del_destino_llega_igual(estado):
    d = Destino(httpx.Response(estado, text="x"))
    assert _cliente(d).get("/__/auth/handler").status_code == estado


def test_un_cuerpo_comprimido_llega_descomprimido_y_sin_content_encoding():
    import gzip
    d = Destino(httpx.Response(
        200, content=gzip.compress(b"<html>h</html>"),
        headers={"content-encoding": "gzip", "content-type": "text/html"}))
    r = _cliente(d).get("/__/auth/handler", headers={"accept-encoding": "identity"})
    assert r.content == b"<html>h</html>"
    assert "content-encoding" not in r.headers


# ── Redirecciones ──────────────────────────────────────────────────────────


def test_no_sigue_redirecciones():
    d = Destino(httpx.Response(302, headers={"location": "/__/auth/handler"}))
    r = _cliente(d).get("/__/auth/viejo", follow_redirects=False)
    assert len(d.vistas) == 1
    assert r.status_code == 302
    assert r.headers["location"] == "/__/auth/handler"


def test_una_redireccion_al_destino_se_vuelve_relativa():
    d = Destino(httpx.Response(301, headers={
        "location": f"{DESTINO}/__/auth/handler?x=1"}))
    r = _cliente(d).get("/__/auth/handler2", follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"] == "/__/auth/handler?x=1"


@pytest.mark.parametrize("ajena", [
    "https://evil.example/x",
    "http://mi-proyecto.firebaseapp.com/__/auth/handler",
    "//evil.example/x",
    "https://mi-proyecto.firebaseapp.com.evil.example/x",
    "/\\evil.example/x",
    "handler",
])
def test_una_redireccion_a_otro_host_se_corta(ajena):
    d = Destino(httpx.Response(302, headers={"location": ajena}))
    r = _cliente(d).get("/__/auth/handler", follow_redirects=False)
    assert r.status_code == 502
    assert "location" not in r.headers


# ── Timeouts y fallas ──────────────────────────────────────────────────────


def test_hay_timeout_y_es_corto():
    assert pl.TIMEOUT.connect is not None and pl.TIMEOUT.connect <= 5
    assert pl.TIMEOUT.read is not None and pl.TIMEOUT.read <= 10


def test_el_cliente_usa_el_timeout_y_no_sigue_redirecciones(monkeypatch):
    vistos = {}
    original = httpx.AsyncClient.__init__

    def espia(self, *a, **kw):
        vistos.update(kw)
        original(self, *a, **kw)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", espia)
    _cliente(Destino()).get("/__/auth/handler")
    assert vistos["timeout"] is pl.TIMEOUT
    assert vistos["follow_redirects"] is False
    assert vistos["trust_env"] is False


def test_un_destino_lento_es_504():
    d = Destino(error=httpx.ReadTimeout("lento"))
    r = _cliente(d).get("/__/auth/handler")
    assert r.status_code == 504
    assert "segunlaia" not in r.text.lower()


def test_un_destino_caido_es_502():
    d = Destino(error=httpx.ConnectError("caído"))
    r = _cliente(d).get("/__/auth/handler")
    assert r.status_code == 502
    assert "segunlaia" not in r.text.lower()
