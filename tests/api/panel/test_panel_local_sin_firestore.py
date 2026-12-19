"""Modo local en un proyecto sin base de Firestore.

Un proyecto propio recién creado tiene BigQuery pero no Firestore: el cliente
se crea con las credenciales locales y la lectura falla. Con
`PANEL_PRODUCTO_DEV_NO_AUTH=1` y fuera de un runtime administrado, las
fuentes y la zona cualitativa se sirven (200) con los sitios oficiales y las
decisiones de moderación vacíos. En un runtime administrado, o sin la
bandera, la misma lectura fallida sigue fallando cerrado (500)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import __main__ as M
from segunlaia.api.panel import decisiones_cualitativa as D
from segunlaia.api.panel import origenes as O
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel import test_cualitativa_ruta as R
from tests.api.panel import test_origenes as TO
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_panel import _verificador_falso

LOCAL = {"PANEL_PRODUCTO_DEV_NO_AUTH": "1"}
DESPLEGADO = {"PANEL_PRODUCTO_DEV_NO_AUTH": "1", "K_SERVICE": "panel"}


class FirestoreSinBase:
    """Cliente que se crea bien y falla al leer: la base no existe."""

    def collection(self, _nombre):
        return self

    def document(self, _id):
        return self

    def stream(self):
        raise RuntimeError("404 The database (default) does not exist")

    def get(self):
        raise RuntimeError("404 The database (default) does not exist")


# ── el criterio ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("env, esperado", [
    (LOCAL, True),
    (DESPLEGADO, False),
    ({"PANEL_PRODUCTO_DEV_NO_AUTH": "1", "CLOUD_RUN_JOB": "j"}, False),
    ({}, False),
    ({"PANEL_PRODUCTO_DEV_NO_AUTH": "0"}, False),
])
def test_solo_el_modo_local_fuera_de_un_runtime_administrado_tolera(env, esperado):
    assert M.lectura_local_tolerante(env) is esperado


# ── los sitios oficiales (C16) ───────────────────────────────────────────

def test_local_la_lectura_fallida_de_oficiales_da_una_copia_vacia():
    assert M._oficiales_del_entorno(LOCAL, cliente=FirestoreSinBase()).documentos() == []


@pytest.mark.parametrize("env", [DESPLEGADO, {}], ids=["runtime-administrado", "sin-bandera"])
def test_fuera_del_modo_local_la_lectura_fallida_de_oficiales_sigue_fallando(env):
    copia = M._oficiales_del_entorno(env, cliente=FirestoreSinBase())
    with pytest.raises(O.LecturaDeOficialesFallida):
        copia.documentos()


def test_local_sin_cliente_de_firestore_la_copia_de_oficiales_queda_vacia(monkeypatch):
    def sin_credenciales(_env):
        raise RuntimeError("sin credenciales")
    monkeypatch.setattr(M._entorno, "firestore_de_datos", sin_credenciales)
    assert M._oficiales_del_entorno(LOCAL).documentos() == []
    assert M._oficiales_del_entorno(DESPLEGADO) is None
    assert M._oficiales_del_entorno({}) is None


# ── las decisiones de moderación (C23) ───────────────────────────────────

def test_local_la_lectura_fallida_de_decisiones_cuenta_como_sin_decisiones():
    dec = M.decisiones_del_entorno(FirestoreSinBase(), local=True, env=LOCAL)
    assert dec.de(R.RUN, R.V, "a") == {}


@pytest.mark.parametrize("local, env", [(True, DESPLEGADO), (False, LOCAL), (False, {})],
                         ids=["runtime-administrado", "app-no-local", "sin-bandera"])
def test_fuera_del_modo_local_la_lectura_fallida_de_decisiones_sigue_fallando(local, env):
    dec = M.decisiones_del_entorno(FirestoreSinBase(), local=local, env=env)
    with pytest.raises(D.LecturaDeDecisionesFallida):
        dec.de(R.RUN, R.V, "a")


# ── por HTTP ─────────────────────────────────────────────────────────────

def _cliente(**kw):
    store = PanelStoreEstatico({**G.datos(), **R._datos(), "citas": {"a": TO.CITAS_A}})
    app = create_panel_app(store, logos=CatalogoLogos(), token_verifier=_verificador_falso,
                           jerarquia=G.jerarquia(), resolutor=resolutor_del_equipo_y_altas(()),
                           **kw)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _rutas(env):
    c = _cliente(oficiales=M._oficiales_del_entorno(env, cliente=FirestoreSinBase()),
                 decisiones_cualitativa=M.decisiones_del_entorno(
                     FirestoreSinBase(), local=True, env=env))
    return (c.get("/api/marca/a/fuentes").status_code,
            c.get("/api/marca/a/cualitativa").status_code)


def test_local_sin_firestore_fuentes_y_cualitativa_responden_200():
    assert _rutas(LOCAL) == (200, 200)


def test_en_runtime_administrado_sin_firestore_fuentes_y_cualitativa_fallan_cerrado():
    assert _rutas(DESPLEGADO) == (500, 500)
