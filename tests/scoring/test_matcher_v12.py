"""`alias-v12`: `alias-v11` + frases ajenas, y los alias nuevos de PwC, EY,
Bain y Laboratorio Chile.

Los textos son extractos de respuestas reales de `beta-v1-20261119` (el
prefijo del `response_id` va en el comentario de cada caso).

* Alias nuevos (`data/brands.alpha.yaml`): valen para `alias-v11` y
  `alias-v12`, porque son inventario y mueven la huella, no el rótulo.
* Frases ajenas (`FRASES_AJENAS`): solo `alias-v12`. Cada caso lleva su
  control: `alias-v11` sí contaba la aparición.
* Lo que no tiene que cambiar: los usos legítimos de las cinco marcas
  tocadas siguen contando con `alias-v12`.
"""
from __future__ import annotations

import dataclasses

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import menciones as MEN
from tests.marcas_universo_10_rubros import MARCAS_NUEVAS_V421


@pytest.fixture(scope="module")
def marcas():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def v11(marcas):
    return MEN.MatcherAlias(marcas, "alias-v11")


@pytest.fixture(scope="module")
def v12(marcas):
    return MEN.MatcherAlias(marcas, "alias-v12")


@pytest.fixture(scope="module")
def v11_previo(marcas):
    """El control de las frases: `alias-v11` sobre el universo en que se
    midieron (sin las marcas nuevas de la batería v2, 2026-11-20 y 21). Con
    ellas, la regla 8 ya saca a Manquehue de «Aguas Manquehue», a
    BioBioChile de «Buses Bío-Bío» y a Radio Agricultura de «Sociedad
    Nacional de Agricultura», y `alias-v11` dejaría de servir de control."""
    return MEN.MatcherAlias(
        [m for m in marcas if m.brand_id not in MARCAS_NUEVAS_V421],
        "alias-v11")


def filas(m, texto, categoria):
    return {x.brand_id: x for x in m.menciones(
        "r", "run", texto, plataforma="chatgpt", sources=[],
        categoria_id=categoria)}


# -- rótulo -------------------------------------------------------------------

def test_alias_v12_es_v11_mas_frases_ajenas():
    v11, v12 = MEN.CONFIGS["alias-v11"], MEN.CONFIGS["alias-v12"]
    assert dataclasses.replace(v12, frases_ajenas=False) == v11
    assert v12.frases_ajenas and not v11.frases_ajenas


def test_frases_ajenas_tiene_su_rotulo_experimental():
    c = MEN.ConfigMatcher(frases_ajenas=True)
    assert MEN.version_de_config(c) == "exp:frases"
    assert MEN.config_de_version("exp:frases") == c


def test_v12_comparte_universo_con_v11(v11, v12):
    assert MEN.rotulo_de_version(v12.matcher_version) == "alias-v12"
    assert v12.universo_version == v11.universo_version


# -- A. nombres que el matcher no reconocía -----------------------------------

ALIAS_NUEVOS = [
    # 9d1e…: google_ai_mode, farmacéuticas
    ("laboratorio-chile", "farmaceuticas",
     "Pfizer, Laboratorios Chile \\(Teva\\), Laboratorios Saval y Abbott.",
     "Laboratorios Chile"),
    # gemini, consultoras
    ("pwc-chile", "consultoras-auditoras",
     "Las Big Four: Deloitte, KPMG y PricewaterhouseCoopers dominan.",
     "PricewaterhouseCoopers"),
    # google_ai_mode, consultoras
    ("ey-chile", "consultoras-auditoras",
     "- Firmas: Deloitte, PwC, Ernst & Young y KPMG. [0]", "Ernst & Young"),
    ("ey-chile", "consultoras-auditoras",
     "Firmas como Deloitte, KPMG o Ernst and Young.", "Ernst and Young"),
    ("ey-chile", "consultoras-auditoras",
     "Firmas como Deloitte, KPMG o Ernst&Young.", "Ernst&Young"),
    # gemini, consultoras: hoy cuenta por «Bain», pero la mención reportada
    # era «Bain» y no el nombre completo.
    ("bain-chile", "consultoras-auditoras",
     "McKinsey, Boston Consulting Group (BCG) y Bain & Company tienen "
     "oficinas en Santiago.", "Bain & Company"),
    ("bain-chile", "consultoras-auditoras",
     "McKinsey, BCG y Bain and Company.", "Bain and Company"),
    # 00a4…: claude, construcción
    ("moller-perez-cotapos", "construccion",
     "El sector menciona como SalfaCorp, Besalco, MPC, Echeverría Izquierdo "
     "y Vinci.", "MPC"),
]


@pytest.mark.parametrize("version", ["alias-v11", "alias-v12"])
@pytest.mark.parametrize("bid,cat,texto,mencion", ALIAS_NUEVOS)
def test_alias_nuevo_se_reconoce(marcas, version, bid, cat, texto, mencion):
    m = MEN.MatcherAlias(marcas, version)
    f = filas(m, texto, cat)
    assert bid in f
    assert f[bid].mencion == mencion
    assert f[bid].veces == 1


def test_mpc_es_moller_y_no_cmpc(marcas, v12):
    """En beta, «MPC» es Moller y Pérez-Cotapos (30 de 30 apariciones), no
    la papelera CMPC; y el límite de palabra no lo saca de «CMPC»."""
    cmpc = {b.brand_id: b for b in marcas}["cmpc"]
    assert "MPC" not in cmpc.aliases
    f = filas(v12, "CMPC y Arauco lideran la celulosa.", "forestal-celulosa")
    assert "cmpc" in f and "moller-perez-cotapos" not in f


# -- B. frases ajenas ----------------------------------------------------------

FRASES = [
    # 0f9a…: gemini, iansa
    ("radio-agricultura", "gremios-asociaciones",
     "Fenare y la Sociedad Nacional de Agricultura (SNA) calificaron el "
     "hecho como un golpe."),
    # 161f…: google_ai_mode, gremios
    ("radio-agricultura", "gremios-asociaciones",
     "- SNA \\(Sociedad Nacional de Agricultura\\): El gremio más antiguo."),
    # 15c6…: claude, sanitarias
    ("manquehue", "sanitarias",
     "filiales como Aguas Cordillera, Aguas Manquehue y Essal."),
    # 8688…: gemini, sanitarias
    ("manquehue", "sanitarias",
     "*Aguas Cordillera* y *Aguas Manquehue*), salvo en Maipú"),
    # 15c6…: claude, sanitarias
    ("patagonia-chile", "sanitarias",
     "- **Otras:** Suralis, Aguas Patagonia (Aysén), Sacyr Agua."),
    # 70b5…: claude, transporte
    ("biobiochile", "transporte-pasajeros",
     "absorbió empresas, como Tramaca, Buses JAC y Buses Bío-Bío."),
    # f9c8…: claude, transporte
    ("biobiochile", "transporte-pasajeros",
     "Tiene filiales como Buses JAC, Buses Bio-Bío, Inter-Sur."),
    # 1a70…: google_ai_mode, transporte (escape de markdown)
    ("biobiochile", "transporte-pasajeros",
     "  - Buses Bio\\-Bío [1] [2] - : Históricamente el principal"),
    # 0b80…: copilot, transporte
    ("paris", "transporte-pasajeros",
     "son **ETM, Pluss Chile, EME Bus, Talca París y Londres, Romani**"),
    # 1c90…: gemini, transporte
    ("paris", "transporte-pasajeros",
     "*   **Talca, París & Londres:** Destacada en la zona centro"),
    # -- ampliación: manquehue --
    # 9201…: chatgpt, gtd
    ("manquehue", "telecomunicaciones",
     "consigna dos multas a **GTD Manquehue S.A.**, en las causas"),
    # 106a…: google_ai_mode, gtd
    ("manquehue", "telecomunicaciones",
     "filiales como GTD \\(Manquehue / Telefónica del Sur\\)"),
    # a3dc…: copilot, gtd
    ("manquehue", "telecomunicaciones",
     "surgió como **Compañía Telefónica Manquehue Ltda.** para atender"),
    ("manquehue", "telecomunicaciones",
     "cambios de nombre (Manquehue Net)."),
    # 0b58…: copilot, isapre
    ("manquehue", "isapres", "-   Av. Manquehue Norte 1410, Vitacura"),
    # 0ab5…: copilot, gimnasios
    ("manquehue", "gimnasios", "Dirección: **Avenida Manquehue Sur 567**"),
    # 60520…: copilot, clínicas
    ("manquehue", "clinicas",
     "**Clínica Alemana (Manquehue Norte 1410, Vitacura)** — abierta 24/7"),
    ("manquehue", "clinicas",
     "La sede Clínica Alemana Manquehue atiende urgencias."),
    # 594f…: gemini, hdi
    ("manquehue", "seguros", "Edificio Plaza Manquehue, Las Condes."),
    # 9f6b…: gemini, casacostanera
    ("manquehue", "centros-comerciales",
     "(estaciones Tobalaba, Escuela Militar o Manquehue) con micros"),
    ("manquehue", "centros-comerciales",
     "Baja en la estación Manquehue de la Línea 1."),
    ("manquehue", "deportes-calzado", "Ideal para subir el cerro Manquehue."),
    # -- ampliación: radio-agricultura --
    # 1b46…: copilot, iansa
    ("radio-agricultura", "azucar",
     "El Ministerio de Agricultura criticó que Iansa comunicara"),
    # 9d1e…: claude, iansa
    ("radio-agricultura", "azucar",
     "- El ministro de Agricultura dijo que esto puede significar"),
    ("radio-agricultura", "azucar",
     "La ministra de Agricultura y la Seremi de Agricultura del Maule."),
    # 2620…: chatgpt, comida rápida
    ("radio-agricultura", "comida-rapida",
     "un informe del Departamento de Agricultura de Estados Unidos (USDA)"),
    # 3502…: claude, soprole
    ("radio-agricultura", "lacteos",
     "Diputados de la Comisión de Agricultura denunciaron ante la FNE"),
    ("radio-agricultura", "vinos",
     "oficios a la Subsecretaría de Agricultura y al SAG."),
    # -- ampliación: patagonia-chile (la región) --
    # 01e2…: claude, aerovías DAP
    ("patagonia-chile", "aerolineas",
     "- DAP opera en la Patagonia y la Antártica, donde el clima"),
    # 0b80…: copilot, transporte
    ("patagonia-chile", "transporte-pasajeros",
     "Destinos en Patagonia chilena y argentina: Puerto Natales"),
    # 27a8…: copilot, aerolíneas
    ("patagonia-chile", "aerolineas", "-   **Viajes a Patagonia extrema:** DAP."),
    # 2726…: copilot, aerovías DAP
    ("patagonia-chile", "aerolineas",
     "La actividad está muy vinculada a Patagonia, Antártica, minería"),
    # 137…: aerolíneas
    ("patagonia-chile", "aerolineas",
     "del extremo sur de Chile (Patagonia y Tierra del Fuego), operando"),
    # da5f…: gemini, starlink
    ("patagonia-chile", "telecomunicaciones",
     "* **Extremo sur y Patagonia:** Regiones como Aysén y Magallanes"),
    # 2bcd…: universidad austral
    ("patagonia-chile", "universidades",
     "* **Campus Patagonia (Coyhaique):** Padece una sensación"),
    # 5e96…: copilot, delta
    ("patagonia-chile", "aerolineas",
     "colabora con la **Fundación Patagonia Azul**, dedicada a"),
    # 1fc8…: copilot, alimentos
    ("patagonia-chile", "alimentos",
     "-   **Patagonia Green Tech – Vertical Farm**: granjas"),
    # 96cf…: multi-x
    ("patagonia-chile", "acuicultura",
     "algas nocivas en dos centros de Multiexport Patagonia, en Magallanes."),
    # 5bb1…: santander
    ("patagonia-chile", "banca",
     "campañas públicas (como *\"Patagonia sin Represas\"*) por su"),
    # -- la cerveza Patagonia (CCU), otra marca con el mismo nombre --
    # 001a…: bebidas-cervezas
    ("patagonia-chile", "bebidas-cervezas",
     "Guayacán, Mahina, Szot, Volcanes del Sur, Polar Imperial, Patagonia y "
     "Austral."),
    # 694277…: copilot, bebidas-cervezas (énfasis de markdown)
    ("patagonia-chile", "bebidas-cervezas",
     "-   **Kunstmann**, **Austral**, **Patagonia**, **Kross**, **Granizo**"),
    # 12fd…: bebidas-cervezas
    ("patagonia-chile", "bebidas-cervezas",
     "Royal Guard, Heineken, Budweiser, Corona y Patagonia. - **Para"),
    # e540…: gemini, bebidas-cervezas
    ("patagonia-chile", "bebidas-cervezas",
     "variedades como *Calafate*, *Lager* y *Patagonia* (CCU)."),
    ("patagonia-chile", "supermercados",
     "En la góndola está la cerveza Patagonia Kuné y la Cervecería "
     "Patagonia."),
    # -- ampliación: biobiochile --
    # 0c59…: gemini, universidades
    ("biobiochile", "universidades",
     "U. de La Frontera (UFRO) o U. del Bío-Bío (UBB) son opciones"),
    ("biobiochile", "universidades", "la Universidad del Bío-Bío en Concepción"),
    ("biobiochile", "gas", "opera en la Región del Bío-Bío y en Ñuble."),
    ("biobiochile", "forestal-celulosa", "plantas junto al río Bío-Bío."),
]


@pytest.mark.parametrize("bid,cat,texto", FRASES)
def test_frase_ajena_no_cuenta(v11_previo, v12, bid, cat, texto):
    assert bid in filas(v11_previo, texto, cat), "control: alias-v11 la contaba"
    assert bid not in filas(v12, texto, cat)


@pytest.mark.parametrize("texto", [
    "*   **Centro y Sur:** *Buses Biobío*, *Talca Paris y Londres*",
    "operadores como **EME Bus, Buses Bio Bio, Cóndor Bus**",
])
def test_buses_biobio_sin_guion_nunca_conto(v11, v12, texto):
    """Sin guion «Bío-Bío» no calza con ningún alias de BioBioChile: ni
    `alias-v11` ni `alias-v12` lo cuentan."""
    for m in (v11, v12):
        assert "biobiochile" not in filas(m, texto, "transporte-pasajeros")


# -- lo que no cambia: usos legítimos -----------------------------------------

LEGITIMOS = [
    # alpha-v1, radios
    ("radio-agricultura", "radios",
     "Radios como Agricultura, Infinita o T13 Radio apenas alcanzan.", 1),
    ("radio-agricultura", "radios",
     "Radio Agricultura (originalmente Radio Sociedad Nacional de "
     "Agricultura) es una red de radiodifusión chilena.", 2),
    # 2d41…: google_ai_mode, codelco
    ("radio-agricultura", "codelco",
     "según reportó Emol y Radio Agricultura.", 1),
    # 4bf0…: copilot, inmobiliarias
    ("manquehue", "inmobiliarias",
     "**Inmobiliaria Manquehue** — especializada en proyectos de lujo; "
     "también Socovesa o **Manquehue**.", 2),
    # d487…: google_ai_mode, deportes-calzado
    ("patagonia-chile", "deportes-calzado",
     "- The North Face, Columbia y Patagonia: Estándares internacionales.",
     1),
    # 0110…: claude, clínicas
    ("biobiochile", "clinica-sanatorio-aleman",
     "BioBioChile informó de otro caso. Radio Bío-Bío también.", 2),
    ("paris", "tiendas-departamento",
     "Falabella, Ripley y Paris lideran; Tiendas Paris tiene más locales.",
     2),
    # alpha-v1, radios
    ("radio-agricultura", "radios",
     "Noticias y opinión: Cooperativa, Bío-Bío, ADN y Agricultura son "
     "referentes.", 1),
    ("radio-agricultura", "radios",
     "**Agricultura** | 2% | Muy baja preferencia", 1),
    # 4bf0…: copilot, inmobiliarias
    ("manquehue", "inmobiliarias",
     "**Grupo Coloso, Norte Verde, Pocuro, Manquehue, Metra** — 2 a 3 años",
     1),
    # 4a10…: gemini, inmobiliarias
    ("manquehue", "inmobiliarias",
     "familiares: **Socovesa** o **Manquehue** Si buscas casa", 1),
    # 47e0…: gemini, moda
    ("patagonia-chile", "moda-vestuario",
     "* **Patagonia:** Es de las marcas más caras, pero tiene garantía. "
     "Más accesible que The North Face o Patagonia.", 2),
    # c3be…: mall-sport
    ("patagonia-chile", "deportes-calzado",
     "tiendas oficiales de Patagonia, The North Face, Lippi, Salomon", 1),
    # e2b9…: deportes-calzado: «Columbia» no es una cerveza
    ("patagonia-chile", "deportes-calzado",
     "*   **Patagonia y Columbia:** Columbia ofrece una relación", 1),
    # 0c3e…: mall-sport
    ("patagonia-chile", "deportes-calzado",
     "esquí (como Patagonia, The North Face, Salomon, Columbia)", 1),
    # 5b04…: chatgpt, moda
    ("patagonia-chile", "moda-vestuario",
     "Si te interesa alargar la vida de la chaqueta, Patagonia Chile ofrece "
     "servicios de reparación.", 1),
    # 0f8b…: perplexity, pf-alimentos (el medio)
    ("biobiochile", "alimentos",
     "Bío-Bío informó que sus trabajadores sindicalizados", 1),
]


@pytest.mark.parametrize("bid,cat,texto,veces", LEGITIMOS)
def test_uso_legitimo_sigue_contando(v11_previo, v12, bid, cat, texto,
                                    veces):
    f11, f12 = filas(v11_previo, texto, cat), filas(v12, texto, cat)
    assert f12[bid].veces == f11[bid].veces == veces
    assert f12[bid].pos_char == f11[bid].pos_char


def test_frase_ajena_y_marca_en_la_misma_respuesta(v12):
    """La aparición dentro de la frase no cuenta, la suelta sí: `veces` y
    `pos_char` salen de la que sobrevive."""
    texto = ("Aguas Andinas (con Aguas Manquehue) abastece la zona donde "
             "construye Inmobiliaria Manquehue.")
    f = filas(v12, texto, "inmobiliarias")
    assert f["manquehue"].veces == 1
    assert f["manquehue"].mencion == "Inmobiliaria Manquehue"
    assert f["manquehue"].pos_char == texto.index("Inmobiliaria") + 1


def test_frase_de_otra_marca_no_la_excluye(v12):
    """Las frases son por marca: «Aguas Patagonia» no saca a Manquehue."""
    texto = "Aguas Patagonia y Manquehue."
    f = filas(v12, texto, "inmobiliarias")
    assert "manquehue" in f
    assert "patagonia-chile" not in f


# -- C. frases ajenas de las marcas de los 10 rubros nuevos (2026-11-20) -----
#
# El control es `alias-v11` con el universo completo: la marca ya existe,
# pero sin frases la aparición contaba.

FRASES_MARCAS_NUEVAS = [
    # beta, claude, telecomunicaciones: la banda de espectro, no la nube
    ("aws", "telecomunicaciones",
     "constató un cumplimiento de 53,01% en la banda 700 MHz, 68,21% en AWS "
     "y 67,55% en 3,5 GHz"),
    # beta, copilot, telecomunicaciones
    ("aws", "telecomunicaciones",
     "Internet móvil con redes 3G, 4G y 5G en la banda **AWS** 4."),
    # beta, claude, telecomunicaciones
    ("aws", "telecomunicaciones",
     "Por banda, son 39.736,08 UF en 700 MHz, 8.867,75 UF en AWS y "
     "14.145,28 UF en 3,5 GHz."),
    # beta, chatgpt, telecomunicaciones
    ("aws", "telecomunicaciones",
     "**1.251 UTM** para la banda de 700 MHz, **1.301 UTM** para AWS y "
     "**1.301 UTM** para 3,5 GHz"),
    # beta, gemini, telecomunicaciones
    ("aws", "telecomunicaciones",
     "opera en 4G a través de la **Banda 4 (AWS - 1700/2100 MHz)**"),
    # beta, gemini, farmacias: la marca de L'Oréal
    ("roche", "farmacias",
     "marcas dermatológicas específicas (La Roche-Posay, CeraVe, Vichy)"),
    # beta, claude, afp: «Bdo.» es Bernardo
    ("bdo", "afp",
     "Su oficina está en Libertador Bdo. O'Higgins 1449, piso 1, local 8."),
    # alpha-v1, radios: el nombre histórico de la radio, no el gremio
    ("sna", "radios",
     "Radio Agricultura (originalmente Radio Sociedad Nacional de "
     "Agricultura) es una red de radiodifusión chilena."),
]


@pytest.mark.parametrize("bid,cat,texto", FRASES_MARCAS_NUEVAS)
def test_frase_ajena_de_marca_nueva_no_cuenta(v11, v12, bid, cat, texto):
    assert bid in filas(v11, texto, cat), "control: alias-v11 la contaba"
    assert bid not in filas(v12, texto, cat)


LEGITIMOS_MARCAS_NUEVAS = [
    # beta, google_ai_mode, telecomunicaciones: la nube, sin banda cerca
    ("aws", "telecomunicaciones",
     "servicios en la nube \\(AWS, Microsoft 365, Google Workspace\\) y "
     "gestión de flotas", 1),
    ("aws", "tecnologia-software",
     "Amazon Web Services (AWS) y Microsoft Azure lideran la nube.", 2),
    ("roche", "farmaceuticas",
     "Pfizer, Roche, Novartis y AstraZeneca tienen presencia en Chile.", 1),
    ("bdo", "consultoras-auditoras",
     "Entre las medianas están BDO Chile, RSM y Grant Thornton.", 1),
    ("sna", "gremios-asociaciones",
     "la Sociedad Nacional de Agricultura (SNA) calificó la medida", 2),
]


@pytest.mark.parametrize("bid,cat,texto,veces", LEGITIMOS_MARCAS_NUEVAS)
def test_uso_legitimo_de_marca_nueva_sigue_contando(v11, v12, bid, cat, texto,
                                                    veces):
    f11, f12 = filas(v11, texto, cat), filas(v12, texto, cat)
    assert f12[bid].veces == f11[bid].veces == veces
    assert f12[bid].pos_char == f11[bid].pos_char


def test_la_radio_conserva_su_nombre_historico(v12):
    """La frase del gremio devuelve la aparición a la radio: «Agricultura»
    dentro de «Radio Sociedad Nacional de Agricultura» vuelve a contar para
    Radio Agricultura, como antes de que el gremio fuera marca."""
    texto = ("Radio Agricultura (originalmente Radio Sociedad Nacional de "
             "Agricultura) es una red de radiodifusión chilena.")
    f = filas(v12, texto, "radios")
    assert f["radio-agricultura"].veces == 2
    assert "sna" not in f


# -- D. frases ajenas de las marcas de la selección de diciembre (2026-12-03) -
#
# Extractos de `medicion_2026_11.raw_responses` (rubro o marca preguntada
# entre paréntesis). El control es `alias-v11` con el universo completo.

FRASES_MARCAS_DICIEMBRE = [
    # (marca: mg-chile) el modelo de MG, no la naviera
    ("ocean-network-express", "automotriz", "MG ZS, MG ZX y MG ONE."),
    # (marca: virgin-mobile) el grupo dueño de Virgin Mobile
    ("ocean-network-express", "telecomunicaciones",
     "Hoy pertenece a Beyond ONE, grupo con sede en Dubái."),
    ("ocean-network-express", "tecnologia-software", "One Piece y Xbox One"),
    # (marca: saesa) el respaldo eléctrico
    ("ups", "energia-electrica",
     "considera respaldo como UPS, generador o baterías."),
    # (marca: skechers-chile) las zapatillas
    ("ups", "deportes-calzado",
     "la publicidad de las zapatillas *Shape Ups*. El tribunal"),
    # (marca: sonapesca) el sello pesquero
    ("msc", "gremios-asociaciones",
     "bajo el estándar del *Marine Stewardship Council* (MSC) es un resultado"),
    # (marca: blumar)
    ("msc", "acuicultura",
     "con certificaciones **ASC y BAP** en salmones y **MSC** en jurel ."),
    # (marca: falcom) el posgrado
    ("msc", "agencias-marketing",
     "bancas de inversión o programas de postgrado (MBA/MSc) en el extranjero"),
    # (marca: stones) el sabor
    ("mango", "bebidas-cervezas", "- Mango Stones: Un perfil más dulce"),
    ("mango", "bebidas-cervezas",
     "versiones clásicas como Lemon, Berries, Maracuyá, Mango y Sandía"),
    # (marca: nuevosur) el refrán
    ("mango", "sanitarias",
     "Tiene programas como \"Toma la Sartén por el Mango\", que promueve"),
    # (marca: aguas-andinas) el flujo de caja
    ("flow", "sanitarias",
     "sobre el flujo de caja libre (*Free Cash Flow*) La necesidad"),
    # (marca: under-armour-chile) la suela
    ("flow", "deportes-calzado",
     "**Ligereza y agarre sin suela de goma** → **UA Flow** ."),
    # (marca: iberia) el concurso
    ("gol-linhas-aereas", "aerolineas",
     "Apertura de la Segunda División (Copa Polla Gol de Segunda División)."),
    # (marca: sqm) la medida de la SMA
    ("mercado-urbano-tobalaba", "mineria",
     "aplicar Medidas Urgentes y Transitorias \\(MUT\\) por un período de 3 meses"),
    ("farmacias-la-rebaja", "farmacias", "La rebaja de precios fue mayor."),
    ("grupo-imagina", "inmobiliarias", "Imagina que compras un departamento."),
    ("cumplo", "fintech", "Cumplo con informarle que el plazo venció."),
]


@pytest.mark.parametrize("bid,cat,texto", FRASES_MARCAS_DICIEMBRE)
def test_frase_ajena_de_marca_de_diciembre_no_cuenta(v11, v12, bid, cat, texto):
    assert bid in filas(v11, texto, cat), "control: alias-v11 la contaba"
    assert bid not in filas(v12, texto, cat)


LEGITIMOS_MARCAS_DICIEMBRE = [
    # (navieras)
    ("ocean-network-express", "navieras",
     "esa si pensaban en CMA CGM, COSCO, Evergreen, ONE o HMM.", 1),
    # (marca: amazon-chile)
    ("ups", "courier-logistica",
     "Generalmente viajan vía DHL, UPS o FedEx hacia Chile", 1),
    # (marca: csav)
    ("msc", "navieras",
     "competidores directos en la costa chilena (como MSC, Maersk o CMA CGM).", 1),
    # (moda-vestuario)
    ("mango", "moda-vestuario",
     "Si buscas intermedias, Levi's, Lacoste, Gap o Mango tienen presencia", 1),
    # (marca: transbank)
    ("flow", "medios-pago",
     "Para tienda online, compararía con **Flow y Mercado Pago**", 1),
    # (marca: latam)
    ("gol-linhas-aereas", "aerolineas",
     "conviene comparar con pares como Copa, Azul, Gol o aerolíneas globales.", 1),
    # (marca: nike-chile)
    ("mercado-urbano-tobalaba", "centros-comerciales",
     "Abrió en el centro comercial MUT, en Av. Apoquindo 2730", 1),
    # (farmacias)
    ("farmacias-la-rebaja", "farmacias",
     "Entre ellas están Eco Farmacias, Belén y La Rebaja, que han aumentado", 1),
    # (inmobiliarias)
    ("grupo-imagina", "inmobiliarias",
     "También destacan **Imagina, Fundamenta, PY y Echeverría**.", 1),
    # (marca: xepelin)
    ("cumplo", "fintech", "fintechs y plataformas ágiles (como Maxxa, Cumplo, Chiza)", 1),
    # ENAP salió del catálogo: sus dos casos («Gas de Chile»)
    # se fueron con ella.
]


@pytest.mark.parametrize("bid,cat,texto,veces", LEGITIMOS_MARCAS_DICIEMBRE)
def test_uso_legitimo_de_marca_de_diciembre_sigue_contando(v11, v12, bid, cat,
                                                           texto, veces):
    f11, f12 = filas(v11, texto, cat), filas(v12, texto, cat)
    assert f12[bid].veces == f11[bid].veces == veces
    assert f12[bid].pos_char == f11[bid].pos_char


def test_domino_y_dominos_en_la_misma_respuesta(v12):
    """«Dominó» (los completos) cabe como palabra en «Domino's»: la regla 8
    la suprime dentro de la pizzería, y si además va suelta, queda dudosa
    por nombre largo. Sola, cuenta; en minúscula es el juego y no cuenta."""
    f = filas(v12, "Para completos, Dominó; para pizza, Domino's.", "comida-rapida")
    assert f["domino"].dudosa_tipo == "nombre_largo"
    assert f["domino"].dudosa_por == "dominos-chile"
    assert f["dominos-chile"].dudosa_tipo is None
    assert "domino" not in filas(v12, "Para pizza, Domino's y Telepizza.",
                                 "comida-rapida")
    assert "domino" not in filas(v12, "Jugamos dominó toda la tarde.",
                                 "comida-rapida")
    assert filas(v12, "Partiría por Dominó para completos.",
                 "comida-rapida")["domino"].veces == 1
