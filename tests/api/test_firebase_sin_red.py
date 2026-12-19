"""El verificador de Firebase no sale a la red por cada Bearer.

Antes, `verificar` creaba un `google_requests.Request()` por llamada, y
`verify_firebase_token` descarga los certificados ANTES de mirar el token:
cada Bearer, incluso basura, era una petición HTTP a Google. Ahora:

1. Lo que no tiene forma de ID token se rechaza sin red (`exigir_forma_de_jwt`).
2. Los certificados se guardan según su `Cache-Control`, con tope de una hora
   (`TransporteConCache`), en UN transporte por proceso (`TRANSPORTE`).

Lo mismo vale para la cookie `__Host-portada` de `GET /`: la portada verifica
con el MISMO verificador (`VerificadorConCache` lo envuelve).
"""
from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient
from google.oauth2 import id_token as google_id_token

from segunlaia.api import firebase as fb
from segunlaia.api.firebase import (
    PROVEEDOR_EXIGIDO, TokenMalFormado, TransporteConCache,
    exigir_forma_de_jwt, make_firebase_token_verifier)

PROYECTO = "mi-proyecto"


def _b64(d) -> str:
    crudo = d if isinstance(d, bytes) else json.dumps(d).encode()
    return base64.urlsafe_b64encode(crudo).rstrip(b"=").decode()


CON_FORMA = f"{_b64({'alg': 'RS256', 'kid': 'k'})}.{_b64({'a': 1})}.c2lu"


# ── 1 · Forma de JWT ─────────────────────────────────────────────────────


@pytest.mark.parametrize("basura", [
    "", "x", "Bearer", "token-de-prueba", "a.b", "a.b.c.d", "a..c",
    "a.b.c d", "a.b.c\n", "a+b.c/d.e=", "ñ.b.c",
    f"{_b64(b'no es json')}.e30.c2lu",
    f"{_b64({'alg': 'none', 'kid': 'k'})}.e30.c2lu",
    f"{_b64({'alg': 'HS256', 'kid': 'k'})}.e30.c2lu",
    f"{_b64({'alg': 'RS256'})}.e30.c2lu",
    f"{_b64([1, 2])}.e30.c2lu",
    f"{_b64({'alg': 'RS256', 'kid': 'k'})}.e30." + "a" * fb.LARGO_MAXIMO_DE_TOKEN,
    # Cabecera válida y un carácter fuera de base64url en otro segmento.
    f"{_b64({'alg': 'RS256', 'kid': 'k'})}.e30.c2l u",
    f"{_b64({'alg': 'RS256', 'kid': 'k'})}.e+30.c2lu",
    f"{_b64({'alg': 'RS256', 'kid': 'k'})}.e30.c2lu\n",
    f"{_b64({'alg': 'RS256', 'kid': 'k'})}.e30/x.c2lu",
])
def test_lo_que_no_es_un_id_token_se_rechaza_sin_red(basura, monkeypatch) -> None:
    salidas = []
    monkeypatch.setattr(fb, "TRANSPORTE",
                        lambda *a, **k: salidas.append(a) or pytest.fail("salió a la red"))
    monkeypatch.setattr(
        google_id_token, "verify_firebase_token",
        lambda *a, **k: salidas.append(a) or pytest.fail("llegó a la librería"))
    with pytest.raises(TokenMalFormado):
        make_firebase_token_verifier(PROYECTO)(basura)
    assert salidas == []


def test_el_rechazo_es_un_valueerror_y_no_repite_el_valor() -> None:
    """`make_require_user` traduce cualquier falla del verificador a 401; el
    mensaje no tiene que llevar lo recibido (puede ir a un log)."""
    with pytest.raises(ValueError) as e:
        exigir_forma_de_jwt("secreto-que-no-es-jwt")
    assert "secreto" not in str(e.value)


def test_un_token_con_forma_si_llega_a_la_libreria(monkeypatch) -> None:
    vistos = []

    def lib(token, request, audience=None, **kw):
        vistos.append((token, request, audience))
        return {"iss": f"https://securetoken.google.com/{PROYECTO}",
                "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO}}

    monkeypatch.setattr(google_id_token, "verify_firebase_token", lib)
    make_firebase_token_verifier(PROYECTO)(CON_FORMA)
    assert vistos == [(CON_FORMA, fb.TRANSPORTE, PROYECTO)], (
        "la librería tiene que recibir el transporte del proceso, no uno nuevo")


# ── 2 · Certificados en caché ────────────────────────────────────────────


class _Resp:
    def __init__(self, status=200, cache_control="public, max-age=20000"):
        self.status = status
        self.headers = {"cache-control": cache_control} if cache_control else {}
        self.data = b"{}"


class _Red:
    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kw):
        self.llamadas.append((url, method, timeout))
        return self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]


class _Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


URL = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"


def test_los_certificados_se_descargan_una_vez() -> None:
    red, reloj = _Red(_Resp()), _Reloj()
    t = TransporteConCache(red, reloj)
    for _ in range(50):
        assert t(URL, method="GET").status == 200
    assert len(red.llamadas) == 1


def test_el_tope_es_una_hora_aunque_google_diga_mas() -> None:
    red, reloj = _Red(_Resp(cache_control="public, max-age=22000")), _Reloj()
    t = TransporteConCache(red, reloj)
    t(URL)
    reloj.t += fb.SEGUNDOS_MAXIMOS_DE_CERTIFICADOS - 1
    t(URL)
    assert len(red.llamadas) == 1
    reloj.t += 2
    t(URL)
    assert len(red.llamadas) == 2


def test_se_respeta_un_max_age_menor() -> None:
    red, reloj = _Red(_Resp(cache_control="max-age=60")), _Reloj()
    t = TransporteConCache(red, reloj)
    t(URL)
    reloj.t += 61
    t(URL)
    assert len(red.llamadas) == 2


def test_una_falla_no_se_guarda() -> None:
    red = _Red(_Resp(status=503), _Resp())
    t = TransporteConCache(red, _Reloj())
    assert t(URL).status == 503
    assert t(URL).status == 200
    assert len(red.llamadas) == 2


def test_la_descarga_tiene_un_timeout_corto() -> None:
    red = _Red(_Resp())
    TransporteConCache(red, _Reloj())(URL)
    assert red.llamadas[0][2] == fb.SEGUNDOS_DE_DESCARGA <= 10


def test_el_transporte_del_proceso_es_uno_solo() -> None:
    assert isinstance(fb.TRANSPORTE, TransporteConCache)
    assert make_firebase_token_verifier.__module__ == fb.__name__


# ── 3 · La cookie de la portada ──────────────────────────────────────────


def test_la_cookie_de_la_portada_con_basura_no_sale_a_la_red(monkeypatch) -> None:
    """`GET /` con `__Host-portada` basura: «Próximamente» y ni una salida a
    la red, con el verificador REAL (el que `create_panel_app` arma sin
    `token_verifier`)."""
    from segunlaia.api.panel import portada as portada_mod
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.datos_panel import DATOS

    salidas = []
    monkeypatch.setattr(fb, "TRANSPORTE",
                        lambda *a, **k: salidas.append(a) or pytest.fail("red"))
    monkeypatch.setattr(google_id_token, "verify_firebase_token",
                        lambda *a, **k: salidas.append(a) or pytest.fail("librería"))
    app = create_panel_app(PanelStoreEstatico(DATOS), portada_publica=False)
    c = TestClient(app, base_url="https://segunlaia.mi-dominio.example")
    for i in range(20):
        c.cookies.set(portada_mod.NOMBRE_COOKIE, f"basura-{i}")
        r = c.get("/")
        assert r.status_code == 200
    assert salidas == []
