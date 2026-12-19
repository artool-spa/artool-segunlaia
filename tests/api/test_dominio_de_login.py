"""El `authDomain` que ve la persona en el popup de Google.

Se elige del `Host` de la petición, pero SOLO entre los hosts de
`FIREBASE_AUTH_DOMINIOS`: el valor devuelto siempre es un elemento de la
lista, nunca el `Host` copiado. Un `Host` inventado cae al primero.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from segunlaia.api.firebase import auth_domain, dominios_de_login, web_config

RAIZ = Path(__file__).resolve().parents[2]
PANEL = ("segunlaia.mi-dominio.example", "previa.segunlaia.mi-dominio.example")
BACKOFFICE = ("backoffice.segunlaia.mi-dominio.example",
              "previa.backoffice.segunlaia.mi-dominio.example")


def _env_del_yaml(nombre: str) -> dict:
    doc = yaml.safe_load((RAIZ / nombre).read_text())
    cont = doc["spec"]["template"]["spec"]["containers"][0]
    return {e["name"]: e.get("value") for e in cont.get("env", [])}


@pytest.mark.parametrize("archivo,esperado", [
    ("despliegue/service.panel.yaml", PANEL),
])
def test_cada_servicio_declara_su_dominio_y_el_de_su_vista_previa(archivo, esperado):
    assert dominios_de_login(_env_del_yaml(archivo)) == esperado


@pytest.mark.parametrize("host,esperado", [
    ("segunlaia.mi-dominio.example", "segunlaia.mi-dominio.example"),
    ("previa.segunlaia.mi-dominio.example", "previa.segunlaia.mi-dominio.example"),
    # Con el SEGUNDO host: el primero es también el de reserva, y un
    # error que cayera a él daría la respuesta correcta por casualidad.
    ("PREVIA.Segunlaia.mi-dominio.example", "previa.segunlaia.mi-dominio.example"),
    ("previa.segunlaia.mi-dominio.example:443", "previa.segunlaia.mi-dominio.example"),
    ("evil.example", "segunlaia.mi-dominio.example"),
    ("previa.segunlaia.mi-dominio.example.evil.example", "segunlaia.mi-dominio.example"),
    ("evil.previa.segunlaia.mi-dominio.example", "segunlaia.mi-dominio.example"),
    ("x-previa.segunlaia.mi-dominio.example", "segunlaia.mi-dominio.example"),
    ("x-segunlaia.mi-dominio.example", "segunlaia.mi-dominio.example"),
    ("segunlaia.mi-dominio.example.evil.com", "segunlaia.mi-dominio.example"),
    ("previa.segunlaia.mi-dominio.example:8080:1", "segunlaia.mi-dominio.example"),
    ("mi-proyecto.firebaseapp.com", "segunlaia.mi-dominio.example"),
    ("", "segunlaia.mi-dominio.example"),
    (None, "segunlaia.mi-dominio.example"),
])
def test_el_host_elige_solo_dentro_de_la_lista(host, esperado):
    assert auth_domain(host, PANEL, "mi-proyecto") == esperado


def test_el_valor_devuelto_es_el_de_la_lista_y_no_el_host():
    """`is` y no `==`: el string viene de la lista."""
    lista = ("segunlaia.mi-dominio.example",)
    host = "".join(["segunlaia", ".mi-dominio.example"])
    assert auth_domain(host, lista, "p") is lista[0]


def test_sin_lista_queda_el_firebaseapp_del_proyecto():
    assert auth_domain("segunlaia.mi-dominio.example", (), "otro-proyecto") == (
        "otro-proyecto.firebaseapp.com")
    assert web_config({}, host="x.y")["authDomain"] == (
        "mi-proyecto.firebaseapp.com")


@pytest.mark.parametrize("crudo", [
    "segunlaia.mi-dominio.example,https://otro.cl",
    "segunlaia.mi-dominio.example, con espacio.cl",
    "segunlaia.mi-dominio.example:8080",
    "localhost",
])
def test_una_lista_mal_escrita_no_se_recorta_en_silencio(crudo):
    with pytest.raises(ValueError):
        dominios_de_login({"FIREBASE_AUTH_DOMINIOS": crudo})


def test_la_lista_ignora_vacios_y_normaliza():
    env = {"FIREBASE_AUTH_DOMINIOS": " Segunlaia.mi-dominio.example ,, previa.segunlaia.mi-dominio.example,"}
    assert dominios_de_login(env) == PANEL


# ── El panel, de punta a punta (el back-office: tests/api/backoffice/) ─────────────────────────────────────────


def _panel(**kw):
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.store import PanelStoreEstatico
    return create_panel_app(PanelStoreEstatico({}), **kw)


@pytest.mark.parametrize("fabrica,dominios", [(_panel, PANEL)])
def test_auth_config_entrega_el_host_permitido(monkeypatch, fabrica, dominios):
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS", ",".join(dominios))
    app = fabrica()
    for host in dominios:
        c = TestClient(app, base_url=f"https://{host}")
        assert c.get("/auth/config").json()["firebase"]["authDomain"] == host
    ajeno = TestClient(app, base_url="https://atacante.example")
    cfg = ajeno.get("/auth/config").json()["firebase"]
    assert cfg["authDomain"] == dominios[0]
    falso = TestClient(app).get("/auth/config",
                                headers={"host": "atacante.example"})
    assert falso.json()["firebase"]["authDomain"] == dominios[0]
    assert "atacante" not in falso.text


@pytest.mark.parametrize("fabrica", [_panel])
def test_auth_config_no_trae_campos_de_mas(monkeypatch, fabrica):
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS", "segunlaia.mi-dominio.example")
    cfg = TestClient(fabrica()).get("/auth/config").json()["firebase"]
    assert set(cfg) == {"apiKey", "authDomain", "projectId",
                        "messagingSenderId", "appId"}
    sin_project = {k: v for k, v in cfg.items() if k != "projectId"}
    assert "mi-proyecto" not in str(sin_project).lower()


@pytest.mark.parametrize("fabrica", [_panel])
def test_una_lista_mala_impide_construir_la_app(monkeypatch, fabrica):
    monkeypatch.setenv("FIREBASE_AUTH_DOMINIOS", "https://mal.cl")
    with pytest.raises(ValueError):
        fabrica()
