"""La ficha de marca pide sus consultas A LA VEZ, no una tras otra.

Medido el 2026-11-26 contra producción (`scripts/medir_ficha_en_frio.py`):
`/api/marca/<id>` hacía 17 consultas en serie, unos 8 s en frío. Las que
dependen solo de (marca, categoría) no se esperan entre sí. Aquí cada
consulta del store tarda `ESPERA` segundos y se cuenta cuántas hay en vuelo
al mismo tiempo: en serie nunca pasa de 1.

Y el paralelo no cambia lo que se responde: la misma ficha que con un solo
hilo.

Sin BigQuery.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import app as app_mod
from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_panel import _verificador_falso

ESPERA = 0.05

#: Lo que la ficha y la zona cualitativa leen por marca. `ranking` sin
#: argumentos (la grilla, el universo) no se cuenta: es global y ya está
#: cargado cuando se abre una ficha.
POR_MARCA = frozenset({
    "marca", "superficies", "apertura_por_reactivo", "categorias_de_marca",
    "promedio_de_categoria", "conteo_de_confiabilidad",
    "conteo_de_recomendacion", "extraccion_de_marca", "preguntas_de_conviene"})


class EnVuelo:
    def __init__(self) -> None:
        self._candado = threading.Lock()
        self.ahora = 0
        self.maximo = 0
        self.medir = False
        #: También la grilla (`ranking()` sin categoría): para la página de
        #: rubros, que no lee nada por marca.
        self.global_ = False

    def __enter__(self):
        with self._candado:
            self.ahora += 1
            self.maximo = max(self.maximo, self.ahora)

    def __exit__(self, *exc):
        with self._candado:
            self.ahora -= 1


class Lento:
    """Un store que tarda `ESPERA` en cada consulta por marca y anota cuántas
    hay en vuelo a la vez (`EnVuelo`, compartido entre las tres dimensiones)."""

    def __init__(self, store, vuelo: EnVuelo) -> None:
        self._store = store
        self._vuelo = vuelo

    def __getattr__(self, nombre):
        destino = getattr(self._store, nombre)
        if not callable(destino):
            return destino
        es_por_marca = nombre in POR_MARCA

        def llamar(*a, **k):
            es_ranking = nombre == "ranking"
            if not self._vuelo.medir or not (es_por_marca or (
                    es_ranking and (self._vuelo.global_ or (a and a[0])))):
                return destino(*a, **k)
            with self._vuelo:
                time.sleep(ESPERA)
                return destino(*a, **k)
        return llamar


def _signo(dimension, puntajes):
    return PanelStoreEstatico({"puntajes": [
        {**f, "dimension": dimension, "puntaje": puntajes[(f["brand_id"], f["category_id"])]}
        for f in G.filas() if (f["brand_id"], f["category_id"]) in puntajes]})


def _cliente(vuelo: EnVuelo) -> TestClient:
    conf = _signo("confiabilidad", {("a", "c1"): 30.0, ("b", "c1"): 10.0})
    rec = _signo("recomendacion_espontanea", {("a", "c1"): 50.0, ("b", "c1"): -10.0})
    app = create_panel_app(
        Lento(PanelStoreEstatico(G.datos()), vuelo), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_confiabilidad=Lento(conf, vuelo),
        store_recomendacion=Lento(rec, vuelo),
        resolutor=resolutor_del_equipo_y_altas(()))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _pedir(ruta: str) -> tuple[int, dict, EnVuelo]:
    vuelo = EnVuelo()
    c = _cliente(vuelo)
    if ruta.startswith("/api/categorias/orden"):
        vuelo.global_ = True                # en frío: es lo que se mide
    else:
        c.get("/api/categorias/orden")      # lo global, ya cargado
    vuelo.medir = True
    r = c.get(ruta)
    return r.status_code, r.json(), vuelo


def test_la_ficha_lanza_a_la_vez_las_consultas_que_no_dependen_entre_si():
    estado, _ficha, vuelo = _pedir("/api/marca/a")
    assert estado == 200
    # Con Confiabilidad y Recomendación son 15 consultas que solo dependen de
    # (marca, categoría). En serie nunca hay más de una en vuelo.
    assert vuelo.maximo >= 10, (
        f"la ficha tuvo como mucho {vuelo.maximo} consulta(s) en vuelo: las "
        "consultas que dependen solo de (marca, categoría) deben ir a la vez, "
        "no una tras otra (en serie, la ficha en frío tardaba ~8 s)")


def test_la_zona_cualitativa_no_espera_la_extraccion_para_pedir_lo_demas():
    estado, _z, vuelo = _pedir("/api/marca/a/cualitativa")
    assert estado == 200
    assert vuelo.maximo >= 2, (
        "las preguntas de «conviene» deben pedirse a la vez que la extracción")


def test_la_pagina_de_rubros_lee_las_tres_dimensiones_a_la_vez():
    estado, _p, vuelo = _pedir("/api/categorias/orden")
    assert estado == 200
    # Las lecturas de la grilla de las tres dimensiones. En serie, una a la
    # vez y varios segundos en producción.
    assert vuelo.maximo >= 3, (
        f"la página de rubros tuvo como mucho {vuelo.maximo} consulta(s) en "
        "vuelo: las tres dimensiones y las marcas ocultas no dependen entre sí")


@pytest.mark.parametrize("ruta", [
    "/api/marca/a", "/api/marca/b?categoria=c1", "/api/marca/b?categoria=c2",
    "/api/marca/a/cualitativa", "/api/categorias/orden",
    "/api/categorias/orden?categoria=c1"])
def test_en_paralelo_la_respuesta_es_la_misma_que_con_un_solo_hilo(
        ruta, monkeypatch):
    _e, en_paralelo, _v = _pedir(ruta)
    monkeypatch.setattr(app_mod, "_HILOS_DE_LA_FICHA",
                        ThreadPoolExecutor(max_workers=1))
    monkeypatch.setattr(app_mod, "HILOS_DE_LAS_OCULTAS", 1)
    _e, en_serie, vuelo = _pedir(ruta)
    # Un hilo del grupo más el de la petición (la comparada, las ocultas).
    assert vuelo.maximo <= 2
    assert en_paralelo == en_serie


def test_un_error_de_una_consulta_de_la_ficha_llega_a_la_respuesta():
    class Roto(PanelStoreEstatico):
        def conteo_de_confiabilidad(self, *a, **k):
            raise RuntimeError("BigQuery no respondió")

    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_confiabilidad=Roto({"puntajes": []}),
        resolutor=resolutor_del_equipo_y_altas(()))
    c = TestClient(app, raise_server_exceptions=False)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    assert c.get("/api/marca/a").status_code == 500


def test_un_error_de_una_dimension_en_la_pagina_de_rubros_llega_a_la_respuesta():
    class Roto(PanelStoreEstatico):
        def ranking(self, *a, **k):
            raise RuntimeError("BigQuery no respondió")

    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_confiabilidad=Roto({"puntajes": []}),
        store_recomendacion=PanelStoreEstatico({"puntajes": []}),
        resolutor=resolutor_del_equipo_y_altas(()))
    c = TestClient(app, raise_server_exceptions=False)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    assert c.get("/api/categorias/orden").status_code == 500


class _ClienteBQ:
    """Anota cuántos jobs hay lanzados y sin esperar a la vez."""

    def __init__(self) -> None:
        self.consultas: list[str] = []
        self.abiertos = 0
        self.maximo = 0

    def query(self, sql, job_config=None):
        self.consultas.append(sql)
        self.abiertos += 1
        self.maximo = max(self.maximo, self.abiertos)
        cliente = self

        class _Job:
            def result(self, timeout=None):
                cliente.abiertos -= 1
                return []
        return _Job()


def test_la_extraccion_lanza_sus_dos_consultas_antes_de_esperar_la_primera():
    cli = _ClienteBQ()
    s = st.BigQueryPanelStore(cli)
    assert s.extraccion_de_marca("a") == ([], [])
    # En orden: respuestas y después ítems (`test_cualitativa_ruta.py`).
    assert [st.TABLA_EXTRACCION_RESPUESTAS in cli.consultas[0],
            st.TABLA_EXTRACCION_ITEMS in cli.consultas[1]] == [True, True]
    assert cli.maximo == 2, (
        "las dos tablas de la extracción no dependen entre sí: el segundo job "
        "se lanza antes de esperar el primero")


class _ClienteConFila(_ClienteBQ):
    """Como `_ClienteBQ`, pero cada job tarda `ESPERA` y trae una fila."""

    def query(self, sql, job_config=None):
        job = super().query(sql, job_config)
        cerrar = job.result

        def result(timeout=None):
            time.sleep(ESPERA)
            cerrar(timeout)
            return [{"category_id": "c1", "brand_id": "a", "puntaje": 1.0}]
        job.result = result
        return job


def test_las_marcas_sin_menciones_se_cargan_una_vez_aunque_las_pidan_juntos():
    cli = _ClienteConFila()
    s = st.BigQueryPanelStore(cli)
    with ThreadPoolExecutor(max_workers=6) as ex:
        ajustes = list(ex.map(lambda _i: s._ajustes_sin_menciones(), range(6)))
    assert all(a == ajustes[0] for a in ajustes)
    assert len(cli.consultas) == 2, (
        f"{len(cli.consultas)} consultas: con la página y la ficha en paralelo, "
        "varios hilos piden a la vez las marcas sin menciones y la carga debe "
        "hacerse una sola vez (son dos consultas)")
    assert cli.maximo == 2, "sus dos consultas se lanzan antes de esperar la primera"
