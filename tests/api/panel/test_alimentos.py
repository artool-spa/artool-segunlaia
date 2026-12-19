"""Alimentos en el panel.

En septiembre, `alimentos`, `carnes-avicola` y `lacteos` se preguntaron por
separado y son tres rubros; en noviembre, `alimentos` es un rubro con las
marcas de las tres.

Es la mecánica, SIN la decisión de no publicar Alimentos (los fixtures no la
traen): `test_rubro_no_publicado.py`.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.config import Brand
from tests.api.panel.datos_panel import _fila, _verificador_falso

PARTES = ("alimentos", "carnes-avicola", "lacteos")


def _filas():
    """Como septiembre: las tres categorías con sus filas."""
    return [
        _fila("a1", "Alimentos Uno", "alimentos", 60.0, 60.0, 100.0, 1, 2),
        _fila("a2", "Alimentos Dos", "alimentos", 20.0, 20.0, 100.0, 2, 2),
        _fila("c1", "Carnes Uno", "carnes-avicola", 90.0, 90.0, 100.0, 1, 1),
        _fila("l1", "Lacteos Uno", "lacteos", 40.0, 40.0, 100.0, 1, 1),
        _fila("z", "Otra Marca", "banca", 70.0, 70.0, 100.0, 1, 1),
    ]


def _marca(bid, nombre, cats, madre=None):
    return Brand(brand_id=bid, name=nombre, aliases=[], category_id=cats[0],
                 categorias_extra=tuple(cats[1:]), marca_madre=madre)


JER = Jerarquia(
    (_marca("grupo-x", "Grupo X", ["grupos-o-holdings"]),
     _marca("a1", "Alimentos Uno", ["alimentos"], "grupo-x"),
     _marca("c1", "Carnes Uno", ["carnes-avicola"], "grupo-x")),
    {"grupo-x": (), "a1": ("alimentos",), "c1": ("carnes-avicola",)})


def _app(prefijo_base="", **kw):
    return create_panel_app(
        PanelStoreEstatico({"puntajes": _filas()}), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=JER,
        prefijo_base=prefijo_base, **kw)


def _cliente(**kw):
    c = TestClient(_app(**kw))
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


# ── 1 · Lo que se ve ──────────────────────────────────────────────────────


def test_las_tres_categorias_son_rubros():
    c = _cliente()
    grilla = c.get("/api/grilla").json()["categorias"]
    ids = {t["category_id"] for t in grilla}
    assert set(PARTES) | {"banca"} == ids
    nombres = {t["category_id"]: t["categoria"]["nombre"] for t in grilla}
    assert nombres["alimentos"] == "Alimentos"
    sel = {x["category_id"] for x in c.get("/api/categorias").json()["categorias"]}
    assert set(PARTES) <= sel


def test_cada_marca_abre_con_la_fila_de_su_categoria():
    c = _cliente()
    for bid, cid, esperado in (("a1", "alimentos", 60.0), ("c1", "carnes-avicola", 90.0),
                               ("l1", "lacteos", 40.0)):
        f = c.get(f"/api/marca/{bid}").json()
        assert f["category_id"] == cid, bid
        assert f["puntaje"]["valor"] == esperado
    assert c.get("/api/categoria/alimentos").json()["marcas"] == 2


def test_el_grupo_promedia_las_tres_categorias():
    g = _cliente().get("/api/marca/grupo-x").json()["grupo"]
    vis = next(d for d in g["dimensiones"] if d["dimension"] == "visibilidad")
    # a1 (alimentos) 60 y c1 (carnes) 90 → 75.
    assert vis["puntaje"]["valor"] == pytest.approx(75.0)
    assert {m["brand_id"] for m in vis["marcas"]} == {"a1", "c1"}


def test_la_confiabilidad_del_grupo_tambien():
    conf = PanelStoreEstatico({"puntajes": [
        {**f, "dimension": "confiabilidad", "puntaje": p}
        for f, p in zip(_filas(), (10.0, 20.0, 30.0, 40.0, 5.0))]})
    app = create_panel_app(
        PanelStoreEstatico({"puntajes": _filas()}), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=JER, store_confiabilidad=conf)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    g = c.get("/api/marca/grupo-x").json()["grupo"]
    cf = next(d for d in g["dimensiones"] if d["dimension"] == "confiabilidad")
    assert cf["puntaje"]["valor"] == pytest.approx(20.0)


# ── 2 · Un cliente de BigQuery falso (lo usan otros tests) ──────────────


class ClienteConFilas:
    def __init__(self):
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]
