"""Tabla de dominios clasificados (`_DOMINIOS_CLASIFICADOS`): dominio -> tipo, y su precedencia."""
import pytest

from segunlaia import clasificacion_fuentes as cf
from segunlaia.clasificacion_fuentes import clasificar_cita, clasificar_dominio, regla_de_oficiales

TABLA = dict(cf._DOMINIOS_CLASIFICADOS)

# Una muestra escrita a mano (no derivada de la tabla) fija el contrato dominio -> tipo.
ESPERADOS = {
    "tradingview.com": "esp", "alairelibre.cl": "main", "cntv.cl": "gob", "redalyc.org": "acad",
    "zoominfo.com": "dir", "wanderlog.com": "ugc", "mercopress.com": "main",
    "nextapple.com": "main", "ox.ac.uk": "acad", "aa.com.tr": "main", "jkn.co.kr": "main",
    "all.biz": "dir", "gob.cl": "gob", "unirioja.es": "acad", "substack.com": "ugc",
    "cne.cl": "gob", "fne.cl": "gob", "sag.cl": "gob", "cplt.cl": "gob", "fiscalizacion.cl": "gob",
    "munistgo.cl": "gob", "gob.pe": "gob", "gov.uk": "gob",
}


def test_la_tabla_no_esta_vacia_y_usa_tipos_existentes():
    assert len(TABLA) >= 190
    assert set(TABLA.values()) <= set(cf.CATEGORIAS)
    assert not set(TABLA.values()) & {"corp_propia", "corp_terceros", "otro"}


def test_la_tabla_son_dominios_registrables_en_minusculas():
    for d in TABLA:
        assert d == d.lower() and cf.dominio_registrable(d) == d


@pytest.mark.parametrize("dominio,tipo", sorted(TABLA.items()))
def test_cada_dominio_de_la_tabla_entra(dominio, tipo):
    assert clasificar_dominio(dominio) == tipo
    assert clasificar_dominio("www." + dominio) == tipo
    assert clasificar_cita(f"https://www.{dominio}/x") == tipo


@pytest.mark.parametrize("dominio,tipo", sorted(ESPERADOS.items()))
def test_muestra_escrita_a_mano(dominio, tipo):
    assert clasificar_cita(f"https://{dominio}/a") == tipo


@pytest.mark.parametrize("host,tipo", [
    ("en.mercopress.com", "main"), ("dialnet.unirioja.es", "acad"),
    ("wwwfs.mineduc.cl", "gob"), ("news.nextapple.com", "main"),
    ("reutersinstitute.politics.ox.ac.uk", "acad"), ("growthmorning.substack.com", "ugc"),
])
def test_un_subdominio_toma_el_tipo_de_su_dominio_registrable(host, tipo):
    assert clasificar_cita(f"https://{host}/p") == tipo


@pytest.mark.parametrize("dominio", [
    "mercopress.cl", "tradingview.cl", "nextapple.cl", "minsal.com", "zoominfo.cl",
    "fakecntv.cl", "cntv.com", "apple.com", "google.com", "sec.com"])
def test_un_dominio_parecido_fuera_de_la_tabla_sigue_en_otro(dominio):
    assert dominio not in TABLA
    assert clasificar_dominio(dominio) == "otro"


def test_nextapple_no_es_apple_y_apple_sigue_sin_tipo():
    assert clasificar_cita("https://news.nextapple.com/x") == "main"
    for host in ("maps.apple.com", "books.apple.com", "apple.com"):
        assert clasificar_cita(f"https://{host}/x") == "otro"
    assert clasificar_cita("https://apps.apple.com/x") == "ugc"  # la regla por host de siempre


def test_los_hosts_sin_clasificar_no_estan_en_la_tabla():
    for host in ("google.com", "sites.google.com", "maps.apple.com", "books.apple.com", "translate.google.com"):
        assert clasificar_cita(f"https://{host}/x") == "otro"
    assert "google.com" not in TABLA and "apple.com" not in TABLA


DOCS = [{"brand_id": "marca_a", "tipo": "sitio", "clave": "cntv.cl"},
        {"brand_id": "marca_a", "tipo": "sitio", "clave": "marca-a.cl"}]


def test_la_tabla_no_pisa_a_c16_lo_propio_gana():
    regla = regla_de_oficiales(DOCS)
    assert clasificar_cita("https://cntv.cl/x", "marca_a", reglas_previas=[regla]) == "corp_propia"
    assert clasificar_cita("https://marca-a.cl/x", "marca_a", reglas_previas=[regla]) == "corp_propia"


def test_ante_lo_oficial_de_otra_marca_la_tabla_conserva_su_tipo():
    """Como medios y gobierno: el tipo explícito no cede ante un oficial ajeno."""
    regla = regla_de_oficiales(DOCS)
    assert clasificar_cita("https://cntv.cl/x", "marca_b", reglas_previas=[regla]) == "gob"


def test_la_tabla_gana_a_las_regex_por_nombre(monkeypatch):
    """No hay hoy un dominio de la tabla que las regex clasifiquen distinto (todos eran «otro»);
    se prueba el mecanismo con un dominio que `_RE_ESP` ve como `esp` y la tabla manda a `gob`."""
    assert clasificar_dominio("bloomberg.com") == "esp"
    monkeypatch.setitem(cf._DOMINIOS_CLASIFICADOS, "bloomberg.com", "gob")
    assert clasificar_dominio("bloomberg.com") == "gob"
    assert clasificar_dominio("gob.cl") == "gob"
    monkeypatch.setitem(cf._DOMINIOS_CLASIFICADOS, "sii.cl", "esp")  # `_RE_GOB` lo ve como gob
    assert clasificar_dominio("sii.cl") == "esp"


def test_las_reglas_por_host_van_antes_que_la_tabla(monkeypatch):
    monkeypatch.setitem(cf._DOMINIOS_CLASIFICADOS, "yahoo.com", "gob")
    assert clasificar_dominio("finance.yahoo.com") == "esp"


def test_la_version_de_las_reglas_nombra_la_tabla():
    assert "dominios-clasificados" in cf.VERSION_REGLAS


# Organismos públicos inequívocos de la medición de noviembre que quedaban en «Otras fuentes».
ORGANISMOS = ("cne.cl fne.cl sag.cl sernapesca.cl subpesca.cl cenabast.cl aduana.cl minvu.cl hacienda.cl "
              "prochile.cl fiscaliadechile.cl indh.cl presidencia.cl servel.cl pdichile.cl sence.cl "
              "ayudamineduc.cl corfo.cl dtpm.cl cplt.cl fiscalizacion.cl gob.pe gob.mx gob.ec gov.uk "
              "gov.fk munistgo.cl municipalidadmaipu.cl gobiernosantiago.cl seremidesaludnuble.cl").split()


@pytest.mark.parametrize("dominio", ORGANISMOS)
def test_organismos_publicos_son_reguladores_y_gobierno(dominio):
    assert clasificar_cita(f"https://www.{dominio}/x") == "gob"
    assert clasificar_dominio(dominio) == "gob"


def test_cne_cl_es_gobierno_y_sus_parecidos_no():
    assert clasificar_dominio("cne.cl") == "gob"
    assert clasificar_dominio("www.cne.cl") == "gob"
    for parecido in ("cne.com", "fakecne.cl", "cnec.cl", "cne.org"):
        assert clasificar_dominio(parecido) == "otro"


def test_los_dudosos_no_se_clasifican_solos():
    # Empresas del Estado, corporaciones privadas y organismos internacionales: decide el equipo.
    for d in ("ciren.cl", "demre.cl", "europa.eu", "who.int", "oecd.org", "worldbank.org",
              "cepal.org", "bomberos.cl"):
        assert clasificar_dominio(d) == "otro", d


def test_la_version_nombra_los_organismos_publicos():
    assert "organismos-publicos" in cf.VERSION_REGLAS


MEDIOS_ESPECIALIZADOS = ("redimin.cl chilepaisminero.com miningpress.com mundomineria.cl industriaminera.cl "
                         "enernews.com induambiente.com miningmx.com northernminer.com revistacrisol.cl "
                         "energiminas.com mining-technology.com mineriayfuturo.cl elinversorenergetico.com").split()
MEDIOS_GENERALES = "timeline.cl nuevopoder.cl regionalista.cl".split()


@pytest.mark.parametrize("dominio", MEDIOS_ESPECIALIZADOS)
def test_prensa_minera_y_de_energia_es_medio_especializado(dominio):
    assert clasificar_cita(f"https://www.{dominio}/nota") == "esp"


@pytest.mark.parametrize("dominio", MEDIOS_GENERALES)
def test_medios_generales_nuevos_son_mainstream(dominio):
    assert clasificar_cita(f"https://www.{dominio}/nota") == "main"


def test_los_dudosos_de_prensa_no_se_clasifican_solos():
    for d in ("metal.com", "stocktitan.net", "amagazine.cl", "mineria-pa.com", "agenciatierraviva.com.ar"):
        assert clasificar_dominio(d) == "otro", d


GREMIOS = ("consejominero.cl sonami.cl amchamchile.cl ccs.cl icare.cl asimet.cl anac.cl conadecus.cl "
           "odecu.cl ahk.de cnc.cl fedetur.cl sofofa.cl sonapesca.cl sna.cl abif.cl generadoras.cl "
           "cchc.cl cpc.cl anda.cl conapyme.cl fedeleche.cl electricas.cl salmonchile.cl "
           "multigremialnacional.cl swisschile.cl achiga.cl chilealimentos.com cifchile.cl asech.cl "
           "fedefruta.cl").split()








@pytest.mark.parametrize("dominio", ["coordinador.cl", "conaf.cl", "fonasa.cl", "senapred.cl"])
def test_coordinador_conaf_y_servicios_son_gobierno(dominio):
    assert clasificar_cita(f"https://www.{dominio}/x") == "gob"


NO_MEDIDOS = "enap.cl zofri.cl polla.cl casamoneda.cl puertovalparaiso.cl".split()


@pytest.mark.parametrize("dominio", NO_MEDIDOS)
def test_empresas_del_estado_no_medidas_son_corporativas_de_terceros(dominio):
    assert dominio in cf.CORPORATIVOS_NO_MEDIDOS
    assert dominio not in TABLA
    assert clasificar_cita(f"https://www.{dominio}/x", "cualquiera") == "corp_terceros"
    assert clasificar_dominio(dominio) == "corp_terceros"


def test_una_empresa_no_medida_que_se_declara_oficial_es_propia_en_su_ficha():
    regla = regla_de_oficiales([{"brand_id": "polla", "tipo": "sitio", "clave": "polla.cl"}])
    assert clasificar_cita("https://polla.cl/x", "polla", reglas_previas=[regla]) == "corp_propia"
    assert clasificar_cita("https://polla.cl/x", "otra", reglas_previas=[regla]) == "corp_terceros"


def test_las_empresas_del_estado_que_son_marca_medida_siguen_la_regla_de_oficiales():
    docs = [{"brand_id": "metro-santiago", "tipo": "sitio", "clave": "metro.cl"},
            {"brand_id": "efe", "tipo": "sitio", "clave": "efe.cl"}]
    regla = regla_de_oficiales(docs)
    for dominio, dueno in (("metro.cl", "metro-santiago"), ("efe.cl", "efe")):
        assert dominio not in cf.CORPORATIVOS_NO_MEDIDOS
        assert clasificar_cita(f"https://{dominio}/x", dueno, reglas_previas=[regla]) == "corp_propia"
        assert clasificar_cita(f"https://{dominio}/x", "ccu", reglas_previas=[regla]) == "corp_terceros"
        # sin declarar, por nombre es «Otras fuentes»: lo decide C16, no una lista aparte
        assert clasificar_cita(f"https://{dominio}/x", "ccu") == "otro"


def test_los_organismos_internacionales_y_bomberos_siguen_en_otras_fuentes():
    for d in ("oecd.org", "worldbank.org", "cepal.org", "who.int", "bomberos.cl", "europa.eu", "iadb.org"):
        assert clasificar_cita(f"https://www.{d}/x") == "otro", d




MEDIOS_DE_AVIACION_Y_TURISMO = "ladevi.info aviacionline.com aviacionnews.com elaereo.com".split()


@pytest.mark.parametrize("dominio", MEDIOS_DE_AVIACION_Y_TURISMO)
def test_medios_de_aviacion_y_turismo_son_especializados(dominio):
    assert clasificar_cita(f"https://www.{dominio}/nota") == "esp"
    assert clasificar_dominio(dominio) == "esp"


@pytest.mark.parametrize("host", ["chile.ladevi.info", "argentina.ladevi.info", "pais-inventado.ladevi.info",
                                  "m.aviacionline.com", "www.elaereo.com"])
def test_los_subdominios_de_un_medio_de_la_tabla_son_especializados(host):
    assert clasificar_cita(f"https://{host}/nota") == "esp"
    assert clasificar_dominio(host) == "esp"


@pytest.mark.parametrize("host", ["ladevi.com", "fakeladevi.info", "ladevi.info.cl", "ladevi-info.com",
                                  "aviacionline.cl", "elaereo.cl", "aviacionnews.net"])
def test_un_parecido_de_estos_medios_no_calza(host):
    assert clasificar_dominio(host) == "otro", host


def test_region2_es_medio_de_comunicacion_y_no_especializado():
    # Medio regional general (policial, política, deportes), igual que regionalista.cl.
    assert clasificar_cita("https://www.region2.cl/nota") == "main"
    assert clasificar_dominio("sub.region2.cl") == "main"
    assert clasificar_dominio("region2.com") == "otro" and clasificar_dominio("fakeregion2.cl") == "otro"


def test_aviones_com_es_un_sindicato_y_se_queda_en_otras_fuentes():
    # Sitio de la Asociación del Personal Técnico Aeronáutico (APTA): no es prensa.
    assert clasificar_cita("https://aviones.com/nota") == "otro"
    assert clasificar_dominio("www.aviones.com") == "otro"


DECIDIDOS_A_MANO = {
    "lavozdemaipu.cl": "main", "lavozdepucon.cl": "main",
    "aerolatinnews.com": "esp", "airadvisor.com": "esp", "guiachileenergia.cl": "esp",
    "mapache.ai": "corp_terceros", "metrogasesp.com": "corp_terceros", "naturgy.com": "corp_terceros",
    "redinter.cl": "corp_terceros", "tiendanube.com": "corp_terceros",
}


@pytest.mark.parametrize("dominio,tipo", sorted(DECIDIDOS_A_MANO.items()))
def test_dominios_decididos_a_mano(dominio, tipo):
    assert clasificar_dominio(dominio) == tipo
    assert clasificar_cita(f"https://www.{dominio}/x") == tipo


@pytest.mark.parametrize("dominio", ["esim.holafly.com", "financialfilings.com", "google.com", "kayak.cl",
                                     "olca.cl", "terram.cl"])
def test_dominios_decididos_como_otras_fuentes_siguen_ahi(dominio):
    assert clasificar_dominio(dominio) == "otro"
    assert clasificar_cita(f"https://{dominio}/x") == "otro"


def test_los_corporativos_de_terceros_decididos_van_en_la_lista_de_no_medidos_y_no_en_la_tabla():
    for d in ("mapache.ai", "metrogasesp.com", "naturgy.com", "redinter.cl", "tiendanube.com"):
        assert d in cf.CORPORATIVOS_NO_MEDIDOS and d not in TABLA


def test_la_version_nombra_los_dominios_decididos_a_mano():
    assert "dominios-clasificados-a-mano-20261203" in cf.VERSION_REGLAS
    assert "dominios-clasificados-20261020" in cf.VERSION_REGLAS


def test_supermercadoaldia_es_especializado():
    assert clasificar_dominio("supermercadoaldia.cl") == "esp"
    assert clasificar_cita("https://www.supermercadoaldia.cl/nota") == "esp"
    assert clasificar_dominio("blog.supermercadoaldia.cl") == "esp"
    assert clasificar_dominio("supermercadoaldia.com") == "otro"
    assert "supermercadoaldia-esp-20261203" in cf.VERSION_REGLAS
