"""En los hosts con login, toda cuenta del dominio verificada entra con el
perfil `panel`, esté o no dada de alta; el sitio público no cambia.

Se prueba sobre `__main__.construir` (el cableado real: las dos aplicaciones
y el despachador por `Host`), con un resolutor de roles REAL sobre un
Firestore falso, para que «sin fila» sea de verdad sin fila y no un
resolutor que regala el rol a todo el dominio.

Lo que se exige:

* **Host con login** (`v2.…`, la vista previa, `*.run.app`, y todo host en
  un servicio sin `PORTADA_PUBLICA_HOSTS`, como la v1): una cuenta
  `@ejemplo.org` con el correo verificado entra sin fila, también si
  Firestore no contesta. No entran: el mismo correo sin verificar, un
  dominio que solo TERMINA en `ejemplo.org` (`xmi-dominio.example`), un subdominio
  (`sub.mi-dominio.example`) ni una cuenta de fuera sin el rol. La de fuera con el
  rol `panel` sigue entrando.
* **Quien ya tiene fila la conserva:** entrar por dominio no escribe nada
  ni cambia lo que el resolutor devuelve (un admin sigue siendo admin para
  el back-office, que lee la misma colección).
* **Sitio público:** una cuenta del dominio sin fila recibe lo mismo de
  siempre en las rutas con login (403), y las lecturas abiertas siguen
  siendo las del anónimo.
"""
from __future__ import annotations

import os
from contextlib import ExitStack, contextmanager
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.auth import ACCESO_RESTRINGIDO
from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel.portada import NOMBRE_COOKIE
from segunlaia.api.roles import ROL_ADMIN, ROL_CLASIFICADOR, ROL_PANEL
from tests.api.panel import test_rubro_no_publicado as RNP
from tests.api.panel import test_todos_rubros_internos as TRI
from tests.api.panel.altas_falsas import fila, resolutor_con_altas

PUBLICO = TRI.PUBLICO
INTERNO = TRI.INTERNO
EXTERNA = "analista-1@cliente.cl"
ADMIN = "admin@ejemplo.org"

TOKENS = {
    "t-artool": {"email": "pedro@ejemplo.org", "email_verified": True},
    "t-artool-mayus": {"email": "Pedro@EJEMPLo.org", "email_verified": True},
    "t-artool-sin-verificar": {"email": "pedro@ejemplo.org", "email_verified": False},
    "t-artool-sin-campo": {"email": "pedro@ejemplo.org"},
    "t-xartool": {"email": "x@xejemplo.org", "email_verified": True},
    # En dos partes: el exportador público traduce el dominio como valor
    # suelto, y un correo con subdominio lo dejaría tal cual.
    "t-subdominio": {"email": "x@sub." + "ejemplo.org", "email_verified": True},
    "t-sufijo": {"email": "x@ejemplo.org.otro.com", "email_verified": True},
    "t-admin": {"email": ADMIN, "email_verified": True},
    "t-externa": {"email": EXTERNA, "email_verified": True},
    "t-ajena": {"email": "alguien@gmail.com", "email_verified": True},
}

#: Las altas del Firestore falso: la de fuera con `panel`, y un admin del
#: dominio con `admin` y `clasificador` pero SIN `panel`.
ALTAS = {EXTERNA: fila(ROL_PANEL), ADMIN: fila(ROL_ADMIN, ROL_CLASIFICADOR)}


def _verificador(token: str) -> dict:
    if token not in TOKENS:
        raise ValueError("token inválido")
    return dict(TOKENS[token])


@contextmanager
def _panel(resolutor=None, **env):
    """`construir` con el host público `PUBLICO` (o sin él, si `env` lo
    vacía) y un resolutor real sobre `ALTAS`."""
    resolutor = resolutor if resolutor is not None else resolutor_con_altas(ALTAS)
    entorno = {"BRAND_LOGOS": str(TRI.RAIZ / "data" / "brand_logos.yaml"),
               "LOGOS_DIR": str(TRI.RAIZ / "assets" / "logos"),
               "PORTADA_PUBLICA_HOSTS": PUBLICO, **env}
    with ExitStack() as pila:
        pila.enter_context(mock.patch.dict(os.environ, entorno))
        pila.enter_context(mock.patch.object(
            entrada, "BigQueryPanelStore", TRI._store_falso(TRI.DATOS_RUBROS)))
        pila.enter_context(mock.patch("google.cloud.bigquery.Client",
                                      lambda **_k: object()))
        pila.enter_context(mock.patch.object(
            entrada.Jerarquia, "desde_yaml", classmethod(lambda cls, *_a: RNP.JER)))
        pila.enter_context(mock.patch.object(
            entrada, "resolutor_de_roles", lambda env, tv=None: resolutor))
        yield entrada.construir(token_verifier=_verificador)


def _get(panel, host, ruta, token=None):
    c = TestClient(panel, base_url=f"https://{host}")
    if token:
        c.headers.update({"Authorization": f"Bearer {token}"})
    return c.get(ruta)


# ── 1 · Host con login: el dominio verificado entra sin alta ──────────────


@pytest.mark.parametrize("token", ["t-artool", "t-artool-mayus", "t-admin"])
def test_una_cuenta_del_dominio_verificada_entra_sin_el_rol_panel(token):
    with _panel() as panel:
        assert _get(panel, INTERNO, "/auth/puerta", token).status_code == 200
        r = _get(panel, INTERNO, "/api/grilla", token)
        assert r.status_code == 200, r.text
        assert {t["category_id"] for t in r.json()["categorias"]} == TRI.TODAS


def test_entra_aunque_firestore_no_conteste():
    """La regla del dominio no depende de la colección de altas."""
    with _panel(resolutor_con_altas(ALTAS, caido=True)) as panel:
        assert _get(panel, INTERNO, "/api/grilla", "t-artool").status_code == 200
        # La de fuera, en cambio, sigue fallando cerrado.
        assert _get(panel, INTERNO, "/api/grilla", "t-externa").status_code == 403


@pytest.mark.parametrize("token", [
    "t-artool-sin-verificar", "t-artool-sin-campo", "t-xartool", "t-subdominio",
    "t-sufijo", "t-ajena"])
def test_no_entran_el_no_verificado_ni_los_dominios_parecidos(token):
    with _panel() as panel:
        for ruta in ("/auth/puerta", "/api/grilla"):
            r = _get(panel, INTERNO, ruta, token)
            assert r.status_code == 403, (ruta, r.text)


def test_el_403_no_cambia_de_texto_para_los_dominios_parecidos():
    with _panel() as panel:
        r = _get(panel, INTERNO, "/api/grilla", "t-xartool")
        assert r.json()["error"]["message"] == ACCESO_RESTRINGIDO


def test_la_de_fuera_con_el_rol_panel_sigue_entrando():
    with _panel() as panel:
        assert _get(panel, INTERNO, "/api/grilla", "t-externa").status_code == 200


def test_sin_credencial_sigue_siendo_401():
    with _panel() as panel:
        assert _get(panel, INTERNO, "/api/grilla").status_code == 401




def test_un_servicio_sin_hosts_publicos_aplica_la_regla_en_todo_host():
    """Así está desplegada la v1: sin `PORTADA_PUBLICA_HOSTS`, todo host es
    con login, incluido el nombre del sitio público."""
    with _panel(PORTADA_PUBLICA_HOSTS="") as panel:
        for host in (INTERNO, PUBLICO, "v1.segunlaia.mi-dominio.example"):
            assert _get(panel, host, "/api/grilla", "t-artool").status_code == 200
            assert _get(panel, host, "/api/grilla", "t-subdominio").status_code == 403


# ── 2 · Quien tiene fila la conserva ─────────────────────────────────────


def test_entrar_por_dominio_no_toca_los_roles_del_admin():
    r = resolutor_con_altas(ALTAS)
    antes = r.roles_de(ADMIN)
    with _panel(r) as panel:
        assert _get(panel, INTERNO, "/api/grilla", "t-admin").status_code == 200
    assert r.roles_de(ADMIN) == antes == frozenset({ROL_ADMIN, ROL_CLASIFICADOR})
    assert r.client.docs[ADMIN] == fila(ROL_ADMIN, ROL_CLASIFICADOR)


# ── 3 · El sitio público no cambia ───────────────────────────────────────


@pytest.mark.parametrize("token", ["t-artool", "t-admin"])
def test_en_el_sitio_publico_el_dominio_sin_fila_sigue_sin_abrir_las_rutas_con_login(token):
    """Mismo resultado que antes de la regla: el sitio público exige el rol
    `panel` a toda cuenta en las rutas que no son lecturas abiertas."""
    with _panel() as panel:
        r = _get(panel, PUBLICO, "/auth/puerta", token)
        assert r.status_code == 403
        assert r.json()["error"]["message"] == ACCESO_RESTRINGIDO
        assert _get(panel, PUBLICO, "/api/validacion", token).status_code == 403


def test_en_el_sitio_publico_la_lectura_abierta_es_la_del_anonimo():
    with _panel() as panel:
        anonimo = _get(panel, PUBLICO, "/api/grilla").json()
        artool = _get(panel, PUBLICO, "/api/grilla", "t-artool").json()
        assert artool == anonimo


def test_la_aplicacion_publica_por_si_sola_no_admite_el_dominio():
    """Aunque le llegue un host con login (no le llega: el despachador lo
    manda a la interna), la aplicación pública sigue con la regla de antes."""
    with _panel() as panel:
        publica = panel.publica
        assert _get(publica, INTERNO, "/auth/puerta", "t-artool").status_code == 403
        assert _get(publica, INTERNO, "/auth/puerta", "t-externa").status_code == 200
