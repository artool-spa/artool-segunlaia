"""Acceso a los datos del panel de producto. **Solo SELECT, siempre.**

Dos implementaciones, mismo protocolo:

* `BigQueryPanelStore` — producción.
* `PanelStoreEstatico` — en memoria, para los tests. Los tests no tocan BQ.

**El predicado obligatorio de C11 vive acá arriba y en un solo lugar.** La
tabla del índice materializa, a propósito, todas las combinaciones que
conviven: los escenarios de pesos (A a E) y **las dimensiones calculadas**
(las de `scoring/dimensiones.py`). Quien no filtra ve
cada marca muchas veces.

> **Cuidado con la validación que parece cubrir y no cubre:**
> `COUNT(DISTINCT brand_id)` sobre la tabla entera da el universo completo aunque una
> selección esté a medio poblar, porque las marcas se repiten entre
> escenarios y entre dimensiones. **Se valida POR SELECCIÓN**, y por eso
> `validar_escenario` exige el predicado completo.

── LO QUE EL PANEL LE PIDE A `scoring`, Y QUE SCORING TIENE QUE SABER ──────

Este módulo importa **`segunlaia/scoring/dimensiones.py`**: los reactivos de
cada dimensión (`por_clave`) y `DIMENSIONES_DEL_INDICE`, para validar lo que
la fila declara. Es frontera, no detalle.

**No importa `segunlaia/scoring/formula.py`.** La fórmula que el panel pide
es un PIN (`FORMULA_VERSION`), igual que el matcher y las supresiones: una
fórmula nueva en el código de scoring no mueve lo que el panel sirve hasta
que alguien mueva el pin a propósito, después de que la tabla tenga sus
filas. Derivarla del código hacía lo contrario: el día que scoring
publicaba `vis-f3`, el panel pedía filas que todavía no existían.

**Reglas de costo** (`raw_responses` pesa ~1,6 GB lógicos y `answer_text` es
el grueso):

1. Nunca `SELECT *`. Cada consulta proyecta lo que necesita y nada más.
2. `answer_text` se proyecta **solo** en `respuestas_de_celda`, que exige
   marca y superficie. No hay camino que escanee texto abierto.
3. `raw_item` no se proyecta en ninguna consulta por pantalla. La única que
   lo lee es `crudos_de_tarjetas`, una vez por proceso y solo con un pin que
   lee las tarjetas de lugar (ver `tarjetas.py`).

**Ninguna cifra viva se congela acá.** La corrida Alpha sigue creciendo y la
tabla se reescribe en su lugar: los totales se leen, no se afirman.
"""
from __future__ import annotations

import concurrent.futures
import logging
import threading
import time
from typing import Any, Callable, Protocol

from segunlaia import entorno as _entorno
from segunlaia.api.errors import ApiError
from segunlaia.api.panel import cache as _cache
from segunlaia.api.panel import clase_de_mencion
from segunlaia.api.panel import sin_menciones as SM
from segunlaia.config import DATA_DIR, load_reactivos
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring import dimensiones as DIM

# **La tabla del índice, por su VISTA pública.** `dimension_marca` es la tabla
# comparable entre dimensiones; la vista es la que se puede consumir desde el
# panel, porque el recorte `zona = 'publica'` vive del lado del dato y no
# repetido en cada consulta.
#
# **La vista NO alcanza como barrera.** Contiene `visibilidad` Y
# `confiabilidad`, las dos con `zona = 'publica'`: la zona dice que la
# dimensión no muestra nada adverso, no cuál pide cada consulta. Cada
# dimensión se sirve en su propio store; quien separa una de otra es
# `dimension = @dimension` en el predicado de abajo, y hay un test que lo exige contra la
# vista —o sea contra lo que la vista de verdad contiene— y no contra la
# intención de quien escribió la consulta.
TABLA_DIMENSION = _entorno.tabla("dimension_marca_publica")

# La anatomía de las dimensiones medidas por quién aparece: presencia
# efectiva y prominencia, a nivel marca y por superficie. Una fila por fila de
# `dimension_marca`, con `dimension_id` de FK.
#
# **Está aparte porque no toda dimensión tiene presencia.** Una dimensión que
# mida lo que se DICE de una marca no se abre en «en cuántas respuestas
# aparece»; meter esas dos columnas en la tabla comparable las dejaría nulas
# para media tabla.
TABLA_DETALLE = _entorno.tabla("detalle_presencia")

TABLA_MENCIONES = _entorno.tabla("menciones")
#: El consenso de los jueces sobre cada aparición de una marca en las
#: preguntas de recomendación (una fila por ancla, con `signo`, `etiqueta` y
#: `mencion_eliminada`). De ahí sale el conteo de la ficha.
TABLA_EXTRACCION_RESPUESTAS = (
    _entorno.tabla("extraccion_respuestas"))
TABLA_EXTRACCION_ITEMS = _entorno.tabla("extraccion_items")
#: Con qué versión del extractor se leen las dos tablas de la zona
#: cualitativa (C19). Es un pin propio, como el matcher: una versión nueva del
#: extractor escribe filas aparte y el panel sigue leyendo estas hasta que
#: alguien lo mueva, después de que las tablas tengan las filas.
EXTRACTOR_VERSION = "xc1-2bc42aaf102f"
#: La versión del extractor de cada corrida que no lee `EXTRACTOR_VERSION`.
#: El pin del extractor sigue a la corrida (`RUN_ID`): la corrida alpha tiene
#: filas de `xc1` y la beta se extrae con `xc2`, que agrega «¿Conviene?» (4.1).
#: Así cada despliegue lee la suya sin otra variable de entorno; la variable
#: `EXTRACTOR_VERSION`, si viene, manda (`pin.pin_del_entorno`).
EXTRACTOR_POR_CORRIDA: dict[str, str] = {
    "beta-v1-20261119": "xc2-15b1071b4491",
}
TABLA_CONSENSO_RECOMENDACION = (
    _entorno.tabla("recomendacion_consenso_p6"))
#: El consenso de los jueces sobre la polaridad de cada aparición en
#: Confiabilidad (1.3), con la misma forma: de ahí sale el color de la
#: mención en «Las respuestas de la IA» (`clase_de_mencion`).
TABLA_CONSENSO_POLARIDAD = _entorno.tabla("polaridad_consenso_p6")
#: Qué vista lee cada fuente de `clase_de_mencion.FUENTE`.
CONSENSO_DE_POLARIDAD: dict[str, str] = {
    "polaridad": TABLA_CONSENSO_POLARIDAD,
    "recomendacion": TABLA_CONSENSO_RECOMENDACION,
}
TABLA_RESPUESTAS = _entorno.tabla("raw_responses")
# **La puerta de entrada a las fuentes citadas.** Vista lógica, contrato
# C12: una fuente por fila, con la URL del sitio real en vez del redirector.
#
# El panel NO hace su propio join de resolución. La regla vive una sola vez,
# del lado del dato, porque el panel no es su único consumidor —scoring
# también lee fuentes— y una regla repetida se arregla en un sitio y se
# olvida en el otro.
#
# Consumir `raw_responses.sources[]` directo es exactamente el defecto que
# esta vista cierra: publica enlaces caducados y colapsa los dominios de
# Gemini en uno solo. **Este módulo ya no proyecta `sources`.**
TABLA_FUENTES = _entorno.tabla("fuentes")

RUN_ID = "beta-v1-20261119"
#: El matcher con el que se calculó la tabla del índice: `alias-v10+u-<huella>`.
#: El rótulo es compuesto por la misma razón que
#: `formula_version`: la primera mitad dice qué matcher se quiso correr y la
#: segunda prueba cuál corrió. Tiene que coincidir con el que fija
#: `despliegue/service.panel.yaml`; `test_despliegue_del_panel.py` lo comprueba.
MATCHER_VERSION = "alias-v13+u-fc4e80278f08"
#: El escenario de pesos que sirve el panel: E, la encuesta Descifra de
#: noviembre («usado en el último mes»), desde el 2026-11-23. El despliegue lo
#: fija también en `ESCENARIO_PESOS` (`pin.pin_del_entorno`); con `D` en la
#: variable el panel vuelve a servir D sin cambiar código
#: (`FORMULA_VERSION_OTROS_ESCENARIOS`).
ESCENARIO_PESOS = "E"

#: Qué dimensión del índice sirve un store por omisión. **Es predicado, no
#: rótulo.** La vista pública trae varias dimensiones en la misma tabla:
#: cada dimensión distinta de la de omisión se sirve con su propio store
#: (`dimension=` al construirlo; ver `__main__.py`). Sin este filtro, un
#: store serviría las dimensiones mezcladas y cada marca saldría repetida.
DIMENSION = "visibilidad"

#: Qué selección de confianza sirve el panel: `sin_margen` = puesto estricto (el
#: puesto sigue el puntaje; solo comparten puesto los puntajes idénticos, sin
#: margen de ruido). Entra en la identidad de la fila, así que sin él la
#: selección puede traer dos cálculos. Es el interruptor único: con este valor
#: las fórmulas son las de `FORMULA_VERSION` y las subcategorías de Alimentos
#: se ocultan. El valor anterior, `"90"` (piso de ruido al 90 %), sigue en
#: `FORMULA_VERSION_CON_MARGEN` por si hace falta volver.
CONFIANZA_SIN_MARGEN = "sin_margen"
CONFIANZA_CON_MARGEN = "90"
CONFIANZA_UMBRAL = CONFIANZA_SIN_MARGEN

#: Con qué conjunto de **supresiones humanas** se calculó la tabla que este
#: panel sirve (C11, bloque del 2026-10-05). Una supresión es una mención
#: que una persona confirmó que NO es la marca: deja de contar y mueve la
#: presencia, que está publicada. O sea, es un insumo del cálculo igual que
#: `matcher_version` o `formula_version`, y por eso entra al predicado.
#:
#: **Tres valores y tres significados**, y los dos primeros NO son lo mismo:
#:
#: * ``None`` (``NULL`` en la tabla) — fila calculada **antes de que la
#:   feature existiera**. Nadie revisó.
#: * ``"atr-0+<sha12>"`` — se revisó y **no había nada que suprimir**.
#: * ``"atr-N+<sha12>"`` — ese conjunto exacto de N supresiones.
#:
#: Numéricamente `NULL` y `atr-0+…` coinciden, pero uno dice «no se miró» y
#: el otro «se miró y no había». La diferencia es información real sobre la
#: confianza del dato y se pierde con un `COALESCE` distraído.
#:
#: **Hoy el valor es `atr-0+e3b0c44298fc`**: la corrida de noviembre se
#: revisó y no había supresiones con que scoring calculara `vis-f5`/`conf-f8`/`rec-f7`
#: (formato `atr-<n>+<sha12>`, C11). Es un literal propio: no se deriva de
#: scoring ni del back-office.
#:
#: **Versión EXACTA.** El panel fija una versión concreta, como las otras
#: tres. No «la más reciente» ni «la no-NULL si existe»: eso haría que el
#: número publicado se moviera solo, sin que nadie desplegara nada. Conviven
#: varias filas por grano (`supresiones_version` entra en `dimension_id`),
#: y quien no fija una se las trae todas: una marca repetida en el podio, o
#: dos puntajes promediados en uno, sin error y sin nada raro a la vista.
SUPRESIONES_VERSION: str | None = "atr-0+e3b0c44298fc"

#: Cuántas dimensiones declara el mapa del índice. Derivado, nunca un
#: literal: es contra esto que `validar_escenario` compara el
#: `dimensiones_del_indice` que trae cada fila.
DIMENSIONES_DEL_INDICE = DIM.DIMENSIONES_DEL_INDICE


#: Con qué **fórmula** se calculó cada dimensión que este panel sirve, para
#: el escenario de pesos `ESCENARIO_PESOS` y la confianza `CONFIANZA_UMBRAL`
#: (puesto estricto: `vis-f5`, `conf-f8`). Es un pin, como `MATCHER_VERSION` y
#: `SUPRESIONES_VERSION`, y no se deriva del código de scoring: cuando scoring
#: publica una fórmula nueva, sus filas se escriben aparte (la fórmula entra
#: en `dimension_id`) y conviven con las de esta. El panel sigue sirviendo
#: estas hasta que alguien mueva el pin.
#:
#: Con el resto del pin, una fila por (rubro, marca) en `dimension_marca_publica`
#: (`tests/api/panel/test_oraculo_sin_margen.py`, solo lectura). La huella
#: depende del escenario (los pesos van adentro): estas son las de
#: `ESCENARIO_PESOS`, y otro escenario solo se sirve si figura en
#: `FORMULA_VERSION_OTROS_ESCENARIOS`.
#:
#: Antes de mover un valor: que la tabla tenga sus filas
#: (`tests/api/panel/test_dimension_viva.py` lo mide contra el dato vivo).
FORMULA_VERSION: dict[str, str] = {
    "visibilidad": "vis-f5+f-f3f850d2ce1f",
    "confiabilidad": "conf-f8+f-10338ebfc000",
}

#: La dimensión de recomendación, con el identificador que lleva
#: `dimension_marca.dimension` (el `id` del mapa del índice, no un rótulo
#: corto).
DIMENSION_RECOMENDACION = "recomendacion_espontanea"

#: Con qué fórmula se calculó la recomendación (puesto estricto; escenario del
#: panel, jueces P6; los 55 rubros). Con `None` el
#: panel no construye su store y la ficha dice «sin datos». Antes de mover el
#: valor, la tabla ya tiene que tener sus filas (consulta por la huella
#: entera) y se mueve junto con `test_pin_de_formula.py`. Va aparte de
#: `FORMULA_VERSION` porque esa dimensión no cubre todas las marcas.
FORMULA_VERSION_RECOMENDACION: str | None = "rec-f7+f-60580d6dcac4"

#: **El pin de D, el escenario anterior** (vigente hasta el 2026-11-23), con
#: puesto estricto. Sirve para volver atrás con `ESCENARIO_PESOS=D` en el
#: despliegue, sin cambiar código: sus filas siguen en la tabla.
FORMULA_VERSION_OTROS_ESCENARIOS: dict[str, dict[str, str]] = {
    "D": {
        "visibilidad": "vis-f5+f-50879da42341",
        "confiabilidad": "conf-f8+f-0ae647e9975d",
        "recomendacion_espontanea": "rec-f7+f-410c42188682",
    },
}

#: **El pin anterior, con margen de ruido** (`confianza_umbral = '90'`), que
#: sigue publicado en la tabla, **solo en el escenario D**
#: (`ESCENARIO_CON_MARGEN`): sirve para volver atrás (`CONFIANZA_UMBRAL =
#: CONFIANZA_CON_MARGEN`) sin esperar un poblado.
FORMULA_VERSION_CON_MARGEN: dict[str, str] = {
    "visibilidad": "vis-f3+f-97d64e2c418a",
    "confiabilidad": "conf-f3+f-c1a24da6bc26",
    "recomendacion_espontanea": "rec-f1+f-2fd48eb19d5e",
}
ESCENARIO_CON_MARGEN = "D"



#: **Las categorías que el panel publica**: las
#: prioritarias, en el orden de la grilla (por nombre en pantalla). Solo se publica lo que
#: está aquí. Una categoría que no está no aparece en ninguna lista ni
#: buscador, y su ficha y toda ruta con `?categoria=` responden 404; una marca
#: o un grupo sin ninguna categoría de la lista tampoco se sirve (404 en su
#: ficha y en sus rutas de datos), y una marca que está en una de la lista y
#: en otras se ve solo en las de la lista. Constante propia del panel, hasta
#: que la organización editable (C18) diga qué categorías se publican. Una
#: categoría de esta lista sin filas en el pin no aparece (no se inventa una
#: tarjeta).
CATEGORIAS_LISTADAS: tuple[str, ...] = (
    "afp", "aerolineas", "banca", "clinicas", "ecommerce", "courier-logistica",
    "gas", "distribucion-electrica", "estaciones-servicio", "farmacias",
    "forestal-celulosa", "generacion-electrica", "isapres", "mineria",
    "sanitarias", "seguros", "supermercados", "telecomunicaciones",
    "tiendas-departamento", "transmision-electrica")

#: **Los candidatos a la próxima publicación**: la siembra
#: de la lista que Administración edita desde la grilla (`candidatos.py`, en
#: Firestore) y su respaldo si Firestore no responde. No se publican: solo se
#: marcan en la grilla del panel interno (borde punteado), junto a los de
#: `CATEGORIAS_LISTADAS` (borde sólido). De los diez del 2026-12-03 se
#: publicaron nueve ese día y `ecommerce` («Comercio electrónico») el
#: 2026-12-04: hoy no queda ninguno. Un id que no esté en el catálogo o sin
#: filas en el pin no marca nada.
CATEGORIAS_CANDIDATAS: tuple[str, ...] = ()


def publicacion_de(category_id: str,
                   candidatas: tuple[str, ...] | None = None,
                   publicados: tuple[str, ...] | None = None) -> str | None:
    """`"publicado"`, `"candidato"` o `None`: cómo se marca un rubro en la
    grilla del panel interno. `candidatas` es la lista vigente (la que edita
    Administración, `candidatos.py`); sin ella, `CATEGORIAS_CANDIDATAS`, que
    es la siembra y el respaldo. `publicados`, la copia de lo publicado en
    producción (`candidatos.ListaDeProduccion`); sin ella,
    `CATEGORIAS_LISTADAS`. Un publicado nunca sale como candidato."""
    if category_id in (CATEGORIAS_LISTADAS if publicados is None else publicados):
        return "publicado"
    if category_id in (CATEGORIAS_CANDIDATAS if candidatas is None else candidatas):
        return "candidato"
    return None


def categorias_publicadas(listadas: tuple[str, ...] | None) -> tuple[str, ...] | None:
    """Lo que el almacén deja pasar en TODA consulta de filas: las listadas.
    `None` (sin lista) no recorta nada."""
    if listadas is None:
        return None
    return tuple(sorted(set(listadas)))


class PinSinFormula(ValueError):
    """La dimensión o el escenario pedidos no tienen fórmula fijada.

    Levanta al construir el store, no en la primera consulta: un panel que
    no sabe qué fórmula pedir no debe arrancar.
    """


def formula_version_de(dimension: str = DIMENSION,
                       escenario: str = ESCENARIO_PESOS,
                       confianza_umbral: str | None = None) -> str:
    """La `formula_version` fijada para esta dimensión. Sale del pin.

    Con `confianza_umbral = 'sin_margen'` sale del pin vigente; con `'90'`,
    del anterior (con margen). Otro valor no tiene fórmula. Sin
    `confianza_umbral`, el del panel.
    """
    if confianza_umbral is None:
        confianza_umbral = CONFIANZA_UMBRAL
    if (escenario != ESCENARIO_PESOS
            and escenario not in FORMULA_VERSION_OTROS_ESCENARIOS):
        raise PinSinFormula(
            f"el pin de fórmula está fijado para los escenarios "
            f"{sorted({ESCENARIO_PESOS, *FORMULA_VERSION_OTROS_ESCENARIOS})} "
            f"y se pidió {escenario!r}: la huella de la fórmula depende del "
            f"escenario.")
    if confianza_umbral == CONFIANZA_CON_MARGEN:
        if escenario != ESCENARIO_CON_MARGEN:
            raise PinSinFormula(
                f"la confianza {CONFIANZA_CON_MARGEN!r} solo tiene fórmulas "
                f"en el escenario {ESCENARIO_CON_MARGEN!r}; se pidió "
                f"{escenario!r}.")
        fijadas = dict(FORMULA_VERSION_CON_MARGEN)
    elif confianza_umbral == CONFIANZA_SIN_MARGEN and (
            escenario == ESCENARIO_PESOS):
        fijadas = dict(FORMULA_VERSION)
        if FORMULA_VERSION_RECOMENDACION:
            fijadas[DIMENSION_RECOMENDACION] = FORMULA_VERSION_RECOMENDACION
    elif confianza_umbral == CONFIANZA_SIN_MARGEN:
        fijadas = dict(FORMULA_VERSION_OTROS_ESCENARIOS[escenario])
    else:
        raise PinSinFormula(
            f"la confianza {confianza_umbral!r} no tiene fórmulas fijadas; "
            f"fijadas: {CONFIANZA_SIN_MARGEN!r} y {CONFIANZA_CON_MARGEN!r}.")
    if dimension not in fijadas:
        raise PinSinFormula(
            f"la dimensión {dimension!r} no tiene fórmula fijada; fijadas: "
            f"{sorted(fijadas)}.")
    return fijadas[dimension]


def reactivos_de(dimension: str = DIMENSION) -> tuple[str, ...]:
    """Los reactivos de nivel categoría que alimentan la dimensión.

    Salen del mapa del índice (`scoring/dimensiones.py`, cruzado contra
    `data/reactivos.alpha.yaml`), no de la fórmula: así una fórmula nueva en
    scoring tampoco mueve el corpus del drill-down. Que el mapa y la fórmula
    fijada declaren los mismos reactivos lo comprueba un test.
    """
    return DIM.por_clave(dimension).reactivos


#: Los reactivos de nivel categoría sobre los que se calcula la dimensión que
#: este panel sirve. Eran `("1.1", "1.3")` escritos a mano y ese par juntaba
#: D1 Visibilidad (1.1) con D2 Confiabilidad (1.3) bajo un solo rótulo que
#: decía «Visibilidad».
REACTIVOS_VISIBILIDAD = reactivos_de()

#: Los reactivos cuyas respuestas se muestran tal cual por marca (C29): los
#: 13 de la batería activa, sin importar de qué dimensión salgan. Se deriva
#: del YAML en vez de escribirse a mano; el filtro de privadas es de la app.
REACTIVOS_DE_RESPUESTAS = tuple(
    r.reactivo_id for r in load_reactivos(DATA_DIR / "reactivos.alpha.yaml"))


# ── Topes de costo y de tiempo de cada consulta ───────────────────────────
#
# **Toda consulta del panel lleva `maximum_bytes_billed`.** BigQuery la
# rechaza ANTES de facturar si pasaría del tope. Las cifras salen de un
# `dry_run` de cada método del store contra `mi-proyecto.segunlaia`
# (corrida `beta-v1-20261119`, 2026-11-23), confirmado con lo facturado:
#
# * La consulta interactiva más grande es `respuestas_de_celda`: 125,9 MB
#   estimados (100,7 MB facturados). Le siguen `respuestas_de_marca` (96 MB)
#   y `validar_invariante_de_menciones` (88 MB). `raw_responses` pesa
#   1,1 GB y no poda por clustering en esas consultas.
# * `crudos_de_tarjetas` lee `answer_text` y `raw_item` de casi toda
#   `raw_responses`: 1.012,5 MB estimados y 1.012,9 MB facturados. Corre
#   UNA vez por proceso.
#
# El tope general es 4× la más grande: aguanta que `raw_responses` se
# duplique (las capturas que vienen agregan marcas, no reescriben) y corta
# una consulta que, por un pin o un filtro roto, lea la tabla entera.
# `crudos_de_tarjetas` lleva el suyo, 2× lo medido, por la misma razón.
#
# `respuestas_de_marca` en Google AI Mode proyecta `raw_item`, y el dry-run
# de BigQuery estima la columna ENTERA: el agrupamiento por `platform` no
# baja la estimación, y la partición por `captured_at` no poda porque la
# corrida llena casi todos los días de la tabla. Medido el 2026-11-26 sobre
# `beta-v1-20261119`: 569,1 MiB estimados y 473 MiB facturados en una
# pregunta de rubro; 1.187,5 MiB estimados y 1.094 MiB facturados en una de
# marca. Con el tope general, BigQuery la rechazaba (500 en producción).
# Lleva el suyo, 2× la estimación de la de marca. Leer `raw_item` en una
# segunda consulta podada por el día de captura deja ~557 MiB facturados
# en la de marca: no la baja del tope general, así que no se hace.
#
# Conviene estimar cada consulta del store contra su tope con un dry-run
# de BigQuery antes de desplegar.
TOPE_BYTES_POR_CONSULTA = 512 * 1024 * 1024
TOPE_BYTES_CRUDOS_DE_TARJETAS = 2 * 1024 * 1024 * 1024
TOPE_BYTES_CRUDO_DE_AI_MODE = 5 * 512 * 1024 * 1024

#: Cuánto puede tardar una consulta. Medido el 2026-11-23: ninguna pasa de
#: 1,1 s (la grilla 1,1 s; la celda 1,1 s; los crudos 0,5 s). El límite va
#: al job (BigQuery lo cancela) y a la espera del cliente (el hilo del
#: servidor no queda colgado si el job no vuelve).
SEGUNDOS_POR_CONSULTA = 30.0

#: Lo que ve quien pidió algo cuando la consulta no terminó a tiempo.
TEXTO_CONSULTA_LENTA = (
    "Los datos tardaron demasiado en llegar. Intenta de nuevo en unos minutos.")

log = logging.getLogger(__name__)


def configuracion_de_consulta(parametros: list, *,
                              tope_bytes: int = TOPE_BYTES_POR_CONSULTA):
    """El `QueryJobConfig` de TODA consulta del panel: parámetros, tope de
    bytes facturados y tiempo máximo del job."""
    from google.cloud import bigquery

    return bigquery.QueryJobConfig(
        query_parameters=parametros,
        maximum_bytes_billed=tope_bytes,
        job_timeout_ms=int(SEGUNDOS_POR_CONSULTA * 1000))


def ejecutar(cliente: Any, sql: str, cfg: Any) -> list[dict]:
    """Corre la consulta y espera el resultado como máximo
    `SEGUNDOS_POR_CONSULTA`. Si no llega, `ApiError` con un mensaje en llano
    (el detalle queda en el log)."""
    return esperar(cliente.query(sql, job_config=cfg), sql)


def esperar(job: Any, sql: str) -> list[dict]:
    """La espera de `ejecutar`, aparte para quien lanza varios jobs antes de
    esperar el primero (BigQuery los corre a la vez)."""
    try:
        filas = (job.result(timeout=SEGUNDOS_POR_CONSULTA)
                 if hasattr(job, "result") else job)
        return [dict(r) for r in filas]
    except (concurrent.futures.TimeoutError, TimeoutError):
        log.error("consulta sin respuesta en %.0f s: %s",
                  SEGUNDOS_POR_CONSULTA, " ".join(sql.split())[:300])
        raise ApiError("internal", TEXTO_CONSULTA_LENTA) from None

# El predicado que ninguna consulta a C11 puede omitir. Está como constante
# —y no repetido en cada consulta— para que un test pueda exigir que esté
# presente sin depender de que alguien se acuerde de ponerlo.
#
# **Fija la identidad entera del cálculo**, y no solo de dónde salieron los
# datos. `dimension_id` es
# `sha256(run_id|matcher_version|escenario_pesos|formula_version|dimension|
# brand_id|category_id)`: de esos siete campos, `brand_id` y `category_id`
# son el GRANO —varían fila a fila y no se pueden fijar en una constante que
# usan las siete consultas—, y los otros cinco son la configuración del
# cálculo y van acá. `confianza_umbral` se suma porque decide el umbral de
# empate, y con él el puesto, el grupo de empate y el percentil.
#
# **Hoy el defecto es LATENTE y por eso hay que escribirlo ahora.** Hay una
# sola fórmula por (dimensión, escenario), así que el predicado corto ya
# devuelve una fila por marca. El día que convivan dos fórmulas —que es
# exactamente para lo que la tabla lleva `formula_version` en la identidad—
# devolvería dos, y el podio dibujaría una marca repetida o una de dos
# cálculos elegida por el planificador. Ningún test de fixture lo vería:
# por eso la cardinalidad se mide contra el dato vivo
# (`tests/api/panel/test_dimension_viva.py`).
#
# ── `supresiones_version` va con `IS NOT DISTINCT FROM`, nunca con `=` ────
#
# **Es la línea que puede apagar el panel en silencio.** Las filas de
# fórmulas sin regla de atribución (`vis-f2`, `conf-f2`) llevan `NULL`, y en
# SQL `columna = NULL` no es falso: es `NULL`, o sea **no matchea nada**. Con
# un `=` el pin de una versión sin decisiones devolvería CERO filas sobre
# datos perfectos, y el síntoma sería una `SeleccionVacia` que manda a
# revisar scoring: la causa a dos saltos del efecto.
#
# `IS NOT DISTINCT FROM` compara tratando `NULL` como un valor más: el panel
# pide **una versión concreta**, y «ninguna» es una de las que puede pedir.
# El contrato (C11) escribe el término como
# `supresiones_version = @supresiones_version`; eso describe la SEMÁNTICA
# —versión exacta, sin desempate por fecha— y no el operador.
_C11 = (
    "run_id = @run_id "
    "AND matcher_version = @matcher_version "
    "AND escenario_pesos = @escenario_pesos "
    "AND dimension = @dimension "
    "AND formula_version = @formula_version "
    "AND confianza_umbral = @confianza_umbral "
    "AND supresiones_version IS NOT DISTINCT FROM @supresiones_version"
)

# Las columnas de C11 que el panel proyecta. Explícitas, nunca `*`.
#
# `puntaje` es lo que antes se llamaba `visibilidad`: la tabla es comparable
# entre dimensiones, así que la columna dice QUÉ es (un puntaje) y la columna
# `dimension` dice DE QUÉ. Un `visibilidad` en una tabla que también guarda
# confiabilidad sería un nombre que miente en la mitad de las filas.
#
# `presencia` y `prominencia` NO están acá: se fueron a `detalle_presencia`.
# `dimension_id` sí, porque es la FK con la que se las va a buscar.
_COLS = """
  dimension_id,
  brand_id, nombre, category_id, categoria_marcas,
  dimension, dimensiones_del_indice,
  puntaje,
  posicion_categoria, empatada_con,
  percentil_en_categoria, respuestas,
  calculado_at
"""

# **El join que trae la anatomía.** `presencia` y `prominencia` alimentan el
# cuadro `presencia × prominencia ÷ 100` de la ficha y las pastillas por
# superficie: no son decorativas, y sin ellas la ficha miente por omisión.
#
# Es `JOIN` y no `LEFT JOIN` a propósito: una fila comparable sin su detalle
# es una fila que scoring escribió a medias, y dibujarla con los dos campos
# en blanco la haría ver como una marca que no apareció. Que falte se tiene
# que notar, y `validar_escenario` lo mide.
#
# **Un join que multiplica filas pasaría todos los demás criterios**: los
# podios cambiarían igual, los líderes nuevos aparecerían igual, el rótulo
# diría siete igual. Por eso la cardinalidad se MIDE —`filas` contra
# `filas_comparables` en `validar_escenario`— en vez de confiarse de que la
# FK es 1 a 1.
_JOIN_DETALLE = f"""
  `{TABLA_DIMENSION}` d
  JOIN `{TABLA_DETALLE}` p USING (dimension_id)
"""

# Las dos columnas que el join aporta, con el nombre con el que el panel las
# viene llamando desde siempre. `presencia_efectiva` es el nombre del dato;
# `presencia` es el de la pantalla, y la traducción vive acá —una vez— en vez
# de en cada vista.
_COLS_DETALLE = """
  p.presencia_efectiva AS presencia,
  p.prominencia AS prominencia
"""


# Las columnas de la zona cualitativa que la consolidación lee (C19), sin
# `salida_cruda` ni `detalle_error`.
_COLS_EXTRACCION_RESPUESTAS = (
    "response_id, run_id, extractor_version, brand_id, platform, reactivo_id, "
    "registro, web_search, estado, con_fuente")
_COLS_EXTRACCION_ITEMS = (
    "item_id, response_id, run_id, extractor_version, brand_id, platform, "
    "reactivo_id, registro, web_search, con_fuente, orden, seccion, campo, "
    "tema, tema_libre, signo, valor, clave, organismo, anio, monto, sujeto, "
    "sujeto_nombre, cita, pos_char, largo, verificacion")


class SeleccionVacia(ApiError):
    """La huella seleccionada no existe en la tabla. **Falla fuerte.**

    No es una categoría que no está: es que la combinación de corrida,
    matcher, escenario, dimensión, fórmula y confianza que este panel pide no
    tiene ni una fila. El modo de falla es concreto: alguien mueve un pin
    (`MATCHER_VERSION`, `FORMULA_VERSION`, `SUPRESIONES_VERSION`) antes de
    que scoring escriba sus filas, o scoring reescribe la tabla y retira las
    que el pin nombra.

    Una pantalla vacía se lee como «no hay datos todavía» y no como «el panel
    está pidiendo algo que no existe». Las dos se ven igual y solo una se
    arregla.
    """

    #: Lo que recibe quien llama. La tabla y el pin NO viajan en la
    #: respuesta: describen la infraestructura y no le sirven a quien mira
    #: el panel. Quedan en `str(error)`, que el manejador de errores de la
    #: app escribe en el log cuando el error llega a la respuesta (muchos
    #: llamantes lo atrapan a propósito y no hay nada que registrar).
    TEXTO_PUBLICO = (
        "Los datos del panel no están disponibles en este momento. "
        "Intenta de nuevo en unos minutos.")

    def __init__(self, huella: dict) -> None:
        # `None` se escribe `NULL` y no `None`: lo que se pidió es una
        # columna en NULL, y quien lee el error va a ir a buscarlo a la
        # tabla con SQL, no con Python.
        detalle = " · ".join(
            f"{k}={'NULL' if v is None else v}" for k, v in huella.items())
        super().__init__("internal", self.TEXTO_PUBLICO)
        self.detalle = (
            "La selección del panel no tiene ni una fila en "
            f"`{TABLA_DIMENSION}`: {detalle}. No es que falten datos: es que "
            "esta combinación no está escrita. Pasa cuando el código de "
            "scoring que este panel importa publica una fórmula que la tabla "
            "todavía no tiene, o al revés.")

    def __str__(self) -> str:
        return self.detalle

# ── El alfabeto que el RENDERER interpreta ────────────────────────────────
#
# No es «los caracteres de markdown» en abstracto: es la lista, DERIVADA de
# `markdown.py`, de los caracteres que ese renderer consume o trata como
# sintaxis. Son los únicos que pueden hacer que una mención no salga como un
# solo `<mark>` entero, y por eso son exactamente los que el predicado tiene
# que mirar — ni uno más, ni uno menos.
#
# De dónde sale cada uno (`tests/api/panel/test_alfabeto_de_markdown.py` lo
# DEMUESTRA caso por caso, renderizando de verdad y mirando el diagnóstico):
#
#   `* _`      énfasis (`_lee_delim`), en su forma plana y en la escapada
#   `` ` ``    código inline y bloque de código (`_inline`, `_bloques`)
#   `[ ] ( )`  link (`_LINK`): el texto va al documento, la URL al `href`,
#              y los cuatro delimitadores se consumen sin emitirse
#   `|`        separador de celdas de tabla (`_celdas`)
#   `#`        encabezado (`_H`) y los `#` de cierre que `_bloques` recorta
#   `>`        marcador de cita (`_CITA`)
#   `\`        ESCAPE (`_inline`): el backslash se come y el carácter sale
#              literal. Cubre de una vez TODAS las formas `\x` —`\-`, `\.`,
#              `\!`, `\|`, `\{`, `\*`…— sin tener que enumerar cada `x`.
#
# **El `\` faltaba, y no era hipotético.** Medido contra la tabla el
# 2026-10-01, sobre el mismo corte que mira esta consulta: el detector veía
# 0 menciones con markdown en `desc-gpt-6-luna-v1` —que está en la tabla
# hoy— cuando hay 12 con el guión escapado (`Colo\-Colo`, `Coca\-Cola`,
# `Cariola Díez Pérez\-Cotapos`, `Ex\-Ante`); en `alias-v3` veía 9 de 27 y
# en `alias-v4`, 10 de 28. Los controles funcionaban: detectaban lo que
# sabían detectar. Nadie había revisado si el alfabeto estaba completo.
#
# **Lo que NO entra, a propósito.** `- + . ! { } : &` y los dígitos solo son
# sintaxis cuando van precedidos de `\` —que ya está— o al principio de la
# línea, donde el marcador queda FUERA de la mención. Meterlos sería un
# defecto peor que el hueco que este alfabeto cierra: el guión solo vive
# adentro de 89 de las 12.411 menciones de `alias-v2` (Coca-Cola,
# Colo-Colo, Mall Plaza Vespucio-Norte) y **ninguna de ellas rompe el
# render**. Un detector que se enciende en cada marca con guión deja de
# leerse, y entonces no detecta nada.
#
# Un solo texto que sirve igual para RE2 (BigQuery) y para `re` (Python).
# Ese es el punto: el predicado que corre contra la tabla y el que corren
# los tests son el MISMO, y no dos que se parecen.
SINTAXIS_DE_MARKDOWN = r"[*_`\[\]()|#\\>]"

# Los POSITIVOS CONOCIDOS que viajan DENTRO de la consulta de la invariante.
#
# `(clase, mencion, pos_char, answer_text)`. Son filas sintéticas que violan
# la invariante a propósito y que pasan por **el mismo predicado** que las
# menciones reales. Un cero en «menciones con markdown» tiene dos causas
# posibles —que el dato esté limpio, o que el detector esté roto— y se ven
# idénticas: estos controles son los que las distinguen.
#
# **Hay uno por cada carácter del alfabeto, y no uno solo «de muestra».**
# Con un control por clase, borrar un carácter del predicado apaga un
# control y la medición se declara inválida. Con uno solo, el alfabeto podía
# quedar incompleto para siempre sin que nada se pusiera rojo — que es
# exactamente lo que pasó con el `\`.
#
# Cada control AISLA su carácter: ningún otro carácter del alfabeto aparece
# en su `mencion`. Si no aislara, quitar un carácter del predicado no
# apagaría ningún control y la garantía se caería sin avisar.
#
# Y cada uno es una rotura REAL del renderer, no solo un acierto del regex:
# `test_alfabeto_de_markdown.py` los renderiza y exige que el diagnóstico de
# `markdown.py` los reporte partidos, corridos o perdidos.
CONTROLES_DE_INVARIANTE: tuple[tuple[str, str, int, str], ...] = (
    # (`*`) el control histórico, tal cual estaba escrito en la consulta.
    ("markdown", "Marca *X*", 1, "Marca *X* aparece acá"),
    ("markdown", "Marca _X_", 1, "Marca _X_ aparece acá"),
    ("markdown", "Marca `X`", 1, "Marca `X` aparece acá"),
    ("markdown", "[Marca X", 5, "Ver [Marca X](https://a.cl) acá"),
    ("markdown", "Marca X]", 6, "Ver [Marca X](https://a.cl) acá"),
    ("markdown", "(https://a.cl/p", 8, "Ver [M](https://a.cl/p) acá"),
    ("markdown", "a.cl/p)", 17, "Ver [M](https://a.cl/p) acá"),
    ("markdown", "Marca | X", 3, "| Marca | X |\n|---|---|\n| a | b |"),
    ("markdown", "Marca X #", 4, "## Marca X #"),
    # (`\`) el hueco que este arreglo cierra, con una mención REAL de
    # `desc-gpt-6-luna-v1`: el detector viejo no la veía.
    ("markdown", "Colo\\-Colo", 1, "Colo\\-Colo juega hoy"),
    ("markdown", "> Cita", 1, "> Cita con Marca acá"),
    # El control del OTRO predicado: el `pos_char` apunta a otro lado. Tal
    # cual estaba escrito en la consulta.
    ("offset", "Corrida", 4, "Una Corrida mal ubicada"),
)


def _sql_controles() -> str:
    """Los controles como un `UNNEST` de STRUCTs, con el escape bien hecho.

    Se generan desde `CONTROLES_DE_INVARIANTE` y no se escriben a mano en el
    SQL por una razón concreta: un control que lleva un `\\` adentro, escrito
    a mano dentro de un literal de Python que a su vez es un literal de
    BigQuery, se escapa mal con una facilidad notable — y un control mal
    escapado se ve igual que uno que funciona. Generarlo también deja que un
    test recorra la MISMA lista que viaja a la consulta.
    """
    import json

    def lit(s: str) -> str:
        # JSON y los literales de BigQuery comparten el escape que importa
        # acá (`\\`, `\"`, `\n`), así que no hace falta un escapador propio.
        return json.dumps(s, ensure_ascii=False)

    filas = []
    for i, (clase, mencion, pos, answer) in enumerate(CONTROLES_DE_INVARIANTE):
        campos = f"{lit(clase)}, {lit(mencion)}, {pos}, {lit(answer)}"
        if i == 0:
            campos = (
                f"{lit(clase)} AS clase, {lit(mencion)} AS mencion, "
                f"{pos} AS pos_char, {lit(answer)} AS answer_text"
            )
        filas.append(f"STRUCT({campos})")
    sep = ",\n            "
    return "SELECT * FROM UNNEST([\n            " + sep.join(filas) + "\n          ])"


def resumir_invariante(fila: dict) -> bool:
    """¿La medición permite afirmar que CADA `pos_char` apunta a su mención?

    El veredicto que devuelve esta función viaja en la fila bajo
    `cada_offset_apunta_a_su_mencion` —ese nombre y no «la invariante»— y es
    el que el panel publica. **El nombre es largo y específico a propósito:
    lo que el chip afirma tiene que poder comprobarse leyendo la consulta
    que lo calcula**, y lo que la consulta calcula sobre las menciones
    reales es un solo predicado:
    `SUBSTR(answer_text, pos_char, LENGTH(mencion)) != mencion`.

    Función aparte y pura, para poder probar sin BigQuery los casos que la
    tabla real no produce: una tabla vacía, o un detector que no detecta.

    Son cuatro condiciones y **las cuatro hacen falta**:

    * cero menciones reales con el offset corrido — lo que se quiere
      afirmar;
    * **TODOS los controles detectados** —no «alguno»—, porque sin esto el
      cero de arriba podría venir de un detector roto y se leería igual. Hay
      un control por cada carácter del alfabeto: exigir «al menos uno»
      dejaría pasar un alfabeto incompleto, que es justo el defecto que
      tenía este guardia. **Van los de las DOS clases**, también los de
      markdown, aunque el veredicto ya no afirme nada sobre el markdown: los
      dos predicados se evalúan en el MISMO `SELECT` de la misma CTE, así
      que un control apagado dice que esa consulta está rota, y una consulta
      rota no es fuente fiable para la columna de al lado;
    * al menos una mención real — con la tabla vacía el cero de arriba se
      cumple por vacuidad, que es «no pude mirar» disfrazado de «no pasó
      nada».

    ── Lo que este veredicto DEJÓ DE COMPROBAR ───────────────────────────

    **Un guardia que se retira tiene que dejar dicho qué dejó de mirar.**

    Hasta `e9ebaec` acá había una quinta condición:
    `con_sintaxis_de_markdown == 0`, o sea que ninguna mención viva trajera
    sintaxis de markdown adentro. **Salió del veredicto, y no se aflojó
    nada**, porque era un PROXY.

    * **Qué protegía de verdad:** que el render pudiera emitir cada mención
      como un solo `<mark>` que la cubriera entera. Una mención con un `*` o
      un `\\` adentro cruzaba un delimitador y salía partida.
    * **Dónde vive HOY esa protección**, que es lo que el próximo lector
      necesita saber para no creer que se aflojó:
      `tests/api/panel/test_invariante_viva.py::test_el_render_emite_cada_mencion_viva_de_una_pieza`
      pasa las 7.816 menciones vivas del drill-down por el renderer de
      verdad (`markdown.render_con_diagnostico`) y exige que ninguna se
      parta, con su propio detector-del-detector
      (`test_el_diagnostico_del_render_detecta`). Y aguas abajo,
      `app._resaltado_fiel` no publica un resaltado que no sea la mención.
      O sea: una medición del render en lugar de un proxy del render.
    * **Por qué no podía quedarse:** es una propiedad del DATO que dejó de
      cumplirse en `alias-v3` —el matcher guarda el alias tal cual aparece
      en el texto— y no se va a volver a cumplir, porque el texto que
      escriben los modelos va a seguir trayendo markdown. Dejarla habría
      hecho que el panel publicara un veredicto negativo **para siempre**
      por una propiedad que ya no implica nada sobre si lo que se ve en
      pantalla es correcto.
    * **Lo que el reemplazo NO cubre, escrito:** el guardia viejo, de
      rebote, señalaba falsos positivos de MARCA que casualmente traían
      markdown adentro (`la **tercera` sobre «la tercera app de viajes»).
      El test del render ya no los ve, y es correcto que no los vea: mide el
      render. Eso es criterio de matcher y queda abierto.

    `con_sintaxis_de_markdown` **sigue medido y sigue viajando en la fila**:
    lo que salió es su peso en el veredicto, no la medición. Por eso los
    controles de markdown siguen exigidos — son los que hacen que esa cifra
    publicada signifique algo.
    """
    return (
        fila.get("menciones", 0) > 0
        and fila.get("offset_que_no_apunta_a_la_mencion", -1) == 0
        and _todos_los_controles_detectados(fila, "markdown")
        and _todos_los_controles_detectados(fila, "offset")
    )


def _todos_los_controles_detectados(fila: dict, clase: str) -> bool:
    """TODOS los controles de esa clase, no «al menos uno».

    Con un solo control por clase las dos redacciones daban lo mismo. Con
    uno por carácter ya no: «al menos uno» dejaría pasar un alfabeto al que
    le falta un carácter —el control de ese carácter se apagaría y los otros
    diez seguirían encendidos— que es exactamente el modo de falla que los
    controles vinieron a cerrar.

    El total viaja MEDIDO en la fila, no escrito acá: agregar un control no
    tiene que obligar a tocar este archivo, y una cifra congelada en el
    código se despega del dato sin que nadie lo note.
    """
    puestos = fila.get(f"controles_{clase}", 0)
    return puestos > 0 and fila.get(f"control_{clase}_detectado", -1) == puestos


def _promedio_con_huecos(suma, con_dato: int) -> float | None:
    """Promedio de una superficie sobre las marcas que tienen número en
    ella; sin ninguna, `None` (no 0)."""
    return None if con_dato <= 0 else float(suma or 0) / con_dato


class PanelStore(Protocol):
    # De qué corrida son las cifras que sirve este store. Es parte del
    # protocolo y no un detalle de la implementación de BigQuery: el panel
    # tiene que poder declarar en pantalla de dónde salió lo que muestra.
    run_id: str | None

    def ranking(self, category_id: str | None = None) -> list[dict]: ...
    def categorias(self) -> list[dict]: ...
    def marca(self, brand_id: str, category_id: str | None = None) -> dict | None: ...
    def categorias_de_marca(self, brand_id: str) -> list[dict]: ...
    def superficies(self, brand_id: str, category_id: str) -> list[dict]: ...
    def apertura_por_reactivo(self, brand_id: str, category_id: str) -> list[dict]: ...
    def respuestas_de_celda(
        self, brand_id: str, plataforma: str, category_id: str
    ) -> list[dict]: ...
    def catalogo_de_respuestas(
        self, brand_id: str, category_id: str) -> list[dict]: ...
    def respuestas_de_marca(
        self, brand_id: str, category_id: str, plataforma: str,
        reactivo_id: str, nivel: str, registro: str) -> list[dict]: ...
    def clases_de_mencion(
        self, brand_id: str, plataforma: str,
        reactivo_id: str) -> dict[str, str]: ...
    def citas_de_marca(self, brand_id: str) -> list[dict]: ...
    def promedio_de_categoria(self, category_id: str) -> dict: ...
    def promedio_de_marcas(
        self, category_id: str, marcas: tuple[str, ...]) -> dict: ...
    def conteo_de_recomendacion(
        self, brand_id: str, category_id: str) -> dict | None: ...
    def conteo_de_confiabilidad(
        self, brand_id: str, category_id: str) -> dict | None: ...
    def extraccion_de_marca(
        self, brand_id: str) -> tuple[list[dict], list[dict]]: ...
    def preguntas_de_conviene(
        self, brand_id: str) -> dict[str, list[str]]: ...
    def respuesta_por_id(
        self, response_id: str, marca: str | None = None) -> dict | None: ...
    def crudos_de_tarjetas(self) -> list[dict]: ...
    def ids_de_respuestas(self) -> frozenset[str]: ...
    def validar_escenario(self) -> dict: ...
    def validar_invariante_de_menciones(self) -> dict: ...


#: Cuántas marcas guarda en memoria `BigQueryPanelStore.citas_de_marca`.
MARCAS_EN_CACHE_DE_CITAS = 128


def _conteo_de_filas(filas: list[dict], claves: tuple[str, ...]) -> dict | None:
    """El conteo de menciones juzgadas que devuelve la consulta, o `None` si
    no hay ninguna: la pantalla no dibuja un cero que nadie midió."""
    if not filas or not int(filas[0].get("total") or 0):
        return None
    return {k: int(filas[0][k] or 0) for k in claves}


class BigQueryPanelStore:
    def __init__(
        self,
        client: Any,
        run_id: str = RUN_ID,
        matcher_version: str = MATCHER_VERSION,
        escenario_pesos: str = ESCENARIO_PESOS,
        dimension: str = DIMENSION,
        confianza_umbral: str = CONFIANZA_UMBRAL,
        supresiones_version: str | None = SUPRESIONES_VERSION,
        extractor_version: str = EXTRACTOR_VERSION,
        categorias_listadas: tuple[str, ...] | None = CATEGORIAS_LISTADAS,
        lista: Any = None,
        segundos_de_vigencia: float = _cache.SEGUNDOS_DE_CACHE,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._c = client
        #: Cuánto vale lo que el store guarda en memoria (las citas por marca,
        #: el promedio por categoría y el ajuste de las marcas sin menciones).
        #: `PanelStoreEnCache` le fija su propia vigencia y su reloj (ver
        #: `fijar_vigencia`); `0` no guarda nada.
        self._vigencia = segundos_de_vigencia
        self._reloj = reloj
        #: Qué categorías publica el panel. Con `lista` (una
        #: `publicados.ListaPublicada`: la lista editable de producción) se
        #: lee en cada uso; sin ella, `categorias_listadas` fija (`None`: las
        #: publica todas). Ver `categorias_listadas` y `publicacion_version`.
        self._lista = lista
        self._listadas_fijas = categorias_listadas
        self.extractor_version = extractor_version
        self.run_id = run_id
        self.matcher_version = matcher_version
        self.escenario_pesos = escenario_pesos
        self.dimension = dimension
        self.confianza_umbral = confianza_umbral
        # `None` acá NO es «sin configurar»: es la versión `NULL`, que es la
        # que hoy tienen todas las filas. Ver `SUPRESIONES_VERSION`.
        self.supresiones_version = supresiones_version
        # **La fórmula sale del pin (`FORMULA_VERSION`), no del código de
        # scoring.** Si la dimensión o el escenario no tienen fórmula fijada,
        # esto levanta acá —al construir el store— y no en la primera
        # consulta.
        self.formula_version = formula_version_de(
            dimension, escenario_pesos, confianza_umbral)
        self.reactivos = reactivos_de(dimension)
        # Cada valor guardado va con la hora (de `_reloj`) en que se guardó.
        self._citas: dict[str, tuple[float, list[dict]]] = {}
        self._candado_de_citas = threading.Lock()
        self._promedios: dict[str, tuple[float, dict]] = {}
        self._candado_de_promedios = threading.Lock()
        self._sin_menciones: tuple[float, dict[tuple[str, str], dict]] | None = None
        self._candado_de_sin_menciones = threading.Lock()
        self._carga_de_sin_menciones = threading.Lock()

    def fijar_vigencia(self, segundos: float,
                       reloj: Callable[[], float]) -> None:
        """La vigencia y el reloj de lo que el store guarda en memoria. Los
        fija `PanelStoreEnCache` con los suyos, así todo lo que el panel
        guarda vence con `PANEL_CACHE_SEGUNDOS`."""
        self._vigencia = segundos
        self._reloj = reloj

    def _vigente(self, guardado: tuple[float, Any] | None) -> bool:
        """Si un valor guardado (`(hora, valor)`) todavía vale."""
        return (guardado is not None
                and self._reloj() - guardado[0] < self._vigencia)

    @property
    def categorias_listadas(self) -> tuple[str, ...] | None:
        """Las que se listan, en el orden de la grilla."""
        if self._lista is None:
            return self._listadas_fijas
        return self._lista.vigente().ids

    @property
    def categorias_publicadas(self) -> tuple[str, ...] | None:
        """Lo único que trae una consulta de filas."""
        return categorias_publicadas(self.categorias_listadas)

    @property
    def publicacion_version(self) -> int:
        """La versión de la lista editable (0 sin ella). Va en la clave de la
        caché: una publicación renueva todo lo guardado."""
        return 0 if self._lista is None else self._lista.vigente().version

    @property
    def huella(self) -> dict[str, str | None]:
        """La selección entera, para poder NOMBRARLA en un error o en un log.

        Es la misma lista que `_C11` mete en el `WHERE`: si alguien agrega un
        campo al predicado y se olvida de acá, el mensaje de `SeleccionVacia`
        describe una selección distinta de la que se pidió — y hay un test
        que compara las dos.

        **También es la fuente de los parámetros**: `_q` la expande entera en
        el `QueryJobConfig`. Por eso `supresiones_version` viaja con su
        `None` crudo y no con un rótulo legible: `None` es el `NULL` que el
        `IS NOT DISTINCT FROM` tiene que comparar. Lo legible lo pone la
        pantalla (`vistas.medicion`), que es donde se lee, no acá.
        """
        return {
            "run_id": self.run_id,
            "matcher_version": self.matcher_version,
            "escenario_pesos": self.escenario_pesos,
            "dimension": self.dimension,
            "formula_version": self.formula_version,
            "confianza_umbral": self.confianza_umbral,
            "supresiones_version": self.supresiones_version,
        }

    def _exigir_filas(self, filas: list[dict]) -> list[dict]:
        """Cero filas para la selección entera es un ERROR, no una pantalla
        vacía. Ver `SeleccionVacia`."""
        if not filas:
            raise SeleccionVacia(self.huella)
        return filas

    # ── plomería ──────────────────────────────────────────────────────────

    def _q(self, sql: str, *, tope_bytes: int = TOPE_BYTES_POR_CONSULTA,
           **extra: Any) -> list[dict]:
        return esperar(self._lanzar(sql, tope_bytes=tope_bytes, **extra), sql)

    def _lanzar(self, sql: str, *, tope_bytes: int = TOPE_BYTES_POR_CONSULTA,
                **extra: Any) -> Any:
        """El job de `_q`, lanzado y sin esperar (ver `esperar`): con los
        mismos parámetros, tope de bytes y límite de tiempo."""
        from google.cloud import bigquery

        params = {
            **self.huella,
            **({"categorias_publicadas": list(self.categorias_publicadas)}
               if self.categorias_publicadas is not None else {}),
            **extra,
        }
        qp = []
        for k, v in params.items():
            if isinstance(v, (list, tuple)):
                qp.append(bigquery.ArrayQueryParameter(k, "STRING", list(v)))
            elif isinstance(v, int) and not isinstance(v, bool):
                # `dimensiones_del_indice` se compara contra una columna
                # INT64. Mandarlo como STRING da un error de tipo en la
                # consulta, no una comparación que siempre falla.
                qp.append(bigquery.ScalarQueryParameter(k, "INT64", v))
            else:
                qp.append(bigquery.ScalarQueryParameter(k, "STRING", v))
        return self._c.query(
            sql, job_config=configuracion_de_consulta(qp, tope_bytes=tope_bytes))

    # ── C11 ───────────────────────────────────────────────────────────────

    @property
    def _solo_publicadas(self) -> str:
        """El recorte a lo que se publica (`categorias_publicadas`): va en TODA
        consulta de filas."""
        return (" AND category_id IN UNNEST(@categorias_publicadas)"
                if self.categorias_publicadas is not None else "")

    def ranking(self, category_id: str | None = None) -> list[dict]:
        """Las marcas ordenadas por PUNTAJE ABSOLUTO de la dimensión.

        El orden es por `puntaje` y no por `posicion_categoria`: el puesto
        sirve para mostrar UNA medición, nunca para seguir un cambio. Y no es
        por percentil: ordenar por percentil responde «cuánto de tu categoría
        le ganaste», que es otra pregunta.

        Sin categoría es la consulta de la grilla, o sea TODO lo que el panel
        sirve: cero filas ahí no es «esa categoría no está», es que la
        selección entera no existe, y se declara fuerte.
        """
        filtro = " AND category_id = @category_id" if category_id else ""
        filtro += self._solo_publicadas
        sql = (
            f"SELECT {_COLS}, {_COLS_DETALLE} FROM {_JOIN_DETALLE} "
            f"WHERE {_C11}{filtro} ORDER BY d.puntaje DESC, d.nombre"
        )
        extra = {"category_id": category_id} if category_id else {}
        filas = self._q(sql, **extra)
        # Con categoría, cero filas es una categoría que no existe y lo
        # contesta el endpoint con un 404. Sin categoría no hay otra lectura.
        filas = filas if category_id else self._exigir_filas(filas)
        return self._con_sin_menciones(filas, ordenar=True)

    def _con_sin_menciones(self, filas: list[dict], *,
                           ordenar: bool = False) -> list[dict]:
        """Las filas con la regla de las marcas sin menciones puesta (ver
        `sin_menciones`). Una lista sin filas de la dimensión no consulta
        nada."""
        filas = [f for f in filas if not SM.es_oculta_por_decision(
            f.get("category_id"), f.get("brand_id"))]
        if not any(f.get("category_id") and f.get("brand_id") for f in filas):
            return filas
        ajustes = self._ajustes_sin_menciones()
        out = [SM.aplicar(f, ajustes) for f in filas]
        return SM.ordenar(out) if ordenar else out

    def _ajustes_sin_menciones(self) -> dict[tuple[str, str], dict]:
        """El ajuste de TODAS las filas de la dimensión (incluidos los puestos
        entre las marcas mencionadas). Se guarda por la vigencia del store
        (`fijar_vigencia`): las filas de la dimensión se pueden recalcular en
        su lugar con el mismo pin, y al vencer se vuelven a leer."""
        with self._candado_de_sin_menciones:
            if self._vigente(self._sin_menciones):
                return self._sin_menciones[1]
        # Una sola carga a la vez: con la portada y la ficha en paralelo,
        # varios hilos llegan aquí juntos y cada uno repetía las dos consultas.
        with self._carga_de_sin_menciones:
            with self._candado_de_sin_menciones:
                if self._vigente(self._sin_menciones):
                    return self._sin_menciones[1]
            return self._cargar_sin_menciones()

    def _cargar_sin_menciones(self) -> dict[tuple[str, str], dict]:
        # Los dos jobs se lanzan antes de esperar el primero (no dependen
        # uno del otro).
        sql_filas = (
            f"SELECT category_id, brand_id, puntaje FROM `{TABLA_DIMENSION}` "
            f"WHERE {_C11}")
        sql_nombradas = SM.sql_de_marcas_nombradas(TABLA_MENCIONES, TABLA_RESPUESTAS)
        job_filas = self._lanzar(sql_filas)
        job_nombradas = self._lanzar(sql_nombradas, reactivos=list(self.reactivos))
        filas = esperar(job_filas, sql_filas)
        nombradas = esperar(job_nombradas, sql_nombradas)
        res = SM.ajustes_de_dimension(
            [f for f in self._exigir_filas(filas)
             if f.get("category_id") and f.get("brand_id")],
            {(n["category_id"], n["brand_id"]) for n in nombradas
             if n.get("category_id") and n.get("brand_id")})
        with self._candado_de_sin_menciones:
            self._sin_menciones = (self._reloj(), res)
        return res

    def categorias(self) -> list[dict]:
        """El selector de categorías, y de paso CUÁNDO se calculó todo esto.

        `calculado_at` viaja pegado acá y no en una consulta propia por una
        razón de costo y una de latencia. La de costo: es una columna más
        sobre un escaneo que esta consulta ya paga, contra un job de
        BigQuery entero. La de latencia: el front pide `/api/categorias` al
        arrancar, así que el encabezado de procedencia no cuesta un segundo
        round-trip bloqueante delante de la primera pantalla.

        Sale por categoría porque la consulta ya está agrupada; quien la
        consume se queda con el máximo y publica UNO solo. La procedencia es
        de la corrida, no de la categoría que toque.

        Por eso es la única consulta de filas que NO se recorta a lo que se
        publica: no nombra marcas, y la lista la filtra el panel.
        """
        sql = f"""
        SELECT category_id,
               ANY_VALUE(categoria_marcas) AS categoria_marcas,
               MAX(calculado_at) AS calculado_at,
               COUNT(*) AS marcas,
               ROUND(AVG(puntaje), 1) AS puntaje_medio,
               MAX(puntaje) AS puntaje_max,
               COUNTIF(puntaje = 0) AS marcas_en_cero
        FROM `{TABLA_DIMENSION}` WHERE {_C11}
        GROUP BY category_id ORDER BY category_id
        """
        return self._exigir_filas(self._q(sql))

    def marca(self, brand_id: str, category_id: str | None = None) -> dict | None:
        """La fila de una marca EN UNA categoría.

        Una marca puede tener una fila por categoría. Con
        `category_id` es esa fila, o `None` si la marca no está en ella. Sin
        él la regla es DETERMINISTA y no depende del plan de la consulta: la
        categoría donde tiene el puntaje más alto y, si empatan, la primera
        por identificador. Para una marca de una sola categoría las dos
        formas dan la misma fila.

        Quien muestre algo MÁS de la marca (superficies, apertura, celdas)
        tiene que pedirlo con la `category_id` de la fila que recibió acá:
        mezclar categorías en una ficha es el defecto que esto cierra.
        """
        filtro = (" AND d.category_id = @category_id" if category_id else "") + (
            self._solo_publicadas)
        sql = (
            f"SELECT {_COLS}, {_COLS_DETALLE} FROM {_JOIN_DETALLE} "
            f"WHERE {_C11} AND d.brand_id = @brand_id{filtro} "
            "ORDER BY d.puntaje DESC, d.category_id LIMIT 1"
        )
        extra = {"category_id": category_id} if category_id else {}
        filas = self._q(sql, brand_id=brand_id, **extra)
        visibles = self._con_sin_menciones(filas)
        return visibles[0] if visibles else None

    def categorias_de_marca(self, brand_id: str) -> list[dict]:
        """Todas las categorías en que la marca tiene fila, en el orden de
        `marca()` sin categoría: puntaje descendente y luego identificador.
        Una sola fila por marca de una categoría."""
        sql = (
            "SELECT category_id, puntaje "
            f"FROM `{TABLA_DIMENSION}` "
            f"WHERE {_C11} AND brand_id = @brand_id{self._solo_publicadas} "
            "ORDER BY puntaje DESC, category_id"
        )
        return self._q(sql, brand_id=brand_id)

    def superficies(self, brand_id: str, category_id: str) -> list[dict]:
        """La apertura por superficie, con el peso y si ese peso es JUICIO.

        `peso_es_juicio` viaja siempre: dice si el peso de esa superficie, en
        el escenario de la fila, es una decisión y no una medición. Hoy es
        FALSE en las seis (D y E salen de encuestas Descifra).

        **La presencia y la prominencia de cada superficie vienen de
        `detalle_presencia`, por SUBCONSULTA y no por un segundo join.** Es
        deliberado: desarmar los dos arrays en el mismo `FROM` y cruzarlos por
        plataforma multiplica filas en cuanto una plataforma apareciera dos
        veces en cualquiera de los dos, y el síntoma sería una superficie
        repetida en la ficha —no un error—. Una subconsulta escalar no puede
        multiplicar nada por construcción.
        """
        sql = f"""
        SELECT s.plataforma, s.peso, s.peso_es_juicio,
               s.puntaje, s.respuestas,
               (SELECT x.presencia_efectiva FROM UNNEST(p.superficies) x
                WHERE x.plataforma = s.plataforma) AS presencia,
               (SELECT x.prominencia FROM UNNEST(p.superficies) x
                WHERE x.plataforma = s.plataforma) AS prominencia
        FROM {_JOIN_DETALLE}, UNNEST(d.superficies) s
        WHERE {_C11} AND d.brand_id = @brand_id
          AND d.category_id = @category_id
        ORDER BY s.peso DESC, s.plataforma
        """
        return self._q(sql, brand_id=brand_id, category_id=category_id)

    def validar_escenario(self) -> dict:
        """Las invariantes de C11, verificadas **por selección**.

        Un `COUNT(DISTINCT brand_id)` sobre la tabla entera daría el universo completo aunque
        esta selección estuviera a medio poblar. Por eso el predicado va
        completo y el conteo es de esta selección y de ninguna otra.

        **`filas` contra `filas_comparables` es la aserción de cardinalidad
        del join**, y es la única invariante que un test de fixture no puede
        dar. Un join que multiplica filas pasa todo lo demás: los podios
        cambian igual, los líderes nuevos aparecen igual, el rótulo dice
        siete igual, y lo único que se ve en pantalla es una marca repetida
        que parece un empate. Las dos cifras se miden en la MISMA consulta,
        del mismo lado de la tabla, para que no puedan referirse a dos
        momentos distintos.

        **`marcas_por_categoria` es el grano.** `dimension_marca` tiene una
        fila por (marca, categoría) y no por marca: desde D42 una marca puede
        competir en dos categorías. Contar marcas distintas no detectaría una
        selección que trae dos cálculos de la misma marca en la misma
        categoría, que es lo que pasaría con dos fórmulas vivas y el
        predicado corto.
        """
        sql = f"""
        WITH comparables AS (
          SELECT dimension_id, brand_id, category_id, dimension,
                 dimensiones_del_indice, percentil_en_categoria,
                 posicion_categoria, categoria_marcas, calculado_at,
                 formula_version, confianza_umbral, zona
          FROM `{TABLA_DIMENSION}` WHERE {_C11}
        ), unidas AS (
          SELECT c.*, p.presencia_efectiva, p.prominencia
          FROM comparables c
          JOIN `{TABLA_DETALLE}` p USING (dimension_id)
        )
        SELECT
          (SELECT COUNT(*) FROM comparables) AS filas_comparables,
          COUNT(*) AS filas,
          COUNT(DISTINCT brand_id) AS marcas,
          COUNT(DISTINCT category_id) AS categorias,
          COUNT(DISTINCT CONCAT(brand_id, '|', category_id))
              AS marcas_por_categoria,
          COUNT(DISTINCT dimension) AS dimensiones_servidas,
          COUNT(DISTINCT formula_version) AS formulas_servidas,
          COUNT(DISTINCT confianza_umbral) AS confianzas_servidas,
          COUNTIF(zona != 'publica') AS fuera_de_la_zona_publica,
          COUNTIF(dimension != @dimension) AS dimension_rara,
          COUNTIF(dimensiones_del_indice != @dimensiones_del_indice)
              AS dimensiones_raras,
          COUNTIF(percentil_en_categoria IS NULL) AS percentil_nulo,
          COUNTIF(posicion_categoria < 1
                  OR posicion_categoria > categoria_marcas) AS posicion_fuera,
          COUNTIF((presencia_efectiva > 0) != (prominencia IS NOT NULL))
              AS prominencia_incoherente,
          MAX(calculado_at) AS calculado_at
        FROM unidas
        """
        fila = self._q(
            sql, dimensiones_del_indice=DIMENSIONES_DEL_INDICE)[0]
        # El veredicto viaja calculado, por lo mismo que el de la invariante
        # de menciones: el panel desplegado tiene que poder decir si el join
        # conservó las filas sin que nadie reimplemente la resta en el front.
        fila["cardinalidad_intacta"] = (
            fila.get("filas_comparables") is not None
            and fila.get("filas") == fila.get("filas_comparables")
            and fila.get("filas", 0) > 0
        )
        return fila

    def validar_invariante_de_menciones(self) -> dict:
        """La propiedad del DATO sobre la que se apoya el resaltado, en VIVO.

        **Qué propiedad, dicha con precisión:** que el `pos_char` de cada
        mención caiga sobre la propia mención, o sea que
        `SUBSTR(answer_text, pos_char, LENGTH(mencion))` sea la mención. Eso
        es lo que hace que un `<mark>` del drill-down señale el texto que
        dice señalar, y es una propiedad del DATO, no del código. El
        veredicto que sale de acá se llama
        `cada_offset_apunta_a_su_mencion` por eso mismo.

        **Lo que esta consulta NO dictamina.** Mide también
        `con_sintaxis_de_markdown` y lo publica como cifra, pero esa columna
        ya no entra en el veredicto: si el render puede emitir cada mención
        de una pieza se mide donde se puede medir, que es pasando las
        menciones vivas por el renderer de verdad
        (`test_el_render_emite_cada_mencion_viva_de_una_pieza`). Ver el
        docstring de `resumir_invariante` para el detalle del retiro.

        `menciones` se repuebla cuando el matcher cambia. Un matcher
        corregido puede producir tramos más largos, alias nuevos o
        coincidencias que antes no hacía, y la propiedad dejaría de valer
        **sin que nada se ponga rojo**: los tests de fixture seguirían
        verdes, porque la fixture está congelada, y la pantalla mostraría
        resaltados corridos sin avisar.

        **Por qué viajan los controles.** Un cero en
        `con_sintaxis_de_markdown` tiene dos causas posibles: que el dato
        esté limpio, o que el detector esté roto. Las dos se ven idénticas.
        Por eso la consulta mete filas sintéticas que SÍ violan la
        invariante y las hace pasar por **el mismo predicado** que las
        reales: los predicados se evalúan una sola vez, en `detalle`, y
        recién después se cuentan por separado. Si un control no se detecta,
        el detector no funciona y el cero de al lado no significa nada.

        **Y hay un control por cada carácter del alfabeto.** Los controles
        hacían su trabajo —detectaban lo que sabían detectar— mientras el
        alfabeto estaba incompleto: le faltaban `\\`, `(`, `)` y `>`, y la
        barra invertida sola escondía 12 menciones reales de un matcher
        que está en la tabla hoy. Un control de muestra no puede destapar
        eso; uno por
        carácter sí, porque borrar un carácter del predicado apaga su
        control y la medición se declara inválida. Por eso la fila trae
        también `controles_markdown` y `controles_offset`: el resumen exige
        que estén detectados TODOS, no alguno.

        Se mide sobre el corpus que el drill-down efectivamente renderiza:
        nivel categoría, reactivos de Visibilidad. No afirma ninguna cifra.
        """
        sql = f"""
        WITH m AS (
          SELECT response_id, mencion, pos_char
          FROM `{TABLA_MENCIONES}`
          WHERE run_id = @run_id AND matcher_version = @matcher_version
            AND brand_id IS NOT NULL
        ), r AS (
          SELECT response_id, answer_text
          FROM `{TABLA_RESPUESTAS}`
          WHERE run_id = @run_id AND level = 'category' AND status = 'ok'
            AND reactivo_id IN UNNEST(@reactivos)
        ), reales AS (
          SELECT CAST(NULL AS STRING) AS clase,
                 m.mencion, m.pos_char, r.answer_text
          FROM m JOIN r USING (response_id)
        ), controles AS (
          -- POSITIVOS CONOCIDOS. Violan la invariante a propósito: los de
          -- clase `markdown` traen sintaxis adentro —uno por cada carácter
          -- del alfabeto—, el de clase `offset` tiene el `pos_char`
          -- apuntando a otro lado. No son datos: son la prueba de que el
          -- detector detecta. Salen de `CONTROLES_DE_INVARIANTE`.
          {_sql_controles()}
        ), detalle AS (
          -- Los dos predicados se escriben UNA sola vez y se aplican a las
          -- reales y a los controles por igual. Si alguien los rompe, el
          -- control deja de detectarse y el test se pone rojo. Escritos dos
          -- veces, romper uno dejaría el otro intacto y el control no
          -- probaría nada.
          --
          -- El alfabeto del primero vive en `SINTAXIS_DE_MARKDOWN`, que es
          -- el MISMO texto que usan los tests: el predicado que corre
          -- contra la tabla y el que se prueba en la suite no se pueden
          -- separar con el tiempo.
          SELECT clase,
                 REGEXP_CONTAINS(mencion, r'{SINTAXIS_DE_MARKDOWN}')
                     AS tiene_markdown,
                 SUBSTR(answer_text, pos_char, LENGTH(mencion)) != mencion
                     AS offset_malo
          FROM (SELECT * FROM reales UNION ALL SELECT * FROM controles)
        )
        SELECT
          COUNTIF(clase IS NULL) AS menciones,
          COUNTIF(clase IS NULL AND tiene_markdown)
              AS con_sintaxis_de_markdown,
          COUNTIF(clase IS NULL AND offset_malo)
              AS offset_que_no_apunta_a_la_mencion,
          -- Los totales viajan MEDIDOS al lado de los detectados. Sin el
          -- total, «detectado > 0» es lo único que se puede exigir, y eso
          -- deja pasar un alfabeto al que le falta un carácter.
          COUNTIF(clase = 'markdown') AS controles_markdown,
          COUNTIF(clase = 'markdown' AND tiene_markdown)
              AS control_markdown_detectado,
          COUNTIF(clase = 'offset') AS controles_offset,
          COUNTIF(clase = 'offset' AND offset_malo)
              AS control_offset_detectado
        FROM detalle
        """
        fila = self._q(sql, reactivos=list(REACTIVOS_VISIBILIDAD))[0]
        # El veredicto viaja CALCULADO y con nombre propio: lo que afirma
        # —que cada `pos_char` cae sobre su propia mención— es exactamente lo
        # que el predicado de arriba comprueba, ni más ni menos. Se llamaba
        # `invariante_se_cumple`, un nombre genérico que empaquetaba dos
        # propiedades distintas; al salir una, el nombre tenía que dejar de
        # ser genérico o el panel publicaría más de lo que comprobó.
        fila["cada_offset_apunta_a_su_mencion"] = resumir_invariante(fila)
        return fila

    # ── El drill-down ─────────────────────────────────────────────────────

    def apertura_por_reactivo(self, brand_id: str, category_id: str) -> list[dict]:
        """Cuántas de las 3 repeticiones de CADA reactivo nombran a la marca.

        Es la consulta que desarma la lectura falsa del 50 %: de las celdas
        que están en la mitad, la enorme mayoría tiene las tres apariciones
        concentradas en un solo reactivo. O sea que el modelo no duda —es
        perfectamente consistente— y lo que pasa es que las dos preguntas
        convocan marcas distintas. Sin esta apertura, un 50 % se lee como
        «la nombra la mitad de las veces», que en nueve de cada diez casos
        es falso.

        No proyecta `answer_text`: solo cuenta.
        """
        sql = f"""
        WITH marca AS (
          -- La categoría contra la que se arma el corpus. Sale de la
          -- tabla comparable y no de `detalle_presencia`: el detalle no la
          -- tiene, y pedirla acá sería un join de más.
          SELECT category_id FROM `{TABLA_DIMENSION}`
          WHERE {_C11} AND brand_id = @brand_id
            AND category_id = @category_id
        ), resp AS (
          SELECT r.response_id, r.platform, r.reactivo_id
          FROM `{TABLA_RESPUESTAS}` r, marca
          WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
            AND r.reactivo_id IN UNNEST(@reactivos)
            AND r.category_id = marca.category_id
        ), men AS (
          SELECT DISTINCT response_id FROM `{TABLA_MENCIONES}`
          WHERE run_id = @run_id AND matcher_version = @matcher_version
            AND brand_id = @brand_id
        )
        SELECT resp.platform AS plataforma, resp.reactivo_id,
               COUNT(*) AS respuestas,
               COUNTIF(men.response_id IS NOT NULL) AS apariciones
        FROM resp LEFT JOIN men USING (response_id)
        GROUP BY 1, 2 ORDER BY 1, 2
        """
        return self._q(
            sql, brand_id=brand_id, category_id=category_id,
            reactivos=list(REACTIVOS_VISIBILIDAD)
        )

    def citas_de_marca(self, brand_id: str) -> list[dict]:
        """Las citas de las respuestas a preguntas SOBRE la marca.

        Una fila por (superficie, URL final): `{plataforma, url_final,
        dominio_real, citas}`, con `citas` = filas de la vista (C12), sin
        deduplicar por respuesta. Nivel `brand` y `brand_id` de la ficha; el
        run es el del pin. **No depende de la categoría**: las preguntas de
        marca no la llevan en la vista (todas traen `category_id` NULL).

        Costo: la vista tiene piso de escaneo (C12); el filtro por marca no
        poda. Medido el 2026-10-13: ~71 MB facturados por consulta (~US$ 0,0004).
        Por eso se guarda en memoria por marca, con la vigencia del store
        (`fijar_vigencia`) y tope `MARCAS_EN_CACHE_DE_CITAS`.
        """
        with self._candado_de_citas:
            if self._vigente(self._citas.get(brand_id)):
                return self._citas[brand_id][1]
        sql = f"""
        SELECT f.platform AS plataforma, f.url_final, f.dominio_real,
               COUNT(*) AS citas
        FROM `{TABLA_FUENTES}` f
        WHERE f.run_id = @run_id AND f.level = 'brand'
          AND f.brand_id = @brand_id
        GROUP BY 1, 2, 3
        ORDER BY citas DESC, plataforma, url_final
        """
        filas = self._q(sql, brand_id=brand_id)
        with self._candado_de_citas:
            self._citas.pop(brand_id, None)
            if len(self._citas) >= MARCAS_EN_CACHE_DE_CITAS:
                self._citas.pop(next(iter(self._citas)))
            self._citas[brand_id] = (self._reloj(), filas)
        return filas

    def promedio_de_categoria(self, category_id: str) -> dict:
        """El promedio simple de la dimensión sobre las marcas de la categoría.

        `{marcas, puntaje, superficies: [{plataforma, puntaje}]}`. Cuenta
        **todas** las marcas de la categoría que sirve el pin, la propia
        incluida. El denominador es el número de marcas, no el de filas de
        cada superficie: una marca que una superficie no nombra aporta su 0
        (así está definida la métrica). Una superficie SIN puntaje (`NULL`:
        la marca la nombró y ninguna de sus menciones cuenta) no es un 0:
        esa marca sale del denominador de esa superficie. Sin ninguna marca
        con número en la superficie, su `puntaje` es `None`. Cero marcas:
        `puntaje` en `None`, no 0.

        `filas` y `marcas` se miden en la misma consulta: si difieren, la
        selección trae dos cálculos de una marca (dos fórmulas vivas) y el
        promedio sería de un número que nadie declaró; se falla fuerte. Se
        guarda por categoría, con la vigencia del store (`fijar_vigencia`).
        """
        with self._candado_de_promedios:
            if self._vigente(self._promedios.get(category_id)):
                return self._promedios[category_id][1]
        res = self._promedio(category_id, None)
        with self._candado_de_promedios:
            self._promedios[category_id] = (self._reloj(), res)
        return res

    def promedio_de_marcas(self, category_id: str,
                           marcas: tuple[str, ...]) -> dict:
        """El mismo promedio simple, sobre `marcas` (la cartera) y no sobre la
        categoría entera: solo las marcas de la lista que tienen fila en la
        categoría. Misma forma y misma regla que `promedio_de_categoria`."""
        return self._promedio(category_id, tuple(marcas))

    def _promedio(self, category_id: str,
                  marcas: tuple[str, ...] | None) -> dict:
        filtro = " AND brand_id IN UNNEST(@marcas)" if marcas is not None else ""
        extra = {"marcas": list(marcas)} if marcas is not None else {}
        if marcas is not None and not marcas:
            return {"marcas": 0, "puntaje": None, "superficies": []}
        # El promedio es solo entre las marcas con menciones (ver
        # `sin_menciones`): sus ceros no son una medición.
        excluir = SM.sin_menciones_de(
            self._ajustes_sin_menciones(), category_id
        ) | SM.ocultas_por_decision_en(category_id)
        sql = f"""
        WITH base AS (
          SELECT brand_id, puntaje, superficies
          FROM `{TABLA_DIMENSION}`
          WHERE {_C11} AND category_id = @category_id{filtro}
            AND brand_id NOT IN UNNEST(@excluir)
        )
        SELECT CAST(NULL AS STRING) AS plataforma, CAST(NULL AS FLOAT64) AS peso,
               COUNT(DISTINCT brand_id) AS marcas, COUNT(*) AS filas,
               SUM(puntaje) AS suma, 0 AS sin_dato
        FROM base
        UNION ALL
        SELECT s.plataforma, ANY_VALUE(s.peso), COUNT(DISTINCT b.brand_id),
               COUNT(*), SUM(s.puntaje), COUNTIF(s.puntaje IS NULL)
        FROM base b, UNNEST(b.superficies) s
        GROUP BY s.plataforma
        """
        filas = self._q(sql, category_id=category_id, excluir=sorted(excluir),
                        **extra)
        total = next((f for f in filas if f.get("plataforma") is None), None)
        n = int((total or {}).get("marcas") or 0)
        if total and int(total.get("filas") or 0) != n:
            raise ApiError(
                "internal",
                "El promedio de la categoría encontró filas repetidas "
                f"({total.get('filas')} filas para {n} marcas) en "
                f"`{TABLA_DIMENSION}`: la selección trae dos cálculos de una "
                "misma marca.")
        if n == 0:
            res = {"marcas": 0, "puntaje": None, "superficies": []}
        else:
            por_sup = sorted(
                (f for f in filas if f.get("plataforma") is not None),
                key=lambda f: (-(f.get("peso") or 0), f["plataforma"]))
            res = {
                "marcas": n,
                "puntaje": float(total["suma"] or 0) / n,
                "superficies": [
                    {"plataforma": f["plataforma"],
                     "puntaje": _promedio_con_huecos(
                         f["suma"], n - int(f.get("sin_dato") or 0))}
                    for f in por_sup],
            }
        return res

    def extraccion_de_marca(
        self, brand_id: str
    ) -> tuple[list[dict], list[dict]]:
        """Las filas de la zona cualitativa de una marca (C19): `(respuestas,
        ítems)` de la corrida y la versión del extractor del pin.

        Proyección explícita: `salida_cruda` (el JSON del modelo) no viaja. Las
        dos tablas son chicas y se filtran por marca (clustering). Sin filas,
        dos listas vacías: la zona sale vacía y el panel lo dice.
        """
        from google.cloud import bigquery

        params = [
            bigquery.ScalarQueryParameter("run_id", "STRING", self.run_id),
            bigquery.ScalarQueryParameter(
                "extractor_version", "STRING", self.extractor_version),
            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)]
        cfg = configuracion_de_consulta(params)

        # Los dos jobs se lanzan antes de esperar el primero: no dependen uno
        # del otro y BigQuery los corre a la vez.
        lanzados = []
        for tabla, columnas in ((TABLA_EXTRACCION_RESPUESTAS, _COLS_EXTRACCION_RESPUESTAS),
                                (TABLA_EXTRACCION_ITEMS, _COLS_EXTRACCION_ITEMS)):
            sql = (f"SELECT {columnas} FROM `{tabla}` "
                   "WHERE run_id = @run_id "
                   "AND extractor_version = @extractor_version "
                   "AND brand_id = @brand_id")
            lanzados.append((self._c.query(sql, job_config=cfg), sql))
        respuestas, items = (esperar(job, sql) for job, sql in lanzados)
        return respuestas, items

    def preguntas_de_conviene(self, brand_id: str) -> dict[str, list[str]]:
        """El texto EXACTO de la pregunta de «¿Conviene?» (reactivo 4.1) que se
        envió a las IA, por registro: `{registro: [texto, ...]}` con los textos
        distintos (normalmente uno). Sale de `prompt_text` de las mismas
        respuestas que la extracción leyó (misma corrida, misma versión del
        extractor), con el nombre de la marca ya sustituido. Un registro sin
        respuestas leídas no aparece."""
        from google.cloud import bigquery

        cfg = configuracion_de_consulta([
            bigquery.ScalarQueryParameter("run_id", "STRING", self.run_id),
            bigquery.ScalarQueryParameter(
                "extractor_version", "STRING", self.extractor_version),
            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)])
        sql = f"""
        SELECT e.registro AS registro, r.prompt_text AS prompt_text
        FROM `{TABLA_EXTRACCION_RESPUESTAS}` e
        JOIN `{TABLA_RESPUESTAS}` r
          ON r.response_id = e.response_id AND r.run_id = e.run_id
        WHERE e.run_id = @run_id AND e.extractor_version = @extractor_version
          AND e.brand_id = @brand_id AND e.reactivo_id = '4.1'
          AND e.estado = 'ok' AND r.prompt_text IS NOT NULL
        GROUP BY registro, prompt_text
        ORDER BY registro, prompt_text
        """
        out: dict[str, list[str]] = {}
        for f in ejecutar(self._c, sql, cfg):
            out.setdefault(f["registro"], []).append(f["prompt_text"])
        return out

    def conteo_de_recomendacion(
        self, brand_id: str, category_id: str
    ) -> dict | None:
        """Cuántas menciones de la marca en la categoría fueron a favor,
        neutras, en contra o quedaron pendientes, según el consenso de los
        jueces (`recomendacion_consenso_vigente`).

        Cuenta anclas (una por aparición con veredicto) de la corrida del pin y
        **deja fuera las eliminadas**: una mención que una persona confirmó que
        no es la marca no cuenta. «A favor» y «en contra» salen del signo del
        consenso (+1, −1); «neutras» y «mixtas» valen las dos 0 en el signo,
        así que se separan por la etiqueta efectiva; «pendientes» son las que
        no tienen mayoría y por eso no tienen signo. Las cinco suman el total. Sin ninguna mención, `None`: la
        pantalla no dibuja un cero que nadie midió.
        """
        sql = f"""
        SELECT COUNTIF(signo = 1) AS a_favor,
               COUNTIF(etiqueta = 'neutra') AS neutras,
               COUNTIF(etiqueta = 'mixta') AS mixtas,
               COUNTIF(signo = -1) AS en_contra,
               COUNTIF(etiqueta = 'pendiente') AS pendientes,
               COUNT(*) AS total
        FROM `{TABLA_CONSENSO_RECOMENDACION}`
        WHERE run_id = @run_id AND brand_id = @brand_id
          AND categoria = @category_id AND NOT mencion_eliminada
        """
        filas = self._q(sql, brand_id=brand_id, category_id=category_id)
        return _conteo_de_filas(
            filas, ("a_favor", "neutras", "mixtas", "en_contra", "pendientes"))

    def conteo_de_confiabilidad(
        self, brand_id: str, category_id: str
    ) -> dict | None:
        """Lo mismo para Confiabilidad: cuántas menciones de la marca en la
        categoría quedaron a favor, neutras, mixtas, en contra o pendientes
        según el consenso de los jueces (`polaridad_consenso_p6`).

        Misma definición de mención juzgada que la de Recomendación: una fila
        por ancla de la corrida del pin, **sin las eliminadas**, con la
        polaridad efectiva (la decisión de una persona ya viene aplicada).
        Los reactivos son los de la dimensión (`self.reactivos`, 1.3): la vista
        trae también los de otras dimensiones. Aquí la polaridad tiene cuatro
        valores, y «mixtas» sale aparte: el puntaje las cuenta como 0, y
        mezclarlas con las neutras escondería cuántas son. Sin ninguna
        mención, `None`.
        """
        # Los reactivos salen del mapa del índice, nunca de la URL.
        reactivos = ", ".join(f"'{r}'" for r in self.reactivos)
        sql = f"""
        SELECT COUNTIF(polaridad = 'positivo') AS a_favor,
               COUNTIF(polaridad = 'neutral') AS neutras,
               COUNTIF(polaridad = 'mixto') AS mixtas,
               COUNTIF(polaridad = 'negativo') AS en_contra,
               COUNTIF(polaridad = 'pendiente') AS pendientes,
               COUNT(*) AS total
        FROM `{TABLA_CONSENSO_POLARIDAD}`
        WHERE run_id = @run_id AND brand_id = @brand_id
          AND categoria = @category_id AND reactivo_id IN ({reactivos})
          AND NOT mencion_eliminada
        """
        filas = self._q(sql, brand_id=brand_id, category_id=category_id)
        return _conteo_de_filas(
            filas, ("a_favor", "neutras", "mixtas", "en_contra", "pendientes"))

    def respuesta_por_id(
        self, response_id: str, marca: str | None = None
    ) -> dict | None:
        """Una respuesta entera, por su identificador, para el modal.

        **Dos consultas, para no escanear todo el texto.** `response_id` no es
        columna de clustering; buscarlo con `answer_text` proyectado leería
        el texto de las 39.000 respuestas. La primera trae solo los metadatos
        (nivel, marca, categoría, plataforma); la segunda pide el texto con la
        plataforma y la marca (o el nivel categoría) en el `WHERE`, que son las
        columnas por las que la tabla está agrupada.

        Las menciones que se resaltan son las de `marca` (o, si no se pide, las
        de la marca de la propia respuesta en el nivel marca; ninguna en el nivel
        categoría). Llevan la corrida y el `matcher_version` del pin.
        """
        metas = self._q(
            f"""
            SELECT response_id, level, brand_id, category_id, platform
            FROM `{TABLA_RESPUESTAS}`
            WHERE run_id = @run_id AND response_id = @response_id
              AND status = 'ok'
            LIMIT 1
            """,
            response_id=response_id)
        if not metas:
            return None
        meta = metas[0]
        resaltar = marca or meta.get("brand_id")
        filtro = ("r.brand_id = @brand_id AND r.level = 'brand'"
                  if meta.get("level") == "brand"
                  else "r.level = 'category' AND r.category_id = @category_id")
        filas = self._q(
            f"""
            WITH resp AS (
              SELECT r.response_id, r.level, r.brand_id, r.category_id,
                     r.platform AS plataforma, r.reactivo_id, r.registro,
                     r.run_index, r.web_search, r.captured_at, r.prompt_text,
                     r.answer_text
              FROM `{TABLA_RESPUESTAS}` r
              WHERE r.run_id = @run_id AND r.platform = @plataforma
                AND r.response_id = @response_id AND r.status = 'ok'
                AND {filtro}
            ), fuentes AS (
              SELECT f.response_id,
                     ARRAY_AGG(STRUCT(
                       f.title AS title, f.position AS position,
                       f.url_final AS url_final,
                       f.dominio_real AS dominio_real,
                       f.estado_resolucion AS estado_resolucion
                     ) ORDER BY f.position) AS fuentes
              FROM `{TABLA_FUENTES}` f
              WHERE f.run_id = @run_id AND f.response_id = @response_id
              GROUP BY f.response_id
            ), men AS (
              SELECT response_id,
                     ARRAY_AGG(STRUCT(mencion, pos_char, orden, veces, confianza)
                               ORDER BY pos_char) AS menciones
              FROM `{TABLA_MENCIONES}`
              WHERE run_id = @run_id AND matcher_version = @matcher_version
                AND response_id = @response_id AND brand_id = @resaltar
              GROUP BY response_id
            )
            SELECT resp.*, IFNULL(f.fuentes, []) AS fuentes,
                   IFNULL(men.menciones, []) AS menciones
            FROM resp
            LEFT JOIN fuentes f USING (response_id)
            LEFT JOIN men USING (response_id)
            """,
            response_id=response_id, plataforma=meta.get("platform") or "",
            brand_id=meta.get("brand_id") or "",
            category_id=meta.get("category_id") or "",
            resaltar=resaltar or "")
        return filas[0] if filas else None

    def ids_de_respuestas(self) -> frozenset[str]:
        """Los `response_id` que `respuesta_por_id` puede encontrar: los de la
        corrida del pin con `status = 'ok'`, el mismo predicado que su
        primera consulta.

        Para validar el id de `/api/respuesta/{id}` SIN consultar (auditoría:
        cada id inventado costaba ~10 MB facturados). Una sola columna,
        ~44.000 filas en la corrida beta: unos pocos MB, en memoria.
        """
        filas = self._q(
            f"""
            SELECT DISTINCT response_id
            FROM `{TABLA_RESPUESTAS}`
            WHERE run_id = @run_id AND status = 'ok'
            """)
        return frozenset(f["response_id"] for f in filas)

    def crudos_de_tarjetas(self) -> list[dict]:
        """`response_id`, `answer_text` y `raw_item` de las respuestas de
        Google AI Mode de la corrida que traen tarjetas de lugar.

        Es la única consulta que proyecta `raw_item`. La llama
        `tarjetas.TarjetasDeLugar` UNA vez por proceso y solo con un pin que
        lee tarjetas: ≈ 270 MB procesados (medido en la corrida Alpha, 32
        filas). El filtro es el mismo que reconoce la tarjeta en el texto
        (`ai_mode.lineas_de_tarjeta`), sin el ancla de comienzo de línea.
        """
        return self._q(
            f"""
            SELECT response_id, answer_text, raw_item
            FROM `{TABLA_RESPUESTAS}`
            WHERE run_id = @run_id AND platform = @plataforma
              AND status = 'ok'
              AND STRPOS(answer_text, @marca_de_tarjeta) > 0
            """,
            plataforma=AM.PLATAFORMA, marca_de_tarjeta="[Cómo llegar](",
            tope_bytes=TOPE_BYTES_CRUDOS_DE_TARJETAS)

    def respuestas_de_celda(
        self, brand_id: str, plataforma: str, category_id: str
    ) -> list[dict]:
        """Las respuestas de una celda marca × superficie, con su texto.

        **Devuelve también las respuestas donde la marca NO aparece**, con
        `menciones` vacío. Es deliberado: un `puntaje = 0` es un cero
        MEDIDO —ninguna de las respuestas de su categoría la nombró— y no un
        dato faltante. Si solo se listaran las respuestas con mención, el
        cero habría que creérselo; listándolas todas, se audita.

        **Cuántas son no se escribe acá**: salen de la consulta, que pide los
        reactivos que la fórmula declara. Con un reactivo son 3 por celda;
        con los dos de antes eran 6. Un número fijo en este docstring sería
        la quinta copia de una cifra que ya cambió una vez.

        Único sitio que proyecta `answer_text`, y exige marca y superficie.
        """
        sql = f"""
        WITH marca AS (
          -- La categoría contra la que se arma el corpus. Sale de la
          -- tabla comparable y no de `detalle_presencia`: el detalle no la
          -- tiene, y pedirla acá sería un join de más.
          SELECT category_id FROM `{TABLA_DIMENSION}`
          WHERE {_C11} AND brand_id = @brand_id
            AND category_id = @category_id
        ), resp AS (
          SELECT r.response_id, r.platform, r.reactivo_id, r.run_index,
                 r.prompt_text, r.answer_text, r.web_search, r.registro,
                 r.captured_at
          FROM `{TABLA_RESPUESTAS}` r, marca
          WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
            AND r.reactivo_id IN UNNEST(@reactivos)
            AND r.category_id = marca.category_id
            AND r.platform = @plataforma
        ), fuentes AS (
          -- Las fuentes citadas salen de la VISTA, no de `resp.sources`.
          --
          -- **`sources[].domain` no se lee nunca más.** En las filas de
          -- Alpha quedó con el host del redirector, así que reexponerlo
          -- sería plantar el mismo defecto en la puerta nueva. La vista no
          -- lo publica a propósito, y acá tampoco se pide.
          --
          -- **Tampoco se proyecta `url_original`.** Es el redirector, y el
          -- panel no tiene por qué mostrarlo ni siquiera en un `title`: el
          -- rastro de auditoría vive en la vista, que es donde se puede
          -- consultar sin publicarlo en una pantalla.
          --
          -- Acotada por el MISMO predicado que `resp` —corrida, nivel,
          -- categoría, superficie y reactivos— para no traer fuentes de
          -- otra celda. `run_id` es obligatorio porque conviven nueve
          -- corridas; **no poda particiones** (la partición es por
          -- `captured_at`), así que filtra por correctitud, no por costo.
          --
          -- `position` es el campo que la vista publica para ordenar
          -- dentro de la respuesta, «tal como vino».
          SELECT f.response_id,
                 ARRAY_AGG(STRUCT(
                   f.title AS title,
                   f.position AS position,
                   -- El destino: lo único que se puede abrir.
                   f.url_final AS url_final,
                   f.dominio_real AS dominio_real,
                   f.estado_resolucion AS estado_resolucion
                 ) ORDER BY f.position) AS fuentes
          FROM `{TABLA_FUENTES}` f, marca
          WHERE f.run_id = @run_id
            AND f.level = 'category'
            AND f.category_id = marca.category_id
            AND f.platform = @plataforma
            AND f.reactivo_id IN UNNEST(@reactivos)
          GROUP BY f.response_id
        ), men AS (
          -- Agregado ACA y no como subconsulta correlacionada: BigQuery no
          -- admite correlacionar contra otra tabla y responde con un 400.
          SELECT response_id,
                 ARRAY_AGG(STRUCT(mencion, pos_char, orden, veces, confianza)
                           ORDER BY pos_char) AS menciones
          FROM `{TABLA_MENCIONES}`
          WHERE run_id = @run_id AND matcher_version = @matcher_version
            AND brand_id = @brand_id
          GROUP BY response_id
        )
        SELECT resp.response_id, resp.reactivo_id, resp.run_index,
               resp.prompt_text, resp.answer_text, resp.web_search,
               resp.registro, resp.captured_at,
               -- `IFNULL` porque una respuesta SIN fuentes no produce filas
               -- al desarmar el array y desaparecería del `fuentes` CTE.
               IFNULL(f.fuentes, []) AS fuentes,
               IFNULL(men.menciones, []) AS menciones
        FROM resp
        LEFT JOIN fuentes f USING (response_id)
        LEFT JOIN men USING (response_id)
        ORDER BY resp.reactivo_id, resp.run_index
        """
        return self._q(
            sql,
            brand_id=brand_id,
            category_id=category_id,
            plataforma=plataforma,
            reactivos=list(REACTIVOS_VISIBILIDAD),
        )


    #: Lo que deja una respuesta fuera de las que se muestran por marca: solo
    #: las que salieron bien y se pidieron CON búsqueda web. Las variantes sin
    #: búsqueda (`web_search = false`) son de las preguntas privadas y no se
    #: exponen. Constante para que un test pueda exigir que esté en las dos
    #: consultas sin depender de que alguien se acuerde de ponerlo.
    _PREDICADO_DE_RESPUESTA_MOSTRABLE = """r.run_id = @run_id AND r.status = 'ok'
            AND r.web_search IS NOT FALSE"""

    #: El nivel y el filtro de identidad de una pregunta: las de rubro se
    #: leen por la categoría de la ficha; las de marca, por la marca.
    _PREDICADO_DE_NIVEL = """((r.level = 'category' AND r.category_id = @category_id)
             OR (r.level = 'brand' AND r.brand_id = @brand_id))"""

    def catalogo_de_respuestas(
        self, brand_id: str, category_id: str
    ) -> list[dict]:
        """Qué (pregunta, perfil, plataforma) tienen al menos una respuesta
        mostrable para esta marca, con el texto de la pregunta tal como se hizo.

        Una fila por combinación; el texto es el de `prompt_text` (en el
        nivel marca lleva el nombre de la marca; en el de rubro, el del rubro).
        """
        sql = f"""
        SELECT r.reactivo_id, IFNULL(r.registro, 'base') AS registro,
               r.platform AS plataforma, ANY_VALUE(r.prompt_text) AS prompt_text,
               COUNT(*) AS respuestas
        FROM `{TABLA_RESPUESTAS}` r
        WHERE {self._PREDICADO_DE_RESPUESTA_MOSTRABLE}
          AND {self._PREDICADO_DE_NIVEL}
          AND r.reactivo_id IN UNNEST(@reactivos)
        GROUP BY r.reactivo_id, registro, plataforma
        ORDER BY r.reactivo_id, registro, plataforma
        """
        return self._q(sql, brand_id=brand_id, category_id=category_id,
                       reactivos=list(REACTIVOS_DE_RESPUESTAS))

    def respuestas_de_marca(
        self, brand_id: str, category_id: str, plataforma: str,
        reactivo_id: str, nivel: str, registro: str,
    ) -> list[dict]:
        """Las respuestas de UNA pregunta en UNA plataforma, con su texto, en
        el orden de `run_index`.

        `nivel` ('category' | 'brand') lo decide la batería, no el llamante:
        el de rubro filtra por la categoría de la ficha; el de marca, por la
        marca. Incluye las respuestas donde la marca NO aparece (`menciones`
        vacío): es el mismo cero medido de `respuestas_de_celda`.
        """
        if nivel == "category":
            quien = "r.level = 'category' AND r.category_id = @category_id"
        elif nivel == "brand":
            quien = "r.level = 'brand' AND r.brand_id = @brand_id"
        else:
            raise ValueError(f"nivel desconocido: {nivel!r}")
        # Google AI Mode se dibuja desde el crudo (`vista_ai_mode`): trae
        # `raw_item` y sus fuentes con la URL final. Solo para esa
        # plataforma. Aunque la tabla está agrupada por `platform`, BigQuery
        # estima y factura casi toda la columna `raw_item`: por eso lleva
        # `TOPE_BYTES_CRUDO_DE_AI_MODE` y no el tope general.
        crudo = plataforma == AM.PLATAFORMA
        fuentes_cte = f"""
        , fue AS (
          SELECT f.response_id,
                 ARRAY_AGG(STRUCT(
                   f.title AS title, f.position AS position,
                   f.url_final AS url_final,
                   f.dominio_real AS dominio_real,
                   f.estado_resolucion AS estado_resolucion
                 ) ORDER BY f.position) AS fuentes
          FROM `{TABLA_FUENTES}` f
          WHERE f.run_id = @run_id AND f.platform = @plataforma
            AND f.reactivo_id = @reactivo_id
          GROUP BY f.response_id
        )""" if crudo else ""
        sql = f"""
        WITH men AS (
          SELECT response_id,
                 ARRAY_AGG(STRUCT(mencion, pos_char, orden, veces, confianza)
                           ORDER BY pos_char) AS menciones
          FROM `{TABLA_MENCIONES}`
          WHERE run_id = @run_id AND matcher_version = @matcher_version
            AND brand_id = @brand_id
          GROUP BY response_id
        ){fuentes_cte}
        SELECT r.response_id, r.reactivo_id, r.run_index, r.prompt_text,
               r.answer_text, r.web_search, IFNULL(r.registro, 'base') AS registro,
               r.captured_at, IFNULL(men.menciones, []) AS menciones
               {", r.raw_item, IFNULL(fue.fuentes, []) AS fuentes" if crudo else ""}
        FROM `{TABLA_RESPUESTAS}` r
        LEFT JOIN men USING (response_id)
        {"LEFT JOIN fue USING (response_id)" if crudo else ""}
        WHERE {self._PREDICADO_DE_RESPUESTA_MOSTRABLE}
          AND {quien}
          AND r.reactivo_id = @reactivo_id
          AND r.platform = @plataforma
          AND IFNULL(r.registro, 'base') = @registro
        ORDER BY r.run_index, r.captured_at
        """
        return self._q(sql, brand_id=brand_id, category_id=category_id,
                       plataforma=plataforma, reactivo_id=reactivo_id,
                       registro=registro,
                       tope_bytes=(TOPE_BYTES_CRUDO_DE_AI_MODE if crudo
                                   else TOPE_BYTES_POR_CONSULTA))

    def clases_de_mencion(
        self, brand_id: str, plataforma: str, reactivo_id: str,
    ) -> dict[str, str]:
        """`{response_id: valor}` de los jueces para la marca en las
        respuestas de UNA pregunta con polaridad en UNA plataforma: el valor
        con que esa respuesta entró al ranking (`clase_de_mencion`).

        El predicado es el del scoring (`dimension_alpha.consulta_polaridades`)
        más la marca y la plataforma: corrida del pin, la columna efectiva de
        la vista de consenso P6 y sin las menciones eliminadas. Una fila por
        `(response_id, brand_id)`: la vista tiene una sola ancla por par.
        Una pregunta sin polaridad levanta: no hay tabla que leer.
        """
        fuente, columna = clase_de_mencion.FUENTE[reactivo_id]
        vista = CONSENSO_DE_POLARIDAD[fuente]
        sql = f"""
        SELECT response_id, {columna} AS valor
        FROM `{vista}`
        WHERE run_id = @run_id AND brand_id = @brand_id
          AND reactivo_id = @reactivo_id AND platform = @plataforma
          AND NOT mencion_eliminada
        """
        return {f["response_id"]: f["valor"]
                for f in self._q(sql, brand_id=brand_id, plataforma=plataforma,
                                 reactivo_id=reactivo_id)}


class PanelStoreEstatico:
    """El mismo protocolo, en memoria. Para los tests y para el modo demo."""

    def __init__(
        self, datos: dict[str, Any], run_id: str | None = RUN_ID,
        categorias_listadas: tuple[str, ...] | None = None,
        lista: Any = None,
    ) -> None:
        self._d = datos
        #: Como en el almacén de BigQuery; `None` (el de los fixtures) lista
        #: y publica todas las categorías. Con `lista`, se lee en cada uso.
        self._lista = lista
        self._listadas_fijas = categorias_listadas
        # Parametrizable para que un test pueda MOVERLO y mirar qué lo
        # siguió hasta la pantalla. Buscar el valor real en el encabezado no
        # distinguiría «se derivó» de «alguien lo escribió a mano».
        self.run_id = run_id

    categorias_listadas = BigQueryPanelStore.categorias_listadas
    categorias_publicadas = BigQueryPanelStore.categorias_publicadas
    publicacion_version = BigQueryPanelStore.publicacion_version

    @property
    def huella(self) -> dict[str, str]:
        """La misma forma que la del store de BigQuery, con lo que este
        store puede declarar. No hay fórmula ni confianza: no hay consulta."""
        return {"run_id": self.run_id or ""}

    def _exigir_filas(self, filas: list[dict]) -> list[dict]:
        if not filas:
            raise SeleccionVacia(self.huella)
        return filas

    def _filas(self, *, solo_publicadas: bool = True) -> list[dict]:
        return [f for f in self._d.get("puntajes", [])
                if not solo_publicadas or self.categorias_publicadas is None
                or f["category_id"] in self.categorias_publicadas]

    def _con_sin_menciones(self, filas: list[dict], *,
                           ordenar: bool = False) -> list[dict]:
        """Como en BigQuery, pero las marcas nombradas salen del fixture:
        `datos["sin_menciones"]` es la lista de `[category_id, brand_id]` sin
        ninguna mención. Un fixture que no la declara no cambia."""
        filas = [f for f in filas if not SM.es_oculta_por_decision(
            f.get("category_id"), f.get("brand_id"))]
        if "sin_menciones" not in self._d and not any(
                SM.es_oculta_por_decision(f["category_id"], f["brand_id"])
                for f in self._d.get("puntajes", [])):
            return filas
        sin = {tuple(x) for x in self._d.get("sin_menciones", [])}
        nombradas = {(f["category_id"], f["brand_id"])
                     for f in self._filas()} - sin
        ajustes = SM.ajustes_de_dimension(self._filas(), nombradas)
        out = [SM.aplicar(f, ajustes) for f in filas]
        return SM.ordenar(out) if ordenar else out

    def ranking(self, category_id: str | None = None) -> list[dict]:
        filas = self._filas()
        if category_id:
            filas = [f for f in filas if f["category_id"] == category_id]
            return self._con_sin_menciones(
                sorted(filas, key=lambda f: (-f["puntaje"], f["nombre"])),
                ordenar=True)
        return self._con_sin_menciones(sorted(
            self._exigir_filas(filas), key=lambda f: (-f["puntaje"], f["nombre"])
        ), ordenar=True)

    def categorias(self) -> list[dict]:
        # Como en BigQuery: la procedencia es de toda la corrida, sin recortar.
        por_cat: dict[str, list[dict]] = {}
        for f in self._filas(solo_publicadas=False):
            por_cat.setdefault(f["category_id"], []).append(f)
        out = []
        for cid, fs in sorted(por_cat.items()):
            out.append(
                {
                    "category_id": cid,
                    "categoria_marcas": fs[0]["categoria_marcas"],
                    # Igual que en BigQuery: el máximo del grupo, y puede no
                    # estar. Quien consume se queda con uno solo.
                    "calculado_at": max(
                        (f["calculado_at"] for f in fs if f.get("calculado_at")),
                        default=None,
                        key=str,
                    ),
                    "marcas": len(fs),
                    "puntaje_medio": round(
                        sum(f["puntaje"] for f in fs) / len(fs), 1
                    ),
                    "puntaje_max": max(f["puntaje"] for f in fs),
                    "marcas_en_cero": sum(1 for f in fs if f["puntaje"] == 0),
                }
            )
        return self._exigir_filas(out)

    def _filas_de_marca(self, brand_id: str) -> list[dict]:
        # La misma regla que el store de BigQuery: puntaje descendente y
        # luego identificador de categoría.
        return sorted(
            (f for f in self._filas() if f["brand_id"] == brand_id),
            key=lambda f: (-f["puntaje"], f["category_id"]),
        )

    def marca(self, brand_id: str, category_id: str | None = None) -> dict | None:
        for f in self._filas_de_marca(brand_id):
            if category_id is None or f["category_id"] == category_id:
                visibles = self._con_sin_menciones([f])
                return visibles[0] if visibles else None
        return None

    def categorias_de_marca(self, brand_id: str) -> list[dict]:
        return [
            {"category_id": f["category_id"], "puntaje": f["puntaje"]}
            for f in self._filas_de_marca(brand_id)
        ]

    def _por_categoria(self, clave: str, brand_id: str, category_id: str, vacio):
        """Los datos anexos de una marca, por categoría cuando el fixture los
        trae así (`"<marca>|<categoría>"`) y, si no, por marca sola: las
        fixtures de una categoría no cambian."""
        d = self._d.get(clave, {})
        return d.get(f"{brand_id}|{category_id}", d.get(brand_id, vacio))

    def superficies(self, brand_id: str, category_id: str) -> list[dict]:
        return sorted(
            self._por_categoria("superficies", brand_id, category_id, []),
            key=lambda s: (-s["peso"], s["plataforma"]),
        )

    def apertura_por_reactivo(self, brand_id: str, category_id: str) -> list[dict]:
        return self._por_categoria("apertura", brand_id, category_id, [])

    def citas_de_marca(self, brand_id: str) -> list[dict]:
        return list(self._d.get("citas", {}).get(brand_id, []))

    def promedio_de_categoria(self, category_id: str) -> dict:
        """La misma cuenta que BigQuery, sobre las filas del fixture: suma
        sobre el número de marcas, así que una superficie ausente aporta 0;
        una con `puntaje` `None` sale del denominador de esa superficie."""
        return self._promedio(category_id, None)

    def promedio_de_marcas(self, category_id: str,
                           marcas: tuple[str, ...]) -> dict:
        return self._promedio(category_id, tuple(marcas))

    def _promedio(self, category_id: str,
                  marcas: tuple[str, ...] | None) -> dict:
        sin = {b for c, b in self._d.get("sin_menciones", [])
               if c == category_id} | SM.ocultas_por_decision_en(category_id)
        filas = [f for f in self._d.get("puntajes", [])
                 if f["category_id"] == category_id
                 and f["brand_id"] not in sin
                 and (marcas is None or f["brand_id"] in marcas)]
        if not filas:
            return {"marcas": 0, "puntaje": None, "superficies": []}
        n = len({f["brand_id"] for f in filas})
        suma: dict[str, float] = {}
        peso: dict[str, float] = {}
        huecos: dict[str, int] = {}
        for f in filas:
            for s in self.superficies(f["brand_id"], category_id):
                p = s["plataforma"]
                suma.setdefault(p, 0.0)
                if s["puntaje"] is None:
                    huecos[p] = huecos.get(p, 0) + 1
                else:
                    suma[p] += s["puntaje"]
                peso[p] = s.get("peso") or 0.0
        return {
            "marcas": n,
            "puntaje": sum(f["puntaje"] for f in filas) / n,
            "superficies": [
                {"plataforma": p,
                 "puntaje": _promedio_con_huecos(suma[p], n - huecos.get(p, 0))}
                for p in sorted(suma, key=lambda p: (-peso[p], p))],
        }

    def extraccion_de_marca(
        self, brand_id: str
    ) -> tuple[list[dict], list[dict]]:
        r, i = self._d.get("extraccion", {}).get(brand_id, ([], []))
        return list(r), list(i)

    def preguntas_de_conviene(self, brand_id: str) -> dict[str, list[str]]:
        d = self._d.get("preguntas_conviene", {}).get(brand_id, {})
        return {k: list(v) for k, v in d.items()}

    def conteo_de_recomendacion(
        self, brand_id: str, category_id: str
    ) -> dict | None:
        c = self._d.get("conteo_recomendacion", {}).get(f"{brand_id}|{category_id}")
        return dict(c) if c else None

    def conteo_de_confiabilidad(
        self, brand_id: str, category_id: str
    ) -> dict | None:
        c = self._d.get("conteo_confiabilidad", {}).get(f"{brand_id}|{category_id}")
        return dict(c) if c else None

    def respuesta_por_id(
        self, response_id: str, marca: str | None = None
    ) -> dict | None:
        fila = self._d.get("respuesta_por_id", {}).get(response_id)
        if fila is None:
            return None
        resaltar = marca or fila.get("brand_id")
        por_marca = fila.get("menciones_por_marca")
        if por_marca is not None:
            menciones = por_marca.get(resaltar, [])
        else:
            menciones = fila.get("menciones", []) if (
                marca is None or marca == fila.get("brand_id")
                or fila.get("level") == "category") else []
        return {**fila, "menciones": list(menciones)}

    def respuestas_de_celda(
        self, brand_id: str, plataforma: str, category_id: str
    ) -> list[dict]:
        d = self._d.get("respuestas", {})
        return d.get(f"{brand_id}|{plataforma}|{category_id}",
                     d.get(f"{brand_id}|{plataforma}", []))

    @staticmethod
    def _mostrable(f: dict, run_id: str | None) -> bool:
        return (f.get("status", "ok") == "ok"
                and f.get("web_search") is not False
                and f.get("run_id", run_id) == run_id)

    def catalogo_de_respuestas(
        self, brand_id: str, category_id: str
    ) -> list[dict]:
        vistas: dict[tuple, dict] = {}
        for f in self._d.get("respuestas_crudas", []):
            if not self._mostrable(f, self.run_id):
                continue
            de_la_marca = (
                (f["level"] == "category" and f.get("category_id") == category_id)
                or (f["level"] == "brand" and f.get("brand_id") == brand_id))
            if not de_la_marca:
                continue
            k = (f["reactivo_id"], f.get("registro") or "base", f["plataforma"])
            vistas.setdefault(k, {
                "reactivo_id": k[0], "registro": k[1], "plataforma": k[2],
                "prompt_text": f.get("prompt_text"), "respuestas": 0})
            vistas[k]["respuestas"] += 1
        return [vistas[k] for k in sorted(vistas)]

    def respuestas_de_marca(
        self, brand_id: str, category_id: str, plataforma: str,
        reactivo_id: str, nivel: str, registro: str,
    ) -> list[dict]:
        if nivel not in ("category", "brand"):
            raise ValueError(f"nivel desconocido: {nivel!r}")
        filas = []
        for f in self._d.get("respuestas_crudas", []):
            if not self._mostrable(f, self.run_id):
                continue
            quien = (f.get("category_id") == category_id if nivel == "category"
                     else f.get("brand_id") == brand_id)
            if (f["level"] == nivel and quien and f["plataforma"] == plataforma
                    and f["reactivo_id"] == reactivo_id
                    and (f.get("registro") or "base") == registro):
                filas.append({
                    **{k: v for k, v in f.items() if k not in (
                        "level", "category_id", "brand_id", "status", "run_id",
                        "plataforma")},
                    "registro": registro,
                    "menciones": list(f.get("menciones", []))})
        return sorted(filas, key=lambda f: f["run_index"])

    def clases_de_mencion(
        self, brand_id: str, plataforma: str, reactivo_id: str,
    ) -> dict[str, str]:
        return {
            f["response_id"]: f["valor"]
            for f in self._d.get("clases_de_mencion", [])
            if f["brand_id"] == brand_id and f["plataforma"] == plataforma
            and f["reactivo_id"] == reactivo_id
            and not f.get("mencion_eliminada")}

    def ids_de_respuestas(self) -> frozenset[str]:
        return frozenset(self._d.get("respuesta_por_id", {}))

    def crudos_de_tarjetas(self) -> list[dict]:
        return list(self._d.get("crudos_de_tarjetas", []))

    def validar_escenario(self) -> dict:
        return self._d.get("validacion", {})

    def validar_invariante_de_menciones(self) -> dict:
        return self._d.get("invariante", {})
