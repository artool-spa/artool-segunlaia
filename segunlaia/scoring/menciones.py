"""Matcher determinista de menciones — contrato C10 (`segunlaia.menciones`).

Produce una fila por (respuesta, entidad mencionada) con `metodo='alias'`,
buscando las 427 marcas del universo Alpha y sus alias en el texto de las
respuestas. Gasto cero: no llama a ninguna API.

Por qué en Python y no en SQL
-----------------------------
El encargo pedía un job SQL. Se midió antes de decidir. Con el prefiltro de
`_Prefiltro` el barrido completo de las 37.027 respuestas tarda **~2,3
minutos**, así que la ventaja de velocidad de SQL desaparece, y quedan dos
razones para Python:

1. **RE2 (el motor de BigQuery) no tiene lookaround.** Las guardas de límite
   de palabra tendrían que consumir el carácter vecino, lo que rompe el
   conteo de ocurrencias adyacentes y complica el offset.
2. **El enmascarado de URLs tiene que preservar el largo** (ver
   `enmascarar_urls`), y `REGEXP_REPLACE` no puede reemplazar por un relleno
   del mismo tamaño que lo que matcheó.

Escribir el matcher dos veces —una en Python para los tests y otra en SQL
para producción— es exactamente la clase de duplicación que falla en
silencio meses después. Acá corre el mismo código que testea CI.

La propiedad que sostiene todo el contrato
------------------------------------------
`normalizar()` preserva el largo **carácter a carácter**. Por eso `pos_char`
sirve a la vez para ordenar menciones y para recortar la evidencia del texto
crudo con `SUBSTR(answer_text, pos_char, LENGTH(mencion))`. Es contrato (C10),
no casualidad: un `unicodedata.normalize("NFKD", ...)` seguido de borrado de
combinantes también pliega acentos, pero corre los offsets y rompe la
propiedad. Hay un test que lo fija.
"""
from __future__ import annotations

import bisect
import hashlib
import re
from dataclasses import dataclass

from segunlaia.config import Brand
from segunlaia.universo_version import LARGO_HUELLA, PREFIJO as PREFIJO_UNIVERSO
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring.ruido import enmascarar_ruido, ruido_copilot
from segunlaia.universo_version import huella_universo

#: Rótulo de **config** vigente del matcher determinista. Identifica el
#: CÓDIGO: cambia obligatoriamente si cambia el plegado (acentos o
#: puntuación), el enmascarado de URLs, las guardas de límite de palabra o
#: R1/R2.
#:
#: **NO cubre `brands.alpha.yaml`**, y por eso no es lo que se escribe en la
#: fila. El inventario de alias es un input que cambia por su cuenta, así que
#: el rótulo que viaja en `menciones.matcher_version` es COMPUESTO:
#: `<rótulo de config>+<huella del universo>`. Ver `version_de_config`.
#:
#: * `alias-v1` — primera versión. Plegaba acentos pero **no puntuación**, así
#:   que perdía `McDonald’s` escrito con apóstrofo tipográfico U+2019 y
#:   `Uber Eats` con espacio duro. 442 de 33.425 respuestas de nivel marca
#:   (1,3 %) no registraban su propia marca.
#: * `alias-v2` — pliega además apóstrofos, guiones y espacios tipográficos.
#:   Recupera 319 de esas 442 (72 %).
#: * `alias-v3` — **desescapa markdown y quita énfasis antes de matchear**.
#:   `Coca\-Cola` y `Ex\-Ante` (solo en google_ai_mode) y `AFP **Uno**` no
#:   matcheaban: el nombre estaba entero en el texto, partido por marcas de
#:   formato. Es el primer paso que **NO preserva el largo**, así que el
#:   matcher pasa a llevar un mapa de offsets — ver `normalizar_con_mapa`.
#: * `alias-v4` — **R1 refinada**, y nada más. Rechaza un tramo solo si tiene
#:   letras y **ninguna** es mayúscula, en vez de mirar solo la primera, así
#:   que `cecinas PF` y `casinos Dreams` dejan de perderse. Lleva un solo
#:   cambio a propósito: si llevara dos, el delta no sería atribuible a
#:   ninguno.
#: * `alias-v5` — `alias-v4` + **enmascarado del ruido de Copilot**:
#:   tarjetas de cita y widgets de mapa (`ruido.ruido_copilot`, regla
#:   `copilot-ruido-v1`) se reemplazan por espacios, uno por carácter, antes de
#:   matchear. Solo en respuestas de Copilot; `pos_char` no se mueve. Está
#:   publicada; el default ya no es v4 sino v6 (que la incluye), así que el job
#:   de poblado la usa solo con `--matcher-version alias-v5`.
#: * `alias-v6` — `alias-v5` + **supresión de solapes entre marcas**:
#:   una aparición de una marca contenida estrictamente en la aparición de OTRA
#:   marca no cuenta (`Clínica UANDES` no acredita `uandes`). Es por aparición,
#:   no por respuesta: la marca corta conserva su fila si además aparece suelta.
#:   Esa fila (la corta suelta junto a la larga en la misma respuesta) sale
#:   marcada como DUDOSA, `Mencion.dudosa_por`: ni se da por buena ni
#:   se descarta; la decide el ciclo de jueces y de revisión humana.
#:   Además, **alias compartido por categoría**: un alias que
#:   matchea el mismo tramo en varias marcas («Penta», «Consorcio») cuenta solo
#:   para la marca de la categoría de la respuesta; si ninguna o más de una lo
#:   es, queda dudosa (`dudosa_por` = otra marca del alias).
#:   Fue el default desde el PR del cambio único hasta ese cambio.
#: * `alias-v7` — `alias-v6` + **la hija en el nombre de su madre no queda
#:   dudosa**. La regla 9 no marca dudosa a una marca
#:   cuando TODAS sus apariciones suprimidas son su propio nombre dentro del
#:   propio nombre de su madre directa («Copec» dentro de «Empresas Copec»):
#:   la aparición sigue siendo de la madre y las sueltas cuentan para la hija
#:   sin pasar por Atribución. Cualquier otra contención (otra marca, un alias
#:   de la madre o de la hija, la abuela) deja la duda como en `alias-v6`.
#: * `alias-v8` — `alias-v7` + **la regla 9 mira si las apariciones vivas son
#:   equívocas**. La fila es dudosa por nombre largo solo si TODAS
#:   sus apariciones vivas caben, como palabra completa, en el nombre o en
#:   algún alias de alguna marca que contuvo a sus suprimidas en esa respuesta
#:   («Falabella» suelta junto a «Banco Falabella» sigue dudosa; la «PUC»
#:   junto a «Pontificia Universidad Católica de Valparaíso», no). Solo cambia
#:   la duda: vivas, `pos_char`, `mencion`, `veces` y `orden` son los de
#:   `alias-v7`.
#: * `alias-v9` — `alias-v8` + **entre parientes se cuentan ambas
#:   apariciones**. Parientes: ascendiente y descendiente (madre e hija,
#:   abuela y nieta) y hermanas (misma `marca_madre`). La aparición de una
#:   marca contenida en la de un pariente no se suprime («BHP» dentro de
#:   «BHP Escondida» cuenta para `bhp-chile` y para `escondida`), y por eso
#:   un pariente nunca deja dudosa a otra marca. Absorbe la excepción de
#:   `alias-v7` (la hija en el nombre de su madre), que esta versión ya no
#:   usa. Entre marcas que no son parientes, las reglas 8 y 9 no cambian.
#: * `alias-v10` — `alias-v9` + **Google AI Mode sin fuentes y con tarjetas
#:   de lugar** (regla 11, `ai_mode.VERSION = 'ai-mode-v1'`). En las
#:   respuestas de `google_ai_mode` el bloque `\n### References\n` hasta el
#:   final se enmascara con espacios (no cuenta; `pos_char` de lo anterior no
#:   se mueve), y cada tarjeta de lugar sin título se atribuye a la marca
#:   del dominio de su link «Sitio web» (`ai_mode.CatalogoDominios` sobre
#:   `data/dominios_oficiales.alpha.yaml`): la aparición es el texto
#:   `Sitio web` de esa tarjeta. Las demás plataformas no cambian.
#: * `alias-v11` — `alias-v10` + cuatro cambios, cada uno con su perilla para
#:   medir su parte del delta por separado:
#:   - **La URL termina en un `)` sin pareja** (`url_cierra_parentesis`):
#:     `[Cómo llegar](https://…)Jumbo` deja de enmascarar `Jumbo`.
#:   - **«Red» como sustantivo común** (`alias_sustantivo_comun`): el alias
#:     suelto `Red` de `red-movilidad` no cuenta seguido de «de»/«del» ni de
#:     otro nombre propio («Red de salud…», «Red UC Christus», «Red MTS»),
#:     salvo los que nombran al sistema (`ALIAS_SUSTANTIVO_COMUN`).
#:   - **«Red» al inicio de oración** (`sustantivo_al_inicio`): ahí la
#:     mayúscula no distingue al sistema; seguido de una palabra en
#:     minúscula no cuenta («Red global…», «- Red física…»).
#:   - **Tarjetas de lugar con título** (`ai_mode_tarjetas_con_titulo`,
#:     `ai_mode.VERSION_V2`): en `google_ai_mode`, la cola de Maps de cada
#:     tarjeta (calificación, reseñas, tipo, dirección, estado) se enmascara
#:     con espacios, y un bloque de tarjeta del formato anterior exige el
#:     link «Cómo llegar». Necesita `raw_item`.
#:   Para la próxima medición; lo publicado sigue en `alias-v10`.
#: * `alias-v12` — `alias-v11` + **frases ajenas** (`frases_ajenas`): una
#:   aparición de una marca que queda dentro de una frase de
#:   `FRASES_AJENAS` de esa marca no cuenta («Sociedad Nacional de
#:   Agricultura» no es Radio Agricultura, «GTD Manquehue» no es la
#:   inmobiliaria, «la Patagonia» no es la marca de ropa, «Talca, París y
#:   Londres» no es la tienda, la banda AWS no es Amazon Web Services, «La
#:   Roche-Posay» no es Roche, «vinos de Chile» no es el gremio).
#: * `alias-v13` — `alias-v12` + **la marca escrita como dominio**
#:   (`dominio_en_prosa`): «Falabella.com», «Paris.cl» o «lider.cl» escritos
#:   en la prosa cuentan para su marca. El enmascarado de URLs no cambia; la
#:   regla suma, sobre lo enmascarado, el dominio desnudo que es
#:   exactamente el de una marca (`dominios_en_prosa`). También cuenta el
#:   texto de un enlace que es solo ese dominio (`- [Paris.cl](…): …`), salvo
#:   la cita entre paréntesis (`([paris.cl](…))`). El destino de un enlace,
#:   el texto de un enlace que no es solo un dominio, una URL con esquema,
#:   `www.` o ruta, un correo, un subdominio, un chip de cita (`x.cl +3`) o
#:   una línea o bloque de fuentes siguen sin contar.
MATCHER_VERSION = "alias-v10"


# --------------------------------------------------------------------------
# El rótulo SALE de la config — no se pasa al lado de ella
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ConfigMatcher:
    """Las perillas que cambian el **resultado** del matcher de alias.

    Existe para que `matcher_version` y el comportamiento **no puedan
    divergir**. Antes eran dos argumentos independientes del constructor, y
    nada impedía escribir filas rotuladas `alias-v4` con R1 vieja ni filas
    `alias-v3` con R1 refinada — exactamente la clase de error que deja una
    tabla impecable y un delta que no mide lo que dice medir.

    Ahora el rótulo se **deriva** de la config (`version_de_config`) y la
    config se **deriva** del rótulo (`config_de_version`). Las dos funciones
    son inversas, y el constructor no acepta una combinación que no lo sea.

    Lo que **no** está acá —el plegado, el enmascarado de URLs, el
    desescapado de markdown— no es configurable: cambia por código y obliga a
    un rótulo nuevo igual, como pasó de `v2` a `v3`.
    """
    aplicar_r1: bool = True
    aplicar_r2: bool = True
    r1_refinada: bool = False
    #: Desde `alias-v5`: en las respuestas de `PLATAFORMA_RUIDO`
    #: (Copilot) los intervalos de `ruido.ruido_copilot` se enmascaran con
    #: espacios, como las URL. Las demás plataformas no cambian.
    enmascarar_ruido: bool = False
    #: Desde `alias-v6`: una aparición de la marca X que queda
    #: contenida, estrictamente, en una aparición ACEPTADA (tras R1/R2) de otra
    #: marca Y se descarta. `veces`, `pos_char` y `mencion` salen de las
    #: apariciones que sobreviven; si ninguna sobrevive, no hay fila.
    suprimir_solapes: bool = False
    #: Desde `alias-v6`: un alias que matchea el MISMO tramo en más de
    #: una marca cuenta solo para la marca cuya categoría es la de la respuesta;
    #: si ninguna o más de una lo es, las filas quedan dudosas. Necesita la
    #: categoría de la respuesta (`menciones(categoria_id=...)`).
    alias_por_categoria: bool = False
    #: Desde `alias-v7`: excepción a la regla 9 para la hija cuyo
    #: nombre está dentro del nombre de su madre directa. Solo actúa con
    #: `suprimir_solapes`. Pares del universo: `MatcherAlias.hija_en_madre`.
    hija_en_nombre_de_madre: bool = False
    #: Desde `alias-v8`: la regla 9 exige además que TODAS las
    #: apariciones vivas sean equívocas (`_equivoca`). Solo actúa con
    #: `suprimir_solapes`.
    duda_solo_si_equivoca: bool = False
    #: Desde `alias-v9`: la regla 8 no suprime la aparición de una marca
    #: contenida en la de un pariente (`MatcherAlias.parientes`), así que
    #: tampoco hay duda de la regla 9 entre parientes. Solo actúa con
    #: `suprimir_solapes`.
    parientes_cuentan_ambas: bool = False
    #: Desde `alias-v10` (regla 11): en `google_ai_mode`, sin el bloque de
    #: fuentes y con las tarjetas de lugar atribuidas por dominio
    #: (`segunlaia.scoring.ai_mode`). Necesita `raw_item` (C1).
    ai_mode_fuentes: bool = False
    #: Desde `alias-v11`: la URL `https?://` termina en un `)` sin pareja
    #: (`_URL_HASTA_PARENTESIS`), así la palabra pegada después del cierre de
    #: un link de markdown no se enmascara.
    url_cierra_parentesis: bool = False
    #: Desde `alias-v11`: un alias de `ALIAS_SUSTANTIVO_COMUN` no cuenta
    #: seguido de «de»/«del» o de una palabra con mayúscula que no esté en su
    #: lista (`_es_sustantivo_comun`).
    alias_sustantivo_comun: bool = False
    #: Desde `alias-v11`: un alias de `ALIAS_SUSTANTIVO_COMUN` al inicio de
    #: oración, seguido de una palabra en minúscula, no cuenta
    #: (`_sustantivo_al_inicio`).
    sustantivo_al_inicio: bool = False
    #: Desde `alias-v11` (`ai_mode.VERSION_V2`): en `google_ai_mode`, la cola
    #: de Maps de las tarjetas con título se enmascara y el bloque de tarjeta
    #: del formato anterior se reconoce en modo estricto. Necesita
    #: `ai_mode_fuentes` y `raw_item`.
    ai_mode_tarjetas_con_titulo: bool = False
    #: Desde `alias-v12`: una aparición contenida en una frase de
    #: `FRASES_AJENAS` de su marca no cuenta (`_en_frase_ajena`).
    frases_ajenas: bool = False
    #: Desde `alias-v13`: el dominio de una marca escrito en la prosa
    #: (`falabella.com`, sin esquema, `www.` ni ruta, fuera de un enlace y de
    #: las fuentes) cuenta para esa marca (`dominios_en_prosa`).
    dominio_en_prosa: bool = False


#: Rótulo → config, para las versiones **publicadas** que esta clase sabe
#: producir. `alias-v1` y `alias-v2` no están: se distinguen de `v3` por la
#: normalización, que no es una perilla de `ConfigMatcher`. Reproducirlas
#: exige subclasear `_normalizar`, y por eso pedirlas acá levanta en vez de
#: devolver silenciosamente el comportamiento de `v3` con el rótulo viejo.
CONFIGS: dict[str, ConfigMatcher] = {
    "alias-v3": ConfigMatcher(r1_refinada=False),
    "alias-v4": ConfigMatcher(r1_refinada=True),
    "alias-v5": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True),
    "alias-v6": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                              suprimir_solapes=True, alias_por_categoria=True),
    "alias-v7": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                              suprimir_solapes=True, alias_por_categoria=True,
                              hija_en_nombre_de_madre=True),
    "alias-v8": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                              suprimir_solapes=True, alias_por_categoria=True,
                              hija_en_nombre_de_madre=True,
                              duda_solo_si_equivoca=True),
    "alias-v9": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                              suprimir_solapes=True, alias_por_categoria=True,
                              duda_solo_si_equivoca=True,
                              parientes_cuentan_ambas=True),
    "alias-v10": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                               suprimir_solapes=True, alias_por_categoria=True,
                               duda_solo_si_equivoca=True,
                               parientes_cuentan_ambas=True,
                               ai_mode_fuentes=True),
    "alias-v11": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                               suprimir_solapes=True, alias_por_categoria=True,
                               duda_solo_si_equivoca=True,
                               parientes_cuentan_ambas=True,
                               ai_mode_fuentes=True,
                               url_cierra_parentesis=True,
                               alias_sustantivo_comun=True,
                               sustantivo_al_inicio=True,
                               ai_mode_tarjetas_con_titulo=True),
    "alias-v12": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                               suprimir_solapes=True, alias_por_categoria=True,
                               duda_solo_si_equivoca=True,
                               parientes_cuentan_ambas=True,
                               ai_mode_fuentes=True,
                               url_cierra_parentesis=True,
                               alias_sustantivo_comun=True,
                               sustantivo_al_inicio=True,
                               ai_mode_tarjetas_con_titulo=True,
                               frases_ajenas=True),
    "alias-v13": ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                               suprimir_solapes=True, alias_por_categoria=True,
                               duda_solo_si_equivoca=True,
                               parientes_cuentan_ambas=True,
                               ai_mode_fuentes=True,
                               url_cierra_parentesis=True,
                               alias_sustantivo_comun=True,
                               sustantivo_al_inicio=True,
                               ai_mode_tarjetas_con_titulo=True,
                               frases_ajenas=True,
                               dominio_en_prosa=True),
}

#: Plataforma (`raw_responses.platform`) cuyas respuestas llevan ruido de
#: tarjetas y widgets que `alias-v5` enmascara.
PLATAFORMA_RUIDO = "copilot"

#: Versión de la regla de ruido con la que se define `alias-v5`. El rótulo
#: `alias-v5` identifica el matcher **y** esta regla; si `ruido.VERSION`
#: cambia, hay que publicar un rótulo nuevo (el siguiente libre) y actualizar esta
#: constante. Un test las compara.
RUIDO_VERSION_DE_ALIAS_V5 = "copilot-ruido-v1"

#: Regla 11 con la que se define `alias-v10` (`ai_mode.VERSION`) y huella del
#: catálogo de dominios que lee (`ai_mode.huella_dominios` de
#: `data/dominios_oficiales.alpha.yaml`). Si cualquiera cambia, hay que
#: publicar un rótulo nuevo; el constructor levanta si el catálogo cargado no
#: es este, y un test compara la regla.
AI_MODE_VERSION_DE_ALIAS_V10 = "ai-mode-v1"
DOMINIOS_DE_ALIAS_V10 = "dom-d54203e87517"
#: Regla de AI Mode con la que se define `alias-v11` (`ai_mode.VERSION_V2`);
#: el catálogo de dominios es el de `alias-v10`.
AI_MODE_VERSION_DE_ALIAS_V11 = "ai-mode-v2"

#: `alias-v11`: alias que además son un sustantivo común del español y que
#: R1 no filtra cuando van con mayúscula (inicio de oración, títulos, otro
#: nombre propio). `brand_id → {variante plegada en minúscula → palabras que,
#: escritas después, SÍ lo dejan contar}`. Medido en `alpha-v1-20260919`
#: con `alias-v10`: de 2.390 apariciones sueltas de «Red», 1.153 van
#: seguidas de «de»/«del» y 523 de otro nombre propio («Red MTS», «Red
#: Dávila», «Red Líbero», «Red Bull»…); las legítimas con mayúscula detrás
#: nombran al sistema: «Red Metropolitana de Movilidad», «Red App».
ALIAS_SUSTANTIVO_COMUN: dict[str, dict[str, frozenset[str]]] = {
    "red-movilidad": {"red": frozenset({
        "metropolitana", "metropolitano", "movilidad", "mobility", "app"})},
}
#: `alias-v12`: frases que contienen el nombre o un alias de una marca y
#: nombran OTRA cosa. `brand_id → expresiones regulares` que se buscan, sin
#: distinguir caja, en el texto normalizado (acentos plegados, sin escapes de
#: markdown ni énfasis), así que se escriben sin tildes. Una aparición de la
#: marca contenida en un tramo de una de sus frases no cuenta. Es la regla 8
#: (la aparición dentro del nombre más largo de otra marca) para nombres que
#: no son marcas del universo. Medido en `beta-v1-20261119` con
#: `alias-v11+u-d1d8767ad6c5`.
#: Cervezas que, junto a «Patagonia» en una lista, dicen que es la cerveza
#: de CCU y no la marca de ropa (`FRASES_AJENAS["patagonia-chile"]`): las
#: del universo en «Bebidas y cervezas» y las artesanales que aparecen en beta.
_CERVEZAS = (r"\b(?:austral|kunstmann|kross|corona|heineken|budweiser|becker|"
             r"cristal|escudo|royal guard|stella artois|michelob ultra|"
             r"polar imperial|volcanes del sur|d'?olbek|guayacan|soko'?s|"
             r"granizo|stones|lager|calafate|szot|mahina)\b")
FRASES_AJENAS: dict[str, tuple[str, ...]] = {
    "radio-agricultura": (
        # El gremio (SNA). «Radio Sociedad Nacional de Agricultura» es el
        # nombre histórico de la radio y sigue contando.
        r"(?<!radio )sociedad nacional de agricultura",
        # El ministerio y sus pares, aquí y en otros países (USDA).
        r"\b(?:ex)?(?:ministerio|ministro|ministra|subsecretaria|"
        r"subsecretario|seremi|secretaria regional ministerial|departamento|"
        r"comision)(?: regional)? de agricultura",
    ),
    "manquehue": (
        # La sanitaria filial de Aguas Andinas.
        r"aguas manquehue",
        # La telefónica del Grupo GTD y sus nombres anteriores.
        r"\bgtd\W{0,3}manquehue", r"telefonica manquehue",
        r"telefonos manquehue", r"manquehue net\b",
        # La avenida y lo que lleva su nombre: direcciones, edificios, sedes
        # (Clínica Alemana), la estación de metro, el cerro y el barrio.
        r"\b(?:av|avda|avenida|calle)\.? ?manquehue",
        r"manquehue (?:norte|nte|sur|oriente|poniente)\b",
        r"clinica alemana\W{0,3}manquehue",
        r"\b(?:plaza|edificio|sede|sector|fitness) manquehue",
        r"\b(?:estacion|metro)(?: de| del)?(?: metro)? manquehue",
        r"escuela militar,? (?:o|y) manquehue",
        r"manquehue,? (?:o|y) escuela militar",
        r"cerro manquehue", r"subir el manquehue",
        r"san cristobal,? (?:o|y) manquehue",
        r"santa maria de manquehue",
    ),
    "patagonia-chile": (
        # La sanitaria de Aysén.
        r"aguas patagonia",
        # La región. La marca no lleva artículo («la Patagonia» es siempre la
        # región en beta) ni gentilicio o punto cardinal detrás.
        r"\bla patagonia",
        r"patagonia (?:chilena|argentina|austral|aysen|norte|sur|occidental|"
        r"insular|profunda|extrema|verde)\b",
        r"\b(?:en|a|hacia|desde|hasta) patagonia\b",
        r"patagonia(?:,? (?:y|o|e|como en))?,? (?:la )?(?:antartica|"
        r"tierra del fuego|argentina|internacional|estrecho de magallanes)",
        r"(?:magallanes|punta arenas),? patagonia",
        r"(?:sur|extremo sur|sur profundo) y patagonia",
        # Nombres propios que la contienen: sede universitaria, fundación,
        # campaña, empresas y centros que no son la marca.
        r"campus (?:sede )?patagonia", r"patagonia azul",
        r"patagonia sin represas", r"patagonia green tech",
        r"multi ?(?:export|x) patagonia", r"\b(?:itv|atc) patagonia",
        # La cerveza Patagonia (CCU), otra marca con el mismo nombre: con
        # «cerveza»/«Cervecería» delante, «(CCU)» detrás, o en una lista
        # junto a otra cerveza.
        r"cervez[ao]s?\W{0,3}patagonia", r"cerveceria patagonia",
        r"patagonia \(ccu\)",
        rf"{_CERVEZAS},? (?:y |o |e )?patagonia",
        rf"patagonia,? (?:y |o |e )?{_CERVEZAS}",
    ),
    "biobiochile": (
        # La empresa de buses; «Bío-Bío» es alias de BioBioChile.
        r"buses bio[- ]?bio",
        # La universidad, la región y el río.
        r"\b(?:universidad|u\.?) del bio[- ]?bio",
        r"region del bio[- ]?bio", r"\brio bio[- ]?bio",
    ),
    # La empresa de buses, con o sin coma y con «y» o «&».
    "paris": (r"talca,? paris (?:y|&) londres",),
    # La banda de espectro móvil AWS (1.700/2.100 MHz), no Amazon Web
    # Services: «AWS» con «banda», «MHz» o «GHz» antes, a menos de 40
    # caracteres en la misma línea («la banda 700 MHz, 68,21 % en AWS»). En
    # beta, las 13 apariciones de la banda tienen una de las tres antes.
    "aws": (r"\b(?:banda|mhz|ghz)\b[^\n]{0,40}?\baws\b",),
    # «Radio Sociedad Nacional de Agricultura», el nombre histórico de la
    # radio, no es el gremio (la contraparte de la frase de la radio).
    "sna": (r"radio sociedad nacional de agricultura",),
    # La marca dermocosmética de L'Oréal.
    "roche": (r"\broche[- ]?posay",),
    # «Bdo.» abrevia Bernardo en la avenida Libertador Bernardo O'Higgins.
    "bdo": (r"\bbdo\.? ?o'?higgins",),
    # «vinos de Chile» con «vinos» en minúscula es la frase común, no el
    # gremio. R1 no la filtra porque «Chile» va con mayúscula; aquí la caja
    # de «vinos» sí se distingue (`(?-i:…)`). En beta las 8 apariciones son
    # «Vinos de Chile», el gremio.
    "vinos-de-chile": (r"(?-i:\bvinos) de chile",),
    # Las de rubros ya medidos (2026-11-21), cada una medida en beta.
    # «United» suelto: la aerolínea en su rubro; fuera, la sigla de Bupa y
    # el grupo de salud estadounidense.
    "united-airlines": (r"british united provident", r"\bunited ?health"),
    # «Vital»: el adjetivo con mayúscula (Ley de Urgencia Vital, «Vital
    # para…» tras dos puntos) y otras marcas («The Vital Brand», «Tu Guía
    # Vital» de PlanVital).
    "vital": (r"urgencia vital", r"riesgo vital", r"the vital brand",
              r"\bguia vital", r"\bvital (?:para|en|si)\b"),
    # «Sol»: Fundación SOL, el distrito minero Filo del Sol, constructoras,
    # malls y buses con «Sol» en el nombre, el sol peruano y el sabor
    # Fanta Sol.
    "sol": (r"\bfundacion sol\b", r"\bdel sol\b", r"costa sol\b",
            r"plaza sol\b", r"\bsol del norte", r"\bsol peruano",
            r"fanta sol"),
    # «Moneda»: el palacio y la calle (direcciones), y la palabra como
    # título de una consideración financiera («Moneda y fiscalidad»,
    # «Moneda de operación», «Moneda. La acción cotiza…»).
    "moneda": (r"\bla moneda\b", r"\bmoneda \d",
               r"\bmoneda,? (?:y|e) (?:fiscalidad|impuestos|horizonte|"
               r"acceso|estructura|financiamiento|vehiculo|componentes)",
               r"\bmoneda, tasas", r"\bmoneda de (?:deuda|sancion|operacion)",
               r"\bdeducible y moneda",
               r"\bmoneda[.:] ?(?:la|el|si|tu|sumas|\w+ cotiza)\b",
               r"\bmoneda alusiva"),
    # «Actual» como adjetivo de un título («Gerente General Actual»,
    # «Situación Actual») o como rótulo («- Actual: RedSalud»).
    "inmobiliaria-actual": (
        r"\b(?:gerente general|gerencia|situacion|estado|contexto"
        r"(?: corporativo)?|liderazgo(?: ejecutivo)?|perfil del servicio|"
        r"controlador)\s+actual\b",
        r"(?:^|[-|*]\s*|\n)\s*actual\s*:"),
    # «Pacific» en nombres de otras empresas.
    "pacific-fitness": (r"multiexport pacific",
                        r"pacific (?:blu|hydro|star|club|alliance|farms|salmon)",
                        r"louisiana-? ?pacific", r"security pacific",
                        r"cebu pacific"),
    # «Energy» en nombres de otras empresas y la estación de servicio.
    "energy": (r"(?:renewable|glen|oil &) energy", r"energy storage",
               r"sesa,? energy"),
    # Los productos de Google no cuentan como Google: Maps,
    # Play, Ads, las reseñas, la búsqueda («primer lugar en Google», «busca
    # … en Google»), Google Partner y la pauta en Google/Meta. La empresa sí
    # cuenta («Google Cloud», «junto a Samsung y Google»).
    "google": (
        r"google (?:maps|play|ads|reviews|pay|flights|translate|sites|"
        r"workspace|gemini|marketing platform|analytics|tag manager|"
        r"search console|drive|gmail|chrome|docs|sheets|meet|wallet|"
        r"shopping|news|trends|my business|business profile|calendar|lens|"
        r"photos|finance|scholar|earth|street view|lighthouse|"
        r"(?:premier )?partners?)\b",
        r"\bpartner (?:certificado )?de google",
        r"\b(?:lugar|top|numero 1|posiciones?|posicionamiento|aparecen?|"
        r"busca|buscar|busque|buscas|resultados) (?:\w+ ){0,6}(?:en|de) google",
        r"\bresenas? (?:\w+ ){0,3}(?:de|en) google",
        r"\b(?:fichas|puntuacion|tienda de apps|billetera|servicios|cuentas) "
        r"de google",
        r"\b(?:estrellas|/5|campanas) en google",
        r"\ben google,? (?:un|una|se)\b",
        r"google,? (?:clutch|tripadvisor|trustpilot)", r"google o trustpilot",
        r"redes sociales,? (?:y |o )?google", r"google,? (?:y |o )?redes sociales",
        r"\(google, redes", r"google ?/ ?meta", r"meta ?/ ?google",
        r"\((?:google, meta|meta, google)", r"reclamos\.cl, google",
    ),
    # El diseñador.
    "ford": (r"tom ford",),
    # El examen de Papanicolau.
    "bilz-y-pap": (r"(?:examen(?:es)?|test|prueba)(?: de)? pap\b",
                   r"\bpap y mamograf"),
    # Las marcas de la selección de diciembre (2026-12-03), cada frase vista
    # en las respuestas de noviembre (`medicion_2026_11`). Son marcas nuevas:
    # sus frases no mueven a ninguna marca que ya estaba.
    # La naviera se escribe en mayúsculas; «One» y «one» son el inglés
    # («One Piece», «Xbox One»), y «MG ONE», «Beyond ONE» y la línea ONE de
    # Consalud son otras cosas.
    "ocean-network-express": (r"(?-i:\b(?:One|one)\b)",
                              r"\b(?:mg|beyond|linea|xbox) one\b"),
    # El courier va en mayúsculas: «Ups» es la interjección, «una UPS» el
    # respaldo eléctrico y «Shape Ups» las zapatillas de Skechers.
    "ups": (r"(?-i:\b(?:Ups|ups)\b)", r"\b(?:una|unas) ups\b",
            r"\bshape ups\b", r"respaldo como ups"),
    # La naviera: no el título de posgrado (MSc) ni el sello pesquero del
    # Marine Stewardship Council.
    "msc": (r"(?-i:\b(?:MSc|Msc)\b)",
            r"marine stewardship council\W{0,4}msc\b",
            r"\bmsc\W{0,4}marine stewardship",
            r"\b(?:sellos?|certificacion(?:es)?|recertificacion|estandar|"
            r"certificad[ao]s?)\W{1,3}(?:\w+\W{1,3}){0,2}msc\b",
            r"\bmsc\W{0,4} (?:\w+ ){0,2}(?:jurel|merluza|anchoveta|sardina|"
            r"pesquerias?)\b",
            r"\bmsc,? (?:y )?marintrust"),
    # La tienda de ropa: no la fruta como sabor (Mango Stones, «Maracuyá,
    # Mango y Sandía») ni el refrán («la sartén por el mango»).
    "mango": (r"\bmango stones\b",
              r"\b(?:lemon|berries|maracuya|sandia|limon|frutilla|durazno)"
              r"\W{1,4}(?:y |o )?mango\b",
              r"\bmango\W{1,4}(?:y |o )?(?:lemon|berries|maracuya|sandia|"
              r"limon|frutilla|durazno)\b",
              r"\bsabor(?:es)? (?:a |de )?mango\b", r"\bpor el mango\b"),
    # La pasarela de pagos: no el flujo de caja ni la suela de Under Armour.
    "flow": (r"\bcash ?flow\b", r"\b(?:ua|under armour) flow\b",
             r"\bsuelas? \W{0,2}flow\b"),
    # La aerolínea: no la Polla Gol.
    "gol-linhas-aereas": (r"\bpolla gol\b",),
    # El mall: no las Medidas Urgentes y Transitorias de la SMA.
    "mercado-urbano-tobalaba": (r"urgentes y transitorias\W{0,4}mut\b",),
    # La farmacia se escribe «La Rebaja»; «la rebaja» y «La rebaja» son el
    # sustantivo.
    "farmacias-la-rebaja": (r"(?-i:\b[Ll]a rebaja\b)",),
    # La inmobiliaria: no el imperativo al comienzo de una oración.
    "grupo-imagina": (r"\bimagina (?:que|un|una|el|la|los|las|tu|tus|si|como|"
                      r"lo|esto|cuando)\b",),
    # La fintech: no el verbo.
    "cumplo": (r"\bcumplo (?:con|en|lo|la|el|los|las|mi|mis|tu|su)\b",),
    # «Gas de Chile» es el plan de ENAP; «el gas de Chile», la frase común.
    "enap": (r"(?-i:\bgas de Chile\b)",),
    # La fuente de soda: no la pizzería escrita sin la «'s».
    "domino": (r"\bdomino'?s? pizza\b",),
}
_RE_FRASES_AJENAS: dict[str, re.Pattern[str]] = {
    b: re.compile("|".join(f"(?:{f})" for f in fs), re.IGNORECASE)
    for b, fs in FRASES_AJENAS.items()}
#: Palabras que, después del alias, lo vuelven sustantivo común.
_PREPOSICIONES_DE_SUSTANTIVO = frozenset({"de", "del"})
#: Lo que puede ir entre el comienzo de una oración y la palabra: espacios,
#: comillas y aperturas. Se salta hacia atrás antes de mirar qué la abre.
_ANTES_DE_PALABRA = " \t\"'“‘«([¿¡"
#: Lo que abre una oración (en el texto normalizado, sin `**` ni `\\`):
#: salto de línea, fin de oración, dos puntos, viñetas, celda de tabla,
#: encabezado y cita. El comienzo del texto también.
_ABRE_ORACION = frozenset("\n.!?:-|#>•")
#: La palabra siguiente: hasta tres espacios o tabs (no salta de línea).
_PALABRA_SIGUIENTE = re.compile(r"[ \t]{1,3}([0-9A-Za-z]+)")

_POR_CONFIG: dict[ConfigMatcher, str] = {c: v for v, c in CONFIGS.items()}
assert len(_POR_CONFIG) == len(CONFIGS), (
    "dos versiones publicadas con la misma config: el rótulo dejaría de ser "
    "una función de la config")

#: Prefijo de los rótulos que **no** son una versión publicada. Una corrida de
#: ablación (`--sin-reglas-ambiguas`) es legítima, pero sus filas no pueden
#: viajar con el rótulo de una versión publicada: acá se rotulan solas y el
#: rótulo dice qué se apagó.
PREFIJO_EXP = "exp:"
_TOKENS = ("sinr1", "sinr2", "r1refinada", "ruido", "solapes", "categoria",
           "madre", "equivoca", "parientes", "aimode", "urlparentesis",
           "sustantivo", "inicio", "aimode2", "frases", "dominio")

#: Separador entre el rótulo de config y la huella del universo.
#:
#: Es **el mismo `+`** que separa los tokens de un rótulo `exp:`, y eso no es
#: un descuido: el sufijo se reconoce por su **forma** (`u-` + hex de largo
#: fijo), nunca por su posición. Ningún token de `_TOKENS` puede tener esa
#: forma, así que `exp:sinr1+sinr2` no se parte por error y
#: `exp:sinr1+sinr2+u-…` se parte bien. La alternativa —un separador
#: exclusivo— habría sido más fácil de escribir y habría dejado el rótulo
#: `exp:` con dos gramáticas distintas conviviendo.
SEPARADOR_UNIVERSO = "+"

#: La forma de una huella, no su valor. **Acá no hay ninguna huella escrita**:
#: pinear un valor pondría rojo todo cambio legítimo del universo, que es
#: exactamente lo que tiene que poder pasar.
_RE_HUELLA = re.compile(
    rf"^{re.escape(PREFIJO_UNIVERSO)}-[0-9a-f]{{{LARGO_HUELLA}}}$")


def es_huella(token: str) -> bool:
    """¿`token` tiene la forma de una huella de universo? Forma, nunca valor."""
    return bool(_RE_HUELLA.match(token))


def partir_version(version: str) -> tuple[str, str | None]:
    """`'alias-v4+u-abc…'` → `('alias-v4', 'u-abc…')`. **Parsea, no adivina.**

    Devuelve `(rótulo de config, huella)`, con `huella=None` cuando el rótulo
    no la lleva — el caso de las filas escritas antes de que la huella
    existiera, que siguen en la tabla y NO se reetiquetaron (ver C10).

    Un sufijo mal formado no se descarta en silencio: queda pegado al rótulo
    de config, y entonces `config_de_version` levanta. Es la diferencia entre
    «este rótulo no lleva huella» y «este rótulo lleva una huella rota», y
    tratarlas igual dejaría pasar un typo como si fuera una fila vieja.
    """
    cabeza, sep, cola = version.rpartition(SEPARADOR_UNIVERSO)
    if sep and es_huella(cola):
        return cabeza, cola
    return version, None


def rotulo_de_version(version: str) -> str:
    """Solo la mitad de config: **qué código** corrió, sin el universo."""
    return partir_version(version)[0]


def universo_de_version(version: str) -> str | None:
    """Solo la huella: **sobre qué inventario** corrió. `None` si no la lleva."""
    return partir_version(version)[1]


def version_de_config(config: ConfigMatcher,
                      universo_version: str | None = None) -> str:
    """Rótulo canónico del par (config, universo). Es total: todo par tiene uno.

    Sin `universo_version` devuelve solo la mitad de config (`alias-v4`), que
    es lo que se usa para **comparar** matchers y lo que sigue viviendo en
    `CONFIGS`. Con huella devuelve el rótulo COMPUESTO, que es lo único que
    puede escribirse en una fila de C10.

    `CONFIGS` y su `assert` no se tocan a propósito: la config sigue siendo
    una sola cosa, el invariante «un rótulo de config por config» se mantiene,
    y el universo entra como una segunda coordenada en vez de multiplicar las
    entradas de la tabla.
    """
    rotulo = _POR_CONFIG.get(config)
    if rotulo is None:
        partes = []
        if not config.aplicar_r1:
            partes.append("sinr1")
        if not config.aplicar_r2:
            partes.append("sinr2")
        if config.r1_refinada:
            partes.append("r1refinada")
        if config.enmascarar_ruido:
            partes.append("ruido")
        if config.suprimir_solapes:
            partes.append("solapes")
        if config.alias_por_categoria:
            partes.append("categoria")
        if config.hija_en_nombre_de_madre:
            partes.append("madre")
        if config.duda_solo_si_equivoca:
            partes.append("equivoca")
        if config.parientes_cuentan_ambas:
            partes.append("parientes")
        if config.ai_mode_fuentes:
            partes.append("aimode")
        if config.url_cierra_parentesis:
            partes.append("urlparentesis")
        if config.alias_sustantivo_comun:
            partes.append("sustantivo")
        if config.sustantivo_al_inicio:
            partes.append("inicio")
        if config.ai_mode_tarjetas_con_titulo:
            partes.append("aimode2")
        if config.frases_ajenas:
            partes.append("frases")
        if config.dominio_en_prosa:
            partes.append("dominio")
        rotulo = PREFIJO_EXP + "+".join(partes)
    if universo_version is None:
        return rotulo
    if not es_huella(universo_version):
        raise ValueError(
            f"{universo_version!r} no tiene forma de huella de universo "
            f"({PREFIJO_UNIVERSO}- + {LARGO_HUELLA} hex). La produce "
            f"`segunlaia.universo_version.huella_universo`; no se escribe a "
            f"mano.")
    return rotulo + SEPARADOR_UNIVERSO + universo_version


def config_de_version(version: str) -> ConfigMatcher:
    """Config de un rótulo. Inversa exacta de `version_de_config` **sobre el
    par**: `version_de_config(config_de_version(v), universo_de_version(v))`
    devuelve `v` para todo rótulo que esta clase sabe producir.

    La huella se parsea y se descarta acá a propósito: no determina la
    config, y quien la necesite la pide con `universo_de_version`. Lo que NO
    pasa es que se adivine — un sufijo que no tiene forma de huella queda
    adentro del rótulo de config y hace levantar.

    Levanta `ValueError` ante un rótulo que esta clase no sabe producir —
    `alias-v2`, un typo, o un `exp:` que no es la forma canónica de su propia
    config. Levantar es el punto: un rótulo que no se entiende no puede
    terminar en una fila de C10.
    """
    rotulo, _ = partir_version(version)
    config = CONFIGS.get(rotulo)
    if config is not None:
        return config
    if rotulo.startswith(PREFIJO_EXP):
        tokens = [t for t in rotulo[len(PREFIJO_EXP):].split("+") if t]
        desconocidos = sorted(set(tokens) - set(_TOKENS))
        if desconocidos:
            raise ValueError(
                f"rótulo experimental con tokens desconocidos {desconocidos}; "
                f"los válidos son {list(_TOKENS)}")
        config = ConfigMatcher(
            aplicar_r1="sinr1" not in tokens,
            aplicar_r2="sinr2" not in tokens,
            r1_refinada="r1refinada" in tokens,
            enmascarar_ruido="ruido" in tokens,
            suprimir_solapes="solapes" in tokens,
            alias_por_categoria="categoria" in tokens,
            hija_en_nombre_de_madre="madre" in tokens,
            duda_solo_si_equivoca="equivoca" in tokens,
            parientes_cuentan_ambas="parientes" in tokens,
            ai_mode_fuentes="aimode" in tokens,
            url_cierra_parentesis="urlparentesis" in tokens,
            alias_sustantivo_comun="sustantivo" in tokens,
            sustantivo_al_inicio="inicio" in tokens,
            ai_mode_tarjetas_con_titulo="aimode2" in tokens,
            frases_ajenas="frases" in tokens,
            dominio_en_prosa="dominio" in tokens,
        )
        canonico = version_de_config(config)
        if canonico != rotulo:
            raise ValueError(
                f"{rotulo!r} no es la forma canónica de esa config: es "
                f"{canonico!r}. Dos rótulos para la misma config romperían el "
                f"anti-join del job de poblado.")
        return config
    raise ValueError(
        f"matcher_version desconocida: {version!r} (rótulo de config "
        f"{rotulo!r}). Publicadas: {sorted(CONFIGS)}. `alias-v1` y `alias-v2` "
        f"se distinguen por la normalización, no por la config, y no se "
        f"pueden pedir por rótulo.")

# --------------------------------------------------------------------------
# Normalización (length-preserving, las dos etapas)
# --------------------------------------------------------------------------

#: Plegado de diacríticos carácter a carácter. Deliberadamente 1:1 — ver el
#: docstring del módulo. Cubre el español y los vecinos que aparecen en
#: nombres de marca chilenos (portugués, alemán, nórdico).
_ACENTOS = "áéíóúüñÁÉÍÓÚÜÑàèìòùÀÈÌÒÙâêîôûÂÊÎÔÛçÇäëïöÄËÏÖãõÃÕåÅøØ"
_BASE    = "aeiouunAEIOUUNaeiouAEIOUaeiouAEIOUcCaeioAEIOaoAOaAoO"
assert len(_ACENTOS) == len(_BASE), "la tabla de plegado tiene que ser 1:1"
_TABLA_ACENTOS = str.maketrans(_ACENTOS, _BASE)

#: URLs y dominios desnudos. El caso que motiva la regla es real y medido:
#: `sitiospublicos.bancochile.cl` dentro de una cita hace matchear el alias
#: `BancoChile`, porque queda entre puntos y el límite de palabra dispara.
#: Un dominio no es una mención — es una nota al pie. Medido sobre las 1.760
#: respuestas de categoría: 2,10 % de los pares (respuesta, marca) con match
#: existen SOLO dentro de una URL.
_URL = re.compile(
    r"(?i)"
    r"https?://\S+"
    r"|www\.[^\s)\]]+"
    r"|(?<![\w.])[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:cl|com|org|net|gov|edu|io|co|info|news|app|ai|me|tv)"
    r"(?![a-z])(?:/[^\s)\]]*)?"
)
#: `alias-v11`: la URL `https?://` admite paréntesis solo en pares
#: (`wiki/X_(banco)`) y termina en un `)` sin pareja. Con `\S+` la URL de
#: `[Cómo llegar](https://…)Jumbo` se llevaba `Jumbo`. Medido con `alias-v10`
#: en `alpha-v1-20260919`: 5 pares (respuesta, marca) distintos, todos en
#: Google AI Mode.
_URL_HASTA_PARENTESIS = re.compile(
    _URL.pattern.replace(r"https?://\S+",
                         r"https?://(?:[^\s()]|\([^\s()]*\))+", 1))
assert _URL_HASTA_PARENTESIS.pattern != _URL.pattern

#: `alias-v13`: dominio desnudo, la forma de la tercera alternativa de `_URL`
#: (mismos sufijos, así que todo lo que encuentra ya está enmascarado) pero
#: entero: no es parte de un host más largo (`.` o `-` antes, `.x` después),
#: de una URL con esquema o ruta (`/` antes o después), de un correo (`@`)
#: ni de un escape. El grupo 1 es el host.
_DOMINIO_DESNUDO = re.compile(
    r"(?i)(?<![\w.@/\\-])"
    r"([a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:cl|com|org|net|gov|edu|io|co|info|news|app|ai|me|tv))"
    r"(?![\w@/]|\.[a-z0-9])"
)
#: Un host con la forma de `_DOMINIO_DESNUDO`, entero: para reconocer los
#: alias que son un dominio («Falabella.com», «Paris.cl»).
_FORMA_DE_DOMINIO = re.compile(
    r"(?i)^[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:cl|com|org|net|gov|edu|io|co|info|news|app|ai|me|tv)$")
#: Texto entre corchetes (grupo 1), con el destino del enlace si lo hay
#: (grupo 2): un enlace markdown o una cita entre corchetes. Lo de adentro no
#: es prosa, salvo el texto de un enlace que es solo un dominio y no es una
#: cita (`_ENLACE_QUE_NOMBRA`).
_ENTRE_CORCHETES = re.compile(r"\[([^\]\n]*)\](\([^)\s]*\))?")
#: Texto de enlace que es solo un dominio, con énfasis o código alrededor:
#: `[Paris.cl](…)`, `[**sumup.cl**](…)`.
_TEXTO_DOMINIO = re.compile(
    r"(?i)^[\s*_`]*[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:cl|com|org|net|gov|edu|io|co|info|news|app|ai|me|tv)[\s*_`]*$")
#: Chip de fuentes de Google AI Mode: el dominio seguido de `+N`
#: (`betterfly.com \+3 [2] [5]`).
_CHIP_DE_CITA = re.compile(r"[ \t]*\\?\+\d")
#: Rótulo de fuentes. Con algo después de los dos puntos
#: («Fuentes: emol.com, df.cl»), lo que sigue en esa línea son fuentes; solo
#: en su línea (un encabezado «### Referencias», «**Fuentes:**»), lo es todo
#: hasta el próximo encabezado markdown o el final.
_ROTULO_FUENTES = re.compile(
    r"(?i)\b(?:fuentes?|referencias?|sources?|references?|bibliograf[ií]a|"
    r"citas?)(?: consultad[ao]s| utilizad[ao]s| principales)?[ \t*_]*:")
_ROTULO_FUENTES_SOLO = re.compile(
    r"(?im)^[ \t>#*_\-•]*(?:fuentes?|referencias?|sources?|references?|"
    r"bibliograf[ií]a|citas?)(?: consultad[ao]s| utilizad[ao]s| "
    r"principales)?[ \t*_:]*$")
_ENCABEZADO_MD = re.compile(r"(?m)^#{1,6}[ \t]")
#: URL con esquema o `www.`, con los paréntesis en pares de
#: `_URL_HASTA_PARENTESIS`: lo de adentro (`…/wiki/X_(falabella.com)`) es
#: parte de la URL aunque la forma del dominio no lo vea.
_URL_ENTERA = re.compile(r"(?i)https?://(?:[^\s()]|\([^\s()]*\))+|www\.[^\s)\]]+")


def dominios_en_prosa(texto: str) -> list[tuple[int, int, str]]:
    """`alias-v13`: los dominios desnudos de `texto` escritos en la prosa,
    como `(ini, fin, host en minúscula)`, 0-based y semiabiertos.

    No son prosa, y no salen: lo que está entre corchetes (el texto y el
    destino de un enlace markdown), salvo el texto de un enlace que es solo
    un dominio y no va entre paréntesis (`- [Paris.cl](…): …` nombra a la
    marca; `([paris.cl](…))` es la cita de ChatGPT), lo que está dentro de una URL con esquema
    o `www.` (`…/wiki/X_(falabella.com)`), el chip de cita de AI Mode (`x.cl +3`),
    lo que sigue a un rótulo de fuentes en su misma línea («Fuentes:
    emol.com») y el bloque bajo un rótulo de fuentes solo en su línea, hasta
    el próximo encabezado. `www.`, esquema, ruta, correo y subdominio los
    descarta la forma (`_DOMINIO_DESNUDO`) o, el subdominio y `www.`, el
    catálogo, que compara el host exacto.
    """
    texto = texto or ""
    fuera = []
    for m in _ENTRE_CORCHETES.finditer(texto):
        cita = (texto[m.start() - 1:m.start()] == "("
                and texto[m.end():m.end() + 1] == ")")
        if m.group(2) and not cita and _TEXTO_DOMINIO.match(m.group(1)):
            fuera.append(m.span(2))          # el texto nombra; el destino no
        else:
            fuera.append(m.span())
    fuera += [(m.start(), m.end()) for m in _URL_ENTERA.finditer(texto)]
    for m in _ROTULO_FUENTES_SOLO.finditer(texto):
        sig = _ENCABEZADO_MD.search(texto, m.end())
        fuera.append((m.start(), sig.start() if sig else len(texto)))
    for m in _ROTULO_FUENTES.finditer(texto):
        fin = texto.find("\n", m.end())
        fuera.append((m.start(), len(texto) if fin < 0 else fin))
    salida = []
    for m in _DOMINIO_DESNUDO.finditer(texto):
        ini, fin = m.span(1)
        if any(a <= ini < z for a, z in fuera):
            continue
        if _CHIP_DE_CITA.match(texto, fin):
            continue
        salida.append((ini, fin, m.group(1).lower()))
    return salida

#: Puntuación tipográfica que los modelos emiten y que los YAML escriben en
#: ASCII. Los tres grupos son 1:1, así que el plegado **sigue preservando el
#: largo** — la propiedad que sostiene `pos_char`.
#:
#: Medido sobre las 442 respuestas de nivel marca que no registraban su propia
#: marca con `alias-v1` (contribución marginal, o sea lo que se pierde si se
#: saca ese grupo y se dejan los otros dos):
#:
#: | grupo | recupera solo | **marginal** |
#: | :- | -: | -: |
#: | apóstrofos | 212 | **104** |
#: | espacios | 207 | **98** |
#: | guiones | 117 | **8** |
#: | **los tres** | | **319 de 442 (72 %)** |
#:
#: Los guiones aportan poco por su cuenta —casi todo lo que arreglan ya lo
#: arreglaba otro grupo— pero entran igual: `Coca‑Cola` con guion de no
#: separación (U+2011) es un caso real y el costo es cero.
_APOSTROFOS = "\u2019\u2018\u02bc\u02b9\u2032\u0060\u00b4\u201b"
_GUIONES = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"
_ESPACIOS = "\u00a0\u202f\u2009\u2007\u2008\u2002\u2003\u2004\u2005\u2006\u3000\u2060"
_PUNTUACION = (_APOSTROFOS + _GUIONES + _ESPACIOS)
_PUNTUACION_BASE = ("'" * len(_APOSTROFOS) + "-" * len(_GUIONES)
                    + " " * len(_ESPACIOS))
assert len(_PUNTUACION) == len(_PUNTUACION_BASE)
_TABLA_PUNTUACION = str.maketrans(_PUNTUACION, _PUNTUACION_BASE)

#: Carácter de palabra, ASCII, igual que `\b` de RE2. Después del plegado de
#: acentos las letras del español ya son ASCII, así que alcanza.
_W = r"[0-9A-Za-z_]"

#: Marcas diacríticas combinantes (Unicode Mn del bloque latino).
#:
#: Medido en `alpha-v1-20260919`: **17 de 36.945 respuestas no vienen en NFC**
#: (5 en gemini, 8 en google_ai_mode, 4 en perplexity, todas de nivel marca).
#: Ahí `Itaú` viaja como `Itau` + U+0301 en vez del carácter precompuesto, y
#: `TRANSLATE` —que es 1:1— no lo pliega. Sin defensa, esas menciones
#: simplemente no se detectan, en silencio.
#:
#: **No se normaliza a NFC el texto**, porque componer acorta la cadena y
#: rompería la propiedad que sostiene `pos_char`. La defensa va en el patrón:
#: cada carácter admite una marca combinante opcional detrás. Así el texto
#: queda intacto, el offset es exacto, y `mencion` sale con la forma literal
#: que apareció — combinante incluida, que es la verdad de lo que se leyó.
_COMBINANTE = "[\u0300-\u036f\u1ab0-\u1aff\u20d0-\u20f0]"
_RE_COMBINANTE = re.compile(_COMBINANTE)


def plegar_acentos(texto: str) -> str:
    """Pliega diacríticos preservando el largo exacto en caracteres."""
    return (texto or "").translate(_TABLA_ACENTOS)


def plegar_puntuacion(texto: str) -> str:
    """Pliega apóstrofos, guiones y espacios tipográficos a su forma ASCII.

    `Watt’s` → `Watt's`, `Coca‑Cola` → `Coca-Cola`, `Uber\u00a0Eats` →
    `Uber Eats`. Sustitución 1:1: el largo no cambia.
    """
    return (texto or "").translate(_TABLA_PUNTUACION)


def plegar(texto: str) -> str:
    """Acentos + puntuación. Length-preserving."""
    return plegar_puntuacion(plegar_acentos(texto))


def enmascarar_urls(texto: str, hasta_parentesis: bool = False) -> str:
    """Reemplaza URLs y dominios por espacios, **uno por carácter**.

    Preserva el largo a propósito: es lo que permite que `pos_char` siga
    siendo un offset válido sobre `answer_text`. `hasta_parentesis`
    (`alias-v11`): `_URL_HASTA_PARENTESIS`.
    """
    patron = _URL_HASTA_PARENTESIS if hasta_parentesis else _URL
    return patron.sub(lambda m: " " * (m.end() - m.start()), texto or "")


#: Puntuación que el markdown escapa con barra invertida. `Coca\-Cola` es
#: `Coca-Cola` con la barra literal en el texto, y aparece en el 99 % de las
#: respuestas de google_ai_mode.
_ESCAPABLES = set("\\`*_{}[]()#+-.!~>|\"'")

#: Marcadores de énfasis que pueden partir un nombre por el medio:
#: `AFP **Uno**` no matchea el alias «AFP Uno». Se quitan runs enteros de
#: `*` y runs de dos o más `_`; el `_` suelto se conserva porque aparece en
#: identificadores y no como énfasis.
_ENFASIS_RUN = re.compile(r"\*+|__+")


def normalizar_con_mapa(texto: str,
                        hasta_parentesis: bool = False) -> tuple[str, list[int]]:
    r"""Texto normalizado **y** el mapa de offsets al original.

    Los pasos de `alias-v1`/`v2` preservaban el largo carácter a carácter, y
    de eso dependía toda la propiedad de `pos_char`. Quitar `\\` y `**` **no
    lo preserva**, así que a partir de `alias-v3` el matcher lleva un mapa:
    `mapa[i]` es el índice en `answer_text` del carácter `i` del texto
    normalizado.

    Con el mapa, **la invariante de C10 se sostiene igual y sin cambiar el
    contrato**: `pos_char` se traduce al offset original, y `mencion` se
    recorta del original entre los dos extremos traducidos — o sea que
    `mencion` sale como `Coca\-Cola`, con la barra, que es literalmente «la
    forma exacta que hizo match, tal como aparece en answer_text».
    """
    base = plegar(enmascarar_urls(texto, hasta_parentesis))  # 1:1
    fuera: list[str] = []
    mapa: list[int] = []
    i, n = 0, len(base)
    while i < n:
        c = base[i]
        if c == "\\" and i + 1 < n and base[i + 1] in _ESCAPABLES:
            i += 1                              # se descarta la barra sola
            continue
        m = _ENFASIS_RUN.match(base, i)
        if m:
            i = m.end()                         # se descarta el run entero
            continue
        fuera.append(c)
        mapa.append(i)
        i += 1
    return "".join(fuera), mapa


def normalizar(texto: str) -> str:
    """Texto normalizado del contrato C10. `len(normalizar(t)) == len(t)`.

    La caja NO se pliega: el patrón lleva `(?i)`. Así la mayúscula original
    queda disponible en el mismo offset, que es lo que necesita la regla R1.

    **Desde `alias-v3` el matcher usa `normalizar_con_mapa`**, porque quitar
    markdown ya no preserva el largo. Esta función se conserva para los usos
    que sí necesitan un texto del mismo largo que el original.
    """
    return plegar(enmascarar_urls(texto))


# --------------------------------------------------------------------------
# Reglas de nombres ambiguos
# --------------------------------------------------------------------------

def es_alias_numerico(variante: str) -> bool:
    """R2 — la variante no tiene ninguna letra.

    Hoy afecta a exactamente una del universo: `13`, alias de Canal 13, que
    matchea `13 %` y `13 de agosto`. Medido: 228 menciones fantasma, **cero**
    dentro de la propia categoría. `Canal 13` y `Trece` siguen valiendo.
    """
    return not re.search(r"[A-Za-z]", plegar(variante))


def exige_mayuscula(brand: Brand, variante: str) -> bool:
    """R1 — ¿esta variante solo cuenta si NO viene en minúscula?

    Aplica a toda variante de una marca `riesgo_matching='alto'`. Los casos
    que motivan la regla son palabras corrientes del español que además son
    marcas: `Líder` aparece en 564 respuestas de otras categorías ("el líder
    del mercado"), `Red` en 388 ("una amplia red de sucursales"), `La Red` en
    126 ("la red metropolitana").

    **La prueba es `islower()`, no `isupper()`.** No es lo mismo: `"2"` no es
    ni una cosa ni la otra, y con `isupper()` la regla mataba las 10 menciones
    legítimas de `24 Horas` y las 12 de `18 de Septiembre` — marcas cuyo
    nombre empieza con un dígito, donde la caja simplemente no informa nada.
    Se rechaza solo cuando el primer carácter es una letra minúscula.

    **Excepción por grafía canónica:** si el YAML escribe la variante en
    minúscula, la marca se llama así de verdad y la regla no aplica. Hoy el
    único caso es `abc`, y es también la única baja legítima que la regla
    produjo en la revisión una-por-una de sus descartes intra-categoría.
    """
    if brand.riesgo_matching != "alto":
        return False
    return not variante.strip()[:1].islower()


def _patron_variante(variante: str) -> str:
    r"""Patrón de una variante: guardas de límite de palabra a los dos lados,
    y tolerancia a marcas combinantes entre carácter y carácter.

    Las guardas son lookarounds (`(?<!\w)` / `(?!\w)`), no `\b`. La
    diferencia importa en las 4 variantes del universo que terminan en punto
    (`Banco de Chile S.A.` y tres más): `\b` exigiría una transición y
    nunca matchearía, mientras que `(?!\w)` se satisface con un espacio o
    con el fin de la cadena.
    """
    n = plegar(variante)
    cuerpo = _COMBINANTE + "*"
    cuerpo = cuerpo.join(re.escape(c) for c in n) + _COMBINANTE + "*"
    return r"(?<!" + _W + r")" + cuerpo + r"(?!" + _W + r")"


# --------------------------------------------------------------------------
# Matcher
# --------------------------------------------------------------------------

#: Valores de `Mencion.dudosa_tipo` / `menciones.dudosa_tipo`.
TIPO_NOMBRE_LARGO = "nombre_largo"
TIPO_ALIAS_COMPARTIDO = "alias_compartido"
TIPOS_DE_DUDA = (TIPO_NOMBRE_LARGO, TIPO_ALIAS_COMPARTIDO)


@dataclass(frozen=True)
class Mencion:
    """Una fila de `segunlaia.menciones` (C10), antes del `orden`."""
    response_id: str
    run_id: str
    matcher_version: str
    brand_id: str | None
    mencion: str        # forma exacta, con la caja de answer_text
    pos_char: int       # 1-based
    veces: int
    metodo: str
    confianza: str | None
    #: Doble nombramiento (`alias-v6`): `brand_id` de la marca de
    #: nombre más largo que contiene a ESTA en la misma respuesta, cuando ESTA
    #: marca además aparece suelta (la fila existe porque alguna aparición
    #: sobrevivió a la supresión). `None` en toda otra fila y en toda config
    #: sin `suprimir_solapes`. No entra en `mencion_id`.
    dudosa_por: str | None = None
    #: Qué clase de duda es `dudosa_por`: `TIPO_NOMBRE_LARGO` (regla
    #: 9, `dudosa_por` = marca larga contenedora) o `TIPO_ALIAS_COMPARTIDO`
    #: (regla 10, `dudosa_por` = la otra marca del alias). `None` si y solo si
    #: `dudosa_por` es `None`. Si una fila cae en las dos, gana la regla 9
    #: (la que ya fijó `dudosa_por`). No entra en `mencion_id`.
    dudosa_tipo: str | None = None

    @property
    def mencion_id(self) -> str:
        return mencion_id(self.response_id, self.brand_id, self.mencion,
                          self.matcher_version)


def mencion_id(response_id: str, brand_id: str | None, mencion: str,
               matcher_version: str) -> str:
    """Hash de identidad de C10. Misma convención que C1: campos null como
    cadena vacía, separador `|`, hex."""
    cadena = "|".join([response_id, brand_id or "", mencion, matcher_version])
    return hashlib.sha256(cadena.encode("utf-8")).hexdigest()


#: Centinela de «el llamador no pasó la categoría» (distinto de `None`, que
#: significa «la categoría de esta respuesta no se pudo determinar»).
_OMITIDA = object()


class MatcherAlias:
    """Matcher determinista del universo Alpha.

    Un patrón por marca (alternación de `name` + `aliases`, de más largo a
    más corto para reportar la forma más específica: `Clínica Alemana de
    Santiago` antes que `Alemana`), más un prefiltro por subcadena que evita
    correr 427 regex sobre cada respuesta.

    **El comportamiento no se pide por separado del rótulo.** Se construye
    con `matcher_version` (y el constructor deriva la config) o con `config`
    (y el constructor deriva el rótulo). Pasar los dos vale solo si son
    consistentes; si no, levanta. No hay forma de escribir filas rotuladas
    `alias-v4` con R1 vieja, ni `alias-v3` con R1 refinada.

    `r1_refinada` (vigente desde `alias-v4`) — variante de R1 que rechaza un
    tramo solo si tiene letras y **ninguna** es mayúscula, en vez de mirar
    solo la primera. Rescata `casinos Dreams`, `cervecería Escudo` y
    `cecinas PF`, donde la marca está en mayúscula pero la primera palabra
    del alias es un sustantivo común. Se midió dos veces antes de adoptarla:

    * Solo a nivel categoría (2026-09-23): empate. +11 menciones de marca y
      +20 falsos positivos fuera de categoría, con **cero** cambio dentro de
      categoría, que era lo único que usaba Visibilidad entonces.
    * Con la ficha por marca ya entregable (2026-09-25): **+12 menciones
      reales** de nivel marca —`enjoy` 5, `dreams` 2, `cerveza-cristal` 2,
      `pf-alimentos` 2, `cerveza-escudo` 1— y, a nivel categoría, −6 netas.

    Con el criterio nuevo el balance se dio vuelta y se adoptó en `alias-v4`
    (2026-10-01). `alias-v3` se sigue pudiendo construir —y sus filas siguen
    en la tabla— para poder medir el delta.
    """

    def __init__(self, brands: list[Brand],
                 matcher_version: str | None = None,
                 config: ConfigMatcher | None = None):
        # La huella del universo **no es un parámetro**. Se deriva de las
        # marcas que este matcher realmente cargó, y esa es la única razón
        # por la que no se pueden escribir filas rotuladas `…+u-xxxx` con
        # otro inventario en memoria. Si entrara por el constructor sería una
        # etiqueta que alguien escribe, que es el defecto que vino a cerrar.
        universo = huella_universo(brands)
        if matcher_version is None and config is None:
            matcher_version = MATCHER_VERSION
        if matcher_version is not None:
            # Valida el rótulo SIEMPRE, se haya pasado config o no: así un
            # sufijo mal formado levanta acá y no se cuela como "sin huella".
            derivada = config_de_version(matcher_version)
            if config is None:
                config = derivada
            elif config != derivada:
                raise ValueError(
                    f"la config {config} se rotula "
                    f"{version_de_config(config)!r}, no "
                    f"{rotulo_de_version(matcher_version)!r}. El rótulo sale "
                    f"de la config: no se pasan los dos para que digan cosas "
                    f"distintas.")
            pedida = universo_de_version(matcher_version)
            if pedida is not None and pedida != universo:
                raise ValueError(
                    f"se pidió el universo {pedida!r} y este matcher cargó "
                    f"{universo!r} ({len(brands)} marcas). La huella se "
                    f"deriva del universo en memoria: una fila rotulada "
                    f"{pedida!r} tiene que haber salido de ESE inventario, "
                    f"así que no hay forma de pedirlo y correr otro.")
        if config.ai_mode_tarjetas_con_titulo and not config.ai_mode_fuentes:
            raise ValueError(
                "`ai_mode_tarjetas_con_titulo` extiende la regla 11 y no "
                "existe sin `ai_mode_fuentes`.")
        self._config = config
        self._universo_version = universo
        #: Regla 11: catálogo de dominios oficiales, la copia congelada del
        #: árbol. No es un parámetro, por la misma razón que la huella del
        #: universo: tiene que ser la fijada para el rótulo.
        self._catalogo: AM.CatalogoDominios | None = None
        #: `alias-v13`: host exacto -> brand_id, del catálogo congelado y de
        #: los alias que son un dominio. Un host de dos marcas no está.
        self._dominio_marca: dict[str, str] = {}
        if config.ai_mode_fuentes or config.dominio_en_prosa:
            dominios = AM.cargar_dominios()
            huella = AM.huella_dominios(dominios)
            if huella != DOMINIOS_DE_ALIAS_V10:
                raise ValueError(
                    f"el catálogo de dominios cargado es {huella!r} y "
                    f"{version_de_config(config)!r} se definió con "
                    f"{DOMINIOS_DE_ALIAS_V10!r}: cambiar el catálogo "
                    f"cambia las menciones y exige un rótulo nuevo.")
            ids = {b.brand_id for b in brands}
            self._catalogo = AM.CatalogoDominios(
                {b: d for b, d in dominios.items() if b in ids})
            if config.dominio_en_prosa:
                self._dominio_marca = _dominio_marca(
                    brands, self._catalogo.dominios)
        self._matcher_version = version_de_config(config, universo)
        aplicar_r1, aplicar_r2 = config.aplicar_r1, config.aplicar_r2
        self._brands = {b.brand_id: b for b in brands}
        self._patrones: dict[str, re.Pattern[str]] = {}
        self._mayuscula: dict[str, set[str]] = {}   # brand_id -> variantes normalizadas
        self._prefiltro: list[tuple[str, str]] = []  # (variante en minúscula, brand_id)
        for b in brands:
            variantes = []
            vistas: set[str] = set()
            for v in [b.name, *b.aliases]:
                if aplicar_r2 and es_alias_numerico(v):
                    continue
                n = plegar(v)
                if not n.strip() or n.lower() in vistas:
                    continue
                vistas.add(n.lower())
                variantes.append(v)
                if aplicar_r1 and exige_mayuscula(b, v):
                    self._mayuscula.setdefault(b.brand_id, set()).add(n.lower())
            if not variantes:
                continue
            variantes.sort(key=lambda v: (-len(plegar(v)), v))
            self._patrones[b.brand_id] = re.compile(
                "|".join(_patron_variante(v) for v in variantes), re.IGNORECASE)
            for v in variantes:
                self._prefiltro.append((plegar(v).lower(), b.brand_id))
        #: Hija -> (madre, nombre de la hija, nombre de la madre),
        #: ambos nombres plegados y en minúscula, solo para los pares donde el
        #: nombre de la hija está, como palabra, dentro del nombre de su madre
        #: DIRECTA. Se calcula siempre (es dato del universo); solo lo usa una
        #: config con `hija_en_nombre_de_madre`.
        self.hija_en_madre: dict[str, tuple[str, str, str]] = {}
        for b in brands:
            madre = self._brands.get(b.marca_madre) if b.marca_madre else None
            if madre is None:
                continue
            nh, nm = _clave_de_nombre(b.name), _clave_de_nombre(madre.name)
            if nh and nh != nm and re.search(
                    rf"(?<!\w){re.escape(nh)}(?!\w)", nm):
                self.hija_en_madre[b.brand_id] = (madre.brand_id, nh, nm)
        #: brand_id -> parientes con los que comparte texto: ascendientes,
        #: descendientes y hermanas (`_parientes`) tales que un nombre o alias
        #: de uno está, como palabra, dentro de un nombre o alias del otro.
        #: Simétrica. Es dato del universo; solo lo usa una config con
        #: `parientes_cuentan_ambas`.
        self.parientes: dict[str, frozenset[str]] = {}
        claves = {b.brand_id: _claves(b) for b in brands}
        for a, familia in _parientes(brands).items():
            con_texto = frozenset(
                b for b in familia
                if any(_contiene(x, y) or _contiene(y, x)
                       for x in claves[a] for y in claves[b]))
            if con_texto:
                self.parientes[a] = con_texto
        #: brand_id -> claves (`_clave_de_nombre`) de su nombre y de
        #: cada alias, numéricos incluidos. Es dato del universo; solo lo usa
        #: una config con `duda_solo_si_equivoca`.
        self.variantes: dict[str, tuple[str, ...]] = {
            b.brand_id: tuple(dict.fromkeys(
                k for k in (_clave_de_nombre(v) for v in [b.name, *b.aliases])
                if k))
            for b in brands}

    # -- API ---------------------------------------------------------------

    @property
    def config(self) -> ConfigMatcher:
        """Solo lectura: el rótulo escrito se deriva de ella."""
        return self._config

    @property
    def universo_version(self) -> str:
        """Huella del inventario de alias que este matcher cargó.

        Solo lectura, y sin setter: es la mitad del rótulo que dice **sobre
        qué** corrió el matcher. Si fuera asignable, un `m.universo_version =
        …` bastaría para escribir 140.000 filas que dicen haber salido de un
        inventario que nunca estuvo en memoria.
        """
        return self._universo_version

    @property
    def matcher_version(self) -> str:
        """El rótulo COMPUESTO que viaja en cada fila: `<config>+<universo>`.

        Solo lectura por la misma razón que `r1_refinada`: es un derivado, y
        un derivado asignable deja de ser una garantía.
        """
        return self._matcher_version

    @property
    def r1_refinada(self) -> bool:
        """Solo lectura **a propósito**: es un atributo derivado del rótulo.
        Si fuera asignable, bastaría un `m.r1_refinada = True` para producir
        filas `alias-v3` con el comportamiento de `v4`."""
        return self._config.r1_refinada

    def menciones(self, response_id: str, run_id: str,
                  answer_text: str, *, plataforma: str | None = None,
                  sources: list[dict] | None = None,
                  categoria_id=_OMITIDA, raw_item=_OMITIDA) -> list[Mencion]:
        """Menciones de una respuesta, ordenadas por `pos_char`.

        Una fila por marca: la PRIMERA aparición fija `pos_char` y la forma
        reportada; `veces` cuenta todas las apariciones de esa marca.

        `plataforma` y `sources` (C1) solo los lee una config con
        `enmascarar_ruido` (`alias-v5`), y solo actúan si la plataforma es
        `PLATAFORMA_RUIDO`. Con esa config `plataforma` es **obligatoria**:
        omitirla dejaría sin enmascarar, en silencio, filas rotuladas
        `alias-v5`. Con las demás configs se ignoran.

        `categoria_id` solo lo lee una config con
        `alias_por_categoria` (`alias-v6`): la categoría de la respuesta, que
        resuelve `categoria_de`. `None` = no se pudo determinar (todo alias
        compartido queda dudoso). **Omitirla** desactiva la regla (el alias
        compartido sigue como antes): lo hace el llamador que no lee
        categorías, y `poblar_menciones` la pasa siempre.

        `raw_item` (C1) solo lo lee una config con `ai_mode_fuentes`
        (`alias-v10`) en `google_ai_mode`, para las tarjetas de lugar. Ahí es
        **obligatorio**: `None` dice «la fila no tiene crudo» (sin tarjetas),
        omitirlo levanta.
        """
        crudo = answer_text or ""
        if not crudo.strip():
            return []
        todos, dudosas, tipos, mapa = self._aciertos(
            crudo, plataforma, sources, categoria_id, raw_item)
        salida: list[Mencion] = []
        for brand_id, aciertos in todos.items():
            if not aciertos:
                continue
            primera = aciertos[0]
            brand = self._brands[brand_id]
            # Los dos extremos se traducen al original con el mapa. El tramo
            # resultante puede ser MÁS LARGO que el match —incluye el `\` de
            # `Coca\-Cola` o los `**` de `AFP **Uno**`— y eso es correcto:
            # `mencion` es la forma exacta tal como aparece en `answer_text`,
            # que es lo que mantiene en pie la invariante de C10.
            ini = mapa[primera.start()]
            fin = mapa[primera.end() - 1] + 1
            salida.append(Mencion(
                response_id=response_id,
                run_id=run_id,
                matcher_version=self.matcher_version,
                brand_id=brand_id,
                mencion=crudo[ini:fin],
                pos_char=ini + 1,                      # C10 es 1-based
                veces=len(aciertos),
                metodo="alias",
                confianza=brand.riesgo_matching or None,
                dudosa_por=dudosas.get(brand_id),
                dudosa_tipo=tipos.get(brand_id),
            ))
        # **El desempate no es decorativo.** `candidatas` es un set, y la
        # iteración de un set de strings depende de PYTHONHASHSEED, que se
        # aleatoriza por proceso. Sin la clave completa, dos corridas del job
        # asignan `orden` distinto a dos marcas que empiezan en el mismo
        # offset —`BCI Seguros` matchea `bci` y `bci-seguros` en el mismo
        # `pos_char`— y C10 promete que `orden` es determinista. Medido: sin
        # esta clave salen 4 órdenes distintos en 40 semillas.
        salida.sort(key=lambda m: (m.pos_char, m.brand_id or "", m.mencion))
        return salida

    def apariciones(self, answer_text: str, *, plataforma: str | None = None,
                    sources: list[dict] | None = None,
                    categoria_id=_OMITIDA,
                    raw_item=_OMITIDA) -> dict[str, list[tuple[int, int]]]:
        """TODAS las apariciones que `menciones` cuenta, por marca:
        `{brand_id: [(ini, fin), …]}`, 0-based y semiabiertas sobre
        `answer_text`, en orden de aparición.

        Mismo recorrido que `menciones` (`_aciertos`: ruido, normalización,
        R1/R2, reglas 8–10), así que para toda marca con fila
        `answer_text[ini:fin]` de la primera es `mencion`, `ini + 1` es
        `pos_char` y el largo de la lista es `veces`. Mismos argumentos y
        misma semántica de `categoria_id` omitida.
        """
        crudo = answer_text or ""
        if not crudo.strip():
            return {}
        todos, _, _, mapa = self._aciertos(crudo, plataforma, sources,
                                           categoria_id, raw_item)
        return {b: [(mapa[m.start()], mapa[m.end() - 1] + 1) for m in ms]
                for b, ms in todos.items() if ms}

    def _aciertos(self, crudo: str, plataforma, sources, categoria_id,
                  raw_item=_OMITIDA):
        """`(todos, dudosas, tipos, mapa)`: los aciertos aceptados por marca
        sobre el texto normalizado, después de las reglas 8–10, y el mapa al
        original. Lo comparten `menciones` y `apariciones`."""
        limpio = self._sin_ruido(crudo, plataforma, sources, raw_item)
        texto, mapa = self._normalizar(limpio)
        # El prefiltro solo genera candidatas, así que ahí sí se pueden
        # borrar las combinantes: no se usa ningún offset de `bajo`.
        bajo = _RE_COMBINANTE.sub("", texto).lower()
        candidatas = {bid for var, bid in self._prefiltro if var in bajo}
        todos = {
            brand_id: [
                m for m in self._patrones[brand_id].finditer(texto)
                if self._acepta(brand_id, m, texto, crudo, mapa)
            ] for brand_id in candidatas
        }
        dudosas: dict[str, str] = {}
        tipos: dict[str, str] = {}
        if self._config.suprimir_solapes:
            todos, dudosas = self._separar_solapes(todos)
            tipos = {b: TIPO_NOMBRE_LARGO for b in dudosas}
            if self._config.alias_por_categoria and categoria_id is not _OMITIDA:
                todos, dudosas = self._alias_por_categoria(
                    todos, dudosas, categoria_id)
                # Las que la regla 10 agregó; una de la regla 9 conserva su tipo.
                tipos.update({b: TIPO_ALIAS_COMPARTIDO
                              for b in dudosas if b not in tipos})
        if self._config.ai_mode_fuentes and plataforma == AM.PLATAFORMA:
            todos = self._con_tarjetas(todos, dudosas, tipos, crudo, mapa,
                                       raw_item)
        if self._config.dominio_en_prosa:
            todos = self._con_dominios(todos, dudosas, tipos, limpio, texto,
                                       mapa)
        return todos, dudosas, tipos, mapa

    def _con_dominios(self, todos, dudosas, tipos, limpio, texto, mapa):
        """`alias-v13`: suma a `todos` cada dominio en prosa
        (`dominios_en_prosa` sobre el texto sin ruido ni fuentes de AI Mode)
        que es exactamente el de una marca (`_dominio_marca`). Va al final,
        como la regla 11: el dominio está enmascarado, así que ningún alias
        lo solapa ni lo comparte. Una marca con dominio no queda dudosa: el
        dominio no es equívoco."""
        nuevas = {b: list(ms) for b, ms in todos.items()}
        for ini, fin, host in dominios_en_prosa(limpio):
            b = self._dominio_marca.get(host)
            if b is None:
                continue
            i = bisect.bisect_left(mapa, ini)
            j = i + (fin - ini)
            if j > len(mapa) or mapa[i] != ini or mapa[j - 1] != fin - 1:
                continue                     # el texto no está entero
            if texto[i:j].strip():
                continue                     # no estaba enmascarado
            nuevas.setdefault(b, []).append(_Acierto(i, j))
            dudosas.pop(b, None)
            tipos.pop(b, None)
        for ms in nuevas.values():
            ms.sort(key=lambda m: m.start())
        return nuevas

    def _con_tarjetas(self, todos, dudosas, tipos, crudo, mapa, raw_item):
        """Regla 11: suma a `todos` la aparición `Sitio web` de cada tarjeta
        de lugar cuyo link atribuye `self._catalogo` a una marca (el catálogo
        ya viene recortado al universo). Va DESPUÉS de las reglas 8 a 10: el texto `Sitio web` no
        contiene ningún alias, así que no solapa ni comparte tramo. Una marca
        con tarjeta no queda dudosa: la tarjeta no es equívoca."""
        if raw_item is _OMITIDA:
            raise ValueError(
                f"{self._matcher_version!r} atribuye las tarjetas de lugar de "
                f"{AM.PLATAFORMA} con `raw_item`; sin él las filas saldrían "
                f"rotuladas como si las hubiera mirado. Pasar `raw_item=None` "
                f"si la fila no tiene crudo.")
        nuevas = {b: list(ms) for b, ms in todos.items()}
        estricta = self._config.ai_mode_tarjetas_con_titulo
        for t in AM.tarjetas(crudo, raw_item, estricta):
            b = self._catalogo.marca_de(t.enlace)
            if b is None:
                continue
            i = bisect.bisect_left(mapa, t.ini)
            j = i + (t.fin - t.ini)
            if j > len(mapa) or mapa[i] != t.ini or mapa[j - 1] != t.fin - 1:
                continue                     # el texto no está entero
            nuevas.setdefault(b, []).append(_Acierto(i, j))
            dudosas.pop(b, None)
            tipos.pop(b, None)
        for ms in nuevas.values():
            ms.sort(key=lambda m: m.start())
        return nuevas

    def _separar_solapes(self, apariciones):
        """`_separar_solapes` con la excepción de la hija en el nombre de su madre (`alias-v7`),
        la equivocidad (`alias-v8`) y los parientes (`alias-v9`) si
        la config las pide. La usa también la ficha del back-office."""
        perdon = (self.hija_en_madre
                  if self._config.hija_en_nombre_de_madre else None)
        variantes = (self.variantes
                     if self._config.duda_solo_si_equivoca else None)
        parientes = (self.parientes
                     if self._config.parientes_cuentan_ambas else None)
        return _separar_solapes(apariciones, perdon, variantes, parientes)

    def categoria_de(self, level: str | None, category_id: str | None,
                     brand_id: str | None) -> str | None:
        """Categoría de una respuesta.

        Con `category_id` (respuesta de nivel categoría): ese. Sin él
        (respuesta de nivel marca, C1: `category_id` nulo): la categoría
        PRINCIPAL de la marca preguntada. `None` si no se puede determinar
        (marca desconocida o sin categoría); no se adivina.
        """
        if category_id:
            return category_id
        marca = self._brands.get(brand_id) if brand_id else None
        return (marca.category_id or None) if marca else None

    def _alias_por_categoria(self, apariciones, dudosas, categoria):
        """Alias compartido (`alias-v6`), DESPUÉS de la supresión de
        solapes. Un grupo es el mismo tramo exacto en dos o más marcas.

        * Una sola marca del grupo tiene `categoria` entre sus categorías: las
          demás pierden esa aparición.
        * Ninguna o más de una (o categoría desconocida): todas la conservan y
          quedan dudosas, con `dudosa_por` = la otra marca de menor brand_id.
        * Una marca con apariciones sin ambigüedad ignora las ambiguas: esas
          no la acreditan, y no hay duda que resolver. Si solo tiene
          ambiguas, la fila sale dudosa. Una duda de la supresión de
          solapes (regla 9) conserva su `dudosa_por`.
        """
        grupos: dict[tuple[int, int], set[str]] = {}
        for b, ms in apariciones.items():
            for m in ms:
                grupos.setdefault((m.start(), m.end()), set()).add(b)
        perdidos: dict[str, set] = {}
        inciertos: dict[str, set] = {}
        rival: dict[str, str] = {}
        for tramo, bs in grupos.items():
            if len(bs) < 2:
                continue
            ganan = [b for b in bs if categoria is not None
                     and categoria in self._brands[b].category_ids]
            if len(ganan) == 1:
                for b in bs - set(ganan):
                    perdidos.setdefault(b, set()).add(tramo)
                continue
            for b in bs:
                inciertos.setdefault(b, set()).add(tramo)
                otra = min(bs - {b})
                rival[b] = min(rival.get(b, otra), otra)
        vivas: dict[str, list] = {}
        nuevas = dict(dudosas)
        for b, ms in apariciones.items():
            ms = [m for m in ms if (m.start(), m.end()) not in perdidos.get(b, ())]
            dudas = [m for m in ms if (m.start(), m.end()) in inciertos.get(b, ())]
            limpias = [m for m in ms if m not in dudas]
            if limpias:
                ms = limpias
            elif dudas:
                nuevas.setdefault(b, rival[b])
            vivas[b] = ms
        return vivas, nuevas

    def _sin_ruido(self, crudo: str, plataforma: str | None,
                   sources: list[dict] | None, raw_item=_OMITIDA) -> str:
        """`crudo` con el ruido de Copilot (`enmascarar_ruido`) o el bloque
        de fuentes de AI Mode (`ai_mode_fuentes`, regla 11) reemplazados por
        espacios (mismo largo, así que los offsets siguen siendo los del
        original). Con `ai_mode_tarjetas_con_titulo`, también la cola de Maps
        de cada tarjeta (`ai_mode.colas_de_tarjetas`), que sale de `raw_item`:
        ahí omitirlo levanta, igual que en `_con_tarjetas`. Identidad en las
        demás plataformas."""
        cfg = self._config
        if not (cfg.enmascarar_ruido or cfg.ai_mode_fuentes):
            return crudo
        if plataforma is None:
            raise ValueError(
                f"{self._matcher_version!r} enmascara según la plataforma y "
                f"necesita `plataforma` (y `sources`) para decidir; sin ella "
                f"las filas saldrían rotuladas como enmascaradas sin estarlo.")
        if cfg.enmascarar_ruido and plataforma == PLATAFORMA_RUIDO:
            return enmascarar_ruido(crudo, ruido_copilot(crudo, sources))
        if cfg.ai_mode_fuentes and plataforma == AM.PLATAFORMA:
            intervalos = AM.bloque_referencias(crudo)
            if cfg.ai_mode_tarjetas_con_titulo:
                if raw_item is _OMITIDA:
                    raise ValueError(
                        f"{self._matcher_version!r} enmascara la cola de las "
                        f"tarjetas de {AM.PLATAFORMA} con `raw_item`; sin él "
                        f"las filas saldrían rotuladas como si la hubiera "
                        f"mirado. Pasar `raw_item=None` si la fila no tiene "
                        f"crudo.")
                intervalos += AM.colas_de_tarjetas(crudo, raw_item)
            return enmascarar_ruido(crudo, intervalos)
        return crudo

    def _normalizar(self, crudo: str) -> tuple[str, list[int]]:
        """Punto de extensión para comparar versiones del matcher.

        Existe para que un test pueda revivir el comportamiento de `alias-v2`
        con una **subclase** en vez de un monkeypatch. No es un hook de
        configuración: producción siempre usa `normalizar_con_mapa`, con el
        final de URL que pide la config.
        """
        return normalizar_con_mapa(crudo,
                                   self._config.url_cierra_parentesis)

    def _acepta(self, brand_id: str, m: re.Match[str], texto: str,
                crudo: str, mapa: list[int]) -> bool:
        """R1 aplicada a UNA ocurrencia concreta.

        Mira la caja en el texto ORIGINAL, así que el offset hay que
        traducirlo con el mapa: desde `alias-v3` los índices del texto
        normalizado y los del original ya no coinciden.
        """
        if (self._config.alias_sustantivo_comun
                and _es_sustantivo_comun(brand_id, m, texto)):
            return False
        if (self._config.sustantivo_al_inicio
                and _sustantivo_al_inicio(brand_id, m, texto)):
            return False
        if (self._config.frases_ajenas
                and _en_frase_ajena(brand_id, m, texto)):
            return False
        exigen = self._mayuscula.get(brand_id)
        if not exigen:
            return True
        if texto[m.start():m.end()].lower() not in exigen:
            return True
        i = mapa[m.start()]
        if not self.r1_refinada:
            return not crudo[i:i + 1].islower()
        # R1 refinada, vigente desde `alias-v4`: rechaza solo si el tramo
        # tiene letras y ninguna es mayúscula.
        j = mapa[m.end() - 1] + 1
        letras = [c for c in crudo[i:j] if c.isalpha()]
        return True if not letras else any(c.isupper() for c in letras)


def _es_sustantivo_comun(brand_id: str, m: re.Match[str], texto: str) -> bool:
    """`alias-v11`: ¿esta aparición de un alias de `ALIAS_SUSTANTIVO_COMUN`
    es el sustantivo común? Lo es si la palabra que sigue (en el texto
    normalizado, sin salto de línea) es «de»/«del» o empieza con mayúscula y
    no está en la lista de la variante: «Red de salud», «Red UC Christus».
    Seguida de minúscula, de puntuación o de nada, cuenta: «el sistema Red,»,
    «Red integra»."""
    permitidas = ALIAS_SUSTANTIVO_COMUN.get(brand_id, {}).get(
        m.group(0).lower())
    if permitidas is None:
        return False
    siguiente = _PALABRA_SIGUIENTE.match(texto, m.end())
    if siguiente is None:
        return False
    palabra = siguiente.group(1)
    if palabra.lower() in _PREPOSICIONES_DE_SUSTANTIVO:
        return True
    return palabra[:1].isupper() and palabra.lower() not in permitidas


def _sustantivo_al_inicio(brand_id: str, m: re.Match[str], texto: str) -> bool:
    """`alias-v11`: ¿esta aparición de un alias de `ALIAS_SUSTANTIVO_COMUN`
    abre una oración (`_ABRE_ORACION`, saltando `_ANTES_DE_PALABRA`) y la
    sigue una palabra en minúscula? Entonces la mayúscula es la de la
    oración y la palabra es el sustantivo: «- Red física…», «Red global de
    pagos». En medio de la oración no aplica: «el modelo de Red separa…»."""
    if m.group(0).lower() not in ALIAS_SUSTANTIVO_COMUN.get(brand_id, {}):
        return False
    siguiente = _PALABRA_SIGUIENTE.match(texto, m.end())
    if siguiente is None or not siguiente.group(1)[:1].islower():
        return False
    antes = texto[:m.start()].rstrip(_ANTES_DE_PALABRA)
    return not antes or antes[-1] in _ABRE_ORACION


def _en_frase_ajena(brand_id: str, m: re.Match[str], texto: str) -> bool:
    """`alias-v12`: ¿esta aparición queda dentro de un tramo de una frase de
    `FRASES_AJENAS` de su marca? «Aguas Manquehue» contiene a «Manquehue»;
    «Manquehue» suelto o «Inmobiliaria Manquehue» no están en ninguna."""
    patron = _RE_FRASES_AJENAS.get(brand_id)
    if patron is None:
        return False
    return any(f.start() <= m.start() and m.end() <= f.end()
               for f in patron.finditer(texto))


#: `alias-v13`: rubros de medios (`tipo_consumo: medios` en
#: `data/categories.alpha.yaml`). Sus marcas no entran a la regla de dominios:
#: «según [Cooperativa.cl](…)» cita al medio como fuente, no lo nombra como
#: marca. Fijado acá y no leído del YAML, porque cambiarlo cambia las
#: menciones y exige rótulo nuevo; un test lo compara con el catálogo.
CATEGORIAS_MEDIOS_DE_ALIAS_V13 = frozenset({"prensa", "radios", "television"})


def _dominio_marca(brands: list[Brand],
                   catalogo: dict[str, str]) -> dict[str, str]:
    """`alias-v13`: host exacto (en minúscula, sin `www.`) -> brand_id. Sale
    del catálogo congelado de dominios (ya recortado al universo) y de los
    alias con forma de dominio («Falabella.com»). No atribuye:

    * un host que da dos marcas;
    * un host cuyo nombre («consorcio» de `consorcio.cl`) es el nombre o un
      alias de dos o más marcas: es equívoco como el alias compartido
      (Banco Consorcio y Consorcio Seguros);
    * el de una marca de medios (`CATEGORIAS_MEDIOS_DE_ALIAS_V13`).
    """
    medios = {b.brand_id for b in brands
              if CATEGORIAS_MEDIOS_DE_ALIAS_V13 & set(b.category_ids)}
    nombres: dict[str, set[str]] = {}
    for b in brands:
        for v in [b.name, *b.aliases]:
            nombres.setdefault(_clave_de_nombre(v).replace(" ", ""),
                               set()).add(b.brand_id)
    marcas: dict[str, set[str]] = {}
    for b, d in catalogo.items():
        marcas.setdefault(d.lower().removeprefix("www."), set()).add(b)
    for b in brands:
        for v in b.aliases:
            v = v.strip().lower().removeprefix("www.")
            if _FORMA_DE_DOMINIO.match(v):
                marcas.setdefault(v, set()).add(b.brand_id)
    return {h: next(iter(bs)) for h, bs in marcas.items()
            if len(bs) == 1 and not bs & medios
            and len(nombres.get(AM.nombre_de_dominio(h), ())) < 2}


@dataclass(frozen=True)
class _Acierto:
    """Aparición que no sale de un patrón (la de una tarjeta, regla 11), con
    la interfaz de `re.Match` que usan `menciones` y `apariciones`."""
    _ini: int
    _fin: int

    def start(self) -> int:
        return self._ini

    def end(self) -> int:
        return self._fin


def _clave_de_nombre(texto: str) -> str:
    """Forma comparable de un nombre o de un tramo del texto normalizado:
    plegado, sin marcas combinantes, en minúscula y con espacios simples."""
    return " ".join(_RE_COMBINANTE.sub("", plegar(texto or "")).lower().split())


def _claves(brand: Brand) -> list[str]:
    """Claves (`_clave_de_nombre`) del nombre y de cada alias de `brand`."""
    return [k for k in (_clave_de_nombre(v) for v in [brand.name, *brand.aliases])
            if k]


def _contiene(corta: str, larga: str) -> bool:
    """¿`corta` está, como palabra completa, dentro de `larga` (distinta)?"""
    return corta != larga and bool(
        re.search(rf"(?<!\w){re.escape(corta)}(?!\w)", larga))


def _parientes(brands: list[Brand]) -> dict[str, set[str]]:
    """brand_id -> sus parientes en el árbol de `marca_madre`: ascendientes
    (madre, abuela, …), descendientes (hijas, nietas, …) y hermanas (misma
    madre directa). Una madre que no está en el universo no cuenta. Un ciclo
    corta la subida en vez de girar."""
    madre = {b.brand_id: b.marca_madre for b in brands}
    familia: dict[str, set[str]] = {b: set() for b in madre}
    for b in madre:
        vistos = {b}
        m = madre[b]
        while m in madre and m not in vistos:
            familia[b].add(m)
            familia[m].add(b)
            vistos.add(m)
            m = madre[m]
    hijas: dict[str, list[str]] = {}
    for b, m in madre.items():
        if m in madre:
            hijas.setdefault(m, []).append(b)
    for grupo in hijas.values():
        for b in grupo:
            familia[b].update(x for x in grupo if x != b)
    return familia


def _equivoca(m: re.Match[str], contenedoras: set[str],
              variantes: dict[str, tuple[str, ...]]) -> bool:
    """¿El texto de la aparición `m` cabe, como palabra completa, en el
    nombre o en algún alias de alguna de `contenedoras`?"""
    clave = _clave_de_nombre(m.group())
    patron = re.compile(rf"(?<!\w){re.escape(clave)}(?!\w)")
    return any(patron.search(v) for b in contenedoras
               for v in variantes.get(b, ()))


def _separar_solapes(
        apariciones: dict[str, list[re.Match[str]]],
        perdon: dict[str, tuple[str, str, str]] | None = None,
        variantes: dict[str, tuple[str, ...]] | None = None,
        parientes: dict[str, frozenset[str]] | None = None,
) -> tuple[dict[str, list[re.Match[str]]], dict[str, str]]:
    """Supresión de solapes (`alias-v6`) y doble nombramiento.

    Devuelve `(vivas, dudosas)`:

    * `vivas`: las apariciones que no quedan contenidas en el tramo de OTRA
      marca.
    * `dudosas`: `brand_id` -> `brand_id` de la marca contenedora, solo para
      las marcas que conservan alguna aparición Y tuvieron alguna suprimida:
      en la misma respuesta aparece el nombre largo y además el corto suelto
     . Si hay varias contenedoras gana la de tramo más largo y, a
      igual largo, la de `brand_id` menor, para que sea determinista.

    Reglas de la supresión:

    * Las apariciones de una misma marca nunca se anidan (`finditer` no
      solapa), así que comparar contra todos los tramos, el propio incluido,
      equivale a comparar solo contra los de otras marcas.
    * Contención **estricta**: dos marcas con el mismo tramo exacto (un alias
      compartido) no se suprimen entre sí; eso lo gobierna el YAML.
    * Solo cuentan como contenedoras las apariciones ya aceptadas (R1/R2): un
      tramo que R1 rechazó no puede suprimir a nadie.
    * Una contenedora suprimida a su vez sigue suprimiendo: si X ⊂ Y ⊂ Z, X
      queda contenida en Z de todas formas.
    * Solapes parciales (ni uno contiene al otro) no se tocan.
    * Los tramos son del texto normalizado; ambos lados comparten mapa.

    `perdon` (`alias-v7`): `hija -> (madre, nombre de la hija,
    nombre de la madre)` (`MatcherAlias.hija_en_madre`). La hija NO queda
    dudosa si CADA una de sus apariciones suprimidas es exactamente su nombre
    y está dentro de una aparición de su madre que es exactamente el nombre de
    la madre. La supresión no cambia: solo la duda. Si alguna aparición
    suprimida no cumple, la duda queda como sin `perdon`.

    `variantes` (`alias-v8`): `brand_id -> claves de su nombre y
    alias` (`MatcherAlias.variantes`). Con ellas la fila es dudosa solo si
    TODAS sus apariciones vivas son equívocas (`_equivoca`) respecto de las
    marcas que contuvieron a sus suprimidas. `None` reproduce `alias-v6` y
    `alias-v7`. La supresión no cambia: solo la duda.

    `parientes` (`alias-v9`): `brand_id -> parientes` (`MatcherAlias.
    parientes`). Una aparición contenida en la de un pariente no se suprime
    ni lo cuenta como contenedora: las dos marcas conservan la aparición y
    ninguna queda dudosa por la otra. Contenida además en una marca que no es
    pariente, se suprime como siempre. `None` reproduce `alias-v6` a
    `alias-v8`.
    """
    tramos = [(m.start(), m.end(), b, m)
              for b, ms in apariciones.items() for m in ms]
    vivas: dict[str, list[re.Match[str]]] = {}
    dudosas: dict[str, str] = {}
    for brand_id, ms in apariciones.items():
        quedan: list[re.Match[str]] = []
        contenedoras: list[tuple[int, str]] = []   # (largo, brand_id)
        par = (perdon or {}).get(brand_id)
        perdonable = par is not None
        familia = (parientes or {}).get(brand_id, frozenset())
        for m in ms:
            cont = [(e - s, b, c) for s, e, b, c in tramos
                    if s <= m.start() and m.end() <= e
                    and (s, e) != (m.start(), m.end())
                    and b not in familia]
            if cont:
                contenedoras.extend((largo, b) for largo, b, _ in cont)
                if perdonable:
                    madre, nh, nm = par
                    perdonable = (_clave_de_nombre(m.group()) == nh and any(
                        b == madre and _clave_de_nombre(c.group()) == nm
                        for _, b, c in cont))
            else:
                quedan.append(m)
        vivas[brand_id] = quedan
        conts = {b for _, b in contenedoras}
        if quedan and contenedoras and not perdonable and (
                variantes is None
                or all(_equivoca(m, conts, variantes) for m in quedan)):
            dudosas[brand_id] = min(contenedoras,
                                    key=lambda c: (-c[0], c[1]))[1]
    return vivas, dudosas


def asignar_orden(menciones: list[Mencion]) -> list[tuple[Mencion, int]]:
    """`orden` de C10: rank 1-based por `pos_char` sobre TODAS las entidades
    detectadas en la respuesta, con desempate determinista.

    Ojo: el indicador de Visibilidad **no** usa este `orden` — re-rankea
    restringido a las marcas de la categoría (C10, con el
    impacto medido). Acá está porque el contrato lo exige y porque el corpus
    lo necesita.
    """
    ordenadas = sorted(menciones,
                       key=lambda m: (m.pos_char, m.brand_id or "", m.mencion))
    return [(m, i) for i, m in enumerate(ordenadas, start=1)]
