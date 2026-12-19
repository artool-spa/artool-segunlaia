"""Oráculo de la Recomendación espontánea contra el dato vivo (solo lectura).

Con el pin `rec-f3+f-6a81101735bc` (escenario D, confianza sin_margen, supresiones
`atr-39+00800b8e11c9`, matcher `alias-v8+u-bb8ab51319ab`), la ficha de `banca`
sale por el camino del panel (`/api/marca/{id}?categoria=banca`) con cifras:

* `recomendacion.puntaje`: Banco de Chile 66,29 y Banco Falabella −17,91;
* `promedio_categoria.recomendacion`: el promedio simple de las 11 marcas,
  calculado a mano con SQL propio (predicado con literales);
* `recomendacion.conteo`: las menciones del consenso de los jueces.

Sin acceso a BigQuery se salta diciendo por qué; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo. Solo `SELECT`.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore
from tests.api.panel.datos_panel import _verificador_falso

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"

SQL_PROMEDIO = """
SELECT COUNT(*) AS marcas, SUM(puntaje) AS suma
FROM `mi-proyecto.segunlaia.dimension_marca_publica`
WHERE run_id = 'alpha-v1-20260919'
  AND matcher_version = 'alias-v8+u-bb8ab51319ab'
  AND escenario_pesos = 'D' AND confianza_umbral = 'sin_margen'
  AND supresiones_version = 'atr-39+00800b8e11c9'
  AND dimension = 'recomendacion_espontanea'
  AND formula_version = 'rec-f3+f-6a81101735bc'
  AND category_id = 'banca'
"""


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
        _saltar(f"no se pudo abrir BigQuery para el oráculo de la Recomendación: {e!r}")
    base = BigQueryPanelStore(cli)
    otra = lambda d: BigQueryPanelStore(  # noqa: E731
        cli, run_id=base.run_id, matcher_version=base.matcher_version,
        escenario_pesos=base.escenario_pesos, dimension=d,
        confianza_umbral=base.confianza_umbral,
        supresiones_version=base.supresiones_version)
    app = create_panel_app(
        base, logos=CatalogoLogos(), token_verifier=_verificador_falso,
        store_confiabilidad=otra("confiabilidad"),
        store_recomendacion=otra("recomendacion_espontanea"))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return cli, c


def test_las_cifras_de_banca_salen_con_numeros(vivo):
    _, c = vivo
    bch = c.get("/api/marca/banco-de-chile?categoria=banca").json()["recomendacion"]
    fal = c.get("/api/marca/banco-falabella?categoria=banca").json()["recomendacion"]
    assert round(bch["puntaje"], 2) == 66.29
    assert round(fal["puntaje"], 2) == -17.91
    assert bch["tramo"] == "positivo" and fal["tramo"] == "negativo"
    assert bch["posicion"]["de"] == 11
    assert len(bch["ranking"]) == 11 and bch["superficies"]


def test_el_promedio_de_recomendacion_de_banca_coincide_con_la_cuenta_a_mano(vivo):
    cli, c = vivo
    fila = dict(list(cli.query(SQL_PROMEDIO).result())[0])
    a_mano = fila["suma"] / fila["marcas"]
    p = c.get("/api/marca/banco-de-chile?categoria=banca").json()[
        "promedio_categoria"]["recomendacion"]
    assert p is not None and p["marcas"] == fila["marcas"] == 11
    assert abs(p["puntaje"] - a_mano) < 1e-5


def test_el_conteo_viene_del_consenso_de_los_jueces(vivo):
    _, c = vivo
    k = c.get("/api/marca/banco-de-chile?categoria=banca").json()[
        "recomendacion"]["conteo"]
    assert k is not None and sum(k.values()) > 0


SQL_PUESTOS_UNIVERSIDADES = """
SELECT brand_id, ROUND(puntaje, 4) AS puntaje,
       RANK() OVER (ORDER BY ROUND(puntaje, 4) DESC) AS puesto
FROM `mi-proyecto.segunlaia.dimension_marca_publica`
WHERE run_id = 'alpha-v1-20260919' AND matcher_version = 'alias-v8+u-bb8ab51319ab'
  AND escenario_pesos = 'D' AND confianza_umbral = 'sin_margen'
  AND supresiones_version = 'atr-39+00800b8e11c9'
  AND dimension = 'recomendacion_espontanea'
  AND formula_version = 'rec-f3+f-6a81101735bc'
  AND category_id = 'universidades'
"""


def test_universidades_sale_con_recomendacion_y_sus_puestos_coinciden_con_la_cuenta_a_mano(vivo):
    cli, c = vivo
    filas = {r["brand_id"]: dict(r) for r in cli.query(SQL_PUESTOS_UNIVERSIDADES).result()}
    assert len(filas) == 16
    uc = c.get("/api/marca/uc?categoria=universidades").json()["recomendacion"]
    assert round(uc["puntaje"], 4) == 94.0867 and uc["posicion"]["puesto"] == 1
    assert uc["posicion"]["de"] == 16 and len(uc["ranking"]) == 16
    udch = c.get("/api/marca/universidad-de-chile?categoria=universidades").json()["recomendacion"]
    assert round(udch["puntaje"], 4) == 83.1567 and udch["posicion"]["puesto"] == 2
    unab = c.get("/api/marca/unab?categoria=universidades").json()["recomendacion"]
    assert unab is not None, "UNAB debe aparecer con Recomendación"
    assert round(unab["puntaje"], 4) == 0.3233
    for marca, f in filas.items():
        r = c.get(f"/api/marca/{marca}?categoria=universidades").json()["recomendacion"]
        assert r["posicion"]["puesto"] == f["puesto"], marca
        assert round(r["puntaje"], 4) == f["puntaje"], marca
