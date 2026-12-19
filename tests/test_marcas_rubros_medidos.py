"""Las 66 marcas nuevas en rubros ya medidos (2026-11-21): 65 candidatas de
la selección v421 del equipo y Buses Hualpén (decisión del equipo).

Estos rubros ya tienen medición, así que lo que más importa es que las
marcas existentes no cambien de fila; eso lo fija la medición en beta del
PR. Aquí se fija:

* Cada marca está en su rubro, con su nombre y sin madre; Ingevec, la
  candidata 66, no se duplica: El equipo la dejó solo en inmobiliarias.
* El matcher reconoce cada marca por su nombre en su rubro, y ninguna
  variante choca con otra marca de su categoría.
* Las frases ajenas medidas en `beta-v1-20261119` (textos reales recortados):
  lo que no cuenta y, al lado, el uso legítimo que sigue contando.
* «Tarapacá» suelto no es alias (la región: 312 apariciones fuera del rubro)
  y «Hualpén» suelto, la comuna, no cuenta para Buses Hualpén.
"""
from __future__ import annotations

import collections

import pytest
import yaml

from segunlaia import alpha_job
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias
from tests.marcas_universo_10_rubros import (
    MARCAS_NUEVAS_V421, MARCAS_RUBROS_MEDIDOS_V421)

#: brand_id -> (rubro, nombre)
NUEVAS = {
    # acuicultura
    "mowi-chile": ("acuicultura", "Mowi Chile"),
    "salmones-aysen": ("acuicultura", "Salmones Aysén"),
    "ventisqueros": ("acuicultura", "Ventisqueros"),
    "yadran": ("acuicultura", "Yadrán"),
    "los-fiordos": ("acuicultura", "Los Fiordos"),
    "cooke-aquaculture-chile": ("acuicultura", "Cooke Aquaculture Chile"),
    # aerolineas
    "british-airways": ("aerolineas", "British Airways"),
    "united-airlines": ("aerolineas", "United Airlines"),
    "klm": ("aerolineas", "KLM"),
    "aeromexico": ("aerolineas", "Aeroméxico"),
    "air-canada": ("aerolineas", "Air Canada"),
    # automotriz
    "gwm": ("automotriz", "GWM"),
    "changan": ("automotriz", "Changan"),
    "peugeot": ("automotriz", "Peugeot"),
    "ford": ("automotriz", "Ford"),
    # bebidas-cervezas
    "pepsi": ("bebidas-cervezas", "Pepsi"),
    "bilz-y-pap": ("bebidas-cervezas", "Bilz y Pap"),
    "kem": ("bebidas-cervezas", "Kem"),
    "kross": ("bebidas-cervezas", "Kross"),
    "canada-dry": ("bebidas-cervezas", "Canada Dry"),
    "limon-soda": ("bebidas-cervezas", "Limón Soda"),
    "cachantun": ("bebidas-cervezas", "Cachantún"),
    "vital": ("bebidas-cervezas", "Vital"),
    "7up": ("bebidas-cervezas", "7Up"),
    "baltica": ("bebidas-cervezas", "Báltica"),
    "guayacan": ("bebidas-cervezas", "Guayacán"),
    "stones": ("bebidas-cervezas", "Stones"),
    "szot": ("bebidas-cervezas", "Szot"),
    "benedictino": ("bebidas-cervezas", "Benedictino"),
    "coors": ("bebidas-cervezas", "Coors"),
    "sol": ("bebidas-cervezas", "Sol"),
    "morenita": ("bebidas-cervezas", "Morenita"),
    # casinos-entretencion
    "kidzania": ("casinos-entretencion", "KidZania"),
    "mampato": ("casinos-entretencion", "Mampato"),
    "curunina": ("casinos-entretencion", "Curunina"),
    "aviva-parque-acuatico": ("casinos-entretencion", "Aviva Parque Acuático"),
    "buin-zoo": ("casinos-entretencion", "Buin Zoo"),
    # gestion-inversiones
    "moneda": ("gestion-inversiones", "Moneda"),
    "renta-4": ("gestion-inversiones", "Renta 4"),
    "soyfocus": ("gestion-inversiones", "SoyFocus"),
    "vector-capital": ("gestion-inversiones", "Vector Capital"),
    "tanner": ("gestion-inversiones", "Tanner"),
    # gimnasios
    "pacific-fitness": ("gimnasios", "Pacific Fitness"),
    "energy": ("gimnasios", "Energy"),
    "mindfit": ("gimnasios", "Mindfit"),
    "youtopia": ("gimnasios", "Youtopia"),
    "upgrade": ("gimnasios", "Upgrade"),
    # inmobiliarias
    "siena": ("inmobiliarias", "Siena"),
    "inmobiliaria-actual": ("inmobiliarias", "Inmobiliaria Actual"),
    "leben": ("inmobiliarias", "Leben"),
    "py-inmobiliaria": ("inmobiliarias", "PY Inmobiliaria"),
    "gespania": ("inmobiliarias", "Gespania"),
    "norte-verde": ("inmobiliarias", "Norte Verde"),
    "deisa": ("inmobiliarias", "Deisa"),
    "inmobiliaria-don-julio": ("inmobiliarias", "Inmobiliaria Don Julio"),
    # mineria
    "cmp": ("mineria", "Compañía Minera del Pacífico"),
    # vinos
    "lapostolle": ("vinos", "Lapostolle"),
    "casas-del-bosque": ("vinos", "Casas del Bosque"),
    "viu-manent": ("vinos", "Viu Manent"),
    "casa-silva": ("vinos", "Casa Silva"),
    "vina-tarapaca": ("vinos", "Viña Tarapacá"),
    "matetic": ("vinos", "Matetic"),
    "almaviva": ("vinos", "Almaviva"),
    "vina-vik": ("vinos", "Viña VIK"),
    "veramonte": ("vinos", "Veramonte"),
    # transporte-pasajeros
    "buses-hualpen": ("transporte-pasajeros", "Buses Hualpén"),
}


@pytest.fixture(scope="module")
def categorias():
    return load_alpha_categories(DATA_DIR / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def marcas(categorias):
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml", categorias)


@pytest.fixture(scope="module")
def por_id(marcas):
    return {m.brand_id: m for m in marcas}


@pytest.fixture(scope="module")
def v12(marcas):
    return MatcherAlias(marcas, "alias-v12")


@pytest.fixture(scope="module")
def v11(marcas):
    return MatcherAlias(marcas, "alias-v11")


def ids(matcher, texto, categoria):
    return {m.brand_id for m in matcher.menciones(
        "r", "run", texto, plataforma="chatgpt", sources=[],
        categoria_id=categoria)}


# -- inventario -----------------------------------------------------------------

def test_la_lista_compartida_es_la_de_esta_tabla():
    assert set(NUEVAS) == MARCAS_RUBROS_MEDIDOS_V421
    assert len(NUEVAS) == 66
    assert len(MARCAS_NUEVAS_V421) == 147


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_existe_en_su_rubro_sin_madre(por_id, bid):
    rubro, nombre = NUEVAS[bid]
    m = por_id[bid]
    assert (m.name, m.category_ids, m.marca_madre, m.tipo_entidad) == (
        nombre, (rubro,), None, "empresa")


def test_ingevec_no_se_duplica(marcas):
    """Ingevec estaba seleccionada en construcción y en inmobiliarias. El equipo
    decidió (2026-11-21) que iba solo en inmobiliarias; en la selección de
    diciembre suma construcción: una sola marca en dos rubros, con
    inmobiliarias como principal."""
    ing = [m for m in marcas if m.name == "Ingevec"]
    assert [(m.brand_id, m.category_ids, m.segmento) for m in ing] == [
        ("ingevec", ("inmobiliarias", "construccion"), "B2C")]


def test_generan_sus_preguntas(marcas, categorias):
    from segunlaia import config as cfg
    reactivos = cfg.load_reactivos(DATA_DIR / "reactivos.alpha.yaml")
    esperado = cfg.expected_alpha_counts(marcas, categorias, reactivos,
                                         no_search_capable=True)["per_brand"]
    assert {esperado[b] for b in NUEVAS} == {16}


# -- matcher ------------------------------------------------------------------

def test_ninguna_variante_choca_en_la_misma_categoria(marcas):
    por_cat = collections.defaultdict(lambda: collections.defaultdict(set))
    for m in marcas:
        for c in m.category_ids:
            for v in [m.name, *m.aliases]:
                por_cat[c][v.casefold()].add(m.brand_id)
    choques = [(c, v, sorted(x)) for c, d in por_cat.items()
               for v, x in d.items() if len(x) > 1 and x & set(NUEVAS)]
    assert not choques, choques


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_el_matcher_la_reconoce_por_su_nombre(v12, bid):
    rubro, nombre = NUEVAS[bid]
    assert bid in ids(v12, f"Entre las opciones destaca {nombre}.", rubro)


#: (marca, categoría de la respuesta, texto), recortes de beta. Todas
#: contaban sin la frase (control: alias-v11, que no aplica frases ajenas).
FRASES = [
    ("united-airlines", "clinicas",
     "pertenece al grupo Bupa (British United Provident Association)."),
    ("united-airlines", "isapres",
     "mientras el holding negociaba su venta a United Health Group."),
    ("vital", "clinicas", "ha sido el incumplimiento de la Ley de Urgencia Vital."),
    ("vital", "deportes-calzado", "- The Vital Brand, Thea Life y Vita Fitness."),
    ("vital", "afp", "PlanVital también opera Tu Guía Vital, un sitio."),
    ("vital", "navieras", "- **TABSA:** Vital para la conectividad en Magallanes."),
    ("sol", "afp", "Según Fundación SOL, el directorio estima que no."),
    ("sol", "mineria", "el distrito Vicuña (Josemaría y Filo del Sol)."),
    ("sol", "construccion", "figuran Constructora Costa Sol Ltda. (40%)."),
    ("sol", "centros-comerciales", "- **Plaza Sol de Los Lagos** (Osorno)."),
    ("sol", "transporte-pasajeros", "un bus de Expreso Sol del Norte."),
    ("sol", "telecomunicaciones", "o depreciación del Sol peruano frente al peso."),
    ("sol", "bebidas-cervezas", "- 1987: Fanta Sol (piña) y Fanta Frut."),
    ("moneda", "alimentos", "en el «Segundo Piso» de La Moneda."),
    ("moneda", "tiendas-departamento", "- **Sede central:** Moneda 970, Santiago."),
    ("moneda", "mineria", "6. **Moneda y acceso desde Chile:** si compras"),
    ("moneda", "acuicultura", "* **Moneda de operación:** Aunque la mayoría"),
    ("moneda", "seguros", "#### 2. Deducible y Moneda * La gran mayoría"),
    ("moneda", "alimentos", "4. **Moneda.** Bimbo cotiza en pesos mexicanos."),
    ("inmobiliaria-actual", "isapres", "#### 3. Gerente General Actual * **Aldo"),
    ("inmobiliaria-actual", "acuicultura", "### Situación Actual A raíz de estas"),
    ("inmobiliaria-actual", "clinicas", "- **Actual:** RedSalud, conglomerado"),
    ("pacific-fitness", "acuicultura", "contra la filial Multiexport Pacific Farms."),
    ("pacific-fitness", "forestal-celulosa", "* **Louisiana-Pacific Chile (LP Chile):**"),
    ("pacific-fitness", "banca", "pasó a llamarse Banco Security Pacific."),
    # «Pacific Hydro» en generación ya no es frase ajena sino una marca: la
    # cubre la regla 8 (tests/test_rubros_electricos.py).
    ("pacific-fitness", "aerolineas", "Wizz Air, Volaris y Cebu Pacific."),
    ("energy", "generacion-electrica", "Acciona Energía y Atlas Renewable Energy."),
    ("energy", "gas", "Gasnet, HN, Glen Energy, Sumagas y Enex."),
    ("energy", "mineria", "mayores precios en Energy Storage (+68%)."),
    ("energy", "estaciones-servicio", "- **Sin Bandera**, **HN**, **JLC**, **Sesa**, **Energy**"),
    ("ford", "farmacias", "marcas de alta gama (Dior, Chanel, Tom Ford)."),
    ("bilz-y-pap", "isapres",
     "prestaciones preventivas (como exámenes de PAP y mamografías)."),
]


@pytest.mark.parametrize("bid,cat,texto", FRASES)
def test_frase_ajena_no_cuenta(v11, v12, bid, cat, texto):
    assert bid in ids(v11, texto, cat), "control: sin frases contaba"
    assert bid not in ids(v12, texto, cat)


LEGITIMOS = [
    ("united-airlines", "aerolineas", "como American Airlines, United o Copa."),
    ("vital", "bebidas-cervezas", "- **Aguas:** Cachantún, Vital, Benedictino y Porvenir."),
    ("sol", "bebidas-cervezas", "- Marcas con licencia: Heineken, Sol y Coors."),
    ("moneda", "gestion-inversiones", "destacaron **Moneda**, **Compass Group** y BTG."),
    ("moneda", "gestion-inversiones", "Santander, Scotia, Itaú, Renta 4, Moneda y Tanner."),
    ("moneda", "telecomunicaciones", "BlackRock, Moneda Asset Management y Amundi."),
    ("inmobiliaria-actual", "inmobiliarias", "optaría por **Activa, Actual o Gespania**."),
    ("pacific-fitness", "gimnasios", "No encontré reclamos contra Pacific, Smart Fit ni Sportlife."),
    ("energy", "gimnasios", "Tras la quiebra de Energy y la decadencia de Pacific."),
    ("ford", "automotriz", "Toyota, Ford, General Motors y Volkswagen."),
    ("bilz-y-pap", "bebidas-cervezas", "Coca-Cola, Pepsi, Fanta, Sprite, Bilz, Pap y Kem."),
]


@pytest.mark.parametrize("bid,cat,texto", LEGITIMOS)
def test_uso_legitimo_sigue_contando(v12, bid, cat, texto):
    assert bid in ids(v12, texto, cat)


def test_tarapaca_suelto_no_es_alias(por_id, v12):
    assert "Tarapacá" not in por_id["vina-tarapaca"].aliases
    assert "vina-tarapaca" not in ids(
        v12, "Opera en las regiones de Arica, Tarapacá y Antofagasta.", "vinos")
    assert "vina-tarapaca" in ids(v12, "Viña Tarapacá y Santa Rita.", "vinos")


@pytest.mark.parametrize("texto,cuenta", [
    ("La planta queda en la comuna de Hualpén, en el Biobío.", False),
    ("Hualpén y Talcahuano concentran la industria.", False),
    # beta, gemini, clínicas: la familia dueña de la empresa de buses
    ("inversionistas locales como la familia Álvarez —Buses Hualpén—.", True),
])
def test_buses_hualpen_no_captura_la_comuna(v12, texto, cuenta):
    assert ("buses-hualpen" in ids(v12, texto, "transporte-pasajeros")) is cuenta


# -- logos y captura -----------------------------------------------------------

def test_cada_marca_nueva_tiene_su_monograma():
    logos = yaml.safe_load((DATA_DIR / "brand_logos.yaml").read_text(
        encoding="utf-8"))["logos"]
    por_id = {x["brand_id"]: x for x in logos}
    faltan = sorted(MARCAS_NUEVAS_V421 - set(por_id))
    assert not faltan, faltan
    # Desde 2026-12-03 casi todas tienen logo (assets/logos). Lo que sigue
    # valiendo: o el archivo existe, o la marca queda sin logo y con monograma.
    for b in NUEVAS:
        archivo, conf = por_id[b]["archivo"], por_id[b]["confianza"]
        if archivo is None:
            assert conf == "ninguna", b
        else:
            assert conf in ("alta", "media"), b
            assert (DATA_DIR.parent / archivo).is_file(), b


def test_la_lista_completa_sirve_como_marcas_incluidas(marcas):
    lista = ",".join(sorted(MARCAS_NUEVAS_V421))
    assert alpha_job.marcas_incluidas_de(
        {"MARCAS_INCLUIDAS": lista}, marcas) == MARCAS_NUEVAS_V421


# -- marcas en dos rubros ----------------------------------------------------

def test_san_pedro_tarapaca_es_de_vina_tarapaca(v12):
    """«San Pedro Tarapacá» es alias de Viña Tarapacá. Por la regla 8,
    el «San Pedro» que queda dentro ya no cuenta para Viña San Pedro, pero
    «San Pedro» suelto sí."""
    f = ids(v12, "Concha y Toro, San Pedro Tarapacá y Santa Rita.", "vinos")
    assert "vina-tarapaca" in f and "vina-san-pedro" not in f
    f = ids(v12, "VSPT agrupa San Pedro, Tarapacá y Santa Helena.", "vinos")
    assert "vina-san-pedro" in f and "vina-tarapaca" not in f
