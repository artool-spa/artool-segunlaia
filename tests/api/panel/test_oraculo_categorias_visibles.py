"""Oráculo de las categorías del panel interno contra el dato vivo (solo
lectura), con el pin por omisión del almacén (septiembre).

Por el camino real del panel (almacén de BigQuery, sin lista: el panel
interno sirve todas las categorías):

* `alimentos`, `carnes-avicola` y `lacteos` son rubros, con sus marcas (`alimentos`
  10, `carnes-avicola` 6, `lacteos` 4, contadas en la tabla);
* los chips de cada marca de varias categorías son todas sus categorías.

Solo `SELECT`. Sin acceso a BigQuery se salta; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import _C11, TABLA_DIMENSION, BigQueryPanelStore
from tests.api.panel.datos_panel import _verificador_falso

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
ALIMENTOS = {"alimentos": 10, "carnes-avicola": 6, "lacteos": 4}


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def vivo():
    try:
        from google.cloud import bigquery

        cli = bigquery.Client(project="mi-proyecto")
        list(cli.query("SELECT 1").result())
    except Exception as e:
        _saltar(f"no se pudo abrir BigQuery para el oráculo de la lista: {e!r}")
    # El pin del panel de septiembre (`despliegue/service.panel.yaml`: escenario D).
    store = BigQueryPanelStore(cli, escenario_pesos="D", categorias_listadas=None)
    app = create_panel_app(store, logos=CatalogoLogos(),
                           token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return store, c, cli


def test_alimentos_carnes_y_lacteos_son_rubros(vivo):
    _store, c, _ = vivo
    cats = {x["category_id"]: x for x in c.get("/api/categorias").json()["categorias"]}
    for cid, n in ALIMENTOS.items():
        assert cats[cid]["marcas"] == n, cid
    grilla = {t["category_id"] for t in c.get("/api/grilla").json()["categorias"]}
    assert set(ALIMENTOS) <= grilla


def test_los_chips_de_una_marca_son_todas_sus_categorias(vivo):
    store, c, _ = vivo
    por_marca: dict[str, set] = {}
    for f in store.ranking():
        por_marca.setdefault(f["brand_id"], set()).add(f["category_id"])
    varias = sorted(m for m, cs in por_marca.items() if len(cs) > 1)
    for marca in varias[:15]:
        j = c.get(f"/api/marca/{marca}").json()
        chips = {x["category_id"] if "category_id" in x else x["id"]
                 for x in j.get("categorias_de_la_marca", [])}
        assert {j["category_id"]} | chips == por_marca[marca], marca
