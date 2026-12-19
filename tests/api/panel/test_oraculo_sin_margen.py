"""Oráculo del pin sin margen contra el dato vivo (solo lectura).

Con `confianza_umbral = 'sin_margen'` (escenario D, el pin de
septiembre: corrida `alpha-v1-20260919`, matcher `alias-v10+u-14696d0bddea`,
supresiones `atr-58+929ec685371d`, fórmulas `vis-f5`/`conf-f8`/`rec-f7`):

* **Las filas existen** (`PANEL_PIN_SIN_MARGEN=exigir` hace fallar la ausencia;
  sin la variable, la ausencia salta diciendo por qué): 423 filas de 423 marcas
  en cada una de las tres dimensiones, con el margen NULL. Las huellas están
  escritas acá con literales propios.
* **Por el camino del panel** (stores con el pin sin margen), banca sale con
  puestos estrictos: cada puesto coincide con el que se calcula a mano con
  el puntaje a 4 decimales de SQL propio (entre las marcas nombradas; las que
  ninguna respuesta nombró salen sin puesto y con puntaje 0) y `empatada_con`
  son las marcas con ese mismo puntaje.
* **Alimentos** (panel interno, sin lista): `alimentos`, `carnes-avicola` y
  `lacteos` son tres rubros; una marca de
  Alimentos abre su ficha con la fila de su categoría.
* La respuesta no trae margen ni ruido.

Solo `SELECT`. Sin acceso a BigQuery se salta; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.test_puesto_estricto import CLAVES_PROHIBIDAS, PALABRAS, _recorrer

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
EXIGIR_PIN = os.environ.get("PANEL_PIN_SIN_MARGEN") == "exigir"

HUELLAS = {  # (dimension) -> (formula_version, filas, marcas)
    "visibilidad": ("vis-f5+f-50879da42341", 423, 423),
    "confiabilidad": ("conf-f8+f-0ae647e9975d", 423, 423),
    "recomendacion_espontanea": ("rec-f7+f-410c42188682", 423, 423),
}
BASE = """
  FROM `mi-proyecto.segunlaia.dimension_marca_publica`
  WHERE run_id = 'alpha-v1-20260919' AND matcher_version = 'alias-v10+u-14696d0bddea'
    AND escenario_pesos = 'D' AND confianza_umbral = 'sin_margen'
    AND supresiones_version = 'atr-58+929ec685371d'
    AND dimension = '{dim}' AND formula_version = '{formula}'
"""
SQL_CUENTA = ("SELECT COUNT(*) AS filas, COUNT(DISTINCT brand_id) AS marcas, "
              "COUNTIF(umbral_empate_categoria IS NOT NULL) AS con_umbral" + BASE)
SQL_PUESTOS = """
SELECT brand_id, ROUND(puntaje, 4) AS puntaje,
       RANK() OVER (ORDER BY ROUND(puntaje, 4) DESC) AS puesto,
       COUNT(*) OVER (PARTITION BY CAST(ROUND(puntaje, 4) AS STRING)) AS iguales
""" + BASE + "  AND category_id = '{cat}'"


def _saltar(motivo: str, exigir: bool = EXIGIR):
    if exigir:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def cli():
    try:
        from google.cloud import bigquery

        c = bigquery.Client(project="mi-proyecto")
        list(c.query("SELECT 1").result())
        return c
    except Exception as e:
        _saltar(f"no se pudo abrir BigQuery para el oráculo sin margen: {e!r}")


@pytest.mark.parametrize("dimension", list(HUELLAS))
def test_las_filas_del_pin_sin_margen_existen(cli, dimension):
    formula, filas, marcas = HUELLAS[dimension]
    f = dict(list(cli.query(SQL_CUENTA.format(dim=dimension, formula=formula)).result())[0])
    if f["filas"] == 0:
        _saltar(f"el pin sin margen no tiene filas para {dimension} ({formula}); "
                "no se puede activar", EXIGIR_PIN)
    assert (f["filas"], f["marcas"], f["con_umbral"]) == (filas, marcas, 0)


@pytest.fixture(scope="module")
def panel(cli):
    # Sin lista, como el panel interno: así se ven todos los rubros.
    # Escenario D: el del panel de septiembre (`despliegue/service.panel.yaml`).
    base = BigQueryPanelStore(cli, escenario_pesos="D", confianza_umbral="sin_margen",
                              categorias_listadas=None)
    otra = lambda d: BigQueryPanelStore(  # noqa: E731
        cli, run_id=base.run_id, matcher_version=base.matcher_version,
        escenario_pesos=base.escenario_pesos, dimension=d,
        confianza_umbral="sin_margen",
        supresiones_version=base.supresiones_version, categorias_listadas=None)
    app = create_panel_app(
        base, logos=CatalogoLogos(), token_verifier=_verificador_falso,
        store_confiabilidad=otra("confiabilidad"),
        store_recomendacion=otra("recomendacion_espontanea"))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def test_banca_sale_con_puestos_estrictos_iguales_a_los_calculados_a_mano(cli, panel):
    formula = HUELLAS["visibilidad"][0]
    filas = [dict(r) for r in cli.query(
        SQL_PUESTOS.format(dim="visibilidad", formula=formula, cat="banca")).result()]
    assert len(filas) >= 10
    j = panel.get("/api/categoria/banca").json()
    por_marca = {m["brand_id"]: m for b in j["bandas"] for m in b["marcas"]}
    assert set(por_marca) == {f["brand_id"] for f in filas}
    # Las marcas que ninguna respuesta nombró («Sin menciones») salen sin
    # puesto y al final. Que no hayan sido nombradas implica puntaje 0: eso sí
    # se comprueba con el SQL propio. El puesto de las demás es el de
    # `RANK()` entre ellas solas (las sin menciones no cuentan).
    sin = {m for m, v in por_marca.items() if v["posicion"]["sin_menciones"]}
    for m in sin:
        assert por_marca[m]["posicion"]["puesto"] is None, m
        assert next(f for f in filas if f["brand_id"] == m)["puntaje"] == 0, m
    nombradas = sorted((f for f in filas if f["brand_id"] not in sin),
                       key=lambda f: -f["puntaje"])
    assert len(nombradas) >= 10
    for f in nombradas:
        pos = por_marca[f["brand_id"]]["posicion"]
        puesto = 1 + sum(1 for g in nombradas if g["puntaje"] > f["puntaje"])
        iguales = sum(1 for g in nombradas if g["puntaje"] == f["puntaje"])
        assert pos["puesto"] == puesto, f["brand_id"]
        assert len(pos["empatada_con"]) == iguales - 1, f["brand_id"]
    # El orden de las bandas sigue el puntaje.
    puestos = [b["puesto"] for b in j["bandas"]]
    assert [p for p in puestos if p is not None] == sorted(p for p in puestos if p is not None)


def test_la_ficha_de_banco_de_chile_no_trae_margen_y_trae_la_franja(panel):
    j = panel.get("/api/marca/banco-de-chile?categoria=banca").json()
    assert j["ranking"] and len({m["brand_id"] for m in j["ranking"]}) == len(j["ranking"])
    for bloque in (j, j["confiabilidad"], j["recomendacion"]):
        assert "umbral" not in bloque.get("posicion", {})
    for tipo, valor, donde in _recorrer(j):
        if tipo == "clave":
            assert valor not in CLAVES_PROHIBIDAS, (donde, valor)
        else:
            assert not PALABRAS.search(valor), (donde, valor)


def test_alimentos_carnes_y_lacteos_salen_como_rubros(panel):
    g = panel.get("/api/grilla").json()["categorias"]
    ids = {t["category_id"] for t in g}
    assert {"alimentos", "carnes-avicola", "lacteos"} <= ids


def test_una_marca_de_alimentos_abre_su_ficha_con_la_fila_de_su_categoria(panel):
    for cid in ("carnes-avicola", "lacteos"):
        j = panel.get(f"/api/categoria/{cid}").json()
        marcas = [m for b in j["bandas"] for m in b["marcas"]]
        assert marcas, cid
        for m in marcas[:3]:
            f = panel.get(f"/api/marca/{m['brand_id']}?categoria={cid}").json()
            assert f["category_id"] == cid, m["brand_id"]
