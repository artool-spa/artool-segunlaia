"""Firestore: la base de los datos y el cliente creado solo en las fábricas.

Un `firestore.Client(...)` creado fuera de una fábrica lee `(default)` (la
medición de septiembre) sin avisar, aunque `FIRESTORE_DATABASE` apunte a otra.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

# Fábricas permitidas (archivo -> motivo). Agregar una es una decisión.
FABRICAS = {
    "segunlaia/entorno.py": "datos: respeta FIRESTORE_DATABASE",
    "segunlaia/api/roles.py": "roles: siempre (default)",
    "segunlaia/api/panel/fotos_lugares.py": "contador de fotos: base propia",
    "segunlaia/job.py": "job de medición, fuera del panel y el back-office",
}


def _llamadas(fuente: str) -> int:
    """Llamadas `firestore.Client(...)` reales (no docstrings ni comentarios)."""
    return sum(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr in ("Client", "AsyncClient")
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "firestore"
        for n in ast.walk(ast.parse(fuente)))


def _creaciones() -> dict:
    out = {}
    for f in (RAIZ / "segunlaia").rglob("*.py"):
        n = _llamadas(f.read_text(encoding="utf-8"))
        if n:
            out[str(f.relative_to(RAIZ))] = n
    return out


def test_el_cliente_solo_se_crea_en_las_fabricas():
    fuera = {k: v for k, v in _creaciones().items() if k not in FABRICAS}
    assert not fuera, f"firestore.Client(...) fuera de las fábricas: {fuera}"


def test_las_fabricas_listadas_existen_y_crean():
    assert set(FABRICAS) <= set(_creaciones())


@pytest.fixture
def vistos(monkeypatch):
    from google.cloud import firestore

    v = []
    monkeypatch.setattr(firestore, "Client", lambda **kw: v.append(kw) or object())
    return v


def test_datos_vacio_es_default(vistos):
    from segunlaia import entorno

    entorno.firestore_de_datos({"BQ_PROJECT": "mi-proyecto"})
    entorno.firestore_de_datos({"BQ_PROJECT": "mi-proyecto", "FIRESTORE_DATABASE": "  "})
    assert vistos == [{"project": "mi-proyecto"}] * 2


def test_datos_con_base_con_nombre(vistos):
    from segunlaia import entorno

    entorno.firestore_de_datos({"BQ_PROJECT": "mi-proyecto",
                                "FIRESTORE_DATABASE": "medicion-2026-11"})
    assert vistos == [{"project": "mi-proyecto", "database": "medicion-2026-11"}]


def test_los_roles_ignoran_firestore_database(vistos, monkeypatch):
    from segunlaia.api.roles import make_resolutor_de_roles

    monkeypatch.setenv("FIRESTORE_DATABASE", "medicion-2026-11")
    make_resolutor_de_roles(env={"ROLES_GCP_PROJECT": "mi-proyecto",
                                 "FIRESTORE_DATABASE": "medicion-2026-11"})
    assert vistos == [{"project": "mi-proyecto"}]


def test_el_panel_lee_los_datos_de_la_base_elegida(vistos):
    from segunlaia.api.panel import __main__ as pm

    env = {"BQ_PROJECT": "mi-proyecto", "FIRESTORE_DATABASE": "medicion-2026-11"}
    pm._firestore_del_entorno(env)
    assert vistos == [{"project": "mi-proyecto", "database": "medicion-2026-11"}]
