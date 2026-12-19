"""El pin con que se despliega el panel de segunlaia, contra lo POBLADO.

Lee el pin del archivo de valores del despliegue (`infra/segunlaia/
valores.produccion.env`: proyecto, dataset, RUN_ID, MATCHER_VERSION,
ESCENARIO_PESOS, SUPRESIONES_VERSION) y la fórmula de `store.py`, que no se
configura por entorno. Con eso arma el MISMO store que arma el panel y comprueba
contra `dimension_marca`:

* que cada dimensión servida tenga filas con ese pin completo
  (`validar_escenario`), y
* que, en la corrida, el matcher, el escenario y la confianza del pin, la
  fórmula poblada sea exactamente la del pin. Si scoring escribió otra
  versión, o el pin se movió sin repoblar, falla y dice cuáles hay.

Lee servicios reales: queda fuera por omisión. Sin credenciales o sin el
archivo de valores (el árbol exportado no lo trae) se salta, y
`PANEL_PIN_VIVO=exigir` convierte el salto en un fallo.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from segunlaia.api.panel import store as st

pytestmark = pytest.mark.servicio_real

RAIZ = Path(__file__).resolve().parents[3]
#: `PANEL_PIN_VALORES` apunta a otro archivo (p. ej. para probar un pin antes
#: de llevarlo al de producción).
VALORES = Path(os.environ.get("PANEL_PIN_VALORES") or
               RAIZ / "infra" / "segunlaia" / "valores.produccion.env")
EXIGIR = os.environ.get("PANEL_PIN_VIVO") == "exigir"
DIMENSIONES = ("visibilidad", "confiabilidad", st.DIMENSION_RECOMENDACION)


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def pin() -> dict:
    if not VALORES.exists():
        _saltar(f"sin {VALORES.name}: no viaja al árbol exportado")
    v = dict(re.findall(r"^([A-Z_][A-Z0-9_]*)=(.*)$",
                        VALORES.read_text(encoding="utf-8"), re.M))
    assert v.get("SUPRESIONES_VERSION"), (
        "valores.produccion.env no define SUPRESIONES_VERSION: el panel "
        f"usaría el default de store.py ({st.SUPRESIONES_VERSION!r}), que "
        "es el de otra corrida, y respondería SeleccionVacia")
    return v


@pytest.fixture(scope="module", autouse=True)
def tablas_del_proyecto(pin):
    """Las tablas de store.py se resuelven al importar, con el proyecto de
    los tests; aquí se apuntan al del despliegue, como en el panel real."""
    mp = pytest.MonkeyPatch()
    for nombre, valor in vars(st).items():
        if nombre.startswith("TABLA_") and isinstance(valor, str) and valor.count(".") == 2:
            mp.setattr(st, nombre, f"{pin['PROYECTO']}.{pin['DATASET']}.{valor.split('.')[-1]}")
    yield
    mp.undo()


@pytest.fixture(scope="module")
def cliente(pin):
    try:
        from google.cloud import bigquery
        c = bigquery.Client(project=pin["PROYECTO"])
        list(c.query("SELECT 1").result())
        return c
    except Exception as e:  # credenciales ausentes, sin red, sin permiso
        _saltar(f"no se pudo abrir BigQuery en {pin['PROYECTO']}: {e!r}")


def _store(cliente, pin, dimension):
    return st.BigQueryPanelStore(
        cliente, run_id=pin["RUN_ID"], matcher_version=pin["MATCHER_VERSION"],
        escenario_pesos=pin["ESCENARIO_PESOS"], dimension=dimension,
        confianza_umbral=st.CONFIANZA_UMBRAL,
        supresiones_version=pin["SUPRESIONES_VERSION"])


@pytest.mark.parametrize("dimension", DIMENSIONES)
def test_el_pin_del_panel_tiene_filas(cliente, pin, dimension):
    m = _store(cliente, pin, dimension).validar_escenario()
    assert m["filas"] > 0 and m["categorias"] > 0, m


@pytest.mark.parametrize("dimension", DIMENSIONES)
def test_lo_poblado_lleva_la_formula_del_pin(cliente, pin, dimension):
    from google.cloud import bigquery
    s = _store(cliente, pin, dimension)
    filas = list(cliente.query(
        f"""SELECT formula_version, supresiones_version, COUNT(*) n
        FROM `{pin['PROYECTO']}.{pin['DATASET']}.dimension_marca`
        WHERE run_id = @run AND matcher_version = @m AND dimension = @d
          AND escenario_pesos = @e AND confianza_umbral = @c
        GROUP BY 1, 2""",
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run", "STRING", pin["RUN_ID"]),
            bigquery.ScalarQueryParameter("m", "STRING", pin["MATCHER_VERSION"]),
            bigquery.ScalarQueryParameter("d", "STRING", dimension),
            bigquery.ScalarQueryParameter("e", "STRING", pin["ESCENARIO_PESOS"]),
            bigquery.ScalarQueryParameter("c", "STRING", st.CONFIANZA_UMBRAL),
        ])).result())
    pobladas = {(f.formula_version, f.supresiones_version): f.n for f in filas}
    assert pobladas, f"{dimension}: no hay filas de la corrida y el matcher del pin"
    assert set(pobladas) == {(s.formula_version, pin["SUPRESIONES_VERSION"])}, (
        f"{dimension}: el panel pide ({s.formula_version}, "
        f"{pin['SUPRESIONES_VERSION']}) y lo poblado es {pobladas}")
