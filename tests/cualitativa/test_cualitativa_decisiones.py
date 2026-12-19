"""Decisiones del administrador sobre la zona cualitativa (C19 `fila_id`, C23):
identificador estable de cada fila consolidada, nombres del grupo y la
aplicación pura de ocultar y marcar la atribución. Filas SINTÉTICAS."""
from apoyo_cualitativa import fila_item as I, fila_respuesta as R
from segunlaia.cualitativa import consolidar as C


def _ficha(resps, items, org=None):
    return C.ficha_cualitativa(resps, items, org, incluir_privada=True)


RESPS = [R("r1", "chatgpt", "2.2"), R("r2", "gemini", "2.2"),
         R("e1", "chatgpt", "3.1"), R("e2", "gemini", "3.1"),
         R("q1", "chatgpt", "3.3"), R("d1", "chatgpt", "2.1"),
         R("d2", "gemini", "2.1", registro="laboral"),
         R("c2", "gemini", "4.1", registro="laboral")]
ITEMS = [
    I("r1", "chatgpt", "2.2", "atributo", tema="precio", signo="-"),
    I("r2", "gemini", "2.2", "atributo", tema="calidad", signo="+"),
    I("r2", "gemini", "2.2", "atributo", tema="otro", tema_libre="Su Historia", signo="+", orden=1),
    I("e1", "chatgpt", "3.1", "episodio", tema="regulatorio", organismo="SBIF", anio=2019,
      sujeto="marca", valor="Multa A"),
    I("e2", "gemini", "3.1", "episodio", tema="laboral", organismo=None, anio=2021,
      sujeto="otra_entidad", sujeto_nombre="Holding X", valor="Huelga"),
    I("q1", "chatgpt", "3.3", "queja", tema="atencion", signo="-"),
    I("d1", "chatgpt", "2.1", "descripcion", campo="que_es", clave="Banco Comercial", valor="banco"),
    I("d2", "gemini", "2.1", "descripcion", registro="laboral", campo="de_quien_es",
      clave="Grupo X", valor="del grupo"),
    I("c2", "gemini", "4.1", "conviene", registro="laboral", campo="en_contra",
      tema="clima_laboral", valor="jefaturas exigentes"),
]


def _por_id(f):
    return {x["fila_id"]: (sec, x) for sec, x in C.filas_consolidadas(f)}


# ------------------------------------------------------------ fila_id

def test_cada_fila_consolidada_lleva_su_fila_id_con_la_clave_de_agrupacion():
    ids = set(_por_id(_ficha(RESPS, ITEMS)))
    assert ids == {
        "atributo|precio||-", "atributo|calidad||+", "atributo|otro|su historia|+",
        "episodio|CMF|2019|", "episodio||2021|laboral",
        "queja|atencion||",
        "descripcion|base|que_es|banco comercial",
        "conviene|laboral|en_contra|clima_laboral|",
    }
    # La 2.1 laboral de un pin v1 ya no forma fila: la descripción es solo base.


def test_el_fila_id_no_depende_del_orden_de_las_filas_ni_de_la_cita_elegida():
    a = set(_por_id(_ficha(RESPS, ITEMS)))
    b = set(_por_id(_ficha(list(reversed(RESPS)),
                          [dict(i, cita="otra cita mas larga") for i in reversed(ITEMS)])))
    assert a == b


def test_la_primera_oracion_y_la_ficha_no_tienen_fila_id():
    resps = [R("d1", "chatgpt", "2.1"), R("f1", "chatgpt", "5.1")]
    items = [I("d1", "chatgpt", "2.1", "descripcion", campo="primera_oracion", cita="Es un banco"),
             I("f1", "chatgpt", "5.1", "ficha", campo="fundacion", valor="1893")]
    f = _ficha(resps, items)
    assert "fila_id" not in f["como_te_describen"]["base"]["superficies"][0]
    assert "fila_id" not in str(f["ficha_segun_ias"])
    assert C.filas_consolidadas(f) == []


def test_sin_zona_privada_no_hay_filas_privadas():
    f = C.ficha_cualitativa(RESPS, ITEMS, None, incluir_privada=False)
    secciones = {s for s, _ in C.filas_consolidadas(f)}
    assert secciones == {"como_te_describen", "conviene", "atributos_y_defectos"}


# --------------------------------------------------------- nombres del grupo

MADRES = {"holding": None, "banco": "holding", "seguros": "holding",
          "filial": "banco", "nieta": "filial", "sola": None}
NOMBRES = {"holding": ("Holding X", "HX"), "banco": ("Banco X",), "seguros": ("Seguros X",),
           "filial": ("Filial X",), "nieta": ("Nieta X",), "sola": ("Sola",)}


def test_nombres_del_grupo_son_madre_hermanas_e_hijas_directas_sin_la_propia():
    assert C.nombres_del_grupo(MADRES, NOMBRES, "banco") == (
        "Filial X", "Holding X", "HX", "Seguros X")


def test_nombres_del_grupo_no_juntan_abuela_ni_nieta():
    assert C.nombres_del_grupo(MADRES, NOMBRES, "filial") == ("Banco X", "Nieta X")
    assert C.nombres_del_grupo(MADRES, NOMBRES, "holding") == ("Banco X", "Seguros X")


def test_nombres_del_grupo_de_una_marca_sola_o_desconocida_es_vacio():
    assert C.nombres_del_grupo(MADRES, NOMBRES, "sola") == ()
    assert C.nombres_del_grupo(MADRES, NOMBRES, "no-existe") == ()


# ------------------------------------------------------ aplicar decisiones

def test_sin_decisiones_la_ficha_es_la_misma_con_ocultos_en_cero():
    f = _ficha(RESPS, ITEMS)
    g = C.aplicar_decisiones(f, {})
    assert g["ocultos"] == {"como_te_describen": 0, "conviene": 0,
                            "atributos_y_defectos": 0, "episodios": 0, "quejas": 0}
    assert g["atributos_y_defectos"] == f["atributos_y_defectos"]
    assert all(e["atribucion_marcada"] is False for e in g["episodios"])


def test_ocultar_quita_la_fila_de_su_seccion_y_la_cuenta():
    f = _ficha(RESPS, ITEMS)
    dec = {"atributo|precio||-": {"oculto": True},
           "queja|atencion||": {"oculto": True},
           "episodio|CMF|2019|": {"oculto": True},
           "descripcion|base|que_es|banco comercial": {"oculto": True},
           "conviene|laboral|en_contra|clima_laboral|": {"oculto": True}}
    g = C.aplicar_decisiones(f, dec)
    ids = set(_por_id(g))
    assert not ids & set(dec)
    assert "atributo|calidad||+" in ids
    assert g["ocultos"] == {"como_te_describen": 1, "conviene": 1,
                            "atributos_y_defectos": 1, "episodios": 1, "quejas": 1}
    assert g["como_te_describen"]["base"]["que_es"] == []
    assert g["conviene"]["laboral"]["en_contra"] == []
    assert g["conviene"]["laboral"]["m_ia"] == 1  # el resto del bloque sigue
    assert len(f["conviene"]["laboral"]["en_contra"]) == 1


def test_una_decision_no_oculta_no_quita_nada():
    f = _ficha(RESPS, ITEMS)
    g = C.aplicar_decisiones(f, {"atributo|precio||-": {"oculto": False}})
    assert g["ocultos"]["atributos_y_defectos"] == 0
    assert "atributo|precio||-" in _por_id(g)


def test_aplicar_no_modifica_la_ficha_recibida():
    f = _ficha(RESPS, ITEMS)
    antes = repr(f)
    C.aplicar_decisiones(f, {"atributo|precio||-": {"oculto": True},
                             "episodio|CMF|2019|": {"atribucion_marcada": "no_corresponde"}})
    assert repr(f) == antes


def test_marcar_del_grupo_cambia_la_atribucion_y_lo_dice():
    f = _ficha(RESPS, ITEMS)
    g = C.aplicar_decisiones(f, {"episodio|CMF|2019|": {"atribucion_marcada": "del_grupo"}})
    e = _por_id(g)["episodio|CMF|2019|"][1]
    assert (e["atribucion"], e["atribucion_marcada"]) == ("del_grupo", True)
    otro = _por_id(g)["episodio||2021|laboral"][1]
    assert otro["atribucion_marcada"] is False


def test_no_corresponde_sigue_a_la_vista_y_va_al_final():
    f = _ficha(RESPS, ITEMS)
    primero = f["episodios"][0]["fila_id"]
    g = C.aplicar_decisiones(f, {primero: {"atribucion_marcada": "no_corresponde"}})
    assert [e["fila_id"] for e in g["episodios"]][-1] == primero
    assert g["episodios"][-1]["atribucion"] == "no_corresponde"
    assert len(g["episodios"]) == len(f["episodios"])
    assert g["ocultos"]["episodios"] == 0


def test_una_marca_de_atribucion_desconocida_no_se_aplica():
    f = _ficha(RESPS, ITEMS)
    g = C.aplicar_decisiones(f, {"episodio|CMF|2019|": {"atribucion_marcada": "otra"}})
    e = _por_id(g)["episodio|CMF|2019|"][1]
    assert (e["atribucion"], e["atribucion_marcada"]) == ("directa", False)


def test_oculto_gana_a_la_marca_de_atribucion():
    f = _ficha(RESPS, ITEMS)
    g = C.aplicar_decisiones(f, {"episodio|CMF|2019|": {
        "oculto": True, "atribucion_marcada": "no_corresponde"}})
    assert "episodio|CMF|2019|" not in _por_id(g)
    assert g["ocultos"]["episodios"] == 1


def test_sin_zona_privada_ocultos_no_nombra_secciones_privadas():
    f = C.ficha_cualitativa(RESPS, ITEMS, None, incluir_privada=False)
    g = C.aplicar_decisiones(f, {"episodio|CMF|2019|": {"oculto": True}})
    assert set(g["ocultos"]) == {"como_te_describen", "conviene", "atributos_y_defectos"}
    assert "episodios" not in g


# --------------------------------------------- documento y estado vigente

def test_id_de_documento_y_llave_de_fila():
    assert C.id_de_documento("run", "xc1-a", "bci") == "run~xc1-a~bci"
    k = C.llave_de_fila("atributo|precio||-")
    assert len(k) == 32 and k == C.llave_de_fila("atributo|precio||-")
    assert k != C.llave_de_fila("atributo|precio||+")
    assert C.seccion_de_fila("episodio|CMF|2019|") == "episodio"


def test_decisiones_vigentes_lee_el_mapa_y_descarta_lo_mal_formado():
    items = {
        "k1": {"fila_id": "atributo|precio||-", "oculto": True, "atribucion_marcada": None},
        "k2": {"fila_id": "episodio|CMF|2019|", "oculto": False, "atribucion_marcada": "del_grupo"},
        "k3": {"fila_id": "episodio||2021|laboral", "oculto": "sí", "atribucion_marcada": "otra"},
        "k4": {"oculto": True},
        "k5": "no es un mapa",
    }
    assert C.decisiones_vigentes(items) == {
        "atributo|precio||-": {"oculto": True, "atribucion_marcada": None},
        "episodio|CMF|2019|": {"oculto": False, "atribucion_marcada": "del_grupo"},
        "episodio||2021|laboral": {"oculto": False, "atribucion_marcada": None},
    }
    assert C.decisiones_vigentes(None) == {}
