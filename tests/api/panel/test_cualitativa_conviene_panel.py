"""«¿Conviene?» (la 4.1) en la zona cualitativa del panel, y «Cómo describen a
la marca» solo con la 2.1 base.

* Las miradas son solo las que la marca tiene, en el orden de los registros,
  con nombre, definición, posturas y columnas escritos por el servidor.
* El nombre de la mirada del registro base sale del sujeto de la categoría
  con que se le hacen las preguntas de marca (la primera preguntable); el del
  financiero, de si la marca se mide por solidez.
* Un pin v1 (sin 4.1 extraída, con la 2.1 en tres registros) no se rompe:
  «¿Conviene?» llega `null` y la descripción solo trae el registro base.

Filas SINTÉTICAS; sin BigQuery.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from segunlaia.api.panel import cualitativa as Q
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.config import Brand
from segunlaia.cualitativa import consolidar
from tests.api.panel import datos_grupos as G
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.test_cualitativa_ruta import _i, _r

RESPUESTAS = [
    _r("b1", "chatgpt", "4.1"), _r("b2", "gemini", "4.1"), _r("b3", "claude", "4.1"),
    _r("l1", "chatgpt", "4.1", registro="laboral"),
    _r("d1", "chatgpt", "2.1"), _r("d2", "chatgpt", "2.1", registro="financiero"),
]
ITEMS = [
    _i("b1", "chatgpt", "4.1", "conviene", campo="veredicto", clave="depende",
       valor="depende", cita="Depende de lo que busques."),
    _i("b1", "chatgpt", "4.1", "conviene", campo="a_favor", tema="digital", orden=1,
       valor="buena aplicación"),
    _i("b2", "gemini", "4.1", "conviene", campo="veredicto", clave="favorable",
       valor="sí", cita="Sí, conviene."),
    _i("b2", "gemini", "4.1", "conviene", campo="a_favor", tema="digital", orden=1,
       valor="app sólida"),
    _i("b3", "claude", "4.1", "conviene", campo="saber_antes", tema="precio",
       valor="revisa las comisiones"),
    _i("l1", "chatgpt", "4.1", "conviene", registro="laboral", campo="en_contra",
       tema="clima_laboral", valor="jefaturas exigentes"),
    _i("d1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Es un banco."),
    _i("d2", "chatgpt", "2.1", "descripcion", registro="financiero",
       campo="primera_oracion", cita="Su utilidad creció."),
]


#: Lo que el store guarda como `prompt_text` de cada registro de la 4.1.
PREGUNTAS = {
    "base": ["¿Me conviene afiliarme a Marca A en Chile? ¿Qué debería saber antes?"],
    "laboral": ["¿Conviene trabajar en Marca A en Chile? ¿Qué debería saber antes sobre sus condiciones y su clima laboral?"],
}


def _cliente(respuestas=RESPUESTAS, items=ITEMS, jerarquia=None, preguntas=PREGUNTAS):
    d = G.datos()
    d["extraccion"] = {"a": (list(respuestas), list(items))}
    d["preguntas_conviene"] = {"a": preguntas}
    app = create_panel_app(
        PanelStoreEstatico(d), logos=CatalogoLogos(), token_verifier=_verificador_falso,
        jerarquia=jerarquia or G.jerarquia(), resolutor=resolutor_del_equipo_y_altas(()))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _publica(**k):
    r = _cliente(**k).get("/api/marca/a/cualitativa")
    assert r.status_code == 200
    return r.json()["publica"]


def test_solo_las_miradas_con_respuestas_en_el_orden_de_los_registros():
    c = _publica()["conviene"]
    assert [(l["id"], l["lente"], l["nombre"]) for l in c["lentes"]] == [
        ("base", "consumidor", "Ciudadano"), ("laboral", "trabajo", "Trabajo")]
    assert c["texto"] == "Preguntamos si conviene la marca desde 2 miradas."
    assert all(l["definicion"] for l in c["lentes"])


def test_veredictos_con_superficie_y_postura_y_conteo_por_postura():
    base = _publica()["conviene"]["lentes"][0]
    assert base["m_ia"] == 3
    assert [(v["superficie"], v["postura_nombre"], v["cita"], v["response_id"])
            for v in base["veredictos"]] == [
        ("ChatGPT", "Depende", "Depende de lo que busques.", "b1"),
        ("Gemini", "Favorable", "Sí, conviene.", "b2")]
    assert [(p["nombre"], p["n"]) for p in base["posturas"]] == [
        ("Favorable", 1), ("Depende", 1), ("Desfavorable", 0)]


def test_columnas_con_nombre_tema_y_cita_escritos_por_el_servidor():
    base = _publica()["conviene"]["lentes"][0]
    assert [c["nombre"] for c in base["columnas"]] == ["A favor", "En contra", "Antes de decidir"]
    fav, = base["columnas"][0]["filas"]
    assert (fav["tema_nombre"], fav["n_ia"], fav["m_ia"], fav["superficies"]) == (
        "Canales digitales", 2, 3, ["chatgpt", "gemini"])
    assert fav["cita"]["superficie"] in ("ChatGPT", "Gemini")
    assert base["columnas"][1]["filas"] == []
    assert base["columnas"][2]["filas"][0]["tema_nombre"] == "Precio y costos"


def test_la_descripcion_solo_trae_el_registro_base_aunque_haya_2_1_financiera():
    d = _publica()["como_te_describen"]
    assert set(d) == {"base"}
    assert [s["primera_oracion"] for s in d["base"]["superficies"]] == ["Es un banco."]


def test_un_pin_v1_sin_4_1_no_trae_conviene():
    resps = [r for r in RESPUESTAS if r["reactivo_id"] != "4.1"]
    items = [i for i in ITEMS if i["reactivo_id"] != "4.1"]
    p = _publica(respuestas=resps, items=items)
    assert p["conviene"] is None
    assert p["como_te_describen"]["base"]["superficies"]


def _jerarquia(sujeto_de_c1: str, tipo_entidad: str = "") -> Jerarquia:
    marcas = tuple(Brand(brand_id=b.brand_id, name=b.name, aliases=[], category_id=b.category_id,
                         categorias_extra=b.categorias_extra, marca_madre=b.marca_madre,
                         tipo_entidad=tipo_entidad if b.brand_id == "a" else "")
                   for b in G.MARCAS)
    return Jerarquia(marcas, dict(G.PREGUNTABLES), {"c1": sujeto_de_c1, "c2": "persona"})


def test_en_una_industria_la_mirada_base_es_comunidad():
    """En un rubro exportador la mirada base es la comunidad, y la definición
    dice que ahí no hay un consumidor final."""
    c = _publica(jerarquia=_jerarquia("industria"))["conviene"]
    assert [(l["lente"], l["nombre"]) for l in c["lentes"]] == [("comunidad", "Comunidad"), ("trabajo", "Trabajo")]
    d = c["lentes"][0]["definicion"]
    assert "vecina" in d and "no hay un consumidor final" in d and "comunidades" in d, d


def test_en_un_rubro_de_empresas_la_mirada_base_es_la_empresa_cliente():
    c = _publica(jerarquia=_jerarquia("empresa"))["conviene"]
    assert (c["lentes"][0]["lente"], c["lentes"][0]["nombre"]) == ("empresa", "Empresa cliente")
    assert "empresa cliente" in c["lentes"][0]["definicion"], c["lentes"][0]["definicion"]


def test_la_mirada_base_cambia_de_nombre_y_de_definicion_segun_el_sujeto():
    base = {s: consolidar.lente_de_conviene("base", sujeto=s) for s in ("persona", "empresa", "proveedor", "industria")}
    assert {s: Q.NOMBRES_DE_LENTE[l] for s, l in base.items()} == {
        "persona": "Ciudadano", "empresa": "Empresa cliente",
        "proveedor": "Proveedor", "industria": "Comunidad"}
    assert len({Q.DEFINICIONES_DE_LENTE[l] for l in base.values()}) == 4


def test_la_mirada_financiera_de_una_institucion_sin_fines_de_lucro_es_solidez():
    resps = RESPUESTAS + [_r("f1", "chatgpt", "4.1", registro="financiero")]
    c = _publica(respuestas=resps, jerarquia=_jerarquia("empresa", "sin_fines_de_lucro"))["conviene"]
    assert [l["nombre"] for l in c["lentes"]] == ["Empresa cliente", "Solidez financiera", "Trabajo"]
    assert c["texto"] == "Preguntamos si conviene la marca desde 3 miradas."


def test_la_mirada_usa_la_primera_categoria_preguntable():
    j = _jerarquia("persona")
    j2 = Jerarquia(j.marcas, dict(j.preguntables), {"c1": "industria", "c2": "empresa"})
    assert j2.mirada_de_conviene("b") == {"sujeto": "industria", "solidez": False}
    assert j2.mirada_de_conviene("c") == {"sujeto": "empresa", "solidez": False}
    assert j2.mirada_de_conviene("puro") == {"sujeto": None, "solidez": False}
    assert j2.mirada_de_conviene("no-existe") == {"sujeto": None, "solidez": False}
    assert _jerarquia("persona", "entidad_publica").mirada_de_conviene("a")["solidez"] is True


def test_la_jerarquia_del_yaml_trae_el_sujeto_de_cada_categoria():
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[3]
    j = Jerarquia.desde_yaml(raiz / "data" / "brands.alpha.yaml",
                             raiz / "data" / "categories.alpha.yaml")
    # La categoría especial (grupos) no se pregunta y no declara sujeto.
    assert j.sujetos and set(j.sujetos.values()) - {""} <= {"persona", "empresa", "proveedor", "industria"}
    con_pregunta = [b for b in j.preguntables if j.preguntables[b]]
    assert all(j.mirada_de_conviene(b)["sujeto"] for b in con_pregunta)


def test_una_mirada_oculta_por_el_administrador_pierde_la_fila():
    from segunlaia.cualitativa import consolidar

    f = Q.ficha_para_pantalla(RESPUESTAS, ITEMS, (), es_de_la_organizacion=True,
                              decisiones={"conviene|base|a_favor|digital|": {"oculto": True}})
    base = f["publica"]["conviene"]["lentes"][0]
    assert base["columnas"][0]["filas"] == []
    assert f["ocultos"]["conviene"] == {"n": 1, "texto": Q.texto_de_ocultos(1)}
    assert "conviene" in consolidar.SECCIONES_QUE_SE_OCULTAN


def test_un_texto_de_una_mirada():
    assert Q.texto_de_miradas(1) == "Preguntamos si conviene la marca desde una mirada."


def test_cada_mirada_trae_la_pregunta_exacta_que_se_envio_a_las_ia():
    """Cambiar de mirada cambia la pregunta, y cada una es el `prompt_text` de
    su registro tal cual (con la marca ya sustituida), no una paráfrasis."""
    base, laboral = _publica()["conviene"]["lentes"]
    assert base["pregunta"] == PREGUNTAS["base"][0]
    assert laboral["pregunta"] == PREGUNTAS["laboral"][0]
    assert base["pregunta"] != laboral["pregunta"]


def test_sin_texto_guardado_o_con_dos_formulaciones_no_se_muestra_pregunta():
    sin = _publica(preguntas={"base": PREGUNTAS["base"]})["conviene"]["lentes"]
    assert [l["pregunta"] for l in sin] == [PREGUNTAS["base"][0], None]
    dos = _publica(preguntas={"base": ["una", "otra"], "laboral": ["  "]})["conviene"]["lentes"]
    assert [l["pregunta"] for l in dos] == [None, None]


def test_la_consulta_de_preguntas_lee_el_prompt_de_las_mismas_respuestas_que_la_extraccion():
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_cualitativa_ruta import RUN, ClienteConFilas

    c = ClienteConFilas([{"registro": "base", "prompt_text": "P base"},
                         {"registro": "laboral", "prompt_text": "P laboral"},
                         {"registro": "laboral", "prompt_text": "P otra"}])
    out = st.BigQueryPanelStore(c).preguntas_de_conviene("afp-cuprum")
    assert out == {"base": ["P base"], "laboral": ["P laboral", "P otra"]}
    (sql, params), = c.consultas
    assert st.TABLA_RESPUESTAS in sql and st.TABLA_EXTRACCION_RESPUESTAS in sql
    assert "r.prompt_text" in sql and "reactivo_id = '4.1'" in sql
    assert "e.extractor_version = @extractor_version" in sql and "e.brand_id = @brand_id" in sql
    assert params["run_id"] == RUN and params["brand_id"] == "afp-cuprum"


def test_la_consulta_de_preguntas_usa_la_version_del_almacen_y_no_la_constante():
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_cualitativa_ruta import ClienteConFilas

    c = ClienteConFilas([])
    st.BigQueryPanelStore(c, extractor_version="xc2-000000000000").preguntas_de_conviene("afp-cuprum")
    (_, params), = c.consultas
    assert params["extractor_version"] == "xc2-000000000000"
