"""Una superficie sin puntaje en una dimensión con signo, con datos medidos.

blumar en acuicultura con `conf-f8` (`sin_dato_acuicultura.fixture.json`):
las 3 menciones de perplexity son neutrales, así que esa superficie llega con
`puntaje` NULL. Lo que se exige:

* la ficha la sirve con `puntaje: null`, no con 0, y las demás con su cifra;
* el promedio de la categoría en esa superficie se calcula sobre las marcas
  que tienen número ahí (el hueco no es un 0); en las demás, sobre todas;
* el front escribe «Sin dato en esta plataforma» en esa fila y dibuja la
  barra de las otras cinco.

La Visibilidad del store principal es sintética: solo hace falta que la
ficha exista. Lo medido es la Confiabilidad.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.config import Brand
from tests.api.panel import datos_sin_dato_acuicultura as D
from tests.api.panel.datos_panel import _fila, _verificador_falso

RAIZ = Path(__file__).resolve().parents[3]
CAT = D.CATEGORIA
EXIGIR = os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir"


def _sin_ajustes(store):
    """El store sin marcas «sin menciones»: estas pruebas miran la consulta del
    promedio, no la regla (`test_sin_menciones.py`)."""
    store._ajustes_sin_menciones = lambda: {}
    return store


def _medido():
    return D.cargar()


def _cliente():
    m = _medido()
    marcas = [Brand(brand_id=f["brand_id"], name=f["nombre"], aliases=[],
                    category_id=CAT) for f in m["puntajes"]]
    n = len(marcas)
    vis = [_fila(f["brand_id"], f["nombre"], CAT, 50.0, 50.0, 100.0, i + 1, n)
           for i, f in enumerate(m["puntajes"])]
    conf = PanelStoreEstatico({
        "puntajes": m["puntajes"],
        "superficies": {f"{b}|{CAT}": s for b, s in m["superficies"].items()},
    })
    app = create_panel_app(
        PanelStoreEstatico({"puntajes": vis, "validacion": {},
                            "invariante": {}}),
        logos=CatalogoLogos(), token_verifier=_verificador_falso,
        jerarquia=Jerarquia(tuple(marcas),
                            {b.brand_id: (CAT,) for b in marcas}),
        store_confiabilidad=conf)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


@pytest.fixture(scope="module")
def ficha():
    r = _cliente().get(f"/api/marca/blumar?categoria={CAT}")
    assert r.status_code == 200, r.text
    return r.json()


def test_el_fixture_es_el_caso_medido():
    m = _medido()
    assert m["fuente"]["formula_version"].startswith("conf-f8+f-")
    sup = {s["plataforma"]: s for s in m["superficies"]["blumar"]}
    assert sup["perplexity"]["puntaje"] is None
    assert sup["perplexity"]["respuestas"] == 3


def test_la_ficha_sirve_la_superficie_sin_dato_como_null(ficha):
    sup = {s["plataforma"]: s for s in ficha["confiabilidad"]["superficies"]}
    assert sup["perplexity"]["puntaje"] is None
    assert sup["perplexity"]["presencia"] is None
    medidos = {p: s["puntaje"] for p, s in sup.items() if p != "perplexity"}
    assert all(v is not None for v in medidos.values())
    assert medidos["claude"] == 80.0
    # El total y el puesto llegan como los escribió el scoring.
    assert ficha["confiabilidad"]["puntaje"] == 37.3548
    assert ficha["confiabilidad"]["posicion"]["puesto"] == 3


def test_el_promedio_de_la_superficie_sin_dato_no_cuenta_el_hueco(ficha):
    m = _medido()
    prom = {s["plataforma"]: s["puntaje"] for s in
            ficha["promedio_categoria"]["confiabilidad"]["superficies"]}

    def cifras(p):
        return [s["puntaje"] for ss in m["superficies"].values()
                for s in ss if s["plataforma"] == p]

    perp = [v for v in cifras("perplexity") if v is not None]
    assert len(perp) == 4  # blumar y cermaq-chile sin dato
    assert prom["perplexity"] == pytest.approx(sum(perp) / 4, abs=1e-6)
    chat = cifras("chatgpt")
    assert len(chat) == 6
    assert prom["chatgpt"] == pytest.approx(sum(chat) / 6, abs=1e-6)


def test_sin_ninguna_marca_con_numero_el_promedio_de_la_superficie_es_null():
    st = PanelStoreEstatico({
        "puntajes": [{"brand_id": "a", "category_id": "x", "puntaje": 1.0}],
        "superficies": {"a|x": [{"plataforma": "p", "peso": 1.0,
                                 "puntaje": None}]}})
    assert st.promedio_de_categoria("x")["superficies"] == [
        {"plataforma": "p", "puntaje": None}]


# ── el front ──────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def front(tmp_path_factory, ficha):
    if shutil.which("node") is None:
        if EXIGIR:
            pytest.fail("no hay `node` para ejecutar el front")
        pytest.skip("no hay `node` para ejecutar el front")
    from tests.api.panel.test_front_ejecutado import ARNES, _payload

    carga = _payload()
    carga["confiabilidad"] = {
        "rutas": {"blumar": ("blumar", CAT)},
        "pantallas": {f"/api/marca/blumar?categoria={CAT}": ficha}}
    tmp = tmp_path_factory.mktemp("front_sin_dato") / "carga.json"
    tmp.write_text(json.dumps(carga, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run(["node", str(ARNES), str(tmp)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or "")[-2000:]
    return json.loads(r.stdout)["confiabilidad"]["blumar"]


def test_el_front_dice_sin_dato_en_esa_plataforma_y_dibuja_las_demas(front):
    assert front["sinDatoDeLaTarjeta"] == ["Sin dato en esta plataforma"]
    assert len(front["barrasDeLaTarjeta"]) == 5


def test_en_BigQuery_el_hueco_sale_del_denominador_de_esa_superficie():
    """La forma que devuelve la consulta: `sin_dato` cuenta los NULL de la
    superficie. 6 marcas; perplexity con 2 sin dato → suma / 4."""
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_ficha_c22 import ClienteConFilas

    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 6, "filas": 6,
         "suma": 120.0, "sin_dato": 0},
        {"plataforma": "chatgpt", "peso": 0.3, "marcas": 6, "filas": 6,
         "suma": 60.0, "sin_dato": 0},
        {"plataforma": "perplexity", "peso": 0.05, "marcas": 6, "filas": 6,
         "suma": 40.0, "sin_dato": 2},
        {"plataforma": "claude", "peso": 0.1, "marcas": 6, "filas": 6,
         "suma": None, "sin_dato": 6},
    ])
    p = _sin_ajustes(st.BigQueryPanelStore(c)).promedio_de_categoria("acuicultura")
    assert "COUNTIF(s.puntaje IS NULL)" in c.consultas[0][0]
    assert p == {"marcas": 6, "puntaje": 20.0, "superficies": [
        {"plataforma": "chatgpt", "puntaje": 10.0},
        {"plataforma": "claude", "puntaje": None},
        {"plataforma": "perplexity", "puntaje": 10.0}]}


def test_la_vista_del_promedio_pasa_el_null_de_la_superficie():
    from segunlaia.api.panel import vistas
    v = vistas.promedio_de_dimension({
        "marcas": 2, "puntaje": 5.0,
        "superficies": [{"plataforma": "claude", "puntaje": None},
                        {"plataforma": "chatgpt", "puntaje": 10.0}]})
    assert [s["puntaje"] for s in v["superficies"]] == [None, 10.0]
