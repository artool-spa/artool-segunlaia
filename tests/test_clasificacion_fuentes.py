"""Tests de `segunlaia.clasificacion_fuentes`.

Las expectativas NO salen del módulo: los 50 dominios más citados con su categoría
son los que el artefacto «Fuentes por Superficie» (corrida alpha-v1-20260919)
publica en sus constantes `DOMS`/`DOMCAT`, copiados tal cual.
"""
import pytest

from segunlaia import clasificacion_fuentes as cf
from segunlaia.clasificacion_fuentes import (
    ACADEMICO,
    CORPORATIVAS,
    CORPORATIVAS_PROPIAS,
    CORPORATIVAS_TERCEROS,
    Concentracion,
    ContextoCita,
    ESPECIALIZADOS,
    GOBIERNO,
    MAINSTREAM,
    WIKI,
    SIN_CLASIFICAR,
    clasificar_cita,
    clasificar_dominio,
    concentracion_por_dominio,
    dominio_registrable,
    regla_de_oficiales,
)

# --- copiado del artefacto: DOMS / DOMCAT (top 50 por citas) -------------------
_DOMS = (
    "latercera.com,indeed.com,wikipedia.org,df.cl,biobiochile.cl,sernac.cl,cmfchile.cl,"
    "reddit.com,cnnchile.com,reclamos.cl,theclinic.cl,linkedin.com,uchile.cl,emol.com,scribd.com,"
    "dt.gob.cl,elmostrador.cl,cooperativa.cl,eldesconcierto.cl,adnradio.cl,chilevision.cl,"
    "meganoticias.cl,bcn.cl,t13.cl,facebook.com,fne.gob.cl,sma.gob.cl,investing.com,infobae.com,"
    "superdesalud.gob.cl,pulzo.com,elpais.com,youtube.com,nic.cl,ciperchile.cl,bloomberg.com,"
    "litoralpress.cl,rankia.cl,chocale.cl,instagram.com,computrabajo.com,yahoo.com,"
    "chileatiende.gob.cl,eldinamo.cl,marketscreener.com,studocu.com,google.com,interferencia.cl,"
    "elciudadano.com,pjud.cl"
).split(",")
_DOMCAT = (
    "main,ugc,wiki,main,main,gob,gob,ugc,main,ugc,main,ugc,acad,main,ugc,gob,main,main,"
    "main,main,main,main,gob,main,ugc,gob,gob,esp,main,gob,main,main,ugc,gob,main,esp,esp,esp,ugc,"
    "ugc,ugc,otro,gob,main,esp,ugc,otro,main,main,gob"
).split(",")


def test_el_top_50_del_artefacto_se_clasifica_igual():
    assert len(_DOMS) == len(_DOMCAT) == 50
    # yahoo.com pasa de «Otras fuentes» a Medios.
    esperadas = {**dict(zip(_DOMS, _DOMCAT)), "yahoo.com": "main"}
    diferencias = {
        d: (esperada, clasificar_dominio(d))
        for d, esperada in esperadas.items()
        if clasificar_dominio(d) != esperada
    }
    assert diferencias == {}


def test_las_categorias_son_las_del_artefacto_con_corporativas_partidas():
    # «Fuentes Corporativas» se parte en propias y de terceros.
    assert set(cf.CATEGORIAS) == {
        "main", "gob", "esp", "corp_propia", "corp_terceros", "ugc", "wiki", "dir", "acad", "otro"}
    assert cf.NOMBRES_CATEGORIA["corp_propia"] == "Fuentes Corporativas propias"
    assert cf.NOMBRES_CATEGORIA["corp_terceros"] == "Fuentes Corporativas de terceros"
    assert cf.NOMBRES_CATEGORIA["otro"] == "Otras fuentes"
    # La tabla histórica del artefacto conserva su `corp` único.
    assert set(cf.CATEGORIAS_DEL_ARTEFACTO) == {
        "main", "gob", "esp", "corp", "ugc", "wiki", "dir", "acad", "otro"}
    assert cf.NOMBRES_CATEGORIA_DEL_ARTEFACTO["corp"] == "Fuentes Corporativas"


# --- dominio registrable ---------------------------------------------------------
@pytest.mark.parametrize(
    "host, esperado",
    [
        ("indeed.com", "indeed.com"),
        ("cl.indeed.com", "indeed.com"),
        ("WWW.LaTercera.com", "latercera.com"),
        ("www.mop.gob.cl", "mop.gob.cl"),
        ("a.b.elpais.com.ar", "elpais.com.ar"),
        ("noticias.bbc.co.uk", "bbc.co.uk"),
        ("sub.dominio.cl", "dominio.cl"),
        ("contigo.abbott", "contigo.abbott"),
        ("localhost", None),
        ("10.0.0.1", None),
        ("", None),
        (None, None),
    ],
)
def test_dominio_registrable(host, esperado):
    assert dominio_registrable(host) == esperado


def test_un_dominio_que_no_parsea_queda_sin_clasificar():
    assert clasificar_dominio("10.0.0.1", Concentracion(50, 50)) == SIN_CLASIFICAR
    assert clasificar_dominio(None) == SIN_CLASIFICAR


# --- La concentración ya no clasifica ----------------------------------
def test_la_concentracion_ya_no_vuelve_corporativo_a_un_dominio():
    conc = Concentracion(100, 100)  # todas las citas en una sola marca
    assert clasificar_dominio("sitiopropio.cl", conc) == SIN_CLASIFICAR
    assert clasificar_cita(dominio="sitiopropio.cl", concentracion=conc) == SIN_CLASIFICAR
    assert clasificar_cita("https://sitiopropio.cl/x", "a", concentracion=conc) == SIN_CLASIFICAR


def test_clasificar_cita_solo_usa_la_concentracion_si_se_pide_para_la_tabla_historica():
    conc = Concentracion(100, 100)
    assert clasificar_cita(
        dominio="sitiopropio.cl", concentracion=conc, usar_concentracion=True) == CORPORATIVAS


def test_lo_que_solo_cumplia_la_concentracion_cae_a_su_categoria_por_nombre():
    conc = Concentracion(100, 100)
    # un medio muy concentrado en una marca sigue siendo medio, no corporativo
    assert clasificar_cita(dominio="elmostrador.cl", concentracion=conc) == "main"


# --- corporativa por concentración: SOLO para reproducir la tabla histórica ------
@pytest.mark.parametrize(
    "total, top, categoria",
    [
        (10, 3, CORPORATIVAS),  # exactamente 0,30: entra
        (10, 2, SIN_CLASIFICAR),  # 0,20: no
        (3, 1, CORPORATIVAS),  # 0,33 con el mínimo de citas: entra
        (2, 2, SIN_CLASIFICAR),  # 100% pero solo 2 citas: no alcanza el mínimo
        (1000, 299, SIN_CLASIFICAR),  # 0,299
        (1000, 300, CORPORATIVAS),
    ],
)
def test_corporativa_umbral_y_minimo(total, top, categoria):
    assert (
        clasificar_dominio("sitiopropio.cl", Concentracion(total, top), usar_concentracion=True)
        == categoria
    )


def test_sin_dato_de_concentracion_no_se_puede_decidir_corporativa():
    assert clasificar_dominio("sitiopropio.cl", usar_concentracion=True) == SIN_CLASIFICAR


def test_el_nombre_gana_sobre_la_concentracion():
    conc = Concentracion(100, 100)
    for historico in (False, True):
        assert clasificar_dominio("wikipedia.org", conc, usar_concentracion=historico) == "wiki"
        assert clasificar_dominio("sernac.cl", conc, usar_concentracion=historico) == "gob"
        assert clasificar_dominio("linkedin.com", conc, usar_concentracion=historico) == "ugc"
        assert clasificar_dominio("latercera.com", conc, usar_concentracion=historico) == "main"


def test_orden_de_las_reglas():
    # gob antes que ugc/main; acad antes que ugc; ugc antes que esp/main
    assert clasificar_dominio("uchile.cl") == "acad"
    assert clasificar_dominio("universidad-de-chile.cl") == "acad"
    assert clasificar_dominio("dt.gob.cl") == "gob"
    assert clasificar_dominio("radio.gob.cl") == "gob"
    assert clasificar_dominio("diarioradio.com") == "main"
    assert clasificar_dominio("diariofinanciero.cl") == "esp"  # esp antes que «diario»
    # dominios que calzan dos reglas: gana la primera de la lista
    assert clasificar_dominio("facebook.gob.cl") == "gob"  # gob antes que ugc
    assert clasificar_dominio("repositorio-wordpress.com") == "acad"  # acad antes que ugc
    assert clasificar_dominio("wikipedia.gob.cl") == "wiki"  # wiki antes que gob


def test_df_cl_es_mainstream_pero_diario_financiero_es_especializado():
    assert clasificar_dominio("df.cl") == "main"
    assert clasificar_dominio("www.df.cl") == "main"
    assert clasificar_dominio("diariofinanciero.cl") == "esp"


def test_los_subdominios_se_pliegan_antes_de_clasificar():
    assert clasificar_dominio("cl.indeed.com") == "ugc"
    assert clasificar_dominio("es.wikipedia.org") == "wiki"


# --- concentración desde las citas ------------------------------------------------
def test_concentracion_por_dominio_pliega_y_excluye_citas_sin_marca():
    citas = [
        ("cl.sitio.com", "a"),
        ("sitio.com", "a"),
        ("www.sitio.com", "b"),
        ("sitio.com", None),  # pregunta de categoría: no cuenta
        (None, "a"),  # sin dominio: no cuenta
        ("otro.cl", None),
    ]
    conc = concentracion_por_dominio(citas)
    assert conc == {"sitio.com": Concentracion(citas_con_marca=3, citas_marca_top=2)}


def test_concentracion_integrada_decide_corporativa():
    citas = [("marca-a.cl", "a")] * 5 + [("medio.cl", m) for m in "abcdefghij"]
    conc = concentracion_por_dominio(citas)
    assert clasificar_dominio(
        "marca-a.cl", conc["marca-a.cl"], usar_concentracion=True) == CORPORATIVAS
    assert clasificar_dominio("marca-a.cl", conc["marca-a.cl"]) == SIN_CLASIFICAR
    # medio.cl: 10 citas repartidas, top 10% < 30%
    assert clasificar_dominio(
        "medio.cl", conc["medio.cl"], usar_concentracion=True) == SIN_CLASIFICAR


# --- firma por cita y punto de extensión ------------------------------------------
def test_clasificar_cita_deriva_el_dominio_de_la_url():
    assert clasificar_cita("https://www.latercera.com/pais/nota-1/") == "main"
    assert clasificar_cita("https://es.wikipedia.org/wiki/Chile") == "wiki"
    assert clasificar_cita(None) == SIN_CLASIFICAR


def test_clasificar_cita_sin_reglas_previas_no_cambia_por_la_marca():
    url = "https://www.instagram.com/bancochile/"
    assert clasificar_cita(url, "banco-de-chile") == clasificar_cita(url, "otra-marca") == "ugc"


def test_reglas_previas_se_consultan_antes_y_ven_url_marca_y_categoria_de_dominio():
    vistos = []

    def cuenta_oficial(ctx: ContextoCita):
        vistos.append(ctx)
        if ctx.marca == "banco-de-chile" and "/bancochile" in (ctx.url or ""):
            return cf.CORPORATIVAS_PROPIAS
        return None

    url = "https://www.instagram.com/bancochile/"
    assert clasificar_cita(url, "banco-de-chile", reglas_previas=[cuenta_oficial]) == "corp_propia"
    assert clasificar_cita(url, "otra-marca", reglas_previas=[cuenta_oficial]) == "ugc"
    assert vistos[0] == ContextoCita(
        url=url, marca="banco-de-chile", dominio="instagram.com", categoria_por_dominio="ugc",
        host="instagram.com",
    )


def test_por_defecto_no_hay_reglas_previas():
    assert cf.REGLAS_PREVIAS_POR_DEFECTO == ()


# --- regla previa de oficiales (C16) -----------------
def _doc(marca, tipo, clave):
    return {"brand_id": marca, "tipo": tipo, "clave": clave}


FUENTES = [
    _doc("banco-a", "sitio", "bancoa.cl"),
    _doc("banco-a", "red", "instagram:bancoa"),
    _doc("banco-a", "red", "linkedin:company/grupo-x"),
    _doc("banco-b", "sitio", "bancob.cl"),
    _doc("banco-b", "red", "linkedin:company/grupo-x"),  # misma cuenta en dos marcas
    _doc("la-tercera", "sitio", "latercera.com"),
]


def _cat(url, marca):
    return clasificar_cita(url, marca, reglas_previas=[regla_de_oficiales(FUENTES)])


def test_sitio_oficial_de_la_marca_de_la_pregunta_es_propio():
    assert _cat("https://www.bancoa.cl/personas", "banco-a") == CORPORATIVAS_PROPIAS
    assert _cat("https://ir.bancoa.cl/informes", "banco-a") == CORPORATIVAS_PROPIAS


def test_sitio_oficial_de_otra_marca_es_de_terceros():
    assert _cat("https://www.bancob.cl/", "banco-a") == CORPORATIVAS_TERCEROS


def test_cuenta_oficial_en_red_es_corporativa_y_no_ugc():
    assert _cat("https://www.instagram.com/bancoa/", "banco-a") == CORPORATIVAS_PROPIAS
    assert _cat("https://www.instagram.com/bancoa/p/XYZ/", "banco-a") == CORPORATIVAS_PROPIAS
    assert _cat("https://www.instagram.com/bancoa/", "banco-b") == CORPORATIVAS_TERCEROS


def test_cuenta_no_declarada_sigue_siendo_ugc():
    assert _cat("https://www.instagram.com/otra_cuenta/", "banco-a") == "ugc"
    # una publicación sin cuenta visible no se atribuye a nadie
    assert _cat("https://www.instagram.com/p/ABC123/", "banco-a") == "ugc"
    assert _cat("https://www.youtube.com/watch?v=abc", "banco-a") == "ugc"


def test_una_cuenta_oficial_de_dos_marcas_es_propia_para_cada_una():
    url = "https://www.linkedin.com/company/grupo-x/"
    assert _cat(url, "banco-a") == CORPORATIVAS_PROPIAS
    assert _cat(url, "banco-b") == CORPORATIVAS_PROPIAS
    assert _cat(url, "otra-marca") == CORPORATIVAS_TERCEROS


def test_sin_marca_de_pregunta_un_oficial_es_de_terceros():
    assert _cat("https://www.bancoa.cl/", None) == CORPORATIVAS_TERCEROS


def test_el_oficial_propio_gana_sobre_el_nombre_del_dominio():
    # La Tercera es un medio por nombre; declarado oficial de su marca, es propia
    # para esa marca (lo propio gana siempre).
    assert _cat("https://www.latercera.com/x", "la-tercera") == CORPORATIVAS_PROPIAS
    assert clasificar_cita("https://www.latercera.com/x", "banco-a") == "main"


# --- Gana la categoría del sitio; de terceros solo reclasifica lo que por nombre
# --- queda en Otras fuentes o en redes/foros --------------------------------------------
TERCEROS = [
    _doc("marca-x", "sitio", "diario-x.cl"),            # por nombre: medio (`diario`)
    _doc("marca-x", "sitio", "reguladorx.gob.cl"),      # gobierno
    _doc("marca-x", "sitio", "bloomberg.com"),          # especializado
    _doc("marca-x", "sitio", "es.wikipedia.org"),       # wiki
    _doc("marca-x", "sitio", "uchile.cl"),              # académico
    _doc("marca-x", "sitio", "marcax.cl"),              # sin categoría por nombre
    _doc("marca-x", "red", "instagram:marcax"),         # red social (ugc por nombre)
]


def _cat_t(url, marca):
    return clasificar_cita(url, marca, reglas_previas=[regla_de_oficiales(TERCEROS)])


def test_medio_oficial_de_otra_marca_sigue_siendo_medio():
    assert _cat_t("https://www.diario-x.cl/nota", "marca-y") == MAINSTREAM


def test_medio_oficial_de_la_propia_marca_es_propio():
    assert _cat_t("https://www.diario-x.cl/nota", "marca-x") == CORPORATIVAS_PROPIAS


def test_medio_oficial_de_una_marca_del_grupo_es_propio_y_fuera_del_grupo_es_medio():
    regla = regla_de_oficiales(TERCEROS, {"marca-z": ("marca-x",)})
    url = "https://www.diario-x.cl/nota"
    assert clasificar_cita(url, "marca-z", reglas_previas=[regla]) == CORPORATIVAS_PROPIAS
    assert clasificar_cita(url, "marca-y", reglas_previas=[regla]) == MAINSTREAM


def test_red_social_oficial_de_otra_marca_es_de_terceros():
    assert _cat_t("https://www.instagram.com/marcax/", "marca-y") == CORPORATIVAS_TERCEROS
    assert _cat_t("https://www.instagram.com/marcax/", "marca-x") == CORPORATIVAS_PROPIAS


def test_sitio_sin_categoria_oficial_de_otra_marca_es_de_terceros():
    assert _cat_t("https://www.marcax.cl/", "marca-y") == CORPORATIVAS_TERCEROS


def test_gobierno_especializado_wiki_y_academico_oficiales_de_otra_marca_conservan_su_categoria():
    assert _cat_t("https://reguladorx.gob.cl/a", "marca-y") == GOBIERNO
    assert _cat_t("https://www.bloomberg.com/a", "marca-y") == ESPECIALIZADOS
    assert _cat_t("https://es.wikipedia.org/wiki/X", "marca-y") == WIKI
    assert _cat_t("https://www.uchile.cl/a", "marca-y") == ACADEMICO


def test_sin_marca_de_pregunta_un_medio_oficial_conserva_su_categoria():
    assert _cat_t("https://www.diario-x.cl/nota", None) == MAINSTREAM


def test_lo_propio_de_gobierno_especializado_wiki_y_academico_sigue_siendo_propio():
    for url in ("https://reguladorx.gob.cl/a", "https://www.bloomberg.com/a",
                "https://es.wikipedia.org/wiki/X", "https://www.uchile.cl/a"):
        assert _cat_t(url, "marca-x") == CORPORATIVAS_PROPIAS


def test_un_dominio_que_solo_se_parece_no_es_oficial():
    assert _cat("https://www.notbancoa.cl/", "banco-a") == SIN_CLASIFICAR
    assert _cat("https://bancoa.cl.malo.com/", "banco-a") == SIN_CLASIFICAR


def test_la_regla_guarda_una_copia_de_los_documentos():
    docs = [_doc("banco-a", "sitio", "bancoa.cl")]
    regla = regla_de_oficiales(docs)
    docs.clear()
    ctx = ContextoCita("https://bancoa.cl/", "banco-a", "bancoa.cl", SIN_CLASIFICAR)
    assert regla(ctx) == CORPORATIVAS_PROPIAS


def test_la_regla_acepta_un_generador_de_documentos():
    regla = regla_de_oficiales(d for d in [_doc("banco-a", "sitio", "bancoa.cl")])
    ctx = ContextoCita("https://bancoa.cl/", "banco-a", "bancoa.cl", SIN_CLASIFICAR)
    assert regla(ctx) == CORPORATIVAS_PROPIAS
    assert regla(ctx) == CORPORATIVAS_PROPIAS  # una segunda cita no la agota


# --- regla de grupo: lo oficial de cualquier marca del grupo es propio ---
GRUPO = [
    _doc("abuela", "sitio", "abuela.cl"),
    _doc("madre", "sitio", "madre.cl"),
    _doc("madre", "red", "instagram:madre"),
    _doc("hija", "sitio", "hija.cl"),
    _doc("hermana", "sitio", "hermana.cl"),
    _doc("ajena", "sitio", "ajena.cl"),
    _doc("ajena", "red", "instagram:ajena"),
]
# abuela -> madre -> (hija, hermana); `ajena` es de otro grupo.
# El mapa trae, por marca, las DEMAS marcas de su grupo (el panel lo resuelve).
DEL_GRUPO = {
    "abuela": ("madre", "hija", "hermana"),
    "madre": ("abuela", "hija", "hermana"),
    "hija": ("abuela", "madre", "hermana"),
    "hermana": ("abuela", "madre", "hija"),
    "ajena": (),
}


def _cat_g(url, marca, grupo=DEL_GRUPO):
    regla = regla_de_oficiales(GRUPO, grupo)
    return clasificar_cita(url, marca, reglas_previas=[regla])


def test_lo_oficial_de_la_madre_directa_es_propio_de_la_hija():
    assert _cat_g("https://www.madre.cl/x", "hija") == CORPORATIVAS_PROPIAS
    assert _cat_g("https://www.instagram.com/madre/", "hija") == CORPORATIVAS_PROPIAS


def test_lo_oficial_de_la_madre_de_la_madre_tambien_es_propio():
    assert _cat_g("https://www.abuela.cl/", "hija") == CORPORATIVAS_PROPIAS
    assert _cat_g("https://www.abuela.cl/", "hermana") == CORPORATIVAS_PROPIAS


def test_lo_oficial_de_la_hija_es_propio_en_la_ficha_de_la_madre_y_de_la_abuela():
    assert _cat_g("https://www.hija.cl/", "madre") == CORPORATIVAS_PROPIAS
    assert _cat_g("https://www.hija.cl/", "abuela") == CORPORATIVAS_PROPIAS


def test_lo_oficial_de_una_hermana_es_propio():
    assert _cat_g("https://www.hermana.cl/", "hija") == CORPORATIVAS_PROPIAS
    assert _cat_g("https://www.hija.cl/", "hermana") == CORPORATIVAS_PROPIAS


def test_lo_oficial_de_otro_grupo_sigue_siendo_de_terceros():
    assert _cat_g("https://www.ajena.cl/", "hija") == CORPORATIVAS_TERCEROS
    assert _cat_g("https://www.instagram.com/ajena/", "madre") == CORPORATIVAS_TERCEROS
    assert _cat_g("https://www.madre.cl/", "ajena") == CORPORATIVAS_TERCEROS


def test_sin_mapa_de_grupo_lo_de_otras_marcas_sigue_siendo_de_terceros():
    assert _cat_g("https://www.madre.cl/", "hija", grupo=None) == CORPORATIVAS_TERCEROS
    assert _cat_g("https://www.madre.cl/", "hija", grupo={}) == CORPORATIVAS_TERCEROS
    assert _cat_g("https://www.madre.cl/", "hija", grupo={"otra": ("madre",)}) == CORPORATIVAS_TERCEROS


def test_la_regla_de_grupo_no_oficializa_lo_que_nadie_declara():
    assert _cat_g("https://www.latercera.com/x", "hija") == "main"
    assert _cat_g("https://www.instagram.com/otra_cuenta/", "hija") == "ugc"


def test_sin_marca_de_pregunta_no_hay_grupo_y_es_de_terceros():
    assert _cat_g("https://www.madre.cl/", None) == CORPORATIVAS_TERCEROS


def test_la_regla_de_grupo_guarda_una_copia_del_mapa():
    mapa = {"hija": ["madre"]}
    regla = regla_de_oficiales(GRUPO, mapa)
    mapa.clear()
    ctx = ContextoCita("https://madre.cl/", "hija", "madre.cl", SIN_CLASIFICAR)
    assert regla(ctx) == CORPORATIVAS_PROPIAS


# --- subdominios del sitio oficial, también en citas sin URL -----------------------
# Caso real (beta, ficha de AFP Cuprum): `www6.cuprum.cl` salía en «Otras fuentes»
# porque sus citas de Google AI Mode llegan con el redirector sin resolver: la vista
# trae `url_final` NULL y solo `dominio_real`. La regla de oficiales miraba la URL.
SUBDOMINIOS = [
    _doc("afp-cuprum", "sitio", "cuprum.cl"),
    _doc("afp-otra", "sitio", "afpotra.cl"),
    _doc("marca-blog", "sitio", "marcablog.wordpress.com"),   # sitio sobre una plataforma
    _doc("diario-z", "sitio", "diarioz.cl"),                  # medio con marca propia
]


def _cat_s(url, marca, dominio=None):
    return clasificar_cita(url, marca, dominio=dominio,
                           reglas_previas=[regla_de_oficiales(SUBDOMINIOS)])


def test_un_subdominio_del_sitio_oficial_es_propio_con_y_sin_url():
    assert _cat_s("https://www6.cuprum.cl/afpedia", "afp-cuprum") == CORPORATIVAS_PROPIAS
    assert _cat_s(None, "afp-cuprum", dominio="www6.cuprum.cl") == CORPORATIVAS_PROPIAS
    assert _cat_s(None, "afp-cuprum", dominio="sitio-publico.static.dx.cuprum.cl") \
        == CORPORATIVAS_PROPIAS
    assert _cat_s("", "afp-cuprum", dominio="cuprum.cl") == CORPORATIVAS_PROPIAS


def test_sin_url_el_subdominio_de_otra_marca_es_de_terceros():
    assert _cat_s(None, "afp-otra", dominio="www6.cuprum.cl") == CORPORATIVAS_TERCEROS


def test_un_dominio_que_solo_termina_igual_no_es_subdominio():
    assert _cat_s("https://fakecuprum.cl/", "afp-cuprum") == SIN_CLASIFICAR
    assert _cat_s(None, "afp-cuprum", dominio="fakecuprum.cl") == SIN_CLASIFICAR
    assert _cat_s(None, "afp-cuprum", dominio="cuprum.cl.malo.com") == SIN_CLASIFICAR


def test_el_sitio_oficial_sobre_una_plataforma_solo_cubre_hacia_abajo():
    assert _cat_s(None, "marca-blog", dominio="marcablog.wordpress.com") == CORPORATIVAS_PROPIAS
    assert _cat_s(None, "marca-blog", dominio="tienda.marcablog.wordpress.com") \
        == CORPORATIVAS_PROPIAS
    # El resto de la plataforma sigue su categoría por nombre (wordpress = ugc).
    assert _cat_s(None, "marca-blog", dominio="otroblog.wordpress.com") == "ugc"
    assert _cat_s(None, "marca-blog", dominio="wordpress.com") == "ugc"


def test_sin_url_un_medio_oficial_de_otra_marca_sigue_siendo_medio():
    # La excepción (lo propio gana siempre) manda también cuando la cita trae solo el host.
    assert _cat_s(None, "afp-cuprum", dominio="noticias.diarioz.cl") == MAINSTREAM
    assert _cat_s(None, "diario-z", dominio="noticias.diarioz.cl") == CORPORATIVAS_PROPIAS


def test_sin_url_un_host_de_red_social_no_es_cuenta_oficial():
    # Una cuenta necesita el camino de la URL: el host solo no la identifica.
    regla = regla_de_oficiales([_doc("banco-a", "red", "instagram:bancoa")])
    assert clasificar_cita(None, "banco-a", dominio="instagram.com",
                           reglas_previas=[regla]) == "ugc"


def test_la_url_manda_sobre_el_host_cuando_hay_url():
    regla = regla_de_oficiales(SUBDOMINIOS)
    ctx = ContextoCita("https://afpotra.cl/x", "afp-cuprum", "cuprum.cl", SIN_CLASIFICAR,
                       host="www6.cuprum.cl")
    assert regla(ctx) == CORPORATIVAS_TERCEROS


def test_la_version_de_las_reglas_nombra_el_oficial_por_host_sin_url():
    assert "oficial-por-host-sin-url" in cf.VERSION_REGLAS


# --- Universidad de Chile, su hospital y su radio ----------------------------------
# `uchile.cl` es siempre de la Universidad de Chile (con sus facultades); el Hospital
# Clínico, su hija en el universo, no es dueño de ese dominio: el suyo es `redclinica.cl`.
# `radio.uchile.cl` es un medio en cualquier ficha, también en la de la universidad.
UCHILE = [
    _doc("universidad-de-chile", "sitio", "uchile.cl"),
    _doc("hospital-clinico-uchile", "sitio", "redclinica.cl"),
]
GRUPO_UCHILE = {
    "universidad-de-chile": ("hospital-clinico-uchile",),
    "hospital-clinico-uchile": ("universidad-de-chile",),
}


def _cat_u(url, marca, dominio=None, docs=UCHILE):
    regla = regla_de_oficiales(docs, GRUPO_UCHILE)
    return clasificar_cita(url, marca, dominio=dominio, reglas_previas=[regla])


def test_uchile_y_sus_facultades_son_propios_de_la_universidad():
    assert _cat_u("https://www.uchile.cl/noticias/1", "universidad-de-chile") == CORPORATIVAS_PROPIAS
    assert _cat_u("https://medicina.uchile.cl/x", "universidad-de-chile") == CORPORATIVAS_PROPIAS
    assert _cat_u(None, "universidad-de-chile", dominio="medicina.uchile.cl") == CORPORATIVAS_PROPIAS


def test_el_hospital_clinico_no_se_lleva_uchile_cl_por_ser_hija_de_la_universidad():
    # Fuera de lo propio, uchile.cl conserva su categoría por nombre (académico).
    assert _cat_u("https://www.uchile.cl/noticias/1", "hospital-clinico-uchile") == ACADEMICO
    assert _cat_u("https://medicina.uchile.cl/x", "hospital-clinico-uchile") == ACADEMICO
    assert _cat_u(None, "hospital-clinico-uchile", dominio="uchile.cl") == ACADEMICO


def test_el_hospital_sigue_siendo_dueno_de_su_dominio_y_la_universidad_lo_ve_como_del_grupo():
    assert _cat_u("https://www.redclinica.cl/x", "hospital-clinico-uchile") == CORPORATIVAS_PROPIAS
    assert _cat_u("https://www.redclinica.cl/x", "universidad-de-chile") == CORPORATIVAS_PROPIAS


def test_un_sitio_sin_grupo_no_afecta_a_los_demas_sitios_de_la_marca():
    docs = [_doc("universidad-de-chile", "sitio", "uchile.cl"),
            _doc("universidad-de-chile", "sitio", "admisionuchile.cl")]
    # El grupo no hereda uchile.cl, pero sí admisionuchile.cl (no está en la lista).
    assert _cat_u("https://admisionuchile.cl/", "hospital-clinico-uchile", docs=docs) \
        == CORPORATIVAS_PROPIAS
    assert _cat_u("https://admisionuchile.cl/", "otra-marca", docs=docs) == CORPORATIVAS_TERCEROS


def test_radio_uchile_es_un_medio_en_cualquier_ficha_tambien_en_la_de_la_universidad():
    for marca in ("universidad-de-chile", "hospital-clinico-uchile", "cruz-verde", None):
        assert _cat_u("https://radio.uchile.cl/2026/01/01/nota/", marca) == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="radio.uchile.cl") == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="www.radio.uchile.cl") == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="envivo.radio.uchile.cl") == MAINSTREAM, marca


def test_radiojgm_uchile_es_un_medio_en_cualquier_ficha_tambien_en_la_de_la_universidad():
    for marca in ("universidad-de-chile", "hospital-clinico-uchile", "cruz-verde", None):
        assert _cat_u("https://radiojgm.uchile.cl/2026/01/01/nota/", marca) == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="radiojgm.uchile.cl") == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="www.radiojgm.uchile.cl") == MAINSTREAM, marca
        assert _cat_u(None, marca, dominio="envivo.radiojgm.uchile.cl") == MAINSTREAM, marca


def test_un_sitio_declarado_en_el_host_con_nombre_o_debajo_si_vale():
    # La regla por host solo descarta lo que cubre DESDE ARRIBA: quien declara
    # radio.uchile.cl (o un subdominio suyo) lo tiene como propio.
    docs = UCHILE + [_doc("radio-uchile", "sitio", "radio.uchile.cl"),
                     _doc("podcast-uchile", "sitio", "podcast.radio.uchile.cl")]
    assert _cat_u(None, "radio-uchile", dominio="radio.uchile.cl", docs=docs) == CORPORATIVAS_PROPIAS
    assert _cat_u(None, "radio-uchile", dominio="envivo.radio.uchile.cl", docs=docs) \
        == CORPORATIVAS_PROPIAS
    assert _cat_u(None, "podcast-uchile", dominio="podcast.radio.uchile.cl", docs=docs) \
        == CORPORATIVAS_PROPIAS
    assert _cat_u(None, "universidad-de-chile", dominio="radio.uchile.cl", docs=docs) == MAINSTREAM


def test_un_host_con_nombre_que_cede_no_le_quita_lo_propio_a_su_dominio():
    # play.google.com es ugc por host, y ugc cede ante lo oficial: si Google declara
    # google.com, en su ficha sigue siendo propio.
    docs = [_doc("google", "sitio", "google.com")]
    assert _cat_u("https://play.google.com/store/apps/x", "google", docs=docs) \
        == CORPORATIVAS_PROPIAS


def test_la_version_de_las_reglas_nombra_el_host_con_nombre_y_los_sitios_sin_grupo():
    assert "host-con-nombre-gana-al-subdominio-oficial" in cf.VERSION_REGLAS
    assert "sitios-sin-grupo" in cf.VERSION_REGLAS


# --- CDN y almacenamiento compartido -------------------------------------------------
# Las memorias y estados financieros que una marca publica desde su sitio suelen vivir
# en un CDN o un depósito compartido. Cuentan como corporativos solo si C16 declara la
# carpeta (o el subdominio) de esa marca; el servicio entero nunca.
CDN = [_doc("bice", "sitio", "storage.googleapis.com/static-sitio-publico.bice.cl"),
       _doc("banco-falabella", "sitio", "assets.ctfassets.net/p6eyia4djstu")]


def _cat_cdn(url, marca, dominio=None):
    return clasificar_cita(url, marca, dominio=dominio, reglas_previas=[regla_de_oficiales(CDN)])


def test_el_documento_en_la_carpeta_de_la_marca_es_corporativo():
    url = "https://storage.googleapis.com/static-sitio-publico.bice.cl/memorias/Banco%20BICE%202025.pdf"
    assert _cat_cdn(url, "bice", dominio="storage.googleapis.com") == CORPORATIVAS_PROPIAS
    assert _cat_cdn(url, "bci", dominio="storage.googleapis.com") == CORPORATIVAS_TERCEROS
    url = "https://assets.ctfassets.net/p6eyia4djstu/5frF/2b1d/Memoria.pdf"
    assert _cat_cdn(url, "banco-falabella", dominio="assets.ctfassets.net") == CORPORATIVAS_PROPIAS


def test_otra_carpeta_del_mismo_servicio_y_la_cita_sin_url_quedan_como_estaban():
    url = "https://storage.googleapis.com/otra-empresa/x.pdf"
    assert _cat_cdn(url, "bice", dominio="storage.googleapis.com") == SIN_CLASIFICAR
    assert _cat_cdn(None, "bice", dominio="storage.googleapis.com") == SIN_CLASIFICAR
    assert _cat_cdn("https://assets.ctfassets.net/otro/x.pdf", "banco-falabella") == SIN_CLASIFICAR
