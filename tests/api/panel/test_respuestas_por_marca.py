"""«Las respuestas de la IA» por marca (C29), con el store de fixtures.

Dos endpoints: `/api/marca/{id}/respuestas/opciones` (el catálogo de los
selectores) y `/api/marca/{id}/respuestas` (las respuestas de una pregunta en
una plataforma). Lo que se mide es la regla del servidor: qué pregunta existe
para quién, qué se filtra y en qué orden.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_respuestas import PRIVADAS, datos

EQUIPO = "miembro-1@ejemplo.org"
EXTERNO = "invitada@cliente.cl"
SEIS = {"chatgpt", "google_ai_mode", "gemini", "claude", "copilot", "perplexity"}

TOKENS = {
    "t-equipo": {"email": EQUIPO, "email_verified": True},
    "t-externo": {"email": EXTERNO, "email_verified": True},
}


def _verificador(token: str) -> dict:
    if token not in TOKENS:
        raise ValueError("token inválido")
    return TOKENS[token]


def _app(store=None):
    return create_panel_app(
        store or PanelStoreEstatico(datos()), logos=CatalogoLogos(),
        token_verifier=_verificador, resolutor=resolutor_del_equipo_y_altas([EXTERNO]))


def _cliente(token: str, store=None) -> TestClient:
    c = TestClient(_app(store))
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


@pytest.fixture
def equipo() -> TestClient:
    return _cliente("t-equipo")


@pytest.fixture
def externo() -> TestClient:
    return _cliente("t-externo")


def _opciones(c: TestClient) -> dict:
    r = c.get("/api/marca/mutual/respuestas/opciones")
    assert r.status_code == 200, r.text
    return r.json()


def _respuestas(c: TestClient, plataforma: str, pregunta: str, **extra):
    return c.get("/api/marca/mutual/respuestas",
                 params={"plataforma": plataforma, "pregunta": pregunta, **extra})


# ── El catálogo ───────────────────────────────────────────────────────────


def test_el_catalogo_lista_siempre_las_seis_plataformas_en_el_orden_declarado(
        externo) -> None:
    d = _opciones(externo)
    from segunlaia.api.maqueta.universe import SURFACES

    assert {p["id"] for p in d["plataformas"]} == SEIS
    assert [p["id"] for p in d["plataformas"]] == [s.platform for s in SURFACES]
    assert {p["id"]: p["nombre"] for p in d["plataformas"]}["google_ai_mode"] == (
        "Google AI Mode")


def test_el_catalogo_trae_la_identidad_de_la_marca(equipo) -> None:
    d = _opciones(equipo)
    assert d["brand_id"] == "mutual"
    assert d["nombre"] == "Mutual de Seguridad"
    assert d["category_id"] == "mutuales-seguridad"
    assert d["categoria"]["id"] == "mutuales-seguridad"
    assert d["categoria"]["nombre"]
    assert d["rotulo"]


def test_un_externo_no_ve_las_preguntas_privadas_en_el_catalogo(externo) -> None:
    ids = {p["id"] for p in _opciones(externo)["preguntas"]}
    assert ids == {"1.1", "1.2", "4.1", "2.2"}
    assert not ids & set(PRIVADAS)
    assert not any(p["privada"] for p in _opciones(externo)["preguntas"])


def test_una_cuenta_de_artool_ve_las_privadas_marcadas(equipo) -> None:
    ps = {p["id"]: p for p in _opciones(equipo)["preguntas"]}
    assert "3.1" in ps and ps["3.1"]["privada"] is True
    assert all(not ps[i]["privada"] for i in ("1.1", "1.2", "4.1", "2.2"))


def test_ni_el_texto_de_una_privada_viaja_al_externo(externo) -> None:
    """Ni como pregunta, ni en ninguna otra parte del cuerpo."""
    cuerpo = externo.get("/api/marca/mutual/respuestas/opciones").text
    assert "3.1" not in cuerpo


def test_cada_pregunta_declara_nivel_nombre_texto_y_perfiles(equipo) -> None:
    ps = {p["id"]: p for p in _opciones(equipo)["preguntas"]}
    assert ps["1.1"]["nivel"] == "rubro" and ps["4.1"]["nivel"] == "marca"
    assert ps["1.1"]["nombre"] == "Recuerdo espontáneo"
    assert ps["1.1"]["perfiles"] is None and ps["2.2"]["perfiles"] is None
    assert ps["4.1"]["perfiles"] == [
        {"id": "base", "nombre": "Ciudadano"},
        {"id": "financiero", "nombre": "Financiero"},
        {"id": "laboral", "nombre": "Laboral"}]
    # El texto es el de la pregunta tal como se hizo, sin markdown.
    assert ps["1.1"]["texto"] == "Pregunta 1.1 (base)"
    assert "**" not in ps["1.1"]["texto"]


def test_las_plataformas_de_cada_pregunta_son_las_que_tienen_respuesta(
        equipo) -> None:
    ps = {p["id"]: p for p in _opciones(equipo)["preguntas"]}
    assert ps["1.1"]["plataformas"] == ["claude", "copilot", "gemini"]
    assert ps["1.2"]["plataformas"] == ["chatgpt"]
    # Nivel marca: Copilot no está.
    assert ps["4.1"]["plataformas"] == ["chatgpt", "gemini"]
    assert "copilot" not in ps["2.2"]["plataformas"]


def test_el_catalogo_no_cuenta_la_marca_ajena_ni_la_otra_categoria(equipo) -> None:
    ps = {p["id"]: p for p in _opciones(equipo)["preguntas"]}
    assert ps["1.1"]["plataformas"] == ["claude", "copilot", "gemini"]
    # La fila de `achs` (4.1 gemini) no suma: gemini ya estaba por `mutual`,
    # y las de error o sin búsqueda no crean preguntas por sí solas.
    assert set(ps) == {"1.1", "1.2", "4.1", "2.2", "3.1"}


def test_una_marca_que_no_existe_da_404_en_el_catalogo(equipo) -> None:
    r = equipo.get("/api/marca/no-existe/respuestas/opciones")
    assert r.status_code == 404


# ── Las respuestas ────────────────────────────────────────────────────────


def test_una_pregunta_de_rubro_trae_sus_tres_corridas_ordenadas(externo) -> None:
    r = _respuestas(externo, "gemini", "1.1")
    assert r.status_code == 200, r.text
    d = r.json()
    assert [x["response_id"] for x in d["respuestas"]] == ["g1-1", "g1-2", "g1-3"]
    assert [x["corrida"] for x in d["respuestas"]] == [1, 2, 3]
    assert {x["total_corridas"] for x in d["respuestas"]} == {3}


def test_una_pregunta_de_marca_trae_una_sola_corrida(externo) -> None:
    d = _respuestas(externo, "gemini", "2.2").json()
    assert [x["response_id"] for x in d["respuestas"]] == ["g22"]
    assert d["respuestas"][0]["corrida"] == 1
    assert d["respuestas"][0]["total_corridas"] == 1


def test_la_respuesta_trae_la_identidad_y_la_pregunta(externo) -> None:
    d = _respuestas(externo, "gemini", "1.1").json()
    assert d["brand_id"] == "mutual" and d["category_id"] == "mutuales-seguridad"
    assert d["categoria"]["id"] == "mutuales-seguridad"
    assert d["plataforma"] == "gemini" and d["plataforma_nombre"] == "Gemini"
    assert d["pregunta"] == {
        "id": "1.1", "numero": "1.1", "nivel": "rubro", "nombre": "Recuerdo espontáneo",
        "texto": "Pregunta 1.1 (base)", "perfil": None,
        "leyenda": None}


def test_el_html_marca_la_mencion_y_no_trae_markdown_crudo(externo) -> None:
    con = _respuestas(externo, "gemini", "1.1").json()["respuestas"][0]
    assert con["aparece"] is True
    assert re.findall(r"<mark[^>]*>(.*?)</mark>", con["html"], flags=re.S) == [
        "Mutual de Seguridad"]
    for campo in ("html", "prompt_html"):
        assert "**" not in re.sub(r"<[^>]+>", "", con[campo])
    assert [m["mencion"] for m in con["menciones"]] == ["Mutual de Seguridad"]
    assert set(con["menciones"][0]) == {"mencion", "pos_char", "orden", "veces"}


def test_una_respuesta_de_rubro_sin_la_marca_se_devuelve_con_aparece_falso(
        externo) -> None:
    sin = _respuestas(externo, "gemini", "1.1").json()["respuestas"][1]
    assert sin["response_id"] == "g1-2"
    assert sin["aparece"] is False and sin["menciones"] == []
    assert "<mark" not in sin["html"] and sin["html"]


def test_copilot_en_una_pregunta_de_marca_es_200_con_lista_vacia(externo) -> None:
    r = _respuestas(externo, "copilot", "4.1")
    assert r.status_code == 200
    d = r.json()
    assert d["respuestas"] == []
    assert d["plataforma"] == "copilot"
    # La pregunta viaja igual: el front puede decir «sin medición» con ella.
    assert d["pregunta"]["id"] == "4.1" and d["pregunta"]["texto"]


def test_copilot_en_una_de_rubro_si_tiene_respuestas(externo) -> None:
    d = _respuestas(externo, "copilot", "1.1").json()
    assert len(d["respuestas"]) == 3


@pytest.mark.parametrize("perfil,esperada", [
    (None, "gemini-4.1-base"), ("base", "gemini-4.1-base"),
    ("financiero", "gemini-4.1-financiero"), ("laboral", "gemini-4.1-laboral")])
def test_el_perfil_elige_el_registro_y_ausente_es_base(
        externo, perfil, esperada) -> None:
    extra = {} if perfil is None else {"perfil": perfil}
    d = _respuestas(externo, "gemini", "4.1", **extra).json()
    assert [x["response_id"] for x in d["respuestas"]] == [esperada]
    assert d["pregunta"]["perfil"] == {
        "id": perfil or "base",
        "nombre": {"base": "Ciudadano", "financiero": "Financiero",
                   "laboral": "Laboral"}[perfil or "base"]}


def test_la_marca_no_recibe_las_respuestas_de_otra(externo) -> None:
    ids = [x["response_id"]
           for x in _respuestas(externo, "gemini", "4.1").json()["respuestas"]]
    assert "achs-4.1" not in ids


def test_perfil_en_una_pregunta_sin_registros_es_rechazado(externo) -> None:
    for pregunta in ("1.1", "2.2"):
        r = _respuestas(externo, "gemini", pregunta, perfil="laboral")
        # C5 no tiene 400: lo mal pedido es `invalid_request` (422).
        assert r.status_code == 422, (pregunta, r.text)
        assert r.json()["error"]["code"] == "invalid_request"


def test_un_perfil_que_no_existe_es_rechazado(externo) -> None:
    assert _respuestas(externo, "gemini", "4.1",
                       perfil="periodistico").status_code == 422


def test_pregunta_desconocida_da_404(externo) -> None:
    for pregunta in ("9.9", "4.2", ""):
        r = _respuestas(externo, "gemini", pregunta)
        assert r.status_code == 404, (pregunta, r.text)
        assert r.json()["error"]["code"] == "not_found"


def test_plataforma_desconocida_da_404(externo) -> None:
    r = _respuestas(externo, "bing", "1.1")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_marca_desconocida_da_404(externo) -> None:
    r = externo.get("/api/marca/no-existe/respuestas",
                    params={"plataforma": "gemini", "pregunta": "1.1"})
    assert r.status_code == 404


@pytest.mark.parametrize("pregunta", PRIVADAS)
def test_una_pregunta_privada_es_404_para_un_externo(externo, pregunta) -> None:
    r = _respuestas(externo, "gemini", pregunta)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    # Idéntica a una pregunta que no existe: no revela que está.
    otra = _respuestas(externo, "gemini", "9.9")
    assert r.json()["error"]["message"] == otra.json()["error"]["message"]


def test_la_privada_responde_igual_aunque_no_tenga_datos_para_un_externo(
        externo) -> None:
    """3.2 no tiene filas en la fixture: el 404 no depende de que haya datos."""
    assert _respuestas(externo, "gemini", "3.2").status_code == 404


def test_una_cuenta_de_artool_si_lee_la_privada(equipo) -> None:
    r = _respuestas(equipo, "gemini", "3.1")
    assert r.status_code == 200
    assert [x["response_id"] for x in r.json()["respuestas"]] == ["g31"]


def test_ninguna_respuesta_sale_con_busqueda_apagada(equipo) -> None:
    for plataforma, pregunta in [("gemini", "2.2"), ("gemini", "3.1"),
                                 ("gemini", "1.1"), ("chatgpt", "4.1")]:
        for x in _respuestas(equipo, plataforma, pregunta).json()["respuestas"]:
            assert x["web_search"] is not False, x["response_id"]
            assert not x["response_id"].endswith("nosearch")


def test_una_fila_con_error_no_se_muestra(equipo) -> None:
    ids = [x["response_id"]
           for x in _respuestas(equipo, "gemini", "2.2").json()["respuestas"]]
    assert "g22-error" not in ids


def test_el_filtro_de_busqueda_tambien_vive_en_la_app_no_solo_en_el_store() -> None:
    """Un store que se olvida del predicado no puede dejar pasar las
    variantes sin búsqueda: la app las vuelve a descartar."""

    class Ingenuo(PanelStoreEstatico):
        def respuestas_de_marca(self, brand_id, category_id, plataforma,
                                reactivo_id, nivel, registro):
            return sorted(
                (f for f in self._d["respuestas_crudas"]
                 if f["plataforma"] == plataforma
                 and f["reactivo_id"] == reactivo_id
                 and f.get("brand_id") == brand_id),
                key=lambda f: f["run_index"])

    c = _cliente("t-equipo", Ingenuo(datos()))
    ids = [x["response_id"]
           for x in _respuestas(c, "gemini", "2.2").json()["respuestas"]]
    assert "g22-nosearch" not in ids and "g22" in ids


def test_las_dos_rutas_piden_credencial() -> None:
    c = TestClient(_app())
    assert c.get("/api/marca/mutual/respuestas/opciones").status_code == 401
    assert c.get("/api/marca/mutual/respuestas",
                 params={"plataforma": "gemini", "pregunta": "1.1"}
                 ).status_code == 401


def test_faltar_plataforma_o_pregunta_es_un_pedido_invalido(externo) -> None:
    assert externo.get("/api/marca/mutual/respuestas").status_code == 422


def test_la_categoria_elige_la_ficha_como_en_la_ficha(externo) -> None:
    r = externo.get("/api/marca/mutual/respuestas/opciones",
                    params={"categoria": "mutuales-seguridad"})
    assert r.status_code == 200
    assert r.json()["category_id"] == "mutuales-seguridad"


# ── El almacén ────────────────────────────────────────────────────────────


def test_las_dos_consultas_de_bigquery_comparten_el_predicado_mostrable() -> None:
    """La consulta real no se ejecuta acá (eso lo hace el oráculo): lo que se
    exige es que las dos lleven el predicado de corrida, estado y búsqueda."""
    from segunlaia.api.panel import store as m

    class Captura(m.BigQueryPanelStore):
        def __init__(self):
            self.sqls = []

        def _q(self, sql, **extra):
            self.sqls.append((sql, extra))
            return []

    s = Captura()
    s.catalogo_de_respuestas("mutual", "mutuales-seguridad")
    s.respuestas_de_marca("mutual", "mutuales-seguridad", "gemini", "1.1",
                          "category", "base")
    s.respuestas_de_marca("mutual", "mutuales-seguridad", "gemini", "4.1",
                          "brand", "laboral")
    assert len(s.sqls) == 3
    for sql, _ in s.sqls:
        assert "r.run_id = @run_id" in sql
        assert "r.status = 'ok'" in sql
        assert "r.web_search IS NOT FALSE" in sql
    rubro, marca = s.sqls[1][0], s.sqls[2][0]
    assert "r.level = 'category' AND r.category_id = @category_id" in rubro
    assert "r.level = 'brand'" not in rubro
    assert "r.level = 'brand' AND r.brand_id = @brand_id" in marca
    assert "ORDER BY r.run_index" in rubro
    with pytest.raises(ValueError):
        s.respuestas_de_marca("mutual", "x", "gemini", "1.1", "otro", "base")
