"""Consolidación por marca (C19, «Lo que el panel lee por marca»). Filas
SINTÉTICAS con la forma de las tablas."""
import pytest

from apoyo_cualitativa import fila_item as I, fila_respuesta as R
from segunlaia.cualitativa import consolidar as C


def _attr(rid, pl, tema="precio", signo="-", **k):
    return I(rid, pl, "2.2", "atributo", tema=tema, signo=signo, **k)


def _ficha(resps, items, privada=False, org=None):
    return C.ficha_cualitativa(resps, items, org, incluir_privada=privada)


# ---------------------------------------------------- regla de publicación

def test_una_respuesta_no_se_publica():
    f = _ficha([R("r1", "chatgpt", "2.2")], [_attr("r1", "chatgpt")])
    a, = f["atributos_y_defectos"]
    assert (a["n"], a["n_ia"], a["publicable"], a["atenuado"]) == (1, 1, False, True)


def test_dos_respuestas_de_una_superficie_no_se_publican():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "chatgpt", "4.3")]
    items = [_attr("r1", "chatgpt"), I("r2", "chatgpt", "4.3", "atributo", tema="precio", signo="-")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["n_ia"], a["publicable"]) == (2, 1, False)


def test_dos_respuestas_de_dos_superficies_se_publican():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2"), R("r3", "claude", "2.2")]
    items = [_attr("r1", "chatgpt"), _attr("r2", "gemini")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["m"], a["n_ia"], a["m_ia"]) == (2, 3, 2, 3)
    assert a["publicable"] and not a["atenuado"]
    assert a["superficies"] == ["chatgpt", "gemini"]


def test_dos_items_de_la_misma_respuesta_cuentan_una_vez():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2")]
    items = [_attr("r1", "chatgpt", orden=0), _attr("r1", "chatgpt", orden=1)]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["publicable"]) == (1, False)


def test_cita_no_encontrada_no_cuenta():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2")]
    items = [_attr("r1", "chatgpt"), _attr("r2", "gemini", verificacion="no_encontrada")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["publicable"]) == (1, False)
    assert _ficha(resps, items)["predicado"]["citas_no_encontradas"] == 1


def test_respuesta_no_ok_no_cuenta_ni_en_m():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2", estado="invalida")]
    items = [_attr("r1", "chatgpt"), _attr("r2", "gemini")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["m"], a["m_ia"]) == (1, 1, 1)


def test_una_ia_sin_fuente():
    resps = [R("r1", "chatgpt", "2.2", con_fuente=False), R("r2", "gemini", "2.2")]
    a, = _ficha(resps, [_attr("r1", "chatgpt")])["atributos_y_defectos"]
    assert a["una_ia_sin_fuente"] and not a["con_fuente"]
    b, = _ficha(resps, [_attr("r2", "gemini")])["atributos_y_defectos"]
    assert not b["una_ia_sin_fuente"]


def test_signo_separa_grupos_y_otro_agrupa_por_tema_libre():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2")]
    items = [_attr("r1", "chatgpt", tema="calidad", signo="+"), _attr("r2", "gemini", signo="-"),
             _attr("r1", "chatgpt", tema="otro", tema_libre="Reputación", orden=1),
             _attr("r2", "gemini", tema="otro", tema_libre="reputacion", orden=1),
             _attr("r2", "gemini", tema="otro", tema_libre="Lealtad", orden=2)]
    f = _ficha(resps, items)["atributos_y_defectos"]
    claves = [(a["tema"], a["signo"], a["n"]) for a in f]
    assert ("otro", "-", 2) in claves and ("calidad", "+", 1) in claves and ("precio", "-", 1) in claves
    assert f[0]["tema"] == "otro" and f[0]["publicable"]


# ------------------------------------- un tema con los dos signos en una respuesta

def _por_signo(f, tema="precio"):
    return {a["signo"]: a for a in f["atributos_y_defectos"] if a["tema"] == tema}


def test_mismo_tema_con_los_dos_signos_en_una_respuesta_no_cuenta_en_ninguna_columna():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2"), R("r3", "claude", "2.2")]
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r1", "chatgpt", signo="-", orden=1),
             _attr("r2", "gemini", signo="-"), _attr("r3", "claude", signo="-")]
    p = _por_signo(_ficha(resps, items))
    assert "+" not in p                      # la fila de fortaleza desaparece (n = 0)
    assert (p["-"]["n"], p["-"]["m"]) == (2, 3)   # m no cambia; solo baja n
    assert p["-"]["response_ids"] == ["r2", "r3"]
    assert p["-"]["superficies"] == ["claude", "gemini"] and p["-"]["n_ia"] == 2


def test_la_cita_y_las_superficies_no_salen_de_una_respuesta_anulada():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2")]
    items = [_attr("r1", "chatgpt", signo="+", cita="mixta"),
             _attr("r1", "chatgpt", signo="-", cita="mixta", orden=1),
             _attr("r1", "chatgpt", signo="-", cita="mixta larga y mas", orden=2, tema="calidad"),
             _attr("r2", "gemini", signo="-", cita="limpia")]
    a = _por_signo(_ficha(resps, items))["-"]
    assert a["cita"]["response_id"] == "r2" and a["cita"]["texto"] == "limpia"
    assert a["superficies"] == ["gemini"] and a["n_ia"] == 1 and a["m_ia"] == 2


def _resps(*pares):
    return [R(f"r{k}", p, "2.2") for k, p in enumerate(pares, 1)]


def test_neto_con_mas_positivos_va_a_fortalezas_con_n_igual_al_neto():
    resps = _resps("chatgpt", "gemini", "claude", "copilot")
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r2", "gemini", signo="+"),
             _attr("r3", "claude", signo="+"), _attr("r4", "copilot", signo="-")]
    f = _ficha(resps, items)["atributos_y_defectos"]
    a, = f
    assert (a["signo"], a["n"], a["m"]) == ("+", 2, 4)
    assert a["fila_id"] == "atributo|precio||+"
    assert a["publicable"] and not a["atenuado"]
    assert a["n_ia"] == 3 and a["superficies"] == ["chatgpt", "claude", "gemini"]


def test_neto_con_mas_negativos_va_a_defectos_y_la_cita_es_de_su_signo():
    resps = _resps("chatgpt", "gemini", "claude")
    items = [_attr("r1", "chatgpt", signo="+", cita="elogio"), _attr("r2", "gemini", signo="-", cita="queja uno"),
             _attr("r3", "claude", signo="-", cita="queja dos")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["signo"], a["n"], a["m"]) == ("-", 1, 3)
    assert a["cita"]["texto"].startswith("queja") and a["cita"]["response_id"] in ("r2", "r3")
    assert not a["publicable"] and a["atenuado"]   # n = 1 < 2


def test_la_fila_expone_cuantas_respuestas_la_dan_con_cada_signo():
    resps = _resps("chatgpt", "gemini", "claude", "copilot", "perplexity")
    items = [_attr("r1", "chatgpt", signo="-"), _attr("r2", "gemini", signo="-"),
             _attr("r3", "claude", signo="-"), _attr("r4", "copilot", signo="+"),
             _attr("r5", "perplexity", signo="+"), _attr("r5", "perplexity", signo="-", orden=1)]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    # r5 es ambigua y no cuenta: 3 lo critican, 1 lo destaca
    assert (a["signo"], a["n"], a["n_mas"], a["n_menos"]) == ("-", 2, 1, 3)


def test_un_tema_de_un_solo_lado_tiene_cero_del_otro():
    resps = _resps("chatgpt", "gemini")
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r2", "gemini", signo="+")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["n"], a["n_mas"], a["n_menos"]) == (2, 2, 0)


def test_empate_no_deja_fila_en_ninguna_columna():
    resps = _resps("chatgpt", "gemini")
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r2", "gemini", signo="-")]
    assert _ficha(resps, items)["atributos_y_defectos"] == []


def test_las_ambiguas_se_anulan_antes_de_calcular_el_neto():
    # r1 y r2 son mixtas: sin ellas quedan 1 «+» (r3) contra 0 «-»: neto +1, no 2-1
    resps = _resps("chatgpt", "gemini", "claude", "copilot")
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r1", "chatgpt", signo="-", orden=1),
             _attr("r2", "gemini", signo="+"), _attr("r2", "gemini", signo="-", orden=1),
             _attr("r3", "claude", signo="+"), _attr("r4", "copilot", signo="-"),
             _attr("r4", "copilot", signo="+", orden=1)]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["signo"], a["n"], a["m"]) == ("+", 1, 4)


def test_neto_por_tema_libre_normalizado_en_otro():
    resps = _resps("chatgpt", "gemini", "claude")
    items = [_attr("r1", "chatgpt", tema="otro", tema_libre="Reputación", signo="+"),
             _attr("r2", "gemini", tema="otro", tema_libre="reputacion", signo="-"),
             _attr("r3", "claude", tema="otro", tema_libre="Lealtad", signo="-")]
    f = _ficha(resps, items)["atributos_y_defectos"]
    assert [(a["tema_libre"], a["signo"], a["n"]) for a in f] == [("Lealtad", "-", 1)]


def test_otro_con_tema_libre_distinto_no_se_anula():
    resps = [R("r1", "chatgpt", "2.2")]
    items = [_attr("r1", "chatgpt", tema="otro", tema_libre="Reputación", signo="+"),
             _attr("r1", "chatgpt", tema="otro", tema_libre="Lealtad", signo="-", orden=1)]
    f = _ficha(resps, items)["atributos_y_defectos"]
    assert sorted((a["tema_libre"], a["signo"]) for a in f) == [("Lealtad", "-"), ("Reputación", "+")]


def test_otro_con_el_mismo_tema_libre_normalizado_y_dos_signos_se_anula():
    resps = [R("r1", "chatgpt", "2.2")]
    items = [_attr("r1", "chatgpt", tema="otro", tema_libre="Reputación", signo="+"),
             _attr("r1", "chatgpt", tema="otro", tema_libre="reputacion", signo="-", orden=1)]
    assert _ficha(resps, items)["atributos_y_defectos"] == []


def test_la_respuesta_mixta_de_un_otro_no_aporta_superficie_ni_cita():
    resps = _resps("chatgpt", "gemini", "claude")
    items = [_attr("r1", "chatgpt", tema="otro", tema_libre="Reputación", signo="+", cita="mixta"),
             _attr("r1", "chatgpt", tema="otro", tema_libre="reputacion", signo="-", orden=1),
             _attr("r2", "gemini", tema="otro", tema_libre="Reputación", signo="+", cita="limpia"),
             _attr("r3", "claude", tema="otro", tema_libre="Reputación", signo="+", cita="limpia")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["signo"], a["n"]) == ("+", 2)
    assert a["superficies"] == ["claude", "gemini"] and a["cita"]["texto"] == "limpia"


def test_la_anulacion_es_por_respuesta_no_por_reactivo():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "4.3")]
    items = [_attr("r1", "chatgpt", signo="+"), _attr("r1", "chatgpt", signo="-", orden=1),
             I("r2", "gemini", "4.3", "atributo", tema="precio", signo="+")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert (a["signo"], a["n"], a["m"]) == ("+", 1, 2)


def test_las_quejas_no_se_anulan_por_signo():
    resps = [R("q1", "chatgpt", "3.3")]
    items = [I("q1", "chatgpt", "3.3", "queja", tema="precio", signo="+"),
             I("q1", "chatgpt", "3.3", "queja", tema="precio", signo="-", orden=1)]
    q, = _ficha(resps, items, privada=True)["quejas"]
    assert q["n"] == 1


def test_orden_publicable_primero_y_luego_n_ia():
    resps = [R(f"r{i}", p, "2.2") for i, p in enumerate(["chatgpt", "gemini", "claude"])]
    items = [_attr("r0", "chatgpt", tema="calidad"),
             _attr("r0", "chatgpt", tema="precio", orden=1), _attr("r1", "gemini", tema="precio"),
             _attr("r0", "chatgpt", tema="digital", orden=2), _attr("r1", "gemini", tema="digital", orden=1),
             _attr("r2", "claude", tema="digital")]
    assert [a["tema"] for a in _ficha(resps, items)["atributos_y_defectos"]] == \
        ["digital", "precio", "calidad"]


def test_cita_de_ejemplo_prefiere_exacta_y_la_superficie_con_mas_respuestas():
    resps = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2"), R("r3", "gemini", "4.3")]
    items = [_attr("r1", "chatgpt", cita="la más larga de todas las citas"),
             _attr("r2", "gemini", cita="corta", verificacion="normalizada"),
             I("r3", "gemini", "4.3", "atributo", tema="precio", signo="-", cita="media")]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert a["cita"]["platform"] == "gemini" and a["cita"]["texto"] == "media"


# --------------------------------------------------------------- zonas

def _completo():
    resps = [R("d1", "chatgpt", "2.1"), R("e1", "chatgpt", "3.1"),
             R("q1", "chatgpt", "3.3"), R("f1", "chatgpt", "5.2")]
    items = [I("d1", "chatgpt", "2.1", "descripcion", campo="que_es", clave="banco"),
             I("e1", "chatgpt", "3.1", "episodio", tema="regulatorio", organismo="CMF", anio=2024),
             I("q1", "chatgpt", "3.3", "queja", tema="precio", signo="-"),
             I("f1", "chatgpt", "5.2", "ficha", campo="fundacion", valor="1893")]
    return resps, items


def test_sin_privada_los_episodios_y_las_quejas_no_existen_y_la_ficha_si():
    f = _ficha(*_completo(), privada=False)
    for k in ("episodios", "quejas"):
        assert k not in f
    assert set(f) == {"brand_id", "predicado", "como_te_describen", "conviene",
                      "atributos_y_defectos", "ficha_segun_ias"}
    assert f["ficha_segun_ias"]["matriz"]["fundacion"]["chatgpt"]["valor"] == "1893"


def test_la_ficha_segun_las_ias_es_publica_en_la_taxonomia():
    from segunlaia.cualitativa import taxonomia

    assert taxonomia.ZONA_PRIVADA == {"episodio", "queja"}
    assert "ficha" not in taxonomia.ZONA_PRIVADA


def test_la_ficha_es_la_misma_con_y_sin_privada():
    assert (_ficha(*_completo(), privada=False)["ficha_segun_ias"]
            == _ficha(*_completo(), privada=True)["ficha_segun_ias"])


def test_con_privada_estan():
    f = _ficha(*_completo(), privada=True)
    assert f["episodios"][0]["organismo"] == "CMF"
    assert f["quejas"][0]["tema"] == "precio"
    assert f["ficha_segun_ias"]["matriz"]["fundacion"]["chatgpt"]["valor"] == "1893"


def test_privada_por_omision_es_falsa():
    f = C.ficha_cualitativa(*_completo())
    assert "episodios" not in f and "quejas" not in f


def test_mezclar_versiones_o_marcas_levanta():
    resps, items = _completo()
    with pytest.raises(ValueError):
        C.ficha_cualitativa(resps + [R("x", "gemini", "2.2", version="xc1-111111111111")], items)
    with pytest.raises(ValueError):
        C.ficha_cualitativa(resps + [R("x", "gemini", "2.2", brand="otra")], items)


def test_sin_filas_devuelve_secciones_vacias():
    f = C.ficha_cualitativa([], [], incluir_privada=True)
    assert f["predicado"]["respuestas"] == 0 and f["atributos_y_defectos"] == []
    assert f["como_te_describen"] == {"base": None}
    assert f["conviene"] == {"base": None, "financiero": None, "laboral": None}
    assert f["episodios"] == [] and f["ficha_segun_ias"]["consenso"]["fundacion"] is None


# ------------------------------------------------------------ descripción

def test_descripcion_solo_del_registro_base_y_por_clave():
    """La 2.1 va solo en base desde la batería v2. Un pin v1 trae también
    financiero y laboral: no entran (ni como bloque ni como clave en null)."""
    resps = [R("b1", "chatgpt", "2.1"), R("b2", "gemini", "2.1"),
             R("f1", "chatgpt", "2.1", registro="financiero")]
    items = [I("b1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Primera A."),
             I("b1", "chatgpt", "2.1", "descripcion", campo="que_es", clave="Banco privado", orden=1),
             I("b2", "gemini", "2.1", "descripcion", campo="que_es", clave="banco  privado"),
             I("b2", "gemini", "2.1", "descripcion", campo="primera_oracion", cita="Primera B.", orden=1),
             I("f1", "chatgpt", "2.1", "descripcion", campo="que_ofrece", clave="tarjetas",
               registro="financiero")]
    c = _ficha(resps, items)["como_te_describen"]
    assert set(c) == {"base"}
    assert [s["primera_oracion"] for s in c["base"]["superficies"]] == ["Primera A.", "Primera B."]
    q, = c["base"]["que_es"]
    assert (q["n_ia"], q["m_ia"], q["publicable"]) == (2, 2, True)
    assert q["m_ia"] == 2  # la respuesta financiera no cuenta en el universo
    assert c["base"]["de_quien_es"] == []


# -------------------------------------------------------------- episodios

def test_episodios_se_consolidan_por_organismo_canonico_anio_y_tema():
    resps = [R("a", "chatgpt", "3.1"), R("b", "gemini", "3.2"), R("c", "claude", "3.1")]
    items = [I("a", "chatgpt", "3.1", "episodio", tema="regulatorio", organismo="CMF", anio=2025, monto="UF 617,98"),
             I("b", "gemini", "3.2", "episodio", tema="regulatorio",
               organismo="Comisión para el Mercado Financiero", anio=2025, monto="UF 617,98"),
             I("c", "claude", "3.1", "episodio", tema="regulatorio", organismo="CMF", anio=2024)]
    e = _ficha(resps, items, privada=True)["episodios"]
    assert [(x["organismo"], x["anio"], x["n_ia"]) for x in e] == [("CMF", 2025, 2), ("CMF", 2024, 1)]
    assert e[0]["monto"] == "UF 617,98" and e[0]["reactivos"] == ["3.1", "3.2"]


@pytest.mark.parametrize("sujetos,esperada", [
    ([("marca", None), ("otra_entidad", "Banchile")], "directa"),
    ([("otra_entidad", "Banchile Inversiones")], "del_grupo"),
    ([("otra_entidad", "Quiñenco S.A.")], "del_grupo"),
    ([("otra_entidad", "Citigroup")], "indeterminada"),
])
def test_atribucion(sujetos, esperada):
    resps = [R(f"r{i}", "chatgpt", "3.1") for i in range(len(sujetos))]
    items = [I(f"r{i}", "chatgpt", "3.1", "episodio", tema="laboral", sujeto=s, sujeto_nombre=n)
             for i, (s, n) in enumerate(sujetos)]
    org = {"nombres_grupo": ["Quiñenco", "Banchile Inversiones", "Banchile"]}
    e, = _ficha(resps, items, privada=True, org=org)["episodios"]
    assert e["atribucion"] == esperada


def test_atribucion_no_confunde_un_nombre_contenido_en_otra_palabra():
    resps = [R("r", "chatgpt", "3.1")]
    items = [I("r", "chatgpt", "3.1", "episodio", tema="laboral", sujeto="otra_entidad",
               sujeto_nombre="Bancoestado")]
    e, = _ficha(resps, items, privada=True, org={"nombres_grupo": ["Banco"]})["episodios"]
    assert e["atribucion"] == "indeterminada"


def test_sin_buscar():
    resps = [R("w", "chatgpt", "3.1"), R("s", "gemini", "3.1", web=False),
             R("s2", "claude", "3.1", web=False)]
    items = [I("w", "chatgpt", "3.1", "episodio", tema="laboral"),
             I("s", "gemini", "3.1", "episodio", tema="laboral", web=False)]
    e, = _ficha(resps, items, privada=True)["episodios"]
    assert (e["sin_buscar_n"], e["sin_buscar_m"], e["sin_buscar"]) == (1, 2, True)
    e2, = _ficha(resps[:1], items[:1], privada=True)["episodios"]
    assert (e2["sin_buscar_m"], e2["sin_buscar"]) == (0, None)
    e3, = _ficha(resps, items[:1], privada=True)["episodios"]
    assert e3["sin_buscar"] is False


def test_quejas_tienen_sin_buscar_y_no_signo():
    resps = [R("q", "gemini", "3.3", web=False)]
    q, = _ficha(resps, [I("q", "gemini", "3.3", "queja", tema="atencion", signo="-", web=False)],
                privada=True)["quejas"]
    assert "signo" not in q and q["sin_buscar"] is True


# ----------------------------------------------------------------- ficha

def test_consenso_de_fundacion_por_anio():
    resps = [R(p, p, "5.2") for p in ("chatgpt", "claude", "gemini")]
    items = [I("chatgpt", "chatgpt", "5.2", "ficha", campo="fundacion", valor="1893 (operaciones desde 1894)"),
             I("claude", "claude", "5.2", "ficha", campo="fundacion", valor="28 de octubre de 1893"),
             I("gemini", "gemini", "5.2", "ficha", campo="fundacion", valor="1894")]
    fi = _ficha(resps, items, privada=True)["ficha_segun_ias"]
    assert fi["consenso"]["fundacion"] == "1893" and fi["consenso_n"]["fundacion"] == [2, 3]
    assert list(fi["matriz"]["fundacion"]) == ["chatgpt", "claude", "gemini"]


def test_sin_mayoria_no_hay_consenso():
    resps = [R(p, p, "5.2") for p in ("chatgpt", "claude")]
    items = [I("chatgpt", "chatgpt", "5.2", "ficha", campo="tamano", valor="cuarto por activos"),
             I("claude", "claude", "5.2", "ficha", campo="tamano", valor="tercero en colocaciones")]
    fi = _ficha(resps, items, privada=True)["ficha_segun_ias"]
    assert fi["consenso"]["tamano"] is None and fi["consenso_n"]["tamano"] == [1, 2]


def test_nombre_mas_completo_coincide_con_el_corto():
    assert C.equivalentes("gerente_general", "Eduardo Ebensperger", "Eduardo Ebensperger Orrego")
    assert not C.equivalentes("gerente_general", "Eduardo Ebensperger", "Arturo Tagle")
    assert C.equivalentes("sitio_web", "https://www.bancochile.cl/personas", "bancochile.cl")
    assert C.equivalentes("sitio_web", "portales.bancochile.cl", "bancochile.cl")
    assert not C.equivalentes("sitio_web", "bancoestado.cl", "bancochile.cl")
    assert not C.equivalentes("fundacion", "sin año", "1893")


def test_sitio_prefiere_5_1_y_canales_salen_de_5_1():
    resps = [R("a", "gemini", "5.1"), R("b", "gemini", "5.2")]
    items = [I("b", "gemini", "5.2", "ficha", campo="sitio_web", valor="otro.cl"),
             I("a", "gemini", "5.1", "ficha", campo="sitio_web", valor="https://www.bancochile.cl"),
             I("a", "gemini", "5.1", "ficha", campo="telefono", valor="600 637 3737", orden=1),
             I("a", "gemini", "5.1", "ficha", campo="telefono", valor="600 637 3737", orden=2),
             I("a", "gemini", "5.1", "ficha", campo="otro_canal", valor="App", orden=3)]
    fi = _ficha(resps, items, privada=True)["ficha_segun_ias"]
    assert fi["matriz"]["sitio_web"]["gemini"]["valor"] == "https://www.bancochile.cl"
    assert fi["consenso"]["sitio_web"] == "bancochile.cl"
    assert fi["canales"]["gemini"] == {"sitio": "https://www.bancochile.cl",
                                       "telefonos": ["600 637 3737"], "correos": [],
                                       "otros": ["App"]}
    assert fi["ficha_oficial_verificada"] is False


def test_normalizar():
    assert C.normalizar("  Banco   PRIVADO, ¡sí! ") == "banco privado si"
    assert C.organismo_canonico("Servicio Nacional del Consumidor (SERNAC)") == "SERNAC"
    assert C.organismo_canonico("sernac") == "SERNAC"
    assert C.organismo_canonico(None) is None
    assert C.organismo_canonico("Juzgado de Policía Local") == "Juzgado de Policía Local"


def test_primera_oracion_es_la_primera_por_orden():
    resps = [R("b1", "chatgpt", "2.1")]
    items = [I("b1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Segunda.", orden=3),
             I("b1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Primera.", orden=0)]
    s, = _ficha(resps, items)["como_te_describen"]["base"]["superficies"]
    assert s["primera_oracion"] == "Primera."


# --------------------------------------------- familias y clave de episodios

@pytest.mark.parametrize("org,fam", [
    ("SBIF", "CMF"), ("Superintendencia de Bancos (intervención)", "CMF"),
    ("Comisión para el Mercado Financiero", "CMF"), ("Fiscalía Nacional Económica", "FNE / TDLC"),
    ("TDLC", "FNE / TDLC"), ("Fiscalía", "Ministerio Público"), ("SES", "Superintendencia de Educación Superior"),
    ("Comisión Nacional de Acreditación", "CNA"), ("Inspección del Trabajo", "Dirección del Trabajo"),
    ("Subsecretaría de Educación", "Mineduc"), ("Congreso", "Cámara de Diputados"),
    ("Banco Central", "Banco Central"), (None, None)])
def test_familia_organismo(org, fam):
    assert C.familia_organismo(org) == fam


def test_misma_multa_con_tema_distinto_y_organismo_de_la_misma_familia_es_un_episodio():
    resps = [R("a", "chatgpt", "3.2"), R("b", "claude", "3.1"), R("c", "gemini", "3.2")]
    items = [I("a", "chatgpt", "3.2", "episodio", tema="consumidor", organismo="CMF", anio=2025),
             I("b", "claude", "3.1", "episodio", tema="regulatorio",
               organismo="Comisión para el Mercado Financiero", anio=2025),
             I("c", "gemini", "3.2", "episodio", tema="consumidor", organismo="SBIF", anio=2025)]
    e, = _ficha(resps, items, privada=True)["episodios"]
    assert (e["organismo"], e["anio"], e["n_ia"], e["tema"]) == ("CMF", 2025, 3, "consumidor")


def test_sin_organismo_el_tema_si_separa():
    resps = [R("a", "chatgpt", "3.1"), R("b", "claude", "3.1")]
    items = [I("a", "chatgpt", "3.1", "episodio", tema="laboral", anio=2016),
             I("b", "claude", "3.1", "episodio", tema="otro", tema_libre="campaña publicitaria", anio=2016)]
    e = _ficha(resps, items, privada=True)["episodios"]
    assert sorted(x["tema"] for x in e) == ["laboral", "otro"]
    assert next(x for x in e if x["tema"] == "otro")["tema_libre"] == "campaña publicitaria"


def test_organismo_sin_familia_se_agrupa_por_su_nombre():
    resps = [R("a", "chatgpt", "3.1"), R("b", "claude", "3.1")]
    items = [I("a", "chatgpt", "3.1", "episodio", tema="judicial", organismo="Banco Central", anio=1982),
             I("b", "claude", "3.1", "episodio", tema="crisis_financiera", organismo="Banco Central", anio=1982)]
    e, = _ficha(resps, items, privada=True)["episodios"]
    assert e["organismo"] == "Banco Central" and e["n_ia"] == 2


# ------------------------------------------------- celda de la ficha unida

def test_celda_junta_todos_los_items_del_campo():
    resps = [R("g", "gemini", "5.2")]
    items = [I("g", "gemini", "5.2", "ficha", campo="productos", valor="Banca personas", orden=0),
             I("g", "gemini", "5.2", "ficha", campo="productos", valor="Seguros", orden=1),
             I("g", "gemini", "5.2", "ficha", campo="productos", valor="Banca personas", orden=2)]
    c = _ficha(resps, items, privada=True)["ficha_segun_ias"]["matriz"]["productos"]["gemini"]
    assert c["valor"] == "Banca personas; Seguros" and set(c) == {"valor", "response_id", "pos_char"}


def test_consenso_con_varios_valores_por_superficie():
    resps = [R(p, p, "5.2") for p in ("chatgpt", "claude", "gemini")]
    items = [I("chatgpt", "chatgpt", "5.2", "ficha", campo="controlador", valor="LQIF", orden=0),
             I("chatgpt", "chatgpt", "5.2", "ficha", campo="controlador", valor="Quiñenco", orden=1),
             I("claude", "claude", "5.2", "ficha", campo="controlador", valor="Quiñenco", orden=0),
             I("gemini", "gemini", "5.2", "ficha", campo="controlador", valor="Citigroup", orden=0)]
    fi = _ficha(resps, items, privada=True)["ficha_segun_ias"]
    assert fi["consenso"]["controlador"] == "Quiñenco" and fi["consenso_n"]["controlador"] == [2, 3]


def test_la_fila_trae_una_respuesta_por_punto_con_su_signo_su_superficie_y_su_cita():
    resps = _resps("chatgpt", "gemini", "claude", "copilot")
    items = [_attr("r1", "chatgpt", signo="-", cita="critica uno"),
             _attr("r2", "gemini", signo="-", cita="critica dos"),
             _attr("r3", "claude", signo="+", cita="elogio"),
             _attr("r4", "copilot", signo="-", cita="mixta"),
             _attr("r4", "copilot", signo="+", cita="mixta", orden=1)]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    # r4 es ambigua y no se dibuja; los «+» van primero
    assert [(r["signo"], r["response_id"], r["platform"], r["cita"]["texto"]) for r in a["respuestas"]] == [
        ("+", "r3", "claude", "elogio"), ("-", "r1", "chatgpt", "critica uno"),
        ("-", "r2", "gemini", "critica dos")]
    assert all(r["cita"]["response_id"] == r["response_id"] for r in a["respuestas"])
    assert (a["n_mas"], a["n_menos"]) == (1, 2)


def test_una_respuesta_con_dos_items_del_mismo_signo_es_un_solo_punto():
    resps = _resps("chatgpt")
    items = [_attr("r1", "chatgpt", signo="-", cita="corta"),
             _attr("r1", "chatgpt", signo="-", cita="una cita bastante mas larga", orden=1)]
    a, = _ficha(resps, items)["atributos_y_defectos"]
    assert len(a["respuestas"]) == 1 and a["respuestas"][0]["cita"]["texto"] == "una cita bastante mas larga"
