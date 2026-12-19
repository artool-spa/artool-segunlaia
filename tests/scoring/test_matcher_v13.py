"""`alias-v13`: `alias-v12` + la marca escrita como dominio.

«Falabella.com», «Paris.cl» o «lider.cl» escritos en la prosa nombran a la
marca, y `alias-v12` no los contaba, porque `_URL` enmascara todo dominio
desnudo. `alias-v13` no toca el enmascarado: suma, sobre lo enmascarado, el
dominio que es exactamente el de una marca. El enlace, la URL con esquema o
ruta, `www.`, el correo, el subdominio, el chip de cita y las fuentes siguen
sin contar, que es lo que el enmascarado original protegía
(`sitiospublicos.bancochile.cl` dentro de una cita).

Los textos con prefijo de `response_id` son extractos de respuestas reales de
`beta-v1-20261119`; cada caso que cuenta lleva su control en `alias-v12`.
"""
from __future__ import annotations

import dataclasses

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring import menciones as MEN


@pytest.fixture(scope="module")
def marcas():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def v12(marcas):
    return MEN.MatcherAlias(marcas, "alias-v12")


@pytest.fixture(scope="module")
def v13(marcas):
    return MEN.MatcherAlias(marcas, "alias-v13")


def filas(m, texto, categoria="ecommerce", plataforma="claude"):
    return {x.brand_id: x for x in m.menciones(
        "r", "run", texto, plataforma=plataforma, sources=[],
        categoria_id=categoria, raw_item=None)}


def firmes(m, texto, **kw):
    return {b for b, x in filas(m, texto, **kw).items()
            if not (x.dudosa_por or x.dudosa_tipo)}


# -- rótulo -------------------------------------------------------------------

def test_alias_v13_es_v12_mas_dominio_en_prosa():
    v12, v13 = MEN.CONFIGS["alias-v12"], MEN.CONFIGS["alias-v13"]
    assert dataclasses.replace(v13, dominio_en_prosa=False) == v12
    assert v13.dominio_en_prosa and not v12.dominio_en_prosa


def test_solo_v13_activa_la_perilla():
    assert [v for v, c in MEN.CONFIGS.items() if c.dominio_en_prosa] == [
        "alias-v13"]


def test_dominio_tiene_su_rotulo_experimental():
    c = MEN.ConfigMatcher(dominio_en_prosa=True)
    assert MEN.version_de_config(c) == "exp:dominio"
    assert MEN.config_de_version("exp:dominio") == c


def test_v13_comparte_universo_con_v12(v12, v13):
    assert MEN.rotulo_de_version(v13.matcher_version) == "alias-v13"
    assert v13.universo_version == v12.universo_version


def test_lo_publicado_no_cambia():
    assert MEN.MATCHER_VERSION == "alias-v10"


# -- 1. el dominio en prosa cuenta --------------------------------------------

EN_PROSA = [
    # claude, ecommerce 1.1: los tres en minúscula. «lider.cl» cuenta aunque
    # Líder exija mayúscula (R1): el dominio no es equívoco.
    ("Lo siguieron falabella.com y lider.cl. AliExpress ocupó el cuarto "
     "lugar y paris.cl el quinto.",
     {"falabella": "falabella.com", "lider": "lider.cl", "paris": "paris.cl"}),
    # gemini, ecommerce 1.1.
    ("* **Ripley.cl y Paris.cl (Cencosud):** Dos gigantes del retail.",
     {"ripley": "Ripley.cl", "paris": "Paris.cl"}),
    # perplexity, ecommerce 1.1: con énfasis markdown.
    ("- **Paris.cl** y **Ripley.cl**: plataformas de grandes tiendas.",
     {"paris": "Paris.cl", "ripley": "Ripley.cl"}),
    # google_ai_mode, ecommerce: entre paréntesis escapados.
    ("- El más visitado \\(mercadolibre.cl\\): líder absoluto.",
     {"mercado-libre": "mercadolibre.cl"}),
    # claude, ecommerce: pegado a otra marca con guion.
    ("Falabella.com-Linio fue la más reclamada.",
     {"falabella": "Falabella.com"}),
    # gemini: entre asteriscos simples y entre comillas invertidas.
    ("Su canal de comercio electrónico (*Hites.com*) y su catálogo "
     "(`Lider.cl`).", {"hites": "Hites.com", "lider": "Lider.cl"}),
]


@pytest.mark.parametrize("texto,esperadas", EN_PROSA)
def test_dominio_en_prosa_cuenta(v13, texto, esperadas):
    f = filas(v13, texto)
    for b, mencion in esperadas.items():
        assert b in f, b
        assert not (f[b].dudosa_por or f[b].dudosa_tipo)
        assert f[b].mencion == mencion
        # La invariante de C10: `mencion` es el tramo de `answer_text`.
        ini = f[b].pos_char - 1
        assert texto[ini:ini + len(f[b].mencion)] == f[b].mencion


def test_alias_v12_no_lo_contaba(v12):
    """El control: el mismo texto, sin ninguna marca, en `alias-v12`."""
    texto = EN_PROSA[0][0]
    assert {"falabella", "lider", "paris"}.isdisjoint(filas(v12, texto))


def test_el_dominio_suma_a_las_veces_del_nombre(v12, v13):
    texto = "Falabella lidera, y en falabella.com hay vendedores externos."
    assert filas(v12, texto)["falabella"].veces == 1
    f = filas(v13, texto)["falabella"]
    assert (f.veces, f.mencion, f.pos_char) == (2, "Falabella", 1)


def test_el_dominio_saca_la_duda(v13):
    """Un dominio no es equívoco: una marca que solo era dudosa por su
    nombre queda firme si además aparece su dominio."""
    a = Brand(brand_id="tienda-a", name="Tienda Sol", aliases=["Sol"],
              category_id="ecommerce")
    b = Brand(brand_id="tienda-b", name="Sol", aliases=["SolTienda.cl"],
              category_id="seguros")
    m = MEN.MatcherAlias([a, b], "alias-v13")
    con = filas(m, "Sol vende ropa. Ver soltienda.cl para comprar.",
                categoria="supermercados")
    sin = filas(m, "Sol vende ropa.", categoria="supermercados")
    assert sin["tienda-b"].dudosa_por
    assert con["tienda-b"].dudosa_por is None
    assert con["tienda-b"].veces == 2


def test_el_alias_con_forma_de_dominio_cuenta():
    """Un alias «x.cl» atribuye aunque el catálogo no tenga a la marca."""
    m = MEN.MatcherAlias([Brand(brand_id="zz", name="Zeta Zeta",
                                aliases=["ZetaShop.cl"],
                                category_id="ecommerce")], "alias-v13")
    assert filas(m, "Compré en zetashop.cl ayer.")["zz"].mencion == \
        "zetashop.cl"


# -- 1b. la redacción de ecommerce (prueba-ecommerce-redaccion-20261203) ------

REDACCION = [
    # claude: en negrita, con punto final adentro.
    ("2. **Falabella.com.** Ocupa el segundo lugar.", "falabella",
     "Falabella.com"),
    # gemini: en negrita, con dos puntos adentro.
    ("* **Ripley.cl:** Otra de las grandes.", "ripley", "Ripley.cl"),
    ("* **Hogar y Construcción:** **Sodimac.cl** (Falabella) e **Easy.cl** "
     "(Cencosud).", "easy", "Easy.cl"),
    ("* **Hogar y Construcción:** **Sodimac.cl** (Falabella) e **Easy.cl** "
     "(Cencosud).", "sodimac", "Sodimac.cl"),
    # gemini: entre comillas invertidas, entre paréntesis tras el nombre.
    ("* **Mercado Libre (`mercadolibre.cl`):** Es el líder.",
     "mercado-libre", "Mercado Libre"),
    # perplexity: varios en una negrita.
    ("- **Jumbo.cl, Tottus.cl, SantaIsabel.cl** y **Unimarc.cl**, para "
     "supermercado.", "tottus", "Tottus.cl"),
    # copilot: en minúscula y en negrita, en una lista.
    ("-   **lider.cl** — **9.8M visitas**", "lider", "lider.cl"),
    # google_ai_mode: el texto del enlace es el dominio de la marca.
    ("- [Paris.cl](https://www.paris.cl/): Uno de los líderes.", "paris",
     "Paris.cl"),
    ("Puedes pedir por [Jumbo.cl](https://www.google.com/goto?url=CAES).",
     "jumbo", "Jumbo.cl"),
    # perplexity: el enlace en negrita.
    ("El sitio de compras es **[falabella.com](https://www.falabella.com/)**.",
     "falabella", "falabella.com"),
]


@pytest.mark.parametrize("texto,marca,mencion", REDACCION)
def test_redaccion_de_ecommerce_cuenta(v12, v13, texto, marca, mencion):
    f = filas(v13, texto)
    assert marca in f and not (f[marca].dudosa_por or f[marca].dudosa_tipo)
    assert f[marca].mencion == mencion
    if "." in mencion:
        assert marca not in filas(v12, texto)


def test_el_destino_del_enlace_que_nombra_no_suma():
    """`[Paris.cl](https://paris.cl)`: una sola aparición, la del texto."""
    t = "- [Paris.cl](https://paris.cl): Uno de los líderes."
    assert MEN.dominios_en_prosa(t) == [(3, 11, "paris.cl")]
    # Un destino sin esquema tampoco suma.
    t = "- [Paris.cl](paris.cl): Uno de los líderes."
    assert MEN.dominios_en_prosa(t) == [(3, 11, "paris.cl")]


# -- 2. enlace, URL, ruta, www, correo, subdominio: no cuentan ---------------

NO_CUENTAN = [
    # chatgpt: la cita entre paréntesis.
    "Es un marketplace. ([falabella.com](https://www.falabella.com/x?utm=1))",
    # google_ai_mode: el texto del enlace nombra el dominio.
    "- Plataforma web: [Lider.cl Ayuda](https://www.lider.cl/ayuda).",
    # Un destino sin esquema.
    "Ver [la tienda](falabella.com).",
    # La cita de Gemini, entre paréntesis, también con el texto en negrita.
    "Es un marketplace ([**falabella.com**](https://www.falabella.com/)).",
    # El texto del enlace es una dirección, no solo el dominio.
    "El sitio oficial es [www.falabella.com](https://www.falabella.com/).",
    # Cita entre corchetes sin destino.
    'La marca lo llama "nuestro sitio web [paris.cl]".',
    "Entra a https://falabella.com para comprar.",
    # Entre paréntesis dentro de la ruta de una URL con esquema.
    "Ver https://es.wikipedia.org/wiki/Tienda_(falabella.com) ahora.",
    "Entra a falabella.com/ofertas para comprar.",
    "Entra a falabella.com/ para comprar.",
    # Un segmento de ruta sin esquema.
    "Entra a tiendas.cl/falabella.com para comprar.",
    "El sitio oficial es www.falabella.com y tiene chat.",
    "Escribe a contacto@falabella.com o llama.",
    "Escribe a falabella.com@gmail.com o llama.",
    # El caso que motivó el enmascarado: el subdominio de una cita.
    "Fuente: sitiospublicos.bancochile.cl",
    "Usa reclamos.paris.cl para reclamar.",
    # Otro sufijo: el host no es el de la marca.
    "Compra en falabella.com.pe desde Perú.",
    "Compra en paris.com desde Francia.",
]


@pytest.mark.parametrize("texto", NO_CUENTAN)
def test_enlace_url_ruta_www_correo_y_subdominio_no_cuentan(v13, texto):
    assert {"falabella", "lider", "paris", "banco-chile"}.isdisjoint(
        firmes(v13, texto)), texto


def test_enlace_markdown_no_cuenta_pero_su_vecino_si(v13):
    texto = ("Hay ofertas ([falabella.com](https://www.falabella.com/x)) "
             "y en paris.cl.")
    assert firmes(v13, texto) & {"falabella", "paris"} == {"paris"}


# -- 3. chip de cita y fuentes: no cuentan -----------------------------------

def test_chip_de_cita_de_ai_mode_no_cuenta(v13):
    """google_ai_mode, ficha de Betterfly: el chip «dominio +N [i]»."""
    texto = "Ofrece bienestar. betterfly.com \\+3 [2] [5] [8] [9]"
    assert "betterfly" not in filas(v13, texto, plataforma="google_ai_mode")
    # El control: sin el chip, cuenta.
    assert "betterfly" in filas(v13, "Ofrece bienestar en betterfly.com.",
                                plataforma="google_ai_mode")


@pytest.mark.parametrize("texto", [
    "Los más visitados.\n\nFuentes: falabella.com, paris.cl",
    "Los más visitados (fuente: falabella.com).",
    "Los más visitados.\n\n**Fuentes consultadas:** falabella.com; paris.cl",
    "Los más visitados.\n\n### Referencias\n- falabella.com\n- paris.cl\n",
    "Los más visitados.\n\n**Fuentes:**\n\n1. falabella.com\n2. paris.cl",
    "Los más visitados.\n\nSources\n- falabella.com\n- paris.cl",
])
def test_bloque_de_fuentes_no_cuenta(v13, texto):
    assert {"falabella", "paris"}.isdisjoint(filas(v13, texto)), texto


def test_el_bloque_de_fuentes_termina_en_el_encabezado(v13):
    texto = ("### Fuentes\n- falabella.com\n\n### Recomendación\n"
             "Compra en paris.cl.")
    assert firmes(v13, texto) & {"falabella", "paris"} == {"paris"}


def test_fuente_como_palabra_no_es_rotulo(v13):
    """«Fuente de ingresos:» no abre un bloque de fuentes."""
    texto = "- **Fuente de ingresos:** la venta en falabella.com."
    assert "falabella" in firmes(v13, texto)


def test_las_referencias_de_ai_mode_no_cuentan(v13):
    """El bloque `### References` de AI Mode ya lo enmascara la regla 11."""
    texto = ("Hay varias tiendas.\n\n\n### References\n\n"
             "[0] Ranking — falabella.com y paris.cl lideran.")
    assert {"falabella", "paris"}.isdisjoint(
        filas(v13, texto, plataforma="google_ai_mode"))


# -- 4. un dominio solo cuenta para su marca ---------------------------------

def test_dominio_de_otra_marca_no_se_cruza(v13):
    """falabella.com es de la tienda, no del banco ni de Sodimac;
    bancofalabella.cl es del banco, no de la tienda."""
    f = firmes(v13, "Compra en falabella.com y paga en bancofalabella.cl.",
               categoria="banca")
    assert {"falabella", "banco-falabella"} <= f
    assert "sodimac" not in f
    assert firmes(v13, "Paga en bancofalabella.cl.",
                  categoria="tiendas-departamento") & {
        "falabella", "banco-falabella"} == {"banco-falabella"}
    assert "falabella" not in firmes(v13, "Ver sodimac.cl.")


def test_host_de_dos_marcas_no_atribuye(v13):
    """`bice.cl` es de Banco BICE y de BICE Inversiones en el catálogo."""
    assert {"bice", "bice-inversiones"}.isdisjoint(
        filas(v13, "Más información en bice.cl.", categoria="banca"))


def test_dominio_alias_compartido_no_atribuye():
    a = Brand(brand_id="a", name="Alfa", aliases=["Uno.cl"],
              category_id="ecommerce")
    b = Brand(brand_id="b", name="Beta", aliases=["uno.cl"],
              category_id="ecommerce")
    m = MEN.MatcherAlias([a, b], "alias-v13")
    assert filas(m, "Compra en uno.cl.") == {}


def test_dominio_fuera_del_universo_no_atribuye():
    """El catálogo se recorta al universo cargado: sin la marca, su dominio
    no cuenta para nadie."""
    m = MEN.MatcherAlias([Brand(brand_id="zz", name="Zeta", aliases=[],
                                category_id="ecommerce")], "alias-v13")
    assert filas(m, "Compra en falabella.com.") == {}


# -- 5. la función de detección ----------------------------------------------

def test_dominios_en_prosa_devuelve_el_tramo_y_el_host():
    t = "En Paris.cl y Ripley ([ripley.cl](https://ripley.cl))."
    assert MEN.dominios_en_prosa(t) == [(3, 11, "paris.cl")]


def test_apariciones_incluye_el_dominio(v13):
    t = "Falabella y falabella.com."
    ap = v13.apariciones(t, plataforma="claude", sources=[],
                         categoria_id="ecommerce", raw_item=None)
    assert [t[i:j] for i, j in ap["falabella"]] == ["Falabella",
                                                    "falabella.com"]


# -- 6. medios y nombres compartidos no atribuyen ------------------------------

def test_categorias_medios_son_las_del_catalogo():
    from segunlaia.config import load_alpha_categories
    cats = load_alpha_categories(DATA_DIR / "categories.alpha.yaml")
    assert MEN.CATEGORIAS_MEDIOS_DE_ALIAS_V13 == {
        c.category_id for c in cats if c.tipo_consumo == "medios"}


@pytest.mark.parametrize("texto,medio", [
    # google_ai_mode, ficha de ACHS: el medio citado como fuente.
    ("Según reportó [Cooperativa.cl](https://www.cooperativa.cl/noticias/x), "
     "hubo huelga.", "cooperativa"),
    ("Lo publicó cooperativa.cl en agosto.", "cooperativa"),
    ("- Demanda de AB InBev \\(2023\\): [24horas.cl](https://www.24horas.cl/x)",
     "24-horas"),
    ("Según emol.com, la venta creció.", "emol"),
])
def test_el_medio_citado_no_cuenta(v13, texto, medio):
    assert medio not in filas(v13, texto, categoria="seguros")


def test_el_nombre_del_medio_sigue_contando(v13):
    """La regla solo saca el dominio: «Cooperativa» por nombre cuenta igual."""
    assert "cooperativa" in firmes(v13, "Lo dijo radio Cooperativa ayer.",
                                   categoria="radios")


def test_dominio_con_nombre_compartido_no_atribuye(v13):
    """claude, ficha de Banco Consorcio: `consorcio.cl` está en el catálogo
    como de Consorcio Seguros, pero «Consorcio» es alias de las dos."""
    t = "Revisa el tarifario oficial en consorcio.cl antes de decidir."
    assert {"consorcio-seguros", "banco-consorcio"}.isdisjoint(
        filas(v13, t, categoria="banca"))
    # El dominio propio del banco sí atribuye.
    assert "banco-consorcio" in firmes(
        v13, "Revisa bancoconsorcio.cl antes de decidir.", categoria="banca")


def test_nombre_compartido_sintetico():
    a = Brand(brand_id="a", name="Sol Banco", aliases=["Sol"],
              category_id="banca")
    b = Brand(brand_id="b", name="Sol Seguros", aliases=["Sol", "sol.cl"],
              category_id="seguros")
    c = Brand(brand_id="c", name="Luna", aliases=["luna.cl"],
              category_id="seguros")
    m = MEN.MatcherAlias([a, b, c], "alias-v13")
    f = filas(m, "Ver sol.cl y luna.cl.", categoria="seguros")
    assert "c" in f and "a" not in f and "b" not in f
