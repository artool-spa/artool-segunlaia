"""`infra/crear_bigquery.py`: a quién da permisos, parametrizado.

Daba acceso siempre a `captura-sa`, `panel-sa` y `backoffice-sa` del proyecto:
en un proyecto ajeno esas cuentas no existen y BigQuery rechaza el cambio de
accesos. Ahora cada cuenta se elige (`--cuenta-captura`, `--cuenta-panel`,
`--cuenta-backoffice`: nombre corto, correo completo o `ninguna`) y
`--sin-permisos` no da ninguno. Sin opciones, lo de siempre.
"""
from __future__ import annotations

import importlib.util
import pathlib
import types

import pytest
from google.api_core.exceptions import NotFound

RAIZ = pathlib.Path(__file__).resolve().parents[2]


def _modulo():
    spec = importlib.util.spec_from_file_location(
        "crear_bigquery", RAIZ / "infra" / "crear_bigquery.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Politica:
    def __init__(self):
        self.bindings = []


class _ClienteFalso:
    """Dataset y tablas que no existen; registra lo que se pide crear."""

    def __init__(self, project=None):
        self.accesos: list = []
        self.politicas: dict[str, _Politica] = {}
        self.creadas: list[str] = []

    def get_dataset(self, ref):
        raise NotFound(ref)

    def create_dataset(self, ds):
        ds_creado = types.SimpleNamespace(access_entries=[], location=ds.location)
        self._ds = ds_creado
        return ds_creado

    def update_dataset(self, ds, campos):
        self.accesos = list(ds.access_entries)

    def get_table(self, ref):
        raise NotFound(ref)

    def create_table(self, tabla):
        self.creadas.append(tabla.table_id)
        return tabla

    def get_iam_policy(self, ref):
        return self.politicas.setdefault(ref, _Politica())

    def set_iam_policy(self, ref, pol):
        self.politicas[ref] = pol


@pytest.fixture
def correr(monkeypatch):
    from google.cloud import bigquery
    clientes: list[_ClienteFalso] = []

    def fabrica(project=None):
        c = _ClienteFalso(project)
        clientes.append(c)
        return c

    monkeypatch.setattr(bigquery, "Client", fabrica)
    mod = _modulo()

    def _correr(*opciones):
        assert mod.main(["--proyecto", "otro", "--dataset", "d",
                         "--ejecutar", *opciones]) == 0
        return clientes[-1]
    return _correr


def _con_acceso(cli) -> set:
    return {(e.role, e.entity_id) for e in cli.accesos}


def _editores(cli) -> dict:
    return {ref.rsplit(".", 1)[1]: {m for b in pol.bindings for m in b["members"]}
            for ref, pol in cli.politicas.items() if pol.bindings}


def test_sin_opciones_son_las_cuentas_de_siempre(correr):
    cli = correr()
    assert _con_acceso(cli) == {
        ("WRITER", "captura-sa@otro.iam.gserviceaccount.com"),
        ("READER", "panel-sa@otro.iam.gserviceaccount.com"),
        ("READER", "backoffice-sa@otro.iam.gserviceaccount.com")}
    assert _editores(cli)["feedback_panel"] == {
        "serviceAccount:panel-sa@otro.iam.gserviceaccount.com"}


def test_sin_permisos_crea_las_tablas_y_no_da_ningun_acceso(correr):
    cli = correr("--sin-permisos")
    assert cli.accesos == [] and _editores(cli) == {}
    assert "raw_responses" in cli.creadas


def test_cada_cuenta_se_elige_por_nombre_correo_o_ninguna(correr):
    cli = correr("--cuenta-captura", "medidor",
                 "--cuenta-panel", "persona@ejemplo.org",
                 "--cuenta-backoffice", "ninguna")
    assert _con_acceso(cli) == {
        ("WRITER", "medidor@otro.iam.gserviceaccount.com"),
        ("READER", "persona@ejemplo.org")}
    editores = _editores(cli)
    # un correo que no es de cuenta de servicio va como `user:`
    assert editores == {"feedback_panel": {"user:persona@ejemplo.org"}}
