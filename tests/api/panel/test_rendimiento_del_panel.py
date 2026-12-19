"""Lo que hace al panel rápido sin cambiar lo que muestra.

* El arranque guarda en caché lo que lee del store (cableado de `construir`).
* Los estáticos llevan su versión en la dirección y se guardan un año; la
  página de entrada no.
* Los bytes de los logos se bajan en segundo plano al arrancar.
* La portada pide categorías y grilla a la vez, y los logos del dorso de las
  tarjetas se piden recién al darlas vuelta (front ejecutado con `node`).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel import app as app_mod
from segunlaia.api.panel import logos_bucket as LB
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, _verificador_falso
from tests.api.panel.test_logos_bucket import (
    BUCKET, NEGRO, ClienteDeStorage, Reloj)
from tests.api.panel.test_medicion_en_pantalla import (
    _StoreDeMentira, _verificador_local)

RAIZ = Path(__file__).resolve().parents[3]
AUTH = {"Authorization": "Bearer token-de-prueba"}


# ── 1 · El arranque cablea la caché ───────────────────────────────────────


class Contado(_StoreDeMentira):
    n = 0

    def ranking(self, *a, **k):
        Contado.n += 1
        return super().ranking(*a, **k)


def _app_del_entorno(**env):
    """`__main__.construir` con un store que cuenta sus consultas."""
    Contado.n = 0
    entorno = {"BRAND_LOGOS": str(RAIZ / "data" / "brand_logos.yaml"),
               "LOGOS_DIR": str(RAIZ / "assets" / "logos"), **env}
    ctx = [mock.patch.dict(os.environ, entorno),
           mock.patch.object(entrada, "BigQueryPanelStore", Contado),
           mock.patch("google.cloud.bigquery.Client", lambda **_k: object())]
    from contextlib import ExitStack

    pila = ExitStack()
    for c in ctx:
        pila.enter_context(c)
    app = entrada.construir(token_verifier=_verificador_local)
    return app, pila


def test_construir_guarda_en_cache_lo_que_lee_la_portada():
    app, pila = _app_del_entorno()
    with pila:
        c = TestClient(app)
        c.headers.update(AUTH)
        assert c.get("/api/grilla").status_code == 200
        n = Contado.n
        assert n >= 1
        for _ in range(3):
            assert c.get("/api/grilla").status_code == 200
        assert Contado.n == n, "la grilla repitió la consulta al store"


def test_los_segundos_de_cache_se_configuran_por_entorno_y_cero_la_apaga():
    app, pila = _app_del_entorno(PANEL_CACHE_SEGUNDOS="0")
    with pila:
        c = TestClient(app)
        c.headers.update(AUTH)
        assert c.get("/api/grilla").status_code == 200
        n = Contado.n
        assert n >= 1
        c.get("/api/grilla")
        assert Contado.n > n


# ── 2 · Cabeceras de caché del navegador ──────────────────────────────────


def _cliente() -> TestClient:
    return TestClient(create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=_verificador_falso))


def test_la_entrada_lleva_la_version_de_app_y_estilos_y_no_se_guarda():
    r = _cliente().get("/panel")
    assert r.headers["cache-control"] == "no-cache"
    for archivo in ("app.js", "styles.css", "rubros.js", "rubros.css", "precarga.js"):
        assert re.search(
            rf'/static/{re.escape(archivo)}\?v=[0-9a-f]{{12}}"', r.text), archivo


def test_la_version_es_la_huella_del_contenido():
    import hashlib

    esperado = hashlib.sha256(
        (app_mod.ESTATICOS / "app.js").read_bytes()).hexdigest()[:12]
    assert app_mod.version_de_estatico("app.js") == esperado
    assert f"/static/app.js?v={esperado}" in _cliente().get("/panel").text


@pytest.mark.parametrize("archivo", ["app.js", "styles.css", "rubros.js", "rubros.css", "precarga.js"])
def test_el_estatico_con_su_version_se_guarda_un_ano(archivo):
    v = app_mod.version_de_estatico(archivo)
    r = _cliente().get(f"/static/{archivo}?v={v}")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("consulta", ["", "?v=otra", "?v="])
def test_el_estatico_sin_la_version_vigente_se_revalida(consulta):
    r = _cliente().get(f"/static/app.js{consulta}")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers.get("etag")


def test_un_despliegue_con_otro_contenido_cambia_la_direccion(tmp_path, monkeypatch):
    for n in ("index.html", "app.js", "styles.css"):
        shutil.copy(app_mod.ESTATICOS / n, tmp_path / n)
    monkeypatch.setattr(app_mod, "ESTATICOS", tmp_path)
    antes = app_mod.index_renderizado()
    (tmp_path / "app.js").write_text("// otra versión\n", encoding="utf-8")
    despues = app_mod.index_renderizado()
    assert antes != despues
    assert re.search(r"app\.js\?v=([0-9a-f]{12})", antes).group(1) != \
        re.search(r"app\.js\?v=([0-9a-f]{12})", despues).group(1)


# ── 3 · El precalentado de logos ──────────────────────────────────────────


def _bucket(n=6, **k):
    cli = ClienteDeStorage({f"m{i}.png": (NEGRO, i + 1) for i in range(n)})
    return cli, LB.LogosDelBucket(cli, BUCKET, reloj=Reloj(), **k)


def test_precalentar_baja_todos_los_logos_a_memoria_una_vez():
    cli, b = _bucket()
    assert b.precalentar() == 6
    assert sorted(cli.descargas) == sorted(f"logos/m{i}.png" for i in range(6))
    for i in range(6):
        assert b.bytes(f"m{i}.png") == NEGRO
    assert len(cli.descargas) == 6          # ya estaban: ninguna descarga más


def test_precalentar_no_bloquea_al_que_llama_y_el_logo_pedido_antes_igual_sale():
    cli, b = _bucket(3)
    soltar = threading.Event()
    original = cli.bucket

    def lento(nombre):
        soltar.wait(5)
        return original(nombre)

    cli.bucket = lento
    t0 = time.monotonic()
    hilo = b.precalentar_en_segundo_plano()
    assert time.monotonic() - t0 < 1.0 and hilo.is_alive()
    soltar.set()
    hilo.join(5)
    assert not hilo.is_alive() and b.bytes("m0.png") == NEGRO


def test_si_el_bucket_falla_el_precalentado_no_levanta():
    cli, b = _bucket()
    cli.falla_la_descarga = True
    assert b.precalentar() == 0
    cli2, b2 = _bucket()
    b2.cantidad()
    cli2.falla_el_listado = True
    b2._copia = None            # sin copia ni listado
    assert b2.precalentar() == 0


def test_si_ni_el_listado_se_puede_leer_el_precalentado_no_levanta():
    _, b = _bucket()

    def roto():
        raise RuntimeError("sin listado")

    b._indice = roto
    assert b.precalentar() == 0


def test_el_arranque_lanza_el_precalentado_y_no_espera_a_las_descargas():
    cli = ClienteDeStorage({f"m{i}.png": (NEGRO, i + 1) for i in range(4)})
    soltar = threading.Event()
    original = cli.bucket
    cli.bucket = lambda n: (soltar.wait(5), original(n))[1]
    t0 = time.monotonic()
    b = entrada.logos_del_bucket_del_entorno(
        {"BUCKET_DE_LOGOS": BUCKET}, cliente=lambda: cli)
    assert time.monotonic() - t0 < 1.0, "el arranque esperó las descargas"
    assert b is not None
    soltar.set()
    for _ in range(100):
        if len(cli.descargas) == 4:
            break
        time.sleep(0.02)
    assert len(cli.descargas) == 4


def test_el_arranque_lista_el_bucket_el_mismo_sin_depender_del_precalentado(monkeypatch):
    monkeypatch.setattr(LB.LogosDelBucket, "precalentar_en_segundo_plano",
                        lambda self: None)
    cli = ClienteDeStorage({"a.png": (NEGRO, 1)})
    entrada.logos_del_bucket_del_entorno(
        {"BUCKET_DE_LOGOS": BUCKET}, cliente=lambda: cli)
    assert cli.listados == 1


def test_el_arranque_sigue_si_el_precalentado_revienta(capsys):
    cli = ClienteDeStorage({"a.png": (NEGRO, 1)})
    cli.falla_la_descarga = True
    b = entrada.logos_del_bucket_del_entorno(
        {"BUCKET_DE_LOGOS": BUCKET}, cliente=lambda: cli)
    assert b is not None and b.objeto("a.png")


# ── 4 · La pantalla ───────────────────────────────────────────────────────

ARNES = Path(__file__).parent / "rendimiento_arnes.mjs"


@pytest.fixture(scope="module")
def pantalla(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        motivo = "no hay `node` para ejecutar el front"
        if os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir":
            pytest.fail(motivo)
        pytest.skip(motivo)
    from tests.api.panel.test_front_ejecutado import _payload

    t = _payload()["tarjetas"]["normal"]
    rubro = {"category_id": t["category_id"], "nombre": t["categoria"]["nombre"], "respuestas": 10,
             "marcas": [{"brand_id": m["brand_id"], "nombre": m["nombre"], "visibilidad": 50.0,
                         "confiabilidad": None, "recomendacion": None, "puesto": 1} for m in t["lista"]]}
    f = tmp_path_factory.mktemp("rend") / "entrada.json"
    f.write_text(json.dumps({"rubro": rubro}), encoding="utf-8")
    r = subprocess.run(["node", str(ARNES), str(f)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_la_portada_pide_categorias_y_rubros_antes_de_que_responda_ninguna(pantalla):
    assert pantalla["paralelo"]["antesDeSoltar"] == [
        "/api/categorias", "/api/categorias/orden"]


def test_la_portada_pide_los_rubros_una_sola_vez_y_se_pinta(pantalla):
    p = pantalla["paralelo"]
    assert p["total"].count("/api/categorias/orden") == 1
    assert p["total"].count("/api/categorias") == 1
    assert "3 marcas" in p["vista"] and "No se pudo cargar" not in p["vista"]


def test_si_los_rubros_de_antemano_fallan_se_vuelven_a_pedir_y_se_pinta(pantalla):
    g = pantalla["grillaFalla"]
    assert g["total"].count("/api/categorias/orden") == 2
    assert "3 marcas" in g["vista"] and "No se pudo cargar" not in g["vista"]


def test_si_fallan_las_categorias_el_mensaje_es_el_de_siempre(pantalla):
    assert pantalla["categoriasFallan"]["vista"] == "No se pudo cargar: Error 500"


def test_una_ficha_de_marca_no_pide_los_rubros(pantalla):
    assert "/api/categorias/orden" not in pantalla["fichaSinGrilla"]["total"]
