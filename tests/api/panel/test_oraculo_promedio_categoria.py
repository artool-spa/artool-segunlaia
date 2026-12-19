"""Oráculo del promedio de la categoría contra el dato vivo (solo lectura).

El promedio que el panel entrega en la ficha (`promedio_categoria`, contrato
C22) se calcula **a mano** con SQL propio, con el predicado escrito con
literales (no salen de `store.py`), y se compara con lo que devuelve
`BigQueryPanelStore.promedio_de_categoria`:

    promedio = SUM(puntaje de cada marca de la categoría) / nº de marcas

sobre las filas de `dimension_marca_publica` con: corrida `alpha-v1-20260919`,
matcher `alias-v8+u-bb8ab51319ab`, escenario D, confianza sin_margen, supresiones
`atr-39+00800b8e11c9`, la dimensión y su fórmula; todas las marcas de la
categoría `banca`, la propia incluida; una superficie que no nombra a la
marca aporta su 0 (el denominador es el de marcas).

Sin acceso a BigQuery se salta diciendo por qué; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo. Solo `SELECT`.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.api.panel.store import BigQueryPanelStore

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
CATEGORIA = "banca"
FORMULAS = {"visibilidad": "vis-f4+f-3f274e0a4893",
            "confiabilidad": "conf-f4+f-c92fac43d34e"}

SQL = """
SELECT d.brand_id, d.puntaje, s.plataforma, s.puntaje AS puntaje_superficie
FROM `mi-proyecto.segunlaia.dimension_marca_publica` d
LEFT JOIN UNNEST(d.superficies) s
WHERE d.run_id = 'alpha-v1-20260919'
  AND d.matcher_version = 'alias-v8+u-bb8ab51319ab'
  AND d.escenario_pesos = 'D'
  AND d.confianza_umbral = 'sin_margen'
  AND d.supresiones_version = 'atr-39+00800b8e11c9'
  AND d.dimension = '{dim}'
  AND d.formula_version = '{formula}'
  AND d.category_id = '{cat}'
"""


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def cliente():
    try:
        from google.cloud import bigquery

        c = bigquery.Client(project="mi-proyecto")
        list(c.query("SELECT 1").result())
        return c
    except Exception as e:
        _saltar(f"no se pudo abrir BigQuery para el oráculo del promedio: {e!r}")


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad"])
def test_el_promedio_de_banca_coincide_con_la_cuenta_a_mano(cliente, dimension):
    filas = [dict(r) for r in cliente.query(SQL.format(
        dim=dimension, formula=FORMULAS[dimension], cat=CATEGORIA)).result()]
    marcas = {f["brand_id"]: f["puntaje"] for f in filas}
    assert len(marcas) > 1, "la categoría de control no tiene marcas"
    a_mano = sum(marcas.values()) / len(marcas)
    por_sup: dict[str, float] = {}
    for f in filas:
        if f["plataforma"] is not None:
            por_sup[f["plataforma"]] = por_sup.get(f["plataforma"], 0.0) + (
                f["puntaje_superficie"] or 0.0)

    store = BigQueryPanelStore(cliente, dimension=dimension)
    p = store.promedio_de_categoria(CATEGORIA)

    assert p["marcas"] == len(marcas)
    assert abs(p["puntaje"] - a_mano) < 1e-9
    esperado = {k: v / len(marcas) for k, v in por_sup.items()}
    assert {s["plataforma"] for s in p["superficies"]} == set(esperado)
    for s in p["superficies"]:
        assert abs(s["puntaje"] - esperado[s["plataforma"]]) < 1e-9
