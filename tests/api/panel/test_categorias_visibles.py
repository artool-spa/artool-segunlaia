"""La lista de categorías del panel (`/api/categorias` y la grilla) muestra solo
las prioritarias; las demás no se publican (404).

Qué se exige:

* **La constante del panel** (`store.CATEGORIAS_LISTADAS`) es exactamente esa
  lista, en el orden de la grilla (por nombre en pantalla).
* **`/api/categorias` y la grilla traen solo esas** (con sus marcas, podio y
  lista), en ese orden.
* **Una categoría no listada no se publica**: su ficha (`/api/categoria/{id}`),
  la ficha de una marca que solo está en ella y `?categoria=` dan 404.
* **Los chips de una marca solo muestran las listadas**, y desde la grilla la
  marca no cuenta como «en varias» por una categoría no listada.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import store as st
from segunlaia.api.panel import vocabulario
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import CALCULADO_AT, _fila, _verificador_falso

#: Alimentos no se publica por decisión (ver `test_rubro_no_publicado.py`);
#: Isapres toma su lugar.
LISTADAS = {"banca", "afp", "farmacias", "clinicas", "supermercados",
            "tiendas-departamento", "telecomunicaciones", "seguros", "mineria",
            "isapres",
            # Los nueve del 2026-12-03.
            "aerolineas", "courier-logistica", "gas", "distribucion-electrica",
            "estaciones-servicio", "forestal-celulosa", "generacion-electrica",
            "sanitarias", "transmision-electrica",
            # Comercio electrónico, el 2026-12-04.
            "ecommerce"}
NO_LISTADAS = ("combustibles-gas", "universidades",
               "alimentos", "carnes-avicola", "lacteos")


def _filas():
    filas = []
    for i, cid in enumerate(sorted(LISTADAS | set(NO_LISTADAS))):
        filas.append(_fila(f"m-{cid}-1", f"Marca {cid} uno", cid, 80.0 - i, 80.0, 100.0, 1, 2))
        filas.append(_fila(f"m-{cid}-2", f"Marca {cid} dos", cid, 20.0, 20.0, 100.0, 2, 2))
    # Una marca de banca que también compite en una categoría NO listada.
    filas.append(_fila("m-banca-1", "Marca banca uno", "universidades", 55.0,
                       55.0, 100.0, 3, 3))
    return filas


def _cliente(filas=None):
    store = PanelStoreEstatico({"puntajes": filas or _filas()},
                               categorias_listadas=st.CATEGORIAS_LISTADAS)
    app = create_panel_app(store, logos=CatalogoLogos(),
                           token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _en_orden_de_la_grilla(ids):
    return sorted(ids, key=lambda i: (vocabulario.nombre_de_categoria(i) or "", i))


# ── 1 · La constante ──────────────────────────────────────────────────────


def test_la_constante_es_la_lista_de_veinte_en_el_orden_de_la_grilla():
    assert set(st.CATEGORIAS_LISTADAS) == LISTADAS
    assert len(st.CATEGORIAS_LISTADAS) == 20
    assert list(st.CATEGORIAS_LISTADAS) == _en_orden_de_la_grilla(LISTADAS)


def test_alimentos_no_esta_en_la_lista():
    assert not {"alimentos", "carnes-avicola", "lacteos"} & set(st.CATEGORIAS_LISTADAS)


# ── 2 · Lo que se lista ───────────────────────────────────────────────────


def test_el_selector_trae_exactamente_las_listadas_en_orden():
    j = _cliente().get("/api/categorias").json()
    ids = [c["category_id"] for c in j["categorias"]]
    assert ids == list(st.CATEGORIAS_LISTADAS)
    assert {c["category_id"]: c["nombre"] for c in j["categorias"]}[
        "tiendas-departamento"] == vocabulario.nombre_de_categoria(
            "tiendas-departamento")


def test_la_grilla_trae_exactamente_las_tarjetas_listadas_en_orden():
    j = _cliente().get("/api/grilla").json()
    ids = [t["category_id"] for t in j["categorias"]]
    assert ids == list(st.CATEGORIAS_LISTADAS)
    for t in j["categorias"]:
        assert t["marcas"] == 2 or t["category_id"] == "banca"
        assert t["lista"] and t["podio"]


def test_una_categoria_listada_sin_filas_no_inventa_una_tarjeta():
    filas = [f for f in _filas() if f["category_id"] != "mineria"]
    ids = {t["category_id"] for t in _cliente(filas).get("/api/grilla").json()["categorias"]}
    assert ids == LISTADAS - {"mineria"}
    ids2 = {c["category_id"] for c in _cliente(filas).get("/api/categorias").json()["categorias"]}
    assert ids2 == LISTADAS - {"mineria"}


def test_la_procedencia_de_las_cifras_sigue_siendo_la_de_toda_la_corrida():
    """La fecha de cálculo se toma de todas las categorías, también de las que
    no se listan: es la de la corrida, no la de la lista."""
    from datetime import timedelta

    filas = _filas()
    for f in filas:
        f["calculado_at"] = CALCULADO_AT
        if f["category_id"] == "universidades":
            f["calculado_at"] = CALCULADO_AT + timedelta(days=2)
    j = _cliente(filas).get("/api/categorias").json()
    assert j["corrida"]["calculado_at"].startswith("2026-09-21")


# ── 3 · Lo que no se lista no se publica ──────────────────────────────────


@pytest.mark.parametrize("cid", NO_LISTADAS)
def test_la_ficha_de_una_categoria_no_listada_responde_404(cid):
    assert _cliente().get(f"/api/categoria/{cid}").status_code == 404


@pytest.mark.parametrize("cid", NO_LISTADAS)
def test_la_ficha_de_una_marca_de_una_categoria_no_listada_responde_404(cid):
    c = _cliente()
    assert c.get(f"/api/marca/m-{cid}-1").status_code == 404
    assert c.get(f"/api/marca/m-{cid}-1?categoria={cid}").status_code == 404


# ── 4 · Los chips de la marca ─────────────────────────────────────────────


def test_los_chips_de_una_marca_muestran_solo_sus_categorias_listadas():
    c = _cliente()
    r = c.get("/api/marca/m-banca-1").json()
    assert r["category_id"] == "banca"
    assert r.get("categorias_de_la_marca") is None
    assert c.get("/api/marca/m-banca-1?categoria=universidades").status_code == 404


def test_desde_la_grilla_la_marca_no_cuenta_las_categorias_no_listadas():
    j = _cliente().get("/api/grilla").json()
    banca = next(t for t in j["categorias"] if t["category_id"] == "banca")
    m = next(m for m in banca["lista"] if m["brand_id"] == "m-banca-1")
    assert "en_varias_categorias" not in m


# ── 5 · Quién declara la lista ────────────────────────────────────────────


def test_el_almacen_de_produccion_declara_las_listadas_y_el_de_fixtures_ninguna():
    from tests.api.panel.test_alimentos import ClienteConFilas

    assert st.BigQueryPanelStore(ClienteConFilas()).categorias_listadas == (
        st.CATEGORIAS_LISTADAS)
    assert PanelStoreEstatico({"puntajes": []}).categorias_listadas is None


def test_sin_lista_declarada_se_listan_todas_las_categorias():
    store = PanelStoreEstatico({"puntajes": _filas()})
    app = create_panel_app(store, logos=CatalogoLogos(),
                           token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    ids = {x["category_id"] for x in c.get("/api/categorias").json()["categorias"]}
    assert ids == LISTADAS | set(NO_LISTADAS)
    assert {t["category_id"] for t in c.get("/api/grilla").json()["categorias"]} == ids


def test_el_arranque_no_cambia_la_lista_que_declara_el_almacen():
    """El arranque pasa la constante del almacén (sitio público) o `None`
    (hosts con login, ver `por_host.py`): nunca una lista de otro origen. La
    lista editable de producción (`publicados.py`) parte de esa constante y
    solo la leen los stores públicos (`test_rubros_publicados_dinamicos.py`)."""
    import inspect
    import re

    from segunlaia.api.panel import __main__ as arranque

    fuente = inspect.getsource(arranque)
    usos = set(re.findall(r"categorias_listadas=([^,)\n]+)", fuente))
    # `_DE_LA_BASE`: el valor por omisión de `store_de_recomendacion` (las
    # mismas de la visibilidad).
    assert usos == {"categorias_listadas", "_DE_LA_BASE"}, usos
    assert re.findall(r"= _stores\(cli, pin, ([^,)]+)", fuente) == [
        "store_mod.CATEGORIAS_LISTADAS", "None"], (
        "la lista sale de la constante del almacén, no de una variable de entorno")


def test_el_selector_sigue_el_orden_de_la_lista_declarada_y_no_el_del_identificador():
    store = PanelStoreEstatico({"puntajes": _filas()},
                               categorias_listadas=("seguros", "banca", "afp"))
    app = create_panel_app(store, logos=CatalogoLogos(),
                           token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    ids = [x["category_id"] for x in c.get("/api/categorias").json()["categorias"]]
    assert ids == ["seguros", "banca", "afp"]
