"""El panel sin sesión en el host público (`PORTADA_PUBLICA_HOSTS`).

Criterios de la auditoría (2026-11-24):

1. Lista cerrada de hosts que falla cerrada: un host que no está (la vista
   previa, `*.run.app`, uno parecido, un `X-Forwarded-Host` falso) pide login.
2. El anónimo es una cuenta de FUERA: nada de la zona privada (preguntas
   privadas 404, respuesta privada 403, cualitativa sin `privada`,
   validación sin veredicto).
3. Lista EXPLÍCITA de rutas abiertas (`RUTAS_ABIERTAS`), con un test que
   recorre `app.routes`: una ruta nueva nace con login.
4. `POST /api/feedback` exige login también en el host público.
7. En una ruta abierta, un Authorization basura no se verifica.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import app as app_mod
from segunlaia.api.panel.app import RUTAS_ABIERTAS, create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel import datos_respuestas as DR
from tests.api.panel import test_cualitativa_ruta as CQ
from tests.api.panel import test_ficha_c22 as FC
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

PUBLICO = "segunlaia.mi-dominio.example"
CERRADOS = ["v2.segunlaia.mi-dominio.example", "previa.segunlaia.mi-dominio.example",
            "segunlaia-panel-abc123-tl.a.run.app", "segunlaia.mi-dominio.example.evil.cl",
            "testserver"]

#: Cada ruta abierta con un ejemplo que responde 200 con los datos de abajo.
EJEMPLOS = {
    "/api/grilla": "/api/grilla",
    "/api/categorias": "/api/categorias",
    "/api/categorias/orden": "/api/categorias/orden",
    "/api/categoria/{category_id}": "/api/categoria/c1",
    "/api/marca/{brand_id}": "/api/marca/a",
    "/api/marca/{brand_id}/fuentes": "/api/marca/a/fuentes",
    "/api/marca/{brand_id}/cartera": "/api/marca/a/cartera",
    "/api/marca/{brand_id}/cartera/fuentes": "/api/marca/a/cartera/fuentes",
    "/api/marca/{brand_id}/cualitativa": "/api/marca/a/cualitativa",
    "/api/marca/{brand_id}/superficie/{plataforma}": "/api/marca/a/superficie/chatgpt",
    "/api/marca/{brand_id}/respuestas/opciones": "/api/marca/a/respuestas/opciones",
    "/api/marca/{brand_id}/respuestas":
        "/api/marca/a/respuestas?plataforma=chatgpt&pregunta=1.1",
    "/api/respuesta/{response_id}": f"/api/respuesta/{FC.RID_MARCA}",
    "/api/foto-lugar/{data_cid}": "/api/foto-lugar/0x1:0x2",
}


def _datos():
    d = FC._datos_respuesta()
    d["extraccion"] = CQ._datos()["extraccion"]
    return d


class _NoVerificar:
    """El verificador de tokens: en una ruta abierta no se llama nunca."""

    def __init__(self):
        self.llamadas = []

    def __call__(self, token):
        self.llamadas.append(token)
        if token == "token-de-prueba":
            return {"email": "miembro-1@ejemplo.org", "email_verified": True}
        raise ValueError("token inválido")


def _app(datos=None, verificador=None, **kw):
    from segunlaia.api.panel import origenes as O
    kw.setdefault("oficiales", O.OficialesEnCache(lambda: []))
    return create_panel_app(
        PanelStoreEstatico(datos or _datos()), logos=CatalogoLogos(),
        token_verifier=verificador or _NoVerificar(), jerarquia=G.jerarquia(),
        resolutor=resolutor_del_equipo_y_altas([]),
        hosts_portada_publica=[PUBLICO], **kw)


def _en(app, host):
    return TestClient(app, base_url=f"https://{host}")


# ── 3 · La lista de rutas abiertas es explícita ──────────────────────────


def _rutas_api(app) -> set[tuple[str, str]]:
    """Las rutas de /api, de `app.openapi()["paths"]`: FastAPI no aplana los
    routers incluidos en `app.routes` (ver el docstring de `app.py`)."""
    rutas = {(m.upper(), p) for p, ops in app.openapi()["paths"].items()
             if p.startswith("/api/") for m in ops}
    assert rutas, "no se encontró ni una ruta: el recorrido está roto"
    return rutas


def test_cada_ruta_abierta_existe_y_es_una_lectura() -> None:
    rutas = _rutas_api(_app())
    assert RUTAS_ABIERTAS <= rutas, RUTAS_ABIERTAS - rutas
    assert all(m == "GET" for m, _ in RUTAS_ABIERTAS)


def test_toda_ruta_de_la_api_esta_decidida() -> None:
    """Una ruta nueva bajo /api NO nace pública: si alguien la agrega, este
    test lo obliga a decidir y escribirla en una de las dos listas."""
    con_login = {("POST", "/api/feedback"), ("GET", "/api/validacion")}
    assert _rutas_api(_app()) == RUTAS_ABIERTAS | con_login


def test_los_ejemplos_cubren_todas_las_rutas_abiertas() -> None:
    assert {p for _, p in RUTAS_ABIERTAS} == set(EJEMPLOS)


# ── 1 y 2 · Lecturas sin sesión solo en el host público ──────────────────


@pytest.mark.parametrize("plantilla", sorted(EJEMPLOS))
def test_el_anonimo_lee_en_el_host_publico(plantilla) -> None:
    verificar = _NoVerificar()
    r = _en(_app(verificador=verificar), PUBLICO).get(EJEMPLOS[plantilla])
    assert r.status_code == 200, (plantilla, r.status_code, r.text[:200])
    assert verificar.llamadas == []


@pytest.mark.parametrize("host", CERRADOS)
@pytest.mark.parametrize("plantilla", sorted(EJEMPLOS))
def test_fuera_del_host_publico_todo_pide_login(host, plantilla) -> None:
    r = _en(_app(), host).get(EJEMPLOS[plantilla])
    assert r.status_code == 401, (host, plantilla, r.status_code)


def test_x_forwarded_host_no_abre_la_previa() -> None:
    r = _en(_app(), "v2.segunlaia.mi-dominio.example").get(
        "/api/grilla", headers={"X-Forwarded-Host": PUBLICO})
    assert r.status_code == 401


def test_sin_lista_ningun_host_se_abre(monkeypatch) -> None:
    monkeypatch.delenv("PORTADA_PUBLICA_HOSTS", raising=False)
    monkeypatch.delenv("PORTADA_PUBLICA", raising=False)
    app = create_panel_app(PanelStoreEstatico(_datos()), logos=CatalogoLogos(),
                           token_verifier=_NoVerificar(), jerarquia=G.jerarquia(),
                           resolutor=resolutor_del_equipo_y_altas([]))
    assert _en(app, PUBLICO).get("/api/grilla").status_code == 401


def _peticion(metodo="GET", ruta=None):
    from starlette.requests import Request

    scope = {"type": "http", "method": metodo, "path": "/api/grilla",
             "headers": [], "query_string": b""}
    if ruta is not None:
        scope["route"] = ruta
    return Request(scope)


class _Ruta:
    path = "/api/grilla"


def test_sin_ruta_resuelta_se_pide_login() -> None:
    """Si FastAPI dejara de poner `scope["route"]`, falla cerrado."""
    assert app_mod.es_lectura_abierta(_peticion(ruta=_Ruta()), True) is True
    assert app_mod.es_lectura_abierta(_peticion(), True) is False
    assert app_mod.es_lectura_abierta(_peticion(ruta=_Ruta()), False) is False
    assert app_mod.es_lectura_abierta(_peticion("POST", _Ruta()), True) is False


# ── 4 · Escritura: login en todo host ────────────────────────────────────


@pytest.mark.parametrize("host", [PUBLICO, "v2.segunlaia.mi-dominio.example"])
def test_el_feedback_exige_login_tambien_en_el_host_publico(host) -> None:
    r = _en(_app(), host).post("/api/feedback", json={"tipo": "dato"})
    assert r.status_code == 401


def test_un_metodo_que_no_es_get_no_se_abre() -> None:
    c = _en(_app(), PUBLICO)
    assert c.post("/api/grilla").status_code in (401, 405)
    assert c.delete("/api/marca/a").status_code in (401, 405)


# ── 2 · El anónimo no ve la zona privada ─────────────────────────────────


@pytest.fixture
def anonimo_respuestas():
    app = create_panel_app(
        PanelStoreEstatico(DR.datos()), logos=CatalogoLogos(),
        token_verifier=_NoVerificar(), resolutor=resolutor_del_equipo_y_altas([]),
        hosts_portada_publica=[PUBLICO])
    return _en(app, PUBLICO)


@pytest.mark.parametrize("pregunta", DR.PRIVADAS)
def test_una_pregunta_privada_es_404_para_el_anonimo(anonimo_respuestas, pregunta) -> None:
    r = anonimo_respuestas.get("/api/marca/mutual/respuestas",
                               params={"plataforma": "gemini", "pregunta": pregunta})
    assert r.status_code == 404


def test_el_catalogo_del_anonimo_no_trae_preguntas_privadas(anonimo_respuestas) -> None:
    r = anonimo_respuestas.get("/api/marca/mutual/respuestas/opciones")
    assert r.status_code == 200
    ids = {p["id"] for p in r.json()["preguntas"]}
    assert ids and not ids & set(DR.PRIVADAS)
    assert not any(p["privada"] for p in r.json()["preguntas"])


def test_una_respuesta_privada_es_403_para_el_anonimo() -> None:
    c = _en(_app(), PUBLICO)
    assert c.get(f"/api/respuesta/{FC.RID_MARCA}").status_code == 200
    r = c.get(f"/api/respuesta/{FC.RID_PRIVADA}")
    assert r.status_code == 403
    assert "3.1" not in r.text


def test_la_cualitativa_del_anonimo_no_trae_la_zona_privada() -> None:
    j = _en(_app(), PUBLICO).get("/api/marca/a/cualitativa").json()
    assert j is not None and "publica" in j
    assert "privada" not in j


def test_la_validacion_pide_sesion_tambien_en_el_host_publico() -> None:
    """Auditoría: el front público no la usa (el chip es para el equipo) y en
    frío cuesta las invariantes completas. Con sesión sigue igual."""
    assert _en(_app(), PUBLICO).get("/api/validacion").status_code == 401
    c = _en(_app(), PUBLICO)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    assert c.get("/api/validacion").status_code == 200


def test_el_front_publico_no_pide_la_validacion() -> None:
    from pathlib import Path

    js = (Path(app_mod.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    assert "if (!MODO_PUBLICO) veredictoAlVuelo();" in js


# ── 7 · Un Authorization en una ruta abierta no se verifica ──────────────


@pytest.mark.parametrize("cabecera", ["Bearer basura", "Bearer token-de-prueba",
                                      "Basic x", "Bearer " + "a" * 9000])
def test_un_authorization_en_una_ruta_abierta_se_ignora(cabecera) -> None:
    """Ni la basura se verifica (A7), ni una credencial buena convierte la
    lectura pública en la de una cuenta de la organización."""
    verificar = _NoVerificar()
    c = _en(_app(verificador=verificar), PUBLICO)
    r = c.get(f"/api/respuesta/{FC.RID_PRIVADA}", headers={"Authorization": cabecera})
    assert r.status_code == 403
    assert verificar.llamadas == []


def test_en_la_previa_la_credencial_de_artool_sigue_viendo_lo_privado() -> None:
    c = _en(_app(), "v2.segunlaia.mi-dominio.example")
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    assert c.get(f"/api/respuesta/{FC.RID_PRIVADA}").status_code == 200
    assert "privada" in c.get("/api/marca/a/cualitativa").json()


# ── El front y la caché ──────────────────────────────────────────────────


def test_auth_config_dice_si_el_host_es_publico() -> None:
    app = _app()
    assert _en(app, PUBLICO).get("/auth/config").json()["publico"] is True
    for host in CERRADOS:
        assert _en(app, host).get("/auth/config").json()["publico"] is False


def test_una_lectura_abierta_va_a_cache_compartida_y_la_cerrada_no() -> None:
    app = _app()
    r = _en(app, PUBLICO).get("/api/grilla")
    assert r.headers["cache-control"] == app_mod.CACHE_DE_LECTURA_ABIERTA
    c = _en(app, "v2.segunlaia.mi-dominio.example")
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    r = c.get("/api/grilla")
    assert r.status_code == 200 and "public" not in r.headers.get("cache-control", "")


def test_la_foto_conserva_su_no_store() -> None:
    r = _en(_app(), PUBLICO).get("/api/foto-lugar/0x1:0x2")
    assert r.headers["cache-control"] == "no-store"


def test_un_error_no_va_a_cache_compartida() -> None:
    r = _en(_app(), PUBLICO).get("/api/marca/no-existe")
    assert r.status_code == 404
    assert "public" not in r.headers.get("cache-control", "")


# ── La lista se consulta en cada petición, y solo para GET ───────────────


def test_una_ruta_que_no_esta_en_la_lista_pide_login(monkeypatch) -> None:
    """Lo que abre es la LISTA, no «cualquier GET de /api»."""
    monkeypatch.setattr(app_mod, "RUTAS_ABIERTAS",
                        RUTAS_ABIERTAS - {("GET", "/api/grilla")})
    c = _en(_app(), PUBLICO)
    assert c.get("/api/grilla").status_code == 401
    assert c.get("/api/categorias").status_code == 200


def test_un_post_no_se_abre_aunque_su_ruta_figure(monkeypatch) -> None:
    """Solo GET: ni escribiendo `/api/feedback` en la lista se abre el POST."""
    monkeypatch.setattr(app_mod, "RUTAS_ABIERTAS",
                        RUTAS_ABIERTAS | {("GET", "/api/feedback"),
                                          ("POST", "/api/feedback")})
    assert _en(_app(), PUBLICO).post("/api/feedback", json={}).status_code == 401


# ── Desalojo: lo que se pide con argumentos de la URL no saca a la grilla ─


class _StoreContado:
    """Cuenta las consultas por método; `respuesta_por_id` no encuentra nada."""

    huella = {"run_id": "x"}

    def __init__(self):
        self.llamadas = {}

    def _anotar(self, n):
        self.llamadas[n] = self.llamadas.get(n, 0) + 1

    def ranking(self, *a, **k):
        self._anotar("ranking")
        return [{"brand_id": "a"}]

    def respuesta_por_id(self, rid, marca=None):
        self._anotar("respuesta_por_id")
        return None


def test_ids_al_azar_no_desalojan_la_grilla() -> None:
    """Auditoría (#491, MEDIO): 512 ids de respuesta inventados desalojaban
    la grilla y las fichas del LRU compartido, y toda visita quedaba en frío."""
    import secrets

    from segunlaia.api.panel import cache as C

    s = _StoreContado()
    c = C.PanelStoreEnCache(s)
    c.ranking()
    for _ in range(C.ENTRADAS_MAXIMAS * 2):
        c.respuesta_por_id(secrets.token_hex(32))
    c.ranking()
    assert s.llamadas["ranking"] == 1, "la grilla salió de la caché"


def test_una_respuesta_que_no_existe_no_se_guarda() -> None:
    from segunlaia.api.panel import cache as C

    s = _StoreContado()
    c = C.PanelStoreEnCache(s)
    rid = "e" * 64
    c.respuesta_por_id(rid)
    c.respuesta_por_id(rid)
    assert s.llamadas["respuesta_por_id"] == 2
    assert c.tamano == 0


def test_lo_que_sale_de_la_url_tiene_su_propio_tope() -> None:
    from segunlaia.api.panel import cache as C

    class _ConRespuesta(_StoreContado):
        def respuesta_por_id(self, rid, marca=None):
            return {"response_id": rid}

    c = C.PanelStoreEnCache(_ConRespuesta(), entradas_por_url=10)
    c.ranking()
    for i in range(50):
        c.respuesta_por_id(f"{i:064x}")
    assert c.tamano_por_url == 10
    assert c.tamano == 11


def test_respuestas_que_si_existen_tampoco_desalojan_la_grilla() -> None:
    """La segunda llave: aunque cada id existiera (y se guardara), van a su
    propia bolsa."""
    from segunlaia.api.panel import cache as C

    class _ConRespuesta(_StoreContado):
        def respuesta_por_id(self, rid, marca=None):
            return {"response_id": rid}

    s = _ConRespuesta()
    c = C.PanelStoreEnCache(s)
    c.ranking()
    for i in range(C.ENTRADAS_MAXIMAS * 2):
        c.respuesta_por_id(f"{i:064x}")
    c.ranking()
    assert s.llamadas["ranking"] == 1, "la grilla salió de la caché"


def test_el_tope_general_cubre_las_fichas_de_un_pin() -> None:
    """Auditoría: ~12 entradas por ficha y 443 filas por pin. Con 512, un
    rastreador desalojaba la grilla recorriendo las fichas."""
    from segunlaia.api.panel import cache as C

    assert C.ENTRADAS_MAXIMAS >= 12 * 443


def test_la_cartera_por_marcas_va_a_la_bolsa_por_url() -> None:
    """`promedio_de_marcas` lleva en la clave la lista de `?marcas=`."""
    from segunlaia.api.panel import cache as C

    class _Prom(_StoreContado):
        def promedio_de_marcas(self, cid, marcas):
            return {"n": len(marcas)}

    s = _Prom()
    c = C.PanelStoreEnCache(s, entradas_por_url=5)
    c.ranking()
    for i in range(C.ENTRADAS_MAXIMAS + 10):
        c.promedio_de_marcas("c", (f"m{i}",))
    c.ranking()
    assert s.llamadas["ranking"] == 1
    assert c.tamano_por_url == 5
