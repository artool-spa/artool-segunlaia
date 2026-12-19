"""Las 81 marcas que la selección del equipo sumó en los 10 rubros nuevos
(2026-11-20; las 9 últimas, de la versión 421, el 2026-11-21).

Qué se fija:

* Cada marca está en su rubro, con su nombre, es preguntable y no cuelga de
  ninguna madre (las madres posibles quedaron como pregunta para el equipo).
* Las decisiones del equipo: MSD y Merck son marcas distintas y el
  «Merck» suelto es de Merck; NTT DATA está en tecnología y no en
  consultoras.
* Ninguna variante choca con otra marca de su categoría, y el matcher
  reconoce cada marca por su nombre en su rubro.
* Los alias que se descartaron por falsos positivos medidos en
  `beta-v1-20261119` siguen fuera: «JAC» (la Junta de Aeronáutica Civil, 786
  apariciones fuera del rubro) e «ISA» (el virus ISA del salmón, 84).
* Los nombres que contienen el de otra marca del universo no se la
  acreditan a esa otra (regla 8): «Amazon Web Services», «CMS Carey &
  Allende», «Aguas Manquehue», «Buses Bío-Bío», «Sociedad Nacional de
  Agricultura».
* Cada marca tiene su entrada de logo (monograma) y la lista de ids sirve
  como `MARCAS_INCLUIDAS` del job de captura.
"""
from __future__ import annotations

import collections

import pytest
import yaml

from segunlaia import alpha_job
from segunlaia.config import DATA_DIR, load_alpha_brands, load_alpha_categories
from segunlaia.scoring.menciones import MatcherAlias
from tests.marcas_universo_10_rubros import MARCAS_UNIVERSO_10_RUBROS

#: brand_id -> (rubro, nombre)
NUEVAS = {
    # inmobiliarias (solo inmobiliarias, ya no construcción)
    "ingevec": ("inmobiliarias", "Ingevec"),
    # consultoras-auditoras
    "bdo": ("consultoras-auditoras", "BDO"),
    "rsm-chile": ("consultoras-auditoras", "RSM Chile"),
    "bcg": ("consultoras-auditoras", "Boston Consulting Group"),
    "mckinsey": ("consultoras-auditoras", "McKinsey & Company"),
    "matrix-consulting": ("consultoras-auditoras", "Matrix Consulting"),
    # energia-electrica, separada en tres rubros
    "isa-interchile": ("transmision-electrica", "ISA Interchile"),
    "statkraft": ("generacion-electrica", "Statkraft"),
    "eepa": ("distribucion-electrica", "Empresa Eléctrica Puente Alto"),
    # estudios-abogados
    "ppu": ("estudios-abogados", "Philippi Prietocarrizosa Ferrero DU & Uría"),
    "ferradanehme": ("estudios-abogados", "FerradaNehme"),
    "guerrero-olivos": ("estudios-abogados", "Guerrero Olivos"),
    "bofill-mir": ("estudios-abogados", "Bofill Mir Abogados"),
    "dla-piper-chile": ("estudios-abogados", "DLA Piper Chile"),
    "gutierrez-waugh-jimeno-asenjo": ("estudios-abogados",
                                      "Gutiérrez, Waugh, Jimeno & Asenjo"),
    "garrigues-chile": ("estudios-abogados", "Garrigues Chile"),
    "pellegrini-rencoret": ("estudios-abogados", "Pellegrini & Rencoret"),
    "cms-carey-allende": ("estudios-abogados", "CMS Carey & Allende"),
    "baker-mckenzie-chile": ("estudios-abogados", "Baker McKenzie Chile"),
    "ortuzar-vergara-boetsch": ("estudios-abogados", "Ortúzar, Vergara & Boetsch"),
    # farmaceuticas
    "laboratorios-andromaco": ("farmaceuticas", "Laboratorios Andrómaco"),
    "roche": ("farmaceuticas", "Roche"),
    "laboratorio-bago": ("farmaceuticas", "Laboratorio Bagó"),
    "bayer": ("farmaceuticas", "Bayer"),
    "gsk": ("farmaceuticas", "GSK"),
    "novartis": ("farmaceuticas", "Novartis"),
    "sanofi": ("farmaceuticas", "Sanofi"),
    "astrazeneca": ("farmaceuticas", "AstraZeneca"),
    "laboratorio-pasteur": ("farmaceuticas", "Laboratorio Pasteur"),
    "eurofarma": ("farmaceuticas", "Eurofarma"),
    "grunenthal": ("farmaceuticas", "Grünenthal"),
    "novo-nordisk": ("farmaceuticas", "Novo Nordisk"),
    "msd": ("farmaceuticas", "MSD"),
    "merck": ("farmaceuticas", "Merck"),
    "laboratorio-biosano": ("farmaceuticas", "Laboratorio Biosano"),
    "megalabs": ("farmaceuticas", "Megalabs"),
    "mintlab": ("farmaceuticas", "Mintlab"),
    # gremios-asociaciones
    "cnc": ("gremios-asociaciones",
            "Cámara Nacional de Comercio, Servicios y Turismo"),
    "sna": ("gremios-asociaciones", "Sociedad Nacional de Agricultura"),
    "ccs": ("gremios-asociaciones", "Cámara de Comercio de Santiago"),
    "salmonchile": ("gremios-asociaciones", "SalmonChile"),
    "conapyme": ("gremios-asociaciones", "CONAPYME"),
    "multigremial-nacional": ("gremios-asociaciones",
                              "Multigremial Nacional de Emprendedores"),
    "asech": ("gremios-asociaciones", "Asociación de Emprendedores de Chile"),
    "consejo-minero": ("gremios-asociaciones", "Consejo Minero"),
    "generadoras-de-chile": ("gremios-asociaciones", "Generadoras de Chile"),
    "asimet": ("gremios-asociaciones", "ASIMET"),
    "amcham-chile": ("gremios-asociaciones", "AmCham Chile"),
    "fedetur": ("gremios-asociaciones", "FEDETUR"),
    "asociacion-de-afp": ("gremios-asociaciones", "Asociación de AFP"),
    "sonapesca": ("gremios-asociaciones", "SONAPESCA"),
    "fedefruta": ("gremios-asociaciones", "FEDEFRUTA"),
    "vinos-de-chile": ("gremios-asociaciones", "Vinos de Chile"),
    # sanitarias
    "aguas-antofagasta": ("sanitarias", "Aguas Antofagasta"),
    "aguas-del-valle": ("sanitarias", "Aguas del Valle"),
    "suralis": ("sanitarias", "Suralis"),
    "aguas-cordillera": ("sanitarias", "Aguas Cordillera"),
    "smapa": ("sanitarias", "SMAPA"),
    "aguas-manquehue": ("sanitarias", "Aguas Manquehue"),
    # tecnologia-software
    "google": ("tecnologia-software", "Google"),
    "aws": ("tecnologia-software", "Amazon Web Services"),
    "microsoft": ("tecnologia-software", "Microsoft"),
    "oracle": ("tecnologia-software", "Oracle"),
    "ibm": ("tecnologia-software", "IBM"),
    "sap": ("tecnologia-software", "SAP"),
    "acid-labs": ("tecnologia-software", "Acid Labs"),
    "adexus": ("tecnologia-software", "Adexus"),
    "kibernum": ("tecnologia-software", "Kibernum"),
    "cisco": ("tecnologia-software", "Cisco"),
    "ntt-data": ("tecnologia-software", "NTT DATA"),
    # transporte-pasajeros
    "cruz-del-sur": ("transporte-pasajeros", "Cruz del Sur"),
    "eme-bus": ("transporte-pasajeros", "EME Bus"),
    "etm": ("transporte-pasajeros", "ETM"),
    "buses-jac": ("transporte-pasajeros", "Buses JAC"),
    "subus-chile": ("transporte-pasajeros", "Subus Chile"),
    "buses-bio-bio": ("transporte-pasajeros", "Buses Bío-Bío"),
    "pluss-chile": ("transporte-pasajeros", "Pluss Chile"),
    "redbus-urbano": ("transporte-pasajeros", "Redbus Urbano"),
    "buses-vule": ("transporte-pasajeros", "Buses Vule"),
    "metbus": ("transporte-pasajeros", "Metbus"),
    "jet-sur": ("transporte-pasajeros", "Jet Sur"),
}

#: Marcas por rubro después del cambio: las de antes (incluidas Buscalibre y
#: CENIA, que no estaban en la selección y siguen) más las nuevas, y en
#: transporte también Buses Hualpén (`tests/test_marcas_rubros_medidos.py`).
#: Las 11 de «Energía eléctrica» se repartieron el 2026-12-03 en tres rubros,
#: con 15 marcas nuevas; Enel está en distribución y generación, y CGE en
#: distribución y transmisión: 5 + 9 de distribución, 5 + 4 de generación y
#: 3 + 2 de transmisión (las 3 contando a CGE).
#: Construcción 8 (+ Sigdo Koppers, Sacyr Chile e Ingevec), consultoras 14
#: (+ Baker Tilly Chile y NTT DATA) y sanitarias 14 (+ Aguas del Altiplano,
#: Aguas Magallanes y Nueva Atacama) con las marcas de diciembre.
#: Comercio electrónico 12: las 6 de antes más Falabella, Paris y Ripley
#: (tiendas por departamento), Líder y Tottus (supermercados) y Sodimac
#: (mejoramiento del hogar), cada una con su rubro
#: de siempre como principal (2026-12-03).
POR_RUBRO = {
    "construccion": 8, "consultoras-auditoras": 14, "ecommerce": 12,
    "distribucion-electrica": 14, "generacion-electrica": 9,
    "transmision-electrica": 5, "estudios-abogados": 17, "farmaceuticas": 22,
    "gremios-asociaciones": 24, "sanitarias": 14, "tecnologia-software": 22,
    "transporte-pasajeros": 19,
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


def ids(matcher, texto, categoria):
    return {m.brand_id for m in matcher.menciones(
        "r", "run", texto, plataforma="chatgpt", sources=[],
        categoria_id=categoria)}


# -- inventario -----------------------------------------------------------------

def test_la_lista_compartida_es_la_de_esta_tabla():
    assert set(NUEVAS) == MARCAS_UNIVERSO_10_RUBROS
    assert len(NUEVAS) == 81


#: Rubros que la selección de diciembre suma a marcas de esta tabla;
#: el de la tabla sigue siendo el principal.
RUBRO_AGREGADO = {"ingevec": "construccion", "ntt-data": "consultoras-auditoras"}


@pytest.mark.parametrize("bid", sorted(NUEVAS))
def test_existe_en_su_rubro_sin_madre(por_id, bid):
    rubro, nombre = NUEVAS[bid]
    m = por_id[bid]
    assert m.name == nombre
    assert m.category_ids == ((rubro, RUBRO_AGREGADO[bid]) if bid in RUBRO_AGREGADO
                              else (rubro,))
    assert m.marca_madre is None
    esperado = ("sin_fines_de_lucro" if rubro == "gremios-asociaciones"
                else "entidad_publica" if bid == "smapa" else "empresa")
    assert m.tipo_entidad == esperado


def test_cuantas_marcas_tiene_cada_rubro(marcas):
    cuenta = collections.Counter(c for m in marcas for c in m.category_ids)
    assert {r: cuenta[r] for r in POR_RUBRO} == POR_RUBRO


def test_las_nuevas_generan_sus_preguntas(marcas, categorias):
    """Preguntables: 16 tareas con brazo de control, 15 en gremios (que
    omiten 4.1 base), como las marcas que ya estaban en su rubro."""
    from segunlaia import config as cfg
    reactivos = cfg.load_reactivos(DATA_DIR / "reactivos.alpha.yaml")
    esperado = cfg.expected_alpha_counts(marcas, categorias, reactivos,
                                         no_search_capable=True)["per_brand"]
    por_n = collections.Counter(esperado[b] for b in NUEVAS)
    assert por_n == {16: 65, 15: 16}
    assert esperado["sofofa"] == 15 and esperado["sonda"] == 16


# -- decisiones del equipo --------------------------------------------------

def test_msd_y_merck_son_marcas_distintas(por_id):
    msd, merck = por_id["msd"], por_id["merck"]
    assert "Merck Sharp & Dohme" in msd.aliases
    assert "Merck S.A., Chile" in merck.aliases
    assert not [a for a in msd.aliases if a.casefold() == "merck"]


@pytest.mark.parametrize("texto,esta,no_esta", [
    ("MSD (Merck Sharp & Dohme) es fuerte en vacunas.", "msd", "merck"),
    ("Merck Sharp & Dohme y Bayer.", "msd", "merck"),
    ("Merck S.A., Chile, con divisiones Healthcare y Life Science.",
     "merck", "msd"),
    ("Pfizer, Roche, Novartis y Merck.", "merck", "msd"),
])
def test_el_merck_suelto_es_de_merck(v12, texto, esta, no_esta):
    f = ids(v12, texto, "farmaceuticas")
    assert esta in f and no_esta not in f


def test_ntt_data_esta_en_tecnologia_y_en_consultoras(por_id):
    """Estaba solo en tecnología; la selección de diciembre la suma a
    consultoras. Tecnología sigue siendo la principal."""
    assert por_id["ntt-data"].category_ids == ("tecnologia-software",
                                               "consultoras-auditoras")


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


@pytest.mark.parametrize("texto,categoria,bid", [
    # beta, aerolíneas: la Junta de Aeronáutica Civil
    ("Puede reclamar ante la JAC (Junta de Aeronáutica Civil).",
     "aerolineas", "buses-jac"),
    ("Cóndor, JAC y Cruz del Sur resuelven más reclamos.",
     "transporte-pasajeros", "buses-jac"),
    # beta, acuicultura: el virus ISA del salmón
    ("La crisis del virus ISA golpeó a la industria.", "acuicultura",
     "isa-interchile"),
    ("ISA es una enfermedad viral del salmón.", "transmision-electrica",
     "isa-interchile"),
])
def test_alias_descartado_no_cuenta(v12, texto, categoria, bid):
    """«JAC» e «ISA» no son alias: el costo aceptado es que la sigla suelta
    tampoco cuenta en el rubro propio. «Buses JAC» e «ISA Interchile»
    sí."""
    assert bid not in ids(v12, texto, categoria)


def test_los_nombres_completos_si_cuentan(v12):
    assert "buses-jac" in ids(v12, "Turbus y Buses JAC.", "transporte-pasajeros")
    assert "isa-interchile" in ids(v12, "Transelec e ISA Interchile.",
                                   "transmision-electrica")


@pytest.mark.parametrize("texto,categoria,nueva,existente", [
    ("Amazon Web Services lidera la nube.", "tecnologia-software", "aws",
     "amazon-chile"),
    ("Destacan CMS Carey & Allende y Guerrero Olivos.", "estudios-abogados",
     "cms-carey-allende", "carey"),
    ("Aguas Cordillera y Aguas Manquehue abastecen Vitacura.", "sanitarias",
     "aguas-manquehue", "manquehue"),
    ("Buses Bío-Bío opera en el sur.", "transporte-pasajeros",
     "buses-bio-bio", "biobiochile"),
    ("La Sociedad Nacional de Agricultura pidió medidas.",
     "gremios-asociaciones", "sna", "radio-agricultura"),
])
def test_el_nombre_largo_no_acredita_a_la_marca_corta(v12, texto, categoria,
                                                      nueva, existente):
    f = ids(v12, texto, categoria)
    assert nueva in f and existente not in f


# -- logos y captura -----------------------------------------------------------

def test_cada_marca_nueva_tiene_su_monograma():
    logos = yaml.safe_load((DATA_DIR / "brand_logos.yaml").read_text(
        encoding="utf-8"))["logos"]
    por_id = {x["brand_id"]: x for x in logos}
    faltan = sorted(set(NUEVAS) - set(por_id))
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


def test_la_lista_sirve_como_marcas_incluidas(marcas):
    lista = ",".join(sorted(MARCAS_UNIVERSO_10_RUBROS))
    assert alpha_job.marcas_incluidas_de(
        {"MARCAS_INCLUIDAS": lista}, marcas) == MARCAS_UNIVERSO_10_RUBROS


# -- selección v421 (2026-11-21) ------------------------------------------------

@pytest.mark.parametrize("texto,categoria,cuenta", [
    # beta, claude, vinos: el gremio citado como fuente
    ("Bloomberg cita 20,5% y Vinos de Chile informa 5,3% en volumen.",
     "vinos", True),
    ("**Vinos de Chile A.G.** — Asociación del sector vitivinícola.",
     "gremios-asociaciones", True),
    # La frase común, con «vinos» en minúscula, no cuenta (frase ajena de
    # alias-v12). R1 sola no alcanza: «Chile» va con mayúscula.
    ("Los mejores vinos de Chile vienen del valle de Colchagua.", "vinos",
     False),
    ("Exporta vinos de Chile a Asia.", "gremios-asociaciones", False),
])
def test_vinos_de_chile_solo_con_mayuscula(v12, texto, categoria, cuenta):
    assert ("vinos-de-chile" in ids(v12, texto, categoria)) is cuenta


def test_eepa_por_sigla_y_por_nombre(v12):
    # beta, energía: la sigla es la forma más común (52 de 60 apariciones)
    assert "eepa" in ids(v12, "Según la fuente, EEPA es la segunda.",
                         "distribucion-electrica")
    assert "eepa" in ids(v12, "Empresa Eléctrica Puente Alto lidera.",
                         "distribucion-electrica")


# -- marcas en dos rubros ----------------------------------------------------

def test_alias_decididos(por_id):
    """«Everis» sigue como alias de NTT DATA y «Essal» de Suralis; «Merck &
    Co» es de MSD; SMAPA queda sin madre y como entidad pública."""
    assert "Everis" in por_id["ntt-data"].aliases
    assert "Essal" in por_id["suralis"].aliases
    assert {"Merck & Co", "Merck and Co"} <= set(por_id["msd"].aliases)
    smapa = por_id["smapa"]
    assert (smapa.marca_madre, smapa.tipo_entidad) == (None, "entidad_publica")


@pytest.mark.parametrize("texto,esta,no_esta", [
    ("Merck & Co. (MSD en Chile) lidera en vacunas.", "msd", "merck"),
    ("Merck & Co, Inc. y Pfizer.", "msd", "merck"),
    ("Merck and Co. compró a Acceleron.", "msd", "merck"),
])
def test_merck_and_co_es_msd(v12, texto, esta, no_esta):
    f = ids(v12, texto, "farmaceuticas")
    assert esta in f and no_esta not in f


#: Los productos de Google no cuentan como Google. Recortes de beta.
GOOGLE_PRODUCTOS = [
    ("supermercados", "- Las reseñas de Google Maps de los últimos meses."),
    ("seguros", "App Bci Seguros (disponible en Google Play Store y App Store)."),
    ("agencias-marketing", "**Performance**: Google Ads, Meta Ads, LinkedIn Ads."),
    ("banca", "compatibilidad con billeteras digitales (Apple Pay, Google Pay)."),
    ("seguros", "- **Redes sociales, Google Reviews y sitios como Reclamos.cl**."),
    ("aerolineas", "Conviene cotizar en tiempo real en Google Flights."),
    ("agencias-marketing", "Debe trabajar con Google Tag Manager y dashboards."),
    ("agencias-marketing", "**Certificaciones vigentes**: Google Partner y Meta Blueprint."),
    ("agencias-marketing", "Partner certificado de Google con un enfoque analítico."),
    ("agencias-marketing", "Garantías de «primer lugar en Google» en pocas semanas."),
    ("inmobiliarias",
     "Busca el nombre de la inmobiliaria matriz en Google junto a «SERNAC»."),
    ("clinicas", "Una reseña de Google acusa a la clínica de mantener hospitalizada."),
    ("clinicas", "En Google, un usuario dijo que «lo caro que cobran no lo vale»."),
    ("centros-comerciales", "**4,4/5 en Google** según la recopilación consultada."),
    ("agencias-marketing", "pauta en Google/Meta, posicionamiento orgánico (SEO)."),
    ("medios-pago", "Apple Pay y Google Wallet (Billetera de Google)."),
]


@pytest.mark.parametrize("cat,texto", GOOGLE_PRODUCTOS)
def test_los_productos_de_google_no_cuentan(v12, cat, texto):
    assert "google" not in ids(v12, texto, cat)


@pytest.mark.parametrize("cat,texto", [
    # beta: la empresa sigue contando
    ("tecnologia-software",
     "Microsoft, Google Cloud, AWS y Oracle son actores en la nube."),
    ("ecommerce",
     "con confianza sobre el promedio, junto a Samsung, Dr Simi y Google."),
    ("tecnologia-software", "Google y Microsoft tienen regiones de nube en Chile."),
])
def test_la_empresa_google_sigue_contando(v12, cat, texto):
    assert "google" in ids(v12, texto, cat)
