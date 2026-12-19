"""Entrypoint del job de la batería Alpha v3.1 — 427 marcas, 55 categorías,
13 reactivos en 3 registros ('base', 'financiero', 'laboral'; `periodistico`
se descartó el 21-09-2026 por decisión del equipo).

Es la captura vigente. El prefijo `alpha` es histórico (así se llamó la
batería cuando reemplazó a la de la primera prueba). De `segunlaia/job.py` y
`segunlaia/runner.py`, el ejecutor de esa primera prueba, usa los proveedores
por API, el cliente de BigQuery y el despacho incremental; la batería de
la primera prueba no se publica.

POR QUÉ HAY REGISTROS (docs/FUNDAMENTOS.md §9): el vocabulario del
dominio es la palanca más fuerte sobre la respuesta del modelo (+0,42 a
+0,49 de macro-F1, contra un piso de ruido del juez de 0,013), mientras que
declarar quién pregunta no aporta nada. La batería varía las palabras.

---------------------------------------------------------------------------
EL BRAZO SIN BÚSQUEDA Y EL RUTEO — leer antes de tocar nada de acá
---------------------------------------------------------------------------
`search` es parámetro de CONSTRUCTOR del provider (api_providers.py), y
`runner.run_harvest_incremental` rutea tareas a providers por la llave
`(platform, method)` y nada más. Si las tareas con `web_search=False`
viajaran en la misma lista que las demás, caerían en el provider construido
con `search=True` y **se ejecutarían CON búsqueda, sin error**: pagaríamos el
brazo de control y mediríamos el brazo normal dos veces. Falla 100%
silenciosa, del tipo que solo se descubre al analizar.

Defensa: este job parte las tareas en dos grupos por `web_search` y corre
CADA grupo con su propio set de providers (`search=True` / `search=False`).
El ruteo queda correcto por construcción, sin tocar `runner.py` ni
`providers/`. Ver `tests/test_alpha_job.py::TestRuteoDelBrazoSinBusqueda`.

Config por variables de entorno (Cloud Run Jobs no reciben body):
  RUN_ID          obligatorio
  PLATFORMS       csv, default 'chatgpt,gemini,claude'
  METHODS         csv, default 'api'
  N_RUNS          default 1
  N_RUNS_RUBRO / N_RUNS_MARCA  repeticiones de las preguntas de rubro y de
                  marca; default N_RUNS. Definen el UNIVERSO del run_id, no
                  solo lo que se despacha: un paso B (marcas) sobre un run
                  cuyo paso A se capturó con 3 repeticiones de rubro va con
                  N_RUNS_RUBRO=3 N_RUNS_MARCA=1. Si BigQuery tiene filas de
                  este run en las superficies de la ejecución que su
                  universo no reconoce, el job aborta ANTES de despachar
  API_LOCALE      default 'cl' (scraped siempre 'none' — D6). OJO: el brazo
                  de control va SIEMPRE con locale='none', en toda
                  superficie — ver `aplicar_excepciones_de_locale`
  BRAZOS          'ambos' (default) | 'con' | 'sin' — qué brazo se despacha.
                  Existe para correr un brazo cuando el otro está bloqueado
                  por cuota de la superficie (caso real: la cuota de
                  grounding de Gemini topa su brazo con búsqueda en
                  1.500/día y el de control no tiene por qué esperarla).
                  Un valor inválido aborta antes de gastar
  API_TEMPERATURE default '0'; 'omitir' no envía el parámetro (los modelos
                  vigentes lo rechazan con 400). Override por plataforma con
                  API_TEMPERATURE_<PLATAFORMA>
  ETAPA           'todo' (default) | 'prioridad' | 'resto' — captura POR
                  ETAPAS DE RUBRO, para todas las plataformas de la ejecución
                  (la cuota diaria de Gemini con búsqueda, 1.500/día, obliga a
                  priorizar). 'prioridad' pregunta solo por los rubros de
                  `CATEGORIAS_PRIORIDAD`: las preguntas de CATEGORÍA de esos
                  rubros y las de MARCA de toda marca que esté en alguno de
                  ellos (una marca multicategoría con un rubro prioritario
                  entra, aunque su categoría principal sea otra). 'resto' es
                  el complemento exacto. Las dos etapas particionan las
                  tareas: relanzables día tras día con el MISMO RUN_ID (lo ya
                  persistido se salta, no se duplica). Un valor inválido
                  aborta antes de gastar
  CATEGORIAS_PRIORIDAD  csv de category_id, o 'lanzamiento' (los 10 rubros
                  de C22 §6). Obligatoria si ETAPA no es 'todo'; un id
                  desconocido aborta antes de gastar
  ETAPA_PLATAFORMAS  opcional: csv de plataformas a las que aplica ETAPA.
                  Default: TODAS las de la ejecución (el camino documentado:
                  las 6 plataformas a la vez; copilot va en su propia
                  ejecución con METHODS=scraped y el mismo ETAPA)
  NIVEL           'todo' (default) | 'rubro' | 'marca' — captura EN DOS PASOS.
                  'rubro' despacha solo las preguntas de
                  categoría (level='category', 1.1–1.4); 'marca' solo las de
                  marca. Aplica a todas las plataformas de la ejecución y se
                  intersecta con ETAPA y BRAZOS; mismo RUN_ID en los dos
                  pasos. Un valor inválido aborta antes de gastar
  MARCAS_INCLUIDAS  opcional: brand_id a los que se limita las preguntas de
                  MARCA (las de rubro no se tocan). Lista separada por comas,
                  o `gs://bucket/ruta` (Storage, con la cuenta del job), o
                  una ruta local dentro de la imagen (contiene '/' o termina
                  en .txt); en archivo, uno por línea y '#' comenta. Un id
                  que no está en brands.alpha.yaml aborta nombrándolo;
                  puesta y vacía aborta (no significa «todas»); con
                  NIVEL=rubro aborta (no tendría efecto). Una marca incluida
                  que la ETAPA deja sin tareas se avisa en el log y en
                  `alcance.marcas_sin_tareas` del resumen. La lista la
                  produce `scripts/marcas_mencionadas_en_rubro.py`. OJO en
                  gcloud: las comas de la lista chocan con el separador de
                  --update-env-vars; use el delimitador alterno
                  (`--update-env-vars=^@^NIVEL=marca@MARCAS_INCLUIDAS=a,b`)
  SOLO_ESTIMAR    'on' imprime las tareas y el costo por tarifa de lo que
                  pediría la ejecución (con ETAPA, NIVEL, BRAZOS y
                  MARCAS_INCLUIDAS aplicados) y termina: no necesita claves
                  ni GCP_PROJECT, no abre BigQuery y no llama a ningún
                  proveedor. No descuenta lo ya capturado
  ESTIMACIÓN      no es una variable: al arrancar se loguea (y va en
                  `estimacion` del resumen) cuántas tareas y cuántos USD por
                  tarifa va a pedir ESTA ejecución, ya con todos los filtros
                  y sin lo capturado; si eso más lo ya gastado supera
                  TOPE_GASTO_USD, se avisa. El tope corta por costo real
  CUOTA DIARIA    no es una variable: si el proveedor devuelve 429 de cuota
                  diaria, esa superficie deja de despachar, las filas
                  afectadas NO se persisten (quedan para el día siguiente) y
                  el job termina con código 0 y `cuota_diaria` en el resumen
  GCP_PROJECT     obligatorio para escribir en BigQuery; sin él la corrida
                  aborta, salvo SIN_ESCRIBIR_BQ=on
  SIN_ESCRIBIR_BQ 'on' corre sin GCP_PROJECT: HACE las llamadas a los
                  proveedores y LAS PAGA, pero no escribe en BigQuery ni
                  verifica nada contra él. Para saber el costo sin gastar,
                  SOLO_ESTIMAR. El nombre anterior, DRY_RUN, aborta
  BQ_DATASET      default 'segunlaia'
  AUTO_MIGRATE_SCHEMA  'off' (default) | 'on'
  BQ_REPLACE_ERROR_ROWS 'off' (default) | 'on'
  BRANDS_PATH / CATEGORIES_PATH / REACTIVOS_PATH  default: data/*.alpha.yaml
  TROZO_OBJETIVO_USD      default 25 — costo objetivo de cada trozo de despacho
  CHECKPOINT_UMBRAL_USD   default 100 — cada cuántos USD se verifica integridad
  CONCURRENCIA            default 4 (claude 8) — llamadas en paralelo dentro
                          de un trozo
  SUPERFICIES_EN_PARALELO 'off' (default) | 'on' — corre las superficies a la
                          vez. Implementado y testeado, pero CONGELADO por el operador
                          para el primer barrido: se reactiva con evidencia
  CONCURRENCIA_<PLATAFORMA>  override por plataforma (ej. CONCURRENCIA_CLAUDE=2)
  APIFY_BUILD_<PLATAFORMA> build fijado del actor de Apify (ej. 1.2.7);
                          sin ella, el build por defecto del actor
  APIFY_ACTOR_<PLATAFORMA> actor alternativo (lista cerrada en
                          apify_provider.ACTORES_ALTERNATIVOS)
  WATCHDOG_TIMEOUT_S      default 600 — mata el proceso si no COMPLETA ninguna
                          llamada en ese lapso; <=0 lo desactiva
  TOPE_GASTO_USD          default 2500 — tope de COSTO REAL del run_id (ver
                          `tope_de_gasto_de`); 'off' lo desactiva a propósito.
                          Se fija a partir de lo que estima SOLO_ESTIMAR para
                          la selección pedida (docs/MEDICION.md, sección 6)

  Los dos últimos existen para los ENSAYOS. Una corrida de prueba sobre una
  superficie barata cuesta menos que un solo umbral, así que con los
  defaults no cruzaría NINGÚN umbral y el ensayo
  validaría solo el checkpoint final — justo la máquina que el ensayo viene
  a probar contra BigQuery real quedaría sin ejercitar. Bajándolos, el
  ensayo recorre el mismo camino que la corrida grande a escala de centavos.

NO deployado: la corrida real requiere autorización explícita.
"""
from __future__ import annotations

import copy
import itertools
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from segunlaia import config as cfg
from segunlaia.job import (
    API_PROVIDER_CLASSES,
    _parse_replace_error_rows,
    _bq_client,
)
from segunlaia.providers.apify_provider import ACTOR_BY_PLATFORM, ApifyProvider
from segunlaia.providers.serpapi_provider import SerpApiProvider
from segunlaia.alpha_concurrencia import (
    CONCURRENCIA_DEFAULT,
    MARCA_CUOTA_DIARIA,
    ProviderConcurrente,
)
from segunlaia.alpha_checkpoint import (
    UMBRAL_USD,
    AcumuladorDeGasto,
    TopeDeGastoAlcanzado,
    consultar_checkpoint,
    costo_por_llamada,
    verificar_checkpoint,
)
from segunlaia.costo_real import (
    CLAVE_COSTO_PREVIO_USD,
    costo_real_de_fila,
    costo_real_de_filas,
)
from segunlaia.runner import run_harvest_incremental

log = logging.getLogger("segunlaia.alpha_job")

# Superficies de la medición de RUTINA: las 5 por API. `google_ai_mode` va
# por SerpApi (6,0 s por llamada), no por un actor de Apify; `perplexity` es
# la más barata y rápida del set (US$0,0132 y 5,8 s).
#
# El scraping (Apify, `METHODS=scraped`) queda fuera de la rutina por tiempo:
# con `chatgpt/scraped` medido en 142 s por llamada, aportaba 311 de las 487
# horas del barrido secuencial. No se borra: `build_alpha_providers` sabe
# construir sus providers y `METHODS=scraped` los activa, porque el scraping
# sirve de control (en el Experimento Lente de Audiencia, §11.2, el efecto
# era más fuerte en la superficie real que por API) y hará falta para
# revalidar.
#
# Cómo leer los 142 s: describen a ese actor corrido de a una pregunta por
# corrida, con el arranque del actor pagado en cada pregunta. `ApifyProvider`
# parte en lotes de 25 y el envoltorio de concurrencia le entrega las tareas
# agrupadas. Con lotes, las dos mediciones de Copilot (1 pregunta: 95 s;
# 5 preguntas: 149 s) dan, por aritmética y no por medición, del orden de
# 8 a 25 s por pregunta. Antes de decidir sobre scraping por velocidad, se
# mide el actor que se va a usar con el tamaño de lote que se va a usar.

# `copilot` (sexta superficie) tampoco entra a la rutina: es
# scraped y la rutina es toda api. Se corre aparte con
# `PLATFORMS=copilot METHODS=scraped`.
DEFAULT_PLATFORMS = "chatgpt,claude,gemini,google_ai_mode,perplexity"
DEFAULT_METHODS = "api"

# Costo objetivo de cada trozo de despacho, en USD.
#
# POR QUÉ SE TROCEA (y por qué el tamaño va en DINERO y no en tareas):
# `runner.run_harvest_incremental` entrega las filas UNA VEZ por provider,
# cuando su batch entero terminó. Sin trocear, el barrido de la opción E
# hace 5 flushes en total y el de Claude son miles de llamadas en un solo
# batch sin escribir. Dos consecuencias, las dos malas:
#
#   1. Un checkpoint contra BigQuery encontraría CERO filas, no porque se
#      hayan perdido sino porque todavía no se escribieron: abortaría el
#      job por una pérdida que no existe.
#   2. Una caída a mitad de Claude tiraría toda esa superficie de llamadas
#      YA PAGADAS. En la POC el flush por plataforma alcanzaba (1.536
#      tareas); con el barrido entero, no.
#
# El tamaño va en dinero porque las superficies difieren ~24× en costo por
# llamada: un trozo de N tareas valdría US$ 0,11 en Perplexity y US$ 3,83 en
# Claude. Con objetivo en USD, cada trozo acota la pérdida a la misma cifra
# en todas, y los checkpoints caen cerca de cada múltiplo de US$ 100.
#
# 25 USD ⇒ ~83 trozos en todo el barrido (y por lo tanto ~83 MERGE, no
# 36.783): pérdida máxima acotada a US$ 25 y checkpoints con error de
# granularidad de un trozo.
OBJETIVO_USD_POR_TROZO = 25.0

#: Segundos sin que COMPLETE ninguna llamada antes de matar el proceso.
#: Mismo default que el watchdog original; con concurrencia el criterio
#: cambió de "una unidad procesada" a "alguna tarea completada".
WATCHDOG_DEFAULT_S = 600.0

#: Lo mismo, pero cuando hay un provider que AGRUPA (hoy solo Apify).
#:
#: POR QUÉ HACE FALTA OTRO NÚMERO. El latido lo emite cada tarea que
#: completa, y con agrupamiento las tareas completan de a lote: el hueco
#: entre latidos deja de ser la duración de una pregunta y pasa a ser la de
#: un lote entero. Contra Apify se midió una mediana de 95 s por corrida de
#: una pregunta (min 50 · max 423, 2026-09-21); un lote de 25 se estima en
#: 250-450 s. Con 600 s el watchdog habría matado corridas SANAS —
#: exactamente el modo de falla que vino a evitar.
#:
#: 1800 s es ~4x el lote plausible y sigue muy por debajo del cuelgue real
#: que originó el watchdog (68 minutos, 2026-09-12). No se sube hasta el
#: `run_timeout` del actor (3.600 s por defecto) a propósito: eso lo dejaría
#: sin poder de detección justo en la superficie más lenta.
WATCHDOG_AGRUPADO_S = 1800.0


def watchdog_timeout_de(methods: list[str], env=os.environ) -> float:
    """Segundos de silencio tolerados antes de matar el proceso.

    `WATCHDOG_TIMEOUT_S` gana siempre (incluido el 0 que lo desactiva). Sin
    ella, el default depende de si hay un provider que agrupa en juego.

    Se decide por MÉTODO y no inspeccionando los providers porque el
    watchdog se levanta antes de construirlos. Hoy la equivalencia es
    exacta —el único que agrupa es el de Apify, y Apify es todo lo
    `scraped`— y `TestWatchdogConProvidersQueAgrupan` la deja fijada para
    que deje de serlo con ruido y no en silencio.
    """
    crudo = (env.get("WATCHDOG_TIMEOUT_S") or "").strip()
    if crudo:
        return float(crudo)
    return WATCHDOG_AGRUPADO_S if "scraped" in methods else WATCHDOG_DEFAULT_S


#: Tope de gasto de la captura v2: US$ 2.500 de costo real.
TOPE_GASTO_DEFAULT_USD = 2500.0


def tope_de_gasto_de(env=os.environ) -> float | None:
    """`TOPE_GASTO_USD` en USD; None solo con 'off' explícito. Un valor
    inválido o <= 0 aborta antes de gastar: un tope mal escrito que se leyera
    como «sin tope» es justo la falla que el tope existe para evitar."""
    crudo = (env.get("TOPE_GASTO_USD") or "").strip().lower()
    if not crudo:
        return TOPE_GASTO_DEFAULT_USD
    if crudo == "off":
        return None
    try:
        valor = float(crudo)
    except ValueError:
        valor = -1.0
    if valor <= 0:
        raise SystemExit(f"TOPE_GASTO_USD={crudo!r} no es válido: un monto en USD > 0, "
                         f"o 'off' para correr sin tope.")
    return valor


#: Lo que ya costó un run_id según BigQuery: las filas con su `raw_item`.
SQL_GASTO_PREVIO = """
SELECT platform, method, status, captured_at, raw_item
FROM `{target}`
WHERE run_id = @run_id
"""


def gasto_previo_real(client, project: str, dataset: str, run_id: str) -> tuple[float, dict]:
    """Costo real de lo que el run_id YA tiene en BigQuery (relanzamientos).

    Sin esto, cada relanzamiento arrancaría el acumulador en cero y el tope
    dejaría de ser el tope de la corrida para ser el tope de cada ejecución.
    Lee `raw_item` de todas las filas del run_id (una consulta, al arrancar).
    """
    from google.cloud import bigquery  # lazy: los tests usan un doble

    config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id)])
    filas = (dict(f) for f in client.query(
        SQL_GASTO_PREVIO.format(target=f"{project}.{dataset}.raw_responses"),
        job_config=config).result())
    return costo_real_de_filas(list(filas))


#: Las filas 'error' del run_id, que un relanzamiento con
#: BQ_REPLACE_ERROR_ROWS=on va a reemplazar.
SQL_FILAS_EN_ERROR = """
SELECT response_id, platform, method, status, captured_at, raw_item
FROM `{target}`
WHERE run_id = @run_id AND status = 'error'
"""


def costo_previo_de_errores(client, project: str, dataset: str,
                            run_id: str) -> dict[str, float]:
    """Costo real de cada fila 'error' del run_id, por `response_id` (solo
    las que costaron algo).

    Con BQ_REPLACE_ERROR_ROWS=on el MERGE reemplaza la fila 'error' entera,
    `raw_item` incluido. Una fila 'error' puede llevar costo pagado (runs de
    Apify que fallaron); este mapa permite que la fila que la reemplaza lo
    arrastre (`arrastrar_costo_previo`) y que siga contando en
    `gasto_previo_real` de los relanzamientos siguientes.
    """
    from google.cloud import bigquery  # lazy: los tests usan un doble

    config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id)])
    filas = (dict(f) for f in client.query(
        SQL_FILAS_EN_ERROR.format(target=f"{project}.{dataset}.raw_responses"),
        job_config=config).result())
    costos = {f["response_id"]: costo_real_de_fila(f)[0] for f in filas}
    return {rid: usd for rid, usd in costos.items() if usd > 0}


def arrastrar_costo_previo(filas: list[dict], previos: dict[str, float]) -> float:
    """Anota en el `raw_item` de cada fila nueva el costo de la fila 'error'
    que va a reemplazar (`CLAVE_COSTO_PREVIO_USD`), y lo saca de `previos`
    para no arrastrarlo dos veces. Devuelve el total arrastrado: ese monto
    ya está en el gasto previo del run_id y no se vuelve a sumar."""
    total = 0.0
    for fila in filas:
        usd = previos.pop(fila["response_id"], 0.0)
        if usd <= 0:
            continue
        try:
            crudo = json.loads(fila["raw_item"]) if fila.get("raw_item") else {}
        except ValueError:
            crudo = None
        if not isinstance(crudo, dict):
            log.warning("fila %s: raw_item no es un objeto JSON; el costo previo "
                        "de US$ %.4f no se puede arrastrar", fila["response_id"], usd)
            continue
        crudo[CLAVE_COSTO_PREVIO_USD] = round(usd, 6)
        fila["raw_item"] = json.dumps(crudo, ensure_ascii=False)
        total += usd
    return total


def load_retiradas(env=os.environ) -> tuple[str, ...]:
    """Ids de `categorias_retiradas:` del mismo YAML de categorías. Sus filas
    de rubro ya capturadas se reconocen al arrancar y en los checkpoints; no
    se despacha nada nuevo para ellas (no están en el universo)."""
    ruta = Path(env.get("CATEGORIES_PATH", cfg.DATA_DIR / "categories.alpha.yaml"))
    return tuple(r.category_id for r in cfg.load_categorias_retiradas(ruta))


def load_alpha_data(env=os.environ):
    data_dir = cfg.DATA_DIR
    brands = cfg.load_alpha_brands(
        Path(env.get("BRANDS_PATH", data_dir / "brands.alpha.yaml")))
    categories = cfg.load_alpha_categories(
        Path(env.get("CATEGORIES_PATH", data_dir / "categories.alpha.yaml")))
    reactivos = cfg.load_reactivos(
        Path(env.get("REACTIVOS_PATH", data_dir / "reactivos.alpha.yaml")))
    return brands, categories, reactivos


#: Plataformas con provider para el método 'api'. `google_ai_mode` va por
#: SerpApi y por eso no está en `API_PROVIDER_CLASSES`.
PLATAFORMAS_API = frozenset({*API_PROVIDER_CLASSES, "google_ai_mode"})


def validar_superficies(platforms: list[str], methods: list[str]) -> None:
    """Falla ANTES de expandir si alguna superficie pedida no tiene con qué
    correr.

    Existe porque la alternativa es peor de lo que parece: sin esto, las
    tareas de esa superficie se generan igual, el runner las registra como
    "sin provider configurado" con `status='error'`, y **el checkpoint las
    cuenta como persistidas** —su trabajo es verificar que se preguntó todo,
    no que todo respondiera—. El barrido terminaría en rojo recién al final,
    con las demás superficies ya pagadas.

    El caso concreto que lo motivó: `google_ai_mode` no está en
    `API_PROVIDER_CLASSES` (su provider es SerpApi), así que pedirla saltaba
    la superficie entera —7.869 tareas— sin decir nada.
    """
    faltantes = []
    for method in methods:
        for platform in platforms:
            if method == "api" and platform not in PLATAFORMAS_API:
                faltantes.append(f"{platform}/api")
            elif method == "scraped" and platform not in ACTOR_BY_PLATFORM:
                faltantes.append(f"{platform}/scraped")
    if faltantes:
        raise SystemExit(
            f"Superficies sin provider: {faltantes}. Con provider hay "
            f"api={sorted(PLATAFORMAS_API)}, scraped={sorted(ACTOR_BY_PLATFORM)}. "
            f"(claude no tiene actor de Apify — D5: para mezclar métodos, "
            f"corre un job por método.)")


#: Concurrencia por plataforma cuando no hay env var (decisión del equipo):
#: Claude en 8 y el resto en 4. Lo justifica el dato, no la intuición —
#: como las superficies corren en paralelo, el total lo manda la más lenta,
#: y Claude son 104 de las 175 horas secuenciales. Subir Claude de 4 a 8
#: ahorra 13 h; subir las otras tres, 9 h. Si vamos a arriesgar un límite de
#: tasa, que sea donde compra algo — y si Claude devuelve 429 sostenido, el
#: reintento con espera creciente lo absorbe y se baja con evidencia.
CONCURRENCIA_POR_PLATAFORMA = {"claude": 8}


def concurrencia_de(platform: str, env=os.environ) -> int:
    """Llamadas en paralelo para una plataforma.

    `CONCURRENCIA_<PLATAFORMA>` gana sobre `CONCURRENCIA`, que gana sobre el
    default por plataforma, que gana sobre el default global. Por plataforma
    y no global porque los límites de tasa no son los mismos en Anthropic,
    OpenAI, Gemini, SerpApi y Perplexity — y Claude, que es el cuello, es
    también el más caro de reventar contra un 429.
    """
    especifica = (env.get(f"CONCURRENCIA_{platform.upper()}") or "").strip()
    general = (env.get("CONCURRENCIA") or "").strip()
    por_defecto = CONCURRENCIA_POR_PLATAFORMA.get(platform, CONCURRENCIA_DEFAULT)
    valor = int(especifica or general or por_defecto)
    if valor < 1:
        raise ValueError(
            f"CONCURRENCIA para {platform} inválida: {valor} (mínimo 1)")
    return valor


#: Modelos de la captura v2, por omisión de
#: `build_alpha_providers`. `<PLATAFORMA>_MODEL` (OPENAI_MODEL, ...) sigue
#: ganando. No se tocan los `DEFAULT_MODELS` de `api_providers.py`: son los de
#: la batería POC (`job.py`, D16) y los fija `tests/test_job.py`.
#:   chatgpt     gpt-6.2-sol (versión fija; no `chat-latest`, alias que se mueve)
#:   claude      claude-sonnet-5-5
#:   gemini      gemini-3.8-flash
#:   perplexity  perplexity/sonar por la Agent API (la guardia del provider
#:               falla la fila si responde otro modelo)
#: Los cuatro primeros rechazan `temperature` o no la necesitan: la v2 corre
#: con `API_TEMPERATURE=omitir` (gpt-6.2-sol y todo Claude dan 400 con 0).
MODELOS_CAPTURA_V2 = {
    "chatgpt": "gpt-6.2-sol",
    "claude": "claude-sonnet-5-5",
    "gemini": "gemini-3.8-flash",
    "perplexity": "perplexity/sonar",
}


#: Valor de `API_TEMPERATURE` / `API_TEMPERATURE_<PLATAFORMA>` que pide NO
#: enviar el parámetro. Existe porque los modelos vigentes lo rechazan con
#: HTTP 400 (gpt-6.2-sol, chat-latest, y todo Anthropic con la API
#: 2026-10-21; medido el 2026-11-18). Se pide explícito: el default sigue
#: siendo '0' y, contra un modelo que lo rechaza, falla con el 400.
TEMPERATURA_OMITIDA = "omitir"


def temperatura_de(platform: str, env=os.environ) -> float | None:
    """Temperatura para una plataforma: `API_TEMPERATURE_<PLATAFORMA>` gana
    sobre `API_TEMPERATURE` (default '0'). `omitir` devuelve None, que el
    provider traduce a no enviar el parámetro."""
    crudo = (env.get(f"API_TEMPERATURE_{platform.upper()}")
             or env.get("API_TEMPERATURE") or "0").strip().lower()
    if crudo == TEMPERATURA_OMITIDA:
        return None
    return float(crudo)


def build_alpha_providers(platforms: list[str], methods: list[str], *,
                          search: bool, env=os.environ, on_task_done=None) -> list:
    """Providers para UN brazo de búsqueda, ya envueltos para correr en
    paralelo dentro de cada trozo.

    Una plataforma que no soporta `search=False` (perplexity: Sonar no tiene
    modo memoria; y todo lo scraped: los actores no exponen interruptor)
    simplemente NO aparece en el brazo sin búsqueda — no es error de config,
    porque `expand_alpha_tasks` tampoco le generó tareas de ese brazo. Es la
    misma regla mirada desde los dos lados, y el test
    `TestRuteoDelBrazoSinBusqueda` exige que coincidan.
    """
    crudos: list = []
    if "api" in methods:
        for platform in platforms:
            # Una plataforma que no participa de ESTE brazo se salta en
            # silencio, y está bien: `expand_alpha_tasks` tampoco le generó
            # tareas. Distinto es una plataforma SIN PROVIDER, más abajo.
            if not search and not cfg.surface_allows_no_search(platform, "api"):
                continue
            if platform == "google_ai_mode":
                # SerpApi, no Apify (ver docstring de serpapi_provider.py):
                # expone gl/hl/location, por eso declara method='api' y no
                # choca con D6. Constructor propio: no toma model,
                # temperature, seed ni search.
                api_key = (env.get("SERPAPI_API_KEY") or "").strip()
                if not api_key:
                    raise SystemExit("Falta SERPAPI_API_KEY para google_ai_mode/api")
                crudos.append(SerpApiProvider(api_key=api_key))
                continue
            if platform not in API_PROVIDER_CLASSES:
                # Falla en vez de saltar la superficie: un `continue` aquí
                # dejaría fuera una superficie ENTERA sin decir nada (como
                # `google_ai_mode`, que no está en API_PROVIDER_CLASSES
                # porque su provider es SerpApi). El runner registraría sus
                # tareas como "sin provider configurado" (status='error') y
                # el checkpoint las contaría como persistidas, porque su
                # trabajo es verificar que se preguntó todo, no que todo
                # respondiera. El barrido terminaría en rojo recién al
                # final, con las otras superficies ya pagadas.
                raise SystemExit(
                    f"No hay provider para {platform}/api. Plataformas con "
                    f"provider api: {sorted([*API_PROVIDER_CLASSES, 'google_ai_mode'])}")
            provider_cls, key_var, model_var = API_PROVIDER_CLASSES[platform]
            api_key = (env.get(key_var) or "").strip()
            if not api_key:
                raise SystemExit(f"Falta {key_var} para {platform}/api")
            model = ((env.get(model_var) or "").strip()
                     or MODELOS_CAPTURA_V2.get(platform))
            crudos.append(provider_cls(api_key, model=model,
                                       temperature=temperatura_de(platform, env),
                                       seed=None,
                                       search=search))
    if "scraped" in methods:
        # Apify fuera del default de rutina, pero invocable con
        # METHODS=scraped para revalidar (ver DEFAULT_PLATFORMS).
        token = (env.get("APIFY_TOKEN") or "").strip()
        if not token:
            raise SystemExit("Falta APIFY_TOKEN para el método scraped")
        for platform in platforms:
            if platform not in ACTOR_BY_PLATFORM:
                continue      # claude no tiene actor (D5)
            if not search:
                continue      # ningún actor permite apagar la búsqueda
            # APIFY_BUILD_<PLATAFORMA> fija el build del actor (p. ej.
            # APIFY_BUILD_COPILOT=1.2.7). Sin ella corre el build por
            # defecto, que el autor del actor mueve sin aviso.
            build = (env.get(f"APIFY_BUILD_{platform.upper()}") or "").strip() or None
            # APIFY_ACTOR_<PLATAFORMA> elige un actor alternativo de la lista
            # cerrada `ACTORES_ALTERNATIVOS` (p. ej. Copilot, cuyo actor
            # oficial está caído desde 2026-11).
            actor = (env.get(f"APIFY_ACTOR_{platform.upper()}") or "").strip() or None
            extra = {"actor": actor} if actor else {}
            crudos.append(ApifyProvider(platform, token, build=build, **extra))

    return [ProviderConcurrente(p, concurrencia=concurrencia_de(p.platform, env),
                                on_task_done=on_task_done)
            for p in crudos]


def tareas_por_superficie(tasks: list) -> dict[tuple[str, str], list]:
    """Agrupa por `(platform, method)` preservando el orden de expansión."""
    por: dict[tuple[str, str], list] = {}
    for t in tasks:
        por.setdefault((t.platform, t.method), []).append(t)
    return por


def trozos_por_costo(tasks: list, objetivo_usd: float = OBJETIVO_USD_POR_TROZO) -> list[list]:
    """Parte las tareas de UNA superficie en trozos de ~`objetivo_usd`,
    cortando siempre en **sujetos enteros** (una marca, o una categoría).

    El corte por sujeto entero no es cosmético: es lo que hace EXACTO el
    chequeo de "registros completos". Si un trozo pudiera partir una marca
    por la mitad, a mitad del barrido esa marca tendría 2 de sus 3 registros
    legítimamente, y el checkpoint no podría distinguir eso de una fila
    perdida sin arrastrar la lista de lo despachado. Con marcas enteras,
    toda marca persistida está completa y la comparación es una igualdad.
    """
    if not tasks:
        return []
    precio = costo_por_llamada(tasks[0].platform, tasks[0].method)
    por_sujeto: dict[str, list] = {}
    for t in tasks:
        clave = f"brand:{t.brand_id}" if t.level == "brand" else f"cat:{t.category_id}"
        por_sujeto.setdefault(clave, []).append(t)

    trozos: list[list] = []
    actual: list = []
    costo = 0.0
    for tareas_del_sujeto in por_sujeto.values():
        actual.extend(tareas_del_sujeto)
        costo += precio * len(tareas_del_sujeto)
        if costo >= objetivo_usd:
            trozos.append(actual)
            actual, costo = [], 0.0
    if actual:
        trozos.append(actual)
    return trozos


def split_by_search_arm(tasks: list) -> tuple[list, list]:
    """(tareas con búsqueda, tareas sin búsqueda). `web_search=None` cuenta
    como brazo con búsqueda: es el default de la batería."""
    con = [t for t in tasks if t.web_search is not False]
    sin = [t for t in tasks if t.web_search is False]
    return con, sin


# --- Etapas por rubro -----------------------------------------------------

#: Las categorías de los 10 rubros del lanzamiento,
#: con los rubros `alimentos`, `carnes-avicola` y
#: `lacteos`. Hoy el panel publica Isapres en lugar de Alimentos, y eso no
#: cambia qué se captura primero. El job no importa el panel (trae FastAPI
#: al job); un test las compara.
CATEGORIAS_LANZAMIENTO = (
    "afp", "alimentos", "banca", "carnes-avicola", "clinicas", "farmacias",
    "lacteos", "mineria", "seguros", "supermercados", "telecomunicaciones",
    "tiendas-departamento")

ETAPAS_VALIDAS = ("todo", "prioridad", "resto")


def validar_etapa(valor: str | None) -> str:
    """Normaliza `ETAPA` y falla ANTES de gastar si no es válida (un
    `ETAPA=prioritaria` leído como 'todo' pagaría el barrido entero)."""
    etapa = (valor or "todo").strip().lower() or "todo"
    if etapa not in ETAPAS_VALIDAS:
        raise SystemExit(
            f"ETAPA={valor!r} no es válida: use una de {list(ETAPAS_VALIDAS)}.")
    return etapa


def categorias_de_prioridad(valor: str | None, categories: list) -> frozenset:
    """Resuelve `CATEGORIAS_PRIORIDAD` a category_id REALES de la batería.

    Un id desconocido aborta (un rubro mal escrito dejaría la etapa 1 sin
    ese rubro, sin ningún error).
    """
    if not valor or not valor.strip():
        raise SystemExit(
            "ETAPA distinta de 'todo' exige CATEGORIAS_PRIORIDAD (csv de "
            "category_id, o 'lanzamiento').")
    pedidas = (list(CATEGORIAS_LANZAMIENTO)
               if valor.strip().lower() == "lanzamiento"
               else [c.strip() for c in valor.split(",") if c.strip()])
    existentes = {c.category_id for c in categories}

    faltan = [cid for cid in pedidas if cid not in existentes]
    if faltan:
        raise SystemExit(
            f"CATEGORIAS_PRIORIDAD: {faltan[0]!r} no existe en "
            f"categories.alpha.yaml.")
    return frozenset(pedidas)


@dataclass(frozen=True)
class Etapa:
    """Qué parte de los rubros despacha ESTA ejecución.

    `admite(tarea)` es la partición: cada tarea cae en exactamente una de
    'prioridad' y 'resto'. `plataformas=None` = todas las de la ejecución.
    """
    nombre: str
    categorias: frozenset
    categorias_de_marca: dict  # brand_id -> set(category_id), TODAS las suyas
    plataformas: frozenset | None = None

    @property
    def activa(self) -> bool:
        return self.nombre != "todo"

    def en_prioridad(self, tarea) -> bool:
        if tarea.level == "category":
            return tarea.category_id in self.categorias
        return bool(self.categorias_de_marca.get(tarea.brand_id, set())
                    & self.categorias)

    def aplica_a(self, tarea) -> bool:
        return self.activa and (
            self.plataformas is None or tarea.platform in self.plataformas)

    def admite(self, tarea) -> bool:
        if not self.aplica_a(tarea):
            return True
        return self.en_prioridad(tarea) == (self.nombre == "prioridad")


def etapa_de(env, platforms: list[str], brands: list, categories: list) -> Etapa:
    nombre = validar_etapa(env.get("ETAPA"))
    marcas = {b.brand_id: set(b.category_ids) for b in brands}
    if nombre == "todo":
        return Etapa("todo", frozenset(), marcas)
    cats = categorias_de_prioridad(env.get("CATEGORIAS_PRIORIDAD"), categories)
    pedidas = [p.strip() for p in (env.get("ETAPA_PLATAFORMAS") or "").split(",")
               if p.strip()]
    ajenas = sorted(set(pedidas) - set(platforms))
    if ajenas:
        raise SystemExit(
            f"ETAPA_PLATAFORMAS nombra plataformas que no están en "
            f"PLATFORMS: {ajenas}.")
    return Etapa(nombre, cats, marcas, frozenset(pedidas) or None)


# --- Captura en dos pasos: NIVEL y MARCAS_INCLUIDAS ----------------------
#
# Paso A = solo preguntas de rubro; paso B = solo preguntas
# de marca, y solo para las marcas con ≥1 mención en la 1.1 del paso A. Un
# REACTIVOS_PATH reducido no sirve para esto: el cargador exige que cada
# dimensión tenga reactivos, y además cambiaría lo que se DECLARA del run.
# Estos filtros, como ETAPA y BRAZOS, solo tocan lo que se DESPACHA.

NIVELES_VALIDOS = ("todo", "rubro", "marca")
_LEVEL_DE_NIVEL = {"rubro": "category", "marca": "brand"}


def validar_nivel(valor: str | None) -> str:
    """Normaliza `NIVEL` y falla ANTES de gastar si no es válido (un
    `NIVEL=categoria` leído como 'todo' pagaría las preguntas de marca)."""
    nivel = (valor or "").strip().lower() or "todo"
    if nivel not in NIVELES_VALIDOS:
        raise SystemExit(
            f"NIVEL={valor!r} no es válido: use una de {list(NIVELES_VALIDOS)} "
            f"('rubro' = solo preguntas de categoría, 'marca' = solo de marca).")
    return nivel


def _leer_gcs(uri: str) -> str:
    """Texto de un objeto `gs://bucket/ruta` (cliente de Storage, ADC de la
    cuenta del job: necesita `storage.objectViewer` sobre el bucket)."""
    from google.cloud import storage  # lazy: los tests usan un doble

    bucket, _, ruta = uri[len("gs://"):].partition("/")
    if not bucket or not ruta:
        raise SystemExit(f"MARCAS_INCLUIDAS={uri!r}: se espera gs://bucket/ruta.")
    return storage.Client().bucket(bucket).blob(ruta).download_as_text()


def marcas_incluidas_de(env, brands: list) -> frozenset | None:
    """Resuelve `MARCAS_INCLUIDAS` a brand_id del universo, o None si la
    variable no está.

    Tres formas: `gs://bucket/ruta` (se lee con Storage), una ruta local
    (contiene '/' o termina en .txt: tiene que existir dentro de la imagen),
    o la lista literal separada por comas. En archivo, un id por línea (o
    por comas); las líneas que parten con '#' son comentarios.

    Presente pero vacía ABORTA: una lista vacía leída como «sin filtro»
    pagaría las preguntas de marca de todo el universo.
    """
    if "MARCAS_INCLUIDAS" not in env:
        return None
    crudo = (env.get("MARCAS_INCLUIDAS") or "").strip()
    if crudo.startswith("gs://"):
        texto, origen = _leer_gcs(crudo), crudo
    elif "/" in crudo or crudo.endswith(".txt"):
        ruta = Path(crudo)
        if not ruta.is_file():
            raise SystemExit(f"MARCAS_INCLUIDAS: el archivo {crudo!r} no existe "
                             f"(en la imagen, o use gs:// o la lista literal).")
        texto, origen = ruta.read_text(encoding="utf-8"), crudo
    else:
        texto, origen = crudo, "lista literal"
    ids = [x.strip()
           for linea in texto.splitlines() if not linea.strip().startswith("#")
           for x in linea.split(",") if x.strip()]
    if not ids:
        raise SystemExit(
            f"MARCAS_INCLUIDAS está puesta pero vacía ({origen}). Una lista "
            f"vacía no significa «todas»: quite la variable para no filtrar.")
    desconocidas = sorted(set(ids) - {b.brand_id for b in brands})
    if desconocidas:
        raise SystemExit(
            f"MARCAS_INCLUIDAS ({origen}): {len(desconocidas)} brand_id que no "
            f"existen en brands.alpha.yaml: {desconocidas[:20]}")
    return frozenset(ids)


@dataclass(frozen=True)
class Alcance:
    """Qué NIVEL de preguntas y qué marcas despacha ESTA ejecución. Se
    compone con `Etapa` y `BRAZOS` por intersección; aplica a todas las
    plataformas de la ejecución."""
    nivel: str = "todo"
    marcas: frozenset | None = None

    @property
    def activo(self) -> bool:
        return self.nivel != "todo" or self.marcas is not None

    def admite(self, tarea) -> bool:
        level = _LEVEL_DE_NIVEL.get(self.nivel)
        if level is not None and tarea.level != level:
            return False
        if self.marcas is not None and tarea.level == "brand":
            return tarea.brand_id in self.marcas
        return True


def alcance_de(env, brands: list) -> Alcance:
    nivel = validar_nivel(env.get("NIVEL"))
    marcas = marcas_incluidas_de(env, brands)
    if marcas is not None and nivel == "rubro":
        raise SystemExit(
            "MARCAS_INCLUIDAS no tiene efecto con NIVEL=rubro (solo filtra "
            "preguntas de marca): quite una de las dos.")
    return Alcance(nivel, marcas)


def estimacion_de(tareas: list, superficies: list[tuple[str, str]]) -> dict:
    """Tareas y costo estimado por tarifa, por superficie, de lo que de
    verdad se va a pedir (ya filtrado y sin lo capturado). Toda superficie
    de la ejecución aparece, también con 0: un cero es un dato."""
    por = tareas_por_superficie(tareas)
    out: dict[str, dict] = {}
    for plataforma, metodo in sorted(set(superficies) | set(por)):
        n = len(por.get((plataforma, metodo), []))
        out[f"{plataforma}/{metodo}"] = {
            "tareas": n,
            "costo_usd": costo_por_llamada(plataforma, metodo) * n if n else 0.0}
    return out


def es_fila_de_cuota(fila: dict) -> bool:
    return (fila["status"] == "error"
            and (fila.get("error_message") or "").startswith(MARCA_CUOTA_DIARIA))


def separar_filas_por_cuota(filas: list[dict], summary: dict):
    """Quita de un trozo lo que la cuota diaria dejó sin hacer.

    Devuelve `(filas a persistir, filas retenidas, summary ajustado)`.

    Se retiene el SUJETO ENTERO (marca o categoría) de toda fila marcada,
    no solo la marcada: el chequeo de registros del checkpoint se apoya en
    que toda marca persistida está completa, y una marca cortada a la mitad
    por la cuota rompería esa igualdad. Cuesta a lo más unas pocas marcas
    (las que estaban en vuelo) que se vuelven a pedir mañana.

    Las filas retenidas NO se escriben: una fila `status='error'` en BigQuery
    no se reintenta sin `BQ_REPLACE_ERROR_ROWS` y dejaría la tarea muerta.
    """
    def sujeto(f):
        return (("brand", f["brand_id"]) if f["level"] == "brand"
                else ("cat", f["category_id"]))

    afectados = {sujeto(f) for f in filas if es_fila_de_cuota(f)}
    if not afectados:
        return filas, [], summary
    retenidas = [f for f in filas if sujeto(f) in afectados]
    quedan = [f for f in filas if sujeto(f) not in afectados]
    out = copy.deepcopy(summary)
    for f in retenidas:
        out["total"] -= 1
        out[f["status"]] -= 1
        e = out["by_platform"][f"{f['platform']}/{f['method']}"]
        e["total"] -= 1
        e[f["status"]] -= 1
    for clave, e in list(out["by_platform"].items()):
        if e["total"] == 0:
            del out["by_platform"][clave]
            if clave in out["platforms_down"]:
                out["platforms_down"].remove(clave)
            continue
        e["down"] = e["ok"] == 0 and e["empty"] == 0
        if not e["down"] and clave in out["platforms_down"]:
            out["platforms_down"].remove(clave)
    return quedan, retenidas, out


def declarar_etapa(tasks: list, etapa: Etapa, declaracion: dict) -> None:
    """Agrega a la declaración, por superficie, cuántas tareas son de ESTA
    etapa y cuántas del run. Antes de gastar, comprueba que la
    expansión da lo que `declare_expectations` declaró (conteo independiente
    de la expansión); 'prioridad' y 'resto' son complementos por
    construcción, así que juntas suman ese total declarado."""
    if not etapa.activa:
        return
    for clave, d in declaracion.items():
        plataforma, metodo = clave.split("/")
        propias = [t for t in tasks
                   if (t.platform, t.method) == (plataforma, metodo)]
        if not propias or not etapa.aplica_a(propias[0]):
            d["etapa"] = {"nombre": "todo (ETAPA no aplica a esta plataforma)",
                          "tareas_de_la_etapa": len(propias),
                          "tareas_del_run": len(propias)}
            continue
        prioridad = sum(1 for t in propias if etapa.en_prioridad(t))
        resto = len(propias) - prioridad
        if len(propias) != d["total"]:
            raise cfg.AlphaCountMismatch(
                f"{clave}: la expansión da {len(propias)} tareas y la "
                f"declaración {d['total']}")
        d["etapa"] = {
            "nombre": etapa.nombre,
            "tareas_de_la_etapa": prioridad if etapa.nombre == "prioridad" else resto,
            "tareas_prioridad": prioridad, "tareas_resto": resto,
            "tareas_del_run": len(propias)}


#: Valores aceptados por la variable de entorno `BRAZOS`.
BRAZOS_VALIDOS = ("con", "sin", "ambos")


def validar_brazos(valor: str | None) -> str:
    """Normaliza `BRAZOS` y falla ANTES de gastar si no es válido.

    Mismo criterio que `validar_superficies`: un valor mal escrito tiene que
    costar un mensaje, no una corrida. Sin esto, un `BRAZOS=todos` se leería
    como "ni con ni sin" y el job terminaría en verde habiendo cosechado
    cero —o, peor, un typo como `BRAZOS=sim` correría el brazo caro cuando
    se pidió el barato—.
    """
    # Se normaliza ANTES de decidir el default: una variable seteada a ""
    # —o a espacios, que es lo que deja un YAML de Cloud Run mal recortado—
    # cuenta como no seteada, igual que en el resto del job.
    normalizado = (valor or "").strip().lower() or "ambos"
    if normalizado not in BRAZOS_VALIDOS:
        raise SystemExit(
            f"BRAZOS={valor!r} no es válido. Valores: {list(BRAZOS_VALIDOS)} "
            f"(default 'ambos'). 'con' corre solo el brazo con búsqueda, "
            f"'sin' solo el brazo de control.")
    return normalizado


def aplicar_excepciones_de_locale(tasks: list) -> list:
    """Devuelve las tareas con el `locale` que de verdad se puede pedir.

    Se aplica ANTES de que nadie derive `response_id`: `locale` es campo de
    identidad del hash (models.py, contrato C1), así que mover esto aguas
    abajo dejaría filas con un id que no se puede reproducir.

    Dos excepciones, por razones distintas:

    1. **gemini/api nunca soporta `locale='cl'`** (hallazgo de la POC): su
       grounding no expone ubicación configurable, y el provider lo declara
       con `supports_locale_cl = False`.

    2. **El BRAZO DE CONTROL va con `locale='none'` en TODA superficie.**
       `api_providers._check_locale` rechaza `locale='cl'` cuando el
       provider se construyó con `search=False`, incluso en chatgpt y
       claude, que sí soportan 'cl' con búsqueda. Con `API_LOCALE=cl` —el
       default— el brazo de control era imposible de correr en todas las
       superficies salvo gemini, que se salvaba de casualidad por (1).
       Verificado en vivo el 2026-09-20: las 1.281 tareas `*-nosearch` de
       chatgpt fallaban en seco con ese ValueError.

       No es un parche para esquivar el guardia: sin búsqueda web no hay
       nada que localizar a nivel de API. El geo del cuestionario viaja en
       el TEXTO del reactivo ("...en Chile"), que no cambia.

    CONSECUENCIA DECLARADA: los `response_id` del brazo de control se
    derivan con `locale='none'`, no con el `API_LOCALE` de la corrida. No
    rompe nada persistido —verificado contra BigQuery el 2026-09-20: 0 filas
    con `web_search = FALSE` sobre 23.414—, pero si alguien revierte esto,
    los ids del control cambian y el MERGE idempotente deja de reconocer lo
    ya capturado.
    """
    return [
        t.__class__(**{**t.__dict__, "locale": "none"})
        if t.method == "api" and t.locale == "cl"
        and (t.platform == "gemini" or t.web_search is False) else t
        for t in tasks
    ]


def repeticiones_de(env) -> tuple[int, int]:
    """`(N_RUNS_RUBRO, N_RUNS_MARCA)`; cada una por omisión `N_RUNS` (1).
    Un valor que no es un entero >= 1 aborta antes de gastar."""
    def entero(nombre, defecto):
        crudo = (env.get(nombre) or "").strip()
        if not crudo:
            return defecto
        try:
            valor = int(crudo)
        except ValueError:
            valor = 0
        if valor < 1:
            raise SystemExit(f"{nombre}={crudo!r} no es válido: un entero >= 1.")
        return valor

    base = entero("N_RUNS", 1)
    return entero("N_RUNS_RUBRO", base), entero("N_RUNS_MARCA", base)


def expandir_tareas(run_id, platforms, methods, api_locale, brands, categories,
                    reactivos, *, n_rubro: int, n_marca: int) -> list:
    """El universo del run_id con repeticiones por nivel. Con las dos iguales
    es exactamente `cfg.expand_alpha_tasks` (mismo orden). Si difieren, se
    expande dos veces y se toma de cada una su nivel: por superficie quedan
    las de rubro y después las de marca, como en la expansión única."""
    def expandir(n):
        return cfg.expand_alpha_tasks(
            cfg.RunConfig(run_id=run_id, platforms=platforms, methods=methods,
                          n_runs=n, api_locale=api_locale),
            brands, categories, reactivos)
    if n_rubro == n_marca:
        return expandir(n_rubro)
    return ([t for t in expandir(n_rubro) if t.level == "category"]
            + [t for t in expandir(n_marca) if t.level == "brand"])


def verificar_arranque(integridad: list[dict], despachado: dict,
                       superficies: list[tuple[str, str]]) -> None:
    """Antes de despachar: lo que BigQuery ya tiene de este run_id en cada
    superficie de la ejecución tiene que ser EXACTAMENTE lo que su universo
    reconoce (`despachado` recién sembrado). Si no, el primer checkpoint
    abortaría con «sobran» después de pagar un trozo (captura-whln8)."""
    # Las filas de rubro de una categoría retirada están en la tabla y el
    # universo ya no las pregunta: se reconocen, no son «ajenas».
    por = {(f["platform"], f["method"]): f["filas"] - f.get("filas_retiradas", 0)
           for f in integridad}
    ajenas = {f"{p}/{m}": por.get((p, m), 0) - despachado.get((p, m), 0)
              for p, m in superficies
              if por.get((p, m), 0) != despachado.get((p, m), 0)}
    if ajenas:
        raise SystemExit(
            f"BigQuery tiene filas de este run_id que el universo de esta "
            f"ejecución no reconoce (por superficie, BigQuery menos "
            f"universo): {ajenas}. Lo típico: el paso anterior usó otras "
            f"repeticiones (fije N_RUNS_RUBRO / N_RUNS_MARCA como las tuvo), "
            f"otro YAML, u otra ejecución está escribiendo en la misma "
            f"superficie. No se despachó nada.")


def declare_expectations(brands, categories, reactivos, platforms, methods,
                         n_runs: int, n_runs_marca: int | None = None) -> dict:
    """Lo que la corrida DECLARA que va a preguntar, antes de gastar nada.
    Se imprime al arrancar y se contrasta al cerrar. `n_runs` son las
    repeticiones de rubro y `n_runs_marca` las de marca (default: las
    mismas)."""
    n_marca = n_runs if n_runs_marca is None else n_runs_marca
    declaracion: dict[str, dict] = {}
    for method in methods:
        for platform in platforms:
            capable = cfg.surface_allows_no_search(platform, method)
            expected = cfg.expected_alpha_counts(
                brands, categories, reactivos, no_search_capable=capable)
            por_marca = sorted(set(expected["per_brand"].values()))
            declaracion[f"{platform}/{method}"] = {
                "preguntas_por_marca": por_marca,
                "marcas": len(expected["per_brand"]),
                "categorias": len(expected["per_category"]),
                "brazo_sin_busqueda": capable,
                "total": (expected["category_total"] * n_runs
                          + expected["brand_total"] * n_marca),
            }
    return declaracion


def verificar_conteo_de_cierre(harvested, brands, categories, reactivos, *,
                               n_runs: int, brazos: str) -> dict:
    """Chequeo de conteo del cierre, consciente de qué brazo se corrió.

    Delega íntegro en `cfg.verify_alpha_counts`, que desde el 2026-09-20
    acepta `brazos` y verifica marca por marca contra lo que ESE brazo
    declaró. Acá no se reimplementa ningún conteo: la regla de expansión
    sigue viviendo en un solo lugar (`_instancias_de_marca`).

    Lo que esta función agrega es lo que `config.py` no puede saber:

    1. **Que las filas sean del brazo que se pidió.** Un rodeo del ruteo se
       vería como un conteo que cuadra —las mismas N filas— pero medido en
       el brazo equivocado. Es la falla silenciosa que documenta el
       encabezado del módulo, acá en su versión de cierre.

    2. **Rotular el alcance.** Con un solo brazo la verificación es completa
       *para ese brazo*, pero NO dice nada del otro. El resumen lo declara
       en vez de callarlo: este proyecto ya casi pierde una superficie
       entera por un cierre que decía que todo había salido bien.
    """
    resumen = cfg.verify_alpha_counts(
        harvested, brands, categories, reactivos, n_runs=n_runs, brazos=brazos)
    if brazos == "ambos":
        return {"alcance": "completo", "detalle": resumen}

    fuera_de_brazo = sum(
        1 for fila in harvested
        if (fila["web_search"] is False) != (brazos == "sin"))
    if fuera_de_brazo:
        raise cfg.AlphaCountMismatch(
            f"Verificación de conteo Alpha FALLIDA (BRAZOS={brazos}) — "
            f"{fuera_de_brazo} fila(s) del brazo equivocado. El conteo por "
            f"marca cuadra, así que esto es ruteo, no pérdida: se está "
            f"midiendo un brazo mientras se cree medir el otro.")
    return {
        "alcance": f"brazo-unico-completo ({brazos})",
        "brazo": brazos,
        "nota": ("verificado marca por marca contra lo que declara este "
                 "brazo. El OTRO brazo no formó parte de esta corrida y "
                 "esta verificación no dice nada sobre él."),
        "detalle": resumen,
    }


def cobertura_del_run(universo: list, despachables: list, persistidas: set,
                      declaracion: dict, superficies_con_cuota: set,
                      *, sobrantes: list[dict]) -> dict:
    """Cierre por ETAPAS: qué tiene el run_id, qué falta y por qué.

    El esperado de una ejecución parcial son SUS tareas (`despachables`),
    no el universo; el universo solo se exige cuando el run está completo.
    Falla fuerte (AlphaCountMismatch) en tres casos:

    1. Se escribió una fila que no era de esta ejecución (rodeo del filtro de
       etapa o de brazo).
    2. Quedó sin hacer una tarea de la etapa en una superficie que NO cortó
       por cuota: pérdida silenciosa, no cuota.
    3. El run quedó completo y el total no es el que `declare_expectations`
       declaró (la verificación del total de las etapas juntas).
    """
    ids_despachables = {t.response_id for t in despachables}
    de_mas = [f["response_id"] for f in sobrantes
              if f["response_id"] not in ids_despachables]
    if de_mas:
        raise cfg.AlphaCountMismatch(
            f"Cierre por etapas FALLIDO: se escribieron {len(de_mas)} fila(s) "
            f"que no pertenecían a lo despachable de esta ejecución "
            f"(ETAPA/BRAZOS): {de_mas[:5]}")
    por_superficie: dict[str, dict] = {}
    for t in universo:
        e = por_superficie.setdefault(
            f"{t.platform}/{t.method}",
            {"total": 0, "persistidas": 0, "pendientes_en_alcance": 0})
        e["total"] += 1
        if t.response_id in persistidas:
            e["persistidas"] += 1
        elif t.response_id in ids_despachables:
            e["pendientes_en_alcance"] += 1
    inexplicadas = {k: e["pendientes_en_alcance"]
                    for k, e in por_superficie.items()
                    if e["pendientes_en_alcance"]
                    and k not in superficies_con_cuota}
    if inexplicadas:
        raise cfg.AlphaCountMismatch(
            f"Cierre por etapas FALLIDO: quedaron tareas de la etapa sin "
            f"hacer y sin que la cuota diaria las explique: {inexplicadas}")
    completo = all(e["persistidas"] == e["total"]
                   for e in por_superficie.values())
    if completo:
        for k, e in por_superficie.items():
            if k in declaracion and e["total"] != declaracion[k]["total"]:
                raise cfg.AlphaCountMismatch(
                    f"Cierre total FALLIDO en {k}: el run quedó completo con "
                    f"{e['total']} tareas y se declararon "
                    f"{declaracion[k]['total']}")
    for e in por_superficie.values():
        e["pendientes_total"] = e["total"] - e["persistidas"]
    return {"run_completo": completo, "por_superficie": por_superficie}


def _merge_summaries(a: dict, b: dict) -> dict:
    """Une los resúmenes de los dos brazos. Las llaves de `by_platform`
    colisionan entre brazos (misma plataforma/método), así que se SUMAN en
    vez de pisarse — un brazo que se pierde tiene que verse en el total."""
    if not a:
        return dict(b)
    out = {
        "total": a["total"] + b["total"],
        "ok": a["ok"] + b["ok"],
        "empty": a["empty"] + b["empty"],
        "error": a["error"] + b["error"],
        "platforms_down": sorted(set(a["platforms_down"]) | set(b["platforms_down"])),
        "by_platform": {},
    }
    for key in set(a["by_platform"]) | set(b["by_platform"]):
        left = a["by_platform"].get(key)
        right = b["by_platform"].get(key)
        if left is None or right is None:
            out["by_platform"][key] = dict(left or right)
            continue
        out["by_platform"][key] = {
            "total": left["total"] + right["total"],
            "ok": left["ok"] + right["ok"],
            "empty": left["empty"] + right["empty"],
            "error": left["error"] + right["error"],
            "down": left["down"] and right["down"],
            "platform_detail": left["platform_detail"] or right["platform_detail"],
        }
    return out


def main(env=os.environ) -> int:
    """Corre la captura y, pase lo que pase con ella, resuelve al cierre las
    citas pendientes de lo que ESTA ejecución persistió (ver
    `redirectores.resolver_al_cierre`: apagable con `RESOLVER_CITAS=off`, y
    su fallo nunca cambia el resultado de la captura)."""
    rechazar_nombre_anterior(env)
    cierre: dict = {}
    try:
        return _ejecutar(env, cierre)
    finally:
        _resolver_citas_al_cierre(env, cierre)


#: Nombre anterior de `SIN_ESCRIBIR_BQ`. Sugería una corrida sin costo y no
#: lo es: por eso no se acepta como sinónimo, aborta.
NOMBRE_ANTERIOR_SIN_ESCRIBIR = "DRY_RUN"


def rechazar_nombre_anterior(env) -> None:
    """Aborta si llega `DRY_RUN`, con cualquier valor: ignorarlo dejaría
    correr (y pagar) una captura que quien la lanzó creía de prueba."""
    if NOMBRE_ANTERIOR_SIN_ESCRIBIR in env:
        raise SystemExit(
            "DRY_RUN ya no existe: se llama SIN_ESCRIBIR_BQ. Ojo: con "
            "SIN_ESCRIBIR_BQ=on las llamadas a los proveedores SÍ se hacen y "
            "SÍ se pagan; solo no se escribe en BigQuery. Para saber el costo "
            "sin gastar, usa SOLO_ESTIMAR=on. Quita DRY_RUN y vuelve a lanzar.")


def _resolver_citas_al_cierre(env, cierre: dict) -> None:
    """Gancho de cierre: éxito, tope de gasto, checkpoint fallido o conteo
    que no cuadra (todo lo que sale de `_ejecutar` por excepción o retorno).
    Si el proceso muere antes (watchdog), no corre: las URLs quedan
    pendientes y la siguiente ejecución del mismo RUN_ID las resuelve."""
    try:
        if not cierre.get("persistio"):   # sin escribir en BQ o nada persistido
            return
        # Las que esta ejecución capturó; si no capturó filas nuevas (todo
        # estaba hecho, o cortó antes), las que le tocaban: puede haber
        # pendientes de una ejecución anterior que murió antes de resolver.
        plataformas = ({f["platform"] for f in cierre["harvested"]}
                       or set(cierre["plataformas"]))
        from segunlaia.redirectores import resolver_al_cierre
        resolver_al_cierre(
            _bq_client(cierre["project"]), cierre["project"], cierre["dataset"],
            cierre["run_id"], plataformas, env,
            latir=cierre.get("latir"), log=log)
    except Exception:
        log.exception("resolución de citas al cierre: no pudo arrancar")


def _ejecutar(env, cierre: dict) -> int:
    logging.basicConfig(level=logging.INFO)
    run_id = env.get("RUN_ID")
    if not run_id:
        log.error("RUN_ID es obligatorio")
        return 2

    trozo_objetivo = float(env.get("TROZO_OBJETIVO_USD") or OBJETIVO_USD_POR_TROZO)
    # DEFAULT 'off' POR DECISIÓN DEL OPERADOR (2026-09-19). El código está hecho y
    # testeado, pero el primer barrido corre EN SERIE: correr superficies a
    # la vez agrega escritores concurrentes a BigQuery, un acumulador de
    # gasto compartido entre hilos y contabilidad de checkpoint cruzada —el
    # cambio más delicado de la serie— y entraría sin haberse ejercitado
    # nunca contra tráfico real, justo antes del barrido entero.
    # Ahorra 21 horas y arriesga la corrida entera; en serie son ~33 h, que
    # es una noche y un día.
    #
    # El default lleva la decisión, no solo la documentación: si esto fuera
    # 'on', olvidarse de la variable daría exactamente lo que se congeló.
    # Se reactiva con SUPERFICIES_EN_PARALELO=on, después del primer barrido
    # exitoso y con una corrida de referencia contra la cual comparar.
    superficies_en_paralelo = (
        env.get("SUPERFICIES_EN_PARALELO") or "off").strip().lower() == "on"
    umbral = float(env.get("CHECKPOINT_UMBRAL_USD") or UMBRAL_USD)
    tope_usd = tope_de_gasto_de(env)
    platforms = [p for p in env.get("PLATFORMS", DEFAULT_PLATFORMS).split(",") if p]
    methods = [m for m in env.get("METHODS", DEFAULT_METHODS).split(",") if m]
    n_rubro, n_marca = repeticiones_de(env)
    n_runs = n_rubro if n_rubro == n_marca else None

    validar_superficies(platforms, methods)
    brazos = validar_brazos(env.get("BRAZOS"))
    brands, categories, reactivos = load_alpha_data(env)
    retiradas = load_retiradas(env)
    declaracion = declare_expectations(
        brands, categories, reactivos, platforms, methods, n_rubro,
        n_runs_marca=n_marca)
    etapa = etapa_de(env, platforms, brands, categories)
    alcance = alcance_de(env, brands)

    tasks = expandir_tareas(run_id, platforms, methods,
                            env.get("API_LOCALE", "cl"), brands, categories,
                            reactivos, n_rubro=n_rubro, n_marca=n_marca)
    # Ver el docstring: gemini nunca soporta 'cl', y el brazo de control va
    # con 'none' en toda superficie. Se aplica ANTES de derivar response_id.
    tasks = aplicar_excepciones_de_locale(tasks)
    declarar_etapa(tasks, etapa, declaracion)
    log.info("corrida Alpha %s — declaración: %s",
             run_id, json.dumps(declaracion, ensure_ascii=False))
    con_busqueda, sin_busqueda = split_by_search_arm(tasks)
    log.info("corrida Alpha %s: %d tareas (%d con búsqueda, %d sin)",
             run_id, len(tasks), len(con_busqueda), len(sin_busqueda))
    # EL FILTRO DE BRAZOS SE APLICA SOLO A LO QUE SE DESPACHA, nunca a
    # `tasks`. `tasks` sigue siendo el universo completo del run_id porque
    # es lo que siembra el contador `despachado` contra lo que BigQuery ya
    # tiene: si se filtrara acá, una corrida `BRAZOS=sin` sobre un run_id
    # que ya tiene el brazo normal en la tabla reportaría "sobran filas" y
    # abortaría un relanzamiento sano.
    if brazos != "ambos":
        descartado = sin_busqueda if brazos == "con" else con_busqueda
        log.warning(
            "BRAZOS=%s: se corre SOLO el brazo %s. Quedan sin despachar %d "
            "tareas del otro brazo —esto rompe a propósito el orden en serie "
            "del que dependía el chequeo exacto de registros; ver "
            "correr_checkpoint()—",
            brazos, "con búsqueda" if brazos == "con" else "de control",
            len(descartado))
        if brazos == "con":
            sin_busqueda = []
        else:
            con_busqueda = []
    # LA ETAPA TAMPOCO TOCA `tasks`, por la misma razón que BRAZOS: el
    # universo completo del run_id es lo que siembra `despachado` contra lo
    # que BigQuery ya tiene (las filas de la otra etapa, de un día anterior).
    if etapa.activa:
        con_busqueda = [t for t in con_busqueda if etapa.admite(t)]
        sin_busqueda = [t for t in sin_busqueda if etapa.admite(t)]
        log.warning(
            "ETAPA=%s (%s): se despachan %d tareas con búsqueda y %d sin; "
            "las del resto de los rubros quedan para otra ejecución con el "
            "mismo RUN_ID",
            etapa.nombre, ",".join(sorted(etapa.categorias)),
            len(con_busqueda), len(sin_busqueda))
    # NIVEL / MARCAS_INCLUIDAS: igual que ETAPA, solo sobre lo despachable.
    marcas_sin_tareas: list[str] = []
    if alcance.activo:
        con_busqueda = [t for t in con_busqueda if alcance.admite(t)]
        sin_busqueda = [t for t in sin_busqueda if alcance.admite(t)]
        if alcance.marcas is not None and alcance.nivel != "rubro":
            # Una marca pedida que no queda con ninguna tarea (otra etapa, o
            # solo en «Grupos o Holdings») no es un error —los filtros se
            # intersectan— pero no puede pasar callada.
            con_tareas = {t.brand_id for t in con_busqueda + sin_busqueda
                          if t.level == "brand"}
            marcas_sin_tareas = sorted(alcance.marcas - con_tareas)
            if marcas_sin_tareas:
                log.warning(
                    "MARCAS_INCLUIDAS: %d marca(s) quedan sin ninguna tarea "
                    "en esta ejecución (ETAPA/BRAZOS/sin categoría "
                    "preguntable): %s", len(marcas_sin_tareas),
                    marcas_sin_tareas)
        log.warning(
            "NIVEL=%s%s: se despachan %d tareas con búsqueda y %d sin",
            alcance.nivel,
            "" if alcance.marcas is None
            else f", MARCAS_INCLUIDAS={len(alcance.marcas)} marcas",
            len(con_busqueda), len(sin_busqueda))
    despachables = con_busqueda + sin_busqueda

    # SOLO_ESTIMAR=on: la cifra antes de gastar, sin claves ni BigQuery. Va
    # antes de mirar GCP_PROJECT y de construir proveedores; no descuenta lo
    # ya capturado (no lee la tabla), así que sobre un run_id empezado es una
    # cota superior.
    if (env.get("SOLO_ESTIMAR") or "off").strip().lower() == "on":
        estimacion = estimacion_de(
            despachables, [(p, m) for m in methods for p in platforms])
        costo = sum(e["costo_usd"] for e in estimacion.values())
        log.info("SOLO_ESTIMAR: %d tareas, US$ %.2f por tarifa; no se llama "
                 "a ningún proveedor", sum(e["tareas"] for e in
                                           estimacion.values()), costo)
        print(json.dumps({"run_id": run_id, "solo_estimar": True,
                          "estimacion": estimacion,
                          "costo_estimado_usd": round(costo, 4)},
                         ensure_ascii=False))
        return 0

    # SIN GCP_PROJECT SE ABORTA, salvo SIN_ESCRIBIR_BQ=on explícito.
    #
    # Una corrida sin escribir **hace todas las llamadas reales y las paga**,
    # no escribe una sola fila, y su verificación de conteo cuenta las filas
    # en memoria, no BigQuery. Si bastara con olvidar GCP_PROJECT para
    # llegar ahí, se podría pagar una superficie entera y recibir un resumen
    # en verde. Por eso hay que pedirla a propósito.
    project = env.get("GCP_PROJECT")
    sin_escribir = (env.get("SIN_ESCRIBIR_BQ") or "off").strip().lower() == "on"
    if not project and not sin_escribir:
        raise SystemExit(
            "GCP_PROJECT no está definido y SIN_ESCRIBIR_BQ no está en 'on'. "
            "Sin GCP_PROJECT las filas NO se persisten, pero las llamadas a "
            "los proveedores SÍ se hacen y SÍ se pagan. Si de verdad quieres "
            "una corrida sin escribir, pídela con SIN_ESCRIBIR_BQ=on.")
    if sin_escribir and project:
        raise SystemExit(
            "SIN_ESCRIBIR_BQ=on junto con GCP_PROJECT es ambiguo: o se "
            "escribe o no. Quita una de las dos.")
    dataset = env.get("BQ_DATASET", "segunlaia")
    harvested: list[dict] = []
    cierre.update(project=project, dataset=dataset, run_id=run_id,
                  harvested=harvested, persistio=bool(project),
                  plataformas=platforms)

    if project:
        from segunlaia.bq import (
            ensure_schema,
            existing_response_ids,
            write_rows_idempotent,
        )

        # ANTES de construir un solo provider y de gastar la primera llamada:
        # un esquema desfasado fallaría recién al escribir, después de pagar.
        # Esta batería agrega 4 columnas nuevas, así que el drift es el caso
        # esperado en la primera corrida, no una hipótesis.
        auto_migrate = (env.get("AUTO_MIGRATE_SCHEMA") or "off").strip().lower() == "on"
        ensure_schema(_bq_client(project), project, dataset,
                      auto_migrate=auto_migrate)
        replace_error_rows = _parse_replace_error_rows(env)

        # RESUMABILIDAD. UNA query de solo lectura al arrancar. El MERGE de
        # BigQuery da idempotencia de DATOS (no duplica filas), pero por sí
        # solo NO evita volver a LLAMAR y volver a PAGAR por una condición
        # ya capturada: relanzar tras un corte pagaría de nuevo todas las
        # filas buenas.
        #
        # `exclude_statuses=('error',)` solo cuando `replace_error_rows` está
        # activo, y la atadura es deliberada: sin ese flag el MERGE rebota
        # la fila nueva (insert-if-absent), así que reintentar una condición
        # en error sería pagar una llamada que no se va a poder escribir.
        # DOS conjuntos distintos, y la distinción NO es cosmética:
        #
        #   · `ya_capturadas` → qué NO volver a pedir (no re-pagar).
        #   · `ya_existentes` → qué YA TIENE FILA en BigQuery, en cualquier
        #     estado, para poder CONTAR bien.
        #
        # Difieren exactamente en las filas `status='error'` cuando se
        # reintentan: ésas se vuelven a pedir (no están en `ya_capturadas`)
        # pero su fila YA está en la tabla (sí están en `ya_existentes`).
        #
        # Sin esa separación, el checkpoint compara "lo despachado por esta
        # ejecución" contra "las filas que hay" y ve de más todas las que
        # está por reemplazar: reporta "sobran filas" y ABORTA UN
        # RELANZAMIENTO SANO. Con 7.168 filas en error, el primer checkpoint
        # lo mataba.
        ya_existentes = existing_response_ids(
            _bq_client(project), project, dataset, run_id)
        ya_capturadas = (
            ya_existentes if not replace_error_rows
            else existing_response_ids(
                _bq_client(project), project, dataset, run_id,
                exclude_statuses=("error",)))
        log.info("resumabilidad: %d filas ya en la tabla para run_id=%s; "
                 "%d se saltean por estar capturadas, %d se reintentan por "
                 "estar en error (BQ_REPLACE_ERROR_ROWS=%s)",
                 len(ya_existentes), run_id, len(ya_capturadas),
                 len(ya_existentes) - len(ya_capturadas), replace_error_rows)

        # Lo que costaron las filas 'error' que esta ejecución va a
        # reemplazar: viaja en la fila nueva (ver `arrastrar_costo_previo`).
        costo_previo_errores = (
            costo_previo_de_errores(_bq_client(project), project, dataset, run_id)
            if replace_error_rows else {})

        def persist(rows: list[dict]) -> None:
            harvested.extend(rows)
            if rows:
                write_rows_idempotent(_bq_client(project), project, dataset,
                                      rows, replace_error_rows=replace_error_rows)
    else:
        log.warning(
            "SIN_ESCRIBIR_BQ=on: las llamadas a los proveedores SE HACEN y SE PAGAN; "
            "las filas NO se persisten y NADA se verifica contra BigQuery")
        persist = harvested.extend
        costo_previo_errores = {}
        ya_capturadas = set()
        ya_existentes = set()

    # --- Barrido troceado, con checkpoints de integridad por gasto -------
    #
    # EL GASTO ES COSTO REAL (captura v2): cada trozo suma el costo que sale
    # del `usage` de sus filas (`segunlaia/costo_real.py`), no la tarifa fija
    # por llamada. Con ese número caen los checkpoints Y corta el tope.
    gasto = AcumuladorDeGasto(umbral_usd=umbral)
    gasto_estimado = [0.0]   # la tarifa fija, solo para comparar en el log
    if project:
        previo, fuentes_previas = gasto_previo_real(
            _bq_client(project), project, dataset, run_id)
        gasto.total_usd = previo
        gasto.checkpoints_hechos = int(previo // umbral)
        log.info("gasto real previo del run_id %s: US$ %.2f (%s)",
                 run_id, previo, fuentes_previas)
    if tope_usd is None:
        log.warning("TOPE_GASTO_USD=off: la corrida NO tiene tope de gasto")
    else:
        log.info("tope de gasto: US$ %.2f de costo real", tope_usd)
    # ESTIMACIÓN DE LO QUE SE VA A PEDIR, con todos los filtros (BRAZOS,
    # ETAPA, NIVEL, MARCAS_INCLUIDAS) y sin lo ya capturado. Es tarifa fija
    # (`costo_por_llamada`), no costo real; el tope sigue cortando por costo
    # real del run_id completo.
    estimacion = estimacion_de(
        [t for t in despachables if t.response_id not in ya_capturadas],
        [(p, m) for m in methods for p in platforms])
    costo_estimado = sum(e["costo_usd"] for e in estimacion.values())
    log.info("estimación de esta ejecución: %d tareas por pedir, US$ %.2f "
             "por tarifa (%s)",
             sum(e["tareas"] for e in estimacion.values()), costo_estimado,
             json.dumps(estimacion, ensure_ascii=False))
    if tope_usd is not None and gasto.total_usd + costo_estimado > tope_usd:
        log.warning(
            "la estimación (US$ %.2f) más lo ya gastado (US$ %.2f) supera el "
            "tope (US$ %.2f): la corrida va a cortar por tope antes de "
            "terminar", costo_estimado, gasto.total_usd, tope_usd)
    tope_alcanzado = threading.Event()
    cortes_por_cuota: list[dict] = []
    if tope_usd is not None and gasto.total_usd >= tope_usd:
        raise TopeDeGastoAlcanzado(
            f"El run_id {run_id} ya costó US$ {gasto.total_usd:.2f}, que llega al "
            f"tope de US$ {tope_usd:.2f}: no se despacha nada.")
    despachado: dict[tuple[str, str], int] = {}
    marcas_despachadas: dict[tuple[str, str], set] = {}

    # SIEMBRA DEL CONTADOR, una sola vez y sobre TODAS las tareas del run —
    # no por brazo. Los brazos corren en serie, así que sembrar dentro de
    # cada uno deja fuera las filas del otro brazo que un relanzamiento ya
    # tiene en la tabla: BigQuery mostraría más filas que las contadas y el
    # checkpoint abortaría por las que «sobran».
    #
    # `marcas_despachadas`, en cambio, SOLO cuenta el brazo con búsqueda —
    # ver la nota en `correr_checkpoint`.
    for tarea in tasks:
        if tarea.response_id in ya_existentes:
            superficie_previa = (tarea.platform, tarea.method)
            despachado[superficie_previa] = despachado.get(superficie_previa, 0) + 1
            if tarea.level == "brand" and tarea.web_search is not False:
                marcas_despachadas.setdefault(superficie_previa, set()).add(
                    tarea.brand_id)
    if project and ya_existentes:
        # Relanzamiento: lo que ya está en la tabla tiene que ser del
        # universo de ESTA ejecución, o el primer checkpoint abortaría
        # después de pagar. Las dos mismas consultas del checkpoint.
        integridad_previa, _ = consultar_checkpoint(
            _bq_client(project), project, dataset, run_id,
            retiradas=retiradas)
        verificar_arranque(integridad_previa, despachado,
                           [(p, m) for m in methods for p in platforms])
    checkpoints: list[dict] = []
    brands_por_id = {b.brand_id: b for b in brands}

    def correr_checkpoint() -> None:
        """Verifica contra BigQuery lo que el job cree haber escrito. Con
        SIN_ESCRIBIR_BQ=on no hay dónde verificar: se avisa y se sigue (las
        llamadas igual se pagaron; lo que no hay es filas que cotejar).

        EL HISTOGRAMA DE REGISTROS MIDE SOLO EL BRAZO CON BÚSQUEDA. No es
        una decisión de acá: `SQL_REGISTROS` (alpha_checkpoint.py) filtra
        `AND web_search`, porque el brazo de control repite el registro base
        y no agrega registros distintos. Por eso `marcas_despachadas` se
        puebla únicamente con marcas del brazo normal.

        Antes se poblaba con las marcas de CUALQUIER brazo. Con los dos
        brazos en serie eso no se notaba —al llegar el control, el brazo
        normal de esa marca ya estaba completo—, pero era una igualdad que
        se sostenía por el ORDEN DE EJECUCIÓN y no por el código. `BRAZOS`
        rompe ese orden a propósito: con `BRAZOS=sin` se exigiría el
        histograma completo ({4: 390, 3: 37} para el reactivo 4.1) contra un
        BigQuery que para esas marcas no tiene ninguna fila con búsqueda, y
        el checkpoint abortaría una corrida sana.

        Esto no debilita la verificación, la vuelve exacta: se afirma sobre
        las marcas que el SQL de verdad mira. El chequeo de conteo (#1) sí
        sigue cubriendo las filas del control, porque `despachado` cuenta
        los dos brazos.
        """
        if not project:
            log.warning("checkpoint #%d omitido: sin GCP_PROJECT no hay nada "
                        "que verificar (SIN_ESCRIBIR_BQ=on)", gasto.checkpoints_hechos)
            return
        integridad, registros = consultar_checkpoint(
            _bq_client(project), project, dataset, run_id,
            retiradas=retiradas)
        registros_esperados = {
            superficie: cfg.expected_registros_histogram(
                [brands_por_id[b] for b in sorted(ids)], categories, reactivos)
            for superficie, ids in marcas_despachadas.items()
        }
        checkpoints.append(verificar_checkpoint(
            integridad, registros,
            despachado_por_superficie=despachado,
            registros_esperados=registros_esperados,
            gasto_usd=gasto.total_usd, numero=gasto.checkpoints_hechos))

    # --- Watchdog: qué significa "no avanza" con N llamadas en vuelo ------
    #
    # El watchdog original (hallazgo real 2026-09-12: 68 minutos colgado tras
    # un 200 OK, 0% CPU) exigía un heartbeat por UNIDAD procesada, con una
    # sola llamada en vuelo. Con concurrencia eso ya no sirve: una unidad
    # tarda más justamente porque hay N en paralelo.
    #
    # Redefinición: el heartbeat lo emite CADA TAREA QUE COMPLETA, la
    # termine bien o mal. Mientras el pool complete algo, el barrido avanza.
    # Si NADA completa en `timeout_s`, está colgado de verdad.
    #
    # LIMITACIÓN DECLARADA: esto detecta el atasco TOTAL (todos los workers
    # colgados), que es el caso catastrófico y el que de hecho ocurrió. Un
    # solo worker colgado entre N no lo dispara mientras los demás sigan
    # completando — contra ese caso la defensa es el timeout explícito por
    # llamada del propio provider (api_providers.py), no este watchdog.
    #
    # Y CON LOTES, "alguna tarea completada" llega de a 25. El hueco entre
    # latidos pasa a ser la duración de un lote del actor, no la de una
    # pregunta: por eso el default sale de `watchdog_timeout_de` y no es
    # una constante.
    watchdog = None
    watchdog_timeout_s = watchdog_timeout_de(methods, env)
    if watchdog_timeout_s > 0:
        from segunlaia.watchdog import Watchdog

        watchdog = Watchdog(timeout_s=watchdog_timeout_s)
        watchdog.start()
    else:
        log.warning("watchdog DESACTIVADO (WATCHDOG_TIMEOUT_S<=0) — un cuelgue "
                    "silencioso puede dejar el barrido detenido sin avisar")

    tareas_completadas = itertools.count(1)

    def latir() -> None:
        if watchdog is not None:
            watchdog.heartbeat(f"tareas completadas: {next(tareas_completadas)}")

    cierre["latir"] = latir   # la resolución de cierre late por lote

    # --- Publicación de un trozo: SECCIÓN CRÍTICA ------------------------
    #
    # Con las superficies en paralelo, escribir a BigQuery y actualizar los
    # contadores tiene que ser ATÓMICO respecto del checkpoint. Si un
    # checkpoint de OTRA superficie se colara entre la escritura y el
    # incremento de `despachado`, vería en BigQuery filas que `despachado`
    # todavía no cuenta y reportaría "sobran filas": **abortaría un barrido
    # sano**. Por eso las filas se acumulan durante la cosecha (la parte
    # lenta, minutos) y recién se publican bajo el lock (milisegundos) —
    # serializar eso no cuesta paralelismo.
    #
    # LO QUE IMPORTA ES LA ATOMICIDAD, NO EL ORDEN INTERNO. Una campaña de
    # mutación lo dejó claro: invertir las dos líneas de adentro no rompe
    # nada, porque nadie observa el estado intermedio mientras el lock está
    # tomado. Se deja el orden natural (persistir y después contar) por
    # legibilidad, pero el invariante que hay que preservar si alguien toca
    # esto es que las dos cosas pasen bajo el MISMO lock que toma el
    # checkpoint.
    publicacion = threading.Lock()
    contador_trozos = itertools.count(1)
    # Arranca con la forma completa y en cero, no `{}`: con resumabilidad,
    # un relanzamiento donde YA ESTÁ TODO capturado no corre ningún trozo, y
    # un `{}` hacía reventar el `summary["error"]` del final. O sea que el
    # caso más normal al retomar —no queda nada pendiente— crasheaba.
    summary: dict = {"total": 0, "ok": 0, "empty": 0, "error": 0,
                     "platforms_down": [], "by_platform": {}}

    def publicar(superficie, trozo, filas, summary_trozo, segundos):
        nonlocal summary
        # Solo las tareas SIN fila previa suman al contador: las que se
        # están reintentando ya se contaron al sembrar, y volver a sumarlas
        # haría que el checkpoint viera "faltan filas" en la tabla.
        nuevas = sum(1 for t in trozo if t.response_id not in ya_existentes)
        with publicacion:
            arrastrado = arrastrar_costo_previo(filas, costo_previo_errores)
            persist(filas)
            despachado[superficie] = despachado.get(superficie, 0) + nuevas
            # Solo el brazo con búsqueda: es el único que `SQL_REGISTROS`
            # mira (ver `correr_checkpoint`).
            marcas_despachadas.setdefault(superficie, set()).update(
                t.brand_id for t in trozo
                if t.level == "brand" and t.web_search is not False)
            summary = _merge_summaries(summary, summary_trozo)
            # UNA LÍNEA POR TROZO: sin ella, un proceso vivo pero colgado se
            # ve idéntico a uno trabajando, y saber si avanza exige consultar
            # BigQuery. El gasto se registra ANTES de loguearlo, para que cada
            # línea diga el gasto acumulado hasta ese trozo y no el anterior.
            costo_trozo, fuentes = costo_real_de_filas(filas)
            # Lo arrastrado de filas 'error' reemplazadas ya vino en el gasto
            # previo del run_id: sumarlo de nuevo lo contaría dos veces.
            costo_trozo -= arrastrado
            gasto_estimado[0] += costo_por_llamada(*superficie) * len(trozo)
            cruzo_umbral = gasto.registrar_usd(costo_trozo)
            log.info("trozo %d · %s/%s · %d tareas · %.0fs · "
                     "despachadas %d · costo real del trozo US$ %.2f %s · "
                     "gasto real acumulado US$ %.2f (estimado por tarifa US$ %.2f)",
                     next(contador_trozos), superficie[0], superficie[1],
                     len(trozo), segundos, despachado[superficie],
                     costo_trozo, fuentes, gasto.total_usd, gasto_estimado[0])
            # El checkpoint corre DESPUÉS de persistir: si corriera antes,
            # compararía contra filas que todavía no están escritas.
            if cruzo_umbral:
                correr_checkpoint()
            # TOPE: se corta DESPUÉS de persistir y verificar el trozo que lo
            # cruzó (lo pagado no se pierde). Sobregasto máximo: un trozo por
            # superficie en vuelo (~TROZO_OBJETIVO_USD cada uno).
            if tope_usd is not None and gasto.total_usd >= tope_usd:
                tope_alcanzado.set()

    def correr_superficie(providers, superficie, tareas, search) -> None:
        """Una superficie completa: sus trozos, EN SERIE entre sí.

        Los trozos de una misma superficie NO se paralelizan entre ellos —
        eso rompería la pérdida acotada a un trozo y el conteo exacto de
        registros. El paralelismo entre SUPERFICIES es otra cosa: los
        límites de tasa son por proveedor, así que no contienden.
        """
        # Lo ya capturado NO se vuelve a pedir — pero SÍ cuenta como
        # despachado. Si no contara, el checkpoint vería en BigQuery más
        # filas de las que este proceso despachó y reportaría "sobran
        # filas": abortaría un relanzamiento sano. El invariante que el
        # checkpoint verifica es "lo que este run_id debería tener", no "lo
        # que esta ejecución pidió".
        pendientes = [t for t in tareas if t.response_id not in ya_capturadas]
        saltadas = len(tareas) - len(pendientes)
        if saltadas:
            log.info("%s/%s brazo %s: %d de %d ya capturadas, se saltean "
                     "(no se re-pagan)",
                     superficie[0], superficie[1],
                     "con-busqueda" if search else "sin-busqueda",
                     saltadas, len(tareas))
        trozos = trozos_por_costo(pendientes, trozo_objetivo)
        log.info("%s/%s brazo %s: %d tareas por cosechar en %d trozos",
                 superficie[0], superficie[1],
                 "con-busqueda" if search else "sin-busqueda",
                 len(pendientes), len(trozos))
        for trozo in trozos:
            if tope_alcanzado.is_set():
                log.warning("%s/%s: tope de gasto alcanzado, no se despachan "
                            "más trozos", superficie[0], superficie[1])
                return
            comenzado = time.monotonic()
            filas: list[dict] = []
            summary_trozo = run_harvest_incremental(providers, trozo, filas.extend)
            # CUOTA DIARIA: lo que el proveedor no pudo hacer hoy NO se
            # persiste (ni como error: quedaría muerto, ver
            # `separar_filas_por_cuota`) y la superficie deja de despachar.
            filas, retenidas, summary_trozo = separar_filas_por_cuota(
                filas, summary_trozo)
            if filas:
                ids = {f["response_id"] for f in filas}
                publicar(superficie, [t for t in trozo if t.response_id in ids],
                         filas, summary_trozo, time.monotonic() - comenzado)
            if retenidas:
                cortes_por_cuota.append({
                    "superficie": f"{superficie[0]}/{superficie[1]}",
                    "brazo": "con-busqueda" if search else "sin-busqueda",
                    "filas_retenidas": len(retenidas)})
                log.warning(
                    "%s/%s brazo %s: CUOTA DIARIA agotada. Se retienen %d "
                    "filas (no se escriben); el resto de la superficie queda "
                    "para el día siguiente con el mismo RUN_ID. Las demás "
                    "superficies siguen",
                    superficie[0], superficie[1],
                    "con-busqueda" if search else "sin-busqueda",
                    len(retenidas))
                return

    # Los BRAZOS siguen en serie (primero con búsqueda, después sin): es lo
    # que garantiza que, cuando corre el brazo de control, toda marca del
    # brazo normal está completa — de lo que depende el chequeo exacto de
    # registros. Dentro de cada brazo, las superficies van en paralelo.
    for search, arm_tasks in ((True, con_busqueda), (False, sin_busqueda)):
        if not arm_tasks:
            continue
        providers = build_alpha_providers(platforms, methods, search=search,
                                          env=env, on_task_done=latir)
        por_superficie = sorted(tareas_por_superficie(arm_tasks).items())
        if superficies_en_paralelo and len(por_superficie) > 1:
            with ThreadPoolExecutor(max_workers=len(por_superficie),
                                    thread_name_prefix="superficie") as pool:
                futuros = [pool.submit(correr_superficie, providers, sup,
                                       tareas, search)
                           for sup, tareas in por_superficie]
                for f in futuros:
                    f.result()   # propaga (ej. CheckpointFailed)
        else:
            for sup, tareas in por_superficie:
                correr_superficie(providers, sup, tareas, search)

    # CHECKPOINT FINAL, SIEMPRE — no depende de cruzar un umbral.
    #
    # Sin esto, todo lo cosechado después del último cruce de US$100 se
    # queda sin verificar: hasta US$100 de cola, y —peor— un brazo entero.
    # Caso real detectado por test: en una corrida de solo chatgpt el brazo
    # SIN BÚSQUEDA va después del último cruce, así que las 1.281
    # filas del brazo de control nunca se verificaban. Justo el brazo cuyo
    # ruteo es el que más nos importa comprobar.
    gasto.checkpoints_hechos += 1
    correr_checkpoint()

    if watchdog is not None:
        watchdog.stop()

    summary["gasto_usd_real"] = round(gasto.total_usd, 2)
    summary["gasto_usd_estimado"] = round(gasto_estimado[0], 2)
    summary["tope_gasto_usd"] = tope_usd
    summary["estimacion"] = estimacion
    summary["alcance"] = {
        "nivel": alcance.nivel,
        "marcas_incluidas": (None if alcance.marcas is None
                             else len(alcance.marcas)),
        "marcas_sin_tareas": marcas_sin_tareas}
    if tope_alcanzado.is_set():
        print(json.dumps(summary, ensure_ascii=False, default=str))
        raise TopeDeGastoAlcanzado(
            f"TOPE DE GASTO: costo real acumulado US$ {gasto.total_usd:.2f} "
            f">= US$ {tope_usd:.2f}. Lo persistido está verificado (checkpoint "
            f"final); la corrida queda incompleta y se retoma con el mismo "
            f"RUN_ID y un TOPE_GASTO_USD mayor.")
    summary["checkpoints"] = checkpoints
    summary["declaracion"] = declaracion
    # Qué brazo(s) corrió ESTA ejecución. Sin esto, el JSON de una corrida
    # `BRAZOS=sin` es indistinguible de una que perdió el brazo normal.
    summary["brazos"] = brazos
    # --- Cobertura: qué quedó hecho, qué falta y por qué ---------------------
    persistidas = ya_existentes | {f["response_id"] for f in harvested}
    cobertura = cobertura_del_run(
        tasks, despachables, persistidas, declaracion,
        {c["superficie"] for c in cortes_por_cuota},
        sobrantes=harvested)
    summary["cobertura"] = cobertura
    summary["etapa"] = etapa.nombre
    if cortes_por_cuota:
        summary["cuota_diaria"] = cortes_por_cuota
    # Falla fuerte si no cuadra: AlphaCountMismatch hereda de SystemExit, así
    # que el job termina con el detalle en vez de imprimir un resumen que
    # miente. Se corre SIEMPRE, también con SIN_ESCRIBIR_BQ=on.
    # VERIFICACIÓN DE CIERRE. Con proyecto, la fuente de verdad es el
    # checkpoint final (arriba), que compara contra BIGQUERY. El conteo en
    # memoria se conserva solo para SIN_ESCRIBIR_BQ=on y va rotulado: contar
    # `harvested` contradice lo que el propio checkpoint predica —"contra
    # BigQuery, no contra contadores en memoria"— y es lo que hacía que una
    # corrida sin escribir una sola fila terminara en verde.
    #
    # Además, con resumabilidad el conteo en memoria YA NO PUEDE cuadrar: lo
    # ya capturado no se vuelve a cosechar, así que `harvested` es
    # legítimamente menor que lo esperado.
    if project:
        summary["conteo"] = {"fuente": "bigquery",
                             "checkpoint_final": checkpoints[-1] if checkpoints else None}
    elif (etapa.activa or alcance.activo or cortes_por_cuota
          or n_runs is None):
        # Con etapa o cuota, lo cosechado es legítimamente un subconjunto del
        # universo: el esperado es "las tareas despachables", y eso ya lo
        # verificó `cobertura_del_run` (nada de más, nada de menos salvo lo
        # explicado por la cuota).
        summary["sin_escribir_bq"] = True
        summary["conteo"] = {
            "fuente": "memoria (SIN_ESCRIBIR_BQ — no se verificó nada en BigQuery)",
            "alcance": ("etapa/nivel/marcas/cuota: contra las tareas "
                        "despachables"),
        }
    else:
        summary["sin_escribir_bq"] = True
        summary["conteo"] = {
            "fuente": "memoria (SIN_ESCRIBIR_BQ — no se verificó nada en BigQuery)",
            **verificar_conteo_de_cierre(
                harvested, brands, categories, reactivos, n_runs=n_runs,
                brazos=brazos),
        }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["error"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
