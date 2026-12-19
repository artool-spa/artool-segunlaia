"""Los hosts con login ven todas las categorías y los grupos; el sitio público,
solo las listadas (`por_host.py`).

Qué se exige, sobre el panel que arma `__main__.construir` (el cableado real,
con el store de BigQuery reemplazado por uno en memoria):

* **Sitio público** (`PORTADA_PUBLICA_HOSTS`): con y sin credencial de
  Artool, la grilla trae exactamente las categorías de
  `CATEGORIAS_LISTADAS`; toda ruta pedida con una categoría, una marca o un
  grupo no publicado responde 404, y no aparece ningún grupo.
* **Host con login:** una cuenta de la organización y una cuenta de fuera con el rol
  `panel` ven las mismas categorías (todas)
  y los mismos grupos; la de fuera no ve la zona privada. Sin sesión, 401.
* **Caché:** lo calculado para un host no se sirve en el otro, en ningún
  orden; las lecturas del sitio público se guardan en cachés compartidas y
  las del host con login no.
* **El despachador:** elige por `Host` con la regla de la portada, y la
  aplicación interna rechaza el host público aunque le llegue.
"""
from __future__ import annotations

import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel import store as st
from segunlaia.api.panel.por_host import PanelPorHost
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel import test_ficha_c22 as FC
from tests.api.panel import test_modo_publico as MP
from tests.api.panel import test_rubro_no_publicado as RNP
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_panel import _fila

RAIZ = Path(__file__).resolve().parents[3]
PUBLICO = "segunlaia.mi-dominio.example"
INTERNO = "v2.segunlaia.mi-dominio.example"
EXTERNA = "analista-1@cliente.cl"
TOKENS = {
    "tok-artool": {"email": "miembro-1@ejemplo.org", "email_verified": True},
    "tok-externa": {"email": EXTERNA, "email_verified": True},
}


def _verificador(token: str) -> dict:
    if token not in TOKENS:
        raise ValueError("token inválido")
    return TOKENS[token]


def _filas() -> list[dict]:
    """Las del test de rubros no publicados, más una marca en cada categoría
    listada que no tenía filas: así «exactamente las listadas» se puede
    afirmar contra la lista entera."""
    filas = RNP._filas()
    con_filas = {f["category_id"] for f in filas}
    for i, cid in enumerate(c for c in st.CATEGORIAS_LISTADAS if c not in con_filas):
        filas.append(_fila(f"x{i}", f"Marca {cid}", cid, 50.0, 50.0, 100.0, 1, 1))
    return filas


DATOS_RUBROS = {
    "puntajes": _filas(), "respuesta_por_id": RNP.RESPUESTAS,
    "respuestas": {f"{b}|chatgpt": [RNP.RESPUESTAS[RNP.RID_RUBRO]]
                   for b in ("a1", "c1", "k1")},
}
#: Lo que se ve en un host con login: todo menos lo no listado.
TODAS = {f["category_id"] for f in DATOS_RUBROS["puntajes"]}
NO_PUBLICADAS = TODAS - set(st.CATEGORIAS_LISTADAS)


def _store_falso(datos, consultas: list | None = None, creados: list | None = None):
    """El store de BigQuery, con su firma, sobre `datos` en memoria. Guarda
    en `consultas` cada `ranking` con la lista que tenía quien lo atendió, y
    en `creados` la dimensión y la lista de cada store que se construye."""

    class Falso(PanelStoreEstatico):
        def __init__(self, _client, *, categorias_listadas=st.CATEGORIAS_LISTADAS,
                     dimension="visibilidad", escenario_pesos=st.ESCENARIO_PESOS,
                     confianza_umbral=st.CONFIANZA_UMBRAL, run_id=None, **_kw):
            super().__init__(datos, run_id=run_id,
                             categorias_listadas=categorias_listadas)
            if creados is not None:
                creados.append((dimension, categorias_listadas))
            self.dimension = dimension
            self.escenario_pesos = escenario_pesos
            self.confianza_umbral = confianza_umbral
            self.matcher_version = _kw.get("matcher_version")
            self.supresiones_version = _kw.get("supresiones_version")

        def ranking(self, *a, **k):
            if consultas is not None:
                consultas.append(self.categorias_listadas)
            return super().ranking(*a, **k)

    return Falso


@contextmanager
def _panel(datos=DATOS_RUBROS, jer=RNP.JER, consultas=None, creados=None, **env):
    """`__main__.construir` con el host público `PUBLICO`, una cuenta de fuera
    con el rol `panel` y `datos` en lugar de BigQuery."""
    entorno = {"BRAND_LOGOS": str(RAIZ / "data" / "brand_logos.yaml"),
               "LOGOS_DIR": str(RAIZ / "assets" / "logos"),
               "PORTADA_PUBLICA_HOSTS": PUBLICO, **env}
    with ExitStack() as pila:
        pila.enter_context(mock.patch.dict(os.environ, entorno))
        pila.enter_context(mock.patch.object(
            entrada, "BigQueryPanelStore", _store_falso(datos, consultas, creados)))
        pila.enter_context(mock.patch("google.cloud.bigquery.Client",
                                      lambda **_k: object()))
        pila.enter_context(mock.patch.object(
            entrada.Jerarquia, "desde_yaml", classmethod(lambda cls, *_a: jer)))
        pila.enter_context(mock.patch.object(
            entrada, "resolutor_de_roles",
            lambda env, tv=None: resolutor_del_equipo_y_altas([EXTERNA])))
        yield entrada.construir(token_verifier=_verificador)


def _en(panel, host, token=None) -> TestClient:
    c = TestClient(panel, base_url=f"https://{host}")
    if token:
        c.headers.update({"Authorization": f"Bearer {token}"})
    return c


def _grilla(c) -> set[str]:
    r = c.get("/api/grilla")
    assert r.status_code == 200, r.text
    return {t["category_id"] for t in r.json()["categorias"]}


def _ids_de_categorias(c) -> set[str]:
    return {x["category_id"] for x in c.get("/api/categorias").json()["categorias"]}


GRUPOS = ("agro", "pep", "gk", "msf")


# ── 1 · El sitio público: las listadas, sin grupos ────────────────────────


def test_el_fixture_tiene_categorias_de_los_dos_lados():
    """Sin esto, «exactamente las listadas» y «todas» serían la misma cifra."""
    assert set(st.CATEGORIAS_LISTADAS) < TODAS
    assert NO_PUBLICADAS >= {"construccion", "alimentos", "carnes-avicola"}


@pytest.mark.parametrize("token", [None, "tok-artool"], ids=["anonimo", "artool"])
def test_el_sitio_publico_lista_exactamente_las_categorias_listadas(token):
    with _panel() as panel:
        c = _en(panel, PUBLICO, token)
        assert _grilla(c) == set(st.CATEGORIAS_LISTADAS), (
            "el sitio público lista solo `CATEGORIAS_LISTADAS`, con sesión o sin ella")
        assert _ids_de_categorias(c) == set(st.CATEGORIAS_LISTADAS)
        orden = c.get("/api/categorias/orden").json()
        assert {x["category_id"] for x in orden["categorias"]} == set(st.CATEGORIAS_LISTADAS)


RUTAS_CON_CATEGORIA = (
    "/api/categoria/{c}", "/api/categorias/orden?categoria={c}",
    "/api/marca/mix?categoria={c}", "/api/marca/mix/cartera?categoria={c}",
    "/api/marca/mix/cartera/fuentes?categoria={c}",
    "/api/marca/mix/cualitativa?categoria={c}",
    "/api/marca/mix/respuestas/opciones?categoria={c}",
)


@pytest.mark.parametrize("token", [None, "tok-artool"], ids=["anonimo", "artool"])
def test_en_el_sitio_publico_toda_ruta_con_una_categoria_no_publicada_es_404(token):
    with _panel() as panel:
        c = _en(panel, PUBLICO, token)
        for cid in sorted(NO_PUBLICADAS | set(RNP.PARTES)):
            for ruta in RUTAS_CON_CATEGORIA:
                url = ruta.format(c=cid)
                assert c.get(url).status_code == 404, f"{url} se sirvió en el sitio público"


@pytest.mark.parametrize("token", [None, "tok-artool"], ids=["anonimo", "artool"])
def test_en_el_sitio_publico_toda_ruta_de_una_marca_no_publicada_es_404(token):
    with _panel() as panel:
        c = _en(panel, PUBLICO, token)
        for bid in ("a1", "c1", "k1", "huerfana"):
            for ruta in RNP.RUTAS_DE_MARCA:
                url = ruta.format(b=bid)
                assert c.get(url).status_code == 404, f"{url} se sirvió en el sitio público"
        assert c.get(f"/api/respuesta/{RNP.RID_MARCA_S1}?marca=k1").status_code == 404
        for rid in (RNP.RID_RUBRO, RNP.RID_MARCA_K1):
            assert c.get(f"/api/respuesta/{rid}").status_code == 404


@pytest.mark.parametrize("token", [None, "tok-artool"], ids=["anonimo", "artool"])
def test_en_el_sitio_publico_ningun_grupo_aparece(token):
    with _panel() as panel:
        c = _en(panel, PUBLICO, token)
        for grupo in GRUPOS:
            for ruta in RNP.RUTAS_DE_GRUPO:
                url = ruta.format(b=grupo)
                assert c.get(url).status_code == 404, f"{url} se sirvió en el sitio público"
        f = c.get("/api/marca/s1").json()
        assert "grupo" not in f and f["jerarquia"] == {"madre": None, "hijas": []}
        assert c.get("/api/marca/s2").json()["jerarquia"]["madre"] is None


# ── 2 · Los hosts con login: todo, con grupos ─────────────────────────────


@pytest.mark.parametrize("token", ["tok-artool", "tok-externa"], ids=["artool", "externa"])
def test_con_login_toda_sesion_ve_todas_las_categorias(token):
    with _panel() as panel:
        c = _en(panel, INTERNO, token)
        assert _grilla(c) == TODAS, "en un host con login se ven todas las categorías"
        assert _ids_de_categorias(c) == TODAS
        for cid in sorted(NO_PUBLICADAS):
            assert c.get(f"/api/categoria/{cid}").status_code == 200, cid
        for bid in ("a1", "c1", "k1"):
            assert c.get(f"/api/marca/{bid}").status_code == 200, bid
        # Una respuesta de rubro de Alimentos (la de marca de `k1` es de una
        # pregunta privada: 403 para la de fuera, por la zona privada).
        assert c.get(f"/api/respuesta/{RNP.RID_RUBRO}").status_code == 200


@pytest.mark.parametrize("token", ["tok-artool", "tok-externa"], ids=["artool", "externa"])
def test_con_login_toda_sesion_ve_los_grupos(token):
    with _panel() as panel:
        c = _en(panel, INTERNO, token)
        for grupo in GRUPOS:
            assert c.get(f"/api/marca/{grupo}").status_code == 200, grupo
        f = c.get("/api/marca/s1").json()
        assert "grupo" in f, "la madre trae su bloque de grupo"
        assert [h["brand_id"] for h in f["jerarquia"]["hijas"]] == ["s2"]
        assert c.get("/api/marca/s2").json()["jerarquia"]["madre"]["brand_id"] == "s1"


def test_la_cuenta_de_fuera_ve_lo_mismo_que_la_de_artool():
    with _panel() as panel:
        artool, externa = _en(panel, INTERNO, "tok-artool"), _en(panel, INTERNO, "tok-externa")
        assert artool.get("/api/grilla").json() == externa.get("/api/grilla").json()
        assert artool.get("/api/marca/agro").json() == externa.get("/api/marca/agro").json()


def test_con_login_sin_sesion_es_401():
    with _panel() as panel:
        c = _en(panel, INTERNO)
        for url in ("/api/grilla", "/api/categorias", "/api/categoria/construccion",
                    "/api/marca/agro"):
            assert c.get(url).status_code == 401, url


def test_una_cuenta_de_fuera_sin_alta_no_entra():
    TOKENS["tok-sin-alta"] = {"email": "otro@cliente.cl", "email_verified": True}
    try:
        with _panel() as panel:
            assert _en(panel, INTERNO, "tok-sin-alta").get("/api/grilla").status_code == 403
    finally:
        del TOKENS["tok-sin-alta"]


def test_la_cuenta_de_fuera_no_ve_la_zona_privada():
    with _panel(datos=MP._datos(), jer=G.jerarquia()) as panel:
        externa = _en(panel, INTERNO, "tok-externa")
        artool = _en(panel, INTERNO, "tok-artool")
        assert externa.get(f"/api/respuesta/{FC.RID_MARCA}").status_code == 200
        assert externa.get(f"/api/respuesta/{FC.RID_PRIVADA}").status_code == 403
        j = externa.get("/api/marca/a/cualitativa").json()
        assert "publica" in j and "privada" not in j
        # El control: la misma ruta, con una cuenta de la organización, sí la trae.
        assert artool.get(f"/api/respuesta/{FC.RID_PRIVADA}").status_code == 200
        assert "privada" in artool.get("/api/marca/a/cualitativa").json()


def test_cada_dimension_lleva_la_lista_en_el_sitio_publico_y_ninguna_con_login():
    """Visibilidad, Confiabilidad y Recomendación: tres stores por aplicación.
    Uno solo con la lista equivocada filtra (o recorta) esa dimensión."""
    creados: list = []
    with _panel(creados=creados):
        pass
    dimensiones = {d for d, _ in creados}
    assert dimensiones == {"visibilidad", "confiabilidad", st.DIMENSION_RECOMENDACION}
    assert sorted(creados, key=repr) == sorted(
        [(d, st.CATEGORIAS_LISTADAS) for d in dimensiones]
        + [(d, None) for d in dimensiones], key=repr)


# ── 3 · La caché ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("primero", [INTERNO, PUBLICO])
def test_lo_calculado_para_un_host_no_se_sirve_en_el_otro(primero):
    """Con la caché del store encendida (la de producción) y en los dos
    órdenes: cada host recibe lo suyo aunque el otro lo haya pedido antes."""
    consultas: list = []
    with _panel(consultas=consultas, PANEL_CACHE_SEGUNDOS="3600") as panel:
        clientes = {PUBLICO: _en(panel, PUBLICO), INTERNO: _en(panel, INTERNO, "tok-artool")}
        esperado = {PUBLICO: set(st.CATEGORIAS_LISTADAS), INTERNO: TODAS}
        otro = PUBLICO if primero == INTERNO else INTERNO
        for host in (primero, otro, primero, otro):
            assert _grilla(clientes[host]) == esperado[host], host
            assert (clientes[host].get("/api/categoria/construccion").status_code
                    == (404 if host == PUBLICO else 200)), host
        # Cada host consultó con su lista: nada salió de la caché del otro.
        assert set(consultas) == {st.CATEGORIAS_LISTADAS, None}


def test_las_lecturas_del_sitio_publico_se_guardan_en_cache_compartida_y_las_otras_no():
    with _panel() as panel:
        pub = _en(panel, PUBLICO).get("/api/grilla")
        assert pub.headers["cache-control"] == "public, max-age=300"
        for token in ("tok-artool", "tok-externa"):
            r = _en(panel, INTERNO, token).get("/api/grilla")
            assert r.status_code == 200
            assert "public" not in r.headers["cache-control"]
            assert "private" in r.headers["cache-control"], (
                "lo de un host con login no lo guarda ninguna caché compartida")


# ── 4 · El despachador ────────────────────────────────────────────────────


@pytest.mark.parametrize("host,cual", [
    (PUBLICO, "publica"), ("SEGUNLAIA.mi-dominio.example", "publica"), (f"{PUBLICO}:443", "publica"),
    (INTERNO, "interna"), ("segunlaia-panel-abc-tl.a.run.app", "interna"),
    (f"{PUBLICO}.evil.cl", "interna"), (None, "interna")])
def test_el_despachador_elige_por_host(host, cual):
    p = PanelPorHost(publica="publica", interna="interna", hosts_publicos=frozenset({PUBLICO}))
    assert p.aplicacion_para(host) == cual


def test_sin_hosts_publicos_todo_va_a_la_interna():
    p = PanelPorHost(publica="publica", interna="interna", hosts_publicos=frozenset())
    assert p.aplicacion_para(PUBLICO) == "interna"


def test_la_aplicacion_interna_rechaza_el_host_publico():
    """Si el despachador se equivocara, la aplicación con todas las categorías
    no atiende al sitio público."""
    with _panel() as panel:
        c = TestClient(panel.interna, base_url=f"https://{PUBLICO}")
        for url in ("/api/grilla", "/api/categoria/construccion", "/"):
            r = c.get(url)
            assert r.status_code == 421, url
            assert "construccion" not in r.text


def test_ninguna_de_las_dos_registra_tareas_de_arranque():
    """El despachador contesta el `lifespan` por las dos: si alguna registrara
    tareas de arranque o de cierre, no correrían."""
    with _panel() as panel:
        for app in (panel.publica, panel.interna):
            assert not app.router.on_startup and not app.router.on_shutdown
        with TestClient(panel, base_url=f"https://{INTERNO}") as c:
            assert c.get("/health").status_code == 200
