"""La zona cualitativa de la ficha: `GET /api/marca/{id}/cualitativa` (C22, C19).

Qué se exige:

* **Pin propio**: `run_id` y `extractor_version` son constantes del panel (la
  segunda es la que calcula el extractor hoy) y viajan, con la marca, a las
  dos consultas; la consulta no trae `salida_cruda` ni usa `SELECT *`.
* **La consolidación es la de `segunlaia.cualitativa.consolidar`**: el panel la
  llama con `incluir_privada = es_de_la_organizacion(claims)`.
* **Un invitado nunca recibe la zona privada**: ni la clave `privada`, ni
  episodios ni quejas en ningún lugar del JSON. La ficha según las IA es
  pública: la reciben todos, en `publica`.
* **Umbral de atributos y defectos**: solo viajan los temas con `n/m ≥ 0,5`.
* **Forma para la pantalla**: `{publica, privada}`, citas con `texto`,
  `superficie`, `reactivo`, `con_fuente` y `response_id`; nombres de tema,
  superficie y perfil escritos por el servidor.
* Sin datos para la marca: `null`.

Sin BigQuery: el almacén estático y un cliente que captura el SQL.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import cualitativa as Q
from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from segunlaia.cualitativa import consolidar, taxonomia
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

V = st.EXTRACTOR_VERSION if hasattr(st, "EXTRACTOR_VERSION") else "xc1-2bc42aaf102f"
RUN = "beta-v1-20261119"


def _r(rid, plat, reactivo, registro="base", estado="ok", fuente=True, web=True):
    return {"response_id": rid, "run_id": RUN, "extractor_version": V,
            "brand_id": "a", "platform": plat, "reactivo_id": reactivo,
            "registro": registro, "web_search": web, "estado": estado,
            "con_fuente": fuente}


def _i(rid, plat, reactivo, seccion, registro="base", **k):
    d = {"response_id": rid, "run_id": RUN, "extractor_version": V,
         "brand_id": "a", "platform": plat, "reactivo_id": reactivo,
         "registro": registro, "web_search": True, "con_fuente": True,
         "orden": k.pop("orden", 0), "seccion": seccion,
         "verificacion": "exacta", "cita": k.pop("cita", "una cita"),
         "pos_char": 1, "largo": 8, "valor": k.pop("valor", "v")}
    for c in ("campo", "tema", "tema_libre", "signo", "clave", "organismo",
              "anio", "monto", "sujeto", "sujeto_nombre"):
        d[c] = k.get(c)
    return d


RESPUESTAS = [
    _r("r1", "chatgpt", "2.2"), _r("r2", "gemini", "2.2"),
    _r("r3", "chatgpt", "3.1"), _r("r4", "gemini", "3.1"),
    _r("r5", "chatgpt", "3.3"), _r("r6", "chatgpt", "5.1"),
    _r("r7", "chatgpt", "2.1"),
]
ITEMS = [
    _i("r1", "chatgpt", "2.2", "atributo", tema="solidez", signo="+"),
    _i("r2", "gemini", "2.2", "atributo", tema="otro", tema_libre="Su historia", signo="+"),
    _i("r3", "chatgpt", "3.1", "episodio", tema="regulatorio", organismo="CMF",
       anio=2025, sujeto="marca", valor="sanción"),
    _i("r4", "gemini", "3.1", "episodio", tema="regulatorio", organismo="CMF",
       anio=2025, sujeto="marca", valor="sanción"),
    _i("r5", "chatgpt", "3.3", "queja", tema="atencion", signo="-"),
    _i("r6", "chatgpt", "5.1", "ficha", campo="fundacion", valor="1893"),
    _i("r7", "chatgpt", "2.1", "descripcion", campo="primera_oracion", valor="x",
       cita="Es un banco"),
]


def _datos(respuestas=RESPUESTAS, items=ITEMS):
    d = G.datos()
    d["extraccion"] = {"a": (list(respuestas), list(items))}
    return d


def _verificador_invitado(token):
    if token != "token-de-prueba":
        raise ValueError("token inválido")
    return {"email": "cliente@ejemplo.com", "email_verified": True}


def _cliente(datos=None, verificador=_verificador_falso, invitados=()):
    app = create_panel_app(
        PanelStoreEstatico(datos if datos is not None else _datos()),
        logos=CatalogoLogos(), token_verifier=verificador,
        jerarquia=G.jerarquia(), resolutor=resolutor_del_equipo_y_altas(invitados))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _claves(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _claves(v)
    elif isinstance(o, list):
        for v in o:
            yield from _claves(v)


# ── 1 · El pin y la consulta ──────────────────────────────────────────────


#: La versión que calcula el extractor hoy: agrega la sección `conviene`
#: (4.1). La corrida alpha sigue en `xc1` (la constante); la beta se extrae
#: con esta (`store.EXTRACTOR_POR_CORRIDA`).
EXTRACTOR_SIN_FILAS = "xc2-15b1071b4491"


def test_la_corrida_beta_se_lee_con_la_version_que_calcula_el_extractor():
    assert st.EXTRACTOR_POR_CORRIDA == {"beta-v1-20261119": EXTRACTOR_SIN_FILAS}
    assert st.RUN_ID in st.EXTRACTOR_POR_CORRIDA


def test_el_panel_arranca_con_la_version_del_extractor_de_su_corrida(monkeypatch):
    from google.cloud import bigquery

    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(bigquery, "Client", lambda project=None: object())
    capturado = {}
    monkeypatch.setattr(arranque, "create_panel_app",
                        lambda store, **kw: capturado.update(store=store))
    monkeypatch.delenv("EXTRACTOR_VERSION", raising=False)
    monkeypatch.setenv("RUN_ID", "beta-v1-20261119")
    arranque.construir(token_verifier=lambda *a, **k: None)
    assert capturado["store"].extractor_version == EXTRACTOR_SIN_FILAS
    monkeypatch.setenv("RUN_ID", "alpha-v1-20260919")
    arranque.construir(token_verifier=lambda *a, **k: None)
    assert capturado["store"].extractor_version == st.EXTRACTOR_VERSION


def test_el_pin_del_extractor_es_una_version_con_filas_y_el_codigo_no_se_movio_solo():
    from segunlaia.cualitativa import version

    assert st.EXTRACTOR_VERSION == "xc1-2bc42aaf102f"
    assert version.extractor_version() in (st.EXTRACTOR_VERSION, EXTRACTOR_SIN_FILAS), (
        "El extractor cambió de versión: mover el pin del panel solo cuando "
        "las dos tablas tengan filas de la versión nueva.")


class ClienteConFilas:
    def __init__(self, filas):
        self.filas = filas
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return list(self.filas)


def test_las_dos_consultas_llevan_corrida_version_y_marca_sin_salida_cruda():
    c = ClienteConFilas([])
    BigQueryPanelStore(c).extraccion_de_marca("banco-de-chile")
    assert len(c.consultas) == 2
    tablas = [st.TABLA_EXTRACCION_RESPUESTAS, st.TABLA_EXTRACCION_ITEMS]
    for (sql, params), tabla in zip(c.consultas, tablas):
        assert tabla in sql
        assert "run_id = @run_id" in sql
        assert "extractor_version = @extractor_version" in sql
        assert "brand_id = @brand_id" in sql
        assert "SELECT *" not in sql and "salida_cruda" not in sql
        assert params["run_id"] == RUN
        assert params["extractor_version"] == "xc1-2bc42aaf102f"
        assert params["brand_id"] == "banco-de-chile"


def test_el_pin_se_puede_mover_en_el_almacen_sin_tocar_la_constante():
    c = ClienteConFilas([])
    BigQueryPanelStore(c, extractor_version="xc2-000000000000").extraccion_de_marca("a")
    assert c.consultas[0][1]["extractor_version"] == "xc2-000000000000"


# ── 2 · La ruta ───────────────────────────────────────────────────────────


def test_la_zona_cualitativa_de_un_usuario_de_artool_trae_publica_y_privada():
    r = _cliente().get("/api/marca/a/cualitativa")
    assert r.status_code == 200
    j = r.json()
    assert set(j["publica"]) == {"como_te_describen", "conviene", "atributos_y_defectos",
                                 "atributos_y_defectos_vacios", "atributos_y_defectos_bajada",
                                 "ficha_segun_ias"}
    # Sin respuestas de la 4.1 (un pin v1), «¿Conviene?» no trae miradas.
    assert j["publica"]["conviene"] is None
    assert set(j["privada"]) == {"episodios", "quejas"}
    assert j["brand_id"] == "a"
    assert j["predicado"]["run_id"] == RUN
    assert j["predicado"]["extractor_version"] == V


def test_las_citas_traen_texto_superficie_reactivo_fuente_y_respuesta():
    j = _cliente().get("/api/marca/a/cualitativa").json()
    ep = j["privada"]["episodios"][0]
    cita = ep["cita"]
    assert {"texto", "superficie", "reactivo", "con_fuente", "response_id"} <= set(cita)
    assert cita["superficie"] in ("ChatGPT", "Gemini")
    assert cita["response_id"] in ("r3", "r4")
    at = j["publica"]["atributos_y_defectos"][0]["cita"]
    assert {"texto", "superficie", "reactivo", "con_fuente", "response_id"} <= set(at)


def test_los_nombres_los_escribe_el_servidor():
    j = _cliente().get("/api/marca/a/cualitativa").json()
    assert j["nombres_de_superficie"]["chatgpt"] == "ChatGPT"
    assert j["nombres_de_perfil"]["financiero"] == "Perfil financiero"
    atrs = {a["tema"]: a for a in j["publica"]["atributos_y_defectos"]}
    assert atrs["solidez"]["tema_nombre"] == "Solidez"
    assert atrs["otro"]["tema_nombre"] == "Su historia"          # el tema libre
    assert j["privada"]["quejas"][0]["tema_nombre"] == "Atención al cliente"
    assert j["privada"]["episodios"][0]["tema_nombre"] == "Sanciones de reguladores"
    assert j["publica"]["ficha_segun_ias"]["nombres_de_campo"]["fundacion"] == "Fundación"


def test_todo_tema_de_la_taxonomia_tiene_nombre_en_pantalla():
    assert set(Q.NOMBRES_DE_TEMA_ATRIBUTO) == set(taxonomia.TEMAS_ATRIBUTO)
    assert set(Q.NOMBRES_DE_TEMA_EPISODIO) == set(taxonomia.TEMAS_EPISODIO)
    assert set(Q.NOMBRES_DE_TEMA_CONVIENE) == set(taxonomia.TEMAS_CONVIENE)
    assert set(Q.NOMBRES_DE_POSTURA) == set(taxonomia.POSTURAS)
    assert list(Q.NOMBRES_DE_COLUMNA_CONVIENE) == list(taxonomia.CAMPOS_CONVIENE_LISTA)
    assert set(Q.NOMBRES_DE_LENTE) == set(Q.DEFINICIONES_DE_LENTE) == set(consolidar.LENTES)
    campos = taxonomia.CAMPOS_FICHA_HECHOS + taxonomia.CAMPOS_FICHA_CANALES
    assert set(campos) <= set(Q.NOMBRES_DE_CAMPO_DE_FICHA)


def test_sin_datos_de_la_marca_es_null():
    c = _cliente(_datos([], []))
    r = c.get("/api/marca/a/cualitativa")
    assert r.status_code == 200 and r.json() is None
    assert _cliente(_datos()).get("/api/marca/b/cualitativa").json() is None


def test_la_categoria_se_acepta_y_no_cambia_el_resultado():
    c = _cliente()
    assert c.get("/api/marca/a/cualitativa?categoria=c1").json() == c.get(
        "/api/marca/a/cualitativa").json()


def test_la_ruta_pide_credencial():
    c = _cliente()
    c.headers.pop("Authorization")
    assert c.get("/api/marca/a/cualitativa").status_code == 401


# ── 3 · El invitado no recibe la zona privada ─────────────────────────────


def test_un_invitado_no_recibe_ni_la_clave_privada_ni_nada_de_ella():
    c = _cliente(verificador=_verificador_invitado, invitados=["cliente@ejemplo.com"])
    r = c.get("/api/marca/a/cualitativa")
    assert r.status_code == 200
    j = r.json()
    assert set(j) >= {"publica"} and "privada" not in j
    claves = set(_claves(j))
    for prohibida in ("privada", "episodios", "quejas", "atribucion", "sin_buscar"):
        assert prohibida not in claves, prohibida
    assert "regulatorio" not in json.dumps(j) and "CMF" not in json.dumps(j)
    assert j["publica"]["atributos_y_defectos"]   # lo público sí llega


def test_un_invitado_recibe_la_ficha_segun_las_ias_y_sigue_sin_recibir_lo_privado():
    invitado = _cliente(verificador=_verificador_invitado,
                        invitados=["cliente@ejemplo.com"]).get(
        "/api/marca/a/cualitativa").json()
    artool = _cliente().get("/api/marca/a/cualitativa").json()
    ficha = invitado["publica"]["ficha_segun_ias"]
    assert "fundacion" in ficha["campos"]
    assert ficha["nombres_de_campo"]["fundacion"] == "Fundación"
    assert ficha["matriz"]["fundacion"]["chatgpt"]["valor"] == "1893"
    assert ficha == artool["publica"]["ficha_segun_ias"]
    assert "privada" not in invitado
    # Lo privado de Artool no aparece en ninguna parte del JSON del invitado.
    texto = json.dumps(invitado)
    assert artool["privada"]["episodios"] and artool["privada"]["quejas"]
    assert "sanción" not in texto and "Sanciones de reguladores" not in texto
    assert "Atención al cliente" not in texto


def test_un_invitado_abre_las_respuestas_de_la_ficha_pero_no_las_de_episodios_ni_quejas():
    from segunlaia.api.panel import app as app_mod

    assert not app_mod._es_privada("5.1") and not app_mod._es_privada("5.2")
    for reactivo in ("3.1", "3.2", "3.3"):
        assert app_mod._es_privada(reactivo), reactivo
    assert not hasattr(app_mod, "REACTIVOS_DE_LA_FICHA_PUBLICA")


def test_la_privada_se_pide_a_la_consolidacion_solo_para_cuentas_de_artool(monkeypatch):
    vistos = []
    real = consolidar.ficha_cualitativa

    def espia(respuestas, items, organizacion=None, incluir_privada=False):
        vistos.append(incluir_privada)
        return real(respuestas, items, organizacion, incluir_privada)

    monkeypatch.setattr(consolidar, "ficha_cualitativa", espia)
    _cliente().get("/api/marca/a/cualitativa")
    invitado = _cliente(verificador=_verificador_invitado,
                        invitados=["cliente@ejemplo.com"]).get(
        "/api/marca/a/cualitativa").json()
    assert vistos == [True, False]
    assert "privada" not in invitado
    assert invitado["publica"]["ficha_segun_ias"]["matriz"]


def test_un_correo_sin_verificar_de_artool_no_cuenta_como_de_artool():
    from segunlaia.api.panel.app import es_de_la_organizacion

    assert not es_de_la_organizacion({"email": "x@ejemplo.org", "email_verified": False})


# ── 4 · La organización que recibe la consolidación ───────────────────────


def test_la_consolidacion_recibe_los_nombres_del_grupo(monkeypatch):
    capturado = {}
    real = consolidar.ficha_cualitativa

    def espia(respuestas, items, organizacion=None, incluir_privada=False):
        capturado.update(organizacion or {})
        return real(respuestas, items, organizacion, incluir_privada)

    monkeypatch.setattr(consolidar, "ficha_cualitativa", espia)
    _cliente().get("/api/marca/a/cualitativa")
    # En la jerarquía de prueba, `a` tiene a su madre `puro` y a sus
    # hermanas `b` y `sub`.
    assert {"Grupo Puro", "Marca B", "Sub Holding"} <= set(capturado["nombres_grupo"])
    assert "Marca A" not in capturado["nombres_grupo"]


def test_la_imagen_copia_la_consolidacion_y_su_taxonomia():
    from pathlib import Path

    d = (Path(__file__).resolve().parents[3] / "despliegue/Dockerfile.panel").read_text(
        encoding="utf-8")
    for f in ("segunlaia/cualitativa/__init__.py",
              "segunlaia/cualitativa/consolidar.py",
              "segunlaia/cualitativa/taxonomia.py"):
        assert f in d, f
    # Solo esos tres: el cliente del modelo y BigQuery del extractor no entran.
    assert "segunlaia/cualitativa/bq.py" not in d


def test_los_alias_del_grupo_tambien_se_pasan_y_la_propia_marca_no():
    from segunlaia.api.panel.jerarquia import Jerarquia
    from segunlaia.config import Brand

    def m(bid, nombre, aliases=(), madre=None):
        return Brand(brand_id=bid, name=nombre, aliases=list(aliases),
                     category_id="c1", marca_madre=madre)

    j = Jerarquia((m("madre", "Madre SA", ["Grupo Madre"]),
                   m("x", "Marca X", ["X Chile"], "madre"),
                   m("y", "Marca Y", ["Y Chile"], "madre")),
                  {"madre": (), "x": ("c1",), "y": ("c1",)})
    n = j.nombres_del_grupo("x")
    assert set(n) == {"Madre SA", "Grupo Madre", "Marca Y", "Y Chile"}
    assert "Marca X" not in n and "X Chile" not in n


def test_la_descripcion_por_superficie_trae_el_nombre_de_la_superficie():
    j = _cliente().get("/api/marca/a/cualitativa").json()
    filas = j["publica"]["como_te_describen"]["base"]["superficies"]
    assert filas and filas[0]["platform"] == "chatgpt"
    assert filas[0]["superficie"] == "ChatGPT"


# ── 5 · Umbral de atributos y defectos: n/m ≥ 0,5, con un mínimo de 3 ────
#
# `m` son las respuestas leídas para la sección (reactivos 2.2 y 4.3, estado
# ok); `n` las que mencionan el tema con ese signo. Cada columna muestra los
# temas que llegan a la mitad y, si son menos de 3, se completa con los de
# mayor n/m hasta 3.


def _universo(m):
    return [_r(f"u{k}", "chatgpt" if k % 2 else "gemini", "2.2") for k in range(m)]


def _publica(temas, m=10):
    """`temas`: lista de `(tema, signo, n)`; devuelve la parte pública."""
    items = []
    for tema, signo, n in temas:
        items += [_i(f"u{k}", "chatgpt" if k % 2 else "gemini", "2.2", "atributo",
                     tema=tema, signo=signo) for k in range(n)]
    d = _datos(_universo(m), items)
    return _cliente(d).get("/api/marca/a/cualitativa").json()["publica"]


def _por_signo(p, signo):
    return [(a["tema"], a["n"]) for a in p["atributos_y_defectos"] if a["signo"] == signo]


def test_uno_en_la_mitad_exacta_se_muestra_y_dos_mas_lo_completan_hasta_tres():
    p = _publica([("solidez", "+", 5), ("precio", "+", 4), ("calidad", "+", 3),
                  ("digital", "+", 2), ("cobertura", "+", 1)])
    # 1 supera el umbral (5/10): se completa con los 2 mayores bajo él.
    assert _por_signo(p, "+") == [("solidez", 5), ("precio", 4), ("calidad", 3)]


def test_dos_superan_el_umbral_y_uno_de_relleno_completa_tres():
    p = _publica([("solidez", "+", 7), ("precio", "+", 5), ("calidad", "+", 4),
                  ("digital", "+", 3)])
    assert _por_signo(p, "+") == [("solidez", 7), ("precio", 5), ("calidad", 4)]


def test_si_tres_o_mas_superan_el_umbral_no_se_rellena_y_se_muestran_todos():
    p = _publica([("solidez", "+", 9), ("precio", "+", 8), ("calidad", "+", 7),
                  ("digital", "+", 6), ("cobertura", "+", 5), ("laboral", "+", 4)])
    assert [t for t, _ in _por_signo(p, "+")] == [
        "solidez", "precio", "calidad", "digital", "cobertura"]


def test_ninguno_supera_el_umbral_con_cinco_disponibles_se_muestran_los_tres_mayores():
    p = _publica([("solidez", "-", 4), ("precio", "-", 3), ("calidad", "-", 2),
                  ("digital", "-", 1), ("cobertura", "-", 1)])
    assert _por_signo(p, "-") == [("solidez", 4), ("precio", 3), ("calidad", 2)]


def test_con_solo_dos_temas_en_total_se_muestran_los_dos():
    p = _publica([("solidez", "+", 2), ("precio", "+", 1)])
    assert _por_signo(p, "+") == [("solidez", 2), ("precio", 1)]
    assert p["atributos_y_defectos_vacios"]["fortalezas"] is None


def test_la_columna_sin_ningun_tema_de_ese_signo_dice_que_no_hay_coincidencias():
    p = _publica([("solidez", "+", 6)])
    assert _por_signo(p, "-") == []
    assert p["atributos_y_defectos_vacios"] == {
        "fortalezas": None, "defectos": "Las IA no coinciden en ninguno."}


def test_el_relleno_desempata_por_nombre_del_tema_y_es_estable():
    # Mismo n/m: entran los tres primeros por nombre en pantalla (Calidad,
    # Cobertura, Precio); queda fuera Solidez.
    p = _publica([("solidez", "+", 2), ("precio", "+", 2), ("calidad", "+", 2),
                  ("cobertura", "+", 2)])
    assert sorted(t for t, _ in _por_signo(p, "+")) == ["calidad", "cobertura", "precio"]


def test_el_desempate_usa_el_nombre_en_pantalla_y_no_el_identificador():
    # Por nombre: Ambiente laboral (laboral), Atención al cliente, Calidad y
    # Cobertura: quedan fuera Cobertura. Por identificador saldría laboral
    # al final y Cobertura adentro.
    p = _publica([("atencion", "+", 1), ("cobertura", "+", 1),
                  ("laboral", "+", 1), ("calidad", "+", 1)])
    assert sorted(t for t, _ in _por_signo(p, "+")) == ["atencion", "calidad", "laboral"]


def test_el_desempate_no_distingue_mayusculas_de_minusculas():
    items = []
    for libre in ("Zeta", "alfa", "Beta", "Gamma"):
        items += [_i("u0", "chatgpt", "2.2", "atributo", tema="otro",
                     tema_libre=libre, signo="+")]
    d = _datos(_universo(10), items)
    j = _cliente(d).get("/api/marca/a/cualitativa").json()["publica"]
    assert sorted(a["tema_nombre"] for a in j["atributos_y_defectos"]) == [
        "Beta", "Gamma", "alfa"]


def test_cada_columna_se_completa_por_su_cuenta():
    p = _publica([("solidez", "+", 6), ("precio", "+", 5), ("calidad", "+", 5),
                  ("digital", "-", 2), ("cobertura", "-", 1)])
    assert len(_por_signo(p, "+")) == 3 and len(_por_signo(p, "-")) == 2


def test_alcanza_el_umbral_en_la_frontera():
    assert Q.alcanza_el_umbral({"n": 0, "m": 0}) is False
    assert Q.alcanza_el_umbral({"n": 1, "m": 2}) is True
    assert Q.alcanza_el_umbral({"n": 1, "m": 3}) is False


# ── 6 · La bajada y los puntos de «Atributos y defectos» ──────────────────


def _publica_con_lados(m, lados):
    """`lados`: lista de `(tema, signo, desde, hasta)`: las respuestas
    `u<desde>` a `u<hasta-1>` dan el tema con ese signo."""
    items = []
    for tema, signo, a, b in lados:
        items += [_i(f"u{k}", "chatgpt" if k % 2 else "gemini", "2.2", "atributo",
                     tema=tema, signo=signo, cita=f"cita de u{k}") for k in range(a, b)]
    d = _datos(_universo(m), items)
    return _cliente(d).get("/api/marca/a/cualitativa").json()["publica"]


def test_la_bajada_explica_que_cada_punto_es_una_mencion_y_que_se_puede_pulsar():
    p = _publica_con_lados(12, [("precio", "-", 0, 5)])
    assert p["atributos_y_defectos_bajada"] == (
        "Lo que la IA destaca y critica de la marca. Cada punto representa una mención "
        "positiva o negativa. Haz clic en cada punto para ver un ejemplo de la mención.")


def test_cada_fila_trae_un_punto_por_respuesta_con_signo_superficie_y_cita_con_su_nombre():
    p = _publica_con_lados(12, [("precio", "-", 0, 7), ("precio", "+", 7, 10)])
    a, = p["atributos_y_defectos"]
    r = a["respuestas"]
    assert len(r) == 10 and a["n_mas"] == 3 and a["n_menos"] == 7
    assert [x["signo"] for x in r] == ["+"] * 3 + ["-"] * 7        # primero los que destacan
    for x in r:
        assert x["superficie"] == {"chatgpt": "ChatGPT", "gemini": "Gemini"}[x["platform"]]
        assert x["cita"]["response_id"] == x["response_id"]
        assert x["cita"]["superficie"] == x["superficie"]
        assert x["cita"]["texto"] == f"cita de {x['response_id']}"


def test_una_respuesta_con_los_dos_signos_no_es_un_punto():
    p = _publica_con_lados(12, [("precio", "-", 0, 6), ("precio", "+", 0, 2)])
    a, = p["atributos_y_defectos"]
    assert sorted(x["response_id"] for x in a["respuestas"]) == ["u2", "u3", "u4", "u5"]


def test_las_filas_ya_no_traen_los_textos_ni_los_puntos_del_diseno_anterior():
    a, = _publica_con_lados(12, [("precio", "-", 0, 5)])["atributos_y_defectos"]
    assert "texto_n" not in a and "puntos" not in a
