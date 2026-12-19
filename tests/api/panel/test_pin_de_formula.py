"""Los pines de fórmula y de supresiones del panel.

El panel pide a `dimension_marca_publica` una huella FIJADA: corrida,
matcher, escenario, dimensión, fórmula, confianza y supresiones. La fórmula
y las supresiones se fijan igual que el matcher (`MATCHER_VERSION`): como
constantes de `store.py`, y no derivadas del código de scoring. Así, una
fórmula nueva en scoring no mueve lo que el panel sirve hasta que alguien
mueva el pin a propósito, después de que la tabla tenga sus filas.

Sin BigQuery: ningún test de este archivo consulta la tabla. Que las filas
del pin existan lo miden `test_dimension_viva.py` y
`test_supresiones_en_el_predicado.py` contra el dato vivo.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from segunlaia.api.panel import store as st
from segunlaia.scoring import dimensiones as mapa
from segunlaia.scoring import formula

RAIZ = Path(__file__).resolve().parents[3]


class ClienteFalso:
    """Captura el SQL y los parámetros en vez de ejecutarlos."""

    def __init__(self) -> None:
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]


def _consultas_de(dimension: str) -> list[tuple[str, dict]]:
    c = ClienteFalso()
    s = st.BigQueryPanelStore(c, dimension=dimension)
    s.ranking()
    s.categorias()
    s.marca("bci")
    s.superficies("bci", "banca")
    s.respuestas_de_celda("bci", "gemini", "banca")
    s.validar_escenario()
    assert c.consultas, "no se capturó ni una consulta"
    return c.consultas


# ── 1 · Los pines, con su valor ───────────────────────────────────────────


def test_el_pin_de_formula_de_VISIBILIDAD() -> None:
    """Escenario E, confianza `sin_margen`."""
    assert st.ESCENARIO_PESOS == "E"
    assert st.FORMULA_VERSION["visibilidad"] == "vis-f5+f-f3f850d2ce1f"


def test_el_pin_de_formula_de_CONFIABILIDAD() -> None:
    """Jueces P6, con el resto del pin de visibilidad."""
    assert st.FORMULA_VERSION["confiabilidad"] == "conf-f8+f-10338ebfc000"


def test_el_pin_de_formula_no_tiene_dimensiones_de_mas() -> None:
    """Una dimensión fijada sin que el panel la sirva sería un pin que nadie
    vigila contra el dato vivo."""
    assert set(st.FORMULA_VERSION) == {"visibilidad", "confiabilidad"}


def test_el_pin_de_supresiones_es_el_conjunto_de_decisiones_vigente() -> None:
    """Las fórmulas con regla de atribución llevan el conjunto exacto de
    decisiones con que se calcularon; el panel sirve este conjunto hasta que
    alguien mueva el pin."""
    assert st.SUPRESIONES_VERSION == "atr-0+e3b0c44298fc"
    assert st.BigQueryPanelStore(ClienteFalso()).huella[
        "supresiones_version"] == "atr-0+e3b0c44298fc"

def test_el_pin_del_matcher_es_alias_v13() -> None:
    assert st.MATCHER_VERSION == "alias-v13+u-fc4e80278f08"


# ── 2 · Lo que viaja a las consultas sale del pin ─────────────────────────


def test_el_pin_de_formula_de_RECOMENDACION() -> None:
    """Escenario E y las mismas supresiones. Vive aparte de `FORMULA_VERSION`
    pero se pide igual."""
    assert st.DIMENSION_RECOMENDACION == "recomendacion_espontanea"
    assert st.FORMULA_VERSION_RECOMENDACION == "rec-f7+f-60580d6dcac4"
    assert st.formula_version_de(st.DIMENSION_RECOMENDACION) == "rec-f7+f-60580d6dcac4"
    s = st.BigQueryPanelStore(ClienteFalso(), dimension=st.DIMENSION_RECOMENDACION)
    assert s.huella["formula_version"] == "rec-f7+f-60580d6dcac4"
    assert s.huella["supresiones_version"] == "atr-0+e3b0c44298fc"
    assert s.reactivos == ("1.2", "1.4")


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad",
                                       "recomendacion_espontanea"])
def test_todas_las_consultas_piden_LA_FORMULA_DEL_PIN(dimension) -> None:
    for sql, params in _consultas_de(dimension):
        if "formula_version" in params:
            assert params["formula_version"] == st.formula_version_de(dimension), sql[:200]
            assert params["supresiones_version"] == "atr-0+e3b0c44298fc", sql[:200]
    s = st.BigQueryPanelStore(ClienteFalso(), dimension=dimension)
    assert s.formula_version == st.formula_version_de(dimension)
    assert s.huella["formula_version"] == st.formula_version_de(dimension)


def test_las_supresiones_se_comparan_con_IS_NOT_DISTINCT_FROM() -> None:
    """Con `=`, la versión NULL no matchea ninguna fila."""
    assert ("supresiones_version IS NOT DISTINCT FROM @supresiones_version"
            in st._C11)
    assert not re.search(r"supresiones_version\s*=\s*@", st._C11)


def test_otro_escenario_NO_ARRANCA_en_vez_de_pedir_la_huella_de_D() -> None:
    """La huella de la fórmula depende del escenario de pesos: con `A`, la
    fórmula fijada para `D` pediría filas de un cálculo que no es."""
    with pytest.raises(st.PinSinFormula):
        st.BigQueryPanelStore(ClienteFalso(), escenario_pesos="A")


def test_una_dimension_sin_formula_fijada_NO_ARRANCA() -> None:
    with pytest.raises(st.PinSinFormula):
        st.BigQueryPanelStore(ClienteFalso(), dimension="recomendacion")


# ── 3 · Un cambio en scoring no mueve lo que el panel consulta ────────────


def _formula_nueva(base):
    """Una fórmula «nueva» de scoring: mismo corpus, otro nombre, otra
    huella. Es la forma de `vis-f3`/`conf-f3`."""
    return lambda escenario=formula.PESOS.VIGENTE: replace(
        base(escenario), nombre=base(escenario).nombre + "-otra")


def test_cambiar_POR_DIMENSION_en_scoring_NO_CAMBIA_lo_que_el_panel_consulta(
        monkeypatch) -> None:
    antes = {d: _consultas_de(d) for d in st.FORMULA_VERSION}
    monkeypatch.setattr(formula, "_POR_DIMENSION", {
        "visibilidad": _formula_nueva(formula.vis_f2),
        "confiabilidad": _formula_nueva(formula.conf_f2),
    })
    # El cambio sí se aplicó en scoring:
    assert formula.de_dimension("visibilidad", "D").version != \
        st.FORMULA_VERSION["visibilidad"]
    despues = {d: _consultas_de(d) for d in st.FORMULA_VERSION}
    assert despues == antes


def test_un_de_dimension_que_LEVANTA_no_toca_al_panel(monkeypatch) -> None:
    """Si el panel le preguntara algo a `de_dimension` —la fórmula o el
    corpus—, un error del lado de scoring lo dejaría sin arrancar."""
    antes = {d: _consultas_de(d) for d in st.FORMULA_VERSION}

    def roto(*a, **k):
        raise RuntimeError("scoring roto")

    monkeypatch.setattr(formula, "de_dimension", roto)
    assert {d: _consultas_de(d) for d in st.FORMULA_VERSION} == antes


def test_importar_el_panel_con_otra_formula_en_scoring_da_LOS_MISMOS_PINES(
) -> None:
    """Lo mismo, en un intérprete limpio y con el cambio hecho ANTES de
    importar `store.py`: cubre lo que se calcula al importar el módulo
    (`REACTIVOS_VISIBILIDAD`), que los tests de arriba no pueden ver. Además
    `de_dimension` levanta: el panel tiene que importarse y construirse
    igual."""
    codigo = """
import json
from dataclasses import replace
from segunlaia.scoring import formula as F
otra = lambda base: (lambda e=F.PESOS.VIGENTE: replace(base(e), nombre="x-f9"))
F._POR_DIMENSION = {"visibilidad": otra(F.vis_f2), "confiabilidad": otra(F.conf_f2)}
F.VIGENTE = F.de_dimension("visibilidad")
version_de_scoring = F.de_dimension("visibilidad", "D").version
def roto(*a, **k):
    raise RuntimeError("scoring roto")
F.de_dimension = roto
from segunlaia.api.panel import store as st
stores = {d: st.BigQueryPanelStore(None, dimension=d) for d in st.FORMULA_VERSION}
print(json.dumps({"pin": st.FORMULA_VERSION,
                  "reactivos": list(st.REACTIVOS_VISIBILIDAD),
                  "servido": {d: s.formula_version for d, s in stores.items()},
                  "corpus": {d: list(s.reactivos) for d, s in stores.items()},
                  "scoring": version_de_scoring}))
"""
    r = subprocess.run(
        [sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True,
        text=True, env={**os.environ, "PYTHONPATH": str(RAIZ),
                        "PYTHONDONTWRITEBYTECODE": "1"})
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d["scoring"].startswith("x-f9"), d
    assert d["pin"] == st.FORMULA_VERSION
    assert d["servido"] == st.FORMULA_VERSION
    assert tuple(d["reactivos"]) == st.REACTIVOS_VISIBILIDAD
    assert {k: tuple(v) for k, v in d["corpus"].items()} == {
        k: mapa.por_clave(k).reactivos for k in st.FORMULA_VERSION}


def test_store_NO_IMPORTA_formula_py() -> None:
    """La forma estructural de lo anterior: sin el import no hay camino."""
    arbol = ast.parse(Path(st.__file__).read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom):
            nombres = {a.name for a in nodo.names}
            assert not (nodo.module == "segunlaia.scoring" and "formula" in nombres)
            assert nodo.module != "segunlaia.scoring.formula"
        if isinstance(nodo, ast.Import):
            assert all(a.name != "segunlaia.scoring.formula" for a in nodo.names)


# ── 4 · El pin nombra una fórmula que existe ──────────────────────────────


def _constructores():
    return {n: f for n, f in vars(formula).items()
            if re.fullmatch(r"(vis|conf)_f\d+", n) and callable(f)}


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad"])
def test_el_pin_lo_sabe_producir_scoring_y_SU_CORPUS_ES_EL_DEL_MAPA(
        dimension) -> None:
    """El pin es una cadena escrita a mano: este test comprueba que scoring
    tiene una fórmula con esa huella para el escenario del panel, y que su
    corpus es el que el panel usa para el drill-down. Si scoring borra o
    altera la fórmula fijada, esto se pone rojo antes que la pantalla."""
    def producir(f, esc):
        # `vis_f1` solo existe con los pesos históricos (A–D).
        try:
            return f(esc)
        except KeyError:
            return None

    fijados = {st.ESCENARIO_PESOS: st.FORMULA_VERSION[dimension]} | {
        e: p[dimension] for e, p in st.FORMULA_VERSION_OTROS_ESCENARIOS.items()}
    for esc, pin in fijados.items():
        calzan = [x for x in (producir(f, esc) for f in _constructores().values())
                  if x is not None and x.version == pin]
        assert calzan, (f"ninguna fórmula de `formula.py` produce {pin!r} con "
                        f"el escenario {esc!r}")
        assert calzan[0].reactivos == mapa.por_clave(dimension).reactivos
        s = st.BigQueryPanelStore(ClienteFalso(), dimension=dimension,
                                  escenario_pesos=esc)
        assert s.reactivos == calzan[0].reactivos


# ── 5 · Ningún pin de fórmula vive en el entorno ──────────────────────────


def test_ninguna_variable_de_entorno_mueve_la_formula(monkeypatch) -> None:
    """La fórmula no se configura por despliegue. Una variable con su nombre
    no cambia nada."""
    from google.cloud import bigquery

    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(bigquery, "Client", lambda project=None: object())
    for nombre in ("FORMULA_VERSION", "FORMULA_VERSION_VISIBILIDAD",
                   "FORMULA_VERSION_CONFIABILIDAD"):
        monkeypatch.setenv(nombre, "vis-f9+f-000000000000")
    capturado = {}
    monkeypatch.setattr(
        arranque, "create_panel_app",
        lambda store, **kw: capturado.update(store=store, **kw))
    arranque.construir(token_verifier=lambda *a, **k: None)
    vis, conf = capturado["store"], capturado["store_confiabilidad"]
    assert vis.formula_version == st.FORMULA_VERSION["visibilidad"]
    assert conf.formula_version == st.FORMULA_VERSION["confiabilidad"]
    yaml = (RAIZ / "despliegue/service.panel.yaml").read_text(encoding="utf-8")
    assert "FORMULA_VERSION" not in yaml


# ── 4 · El pin anterior (con margen) queda como respaldo ──────────────────


def test_el_pin_anterior_con_margen_conserva_sus_tres_formulas():
    """Sigue publicado en la tabla: sirve para volver atrás
    (`CONFIANZA_UMBRAL = CONFIANZA_CON_MARGEN`) sin esperar un poblado."""
    assert st.CONFIANZA_CON_MARGEN == "90"
    assert st.FORMULA_VERSION_CON_MARGEN == {
        "visibilidad": "vis-f3+f-97d64e2c418a",
        "confiabilidad": "conf-f3+f-c1a24da6bc26",
        "recomendacion_espontanea": "rec-f1+f-2fd48eb19d5e"}


@pytest.mark.parametrize("dimension,esperada", [
    ("visibilidad", "vis-f3+f-97d64e2c418a"),
    ("confiabilidad", "conf-f3+f-c1a24da6bc26"),
    ("recomendacion_espontanea", "rec-f1+f-2fd48eb19d5e")])
def test_con_la_confianza_anterior_cada_dimension_pide_su_formula_de_antes(
        dimension, esperada):
    assert st.formula_version_de(dimension, "D", "90") == esperada
    s = st.BigQueryPanelStore(ClienteFalso(), dimension=dimension,
                              escenario_pesos="D", confianza_umbral="90")
    assert s.formula_version == esperada


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad",
                                       "recomendacion_espontanea"])
def test_el_pin_es_lo_que_poblar_escribe_en_el_escenario_del_panel(
        dimension) -> None:
    """`poblar_indice` calcula con `formula.de_dimension(clave, escenario)`
    y la huella lleva los pesos: el pin tiene que ser la versión de ESE
    escenario (`ESCENARIO_PESOS`), no la de otro. Con la del escenario A el
    panel pediría filas que en D tienen otro rótulo."""
    from segunlaia.scoring import formula as F
    from segunlaia.scoring import pesos as PESOS
    pin = st.formula_version_de(dimension)
    assert pin == F.de_dimension(dimension, st.ESCENARIO_PESOS).version
    otros = {F.de_dimension(dimension, e).version
             for e in PESOS.ESCENARIOS if e != st.ESCENARIO_PESOS}
    assert pin not in otros
