"""Tipo «Directorios y rankings», reclasificaciones por dominio y por host, y Translate."""
from urllib.parse import quote

import pytest

from segunlaia import clasificacion_fuentes as cf
from segunlaia.clasificacion_fuentes import clasificar_cita, clasificar_dominio, regla_de_oficiales

DIRECTORIOS = (
    "legal500.com chambers.com greatplacetowork.cl greatplacetowork.com greatplacetowork.com.pe "
    "topuniversities.com merco.info latinlawyer.com rankingslatam.com unirank.org uniranks.com "
    "bcorporation.net leadersleague.com bestlawyers.com theworlds50best.com red-conecta.com "
    "portalchile.org dequienes.cl tasas.cl queplan.cl comparaiso.cl opiniones.cl tuquejasuma.com "
    "topdoctors.cl academiaxray.cl icrchile.cl hrratings.com ambest.com fitchratings.com "
    "pactoglobal.cl sumandovalor.cl grandesmarcas.cl"
).split()


def test_el_tipo_nuevo_existe_con_su_nombre():
    assert cf.DIRECTORIOS == "dir"
    assert "dir" in cf.CATEGORIAS
    assert cf.NOMBRES_CATEGORIA["dir"] == "Directorios y rankings"


@pytest.mark.parametrize("dominio", DIRECTORIOS)
def test_cada_dominio_de_directorios_entra(dominio):
    assert clasificar_dominio(dominio) == "dir"
    assert clasificar_dominio("www." + dominio) == "dir"
    assert clasificar_cita(f"https://www.{dominio}/x") == "dir"


@pytest.mark.parametrize("dominio", [
    "mercopress.com", "rankia.cl", "forbes.com",
    "forbes.cl", "rankmi.com"])
def test_los_falsos_amigos_no_entran(dominio):
    assert clasificar_dominio(dominio) != "dir"


def test_fitch_es_directorio_y_no_especializado():
    assert clasificar_dominio("fitchratings.com") == "dir"
    assert clasificar_dominio("moodys.com") == "esp"  # el resto de _RE_ESP sigue igual


@pytest.mark.parametrize("dominio,esperada", [
    ("tdlc.cl", "gob"), ("msn.com", "main"),
    ("ground.news", "esp"), ("doe.cl", "esp"), ("elperiodista.cl", "esp"),
    ("larepublica.pe", "esp"), ("marketing4ecommerce.cl", "esp"),
    ("reclamoschile.com", "ugc"), ("telefonosparareclamoscl.com", "ugc"),
    ("reclamosenchile.com", "ugc"), ("telefonosparareclamos.com", "ugc"),
])
def test_reclasificaciones_por_dominio(dominio, esperada):
    assert clasificar_dominio(dominio) == esperada
    assert clasificar_cita(f"https://{dominio}/a") == esperada


@pytest.mark.parametrize("host,esperada", [
    ("finance.yahoo.com", "esp"), ("uk.finance.yahoo.com", "esp"),
    ("es.finanzas.yahoo.com", "esp"), ("finanzas.yahoo.com", "esp"),
    ("www.yahoo.com", "main"), ("yahoo.com", "main"), ("cl.noticias.yahoo.com", "main"),
    ("play.google.com", "ugc"), ("apps.apple.com", "ugc"),
    ("podcasts.apple.com", "ugc"), ("groups.google.com", "ugc"),
    ("www.google.com", "otro"), ("google.com", "otro"), ("sites.google.com", "otro"),
    ("maps.apple.com", "otro"), ("books.apple.com", "otro"),
    ("fakefinance.yahoo.com", "main"),
])
def test_reglas_por_host(host, esperada):
    assert clasificar_dominio(host) == esperada
    assert clasificar_cita(f"https://{host}/p") == esperada
    assert clasificar_cita(dominio=host) == esperada


def _traducida(url_original: str | None, host="translate.google.com") -> str:
    base = f"https://{host}/translate?hl=es&sl=en&tl=es"
    return base if url_original is None else f"{base}&u={quote(url_original, safe='')}"


@pytest.mark.parametrize("original,esperada", [
    ("https://www.latercera.com/nota", "main"),
    ("https://finance.yahoo.com/quote/X", "esp"),
    ("https://es.wikipedia.org/wiki/A", "wiki"),
    ("https://www.legal500.com/x", "dir"),
    ("https://www.sitiodesconocido.cl/swot", "otro"),
    ("https://play.google.com/store/apps/details?id=a", "ugc"),
])
def test_translate_clasifica_el_sitio_traducido(original, esperada):
    url = _traducida(original)
    assert clasificar_cita(url, None, dominio="translate.google.com") == esperada
    assert clasificar_cita(url) == esperada


def test_translate_sin_u_o_ilegible_es_otro():
    for url in (_traducida(None), "https://translate.google.com/?u=", "https://translate.google.com/?u=%%%",
                "https://translate.google.com/?u=" + quote("/solo/ruta", safe="")):
        assert clasificar_cita(url) == "otro"
    assert clasificar_cita(None, dominio="translate.google.com") == "otro"
    assert clasificar_dominio("translate.google.com") == "otro"


def test_translate_hacia_translate_no_se_encadena():
    interna = _traducida("https://www.latercera.com/x")
    assert clasificar_cita(_traducida(interna)) == "otro"


def test_translate_acepta_u_sin_esquema():
    assert clasificar_cita("https://translate.google.com/?u=www.latercera.com%2Fx") == "main"


DOCS = [
    {"brand_id": "marca_a", "tipo": "sitio", "clave": "marca-a.cl"},
    {"brand_id": "marca_b", "tipo": "sitio", "clave": "marca-b.cl"},
]


def test_translate_hacia_un_oficial_de_c16_usa_la_regla_previa():
    regla = regla_de_oficiales(DOCS)
    url = _traducida("https://www.marca-a.cl/producto")
    assert clasificar_cita(url, "marca_a", reglas_previas=[regla]) == "corp_propia"
    assert clasificar_cita(url, "marca_b", reglas_previas=[regla]) == "corp_terceros"
    assert clasificar_cita(url, "marca_b") == "otro"


def test_un_oficial_sigue_ganando_en_hosts_con_regla():
    docs = DOCS + [{"brand_id": "marca_a", "tipo": "sitio", "clave": "play.google.com"}]
    regla = regla_de_oficiales(docs)
    assert clasificar_cita("https://play.google.com/x", "marca_a", reglas_previas=[regla]) == "corp_propia"


def test_la_version_de_las_reglas_nombra_el_cambio():
    assert "directorios" in cf.VERSION_REGLAS


def test_dir_no_cede_ante_el_oficial_de_otra_marca_pero_si_gana_el_propio():
    """Como medios y gobierno, `dir` conserva su tipo ante lo oficial de OTRA marca;
    lo oficial de la marca de la ficha es siempre `corp_propia`."""
    regla = regla_de_oficiales([
        {"brand_id": "marca_a", "tipo": "sitio", "clave": "rankmi.com"},
        {"brand_id": "marca_a", "tipo": "sitio", "clave": "legal500.com"}])
    assert clasificar_cita("https://legal500.com/x", "marca_b", reglas_previas=[regla]) == "dir"
    assert clasificar_cita("https://legal500.com/x", "marca_a", reglas_previas=[regla]) == "corp_propia"
    # Lo que sí cede sigue cediendo.
    assert clasificar_cita("https://rankmi.com/x", "marca_b", reglas_previas=[regla]) == "corp_terceros"
