"""Sección `conviene` (reactivo 4.1) del extractor y su consolidación por
mirada; «Cómo te describen» solo con la 2.1 base. Filas y salidas SINTÉTICAS."""
import pytest

from apoyo_cualitativa import (
    fila_item as I, fila_respuesta as R, item_modelo, salida)
from segunlaia.cualitativa import consolidar as C
from segunlaia.cualitativa import esquema, prompt, taxonomia as T, version


def _v(*items):
    return esquema.validar_salida(salida(*items), "4.1")


# ------------------------------------------------------------------ esquema

def test_la_41_produce_la_seccion_conviene_y_es_publica():
    assert T.SECCION_DE_REACTIVO["4.1"] == "conviene"
    assert "conviene" in T.SECCIONES and "conviene" not in T.ZONA_PRIVADA


def test_el_veredicto_lleva_la_postura_en_clave_y_nada_de_tema():
    v = _v(item_modelo(seccion="conviene", campo="veredicto", clave="depende",
                       tema="precio", signo="+", valor="depende del perfil", cita="c"))
    it, = v.items
    assert (it["campo"], it["clave"], it["tema"], it["signo"]) == (
        "veredicto", "depende", None, None)


@pytest.mark.parametrize("postura", ["si", None, "conviene", "Favorable"])
def test_un_veredicto_con_postura_fuera_de_las_tres_se_descarta(postura):
    v = _v(item_modelo(seccion="conviene", campo="veredicto", clave=postura,
                       valor="x", cita="c"))
    assert v.items == [] and len(v.descartados) == 1


def test_un_veredicto_con_tema_otro_sin_libre_no_se_descarta():
    v = _v(item_modelo(seccion="conviene", campo="veredicto", clave="favorable",
                       tema="otro", valor="x", cita="c"))
    assert [i["clave"] for i in v.items] == ["favorable"]


def test_a_lo_mas_un_veredicto_por_respuesta_vale_el_primero():
    v = _v(item_modelo(seccion="conviene", campo="veredicto", clave="favorable", valor="a", cita="c"),
           item_modelo(seccion="conviene", campo="a_favor", tema="precio", valor="b", cita="c"),
           item_modelo(seccion="conviene", campo="veredicto", clave="desfavorable", valor="c", cita="c"))
    assert [(i["campo"], i["clave"]) for i in v.items] == [("veredicto", "favorable"), ("a_favor", None)]
    assert v.descartados == [(2, "veredicto repetido")]


def test_las_listas_llevan_tema_de_su_taxonomia_y_sin_clave_ni_signo():
    v = _v(item_modelo(seccion="conviene", campo="en_contra", tema="clima_laboral",
                       clave="jefaturas", signo="-", organismo="DT", sujeto="marca",
                       valor="jefaturas exigentes", cita="c"),
           item_modelo(seccion="conviene", campo="saber_antes", tema="otro",
                       tema_libre="Plazo de portabilidad", valor="x", cita="c"))
    a, b = v.items
    assert (a["tema"], a["clave"], a["signo"], a["organismo"], a["sujeto"]) == (
        "clima_laboral", None, None, None, None)
    assert (b["tema"], b["tema_libre"]) == ("otro", "Plazo de portabilidad")


@pytest.mark.parametrize("item,motivo", [
    (dict(campo="a_favor", tema="libre_competencia"), "taxonomía de conviene"),
    (dict(campo="a_favor", tema=None), "taxonomía de conviene"),
    (dict(campo="que_es", tema="precio"), "campo que_es en conviene"),
    (dict(campo="saber_antes", tema="otro"), "tema otro sin tema_libre"),
])
def test_items_que_violan_la_seccion_se_descartan(item, motivo):
    v = _v(item_modelo(seccion="conviene", valor="x", cita="c", **item))
    assert v.items == [] and motivo in v.descartados[0][1]


def test_un_item_conviene_en_otro_reactivo_se_descarta():
    v = esquema.validar_salida(salida(item_modelo(
        seccion="conviene", campo="a_favor", tema="precio", valor="x", cita="c")), "2.2")
    assert v.items == [] and "seccion conviene" in v.descartados[0][1]


def test_el_esquema_admite_los_campos_temas_y_la_seccion():
    p = esquema.ESQUEMA["properties"]["items"]["items"]["properties"]
    assert "conviene" in p["seccion"]["enum"]
    assert set(T.CAMPOS_CONVIENE) <= set(p["campo"]["anyOf"][0]["enum"])
    assert set(T.TEMAS_CONVIENE) <= set(p["tema"]["anyOf"][0]["enum"])


# ------------------------------------------------------- prompt y versión

def test_el_prompt_explica_la_seccion_con_sus_campos_posturas_y_temas():
    s = prompt.SISTEMA.split("### conviene (reactivo 4.1)")[1].split("\n## ")[0]
    for k in T.CAMPOS_CONVIENE + T.POSTURAS:
        assert f'"{k}"' in s or f"`{k}`" in s, k
    lista = s.split("uno de ")[1].split(".")[0]
    assert lista == ", ".join(T.TEMAS_CONVIENE)


def test_el_mensaje_de_una_41_nombra_la_seccion():
    m = prompt.mensaje_usuario(marca="M", alias=[], reactivo_id="4.1", registro="laboral",
                               web_search=True, pregunta="¿Conviene trabajar en M?", respuesta="r")
    assert "Sección: conviene" in m and "registro laboral" in m


def test_las_reglas_suben_a_2_y_el_rotulo_depende_de_la_taxonomia_nueva(monkeypatch):
    assert version.extractor_version().startswith("xc2-")
    antes = version.extractor_version()
    monkeypatch.setattr(T, "TEMAS_CONVIENE", T.TEMAS_CONVIENE + ("nuevo",))
    assert version.extractor_version() != antes
    monkeypatch.undo()
    monkeypatch.setattr(T, "POSTURAS", ("si", "no"))
    assert version.extractor_version() != antes


# ---------------------------------------------------------- consolidación

def _ficha(resps, items):
    return C.ficha_cualitativa(resps, items)


def _conv(plat, rid, registro, campo, **k):
    return I(rid, plat, "4.1", "conviene", registro=registro, campo=campo, **k)


def test_un_pin_v1_sin_41_deja_conviene_vacio_en_los_tres_registros():
    resps = [R("d1", "chatgpt", "2.1"), R("d2", "chatgpt", "2.1", registro="financiero")]
    items = [I("d1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Es un banco."),
             I("d2", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Su utilidad...",
               registro="financiero")]
    f = _ficha(resps, items)
    assert f["conviene"] == {"base": None, "financiero": None, "laboral": None}
    assert set(f["como_te_describen"]) == {"base"}
    assert [s["primera_oracion"] for s in f["como_te_describen"]["base"]["superficies"]] == ["Es un banco."]


def test_conviene_por_registro_con_veredicto_por_superficie_y_listas_por_tema():
    resps = [R("a", "chatgpt", "4.1"), R("b", "gemini", "4.1"), R("c", "claude", "4.1"),
             R("l", "chatgpt", "4.1", registro="laboral", con_fuente=False)]
    items = [
        _conv("chatgpt", "a", "base", "veredicto", clave="depende", valor="depende", cita="Depende."),
        _conv("chatgpt", "a", "base", "a_favor", tema="digital", valor="buena app", orden=1),
        _conv("chatgpt", "a", "base", "en_contra", tema="precio", valor="caro", orden=2),
        _conv("gemini", "b", "base", "veredicto", clave="favorable", valor="sí", cita="Sí conviene."),
        _conv("gemini", "b", "base", "a_favor", tema="digital", valor="app sólida", orden=1),
        _conv("claude", "c", "base", "saber_antes", tema="precio", valor="revisa comisiones"),
        _conv("chatgpt", "l", "laboral", "en_contra", tema="clima_laboral", valor="jefaturas"),
    ]
    f = _ficha(resps, items)["conviene"]
    assert f["financiero"] is None
    b = f["base"]
    assert b["m_ia"] == 3
    # Claude no concluye: no tiene veredicto (y sigue contando en m_ia).
    assert [(v["platform"], v["postura"], v["cita"]) for v in b["veredictos"]] == [
        ("chatgpt", "depende", "Depende."), ("gemini", "favorable", "Sí conviene.")]
    assert b["posturas"] == {"favorable": 1, "depende": 1, "desfavorable": 0}
    fav, = b["a_favor"]
    assert (fav["fila_id"], fav["tema"], fav["n_ia"], fav["m_ia"], fav["publicable"]) == (
        "conviene|base|a_favor|digital|", "digital", 2, 3, True)
    assert fav["superficies"] == ["chatgpt", "gemini"]
    contra, = b["en_contra"]
    assert (contra["n_ia"], contra["atenuado"]) == (1, True)
    assert b["saber_antes"][0]["cita"]["platform"] == "claude"
    lab = f["laboral"]
    assert lab["m_ia"] == 1 and lab["veredictos"] == []
    assert lab["posturas"] == {"favorable": 0, "depende": 0, "desfavorable": 0}
    assert lab["en_contra"][0]["una_ia_sin_fuente"] is True


def test_el_veredicto_de_una_superficie_es_el_primero_y_no_cuenta_dos_veces():
    resps = [R("a1", "chatgpt", "4.1"), R("a2", "chatgpt", "4.1")]
    items = [_conv("chatgpt", "a2", "base", "veredicto", clave="desfavorable", cita="No."),
             _conv("chatgpt", "a1", "base", "veredicto", clave="favorable", cita="Sí.")]
    b = _ficha(resps, items)["conviene"]["base"]
    assert [v["cita"] for v in b["veredictos"]] == ["Sí."]
    assert b["posturas"] == {"favorable": 1, "depende": 0, "desfavorable": 0}


def test_tema_otro_se_agrupa_por_su_tema_libre_y_las_citas_inventadas_no_entran():
    resps = [R("a", "chatgpt", "4.1"), R("b", "gemini", "4.1")]
    items = [_conv("chatgpt", "a", "base", "saber_antes", tema="otro", tema_libre="Plazo de cierre"),
             _conv("gemini", "b", "base", "saber_antes", tema="otro", tema_libre="plazo de  cierre"),
             _conv("gemini", "b", "base", "saber_antes", tema="otro", tema_libre="Seguro", orden=1),
             _conv("gemini", "b", "base", "veredicto", clave="favorable", orden=2,
                   verificacion="no_encontrada")]
    b = _ficha(resps, items)["conviene"]["base"]
    assert [(x["fila_id"], x["n_ia"]) for x in b["saber_antes"]] == [
        ("conviene|base|saber_antes|otro|plazo de cierre", 2),
        ("conviene|base|saber_antes|otro|seguro", 1)]
    assert b["veredictos"] == []


def test_una_respuesta_no_ok_no_entra_al_universo():
    resps = [R("a", "chatgpt", "4.1"), R("b", "gemini", "4.1", estado="invalida")]
    items = [_conv("chatgpt", "a", "base", "a_favor", tema="precio")]
    b = _ficha(resps, items)["conviene"]["base"]
    assert b["m_ia"] == 1 and b["a_favor"][0]["m_ia"] == 1


@pytest.mark.parametrize("registro,sujeto,solidez,lente", [
    ("base", None, False, "consumidor"),
    ("base", "persona", True, "consumidor"),
    ("base", "empresa", False, "empresa"),
    ("base", "proveedor", False, "proveedor"),
    ("base", "industria", False, "comunidad"),
    ("financiero", "industria", False, "inversionista"),
    ("financiero", None, True, "solidez"),
    ("laboral", "industria", True, "trabajo"),
    ("periodistico", None, False, None),
])
def test_la_mirada_de_cada_registro(registro, sujeto, solidez, lente):
    assert C.lente_de_conviene(registro, sujeto=sujeto, solidez=solidez) == lente
    if lente:
        assert lente in C.LENTES


def test_un_veredicto_guardado_con_postura_desconocida_no_se_muestra_ni_cuenta():
    resps = [R("a", "chatgpt", "4.1"), R("b", "gemini", "4.1")]
    items = [_conv("chatgpt", "a", "base", "veredicto", clave="quizas", cita="Quizás."),
             _conv("gemini", "b", "base", "veredicto", clave="favorable", cita="Sí.")]
    b = _ficha(resps, items)["conviene"]["base"]
    assert [v["platform"] for v in b["veredictos"]] == ["gemini"]
    assert sum(b["posturas"].values()) == 1
