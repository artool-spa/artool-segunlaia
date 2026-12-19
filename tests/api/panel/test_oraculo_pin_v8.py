"""Oráculo del pin del panel contra el dato vivo (solo lectura).

Con el pin de `store.py` —matcher `alias-v8+u-bb8ab51319ab`, fórmulas `f3`,
supresiones `atr-39+00800b8e11c9`, confianza 90— el panel tiene que leer de
`dimension_marca_publica`:

* 427 filas por (dimensión, escenario), con las huellas de fórmula escritas
  acá como literales propios (no salen de `store.py` ni de scoring), para los
  cuatro escenarios de pesos;
* por el camino del panel (`ranking()` y `validar_escenario()`), 427 filas
  de Visibilidad y de Confiabilidad en el escenario D, una por marca;
* `uc` en la categoría `universidades`, escenario D: puntaje 85,0827 y
  posición 1.

Control negativo: una versión de supresiones que no existe en la tabla trae
0 filas; sin él, los 427 no probarían que el predicado discrimina.

Sin acceso a BigQuery el test se salta diciendo por qué;
`PANEL_DIMENSION_VIVA=exigir` lo convierte en fallo. Solo `SELECT`: no
escribe nada.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.api.panel import store as st

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"

RUN = "alpha-v1-20260919"
MATCHER = "alias-v8+u-bb8ab51319ab"
SUPRESIONES = "atr-39+00800b8e11c9"
CONFIANZA = "90"
HUELLAS = {
    ("visibilidad", "A"): "vis-f3+f-abc9b49c47a9",
    ("visibilidad", "B"): "vis-f3+f-8d87e4076530",
    ("visibilidad", "C"): "vis-f3+f-c493302c4f83",
    ("visibilidad", "D"): "vis-f3+f-97d64e2c418a",
    ("confiabilidad", "A"): "conf-f3+f-5a3bf10b2093",
    ("confiabilidad", "B"): "conf-f3+f-37ba57feed56",
    ("confiabilidad", "C"): "conf-f3+f-c522ba6b9995",
    ("confiabilidad", "D"): "conf-f3+f-c1a24da6bc26",
}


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
    except Exception as e:  # credenciales ausentes, sin red, sin permiso
        _saltar(f"no se pudo abrir BigQuery para el oráculo del pin: {e!r}")


def _contar(cliente, dimension, escenario, supresiones=SUPRESIONES) -> int:
    from google.cloud import bigquery

    P = bigquery.ScalarQueryParameter
    cfg = bigquery.QueryJobConfig(query_parameters=[
        P("run", "STRING", RUN), P("mat", "STRING", MATCHER),
        P("esc", "STRING", escenario), P("dim", "STRING", dimension),
        P("f", "STRING", HUELLAS[(dimension, escenario)]),
        P("conf", "STRING", CONFIANZA), P("sup", "STRING", supresiones)])
    sql = f"""
      SELECT COUNT(*) AS n FROM `{st.TABLA_DIMENSION}`
      WHERE run_id = @run AND matcher_version = @mat
        AND escenario_pesos = @esc AND dimension = @dim
        AND formula_version = @f AND confianza_umbral = @conf
        AND supresiones_version IS NOT DISTINCT FROM @sup"""
    return list(cliente.query(sql, job_config=cfg).result())[0]["n"]


@pytest.mark.parametrize("dimension,escenario", sorted(HUELLAS))
def test_427_filas_por_dimension_y_escenario(cliente, dimension, escenario):
    assert _contar(cliente, dimension, escenario) == 427


def test_una_supresiones_inexistente_trae_CERO_filas(cliente):
    """Control: el predicado discrimina."""
    assert _contar(cliente, "visibilidad", "D", "atr-0+000000000000") == 0


@pytest.fixture(scope="module")
def panel(cliente):
    # El pin ANTERIOR (con margen de ruido): sigue publicado y es el respaldo
    # para volver atrás. El vigente (puesto estricto) lo cubre
    # `test_oraculo_sin_margen.py`.
    return st.BigQueryPanelStore(cliente, confianza_umbral=CONFIANZA)


def test_el_pin_del_store_es_el_de_este_oraculo(panel):
    """Los literales de arriba y los de `store.py` dicen lo mismo; si no, el
    oráculo mediría otra selección que la que sirve el panel."""
    assert panel.huella == {
        "run_id": RUN, "matcher_version": MATCHER, "escenario_pesos": "D",
        "dimension": "visibilidad",
        "formula_version": HUELLAS[("visibilidad", "D")],
        "confianza_umbral": CONFIANZA, "supresiones_version": SUPRESIONES}


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad"])
def test_el_panel_lee_427_filas_por_su_camino(cliente, dimension):
    s = st.BigQueryPanelStore(
        cliente, dimension=dimension, confianza_umbral=CONFIANZA)
    assert s.formula_version == HUELLAS[(dimension, "D")]
    assert len(s.ranking()) == 427
    m = s.validar_escenario()
    assert (m["filas"], m["filas_comparables"], m["marcas"]) == (427, 427, 427)
    assert m["cardinalidad_intacta"] is True
    assert m["fuera_de_la_zona_publica"] == 0


def test_uc_en_universidades_escenario_D_puntua_85_0827_y_es_primera(panel):
    uc = [f for f in panel.ranking()
          if f["category_id"] == "universidades" and f["brand_id"] == "uc"]
    assert len(uc) == 1, uc
    assert round(uc[0]["puntaje"], 4) == 85.0827, uc[0]["puntaje"]
    assert uc[0]["posicion_categoria"] == 1
