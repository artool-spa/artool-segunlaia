"""`alias-v11`: `alias-v10` + URL que termina en el `)` sin pareja, «Red» como
sustantivo común y tarjetas de lugar con título en Google AI Mode.

Fixtures (respuestas de ejemplo escritas a mano):

* `tests/fixtures/api/google_ai_mode/tarjetas_formato_nuevo.ejemplo.json`:
  una respuesta 1.1 de clínicas con el formato de noviembre de 2026
  (`local_result`).
* `tests/fixtures/api/google_ai_mode/tarjetas_de_lugar_clinicas.ejemplo.json`:
  una respuesta 1.1 de clínicas con el formato anterior.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring import menciones as MEN

RAIZ = Path(__file__).resolve().parents[1]
AI = RAIZ / "fixtures" / "api" / "google_ai_mode"
NUEVO = AI / "tarjetas_formato_nuevo.ejemplo.json"
VIEJO = AI / "tarjetas_de_lugar_clinicas.ejemplo.json"
#: Tarjetas con «Sitio web» de VIEJO (la cuarta no lo trae).
TARJETAS_CON_LINK_EN_VIEJO = 3


@pytest.fixture(scope="module")
def marcas():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def v10(marcas):
    return MEN.MatcherAlias(marcas, "alias-v10")


@pytest.fixture(scope="module")
def v11(marcas):
    return MEN.MatcherAlias(marcas, "alias-v11")


def leer(ruta):
    return json.loads(ruta.read_text(encoding="utf-8"))


def filas(m, texto, raw_item, plataforma="google_ai_mode", categoria="clinicas"):
    kw = {"raw_item": raw_item} if m.config.ai_mode_fuentes else {}
    return {x.brand_id: x for x in m.menciones(
        "r", "run", texto, plataforma=plataforma, sources=[],
        categoria_id=categoria, **kw)}


def resumen(ms):
    return [(m.brand_id, m.mencion, m.pos_char, m.veces, m.dudosa_por,
             m.dudosa_tipo) for m in ms]


# -- rótulo -------------------------------------------------------------------

def test_alias_v11_es_v10_mas_cuatro_perillas():
    v10, v11 = MEN.CONFIGS["alias-v10"], MEN.CONFIGS["alias-v11"]
    assert dataclasses.replace(v11, url_cierra_parentesis=False,
                               alias_sustantivo_comun=False,
                               sustantivo_al_inicio=False,
                               ai_mode_tarjetas_con_titulo=False) == v10
    assert v11.url_cierra_parentesis and v11.alias_sustantivo_comun
    assert v11.ai_mode_tarjetas_con_titulo and v11.sustantivo_al_inicio


def test_lo_publicado_sigue_en_v10(v10, v11):
    assert MEN.MATCHER_VERSION == "alias-v10", (
        "alias-v11 es para la próxima medición; el default sigue en v10")
    assert MEN.rotulo_de_version(v11.matcher_version) == "alias-v11"
    assert v11.universo_version == v10.universo_version


@pytest.mark.parametrize("campo,token", [
    ("url_cierra_parentesis", "urlparentesis"),
    ("alias_sustantivo_comun", "sustantivo"),
    ("sustantivo_al_inicio", "inicio"),
    ("ai_mode_tarjetas_con_titulo", "aimode2")])
def test_cada_perilla_tiene_su_rotulo_experimental(campo, token):
    c = MEN.ConfigMatcher(ai_mode_fuentes=True, **{campo: True})
    v = MEN.version_de_config(c)
    assert v == f"exp:aimode+{token}"
    assert MEN.config_de_version(v) == c


def test_la_regla_de_ai_mode_de_v11_esta_fijada():
    assert AM.VERSION_V2 == MEN.AI_MODE_VERSION_DE_ALIAS_V11 == "ai-mode-v2"


def test_tarjetas_con_titulo_sin_la_regla_11_levanta(marcas):
    with pytest.raises(ValueError, match="ai_mode_fuentes"):
        MEN.MatcherAlias(marcas, config=MEN.ConfigMatcher(
            ai_mode_tarjetas_con_titulo=True))


# -- formato nuevo: la cola de la tarjeta no cuenta ---------------------------

def test_la_direccion_de_la_tarjeta_no_da_manquehue(v10, v11):
    """«Av. Manquehue Nte.» es la dirección de la tarjeta de Clínica Alemana."""
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    assert "manquehue" in filas(v10, texto, item), "control: v10 la contaba"
    assert "manquehue" not in filas(v11, texto, item), (
        "la dirección de una tarjeta de Maps no es una mención")


def test_isabel_la_catolica_no_da_uc_y_la_descripcion_si(v10, v11):
    """`uc` aparece en la descripción de la tarjeta de Red UC Christus
    («asociada a la Pontificia Universidad Católica»), que es respuesta, y en
    la dirección de Clínica MEDS («Isabel La Católica»), que no."""
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    antes, despues = filas(v10, texto, item)["uc"], filas(v11, texto, item)["uc"]
    assert antes.veces == 2
    assert despues.veces == 1, "la calle Isabel La Católica no es la UC"
    assert despues.pos_char == antes.pos_char
    assert despues.mencion == "Universidad Católica"


def test_red_uc_christus_cuenta_para_uc_christus_y_no_para_red(v10, v11):
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    assert "red-movilidad" in filas(v10, texto, item), "control"
    despues = filas(v11, texto, item)
    assert "red-movilidad" not in despues
    assert "uc-christus" in despues


def test_el_nombre_de_cada_tarjeta_sigue_contando(v11):
    """Ninguna aparición dentro del título de una tarjeta se pierde."""
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    ap = v11.apariciones(texto, plataforma="google_ai_mode", sources=[],
                         categoria_id="clinicas", raw_item=item)
    for lugar in AM.lugares_de_crudo(item):
        ini = texto.find("- " + lugar["title"].replace("(", "\\(")
                         .replace(")", "\\)")) + 2
        assert ini >= 2, lugar["title"]
        fin = texto.index(" — ", ini)
        dentro = {b for b, xs in ap.items() for a, _ in xs if ini <= a < fin}
        assert dentro, f"la tarjeta {lugar['title']!r} quedó sin marca"


def test_ninguna_aparicion_cae_en_la_cola_de_una_tarjeta(v10, v11):
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    colas = AM.colas_de_tarjetas(texto, item)
    assert len(colas) == len(AM.lugares_de_crudo(item))
    kw = dict(plataforma="google_ai_mode", sources=[], categoria_id="clinicas",
              raw_item=item)
    en_cola = lambda ap: [(b, a) for b, xs in ap.items() for a, _ in xs
                          if any(i <= a < f for i, f, _ in colas)]
    assert en_cola(v10.apariciones(texto, **kw)), "control: v10 caía en colas"
    assert en_cola(v11.apariciones(texto, **kw)) == []


def test_fuera_de_las_colas_v11_es_v10(v10, v11):
    """Lo único que cambia en estas respuestas es lo que cae en las colas y
    el «Red» de un título: el resto de las apariciones es idéntico."""
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    colas = AM.colas_de_tarjetas(texto, item)
    kw = dict(plataforma="google_ai_mode", sources=[], categoria_id="clinicas",
              raw_item=item)
    fuera = lambda ap: {(b, a, f) for b, xs in ap.items() for a, f in xs
                        if not any(i <= a < z for i, z, _ in colas)
                        and b != "red-movilidad"}
    assert fuera(v11.apariciones(texto, **kw)) == fuera(v10.apariciones(texto, **kw))


def test_la_cola_es_la_ficha_de_maps_y_no_la_descripcion():
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    ini, fin, tipo = AM.colas_de_tarjetas(texto, item)[0]
    assert tipo == AM.TIPO_COLA_TARJETA
    assert texto[ini:fin] == (" — 4.0★ \\(10 reviews\\) — Centro médico — "
                              "Av. Manquehue Nte. 100 — Abierto")
    assert texto[fin:].startswith(" — Atiende consultas, urgencias")


def test_una_tarjeta_sin_estado_termina_en_la_direccion():
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    colas = {texto[i - 60:i].split("- ")[-1]: texto[i:f]
             for i, f, _ in AM.colas_de_tarjetas(texto, item)}
    sc = next(v for k, v in colas.items() if k.startswith("Clínica San Carlos"))
    assert sc == " — 4.0★ \\(10 reviews\\) — Hospital — Cam. El Alba 100"


def test_una_tarjeta_que_no_calza_con_su_crudo_no_se_enmascara():
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    otro = json.loads(json.dumps(item))
    otro["text_blocks"][2]["list"][0]["local_result"]["address"] = "Otra 1"
    colas = AM.colas_de_tarjetas(texto, otro)
    assert len(colas) == len(AM.lugares_de_crudo(item)) - 1
    assert all("Manquehue" not in texto[i:f] for i, f, _ in colas)


def test_las_colas_no_entran_en_el_bloque_de_fuentes():
    """Una línea idéntica a una tarjeta, pero dentro de las fuentes."""
    raw = {"text_blocks": [{"type": "list", "list": [{"local_result": {
        "title": "Clínica X", "rating": 4.1, "address": "Av. Manquehue 1"}}]}]}
    linea = "- Clínica X — 4.1★ — Av. Manquehue 1"
    assert AM.colas_de_tarjetas(_con_lineas(linea), raw), "control"
    texto = "Intro." + AM.ENCABEZADO_REFERENCIAS + linea + "\n"
    assert AM.colas_de_tarjetas(texto, raw) == []


def test_sin_crudo_explicito_levanta_en_ai_mode(v11):
    texto = leer(NUEVO)["reconstructed_markdown"]
    with pytest.raises(ValueError, match="raw_item"):
        v11.menciones("r", "run", texto, plataforma="google_ai_mode",
                      sources=[], categoria_id="clinicas")


def test_sin_ruido_sin_crudo_levanta_en_ai_mode(v11):
    """La ficha del back-office llama `_sin_ruido` directo: tiene que
    levantar ahí, no solo en `_con_tarjetas`."""
    texto = leer(NUEVO)["reconstructed_markdown"]
    with pytest.raises(ValueError, match="cola"):
        v11._sin_ruido(texto, "google_ai_mode", [])


def test_con_crudo_none_no_enmascara_colas(v10, v11):
    texto = leer(NUEVO)["reconstructed_markdown"]
    assert "manquehue" in filas(v11, texto, None)
    # El «Red» del título «Red UC Christus» es el otro cambio de v11 (la
    # regla del sustantivo), no una cola: se deja fuera de la comparación.
    sin_red = lambda ms: [x for x in resumen(ms) if x[0] != "red-movilidad"]
    assert sin_red(filas(v11, texto, None).values()) == \
        sin_red(filas(v10, texto, None).values())


def test_las_colas_no_se_enmascaran_en_otra_plataforma(v11):
    item = leer(NUEVO)
    texto = item["reconstructed_markdown"]
    assert "manquehue" in filas(v11, texto, item, plataforma="perplexity")


# -- «Red» como sustantivo común ----------------------------------------------

@pytest.mark.parametrize("texto,cuenta", [
    ("La Red de salud UC", False),
    ("usa Red del sur", False),
    ("RED DE buses", False),
    ("Red MTS vende", False),
    ("Red Metropolitana de Movilidad", True),
    ("la app Red Mobility", True),
    ("el sistema Red, que", True),
    ("el sistema Red integra los buses", True),
    ("usa Red.", True),
    ("Red\nDe nuevo", True),
    ("Red 5G", True),
])
def test_regla_de_la_palabra_siguiente(v11, texto, cuenta):
    ms = {x.brand_id for x in v11.menciones("r", "run", texto,
                                            plataforma="claude")}
    assert ("red-movilidad" in ms) == cuenta


@pytest.mark.parametrize("texto", ["Red App planifica viajes",
                                   "el Sistema Red Metropolitano"])
def test_red_seguida_de_una_palabra_permitida_cuenta_como_aparicion(v11, texto):
    """Por aparición: en las respuestas reales la marca suele contar igual
    por «Red Movilidad», así que el conjunto de marcas no lo mostraría."""
    ap = v11.apariciones(texto, plataforma="claude")
    assert [texto[a:f] for a, f in ap.get("red-movilidad", [])] == ["Red"]


@pytest.mark.parametrize("texto,cuenta", [
    ("Red integra los buses", False),
    ("Hoy. Red global de pagos", False),
    ("Ventajas: Red amplia de sucursales", False),
    ("Intro:\n- Red física con 300 sucursales", False),
    ("| Atributo | Red amplia |", False),
    ("## Red actual y expansión", False),
    ("1. Red educativa privada", False),
    ("Intro.\n\n**Red asociada** a la UC", False),
    ("• Red masiva de puntos", False),
    ("«Red integra» dijo", False),
    ("Hoy, Red integra los buses", True),
    ("el modelo de Red separa la flota", True),
    ("Red, el sistema", True),
    ("Red\nintegra", True),
    ("Red 5G llega", True),
])
def test_red_al_inicio_de_oracion_seguida_de_minuscula(v11, texto, cuenta):
    """Al inicio de oración la mayúscula de «Red» no dice nada: seguida de
    una palabra en minúscula es el sustantivo («Red global…»). En medio de
    la oración la mayúscula sí distingue al sistema («el modelo de Red…»)."""
    ap = v11.apariciones(texto, plataforma="claude")
    assert bool(ap.get("red-movilidad")) == cuenta


def test_red_al_inicio_cuenta_en_v10(v10):
    ap = v10.apariciones("Red integra los buses", plataforma="claude")
    assert ap.get("red-movilidad"), "control: v10 la contaba"


def test_red_al_inicio_es_su_propia_perilla(marcas):
    """Sin `sustantivo_al_inicio`, v11 vuelve a contar «Red integra…»."""
    m = MEN.MatcherAlias(marcas, config=dataclasses.replace(
        MEN.CONFIGS["alias-v11"], sustantivo_al_inicio=False))
    assert m.apariciones("Red integra los buses", plataforma="claude")


def test_red_movilidad_entera_no_pasa_por_la_regla(v11):
    ms = v11.menciones("r", "run", "Red Movilidad de Santiago",
                       plataforma="claude")
    assert [m.brand_id for m in ms] == ["red-movilidad"]


def test_la_regla_es_solo_de_la_variante_listada(marcas, v11):
    """«Transantiago de noche» no pasa por la regla: solo «Red» está listada."""
    ms = v11.menciones("r", "run", "Transantiago de noche", plataforma="claude")
    assert [m.brand_id for m in ms] == ["red-movilidad"]


# -- URL que termina en el `)` sin pareja -------------------------------------

def test_la_marca_pegada_al_link_de_la_tarjeta_cuenta(v10, v11):
    """La aparición que empieza justo después del `)` del link «Sitio web»."""
    t = ("Algunas clínicas de Santiago:\n\n"
         "Llamar[Cómo llegar](https://www.google.com/maps/dir//x)"
         "[Sitio web](https://www.google.com/goto?url=x)Clínica Alemana atiende "
         "consultas y urgencias.\n")
    kw = dict(plataforma="google_ai_mode", sources=[], categoria_id="clinicas",
              raw_item=None)
    pegada = t.index(")", t.index("[Sitio web](")) + 1
    inicios = lambda m: {a for a, _ in m.apariciones(t, **kw).get(
        "clinica-alemana", [])}
    assert pegada not in inicios(v10), "control: v10 la enmascaraba"
    assert pegada in inicios(v11)


def test_una_url_con_parentesis_se_enmascara_entera():
    t = "ver https://es.wikipedia.org/wiki/X_(banco) hoy"
    assert MEN.enmascarar_urls(t, hasta_parentesis=True) == \
        "ver" + " " * 40 + " hoy"
    assert MEN.enmascarar_urls(t) == MEN.enmascarar_urls(t, True)


def test_la_url_termina_en_el_cierre_del_link():
    t = "[Cómo llegar](https://g.co/a)Jumbo abre"
    assert MEN.enmascarar_urls(t, hasta_parentesis=True).endswith(")Jumbo abre")
    assert "Jumbo" not in MEN.enmascarar_urls(t), "v10 se la lleva"


# -- formato anterior: el resto no cambia ---------------------------------------

def test_tarjetas_del_formato_anterior_igual_que_v10(v10, v11):
    """La respuesta de clínicas con el formato anterior da las mismas filas:
    el «Red» que destapa la regex nueva («…)Red de salud») no cuenta por la
    regla del sustantivo."""
    item = leer(VIEJO)
    texto = item["reconstructed_markdown"].strip()
    assert resumen(filas(v11, texto, item).values()) == \
        resumen(filas(v10, texto, item).values())
    sin_regla_red = MEN.MatcherAlias(load_alpha_brands(
        DATA_DIR / "brands.alpha.yaml"), config=dataclasses.replace(
            MEN.CONFIGS["alias-v11"], alias_sustantivo_comun=False))
    assert "red-movilidad" in filas(sin_regla_red, texto, item), (
        "control: sin la regla, la regex nueva destapa «Red de salud»")


def test_el_bloque_estricto_reconoce_las_tarjetas_del_formato_anterior():
    item = leer(VIEJO)
    assert AM.enlaces_de_tarjetas(item, estricta=True) == \
        AM.enlaces_de_tarjetas(item)
    enlaces = AM.enlaces_de_tarjetas(item, estricta=True)
    assert len([e for e in enlaces if e]) == TARJETAS_CON_LINK_EN_VIEJO


def test_un_parrafo_que_empieza_con_como_llegar_no_es_tarjeta():
    prosa = {"type": "paragraph",
             "snippet": "Cómo llegar: toma la línea 1 del Metro."}
    tarjeta = {"type": "paragraph", "snippet": "Cómo llegarSitio webAbre.",
               "snippet_links": [{"text": "Cómo llegar", "link": "https://m"},
                                 {"text": "Sitio web", "link": "https://x.cl"}]}
    assert AM.es_bloque_de_tarjeta(prosa), "v1 la confundía"
    assert not AM.es_bloque_de_tarjeta(prosa, estricta=True)
    assert AM.es_bloque_de_tarjeta(tarjeta, estricta=True)
    raw = {"text_blocks": [prosa, tarjeta]}
    texto = "[Cómo llegar](https://m)[Sitio web](https://x.cl)Abre."
    assert AM.tarjetas(texto, raw) == [], "v1: desalineada, no atribuye"
    assert len(AM.tarjetas(texto, raw, estricta=True)) == 1




# -- formas que los ejemplos no traen (supuestos) -------------------------------

def _con_lineas(*lineas):
    return "Intro.\n\n" + "\n".join(lineas) + "\n"


def test_una_tarjeta_sin_resenas_tambien_se_enmascara():
    """Supuesto: una calificación sin `(N reviews)`. El ejemplo trae siempre
    las dos; la forma es la de esas líneas sin el paréntesis."""
    raw = {"text_blocks": [{"type": "list", "list": [{"local_result": {
        "title": "Clínica X", "rating": 4.1, "type": "Hospital",
        "address": "Av. Manquehue 1"}}]}]}
    texto = _con_lineas("- Clínica X — 4.1★ — Hospital — Av. Manquehue 1")
    [(i, f, _)] = AM.colas_de_tarjetas(texto, raw)
    assert texto[i:f] == " — 4.1★ — Hospital — Av. Manquehue 1"


def test_el_mismo_lugar_dos_veces_enmascara_las_dos_lineas():
    lugar = {"title": "Clínica X", "rating": 4.1, "reviews": 3,
             "address": "Av. Manquehue 1"}
    raw = {"text_blocks": [{"type": "list", "list": [
        {"local_result": lugar}, {"local_result": lugar}]}]}
    linea = "- Clínica X — 4.1★ \\(3 reviews\\) — Av. Manquehue 1"
    texto = _con_lineas(linea, "  - Perfil: algo.", linea)
    colas = AM.colas_de_tarjetas(texto, raw)
    assert len(colas) == 2 and colas[0][0] != colas[1][0], (
        "cada local_result enmascara su propia línea, en orden")


def test_v11_atribuye_tarjetas_aunque_el_crudo_traiga_prosa_como_llegar(
        v10, v11):
    """Formato anterior con un párrafo de prosa que empieza con «Cómo
    llegar»: con v10 el crudo tiene una tarjeta de más, no se alinean y no
    se atribuye ninguna; con v11 (bloque estricto) sí."""
    item = json.loads(VIEJO.read_text(encoding="utf-8"))
    texto = item["reconstructed_markdown"].strip()
    item["text_blocks"].insert(1, {"type": "paragraph",
                                   "snippet": "Cómo llegar: en Metro."})
    texto = texto.replace("\n\n", "\n\nCómo llegar: en Metro.\n\n", 1)
    assert AM.tarjetas(texto, item) == [], "control: v1 desalinea"
    kw = dict(plataforma="google_ai_mode", sources=[], categoria_id="clinicas",
              raw_item=item)
    tarjetas = lambda m: sum(texto[a:f] == AM.TEXTO_SITIO_WEB
                             for xs in m.apariciones(texto, **kw).values()
                             for a, f in xs)
    assert tarjetas(v10) == 0
    assert tarjetas(v11) == TARJETAS_CON_LINK_EN_VIEJO, (
        "las tarjetas con «Sitio web» se atribuyen por su dominio")


def test_una_tarjeta_sin_sitio_web_sigue_siendo_tarjeta_estricta():
    sin_sitio = {"type": "paragraph", "snippet": "LlamarCómo llegarAbre.",
                 "snippet_links": [{"text": "Cómo llegar", "link": "https://m"}]}
    assert AM.es_bloque_de_tarjeta(sin_sitio, estricta=True)
