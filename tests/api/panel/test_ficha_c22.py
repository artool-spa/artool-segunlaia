"""La ficha de marca (contrato C22): promedio de la categoría, Recomendación,
detalle de fuentes y la respuesta completa.

Qué se exige:

* **Promedio de la categoría** = promedio simple sobre TODAS las marcas de la
  categoría que sirve el pin, la propia incluida; una marca que una superficie
  no nombra aporta su 0 (el denominador es el número de marcas, no el de filas
  de la superficie). Cada predicado de C11 viaja en la consulta.
* **Recomendación** es `null` mientras no haya filas (sin store, sin pin o con
  la selección vacía): nunca un error.
* **La Confiabilidad y la Recomendación comparten forma**: cifra con signo,
  puesto y superficies.
* **Fuentes**: los dominios más citados (hasta 25), el detalle de lo propio con
  sus subdominios, y los sitios y cuentas oficiales de cada marca del grupo.
* **La respuesta completa** para el modal, de nivel marca y de nivel categoría;
  las zonas privadas solo las ve un usuario de la organización.

Sin BigQuery ni Firestore.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import origenes as O
from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas


def _sin_ajustes(store):
    """El store sin marcas «sin menciones»: estas pruebas miran la consulta del
    promedio, no la regla (`test_sin_menciones.py`)."""
    store._ajustes_sin_menciones = lambda: {}
    return store


def _sup(plataforma, puntaje, peso=0.3):
    return {"plataforma": plataforma, "peso": peso, "peso_es_juicio": False,
            "puntaje": puntaje, "presencia": abs(puntaje), "prominencia": 100.0,
            "respuestas": 3}


def _cliente(datos=None, conf=None, rec=None, oficiales=None,
             verificador=_verificador_falso, invitados=()):
    app = create_panel_app(
        PanelStoreEstatico(datos or G.datos()), logos=CatalogoLogos(),
        token_verifier=verificador, jerarquia=G.jerarquia(),
        store_confiabilidad=conf, store_recomendacion=rec,
        oficiales=oficiales, resolutor=resolutor_del_equipo_y_altas(invitados))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


# ── 1 · El promedio de la categoría, en el store ──────────────────────────


def test_el_promedio_incluye_a_la_propia_marca_y_divide_por_las_marcas():
    s = PanelStoreEstatico(G.datos())
    p = s.promedio_de_categoria(G.C1)       # a=80, b=60
    assert p["marcas"] == 2
    assert p["puntaje"] == pytest.approx(70.0)


def test_una_superficie_que_no_nombra_a_la_marca_aporta_su_cero():
    # c2: b=40, sub=50, c=30. Solo b trae la superficie `chatgpt` (40): las
    # otras dos la aportan como 0, así que el promedio es 40/3 y no 40/1.
    p = PanelStoreEstatico(G.datos()).promedio_de_categoria(G.C2)
    assert p["marcas"] == 3 and p["puntaje"] == pytest.approx(40.0)
    chat = {x["plataforma"]: x["puntaje"] for x in p["superficies"]}
    assert chat["chatgpt"] == pytest.approx(40.0 / 3)


def test_categoria_sin_marcas_no_tiene_promedio():
    p = PanelStoreEstatico(G.datos()).promedio_de_categoria("no-existe")
    assert p == {"marcas": 0, "puntaje": None, "superficies": []}


class ClienteConFilas:
    """Captura el SQL y devuelve las filas que se le den."""

    def __init__(self, filas):
        self.filas = filas
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return list(self.filas)


def test_el_promedio_de_BigQuery_lleva_el_predicado_entero_y_cuenta_las_filas():
    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 4, "filas": 4, "suma": 100.0},
        # Solo 2 de las 4 marcas traen esta superficie: el resto aporta 0.
        {"plataforma": "chatgpt", "peso": 0.3, "marcas": 2, "filas": 2, "suma": 60.0},
    ])
    s = _sin_ajustes(BigQueryPanelStore(c))
    p = s.promedio_de_categoria("banca")
    sql, params = c.consultas[0]
    assert st._C11 in sql                       # el predicado, completo
    assert params["category_id"] == "banca"
    for k in ("run_id", "matcher_version", "escenario_pesos", "dimension",
              "formula_version", "confianza_umbral"):
        assert params[k], k
    assert "supresiones_version" in params
    assert "@brand_id" not in sql and "!=" not in sql.split("SELECT CAST")[0]
    assert p == {"marcas": 4, "puntaje": 25.0,
                 "superficies": [{"plataforma": "chatgpt", "puntaje": 15.0}]}


def test_filas_repetidas_en_el_promedio_fallan_fuerte():
    # Dos cálculos de la misma marca (dos fórmulas vivas): el promedio sería
    # de un número que nadie declaró.
    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 4, "filas": 8, "suma": 100.0}])
    with pytest.raises(Exception) as e:
        _sin_ajustes(BigQueryPanelStore(c)).promedio_de_categoria("banca")
    assert "repet" in str(e.value).lower()


def test_el_promedio_se_guarda_por_categoria():
    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 2, "filas": 2, "suma": 10.0}])
    s = _sin_ajustes(BigQueryPanelStore(c))
    s.promedio_de_categoria("banca")
    s.promedio_de_categoria("banca")
    assert len(c.consultas) == 1


# ── 2 · El pin de la Recomendación ────────────────────────────────────────


def test_el_pin_de_la_recomendacion_esta_fijado_y_sin_pin_no_arranca(monkeypatch):
    assert st.DIMENSION_RECOMENDACION == "recomendacion_espontanea"
    assert st.FORMULA_VERSION_RECOMENDACION == "rec-f7+f-60580d6dcac4"
    # Sin pin, el store de esa dimensión no arranca (y el arranque del panel
    # no lo construye).
    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", None)
    with pytest.raises(st.PinSinFormula):
        BigQueryPanelStore(ClienteConFilas([]), dimension=st.DIMENSION_RECOMENDACION)


def test_con_pin_la_recomendacion_pide_su_dimension_y_sus_reactivos(monkeypatch):
    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", "rec-f1+f-000000000000")
    s = BigQueryPanelStore(ClienteConFilas([]), dimension=st.DIMENSION_RECOMENDACION)
    assert s.formula_version == "rec-f1+f-000000000000"
    assert s.huella["dimension"] == "recomendacion_espontanea"
    assert s.reactivos == ("1.2", "1.4")


# ── 3 · La ficha: promedio_categoria y recomendacion ──────────────────────


def _filas_con_signo(dimension, puntajes):
    out = []
    for f in G.filas():
        p = puntajes.get((f["brand_id"], f["category_id"]))
        if p is not None:
            out.append({**f, "dimension": dimension, "puntaje": p})
    return out


def _store_signo(dimension, puntajes, superficies=None):
    d = {"puntajes": _filas_con_signo(dimension, puntajes)}
    if superficies:
        d["superficies"] = superficies
    return PanelStoreEstatico(d)


def test_la_ficha_trae_el_promedio_de_la_categoria_con_las_superficies_de_la_marca():
    r = _cliente().get("/api/marca/a").json()
    v = r["promedio_categoria"]["visibilidad"]
    assert v["puntaje"] == pytest.approx(70.0) and v["marcas"] == 2
    propias = [x["plataforma"] for x in r["superficies"]]
    assert [s["plataforma"] for s in v["superficies"]] == propias   # mismas plataformas
    assert v["superficies"][0]["nombre"] == "ChatGPT"
    # Sin store de Confiabilidad ni de Recomendación: no hay promedio de ellas.
    assert r["promedio_categoria"]["confiabilidad"] is None
    assert r["promedio_categoria"]["recomendacion"] is None
    assert r["recomendacion"] is None


def test_el_promedio_usa_la_categoria_que_se_pide():
    c = _cliente()
    assert c.get("/api/marca/b?categoria=c1").json()[
        "promedio_categoria"]["visibilidad"]["puntaje"] == pytest.approx(70.0)
    assert c.get("/api/marca/b?categoria=c2").json()[
        "promedio_categoria"]["visibilidad"]["puntaje"] == pytest.approx(40.0)


def test_el_promedio_de_confiabilidad_lleva_signo():
    conf = _store_signo("confiabilidad", {("a", "c1"): -20.0, ("b", "c1"): 80.0})
    r = _cliente(conf=conf).get("/api/marca/a").json()
    assert r["promedio_categoria"]["confiabilidad"]["puntaje"] == pytest.approx(30.0)
    assert r["promedio_categoria"]["confiabilidad"]["marcas"] == 2


def test_la_confiabilidad_trae_puesto_y_superficies_con_signo():
    sup = {"a": [_sup("chatgpt", -20.0)], "b|c1": [_sup("chatgpt", 80.0)]}
    conf = _store_signo("confiabilidad", {("a", "c1"): -20.0, ("b", "c1"): 80.0}, sup)
    b = _cliente(conf=conf).get("/api/marca/a").json()["confiabilidad"]
    assert b["puntaje"] == -20.0 and b["valor"] == -20.0
    assert b["posicion"]["puesto"] == 1 and b["posicion"]["de"] == 2  # los de la fila
    assert "umbral" not in b["posicion"] and b["posicion"]["empatada_con"] == []
    assert b["presencia"] == 80.0               # la de la fila (fixture)
    s0 = b["superficies"][0]
    assert {k: s0[k] for k in ("plataforma", "nombre", "peso", "puntaje", "presencia")} == {
        "plataforma": "chatgpt", "nombre": "ChatGPT", "peso": 0.3, "puntaje": -20.0,
        "presencia": 20.0}
    assert s0["peso_texto"] == "peso 30,0%" and s0["peso_es_juicio"] is False
    assert "Encuesta Descifra" in s0["peso_detalle"]
    assert b["frase"] == vistas.FRASE_NEGATIVA      # lo de siempre sigue


def test_el_ranking_trae_todas_las_marcas_de_la_categoria_de_mayor_a_menor():
    conf = _store_signo("confiabilidad", {("a", "c1"): -20.0, ("b", "c1"): 80.0})
    r = _cliente(conf=conf).get("/api/marca/a").json()["confiabilidad"]
    assert r["ranking"] == [
        {"brand_id": "b", "nombre": "Marca B", "puntaje": 80.0, "puesto": 2},
        {"brand_id": "a", "nombre": "Marca A", "puntaje": -20.0, "puesto": 1}]


def test_la_recomendacion_tiene_la_misma_forma_que_la_confiabilidad():
    sup = {"a": [_sup("chatgpt", 50.0)], "b|c1": [_sup("chatgpt", -10.0)]}
    rec = _store_signo("recomendacion_espontanea",
                       {("a", "c1"): 50.0, ("b", "c1"): -10.0}, sup)
    conf = _store_signo("confiabilidad", {("a", "c1"): 30.0, ("b", "c1"): 10.0},
                        {"a": [_sup("chatgpt", 30.0)]})
    r = _cliente(conf=conf, rec=rec).get("/api/marca/a").json()
    assert set(r["recomendacion"]) >= set(r["confiabilidad"]) - {"ayuda"}
    assert r["recomendacion"]["puntaje"] == 50.0
    assert r["recomendacion"]["tramo"] == "positivo"
    assert [m["brand_id"] for m in r["recomendacion"]["ranking"]] == ["a", "b"]
    assert r["recomendacion"]["posicion"]["puesto"] == 1
    assert "recomiend" in r["recomendacion"]["frase"].lower()
    assert r["promedio_categoria"]["recomendacion"]["puntaje"] == pytest.approx(20.0)


def test_la_recomendacion_sin_filas_para_la_marca_es_null():
    rec = _store_signo("recomendacion_espontanea", {("b", "c1"): 10.0})
    r = _cliente(rec=rec).get("/api/marca/a").json()
    assert r["recomendacion"] is None


def test_una_recomendacion_con_la_seleccion_vacia_no_rompe_la_ficha():
    class Vacio(PanelStoreEstatico):
        def marca(self, *a, **k):
            raise st.SeleccionVacia({"run_id": "x"})

        def promedio_de_categoria(self, *a, **k):
            raise st.SeleccionVacia({"run_id": "x"})

    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_recomendacion=Vacio({}))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    r = c.get("/api/marca/a")
    assert r.status_code == 200
    assert r.json()["recomendacion"] is None
    assert r.json()["promedio_categoria"]["recomendacion"] is None


# ── 4 · Fuentes: dominios, propias y oficiales por marca ──────────────────


def _doc(marca, tipo, clave):
    return {"brand_id": marca, "tipo": tipo, "clave": clave}


def _cita(plat, url, dominio, n):
    return {"plataforma": plat, "url_final": url, "dominio_real": dominio,
            "citas": n}


DOCS = [
    _doc("a", "sitio", "marca-a.cl"), _doc("a", "red", "instagram:marca_a"),
    _doc("h", "sitio", "hermana.cl"), _doc("h", "sitio", "sin-citas.cl"),
    _doc("z", "sitio", "otro-grupo.cl"),
]
CITAS = [
    _cita("chatgpt", "https://www.marca-a.cl/x", "www.marca-a.cl", 5),
    _cita("gemini", "https://noticias.marca-a.cl/y", "noticias.marca-a.cl", 3),
    _cita("chatgpt", "https://www.instagram.com/marca_a/p/1/", "instagram.com", 2),
    _cita("chatgpt", "https://www.instagram.com/otra/", "instagram.com", 4),
    _cita("gemini", "https://hermana.cl/z", "hermana.cl", 6),
    _cita("gemini", "https://www.latercera.com/n", "latercera.com", 9),
    _cita("chatgpt", "https://www.otro-grupo.cl/", "www.otro-grupo.cl", 1),
]
NOMBRES = {"a": "Marca A", "h": "Hermana", "z": "Otro"}


def _detalle(citas=CITAS, docs=DOCS, grupo=("h",)):
    return O.origenes_de_marca("a", citas, docs, "run", grupo,
                               nombre_de=lambda b: NOMBRES.get(b, b))


def test_los_dominios_van_de_mas_a_menos_citados_con_su_tipo():
    d = _detalle()["dominios"]
    assert [x["dominio"] for x in d][:3] == [
        "latercera.com", "hermana.cl", "instagram.com"]   # 9, 6 y 6 (empate: por nombre)
    por = {x["dominio"]: x for x in d}
    assert por["latercera.com"]["tipo"] == "main"
    assert por["latercera.com"]["citas"] == 9
    assert por["hermana.cl"]["tipo"] == "corp_propia"      # hermana = grupo
    assert por["www.otro-grupo.cl"]["tipo"] == "corp_terceros"
    assert por["latercera.com"]["tipo_nombre"] == "Medios de comunicación"


def test_un_dominio_con_citas_de_dos_tipos_trae_el_reparto():
    d = {x["dominio"]: x for x in _detalle()["dominios"]}["instagram.com"]
    assert d["citas"] == 6 and d["tipos"] == {"corp_propia": 2, "ugc": 4}
    assert d["tipo"] == "ugc"            # el que más citas tiene


def test_los_dominios_son_hasta_25():
    muchas = [_cita("chatgpt", f"https://sitio{i}.cl/", f"sitio{i}.cl", i + 1)
              for i in range(40)]
    d = _detalle(muchas, [])
    assert len(d["dominios"]) == 25
    assert d["dominios"][0]["citas"] == 40
    assert d["dominios_distintos"] == 40


def test_todos_los_dominios_trae_la_lista_entera_en_el_mismo_orden_y_forma():
    """Para filtrar por tipo en pantalla: un tipo con pocas citas no cabe en
    los 25 más citados del total."""
    muchas = [_cita("chatgpt", f"https://sitio{i}.cl/", f"sitio{i}.cl", i + 1)
              for i in range(40)]
    d = _detalle(muchas, [])
    todos = d["todos_los_dominios"]
    assert len(todos) == d["dominios_distintos"] == 40
    assert todos[:25] == d["dominios"]
    assert [x["citas"] for x in todos] == sorted((x["citas"] for x in todos), reverse=True)
    assert set(todos[-1]) == {"dominio", "citas", "tipo", "tipo_nombre", "tipos"}


def test_todos_los_dominios_trae_el_reparto_por_tipo_de_cada_uno():
    todos = {x["dominio"]: x for x in _detalle()["todos_los_dominios"]}
    assert todos["instagram.com"]["tipos"] == {"corp_propia": 2, "ugc": 4}
    assert sum(sum(x["tipos"].values()) for x in todos.values()) == sum(x["citas"] for x in todos.values())


def test_lo_propio_se_detalla_por_sitio_o_cuenta_con_sus_subdominios():
    p = _detalle()["propias"]
    assert sum(x["citas"] for x in p) == _por_id_citas("corp_propia")
    sitio = next(x for x in p if x["clave"] == "marca-a.cl")
    assert sitio["marca"] == "a" and sitio["nombre"] == "Marca A"
    assert sitio["citas"] == 8 and sitio["es_de_la_marca"] is True
    assert sitio["subdominios"] == [
        {"dominio": "www.marca-a.cl", "citas": 5},
        {"dominio": "noticias.marca-a.cl", "citas": 3}]
    cuenta = next(x for x in p if x["clave"] == "instagram:marca_a")
    assert cuenta["citas"] == 2 and cuenta["tipo"] == "red" and sitio["tipo"] == "sitio"
    assert "Instagram" in cuenta["texto"]
    hermana = next(x for x in p if x["marca"] == "h")
    assert hermana["es_de_la_marca"] is False and hermana["nombre"] == "Hermana"
    # Orden: de más a menos citado.
    assert [x["citas"] for x in p] == sorted((x["citas"] for x in p), reverse=True)


def _por_id_citas(cid):
    return {c["id"]: c for c in _detalle()["categorias"]}[cid]["citas"]


def test_los_oficiales_por_marca_cubren_al_grupo_y_los_registrados_sin_citas():
    d = _detalle()
    assert d["oficiales_por_marca"] == [
        {"marca": "h", "nombre": "Hermana", "sitios": 2, "cuentas": 0}]
    sin = d["registrados_sin_citas"]
    assert [(x["marca"], x["clave"]) for x in sin] == [("h", "sin-citas.cl")]


def test_sin_grupo_no_hay_oficiales_por_marca():
    d = O.origenes_de_marca("a", CITAS, DOCS, "run", ())
    assert d["oficiales_por_marca"] == []


def test_sin_citas_el_detalle_viene_vacio_y_no_falla():
    d = O.origenes_de_marca("a", [], DOCS, "run", ("h",))
    assert d["dominios"] == [] and d["propias"] == [] and d["todos_los_dominios"] == []
    assert d["dominios_distintos"] == 0


def test_la_ruta_de_fuentes_entrega_el_detalle_con_los_nombres_de_la_jerarquia():
    class Cargar:
        def documentos(self):
            return [_doc("a", "sitio", "marca-a.cl"), _doc("b", "sitio", "b.cl")]

    datos = G.datos()
    datos["citas"] = {"a": [_cita("chatgpt", "https://marca-a.cl/", "marca-a.cl", 3),
                            _cita("chatgpt", "https://b.cl/", "b.cl", 2)]}
    r = _cliente(datos, oficiales=Cargar()).get("/api/marca/a/fuentes").json()
    assert r["dominios"][0]["dominio"] == "marca-a.cl"
    assert [x["dominio"] for x in r["todos_los_dominios"]] == ["marca-a.cl", "b.cl"]
    assert r["propias"][0]["nombre"] == "Marca A"
    por = {x["marca"]: x for x in r["oficiales_por_marca"]}
    assert por["b"]["nombre"] == "Marca B" and por["b"]["sitios"] == 1
    assert "a" not in por                 # la propia marca no se lista


# ── 5 · La respuesta completa ─────────────────────────────────────────────

RID_MARCA = "a" * 64
RID_CAT = "b" * 64
RID_PRIVADA = "c" * 64
TEXTO = "Bci es el banco más grande. Falabella también aparece."


def _row(rid, **extra):
    base = {
        "response_id": rid, "level": "brand", "brand_id": "a",
        "category_id": None, "plataforma": "gemini", "reactivo_id": "2.1",
        "registro": "financiero", "run_index": 2, "web_search": False,
        "captured_at": None, "prompt_text": "¿Qué es **Marca A**?",
        "answer_text": "Marca A es una marca. Marca A ofrece cosas.",
        "fuentes": [{"title": "Sitio", "position": 1,
                     "url_final": "https://marca-a.cl/", "dominio_real": "marca-a.cl",
                     "estado_resolucion": "no_requeria"}],
        "menciones": [
            {"mencion": "Marca A", "pos_char": 1, "orden": 1, "veces": 2,
             "confianza": None},
            {"mencion": "Marca A", "pos_char": 23, "orden": 2, "veces": 1,
             "confianza": None}],
    }
    base.update(extra)
    return base


def _datos_respuesta():
    d = G.datos()
    d["respuesta_por_id"] = {
        RID_MARCA: _row(RID_MARCA),
        RID_CAT: _row(RID_CAT, level="category", brand_id=None, category_id="c1",
                      reactivo_id="1.1", registro="base", web_search=True,
                      plataforma="chatgpt", answer_text=TEXTO, prompt_text="¿Cuáles?",
                      menciones=[{"mencion": "Bci", "pos_char": 1, "orden": 1,
                                  "veces": 1, "confianza": None}]),
        RID_PRIVADA: _row(RID_PRIVADA, reactivo_id="3.1"),
    }
    return d


def test_la_respuesta_de_nivel_marca_trae_todo_lo_del_modal():
    r = _cliente(_datos_respuesta()).get(f"/api/respuesta/{RID_MARCA}")
    assert r.status_code == 200
    j = r.json()
    assert j["response_id"] == RID_MARCA and j["nivel"] == "marca"
    assert j["marca"] == {"id": "a", "nombre": "Marca A"}
    assert j["plataforma"] == "gemini" and j["plataforma_nombre"] == "Gemini"
    assert j["reactivo_id"] == "2.1"
    assert j["perfil"] == {"id": "financiero", "nombre": "Perfil financiero"}
    assert j["repeticion"] == 2 and j["con_busqueda"] is False
    assert "<strong>" in j["pregunta"] and "**" not in j["pregunta"]
    assert j["html"].count("<mark") == 2          # las dos menciones, resaltadas
    assert j["aparece"] is True and len(j["menciones"]) == 2
    assert j["total_fuentes"] == 1 and j["fuentes"][0]["dominio"] == "marca-a.cl"


def test_la_respuesta_de_nivel_categoria_resalta_la_marca_pedida():
    c = _cliente(_datos_respuesta())
    j = c.get(f"/api/respuesta/{RID_CAT}").json()
    assert j["nivel"] == "categoria"
    assert j["categoria"]["id"] == "c1"
    assert j["perfil"]["nombre"] == "Perfil ciudadano" and j["con_busqueda"] is True
    assert j["marca"] is None            # nadie pidió resaltar una marca
    j2 = c.get(f"/api/respuesta/{RID_CAT}?marca=a").json()
    assert j2["marca"] == {"id": "a", "nombre": "Marca A"}


def test_una_respuesta_inexistente_o_con_identificador_raro_da_404():
    c = _cliente(_datos_respuesta())
    assert c.get("/api/respuesta/" + "d" * 64).status_code == 404
    assert c.get("/api/respuesta/no-es-un-hash").status_code == 404


def test_la_respuesta_pide_credencial():
    c = _cliente(_datos_respuesta())
    c.headers.pop("Authorization")
    assert c.get(f"/api/respuesta/{RID_MARCA}").status_code == 401


def _verificador_invitado(token):
    if token != "token-de-prueba":
        raise ValueError("token inválido")
    return {"email": "cliente@ejemplo.com", "email_verified": True}


def test_un_invitado_no_ve_una_respuesta_de_la_zona_privada_pero_si_la_publica():
    c = _cliente(_datos_respuesta(), verificador=_verificador_invitado,
                 invitados=["cliente@ejemplo.com"])
    assert c.get(f"/api/respuesta/{RID_MARCA}").status_code == 200
    r = c.get(f"/api/respuesta/{RID_PRIVADA}")
    assert r.status_code == 403
    assert "reactivo" not in r.text.lower() and "3.1" not in r.text


def test_un_usuario_de_artool_si_ve_la_zona_privada():
    c = _cliente(_datos_respuesta())
    assert c.get(f"/api/respuesta/{RID_PRIVADA}").status_code == 200


# ── 6 · Las consultas nuevas del almacén ──────────────────────────────────


def test_la_respuesta_por_id_filtra_corrida_y_matcher_en_las_menciones():
    meta = {"response_id": RID_MARCA, "level": "brand", "brand_id": "a",
            "category_id": None, "platform": "gemini"}
    c = ClienteConFilas([meta])
    s = BigQueryPanelStore(c)
    s.respuesta_por_id(RID_MARCA)
    sqls = [q for q, _ in c.consultas]
    con_menciones = [q for q in sqls if st.TABLA_MENCIONES in q]
    assert con_menciones, "la respuesta debe leer las menciones"
    for q in con_menciones:
        assert "matcher_version = @matcher_version" in q
        assert "run_id = @run_id" in q
    # La búsqueda por identificador filtra la corrida y la plataforma (el
    # clustering) antes de proyectar el texto.
    texto = [q for q in sqls if "answer_text" in q]
    assert texto and all("platform = @plataforma" in q for q in texto)
    assert all("response_id = @response_id" in q for q in sqls)


def test_la_respuesta_por_id_inexistente_es_none():
    assert BigQueryPanelStore(ClienteConFilas([])).respuesta_por_id(RID_MARCA) is None


# ── 7 · El arranque ───────────────────────────────────────────────────────


def test_el_arranque_no_construye_el_store_de_recomendacion_sin_pin(monkeypatch):
    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", None)
    base = BigQueryPanelStore(ClienteConFilas([]))
    assert arranque.store_de_recomendacion(ClienteConFilas([]), base) is None


def test_el_arranque_construye_el_store_de_recomendacion_con_el_mismo_pin(monkeypatch):
    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", "rec-f1+f-000000000000")
    base = BigQueryPanelStore(ClienteConFilas([]))
    s = arranque.store_de_recomendacion(ClienteConFilas([]), base)
    assert s.dimension == "recomendacion_espontanea"
    assert {k: v for k, v in s.huella.items()
            if k not in ("dimension", "formula_version")} == {
        k: v for k, v in base.huella.items()
        if k not in ("dimension", "formula_version")}


def test_los_textos_nuevos_de_fuentes_no_traen_jerga_ni_voseo():
    from tests.api.panel.test_origenes import JERGA, VOSEO, _todos_los_textos

    d = _detalle()
    textos = list(_todos_los_textos(
        {k: d[k] for k in ("dominios", "propias", "oficiales_por_marca",
                           "registrados_sin_citas")}))
    assert textos, "no se revisó ningún texto"
    for t in textos:
        assert not JERGA.search(t), t
        assert not VOSEO.search(t), t
    # Los textos de la forma con signo de la Recomendación.
    for t in (vistas.FRASE_RECOMENDADA, vistas.FRASE_DESACONSEJADA,
              vistas.SIN_DATO_RECOMENDACION, vistas.FRASE_CERO,
              vistas._ayuda_recomendacion()):
        assert not JERGA.search(t), t
        assert not VOSEO.search(t), t


def test_la_recomendacion_con_seis_respuestas_por_superficie_no_inventa_un_total():
    """En la Recomendación cada superficie trae 6 respuestas (dos reactivos por
    tres repeticiones). El bloque no arma ninguna frase de corpus: viaja el
    dato de cada superficie y nada multiplicado."""
    sup = {"a": [{**_sup("chatgpt", 50.0), "respuestas": 6}],
           "b|c1": [{**_sup("chatgpt", 10.0), "respuestas": 6}]}
    rec = _store_signo("recomendacion_espontanea",
                       {("a", "c1"): 50.0, ("b", "c1"): 10.0}, sup)
    b = _cliente(rec=rec).get("/api/marca/a").json()["recomendacion"]
    assert "corpus" not in b and "respuestas" not in b
    assert all("respuestas" not in s for s in b["superficies"])
    assert "36" not in str(b)


# ── 8 · Casos que los arneses de mutación exigieron ───────────────────────


def test_las_superficies_del_promedio_van_por_peso_de_mayor_a_menor():
    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 2, "filas": 2, "suma": 10.0},
        {"plataforma": "claude", "peso": 0.1, "marcas": 2, "filas": 2, "suma": 4.0},
        {"plataforma": "gemini", "peso": 0.3, "marcas": 2, "filas": 2, "suma": 6.0},
    ])
    p = _sin_ajustes(BigQueryPanelStore(c)).promedio_de_categoria("banca")
    assert [s["plataforma"] for s in p["superficies"]] == ["gemini", "claude"]


def test_una_categoria_sin_marcas_en_BigQuery_no_tiene_puntaje():
    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 0, "filas": 0, "suma": None}])
    assert _sin_ajustes(BigQueryPanelStore(c)).promedio_de_categoria("x") == {
        "marcas": 0, "puntaje": None, "superficies": []}
    assert vistas.promedio_de_dimension(
        {"marcas": 0, "puntaje": None, "superficies": []}) is None


def test_el_arranque_de_la_recomendacion_hereda_el_matcher_del_store_base(monkeypatch):
    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", "rec-f1+f-000000000000")
    base = BigQueryPanelStore(ClienteConFilas([]), matcher_version="alias-v9+u-123456789abc")
    s = arranque.store_de_recomendacion(ClienteConFilas([]), base)
    assert s.matcher_version == "alias-v9+u-123456789abc"


def _fila_rec(puntaje, umbral=10.18, cat="c1"):
    return {"brand_id": "a", "category_id": cat, "puntaje": puntaje,
            "umbral_empate_categoria": umbral, "posicion_categoria": 1,
            "categoria_marcas": 2, "empatada_con": [], "presencia": 50.0,
            "prominencia": 100.0}


def test_el_tramo_de_la_recomendacion_es_el_signo_sin_borde():
    assert vistas.recomendacion_de_marca(_fila_rec(10.18))["tramo"] == "positivo"
    assert vistas.recomendacion_de_marca(_fila_rec(0.01))["tramo"] == "positivo"
    assert vistas.recomendacion_de_marca(_fila_rec(-0.01))["tramo"] == "negativo"
    assert vistas.recomendacion_de_marca(_fila_rec(0.0))["tramo"] == "cero"


def test_una_fila_de_recomendacion_sin_puntaje_no_dibuja_bloque():
    assert vistas.recomendacion_de_marca(_fila_rec(None)) is None


def test_la_recomendacion_se_pide_con_la_categoria_de_la_ficha():
    rec = _store_signo("recomendacion_espontanea", {("b", "c1"): 10.0, ("b", "c2"): -70.0})
    c = _cliente(rec=rec)
    assert c.get("/api/marca/b?categoria=c1").json()["recomendacion"]["puntaje"] == 10.0
    assert c.get("/api/marca/b?categoria=c2").json()["recomendacion"]["puntaje"] == -70.0


def test_un_ranking_de_recomendacion_sin_filas_no_rompe_la_ficha():
    class SinRanking(PanelStoreEstatico):
        def ranking(self, category_id=None):
            raise st.SeleccionVacia({"run_id": "x"})

    rec = SinRanking({"puntajes": _filas_con_signo(
        "recomendacion_espontanea", {("a", "c1"): 5.0})})
    r = _cliente(rec=rec).get("/api/marca/a")
    assert r.status_code == 200
    assert r.json()["recomendacion"]["ranking"] == []


def test_un_promedio_sin_filas_de_otra_dimension_es_null():
    class SinPromedio(PanelStoreEstatico):
        def promedio_de_categoria(self, category_id):
            raise st.SeleccionVacia({"run_id": "x"})

    conf = SinPromedio({"puntajes": _filas_con_signo("confiabilidad", {("a", "c1"): 5.0})})
    r = _cliente(conf=conf).get("/api/marca/a")
    assert r.status_code == 200
    assert r.json()["promedio_categoria"]["confiabilidad"] is None


# fuentes

def test_un_dominio_sin_dominio_real_se_cuenta_por_su_url():
    d = O.origenes_de_marca("a", [_cita("chatgpt", "https://www.diario.cl/x", None, 3)],
                            [], "run")
    assert d["dominios"][0]["dominio"] == "diario.cl"


def test_una_cita_de_un_sitio_declarado_por_la_marca_y_su_grupo_se_cuenta_una_vez_y_es_de_la_marca():
    docs = [_doc("a", "sitio", "comun.cl"), _doc("h", "sitio", "comun.cl")]
    d = O.origenes_de_marca(
        "a", [_cita("chatgpt", "https://comun.cl/x", "comun.cl", 7)], docs, "run",
        ("h",), nombre_de=lambda b: b)
    assert [(p["marca"], p["citas"]) for p in d["propias"]] == [("a", 7)]
    assert d["propias"][0]["es_de_la_marca"] is True
    assert d["registrados_sin_citas"] == [{
        "marca": "h", "nombre": "h", "tipo": "sitio",
        "tipo_nombre": "Sitio web", "clave": "comun.cl", "texto": "comun.cl"}]


def test_sin_citas_los_registrados_sin_citas_tambien_vienen_vacios():
    d = O.origenes_de_marca("a", [], DOCS, "run", ("h",))
    assert d["registrados_sin_citas"] == []


# respuesta

def test_es_de_artool_exige_correo_verificado_y_dominio():
    from segunlaia.api.panel.app import es_de_la_organizacion

    assert es_de_la_organizacion({"email": "x@ejemplo.org", "email_verified": True})
    assert not es_de_la_organizacion({"email": "x@ejemplo.org", "email_verified": False})
    assert not es_de_la_organizacion({"email": "x@ejemplo.com", "email_verified": True})
    assert not es_de_la_organizacion({})


def test_una_pregunta_que_el_mapa_no_conoce_es_privada_tambien_para_la_ruta():
    from segunlaia.api.panel.app import _es_privada

    assert _es_privada("9.9") and _es_privada(None) and _es_privada("3.1")
    assert not _es_privada("1.1") and not _es_privada("2.1")
    d = _datos_respuesta()
    d["respuesta_por_id"][RID_MARCA]["reactivo_id"] = "9.9"
    c = _cliente(d, verificador=_verificador_invitado, invitados=["cliente@ejemplo.com"])
    assert c.get(f"/api/respuesta/{RID_MARCA}").status_code == 403


def test_un_identificador_con_forma_rara_no_llega_al_almacen():
    class Espia(PanelStoreEstatico):
        llamadas: list = []

        def respuesta_por_id(self, response_id, marca=None):
            self.llamadas.append(response_id)
            return super().respuesta_por_id(response_id, marca)

    s = Espia(_datos_respuesta())
    s.llamadas = []
    app = create_panel_app(s, logos=CatalogoLogos(), token_verifier=_verificador_falso,
                           jerarquia=G.jerarquia())
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    for malo in ("a" * 63, "A" * 64, "g" * 64, "a" * 65):
        assert c.get(f"/api/respuesta/{malo}").status_code == 404
    assert s.llamadas == []


def test_la_marca_pedida_viaja_a_la_consulta_de_menciones():
    meta = {"response_id": RID_CAT, "level": "category", "brand_id": None,
            "category_id": "banca", "platform": "gemini"}
    c = ClienteConFilas([meta])
    BigQueryPanelStore(c).respuesta_por_id(RID_CAT, "bci")
    assert c.consultas[1][1]["resaltar"] == "bci"
    c2 = ClienteConFilas([{**meta, "level": "brand", "brand_id": "x", "category_id": None}])
    BigQueryPanelStore(c2).respuesta_por_id(RID_CAT, "otra")
    assert c2.consultas[1][1]["resaltar"] == "otra"


# ── 9 · Piezas que pide la pantalla (a), (b), (c), (e), (f) ───────────────


def test_la_ficha_trae_los_nombres_de_las_dimensiones_desde_el_mapa_del_indice():
    from segunlaia.scoring import dimensiones as D

    r = _cliente().get("/api/marca/a").json()
    n = r["nombres_de_dimension"]
    assert set(n) == {"visibilidad", "confiabilidad", "recomendacion"}
    assert n["visibilidad"] == D.por_clave("visibilidad").nombre
    assert n["confiabilidad"] == D.por_clave("confiabilidad").nombre
    assert n["recomendacion"] == D.por_clave("recomendacion_espontanea").nombre


def test_la_ficha_trae_la_madre_y_las_hijas_directas_con_su_nombre():
    c = _cliente()
    a = c.get("/api/marca/a").json()["jerarquia"]
    assert a == {"madre": {"brand_id": "puro", "nombre": "Grupo Puro"}, "hijas": []}
    sub = c.get("/api/marca/sub").json()["jerarquia"]
    assert sub["madre"] == {"brand_id": "puro", "nombre": "Grupo Puro"}
    assert sub["hijas"] == [{"brand_id": "c", "nombre": "Marca C"}]
    puro = c.get("/api/marca/puro").json()["jerarquia"]
    assert puro["madre"] is None
    assert [h["brand_id"] for h in puro["hijas"]] == ["a", "b", "sub"]


def test_una_marca_sin_jerarquia_trae_madre_null_e_hijas_vacias():
    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    assert c.get("/api/marca/a").json()["jerarquia"] == {"madre": None, "hijas": []}


def test_el_peso_a_criterio_se_declara_en_las_superficies_con_signo():
    s = {**_sup("google_ai_mode", 5.0, 0.309), "peso_es_juicio": True}
    b = vistas.confiabilidad_de_marca(_fila_rec(5.0), [s])
    assert b["superficies"][0]["peso_es_juicio"] is True
    assert "a criterio" in b["superficies"][0]["peso_texto"]


# ── 10 · El conteo de la Recomendación (g) ────────────────────────────────

CONTEO = {"a_favor": 5, "neutras": 2, "mixtas": 1, "en_contra": 2, "pendientes": 1}


def _rec_con_conteo(conteo):
    d = {"puntajes": _filas_con_signo("recomendacion_espontanea", {("a", "c1"): 50.0})}
    if conteo is not None:
        d["conteo_recomendacion"] = {"a|c1": conteo}
    return PanelStoreEstatico(d)


def test_la_recomendacion_trae_el_conteo_de_menciones():
    r = _cliente(rec=_rec_con_conteo(CONTEO)).get("/api/marca/a").json()
    assert r["recomendacion"]["conteo"] == CONTEO


def test_sin_filas_en_el_consenso_el_conteo_es_null():
    r = _cliente(rec=_rec_con_conteo(None)).get("/api/marca/a").json()
    assert r["recomendacion"]["conteo"] is None


def test_el_conteo_de_BigQuery_lee_el_consenso_de_la_corrida_sin_las_eliminadas():
    c = ClienteConFilas([{"a_favor": 5, "neutras": 2, "mixtas": 1,
                          "en_contra": 2, "pendientes": 1, "total": 11}])
    p = BigQueryPanelStore(c).conteo_de_recomendacion("a", "banca")
    sql, params = c.consultas[0]
    assert p == CONTEO
    assert st.TABLA_CONSENSO_RECOMENDACION in sql
    assert "run_id = @run_id" in sql
    assert "brand_id = @brand_id" in sql and "categoria = @category_id" in sql
    assert "NOT mencion_eliminada" in sql
    assert params["brand_id"] == "a" and params["category_id"] == "banca"
    assert params["run_id"]


def test_el_conteo_de_BigQuery_sin_menciones_es_none():
    c = ClienteConFilas([{"a_favor": 0, "neutras": 0, "mixtas": 0,
                          "en_contra": 0, "pendientes": 0, "total": 0}])
    assert BigQueryPanelStore(c).conteo_de_recomendacion("a", "banca") is None
    assert BigQueryPanelStore(ClienteConFilas([])).conteo_de_recomendacion("a", "b") is None


def test_el_conteo_cuenta_pendientes_aparte_de_las_tres_etiquetas():
    sql = ClienteConFilas([])
    BigQueryPanelStore(sql).conteo_de_recomendacion("a", "banca")
    q = sql.consultas[0][0]
    # Neutras y mixtas se cuentan por la etiqueta efectiva (las dos tienen
    # signo 0, así que por signo se juntaban); a favor y en contra, por signo.
    for pieza in ("COUNTIF(signo = 1)", "COUNTIF(etiqueta = 'neutra')",
                  "COUNTIF(etiqueta = 'mixta')", "COUNTIF(signo = -1)",
                  "COUNTIF(etiqueta = 'pendiente')", "COUNT(*) AS total"):
        assert pieza in q, pieza
    assert "COUNTIF(signo = 0)" not in q


# ── 10 bis · El conteo de menciones de la Confiabilidad ───────────────────

CONTEO_CONF = {"a_favor": 7, "neutras": 3, "mixtas": 3, "en_contra": 2,
               "pendientes": 0}


def _conf_con_conteo(conteo):
    d = {"puntajes": _filas_con_signo("confiabilidad", {("a", "c1"): 20.0})}
    if conteo is not None:
        d["conteo_confiabilidad"] = {"a|c1": conteo}
    return PanelStoreEstatico(d)


def test_la_confiabilidad_trae_el_conteo_de_menciones():
    r = _cliente(conf=_conf_con_conteo(CONTEO_CONF)).get("/api/marca/a").json()
    assert r["confiabilidad"]["conteo"] == CONTEO_CONF


def test_sin_menciones_el_conteo_de_confiabilidad_es_null():
    r = _cliente(conf=_conf_con_conteo(None)).get("/api/marca/a").json()
    assert r["confiabilidad"]["conteo"] is None


def test_el_conteo_de_confiabilidad_no_cambia_el_de_recomendacion():
    r = _cliente(conf=_conf_con_conteo(CONTEO_CONF),
                 rec=_rec_con_conteo(CONTEO)).get("/api/marca/a").json()
    assert r["recomendacion"]["conteo"] == CONTEO
    assert r["confiabilidad"]["conteo"] == CONTEO_CONF


def _store_conf(c):
    return BigQueryPanelStore(c, dimension="confiabilidad")


def test_el_conteo_de_confiabilidad_lee_polaridad_de_la_corrida_sin_eliminadas():
    c = ClienteConFilas([{"a_favor": 7, "neutras": 3, "mixtas": 3,
                          "en_contra": 2, "pendientes": 1, "total": 16}])
    p = _store_conf(c).conteo_de_confiabilidad("a", "banca")
    sql, params = c.consultas[0]
    assert p == {"a_favor": 7, "neutras": 3, "mixtas": 3, "en_contra": 2,
                 "pendientes": 1}
    assert st.TABLA_CONSENSO_POLARIDAD in sql
    assert "run_id = @run_id" in sql and "brand_id = @brand_id" in sql
    assert "categoria = @category_id" in sql
    assert "NOT mencion_eliminada" in sql
    # Solo los reactivos de la dimensión: la vista trae también los de otras.
    assert "reactivo_id IN ('1.3')" in sql
    assert params["brand_id"] == "a" and params["category_id"] == "banca"
    assert params["run_id"]


def test_el_conteo_de_confiabilidad_separa_las_cuatro_polaridades_y_las_pendientes():
    sql = ClienteConFilas([])
    _store_conf(sql).conteo_de_confiabilidad("a", "banca")
    q = sql.consultas[0][0]
    for pieza in ("COUNTIF(polaridad = 'positivo')", "COUNTIF(polaridad = 'neutral')",
                  "COUNTIF(polaridad = 'mixto')", "COUNTIF(polaridad = 'negativo')",
                  "COUNTIF(polaridad = 'pendiente')"):
        assert pieza in q, pieza


def test_el_conteo_de_confiabilidad_sin_menciones_es_none():
    c = ClienteConFilas([{"a_favor": 0, "neutras": 0, "mixtas": 0,
                          "en_contra": 0, "pendientes": 0, "total": 0}])
    assert _store_conf(c).conteo_de_confiabilidad("a", "banca") is None
    assert _store_conf(ClienteConFilas([])).conteo_de_confiabilidad("a", "b") is None


def test_una_marca_solo_con_pendientes_si_tiene_conteo():
    # Pendiente no es veredicto, pero la mención existe: el conteo no es None.
    c = ClienteConFilas([{"a_favor": 0, "neutras": 0, "mixtas": 0,
                          "en_contra": 0, "pendientes": 2, "total": 2}])
    assert _store_conf(c).conteo_de_confiabilidad("a", "banca")["pendientes"] == 2


def test_recomendacion_y_confiabilidad_cuentan_las_mismas_cinco_cosas():
    # Misma forma en los dos bloques: a favor, neutras, mixtas, en contra y
    # pendientes; el total es la suma de las cinco.
    assert set(CONTEO) == set(CONTEO_CONF)


# ── 11 · El rótulo no dice «no medida» de lo que la ficha muestra (h) ─────


def _texto_rotulo(c, brand="a"):
    return c.get(f"/api/marca/{brand}").json()["rotulo"]


def test_el_rotulo_de_la_ficha_no_cuenta_la_confiabilidad_como_no_medida():
    conf = _store_signo("confiabilidad", {("a", "c1"): 5.0})
    r = _texto_rotulo(_cliente(conf=conf))
    nombre = _NOMBRE_CONF()
    assert nombre.lower() in r["texto"].lower()
    no_medidas = r["texto"].split("no están medidas")[-1]
    assert nombre.lower() not in no_medidas.lower()
    assert "muestra además" in r["texto"]
    assert nombre in r["tambien"] and nombre not in r["otras"]
    assert r["faltan"] == 4 and "las otras cuatro" in r["texto"].lower()


def _NOMBRE_CONF():
    from segunlaia.scoring import dimensiones as D

    return D.por_clave("confiabilidad").nombre


def test_el_rotulo_tambien_descuenta_la_recomendacion_cuando_existe():
    from segunlaia.scoring import dimensiones as D

    conf = _store_signo("confiabilidad", {("a", "c1"): 5.0})
    rec = _store_signo("recomendacion_espontanea", {("a", "c1"): 5.0})
    r = _texto_rotulo(_cliente(conf=conf, rec=rec))
    assert r["faltan"] == 4 and "las otras cuatro" in r["texto"].lower()
    assert D.por_clave("recomendacion_espontanea").nombre not in r["otras"]


def test_sin_pin_de_recomendacion_el_rotulo_la_sigue_contando_como_no_medida(monkeypatch):
    from segunlaia.scoring import dimensiones as D

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", None)
    conf = _store_signo("confiabilidad", {("a", "c1"): 5.0})
    r = _texto_rotulo(_cliente(conf=conf))
    assert D.por_clave("recomendacion_espontanea").nombre in r["otras"]


def test_sin_store_de_confiabilidad_la_ficha_no_dice_que_muestra_mas_pero_si_la_cuenta_medida():
    r = _texto_rotulo(_cliente())
    assert r["tambien"] == [] and "muestra además" not in r["texto"]
    assert r["faltan"] == 4          # Confiabilidad y Recomendación tienen pin publicado
    assert "1 de las siete dimensiones" in r["texto"]
    assert _NOMBRE_CONF() not in r["otras"]


RUTAS_DE_VISTAS = ["/api/grilla", "/api/categoria/c1",
                   "/api/marca/b/superficie/chatgpt?categoria=c1"]


@pytest.mark.parametrize("ruta", RUTAS_DE_VISTAS)
def test_ninguna_vista_dice_no_medida_de_una_dimension_con_pin_publicado(ruta):
    r = _cliente().get(ruta).json()["rotulo"]
    nombre = _NOMBRE_CONF()
    assert nombre not in r["otras"]
    assert nombre.lower() not in r["texto"].split("no están medidas")[-1].lower()
    assert r["faltan"] == 4 and "las otras cuatro" in r["texto"].lower()


@pytest.mark.parametrize("ruta", RUTAS_DE_VISTAS)
def test_con_pin_de_recomendacion_ninguna_vista_la_cuenta_como_no_medida(ruta):
    from segunlaia.scoring import dimensiones as D

    r = _cliente().get(ruta).json()["rotulo"]
    assert D.por_clave("recomendacion_espontanea").nombre not in r["otras"]
    assert r["faltan"] == 4 and "las otras cuatro" in r["texto"].lower()


@pytest.mark.parametrize("ruta", RUTAS_DE_VISTAS)
def test_sin_pin_de_recomendacion_toda_vista_la_cuenta_como_no_medida(
        ruta, monkeypatch):
    from segunlaia.scoring import dimensiones as D

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", None)
    r = _cliente().get(ruta).json()["rotulo"]
    assert D.por_clave("recomendacion_espontanea").nombre in r["otras"]
    assert r["faltan"] == 5


@pytest.mark.parametrize("ruta", RUTAS_DE_VISTAS)
def test_las_otras_no_medidas_enumeradas_son_las_que_de_verdad_no_tienen_pin(ruta):
    from segunlaia.scoring import dimensiones as D

    r = _cliente().get(ruta).json()["rotulo"]
    esperadas = {d.nombre for d in D.DIMENSIONES} - {
        D.por_clave("visibilidad").nombre, D.por_clave("confiabilidad").nombre,
        D.por_clave("recomendacion_espontanea").nombre}
    assert set(r["otras"]) <= esperadas
    assert len(r["otras"]) in (0, len(esperadas))


def test_si_el_mapa_no_conoce_la_dimension_que_se_mira_no_se_descuenta_nada():
    """No se sabe cuál de las demás excluir: el rótulo dice el número y se
    calla, aunque haya dimensiones con pin publicado."""
    from segunlaia.scoring import dimensiones as D

    fila = {**G.filas()[0], "dimension": "una_dimension_sin_nombre",
            "dimensiones_del_indice": len(D.DIMENSIONES)}
    r = vistas.rotulo([fila], tambien=["confiabilidad"])
    assert r["otras"] == [] and r["tambien"] == []
    assert r["faltan"] == len(D.DIMENSIONES) - 1
