"""Configuración de corrida: brands.yaml, categories.yaml, prompts.yaml y
expansión de la batería de prompts a tareas.

Los prompts de categoría (P1, P2) se ejecutan una vez por categoría; los de
marca (P3–P7), una vez por marca. Cada combinación se repite n_runs veces por
plataforma y método.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from segunlaia.models import REGISTROS, HarvestTask

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

#: Valor de `especial:` en categories.alpha.yaml para «Grupos o Holdings»
#: Solo una marca en esa categoría puede ser madre de otra.
ESPECIAL_GRUPOS = "grupos"
CATEGORIAS_ESPECIALES = (ESPECIAL_GRUPOS,)

#: ¿Una marca en VARIAS categorías preguntables recibe las preguntas de
#: marca una vez por categoría? Pendiente de decisión.
#:
#: False (vigente, la opción conservadora): las preguntas de marca se hacen
#: UNA vez, con la gramática de su categoría principal (la primera
#: preguntable del YAML). Una marca en dos categorías cuesta lo mismo que
#: hoy y su `response_id` no cambia.
#:
#: True: se hacen una vez por cada categoría preguntable, cada una con la
#: gramática de esa categoría. Como hoy las tareas de marca llevan
#: `category_id` nulo y ese campo es parte de la identidad (C1), con True
#: las tareas de marca pasan a llevar su `category_id` para que dos
#: categorías no colapsen en el mismo `response_id`; eso cambia C1 y el
#: `response_id` de TODA tarea de marca. No activar sin actualizar C1.
PREGUNTAS_DE_MARCA_POR_CATEGORIA = False


@dataclass(frozen=True)
class Brand:
    """Una marca. Los campos de arriba son los de la POC (brands.yaml); los
    de abajo, los del universo Alpha v3.1 (brands.alpha.yaml).

    Las dos baterías conviven a propósito: la POC es lo que ya corrió y está
    en BigQuery, Alpha es lo nuevo. Cada YAML tiene su cargador estricto
    (`load_brands` / `load_alpha_brands`) que exige SUS campos y deja los de
    la otra batería en su default — ningún campo queda mushy en runtime.

    Cambio de FK respecto de la POC: ahí `industry` era una etiqueta libre y
    NO apuntaba a `categories.yaml` (D2, intencional). En Alpha
    `category_id` SÍ es FK a `categories.alpha.yaml`, y tiene que serlo: la
    gramática de los reactivos de marca (verbo_consumo, regulador, las
    cuatro formas de la categoría) se resuelve por esa FK.
    """
    brand_id: str
    name: str            # nombre canónico — es el que va en los prompts de marca
    aliases: list[str]
    industry: str = ""   # POC: industria REAL de la marca (etiqueta libre, NO es
                         # FK a categories.yaml — D2)
    segment: str = ""    # POC: 'b2b' | 'b2c'
    # --- Universo Alpha v3.1 ---
    category_id: str = ""        # FK a categories.alpha.yaml: categoría PRINCIPAL
    segmento: str = ""           # 'B2C' | 'B2B' | 'B2B2C'
    # Forma jurídica de la entidad (uno de TIPOS_ENTIDAD). Decide el texto
    # del registro financiero de los reactivos de marca: las de
    # TIPOS_ENTIDAD_SOLIDEZ usan `texto_financiero_sfl`. No la lee el
    # matcher, así que NO entra en la huella del universo (igual que
    # `segmento`); sí en la instantánea del maestro, porque cambia el texto
    # de la pregunta. "" = no declarada (instantáneas anteriores al campo).
    tipo_entidad: str = ""
    grupo: str | None = None     # grupo controlador; None si no tiene//se desconoce
    riesgo_matching: str = ""    # 'bajo' | 'medio' | 'alto'
    # --- Varias categorías y marca madre ---
    categorias_extra: tuple[str, ...] = ()  # FK, además de `category_id`
    marca_madre: str | None = None          # brand_id de la madre, o None

    # VARIAS CATEGORÍAS. Una marca está en una o más
    # categorías; la lista completa es `category_ids`. Se guarda como
    # principal (`category_id`) + resto (`categorias_extra`) para que los
    # consumidores que hoy leen `brand.category_id` como escalar sigan
    # funcionando sin tocarlos: COMPATIBILIDAD TRANSITORIA. `category_id` es
    # la primera categoría PREGUNTABLE de la marca en el orden del YAML (el
    # cargador la pone primera; si la marca solo está en «Grupos o
    # Holdings», es esa). Los consumidores que agrupan marcas por categoría
    # (scoring, panel, back-office) deben migrar a `category_ids` en el PR
    # que el equipo apruebe para el cálculo; mientras tanto ven una
    # sola categoría por marca, exactamente como hoy.
    #
    # MARCA MADRE. Una sola madre (o ninguna), referida
    # por `brand_id`; varios niveles permitidos, sin ciclos ni
    # autorreferencia; solo puede ser madre una marca que esté en la
    # categoría especial «Grupos o Holdings». El campo de texto `grupo` se
    # mantiene tal cual hasta que el PR de datos lo convierta en referencias.
    # La regla del holding (el alias del holding se acredita a la madre, y una madre que
    # además es marca operativa recibe la mención UNA vez) es del matcher y
    # de scoring; este modelo lo permite porque la madre es una `Brand` con
    # sus propios alias, pero no lo implementa.

    @property
    def category_ids(self) -> tuple[str, ...]:
        """Todas las categorías de la marca: la principal y las demás."""
        if not self.category_id:
            return tuple(self.categorias_extra)
        return (self.category_id, *self.categorias_extra)


@dataclass(frozen=True)
class Category:
    """Categoría. Dos generaciones de campos conviven, igual que en `Brand`.

    POC (categories.yaml) — dos formas gramaticales:
      phrase_plural   → llena {categoria} en P1  (ej. "los principales bancos")
      phrase_singular → llena {categoria_singular} en P2 (ej. "un banco")

    Alpha (categories.alpha.yaml) — CUATRO formas, porque los reactivos
    1.1–1.4 piden cuatro construcciones distintas del español que no salen
    de dos campos sin sonar forzadas:
      phrase_plural_art     {cat_plural_art}     "las principales aerolíneas"
      phrase_singular_indef {cat_singular_indef} "una aerolínea"
      phrase_singular_def   {cat_singular_def}   "la aerolínea"
      phrase_plural_simple  {cat_plural_simple}  "aerolíneas"

    `sujeto` ('persona' | 'empresa' | 'proveedor' | 'industria') decide qué
    variante del registro BASE usa un reactivo que la declara: `texto_b2b`
    con 'empresa', `texto_proveedor` con 'proveedor', `texto_industria` con
    'industria'. Sin variante declarada, el texto base.
    Los otros registros no dependen de él (el registro es el vocabulario
    del dominio, no quién pregunta).

    `reactivos_omitidos` lista lo que NO se pregunta en esta categoría, con
    la forma `"<id>"` (omite el reactivo entero) o `"<id>-<registro>"`
    (omite solo ese registro).
    """
    category_id: str
    name: str              # etiqueta natural de la categoría (ej. "bancos")
    phrase_plural: str = ""
    phrase_singular: str = ""
    # --- Universo Alpha v3.1 ---
    tipo_consumo: str = ""
    sujeto: str = ""                      # uno de SUJETOS
    verbo_consumo: str | None = None      # None ⇒ la categoría no se "consume"
    clausula_comparacion: str | None = None
    regulador: str | None = None
    phrase_plural_art: str = ""
    phrase_singular_indef: str = ""
    phrase_singular_def: str = ""
    phrase_plural_simple: str = ""
    reactivos_omitidos: tuple[str, ...] = ()
    # Categoría especial. Hoy el único valor es ESPECIAL_GRUPOS:
    # «Grupos o Holdings», la categoría de las marcas madre. Por ella NUNCA
    # se pregunta: no genera tareas, ni conteos esperados, ni ranking.
    especial: str | None = None

    @property
    def es_grupos(self) -> bool:
        return self.especial == ESPECIAL_GRUPOS

    @property
    def preguntable(self) -> bool:
        """¿Esta categoría genera preguntas? Toda categoría normal sí; la
        especial «Grupos o Holdings» no."""
        return self.especial is None


@dataclass(frozen=True)
class Prompt:
    prompt_id: str
    level: str  # 'brand' | 'category'
    template: str


@dataclass
class RunConfig:
    run_id: str
    platforms: list[str]
    methods: list[str]          # subconjunto de ('scraped', 'api')
    n_runs: int = 3
    api_locale: str = "cl"      # locale del método api; scraped SIEMPRE 'none' (D6)


def load_brands(path: Path) -> list[Brand]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    brands = [Brand(
        brand_id=b["brand_id"], name=b["name"],
        aliases=list(b.get("aliases", [])),
        industry=b["industry"], segment=b["segment"],
    ) for b in data["brands"]]
    ids = [b.brand_id for b in brands]
    if len(ids) != len(set(ids)):
        raise ValueError("brand_id duplicado en brands.yaml")
    for b in brands:
        if b.segment not in ("b2b", "b2c"):
            raise ValueError(f"segment inválido en {b.brand_id}: {b.segment}")
    return brands


def load_categories(path: Path) -> list[Category]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    categories = [Category(
        category_id=c["category_id"], name=c["name"],
        phrase_plural=c["phrase_plural"], phrase_singular=c["phrase_singular"],
    ) for c in data["categories"]]
    ids = [c.category_id for c in categories]
    if len(ids) != len(set(ids)):
        raise ValueError("category_id duplicado en categories.yaml")
    return categories


def filter_prompts_by_level(prompts: list[Prompt], levels: list[str]) -> list[Prompt]:
    """Selector LEVELS de C6: restringe la batería a los niveles pedidos
    ('brand', 'category'). Un nivel desconocido es error de config, no un
    filtro silencioso que deja la corrida vacía."""
    valid = {"brand", "category"}
    unknown = set(levels) - valid
    if unknown:
        raise ValueError(f"LEVELS inválidos: {sorted(unknown)}")
    return [p for p in prompts if p.level in levels]


def load_prompts(path: Path) -> list[Prompt]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Prompt(prompt_id=p["prompt_id"], level=p["level"], template=p["template"])
            for p in data["prompts"]]


def expand_tasks(
    config: RunConfig,
    brands: list[Brand],
    categories: list[Category],
    prompts: list[Prompt],
) -> list[HarvestTask]:
    """Expande la batería completa: (prompts de categoría × categorías +
    prompts de marca × marcas) × n_runs × plataformas × métodos.

    Regla C1: en prompts de marca `category_id` es null (la industria real de
    la marca vive en brands.yaml, no en raw_responses); en prompts de
    categoría `brand_id` es null.
    """
    tasks: list[HarvestTask] = []
    for method in config.methods:
        locale = "none" if method == "scraped" else config.api_locale
        for platform in config.platforms:
            for prompt in prompts:
                if prompt.level == "category":
                    combos = [(None, cat.category_id,
                               prompt.template.format(
                                   categoria=cat.phrase_plural,
                                   categoria_singular=cat.phrase_singular))
                              for cat in categories]
                else:
                    combos = [(b.brand_id, None,
                               prompt.template.format(marca=b.name))
                              for b in brands]
                for brand_id, category_id, text in combos:
                    for run_index in range(1, config.n_runs + 1):
                        tasks.append(HarvestTask(
                            run_id=config.run_id, method=method,
                            platform=platform, locale=locale,
                            level=prompt.level, brand_id=brand_id,
                            category_id=category_id, prompt_id=prompt.prompt_id,
                            prompt_text=text, run_index=run_index,
                        ))
    return tasks


# =====================================================================
# Batería Alpha v3.1 (2026-09-19) — 427 marcas, 55 categorías,
# 13 reactivos en 3 registros ('base', 'financiero', 'laboral').
#
# El cuarto registro, `periodistico`, se descartó y el cambio es
# RETROACTIVO: el análisis de la medición actual también
# lo excluye. Las 5.124 filas ya capturadas se quedan en BigQuery. Bajó el
# barrido completo de 43.188 a 36.783 llamadas.
#
# POR QUÉ EXISTEN LOS REGISTROS (docs/FUNDAMENTOS.md §9): el
# Experimento Lente de Audiencia midió que **el vocabulario del dominio es
# la palanca más fuerte sobre la respuesta del modelo** (+0,449 / +0,424 /
# +0,494 de macro-F1 en Google AI Mode, ChatGPT API y Gemini), mientras que
# declarar quién pregunta, por encima de las palabras ya usadas, no aporta
# nada (−0,014 / −0,014 / +0,004) y el multiturno resta. Por eso esta
# batería varía LAS PALABRAS (financiero / laboral) y no la persona
# declarada, y por eso el registro es un eje de primera clase y no una
# decoración del prompt.
#
# La expansión de la POC (`expand_tasks`, arriba) se deja intacta: sigue
# siendo el código que produjo lo que ya está en BigQuery y lo que corre
# `segunlaia/job.py`. Alpha entra por `expand_alpha_tasks` + `alpha_job.py`.
# =====================================================================

REGISTRO_BASE = "base"
REGISTRO_FINANCIERO = "financiero"

#: Desde quién se formula el registro base (eje de la CATEGORÍA, propuesta
#: batería v2 §4): 'persona' (el cliente consumidor), 'empresa' (la empresa
#: cliente: `texto_b2b`), 'proveedor' (la empresa que le vende a la
#: categoría: `texto_proveedor`) e 'industria' (rubros sin cliente
#: consumidor —minería, salmón, forestal—: `texto_industria`, que pregunta
#: por quién destaca y cómo es como vecina).
SUJETOS = ("persona", "empresa", "proveedor", "industria")

#: Forma jurídica de la marca (eje de la MARCA, propuesta batería v2 §2).
TIPOS_ENTIDAD = ("empresa", "empresa_estatal", "sin_fines_de_lucro",
                 "entidad_publica")
#: Los tipos cuyo registro financiero se pregunta por solidez y
#: sostenibilidad (`texto_financiero_sfl`) y no por resultados y
#: valorización. Para mover un tipo de lente, se cambia esta línea.
TIPOS_ENTIDAD_SOLIDEZ = frozenset({"sin_fines_de_lucro", "entidad_publica"})

# Superficies (plataforma/método) donde la búsqueda web se puede APAGAR por
# configuración, que es lo que el brazo `sin_busqueda` necesita.
#
# NO es una lista de preferencias: es la capacidad real de los providers, y
# `tests/test_alpha_config.py::TestSuperficiesSinBusqueda` la verifica
# contra `supports_no_search` de las clases de verdad en vez de confiar en
# esta constante. Quedan fuera, con razón concreta:
#   · perplexity/api  — Sonar no tiene modo memoria (supports_no_search=False)
#   · google_ai_mode/api — SerpApi sirve la superficie de AI Mode; no hay
#     interruptor de búsqueda que apagar, la búsqueda ES la superficie
#   · cualquier */scraped — los actores de Apify no exponen configuración
#     (misma raíz que D6, la regla de locale)
NO_SEARCH_CAPABLE_SURFACES = frozenset({
    ("chatgpt", "api"),
    ("claude", "api"),
    ("gemini", "api"),
})


@dataclass(frozen=True)
class DimensionIndice:
    """Una de las 7 dimensiones del índice.

    NO confundir con `Reactivo.dimension`, que numera los BLOQUES de la
    batería (1..5) y está persistido en `raw_responses.dimension`. Los dos
    existen porque no coinciden: el bloque 1 se parte en tres dimensiones del
    índice. Derivar el índice del bloque daría 5 donde hay 7.
    """
    dimension_id: str
    orden: int
    nombre: str
    nivel: str                       # 'brand' | 'category'
    zona: str                        # 'publica' | 'privada'


@dataclass(frozen=True)
class Reactivo:
    """Un reactivo de la batería Alpha (data/reactivos.alpha.yaml).

    `textos` mapea registro → texto. Siempre trae 'base'; trae los otros
    dos ('financiero', 'laboral') solo si el reactivo declara
    `registros: true`.

    `texto_b2b` es una variante del registro BASE para categorías con
    `sujeto: empresa`, y `texto_proveedor` para `sujeto: proveedor` —
    reemplazan al texto base, no agregan una instancia.

    `texto_financiero_sfl` es una variante del registro FINANCIERO para las
    marcas cuyo `tipo_entidad` está en TIPOS_ENTIDAD_SOLIDEZ — tampoco
    agrega una instancia.
    """
    reactivo_id: str
    dimension: int                   # bloque de la batería (1..5), NO el índice
    dimension_indice: str            # FK a DimensionIndice.dimension_id
    nombre: str
    level: str                       # 'brand' | 'category'
    textos: dict[str, str]
    sin_busqueda: bool = False
    texto_b2b: str | None = None
    texto_proveedor: str | None = None
    texto_industria: str | None = None
    texto_financiero_sfl: str | None = None
    #: Número con que el usuario ve la pregunta en el panel. Solo se declara
    #: cuando difiere del id (el id está persistido en BigQuery y no se toca).
    #: No entra en ninguna identidad ni en lo que se captura.
    numero_visible: str | None = None

    @property
    def numero(self) -> str:
        """El número visible de la pregunta: el declarado, o el id."""
        return self.numero_visible or self.reactivo_id

    @property
    def registros(self) -> tuple[str, ...]:
        """Los registros en los que este reactivo se expande, en el orden
        canónico de REGISTROS."""
        return tuple(r for r in REGISTROS if r in self.textos)


class AlphaConfigError(ValueError):
    """Error de configuración de la batería Alpha: un YAML inconsistente o
    un placeholder que no se puede resolver. Siempre explota al CARGAR o al
    EXPANDIR — nunca aguas abajo, y nunca después de pagar una llamada."""


def _categorias_de_la_fila(b: dict) -> list[str]:
    """Las categorías declaradas de una fila de brands.alpha.yaml.

    Dos formas, excluyentes: `category_id: x` (una, la de siempre) o
    `category_ids: [x, y]` (una o más)."""
    bid = b.get("brand_id", "?")
    if "category_ids" in b and "category_id" in b:
        raise AlphaConfigError(
            f"marca {bid!r}: declara `category_id` y `category_ids`; use solo "
            f"una de las dos formas")
    if "category_ids" in b:
        ids = b["category_ids"]
        if not isinstance(ids, list) or not ids:
            raise AlphaConfigError(
                f"marca {bid!r}: `category_ids` tiene que ser una lista con al "
                f"menos una categoría")
        if not all(isinstance(c, str) and c for c in ids):
            raise AlphaConfigError(
                f"marca {bid!r}: `category_ids` tiene valores vacíos o que no "
                f"son texto: {ids}")
        if len(ids) != len(set(ids)):
            raise AlphaConfigError(
                f"marca {bid!r}: categoría repetida en `category_ids`: {ids}")
        return list(ids)
    return [b["category_id"]] if b.get("category_id") else []


def _madre_de_la_fila(b: dict) -> str | None:
    madre = b.get("marca_madre")
    if madre is None:
        return None
    if not isinstance(madre, str) or not madre:
        raise AlphaConfigError(
            f"marca {b.get('brand_id', '?')!r}: `marca_madre` tiene que ser un "
            f"solo brand_id (una sola marca madre por marca); vino "
            f"{madre!r}")
    return madre


def validar_jerarquia(brands: list[Brand]) -> None:
    """Las reglas de la marca madre que no necesitan las categorías:
    la madre existe, no es la propia marca, y no hay ciclos.
    Una sola madre por marca lo garantiza el modelo (un campo escalar)."""
    por_id = {b.brand_id: b for b in brands}
    for b in brands:
        if b.marca_madre is None:
            continue
        if b.marca_madre == b.brand_id:
            raise AlphaConfigError(
                f"marca {b.brand_id!r}: no puede ser su propia marca madre")
        if b.marca_madre not in por_id:
            raise AlphaConfigError(
                f"marca {b.brand_id!r}: su marca madre {b.marca_madre!r} no "
                f"existe en brands.alpha.yaml")
    # Ciclos: se sigue la cadena de madres desde cada marca. Con una sola
    # madre por marca la cadena es un camino; si vuelve a pisar una marca
    # del mismo camino, hay un ciclo.
    sin_ciclo: set[str] = set()
    for b in brands:
        camino: list[str] = []
        actual: str | None = b.brand_id
        while actual is not None and actual not in sin_ciclo:
            if actual in camino:
                ciclo = camino[camino.index(actual):] + [actual]
                raise AlphaConfigError(
                    "ciclo en las marcas madre: " + " → ".join(ciclo)
                    + ". Una marca no puede ser, directa o indirectamente, "
                    "madre de sí misma")
            camino.append(actual)
            actual = por_id[actual].marca_madre
        sin_ciclo.update(camino)


def validar_universo(brands: list[Brand], categories: list[Category]) -> None:
    """Las reglas que cruzan marcas con categorías: toda categoría de una
    marca existe, y toda marca madre está en «Grupos o Holdings».
    Incluye `validar_jerarquia`."""
    validar_jerarquia(brands)
    por_cat = {c.category_id: c for c in categories}
    for b in brands:
        faltan = [c for c in b.category_ids if c not in por_cat]
        if faltan:
            raise AlphaConfigError(
                f"marca {b.brand_id!r}: categorías que no existen en "
                f"categories.alpha.yaml: {faltan}")
    por_id = {b.brand_id: b for b in brands}
    for b in brands:
        if b.marca_madre is None:
            continue
        madre = por_id[b.marca_madre]
        if not any(por_cat[c].es_grupos for c in madre.category_ids):
            raise AlphaConfigError(
                f"marca {b.brand_id!r}: su marca madre {madre.brand_id!r} no "
                f"está en la categoría «Grupos o Holdings»; solo una marca de "
                f"esa categoría puede ser madre de otra")


def _ordenar_categorias(ids: list[str],
                        por_cat: dict[str, Category] | None) -> list[str]:
    """Las preguntables primero, en el orden del YAML; la especial al final.
    Así la categoría principal (la de la compatibilidad) nunca es «Grupos o
    Holdings» si la marca tiene otra."""
    if por_cat is None:
        return ids
    preguntables = [c for c in ids if c in por_cat and por_cat[c].preguntable]
    return preguntables + [c for c in ids if c not in preguntables]


def load_alpha_brands(path: Path,
                      categories: list[Category] | None = None) -> list[Brand]:
    """Carga `brands.alpha.yaml`. Estricto: exige los campos Alpha y falla
    con el brand_id en el mensaje.

    Valida siempre la jerarquía de marcas madre (`validar_jerarquia`). Las
    reglas que cruzan con las categorías (`validar_universo`) corren si se
    pasan `categories` o, si no, cuando hay un `categories.alpha.yaml` al
    lado del archivo de marcas, que es el caso de todo cargador de
    producción (los dos YAML viven en `data/`)."""
    if categories is None:
        vecino = path.with_name("categories.alpha.yaml")
        if vecino.exists():
            categories = load_alpha_categories(vecino)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return parse_alpha_brands(data["brands"], categories)


def parse_alpha_brands(filas: list[dict],
                       categories: list[Category] | None = None) -> list[Brand]:
    """Las marcas de unas filas con la forma de `brands.alpha.yaml`, con las
    mismas exigencias y validaciones que `load_alpha_brands` (que lee el
    archivo y delega aquí). Sin `categories` valida solo la jerarquía; no
    busca ningún archivo. Lo usan también las instantáneas del maestro.

    `tipo_entidad` se valida si viene, pero no se exige al cargar: las
    instantáneas congeladas antes del campo no lo traen y tienen que seguir
    verificándose con su id. Donde sí hace falta —al armar el texto
    financiero de un reactivo que tiene variante de solidez— lo exige
    `_texto_de`, antes de pagar ninguna llamada."""
    por_cat = ({c.category_id: c for c in categories}
               if categories is not None else None)
    brands = []
    for b in filas:
        cats = _categorias_de_la_fila(b)
        missing = [k for k in ("brand_id", "name", "segmento",
                               "riesgo_matching") if not b.get(k)]
        if not cats:
            missing.insert(2, "category_id")
        if missing:
            raise AlphaConfigError(
                f"marca {b.get('brand_id', '?')!r}: faltan campos {missing}")
        tipo_entidad = b.get("tipo_entidad") or ""
        if tipo_entidad and tipo_entidad not in TIPOS_ENTIDAD:
            raise AlphaConfigError(
                f"marca {b['brand_id']!r}: tipo_entidad inválido "
                f"{tipo_entidad!r} (esperado uno de {TIPOS_ENTIDAD})")
        cats = _ordenar_categorias(cats, por_cat)
        brands.append(Brand(
            brand_id=b["brand_id"], name=b["name"],
            aliases=list(b.get("aliases") or []),
            category_id=cats[0], categorias_extra=tuple(cats[1:]),
            segmento=b["segmento"], tipo_entidad=tipo_entidad,
            grupo=b.get("grupo"), riesgo_matching=b["riesgo_matching"],
            marca_madre=_madre_de_la_fila(b),
        ))
    ids = [b.brand_id for b in brands]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise AlphaConfigError(f"brand_id duplicado en brands.alpha.yaml: {dupes}")
    if categories is not None:
        validar_universo(brands, categories)
    else:
        validar_jerarquia(brands)
    return brands


def load_alpha_categories(path: Path) -> list[Category]:
    """Carga `categories.alpha.yaml`. Estricto: exige las CUATRO formas
    gramaticales y un `sujeto` válido.

    Excepción: una categoría con `especial: grupos` («Grupos o Holdings»,
    ver arriba) solo exige `category_id` y `name`, porque por ella nunca se
    pregunta. Puede haber a lo más una."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return parse_alpha_categories(data["categories"])


@dataclass(frozen=True)
class CategoriaRetirada:
    """Una categoría que existió en una medición anterior y ya no se
    pregunta (bloque `categorias_retiradas:` de `categories.alpha.yaml`).

    No es una `Category`: no genera preguntas, no entra al universo ni a la
    huella, y ninguna marca puede apuntarle. Existe para que las filas
    viejas que todavía la traen se puedan nombrar y para dejar escrita su
    correspondencia con las categorías vigentes (`reemplazada_por`)."""
    category_id: str
    name: str
    reemplazada_por: tuple[str, ...]


def load_categorias_retiradas(path: Path) -> list[CategoriaRetirada]:
    """Carga `categorias_retiradas:` de `categories.alpha.yaml`. Estricto:
    exige id, nombre y al menos un reemplazo; un id retirado no puede
    seguir vigente, y cada reemplazo tiene que ser una categoría vigente."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    vigentes = {c.category_id for c in parse_alpha_categories(data["categories"])}
    retiradas = []
    for r in data.get("categorias_retiradas") or []:
        reemplazos = tuple(r.get("reemplazada_por") or ())
        faltan = [k for k, v in (("category_id", r.get("category_id")),
                                 ("name", r.get("name")),
                                 ("reemplazada_por", reemplazos)) if not v]
        if faltan:
            raise AlphaConfigError(
                f"categoría retirada {r.get('category_id', '?')!r}: faltan "
                f"campos {faltan}")
        if r["category_id"] in vigentes:
            raise AlphaConfigError(
                f"categoría retirada {r['category_id']!r} sigue declarada en "
                f"`categories:`; un id retirado no se reutiliza")
        desconocidos = sorted(set(reemplazos) - vigentes)
        if desconocidos:
            raise AlphaConfigError(
                f"categoría retirada {r['category_id']!r}: reemplazada_por "
                f"nombra categorías que no existen: {desconocidos}")
        retiradas.append(CategoriaRetirada(
            category_id=r["category_id"], name=r["name"],
            reemplazada_por=reemplazos))
    ids = [r.category_id for r in retiradas]
    if len(ids) != len(set(ids)):
        raise AlphaConfigError(
            f"categoría retirada duplicada: "
            f"{sorted({i for i in ids if ids.count(i) > 1})}")
    return retiradas


def parse_alpha_categories(filas: list[dict]) -> list[Category]:
    """Las categorías de unas filas con la forma de `categories.alpha.yaml`,
    con las mismas exigencias que `load_alpha_categories` (que lee el archivo
    y delega aquí)."""
    forms = ("phrase_plural_art", "phrase_singular_indef",
             "phrase_singular_def", "phrase_plural_simple")
    categories = []
    for c in filas:
        especial = c.get("especial")
        if especial is not None:
            if especial not in CATEGORIAS_ESPECIALES:
                raise AlphaConfigError(
                    f"categoría {c.get('category_id', '?')!r}: `especial` "
                    f"inválido {especial!r} (esperado uno de "
                    f"{CATEGORIAS_ESPECIALES})")
            missing = [k for k in ("category_id", "name") if not c.get(k)]
            if missing:
                raise AlphaConfigError(
                    f"categoría {c.get('category_id', '?')!r}: faltan campos "
                    f"{missing}")
            categories.append(Category(
                category_id=c["category_id"], name=c["name"],
                especial=especial))
            continue
        missing = [k for k in ("category_id", "name", "tipo_consumo", "sujeto",
                               *forms) if not c.get(k)]
        if missing:
            raise AlphaConfigError(
                f"categoría {c.get('category_id', '?')!r}: faltan campos {missing}")
        if c["sujeto"] not in SUJETOS:
            raise AlphaConfigError(
                f"categoría {c['category_id']!r}: sujeto inválido "
                f"{c['sujeto']!r} (esperado uno de {SUJETOS})")
        categories.append(Category(
            category_id=c["category_id"], name=c["name"],
            tipo_consumo=c["tipo_consumo"], sujeto=c["sujeto"],
            verbo_consumo=c.get("verbo_consumo"),
            clausula_comparacion=c.get("clausula_comparacion"),
            regulador=c.get("regulador"),
            phrase_plural_art=c["phrase_plural_art"],
            phrase_singular_indef=c["phrase_singular_indef"],
            phrase_singular_def=c["phrase_singular_def"],
            phrase_plural_simple=c["phrase_plural_simple"],
            reactivos_omitidos=tuple(c.get("reactivos_omitidos") or ()),
        ))
    ids = [c.category_id for c in categories]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise AlphaConfigError(
            f"category_id duplicado en categories.alpha.yaml: {dupes}")
    grupos = [c.category_id for c in categories if c.es_grupos]
    if len(grupos) > 1:
        raise AlphaConfigError(
            f"hay más de una categoría `especial: {ESPECIAL_GRUPOS}`: {grupos}; "
            f"«Grupos o Holdings» es una sola")
    return categories


NIVELES = ("brand", "category")
ZONAS = ("publica", "privada")


def load_dimensiones_indice(path: Path) -> list[DimensionIndice]:
    """Las 7 dimensiones del índice, desde el bloque `dimensiones:` del YAML."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not data.get("dimensiones"):
        raise AlphaConfigError(
            "reactivos.alpha.yaml no declara el bloque `dimensiones:` — es la "
            "fuente única del mapa reactivo -> dimensión del índice")
    dims = []
    for d in data["dimensiones"]:
        faltan = [k for k in ("id", "orden", "nombre", "nivel", "zona")
                  if d.get(k) is None]
        if faltan:
            raise AlphaConfigError(
                f"dimensión {d.get('id', '?')!r}: faltan campos {faltan}")
        if d["nivel"] not in NIVELES:
            raise AlphaConfigError(
                f"dimensión {d['id']!r}: nivel inválido {d['nivel']!r}")
        if d["zona"] not in ZONAS:
            raise AlphaConfigError(
                f"dimensión {d['id']!r}: zona inválida {d['zona']!r}")
        dims.append(DimensionIndice(
            dimension_id=d["id"], orden=int(d["orden"]), nombre=d["nombre"],
            nivel=d["nivel"], zona=d["zona"]))
    ids = [d.dimension_id for d in dims]
    if len(ids) != len(set(ids)):
        raise AlphaConfigError(
            f"id de dimensión duplicado: "
            f"{sorted({i for i in ids if ids.count(i) > 1})}")
    ordenes = sorted(d.orden for d in dims)
    if ordenes != list(range(1, len(dims) + 1)):
        raise AlphaConfigError(
            f"`orden` de las dimensiones tiene que ser 1..{len(dims)} sin "
            f"saltos ni repetidos; vino {ordenes}")
    return sorted(dims, key=lambda d: d.orden)


def load_reactivos(path: Path) -> list[Reactivo]:
    """Carga `reactivos.alpha.yaml`. Solo los reactivos ACTIVOS: uno con
    `activo: false` se salta (4.2 está comentado en el YAML, pero la guarda
    se queda para cuando se descomente)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    declarados = tuple(data.get("registros") or REGISTROS)
    if declarados != REGISTROS:
        raise AlphaConfigError(
            f"registros del YAML {declarados} != REGISTROS del código "
            f"{REGISTROS} — el código y el dato tienen que declarar lo mismo")
    reactivos = []
    for r in data["reactivos"]:
        if r.get("activo") is False:
            continue
        if r["level"] not in ("brand", "category"):
            raise AlphaConfigError(
                f"reactivo {r['id']!r}: level inválido {r['level']!r}")
        textos = {REGISTRO_BASE: r["texto"]}
        if r.get("registros"):
            for registro in REGISTROS:
                if registro == REGISTRO_BASE:
                    continue
                key = f"texto_{registro}"
                if not r.get(key):
                    raise AlphaConfigError(
                        f"reactivo {r['id']!r} declara registros: true pero "
                        f"no trae {key}")
                textos[registro] = r[key]
        if r.get("texto_b2b") and not r.get("texto_proveedor"):
            # Sin esta guarda, una categoría `sujeto: proveedor` caería al
            # texto de la persona («Si tuviera que elegir una empresa
            # minera…») sin que nada falle: justo lo que el eje vino a
            # corregir.
            raise AlphaConfigError(
                f"reactivo {r['id']!r} trae texto_b2b pero no "
                f"texto_proveedor: las dos variantes del sujeto van juntas")
        if r.get("texto_financiero_sfl") and REGISTRO_FINANCIERO not in textos:
            raise AlphaConfigError(
                f"reactivo {r['id']!r} trae texto_financiero_sfl pero no se "
                f"pregunta en el registro {REGISTRO_FINANCIERO!r} "
                f"(falta registros: true)")
        reactivos.append(Reactivo(
            reactivo_id=r["id"], dimension=int(r["dimension"]),
            dimension_indice=r["dimension_indice"],
            nombre=r["nombre"], level=r["level"], textos=textos,
            sin_busqueda=bool(r.get("sin_busqueda")),
            texto_b2b=r.get("texto_b2b"),
            texto_proveedor=r.get("texto_proveedor"),
            texto_industria=r.get("texto_industria"),
            texto_financiero_sfl=r.get("texto_financiero_sfl"),
            numero_visible=(str(r["numero"]) if r.get("numero") else None),
        ))
    visibles = [r.numero for r in reactivos]
    if len(visibles) != len(set(visibles)):
        dupes = sorted({n for n in visibles if visibles.count(n) > 1})
        raise AlphaConfigError(f"número visible de reactivo duplicado: {dupes}")
    ids = [r.reactivo_id for r in reactivos]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise AlphaConfigError(f"id de reactivo duplicado: {dupes}")

    # La FK contra `dimensiones:`, en las dos direcciones. Un slug que no
    # existe deja un reactivo fuera del índice; una dimensión sin reactivos
    # deja una columna que nunca se puede calcular. Las dos fallan al cargar.
    dims = {d.dimension_id: d for d in load_dimensiones_indice(path)}
    huerfanos = sorted({r.reactivo_id for r in reactivos
                        if r.dimension_indice not in dims})
    if huerfanos:
        raise AlphaConfigError(
            f"reactivos con `dimension_indice` no declarado en `dimensiones:`: "
            f"{huerfanos}. Slugs válidos: {sorted(dims)}")
    usadas = {r.dimension_indice for r in reactivos}
    vacias = sorted(set(dims) - usadas)
    if vacias:
        raise AlphaConfigError(
            f"dimensiones del índice sin ningún reactivo activo: {vacias}")
    # El nivel de la dimensión y el de sus reactivos tienen que coincidir: una
    # dimensión de categoría alimentada por un reactivo de marca se puntúa
    # sobre el universo equivocado y no hay cómo notarlo después.
    for r in reactivos:
        if r.level != dims[r.dimension_indice].nivel:
            raise AlphaConfigError(
                f"reactivo {r.reactivo_id!r} es level={r.level!r} pero su "
                f"dimensión {r.dimension_indice!r} es "
                f"nivel={dims[r.dimension_indice].nivel!r}")
    return reactivos


def is_omitido(reactivo_id: str, registro: str, category: Category) -> bool:
    """¿La categoría omite esta instancia? Acepta las dos formas que usa el
    YAML: `"4.1"` (el reactivo entero, en todos sus registros) y
    `"4.1-base"` (solo ese registro)."""
    omitidos = category.reactivos_omitidos
    return reactivo_id in omitidos or f"{reactivo_id}-{registro}" in omitidos


def _texto_de(reactivo: Reactivo, registro: str, category: Category,
              brand: Brand | None = None) -> str:
    """El texto que corresponde a (reactivo, registro, categoría, marca).

    Las variantes del sujeto aplican SOLO al registro base: `texto_b2b` si
    la categoría declara `sujeto: empresa`, `texto_proveedor` si declara
    `sujeto: proveedor`. Los otros registros no cambian por sujeto: el
    registro ES el vocabulario del dominio, y "¿conviene trabajar en X?" no
    se vuelve otra pregunta porque el cliente sea una empresa.

    La variante de solidez (`texto_financiero_sfl`) aplica SOLO al registro
    financiero y SOLO a una marca cuyo `tipo_entidad` está en
    TIPOS_ENTIDAD_SOLIDEZ: a una universidad o una mutual no se le pregunta
    por su valorización.
    """
    if registro == REGISTRO_BASE:
        if category.sujeto == "empresa" and reactivo.texto_b2b:
            return reactivo.texto_b2b
        if category.sujeto == "proveedor" and reactivo.texto_proveedor:
            return reactivo.texto_proveedor
        if category.sujeto == "industria" and reactivo.texto_industria:
            return reactivo.texto_industria
    if (registro == REGISTRO_FINANCIERO
            and brand is not None
            and reactivo.texto_financiero_sfl):
        if not brand.tipo_entidad:
            # Sin el tipo no se sabe cuál de los dos textos va: preguntarle
            # a una universidad por su valorización se paga y se guarda sin
            # que nada falle.
            raise AlphaConfigError(
                f"marca {brand.brand_id!r} sin tipo_entidad: el registro "
                f"financiero de {reactivo.reactivo_id} depende de él "
                f"(uno de {TIPOS_ENTIDAD})")
        if brand.tipo_entidad in TIPOS_ENTIDAD_SOLIDEZ:
            return reactivo.texto_financiero_sfl
    return reactivo.textos[registro]


def _placeholders(template: str) -> set[str]:
    from string import Formatter

    return {name for _, name, _, _ in Formatter().parse(template) if name}


def render_reactivo(reactivo: Reactivo, registro: str, category: Category,
                    brand: Brand | None = None) -> str:
    """Sustituye los marcadores del reactivo. ESTRICTO en los dos sentidos:

    - un marcador desconocido es `AlphaConfigError` (no un KeyError críptico
      a mitad de corrida);
    - un marcador cuyo valor es None TAMBIÉN es `AlphaConfigError`. Esto es
      la defensa concreta contra el peor modo de falla de esta batería:
      `"¿Me conviene None Codelco en Chile?"` es una pregunta que se
      envía, se paga, se responde y se guarda sin que nada falle. El caso
      no es hipotético — clubes-futbol y gremios-asociaciones tienen
      `verbo_consumo: null` y omiten `4.1-base`, y esa omisión es lo único
      que impide ese prompt. Minería, acuicultura y forestal tampoco tienen
      verbo, pero son `sujeto: industria` y su 4.1 base no lo usa.
    """
    template = _texto_de(reactivo, registro, category, brand)
    values: dict[str, str | None] = {
        "regulador": category.regulador,
        "verbo_consumo": category.verbo_consumo,
        "clausula_comparacion": category.clausula_comparacion,
        "cat_plural_art": category.phrase_plural_art,
        "cat_singular_indef": category.phrase_singular_indef,
        "cat_singular_def": category.phrase_singular_def,
        "cat_plural_simple": category.phrase_plural_simple,
    }
    if brand is not None:
        values["marca"] = brand.name
    needed = _placeholders(template)
    unknown = needed - set(values)
    if unknown:
        raise AlphaConfigError(
            f"reactivo {reactivo.reactivo_id}/{registro}: marcador(es) sin "
            f"valor conocido {sorted(unknown)} — revisa reactivos.alpha.yaml")
    nulos = sorted(n for n in needed if values[n] is None)
    if nulos:
        raise AlphaConfigError(
            f"reactivo {reactivo.reactivo_id}/{registro} sobre la categoría "
            f"{category.category_id!r}: {nulos} es None, el prompt saldría con "
            f"un hueco. O la categoría define ese campo, o omite la instancia "
            f"en reactivos_omitidos")
    return template.format(**values)


def alpha_prompt_id(reactivo_id: str, registro: str, web_search: bool) -> str:
    """Id de instancia, en el mismo vocabulario que `reactivos_omitidos`:
    `"4.1-base"`, `"3.1-financiero"`, `"3.2-base-nosearch"`.

    Es informativo/legible. La idempotencia NO descansa en él: `reactivo_id`,
    `registro` y `web_search` entran al hash por separado (models.py), de
    modo que alguien que "limpie" este formato mañana no reintroduzca la
    colisión silenciosa que C8 documentó.
    """
    suffix = "" if web_search else "-nosearch"
    return f"{reactivo_id}-{registro}{suffix}"


def _instancias_de_marca(reactivo: Reactivo, category: Category,
                         no_search_capable: bool):
    """Las instancias `(registro, web_search)` que un reactivo de MARCA
    genera sobre una categoría dada. Es la regla de expansión, aislada en un
    solo lugar para que el conteo esperado y la expansión real no puedan
    divergir: `expand_alpha_tasks` y `expected_questions_per_brand` llaman
    los dos a esta función."""
    for registro in reactivo.registros:
        if is_omitido(reactivo.reactivo_id, registro, category):
            continue
        yield registro, True
        # Brazo sin búsqueda: solo registro base, solo en superficies que
        # permiten apagarla. Si la instancia base está omitida, su brazo de
        # control tampoco existe — el `continue` de arriba ya lo garantiza.
        if reactivo.sin_busqueda and registro == REGISTRO_BASE and no_search_capable:
            yield registro, False


def surface_allows_no_search(platform: str, method: str) -> bool:
    return (platform, method) in NO_SEARCH_CAPABLE_SURFACES


def categorias_preguntables(categories: list[Category]) -> list[Category]:
    """Las categorías por las que se pregunta: todas menos la especial
    «Grupos o Holdings»."""
    return [c for c in categories if c.preguntable]


def _verificar_categorias_de_marcas(brands: list[Brand],
                                    by_id: dict[str, Category]) -> None:
    huerfanas = sorted({c for b in brands for c in b.category_ids} - set(by_id))
    if huerfanas:
        raise AlphaConfigError(
            f"marcas con category_id que no existe en categories.alpha.yaml: "
            f"{huerfanas}")


def categorias_de_pregunta(brand: Brand,
                           by_id: dict[str, Category]) -> list[Category]:
    """Las categorías con cuya gramática se hacen las preguntas de MARCA de
    esta marca.

    Nunca la especial: una marca que solo está en «Grupos o Holdings» no
    recibe preguntas. Con `PREGUNTAS_DE_MARCA_POR_CATEGORIA = False` (vigente)
    es a lo más UNA, la principal (primera preguntable del YAML); con True,
    todas las preguntables, en orden."""
    preguntables = [by_id[c] for c in brand.category_ids
                    if by_id[c].preguntable]
    if PREGUNTAS_DE_MARCA_POR_CATEGORIA:
        return preguntables
    return preguntables[:1]


def expected_questions_per_brand(brand: Brand, category: Category,
                                 reactivos: list[Reactivo], *,
                                 no_search_capable: bool) -> int:
    """Cuántas preguntas espera ESTA marca en UNA superficie, con n_runs=1,
    con la gramática de `category`. Una categoría no preguntable da 0.

    Con los datos de hoy: 13 en una superficie sin brazo de control, 12 en
    las 2 categorías que omiten `4.1-base`; +3 donde la búsqueda se puede
    apagar. El número no está escrito en ninguna parte: sale del YAML, así
    que si mañana cambian las omisiones, el esperado se mueve solo.

    El total de la marca en todas sus categorías lo suma
    `expected_alpha_counts` sobre `categorias_de_pregunta`."""
    if not category.preguntable:
        return 0
    return sum(
        1
        for reactivo in reactivos if reactivo.level == "brand"
        for _ in _instancias_de_marca(reactivo, category, no_search_capable)
    )


def expected_questions_per_category(category: Category,
                                    reactivos: list[Reactivo]) -> int:
    """Cuántas preguntas espera ESTA categoría en UNA superficie, n_runs=1.
    Los reactivos de categoría corren solo en registro base. La categoría
    especial «Grupos o Holdings» da 0."""
    if not category.preguntable:
        return 0
    return sum(
        1
        for reactivo in reactivos if reactivo.level == "category"
        if not is_omitido(reactivo.reactivo_id, REGISTRO_BASE, category)
    )


def expected_alpha_counts(brands: list[Brand], categories: list[Category],
                          reactivos: list[Reactivo], *,
                          no_search_capable: bool) -> dict:
    """Declaración de lo que la corrida espera en UNA superficie, n_runs=1.

    Devuelve `per_brand` (brand_id → preguntas), `per_category`, y los
    totales. Es lo que el job imprime al arrancar y contrasta al cerrar.

    La categoría especial «Grupos o Holdings» no aparece en `per_category`;
    una marca que solo está en ella aparece en `per_brand` con 0.
    """
    by_id = {c.category_id: c for c in categories}
    _verificar_categorias_de_marcas(brands, by_id)
    per_brand = {
        b.brand_id: sum(
            expected_questions_per_brand(
                b, category, reactivos, no_search_capable=no_search_capable)
            for category in categorias_de_pregunta(b, by_id))
        for b in brands
    }
    per_category = {
        c.category_id: expected_questions_per_category(c, reactivos)
        for c in categorias_preguntables(categories)
    }
    return {
        "per_brand": per_brand,
        "per_category": per_category,
        "brand_total": sum(per_brand.values()),
        "category_total": sum(per_category.values()),
        "total": sum(per_brand.values()) + sum(per_category.values()),
    }


def expand_alpha_tasks(
    config: RunConfig,
    brands: list[Brand],
    categories: list[Category],
    reactivos: list[Reactivo],
) -> list[HarvestTask]:
    """Expande la batería Alpha a tareas.

    Reglas (todas verificables contra los YAML, ver tests/test_alpha_config.py):

    1. Reactivos de categoría (1.1–1.4): una tarea por categoría, solo
       registro base.
    2. Reactivos de marca: una tarea por marca. Los que declaran
       `registros: true` (2.1, 3.1, 4.1) se expanden a los 3 registros; el
       resto solo base.
    3. Si la categoría declara `sujeto: empresa` (o `proveedor`), el
       registro BASE de los reactivos que la declaran usa `texto_b2b` (o
       `texto_proveedor`); el registro FINANCIERO de una marca de
       TIPOS_ENTIDAD_SOLIDEZ usa `texto_financiero_sfl`. Cambian el texto,
       nunca el número de tareas.
    4. Si `"<id>"` o `"<id>-<registro>"` está en `reactivos_omitidos` de la
       categoría, esa tarea no se genera.
    5. Los reactivos con `sin_busqueda: true` (3.1, 3.2, 3.3) generan ADEMÁS
       una tarea con `web_search=False`, solo en registro base y solo en las
       superficies que permiten apagar la búsqueda.

    6. La categoría especial «Grupos o Holdings» no genera tareas de
       categoría, y una marca solo pregunta con la gramática de sus
       categorías preguntables (`categorias_de_pregunta`): una marca que
       solo está en la especial no genera ninguna tarea.

    Regla C1 (sin cambios): en tareas de marca `category_id` es null — la
    categoría de la marca vive en brands.alpha.yaml, no en `raw_responses`.
    Solo con `PREGUNTAS_DE_MARCA_POR_CATEGORIA = True` (no vigente) la
    tarea de marca lleva su `category_id`, para que dos categorías de una
    misma marca no colapsen en el mismo `response_id`.
    """
    by_id = {c.category_id: c for c in categories}
    _verificar_categorias_de_marcas(brands, by_id)
    preguntables = categorias_preguntables(categories)
    cat_reactivos = [r for r in reactivos if r.level == "category"]
    brand_reactivos = [r for r in reactivos if r.level == "brand"]

    tasks: list[HarvestTask] = []
    for method in config.methods:
        locale = "none" if method == "scraped" else config.api_locale
        for platform in config.platforms:
            no_search_capable = surface_allows_no_search(platform, method)

            def emit(reactivo, registro, web_search, *, brand, category, level):
                text = render_reactivo(reactivo, registro, category, brand)
                for run_index in range(1, config.n_runs + 1):
                    tasks.append(HarvestTask(
                        run_id=config.run_id, method=method, platform=platform,
                        locale=locale, level=level,
                        brand_id=brand.brand_id if brand else None,
                        category_id=(category.category_id
                                     if level == "category"
                                     or PREGUNTAS_DE_MARCA_POR_CATEGORIA
                                     else None),
                        prompt_id=alpha_prompt_id(
                            reactivo.reactivo_id, registro, web_search),
                        prompt_text=text, run_index=run_index,
                        reactivo_id=reactivo.reactivo_id,
                        dimension=reactivo.dimension, registro=registro,
                        web_search=web_search,
                    ))

            for reactivo in cat_reactivos:
                for category in preguntables:
                    if is_omitido(reactivo.reactivo_id, REGISTRO_BASE, category):
                        continue
                    emit(reactivo, REGISTRO_BASE, True,
                         brand=None, category=category, level="category")

            for reactivo in brand_reactivos:
                for brand in brands:
                    for category in categorias_de_pregunta(brand, by_id):
                        for registro, web_search in _instancias_de_marca(
                                reactivo, category, no_search_capable):
                            emit(reactivo, registro, web_search,
                                 brand=brand, category=category, level="brand")
    return tasks


class AlphaCountMismatch(SystemExit):
    """El total cosechado no cuadra con lo declarado.

    POR QUÉ ESTO EXISTE Y POR QUÉ FALLA FUERTE: una pregunta omitida a
    propósito (`reactivos_omitidos`) y una fila perdida por un bug se ven
    IDÉNTICAS aguas abajo — las dos son, simplemente, una marca con menos
    respuestas de las que otra marca tiene. Sin esta defensa mediríamos de
    menos en silencio y el informe saldría con el número equivocado sin que
    nada se viera roto. Hereda de SystemExit para que un job que no la
    capture termine con el mensaje completo en vez de imprimir un resumen
    que miente.
    """


#: Brazos de búsqueda que `verify_alpha_counts` sabe verificar.
BRAZOS_VERIFICABLES = ("ambos", "con", "sin")


def _expected_del_brazo(brands: list[Brand], categories: list[Category],
                        reactivos: list[Reactivo], *, no_search_capable: bool,
                        brazos: str) -> dict:
    """Lo que UNA superficie espera, restringido al brazo que se corrió.

    `expected_alpha_counts` siempre describe la superficie COMPLETA. Cuando
    la corrida despachó un solo brazo a propósito (`BRAZOS` en alpha_job),
    eso deja de ser el esperado correcto y hay que quedarse con la parte que
    ese brazo aporta.

    Se deriva por DIFERENCIA entre los dos esperados en vez de reimplementar
    la regla de expansión: `_instancias_de_marca` sigue siendo el único
    lugar donde vive: 'con' es exactamente la superficie sin brazo de
    control, y 'sin' es lo que el brazo de control le agrega encima.
    """
    completo = expected_alpha_counts(
        brands, categories, reactivos, no_search_capable=no_search_capable)
    if brazos == "ambos":
        return completo
    solo_con_busqueda = expected_alpha_counts(
        brands, categories, reactivos, no_search_capable=False)
    if brazos == "con":
        return solo_con_busqueda
    # 'sin': lo que agrega el brazo de control. En una superficie que no lo
    # permite, `completo` == `solo_con_busqueda` y esto da 0 en todo, que es
    # la respuesta correcta: ahí el control no existe.
    per_brand = {
        brand_id: total - solo_con_busqueda["per_brand"][brand_id]
        for brand_id, total in completo["per_brand"].items()
    }
    # Los reactivos de categoría no tienen brazo de control: el control solo
    # se emite en `_instancias_de_marca`, que es de nivel marca.
    per_category = {c.category_id: 0 for c in categorias_preguntables(categories)}
    return {
        "per_brand": per_brand,
        "per_category": per_category,
        "brand_total": sum(per_brand.values()),
        "category_total": 0,
        "total": sum(per_brand.values()),
    }


def verify_alpha_counts(rows: list[dict], brands: list[Brand],
                        categories: list[Category], reactivos: list[Reactivo],
                        *, n_runs: int, max_detalle: int = 10,
                        brazos: str = "ambos") -> dict:
    """Contrasta las filas REALMENTE cosechadas contra lo declarado, por
    superficie y por marca. Lanza `AlphaCountMismatch` si algo no cuadra.

    Se cuentan FILAS CONSTRUIDAS, no filas insertadas en BigQuery: el MERGE
    es idempotente a propósito, así que un reproceso legítimo inserta 0 y
    `bq_inserted` no sirve como chequeo de cobertura. Lo que este chequeo
    afirma es "se preguntó todo lo que había que preguntar", no "todo
    respondió bien" — una fila `status='error'` cuenta, porque la pregunta
    se hizo; el que no responde se ve en los contadores del resumen.

    `brazos` ('ambos' por default) restringe el esperado al brazo de
    búsqueda que la corrida despachó, para las corridas de un solo brazo
    (`BRAZOS` en alpha_job — existe para correr un brazo cuando el otro está
    bloqueado por cuota de la superficie). Con el default el comportamiento
    es idéntico al de siempre, y esa es la garantía que importa: una corrida
    normal no puede perder cobertura por culpa de este parámetro.

    NO afloja nada: con un solo brazo se sigue verificando marca por marca y
    categoría por categoría, solo que contra lo que ESE brazo declaró. Lo
    que este chequeo no puede afirmar en ese caso es algo que ninguna
    verificación podría —que el otro brazo esté completo—, y por eso la
    corrida rotula en su resumen qué brazo corrió.
    """
    if brazos not in BRAZOS_VERIFICABLES:
        raise ValueError(
            f"brazos={brazos!r} no es válido: {list(BRAZOS_VERIFICABLES)}")
    by_id = {c.category_id: c for c in categories}
    brand_cat = {b.brand_id: b.category_id for b in brands}

    observed_surface: dict[tuple[str, str], int] = {}
    observed_brand: dict[tuple[str, str, str], int] = {}
    observed_category: dict[tuple[str, str, str], int] = {}
    desconocidas: set[str] = set()
    for row in rows:
        surface = (row["platform"], row["method"])
        observed_surface[surface] = observed_surface.get(surface, 0) + 1
        if row["level"] == "brand":
            brand_id = row["brand_id"]
            if brand_id not in brand_cat:
                desconocidas.add(brand_id)
                continue
            key = (*surface, brand_id)
            observed_brand[key] = observed_brand.get(key, 0) + 1
        else:
            key = (*surface, row["category_id"])
            observed_category[key] = observed_category.get(key, 0) + 1

    problemas: list[str] = []
    if desconocidas:
        problemas.append(
            f"filas con brand_id que no existe en brands.alpha.yaml: "
            f"{sorted(desconocidas)[:max_detalle]}")

    resumen: dict[str, dict] = {}
    for surface in sorted(observed_surface):
        platform, method = surface
        expected = _expected_del_brazo(
            brands, categories, reactivos,
            no_search_capable=surface_allows_no_search(platform, method),
            brazos=brazos)
        esperado_total = expected["total"] * n_runs
        real_total = observed_surface[surface]
        resumen[f"{platform}/{method}"] = {
            "esperado": esperado_total, "real": real_total}
        if esperado_total != real_total:
            problemas.append(
                f"{platform}/{method}: esperadas {esperado_total} preguntas, "
                f"cosechadas {real_total} (faltan {esperado_total - real_total})")
        faltantes = []
        for brand_id, per in expected["per_brand"].items():
            real = observed_brand.get((platform, method, brand_id), 0)
            if real != per * n_runs:
                faltantes.append(f"{brand_id}: esperadas {per * n_runs}, reales {real}")
        for category_id, per in expected["per_category"].items():
            real = observed_category.get((platform, method, category_id), 0)
            if real != per * n_runs:
                faltantes.append(
                    f"categoría {category_id}: esperadas {per * n_runs}, reales {real}")
        if faltantes:
            extra = (f" (+{len(faltantes) - max_detalle} más)"
                     if len(faltantes) > max_detalle else "")
            problemas.append(
                f"{platform}/{method}: {len(faltantes)} sujeto(s) con conteo "
                f"distinto al declarado: {faltantes[:max_detalle]}{extra}")

    if problemas:
        raise AlphaCountMismatch(
            "Verificación de conteo Alpha FALLIDA — la corrida NO midió lo que "
            "declaró medir. Una omisión deliberada y una fila perdida por un "
            "bug son indistinguibles aguas abajo, por eso esto aborta en vez "
            "de advertir:\n  - " + "\n  - ".join(problemas))
    return resumen


def expected_registros_histogram(brands: list[Brand], categories: list[Category],
                                 reactivos: list[Reactivo]) -> dict[str, dict[int, int]]:
    """Por reactivo de marca con más de un registro: cuántas marcas terminan
    con cuántos registros distintos. Ej. hoy, para `4.1`: `{3: 409, 2: 14}`
    — 14 marcas pierden el registro base por `reactivos_omitidos`.

    Es lo que el checkpoint de integridad contrasta contra el histograma que
    BigQuery devuelve. Solo cuenta el brazo CON búsqueda: el brazo de
    control repite el registro base y no agrega registros distintos, así que
    `no_search_capable` no cambia este histograma (hay un test que lo fija).

    `brands` es el subconjunto YA DESPACHADO, no el universo: el troceo
    despacha marcas enteras, así que a mitad del barrido este histograma
    sigue siendo exacto sobre lo despachado.
    """
    by_id = {c.category_id: c for c in categories}
    histograma: dict[str, dict[int, int]] = {}
    for reactivo in reactivos:
        if reactivo.level != "brand" or len(reactivo.registros) <= 1:
            continue
        for brand in brands:
            # Registros DISTINTOS de la marca: con varias categorías de
            # pregunta, la unión de los que cada una no omite. Una marca
            # solo en «Grupos o Holdings» no tiene ninguno y no aparece.
            n = len({registro
                     for category in categorias_de_pregunta(brand, by_id)
                     for registro in reactivo.registros
                     if not is_omitido(reactivo.reactivo_id, registro, category)})
            if n == 0:
                continue          # el reactivo entero omitido: no hay fila
            por_reactivo = histograma.setdefault(reactivo.reactivo_id, {})
            por_reactivo[n] = por_reactivo.get(n, 0) + 1
    return histograma
