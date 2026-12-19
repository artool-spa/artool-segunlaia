"""El universo DECLARADO de la batería Alpha: lo que se espera medir.

Esta capa solo lee los YAML (`data/*.alpha.yaml`). No toca BigQuery. Es la
mitad "esperada" del contrato; la mitad "observada" vive en `store.py` y las
dos se juntan recién en `coverage.py`.

Regla de oro: **ningún conteo esperado se escribe a mano acá.** Todo sale de
`segunlaia.config`, que es la misma función que usa el job de T1 para
declarar lo que va a cosechar. Si mañana cambian las omisiones de una
categoría, la maqueta se mueve sola y no hay un segundo número que alguien
tenga que acordarse de actualizar.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable
from functools import lru_cache
from pathlib import Path

from segunlaia.api import rotulo_del_indice
from segunlaia.config import (
    DATA_DIR,
    REGISTRO_BASE,
    REGISTROS,
    Brand,
    Category,
    Reactivo,
    alpha_prompt_id,
    categorias_de_pregunta,
    categorias_preguntables,
    expected_alpha_counts,
    expected_questions_per_brand,
    expected_questions_per_category,
    is_omitido,
    load_alpha_brands,
    load_alpha_categories,
    load_reactivos,
    render_reactivo,
    surface_allows_no_search,
)

# Dependencia deliberada de un helper "privado" de T1. Su propio docstring
# dice que la regla de expansión vive "aislada en un solo lugar para que el
# conteo esperado y la expansión real no puedan divergir" — reimplementarla
# acá sería crear justamente esa divergencia. El import falla ruidosamente
# si T1 lo renombra, y `test_universe.py::TestExpansionContraConfig` pinea
# nuestro uso contra la función PÚBLICA `expected_questions_per_brand`, que
# es la autoridad sobre el número.
from dataclasses import replace as _dc_replace

from segunlaia.config import _instancias_de_marca  # noqa: PLC2701


@dataclass(frozen=True)
class Surface:
    """Una superficie: una vía concreta por la que alguien llega a una IA.

    No son intercambiables y no todas tienen las mismas capacidades — por eso
    `brazo_sin_busqueda` es un atributo de la superficie y no una opción de
    la corrida.
    """
    platform: str
    method: str
    label: str
    descripcion: str
    nota: str | None = None
    # ¿El proveedor publica QUÉ MODELO respalda esta superficie?
    #
    # Es una capacidad de la superficie, igual que `brazo_sin_busqueda`, y por
    # eso se declara acá en vez de adivinarse del valor capturado. La
    # alternativa —un clasificador que decida si un string "parece" un
    # modelo— fallaría en silencio con el primer nombre raro, y fallaría
    # justo hacia el lado malo: mostrando una vía de captura como si fuera un
    # modelo. Cuando es False, `platform_detail` sigue siendo un dato útil
    # (dice CÓMO se capturó), pero no es la respuesta a "qué modelo contestó".
    expone_modelo: bool = True
    motivo_sin_modelo: str | None = None
    # POR QUÉ esta superficie no tiene brazo sin búsqueda.
    #
    # El QUÉ ya lo responde `brazo_sin_busqueda`, derivado de `config`. Este
    # campo es el PORQUÉ, y va aparte por la misma razón que
    # `motivo_sin_modelo`: tres superficies llegan a `False` por causas
    # distintas y colapsarlas en un único "no aplica" pierde justo lo que
    # el lector necesita.
    #
    # - perplexity: el PRODUCTO no lo ofrece (Sonar no tiene modo memoria).
    # - google_ai_mode: la búsqueda ES la superficie; no hay qué apagar.
    # - copilot: la VÍA DE CAPTURA no lo permite — los actores de scraping
    #   no exponen configuración. Podría existir en el producto y aun así no
    #   ser medible por acá.
    #
    # Antes esto vivía suelto en `nota`, que es un campo de propósito
    # general: gemini lo usa para hablar de su cuota de grounding, que no
    # tiene nada que ver con el brazo. Un campo compartido por dos conceptos
    # deja al front sin forma de saber cuál está leyendo.
    motivo_sin_brazo: str | None = None

    @property
    def brazo_sin_busqueda(self) -> bool:
        """¿Esta superficie permite APAGAR la búsqueda web? Se pregunta a
        `config.surface_allows_no_search`, no a una lista local: la
        capacidad es de los providers, no de esta maqueta."""
        return surface_allows_no_search(self.platform, self.method)


# Las 6 superficies de la medición.
#
# OJO CON EL `method`: cinco son `api` y `copilot` es `scraped`. El par
# (platform, method) es la identidad de una superficie, no el `platform`
# solo. `copilot/api` NO EXISTE, así que iterar las plataformas asumiendo
# `api` inventa una superficie que nadie midió — es la conflación que
# `models.PLATFORMS` advierte en su comentario, y que ya fosilizó un total
# en un test del otro lado.
#
# Esta tabla es la única fuente de la maqueta: NO se deriva de
# `models.PLATFORMS` (los valores legales de la columna) ni de
# `alpha_job.DEFAULT_PLATFORMS` (el set de la rutina, que excluye copilot
# por ser scraped). Las tres listas responden preguntas distintas.
SURFACES: tuple[Surface, ...] = (
    Surface(
        "chatgpt", "api", "ChatGPT",
        "OpenAI, API oficial. Búsqueda web forzada.",
    ),
    Surface(
        "claude", "api", "Claude",
        "Anthropic Sonnet, API oficial.",
    ),
    Surface(
        "gemini", "api", "Gemini",
        "Google, API oficial. La búsqueda va OFRECIDA, no forzada.",
        nota=(
            "El brazo con búsqueda está topado por la cuota diaria de "
            "grounding (1.500 llamadas/día). Se diseña asumiendo cobertura "
            "parcial declarada, no una superficie completa."
        ),
    ),
    Surface(
        "google_ai_mode", "api", "Google AI Mode",
        "El modo IA del buscador de Google, vía SerpApi.",
        nota="La búsqueda ES la superficie: no hay interruptor que apagar.",
        motivo_sin_brazo=(
            "No hay nada que apagar: la búsqueda ES la superficie. Sin "
            "búsqueda no queda un modo memoria, queda otra cosa."
        ),
        expone_modelo=False,
        motivo_sin_modelo=(
            "Google no publica qué modelo respalda el modo IA de su buscador. "
            "Lo que se captura es la vía de acceso, no el modelo."
        ),
    ),
    Surface(
        "perplexity", "api", "Perplexity",
        "Perplexity Sonar, API oficial.",
        nota="Sonar no tiene modo memoria: no existe brazo sin búsqueda.",
        motivo_sin_brazo=(
            "El producto no lo ofrece: Sonar no tiene modo memoria. La "
            "búsqueda no se puede apagar del lado de Perplexity."
        ),
    ),
    Surface(
        "copilot", "scraped", "Copilot",
        "Microsoft Copilot, capturado por scraping (actor de Apify).",
        nota=(
            "Primera superficie scraped de la medición: no hay API oficial "
            "detrás, sino un actor que recorre la interfaz. Lo que se "
            "captura es lo que ve un usuario, no lo que devuelve un endpoint."
        ),
        motivo_sin_brazo=(
            "La vía de captura no lo permite: los actores de scraping no "
            "exponen la configuración de la superficie. Es distinto del "
            "caso de Perplexity — allá el producto no ofrece el modo; aquí "
            "podría existir y aun así no ser medible por este camino."
        ),
        expone_modelo=False,
        motivo_sin_modelo=(
            "Microsoft no publica qué modelo respalda cada respuesta de "
            "Copilot, y lo que queda registrado es el actor de scraping con "
            "su versión (`apify/microsoft-copilot-search-scraper@0.0.52`). "
            "Eso dice CÓMO se capturó, no QUÉ modelo contestó: mostrarlo "
            "como modelo sería el mismo error que leer `serpapi/...` como "
            "si fuera uno."
        ),
    ),
)

SURFACES_BY_PLATFORM = {s.platform: s for s in SURFACES}

# Estados de una celda de la matriz reactivo × superficie. `omitido` y
# `no_aplica` son de PRIMERA CLASE y distintos de `faltante`: una pregunta
# que nunca se iba a hacer y una fila que se perdió se ven idénticas aguas
# abajo si se las colapsa (es el mismo argumento de `verify_alpha_counts`).
CELDA_OK = "ok"
CELDA_ERROR = "error"
CELDA_EMPTY = "empty"
CELDA_FALTANTE = "faltante"
CELDA_OMITIDO = "omitido"
CELDA_NO_APLICA = "no_aplica"
# CONCEPTO DECLARADO, NO ESTADO EMITIDO.
#
# Se preguntó, se pagó, y quedó fuera del alcance analítico por decisión.
# Ninguno de los otros tres lo cubriría: `omitido` mentiría sobre lo que se
# gastó, `faltante` sobre lo que se midió, y `no_aplica` inventaría una
# limitación técnica donde hubo una decisión.
#
# NO se pinta: un registro fuera del YAML
# sale del universo y no genera celda. La constante se conserva con su
# razonamiento para que, el día que alguien quiera mostrarlo, el análisis ya
# esté hecho — pero ninguna función la emite hoy, y eso es deliberado.
CELDA_EXCLUIDO = "excluido"

MOTIVO_OMISION = (
    "La categoría no tiene un consumidor que elija la marca: ahí decide un "
    "inversionista o un postulante, y esos ya están cubiertos por los "
    "registros financiero y laboral."
)


@dataclass(frozen=True)
class Instancia:
    """Una pregunta concreta que se espera de una marca en una superficie."""
    reactivo_id: str
    dimension: int
    registro: str
    web_search: bool

    @property
    def prompt_id(self) -> str:
        return alpha_prompt_id(self.reactivo_id, self.registro, self.web_search)


class Universe:
    """El universo Alpha cargado de los YAML, con los derivados que la
    maqueta necesita. Inmutable en la práctica: se construye una vez."""

    def __init__(self, data_dir: Path | None = None):
        d = Path(data_dir) if data_dir is not None else DATA_DIR
        self.brands: list[Brand] = load_alpha_brands(d / "brands.alpha.yaml")
        self.categories: list[Category] = load_alpha_categories(
            d / "categories.alpha.yaml")
        self.reactivos: list[Reactivo] = load_reactivos(d / "reactivos.alpha.yaml")

        self.brands_by_id = {b.brand_id: b for b in self.brands}
        self.categories_by_id = {c.category_id: c for c in self.categories}
        self.reactivos_by_id = {r.reactivo_id: r for r in self.reactivos}

        # Una marca figura en CADA categoría que declara (`category_ids`,
        # marcas multicategoría), no solo en la principal.
        self._brands_by_category: dict[str, list[Brand]] = {}
        for b in self.brands:
            for cid in b.category_ids:
                self._brands_by_category.setdefault(cid, []).append(b)

        # Las categorías por las que se pregunta: la especial «Grupos o
        # Holdings» existe como categoría, pero no genera preguntas.
        # Sale de config; la maqueta no decide cuál es.
        self.categorias_preguntables: list[Category] = categorias_preguntables(
            self.categories)

        self._relations = _build_relations(self.brands)

    # --- categoría de una marca -------------------------------------------

    def category_of(self, brand: Brand) -> Category:
        """La categoría PRINCIPAL de la marca (`brand.category_id`)."""
        return self.categories_by_id[brand.category_id]

    def categorias_de_pregunta(self, brand: Brand) -> list[Category]:
        """Las categorías con cuya gramática se preguntan las preguntas de
        MARCA de esta marca. Es `config.categorias_de_pregunta`, sin copia:
        vacía para una madre que solo está en «Grupos o Holdings», y una sola
        (la principal) para el resto, aunque la marca tenga varias."""
        return categorias_de_pregunta(brand, self.categories_by_id)

    def brands_in_category(self, category_id: str) -> list[Brand]:
        """Las marcas que DECLARAN esta categoría, sea principal o no."""
        return self._brands_by_category.get(category_id, [])

    def brands_que_preguntan_en(self, category_id: str) -> list[Brand]:
        """De las que la declaran, las que se preguntan CON su gramática. Una
        marca con dos categorías aparece en las dos listas, pero sus
        preguntas de marca van una sola vez: ofrecer su prompt con
        la gramática de la secundaria mostraría una pregunta que nadie envía."""
        return [b for b in self.brands_in_category(category_id)
                if any(c.category_id == category_id
                       for c in self.categorias_de_pregunta(b))]

    # --- expansión esperada ------------------------------------------------

    def instancias_de_marca(self, brand: Brand, surface: Surface) -> list[Instancia]:
        """Las preguntas que ESTA marca genera en ESTA superficie, n_runs=1.

        Delega la regla de expansión en `config._instancias_de_marca` a
        propósito (ver comentario del import).
        """
        out: list[Instancia] = []
        for category in self.categorias_de_pregunta(brand):
            for r in self.reactivos:
                if r.level != "brand":
                    continue
                for registro, web_search in _instancias_de_marca(
                    r, category, surface.brazo_sin_busqueda
                ):
                    out.append(Instancia(
                        r.reactivo_id, r.dimension, registro, web_search))
        return out

    def registros_activos(self) -> list[str]:
        """Los registros que el YAML declara hoy.

        DERIVADO de los reactivos cargados, no de una lista en el código: el
        día que se retire o se reincorpore uno, esto se mueve solo.
        """
        from segunlaia.config import REGISTROS

        vivos = {x for r in self.reactivos for x in r.registros}
        return [r for r in REGISTROS if r in vivos]

    def registros_excluidos(self, observados: Iterable[str]) -> list[str]:
        """Los que están en la tabla y ya no en el YAML.

        La resta es la definición entera: no hay ningún nombre de registro
        escrito acá.
        """
        activos = set(self.registros_activos())
        return sorted({r for r in observados if r and r not in activos})

    def usa_b2b(self, category: Category) -> bool:
        """¿El registro BASE de 4.1 usa `texto_b2b` en esta categoría?

        C9 regla 3: `sujeto: empresa` ⇒ el registro base de 4.1 usa
        `texto_b2b`. Los otros tres registros NO cambian por sujeto.

        Se exige además que la instancia exista: si la categoría omitiera
        `4.1-base`, la variante b2b sería letra muerta y prometerla en la UI
        sería mentir. Hoy los dos conjuntos son disjuntos (7 `empresa`, 5 con
        omisión), pero la condición se evalúa, no se asume.
        """
        if category.sujeto != "empresa":
            return False
        r41 = self.reactivos_by_id.get("4.1")
        if r41 is None or not r41.texto_b2b:
            return False
        return not is_omitido("4.1", REGISTRO_BASE, category)

    def texto_reactivo(self, reactivo: Reactivo, registro: str,
                       category: Category, brand: Brand | None = None) -> str:
        """El texto REAL que se envía, con los marcadores ya sustituidos.

        Se delega en `config.render_reactivo` —la misma función que arma el
        prompt que se paga— en vez de formatear acá: un segundo renderizador
        se desincroniza y la maqueta mostraría una pregunta que nadie hizo.
        """
        return render_reactivo(reactivo, registro, category, brand)

    def plantillas_de(self, reactivo: Reactivo) -> list[dict]:
        """Las plantillas CRUDAS de un reactivo, con los marcadores a la
        vista.

        Se devuelven TODAS, no solo la base: el tooltip del cuestionario
        muestra renders sobre un ejemplo, no plantillas, así que una
        plantilla que no salga acá no existe en ninguna pantalla.

        `texto_b2b` entra como una entrada más **con su condición escrita**:
        cambia la pregunta de verdad y aplica solo en las categorías de
        sujeto empresa. Sin la condición parecería la pregunta de todos.
        """
        out = [
            {
                "registro": registro,
                "etiqueta": REGISTRO_ETIQUETAS.get(registro, registro),
                "texto": texto,
                "condicion": None,
                "es_b2b": False,
            }
            for registro, texto in (
                (r, reactivo.textos[r]) for r in reactivo.registros)
        ]
        if reactivo.texto_b2b:
            empresas = [c for c in self.categorias_preguntables
                        if self.usa_b2b(c)]
            out.append({
                "registro": REGISTRO_BASE,
                "etiqueta": (
                    f"{REGISTRO_ETIQUETAS.get(REGISTRO_BASE, REGISTRO_BASE)}"
                    " (empresa)"),
                "texto": reactivo.texto_b2b,
                "condicion": (
                    f"solo en categorías con sujeto: empresa "
                    f"({len(empresas)} de {len(self.categorias_preguntables)})"),
                "es_b2b": True,
            })
        return out

    def situacion_de_ejemplo(self, brand_id: str) -> dict:
        """Qué situación ilustra una marca de ejemplo. **Derivado**, nunca
        escrito: un ejemplo no puede prometer un caso que dejó de cubrir."""
        b = self.brands_by_id[brand_id]
        c = self.category_of(b)
        rel = self.relation_of(b)
        rasgos = []
        if self.usa_b2b(c):
            rasgos.append("el registro base de 4.1 usa la variante para "
                          "empresas")
        if c.reactivos_omitidos:
            rasgos.append(
                f"su categoría omite {', '.join(c.reactivos_omitidos)}")
        if rel["rol"] == "matriz":
            rasgos.append(
                f"es matriz de {len(rel['filiales'])} marca(s) medida(s)")
        elif rel["rol"] == "filial":
            rasgos.append(f"es filial de {rel['matriz']['name']}")
        if not rasgos:
            rasgos.append("caso común: sin variante b2b, sin omisión y sin "
                          "relación societaria dentro del universo")
        return {
            "brand_id": b.brand_id, "brand_name": b.name,
            "category_id": c.category_id, "category_name": c.name,
            "sujeto": c.sujeto,
            "usa_b2b": self.usa_b2b(c),
            "omite": list(c.reactivos_omitidos),
            "rol": rel["rol"],
            "filiales": len(rel["filiales"]),
            "regulador": c.regulador,
            "verbo_consumo": c.verbo_consumo,
            "cubre": rasgos,
        }

    def limitacion_de_ejemplo(self, brand_id: str) -> str | None:
        """Lo que este ejemplo NO muestra. Complemento derivado de lo que sí.

        Antes esta nota era una sola, fija, sobre `banca` — cierta para una
        marca y falsa para las otras tres. Ahora es de cada ejemplo.
        """
        sit = self.situacion_de_ejemplo(brand_id)
        faltan = []
        if not sit["usa_b2b"]:
            faltan.append("la variante de 4.1 para categorías de empresa")
        if not sit["omite"]:
            faltan.append("el caso de un reactivo omitido por la categoría")
        if sit["rol"] == "independiente":
            faltan.append("una relación de matriz o filial")
        if not faltan:
            return None
        return (
            f"Este ejemplo no muestra {', ni '.join(faltan)}. "
            "Cambia de marca en el selector para verlo."
        )

    def ejemplos_declarados(self) -> dict:
        """El ejemplario completo, con lo que cubre cada uno y lo que cubre
        el conjunto.

        La limitación dejó de ser del ejemplario para ser **de cada
        ejemplo**: juntos cubren todas las situaciones, y eso también se
        declara.
        """
        items = []
        for bid in EJEMPLO_MARCAS:
            sit = self.situacion_de_ejemplo(bid)
            sit["limitacion"] = self.limitacion_de_ejemplo(bid)
            items.append(sit)
        # Las categorías del ejemplario CON TODAS SUS MARCAS, no solo la
        # del ejemplario. El selector de marca ofrece estas: un dropdown de
        # una sola opción es un control muerto, y la marca del ejemplario no
        # es la única que ilustra algo en su categoría.
        #
        # Sale del YAML —`brands_in_category`— y no de BigQuery: es el
        # universo declarado, no lo observado. Una marca sin respuestas
        # igual tiene un cuestionario que mostrar.
        cats = []
        for cid in dict.fromkeys(x["category_id"] for x in items):
            c = self.categories_by_id[cid]
            cats.append({
                "category_id": cid,
                "category_name": c.name,
                "marcas": [
                    {"brand_id": b.brand_id, "brand_name": b.name}
                    for b in self.brands_que_preguntan_en(cid)
                ],
                # Cuál de estas marcas es la del ejemplario, para que el
                # selector pueda partir en ella.
                "del_ejemplario": [
                    x["brand_id"] for x in items if x["category_id"] == cid
                ],
            })
        return {
            "marcas": items,
            "categorias": cats,
            "por_defecto": EJEMPLO_MARCAS[0],
            "cobertura_del_conjunto": {
                "b2b": any(x["usa_b2b"] for x in items),
                "omision": any(x["omite"] for x in items),
                "matriz": any(x["rol"] == "matriz" for x in items),
                "filial": any(x["rol"] == "filial" for x in items),
                "independiente": any(x["rol"] == "independiente"
                                     for x in items),
            },
            "nota": (
                "Cada ejemplo ilustra una situación distinta y ninguno las "
                "muestra todas. Entre los cuatro sí: la limitación es de "
                "cada ejemplo, no del conjunto."
            ),
        }

    def ejemplo_de_reactivo(self, reactivo: Reactivo,
                            brand_id: str) -> dict:
        """El texto REAL de un reactivo, renderizado sobre el ejemplo fijo.

        Se renderiza en cada llamada con `config.render_reactivo` —la misma
        función que arma el prompt que se paga— en vez de guardarse escrito:
        si la batería cambia, esto sigue diciendo la verdad en lugar de
        quedar congelado en una foto vieja.
        """
        brand = self.brands_by_id[brand_id]
        category = self.category_of(brand)
        es_de_marca = reactivo.level == "brand"
        textos = []
        omitidos = []
        for registro in reactivo.registros:
            if is_omitido(reactivo.reactivo_id, registro, category):
                # Se declara en vez de dejar la lista más corta en silencio:
                # una lista de 3 donde otras tienen 4 se lee como dato
                # faltante.
                omitidos.append({
                    "registro": registro,
                    "etiqueta": REGISTRO_ETIQUETAS.get(registro, registro),
                    "motivo": MOTIVO_OMISION,
                })
                continue
            textos.append({
                "registro": registro,
                "etiqueta": REGISTRO_ETIQUETAS.get(registro, registro),
                "texto": self.texto_reactivo(
                    reactivo, registro, category, brand if es_de_marca else None),
            })
        return {
            "nombra_marca": es_de_marca,
            # Misma redacción que usa la ficha de marca para decir lo mismo:
            # dos versiones del mismo hecho envejecen distinto.
            "nota": None if es_de_marca else (
                "Se pregunta a nivel de categoría, sin nombrar la marca. Por "
                "eso este texto no menciona ninguna: es el punto de la "
                "dimensión 1."
            ),
            "textos": textos,
            "omitidos": omitidos,
        }

    def marca_ejemplo(self, category: Category) -> Brand | None:
        """Una marca de la categoría, para renderizar un prompt de marca de
        ejemplo. Determinista (la primera por `brand_id`) para que la UI no
        cambie entre recargas."""
        marcas = sorted(self.brands_que_preguntan_en(category.category_id),
                        key=lambda b: b.brand_id)
        return marcas[0] if marcas else None

    def instancias_de_categoria(self, category: Category) -> list[Instancia]:
        """Los reactivos de categoría corren solo en registro base y solo con
        búsqueda (no tienen `sin_busqueda`)."""
        return [
            Instancia(r.reactivo_id, r.dimension, REGISTRO_BASE, True)
            for r in self.reactivos
            if r.level == "category"
            and not is_omitido(r.reactivo_id, REGISTRO_BASE, category)
        ]

    def alcance_de(self, surface: Surface) -> dict:
        """Qué parte del universo se le pidió a ESTA superficie.

        Sale de `alcance_superficies.yaml`. Una superficie que no figura
        tiene alcance completo: la ausencia es el caso general, así que la
        séptima superficie no obliga a tocar el archivo.
        """
        return alcance_declarado().get(
            f"{surface.platform}/{surface.method}", ALCANCE_COMPLETO)

    def _reactivos_del_alcance(self, alcance: dict) -> list[Reactivo]:
        """Los reactivos recortados a los registros y niveles del alcance.

        Se recorta el `textos` y se deja que `Reactivo.registros` derive,
        en vez de escribir la lista: es la misma propiedad que ya filtra por
        la constante `REGISTROS`, y así un registro que el YAML de T1 retire
        no puede reaparecer por este camino.
        """
        regs = alcance.get("registros")
        levels = alcance.get("levels")
        out = []
        for r in self.reactivos:
            if levels is not None and r.level not in levels:
                continue
            if regs is not None:
                textos = {k: v for k, v in r.textos.items() if k in regs}
                if not textos:
                    continue
                r = _dc_replace(r, textos=textos)
            out.append(r)
        return out

    def expected_for_surface(self, surface: Surface) -> dict:
        """`expected_alpha_counts` de T1, recortado al ALCANCE DECLARADO.

        `total` es lo que se le pidió a esta superficie, no el universo
        entero: comparar una superficie de arranque acotado contra el
        universo completo la muestra rota cuando está completa.

        El universo completo no se pierde — viaja en
        `universo_completo` y en `fuera_del_alcance`, para que "100 %" no se
        lea nunca como "se midió todo".
        """
        completo = expected_alpha_counts(
            self.brands, self.categories, self.reactivos,
            no_search_capable=surface.brazo_sin_busqueda,
        )
        alcance = self.alcance_de(surface)
        if alcance is ALCANCE_COMPLETO or not (
                alcance.get("levels") or alcance.get("registros")):
            return {**completo, "universo_completo": completo["total"],
                    "fuera_del_alcance": 0}
        acotado = expected_alpha_counts(
            self.brands, self.categories,
            self._reactivos_del_alcance(alcance),
            no_search_capable=surface.brazo_sin_busqueda,
        )
        return {**acotado, "universo_completo": completo["total"],
                "fuera_del_alcance": completo["total"] - acotado["total"]}

    def expected_brand_total(self, brand: Brand, surface: Surface) -> int:
        return sum(
            expected_questions_per_brand(
                brand, category, self.reactivos,
                no_search_capable=surface.brazo_sin_busqueda)
            for category in self.categorias_de_pregunta(brand)
        )

    def expected_category_total(self, category: Category) -> int:
        return expected_questions_per_category(category, self.reactivos)

    def expected_no_search_arm(self, surface: Surface) -> int:
        """Cuántas filas son del BRAZO DE CONTROL en esta superficie.

        0 donde el brazo no existe. No se confunde con "faltante": ver
        `aplica` en el payload de cobertura.
        """
        if not surface.brazo_sin_busqueda:
            return 0
        return sum(
            1
            for b in self.brands
            for i in self.instancias_de_marca(b, surface)
            if not i.web_search
        )

    # --- omisiones ---------------------------------------------------------

    def omisiones(self) -> dict:
        """Las categorías que omiten instancias, y las marcas que arrastran
        esa omisión. Hoy: `4.1-base` en 5 categorías, 37 marcas."""
        cats = [c for c in self.categories if c.reactivos_omitidos]
        # Afecta a la marca cuya categoría PREGUNTADA omite; una marca con dos
        # categorías se cuenta una vez (y solo si la que omite es la que se
        # pregunta).
        marcas = {b.brand_id for c in cats
                  for b in self.brands_que_preguntan_en(c.category_id)}
        return {
            "motivo": MOTIVO_OMISION,
            "categorias": [
                {
                    "category_id": c.category_id,
                    "name": c.name,
                    "omite": list(c.reactivos_omitidos),
                    # CAMBIO INCOMPATIBLE (4.0.0): `marcas` era el conteo y
                    # pasa a ser la lista. El total se COMPONE de ella, así
                    # que no pueden disentir.
                    "marcas": [
                        {"brand_id": b.brand_id, "name": b.name}
                        for b in sorted(
                            self.brands_que_preguntan_en(c.category_id),
                            key=lambda x: x.name)
                    ],
                    "marcas_total": len(
                        self.brands_que_preguntan_en(c.category_id)),
                    "tipo_consumo": c.tipo_consumo,
                    "sujeto": c.sujeto,
                }
                for c in cats
            ],
            "marcas_afectadas": len(marcas),
            # Para que el encabezado pueda nombrar el reactivo por su nombre
            # real en vez de escribirlo: si 4.1 se renombra, el título lo
            # sigue.
            "reactivos": [
                {
                    "reactivo_id": rid,
                    "registro": reg,
                    "nombre": (self.reactivos_by_id[rid].nombre
                               if rid in self.reactivos_by_id else None),
                }
                for rid, reg in sorted({
                    (x.split("-", 1)[0], x.split("-", 1)[1] if "-" in x else None)
                    for c in cats for x in c.reactivos_omitidos
                })
            ],
            # El dato que hace falsa la lectura "son las B2B": NINGUNA de
            # estas cinco es `sujeto: empresa`. Tres tienen
            # `tipo_consumo: industria-b2b` y dos son de pertenencia — dos
            # nociones distintas de B2B, y la que importa acá es la otra.
            "ninguna_es_sujeto_empresa": all(
                c.sujeto != "empresa" for c in cats),
        }

    # --- relaciones matriz / filial ----------------------------------------

    def relation_of(self, brand: Brand) -> dict:
        rel = self._relations.get(brand.brand_id)
        if rel is not None:
            return rel
        # Independiente: el `grupo` histórico se declara tal cual, sin relación.
        return {**_INDEPENDIENTE, "grupo": brand.grupo}


_INDEPENDIENTE = {
    "rol": "independiente",
    "grupo": None,
    "matriz": None,
    "filiales": [],
}


def _build_relations(brands: list[Brand]) -> dict[str, dict]:
    """Resuelve, por marca, si es matriz de otras marcas MEDIDAS, filial de
    una, o independiente.

    **La relación sale de `marca_madre`**, que es una REFERENCIA a otra marca
    del universo (`brand_id`), validada por `config.validar_jerarquia`: una
    sola madre, sin ciclos, y la madre está en «Grupos o Holdings». El texto
    `grupo` queda como dato histórico (C9) y NO interviene: antes se
    resolvía por igualdad de texto contra nombre o alias, y eso daba falsos
    positivos (AES, Teck) y relaciones que los datos no declaran.

    Hay varios niveles: una marca puede ser filial de una y matriz de otras.
    En ese caso `rol` es "matriz" (lo que la hace relevante para quien mira
    sus filiales) y `matriz` sigue trayendo a su madre.
    """
    by_id = {b.brand_id: b for b in brands}
    filiales: dict[str, list[Brand]] = {}
    for b in brands:
        if b.marca_madre and b.marca_madre in by_id:
            filiales.setdefault(b.marca_madre, []).append(b)

    out: dict[str, dict] = {}
    for b in brands:
        madre = by_id.get(b.marca_madre) if b.marca_madre else None
        hijas = filiales.get(b.brand_id, [])
        if madre is None and not hijas:
            continue  # independiente: `relation_of` devuelve el default
        out[b.brand_id] = {
            "rol": "matriz" if hijas else "filial",
            "grupo": b.grupo,
            "matriz": _ref(madre) if madre else None,
            "filiales": [_ref(h) for h in hijas],
        }
    return out


def _ref(b: Brand) -> dict:
    return {"brand_id": b.brand_id, "name": b.name, "category_id": b.category_id}


# Etiquetas humanas de los registros. Viven acá y no en el front para que el
# tooltip del cuestionario y el filtro de audiencia no puedan hablar dos
# vocabularios distintos de la misma cosa: con una sola fuente, divergir deja
# de ser posible en vez de quedar prohibido por convención.
#
# El nombre "audiencia" del filtro es una etiqueta humana pedida por el
# usuario; lo que se filtra es `registro`, que es el VOCABULARIO de la
# pregunta y no una identidad declarada de quien pregunta.
REGISTRO_ETIQUETAS = {
    "base": "Base",
    "financiero": "Inversionista",
    "laboral": "Marca Empleadora",
    "periodistico": "Periodista",
}

# La categoría y la marca con las que se renderizan los ejemplos del
# cuestionario. Un solo lugar: cambiar el ejemplo es cambiar estas dos líneas.
#
# OJO con lo que este ejemplo NO puede mostrar: `banca` es `sujeto: persona`
# y no omite nada, así que nunca exhibe la variante `texto_b2b` (que solo
# aparece en las 7 categorías de sujeto empresa) ni el caso de `4.1-base`
# omitido (las 5 categorías sin verbo de consumo). Quien use el tooltip para
# entender la batería completa se lleva una foto parcial.
# Las marcas con las que se renderizan los ejemplos del cuestionario.
#
# Cuatro, elegidas porque entre ellas cubren las situaciones que cambian la
# pregunta. **Lo que cubre cada una NO se escribe acá:** se deriva de los
# YAML, para que un ejemplo no pueda prometer una situación que dejó de
# ilustrar. Si alguien edita un YAML y `escondida` deja de omitir `4.1-base`,
# el selector tiene que dejar de decir que cubre ese caso — y hay un test que
# lo exige.
EJEMPLO_MARCAS = (
    "bancoestado",      # común: persona, sin omisión, independiente
    "achs",             # sujeto empresa -> texto_b2b
    "escondida",        # omite 4.1-base, y es filial
    "alsea-chile",      # matriz de marcas medidas (Starbucks, Burger King...)
)
# `banco-de-chile` y `falabella` ya no sirven de ejemplo común y de matriz: con
# `marca_madre` el primero es matriz de Banchile Inversiones y el segundo es
# filial de Grupo Falabella. Un ejemplo que deja de ilustrar su situación se
# cambia (ver el test del ejemplario), no se sigue diciendo que la cubre.

CORTES_PATH = Path(__file__).resolve().parent / "cortes_entrenamiento.yaml"


@lru_cache(maxsize=1)
def cortes_declarados(path: str | None = None) -> dict:
    """Los cortes de entrenamiento que publica cada proveedor.

    **No es una medición nuestra.** Se sirve citado, con el rótulo literal
    del proveedor, su URL y la fecha de consulta, para que en pantalla se lea
    como dato de proveedor y no como resultado del barrido.

    Indexado por MODELO, no por plataforma: si una superficie empieza a
    responder con otro snapshot, su corte no se hereda — el modelo nuevo no
    está en el archivo y la maqueta dice "no declarado" en lugar de mostrar
    una fecha que ya no le corresponde.
    """
    import yaml

    data = yaml.safe_load(
        Path(path or CORTES_PATH).read_text(encoding="utf-8")) or {}
    return data.get("modelos", {})


N_RUNS_PATH = Path(__file__).resolve().parent / "n_runs.yaml"
NIVELES = ("category", "brand")

# Las etiquetas humanas de los niveles, en el MISMO lugar que las de los
# registros. Existen porque el texto del alcance las necesita y el front
# también: escribirlas en los dos lados es la forma exacta en que la tabla
# del cuestionario y el filtro de audiencia llegaron a hablar dos
# vocabularios distintos.
NIVEL_ETIQUETAS = {
    "category": "nivel categoría",
    "brand": "nivel marca",
}


VISIBILIDAD_PATH = Path(__file__).with_name("visibilidad.yaml")


def visibilidad_declarada(path: Path | None = None) -> dict:
    """La configuración de C11 que el panel lee.

    El escenario de pesos vigente es una decisión de producto (D35): va
    declarada en YAML y no escrita en el código, para que cambiarla no
    obligue a tocar la maqueta.

    Se levanta si falta el predicado: sin `matcher_version` y
    `escenario_pesos` la consulta devuelve cuatro filas por marca en vez de
    una, y el panel promediaría cuatro configuraciones distintas creyendo
    que lee una.
    """
    import yaml

    data = yaml.safe_load(
        (path or VISIBILIDAD_PATH).read_text(encoding="utf-8")) or {}
    for clave in ("matcher_version", "escenario_pesos"):
        if not (data.get(clave) or "").strip():
            raise ValueError(
                f"visibilidad.yaml no declara `{clave}`. Es predicado "
                "obligatorio de C11: sin él la consulta trae cada marca una "
                "vez por escenario y el panel mezclaría configuraciones.")
    if data.get("dimensiones_del_indice", 0) <= 1:
        raise ValueError(
            "visibilidad.yaml debe declarar `dimensiones_del_indice` > 1: "
            "con 1, la pantalla podría presentar la dimensión como el "
            "índice completo.")

    # Los NOMBRES de las dimensiones pendientes se DERIVAN del único mapa
    # del índice (`segunlaia/scoring/dimensiones.py`), no se declaran acá.
    # Escribirlos de nuevo en el YAML era la segunda copia —la que se queda
    # atrás sin ponerse roja— así que declararlos es un error de
    # configuración y no un valor que se pisa en silencio: pisarlo dejaría
    # al autor creyendo que su lista manda.
    if "dimensiones_pendientes" in data:
        raise ValueError(
            "visibilidad.yaml declara `dimensiones_pendientes`: los nombres "
            "de las dimensiones del índice viven en "
            "`segunlaia/scoring/dimensiones.py` y se derivan de ahí. Una "
            "segunda lista pasa sus tests el día que se escribe y miente el "
            "día que alguien edita la primera.")
    total = int(data["dimensiones_del_indice"])

    # DOS DESACUERDOS DISTINTOS, Y SOLO UNO ES UN ERROR DE CONFIGURACIÓN.
    #
    # 1. `dimension` no está en el mapa. Eso es un slug mal escrito acá: no
    #    hay dimensión que mostrar y nadie puede saber qué se está midiendo.
    #    Se levanta, y se levanta al arrancar, que es donde se ve.
    #
    # 2. `dimensiones_del_indice` no coincide con el mapa. Eso NO es un
    #    error: es el estado de hoy. C11 se calculó con el modelo viejo y
    #    declara 5; el mapa del índice tiene 7. Este YAML tiene que seguir
    #    diciendo 5 porque es lo que trae cada fila —`visibilidad_payload`
    #    rechaza las filas que no coincidan con lo declarado acá—, y la
    #    maqueta no puede nombrar las dimensiones de un índice de cinco
    #    desde un mapa de siete. `dimensiones_pendientes` queda VACÍA y
    #    quien pinte dice el número sin enumerar. Levantar acá dejaría la
    #    maqueta sin arrancar durante toda la transición, por un desacuerdo
    #    que es correcto que exista.
    if rotulo_del_indice.dimension_de(data.get("dimension")) is None:
        raise ValueError(
            "el mapa de dimensiones no conoce "
            f"`dimension: {data.get('dimension')!r}` de visibilidad.yaml: la "
            "maqueta no puede decir qué parte del índice está mostrando. Se "
            "arregla aquí o en `segunlaia/scoring/dimensiones.py`, que es "
            "donde vive el mapa.")
    data["dimensiones_pendientes"] = rotulo_del_indice.otras_dimensiones(
        data.get("dimension"), total)
    return data


ALCANCE_PATH = Path(__file__).with_name("alcance_superficies.yaml")

# El alcance por defecto: todo. Se compara por identidad, así que una
# superficie sin recorte no paga ningún filtrado.
ALCANCE_COMPLETO: dict = {}


def alcance_declarado(path: Path | None = None) -> dict[str, dict]:
    """El alcance pedido a cada superficie, por `platform/method`.

    **Declarado, no derivado de lo observado.** Desde los datos, una
    superficie que arrancó acotada a propósito es indistinguible de un
    barrido interrumpido: las dos tienen filas de un nivel y ninguna del
    otro. Es la distinción `omitido`/`faltante` de cada celda, subida a la
    superficie entera.

    Un recorte SIN MOTIVO se levanta en vez de aceptarse: un alcance sin
    porqué es indistinguible de un olvido, y la maqueta lo mostraría como
    decisión deliberada sin que nadie la haya tomado.
    """
    import yaml

    data = yaml.safe_load(
        (path or ALCANCE_PATH).read_text(encoding="utf-8")) or {}
    out: dict[str, dict] = {}
    for clave, valor in data.items():
        if "/" not in clave:
            raise ValueError(
                f"alcance_superficies.yaml: la clave '{clave}' no trae "
                "`platform/method`. El par es la identidad de la superficie: "
                "'copilot' solo no distingue copilot/scraped de un "
                "copilot/api que no existe.")
        recorta = bool(valor.get("levels") or valor.get("registros")
                       or valor.get("n_runs"))
        if recorta and not (valor.get("motivo") or "").strip():
            raise ValueError(
                f"alcance_superficies.yaml: '{clave}' recorta el alcance sin "
                "`motivo`. Un recorte sin porqué es indistinguible de un "
                "olvido, y la pantalla lo presentaría como una decisión.")
        out[clave] = valor
    return out


def n_runs_declarado(path: Path | None = None) -> dict[str, int]:
    """Las repeticiones esperadas por nivel. DECLARADAS, no derivadas.

    Derivarlas del máximo `run_index` visto no distingue "planeé 3 y van 2"
    de "planeé 2 y van 2" — la primera es cobertura incompleta y la segunda
    completa. Es el mismo argumento que separa `omitido` de `faltante`.

    El entorno pisa al archivo, para que operación pueda cambiarlo sin
    editar nada. Un valor inválido no se ignora en silencio: se levanta,
    porque un N equivocado hace que "completo" signifique otra cosa.
    """
    import os

    import yaml

    data = yaml.safe_load((path or N_RUNS_PATH).read_text(encoding="utf-8")) or {}
    out: dict[str, int] = {}
    for nivel in NIVELES:
        crudo = os.environ.get(f"MAQUETA_N_RUNS_{nivel.upper()}", data.get(nivel))
        if crudo is None:
            raise ValueError(
                f"n_runs.yaml no declara el nivel '{nivel}'. Sin N declarado "
                f"no se puede decir qué repetición está completa.")
        try:
            valor = int(crudo)
        except (TypeError, ValueError):
            raise ValueError(f"n_runs para '{nivel}' no es entero: {crudo!r}")
        if valor < 1:
            raise ValueError(f"n_runs para '{nivel}' debe ser >= 1, no {valor}")
        out[nivel] = valor
    return out


@lru_cache(maxsize=1)
def default_universe() -> Universe:
    """El universo de `data/`, cargado una vez por proceso."""
    return Universe()


__all__ = [
    "NIVELES", "n_runs_declarado", "CELDA_EXCLUIDO",
    "CELDA_EMPTY", "CELDA_ERROR", "CELDA_FALTANTE", "CELDA_NO_APLICA",
    "CELDA_OK", "CELDA_OMITIDO", "MOTIVO_OMISION", "REGISTROS",
    "SURFACES", "SURFACES_BY_PLATFORM", "Instancia", "Surface", "Universe",
    "default_universe",
]
