"""Verificaciones de integridad durante el barrido Alpha, disparadas por
gasto acumulado.

POR QUÉ EXISTE: el barrido de rutina son decenas de miles de llamadas (el
argumento no depende del tamaño exacto). El historial del
proyecto tiene dos modos de falla que producen datos inservibles SIN dar
error — filas descartadas en silencio por el MERGE insert-if-absent, y
`response_id` que colisionan (C8, y otra vez en los datos con `radio-duna`).
Llegar al final del barrido con todo gastado y descubrirlo ahí es el
escenario que esto compra barato.

POR QUÉ POR GASTO Y NO POR LLAMADAS: Claude cuesta ~24× lo de Gemini por
llamada. Un checkpoint cada N llamadas caería cada US$14 en Gemini y cada
US$370 en Claude — justo al revés de lo que hace falta. Disparando por
gasto, los ~20 checkpoints quedan parejos en dinero, que es la unidad en la
que duele.

CONTRA BIGQUERY, NO CONTRA CONTADORES EN MEMORIA: el punto entero es
detectar que lo que el job CREE escrito esté REALMENTE escrito. Un contador
en memoria diría que todo va bien justo en el caso que se quiere atrapar.

BARATO: dos consultas de agregación por checkpoint (`GROUP BY` + `COUNTIF` +
`COUNT(DISTINCT)`), sin traer una sola fila. ~20 checkpoints × 2 consultas
sobre una tabla particionada es ruido frente al costo del barrido.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("segunlaia.alpha_checkpoint")

#: Cada cuántos USD de gasto acumulado se dispara un checkpoint.
UMBRAL_USD = 100.0

# Costo estimado por llamada, en USD, por (plataforma, método).
#
# PROCEDENCIA: gasto REAL del Experimento Lente de Audiencia
# (960 llamadas por proveedor; docs/FUNDAMENTOS.md §2) —
# OpenAI 49,48 ⇒ 0,0515; SerpApi 14,40 ⇒ 0,0150; Gemini 7,27 ⇒ 0,0076.
# Claude no participó de ese experimento: su precio sale del presupuesto
# que midió el operador para esa superficie. Perplexity se derivó del
# residuo del mismo presupuesto. El precio POR LLAMADA no depende de cuántas
# llamadas haya.
#
# `tests/test_alpha_checkpoint.py::TestTablaDeCostos` fija los precios y el
# conteo de tareas por superficie, para que nadie edite la tabla y la
# desalinee sin que nada se vea roto.
#
# ES UNA ESTIMACIÓN, Y ALCANZA: el costo acumulado decide únicamente CUÁNDO
# mirar, nunca QUÉ se verifica. Si un precio se desvía un 20%, el checkpoint
# cae a los US$83 o a los US$120 en vez de a los US$100 y no cambia nada de
# lo verificado. Por eso NO se parsea el `usage` real de cada proveedor:
# serían tres formas distintas de payload en el camino crítico del barrido,
# a cambio de una precisión que esta defensa no necesita.
# PARA DECIDIR PRESUPUESTO, NO USES ESTA TABLA. El 02-10-2026 se midió el
# costo real de `alpha-v1-20260919` desde el `usage` que guarda `raw_item`:
#
#   superficie          estimado   MEDIDO    desvío
#   claude/api           0,1822    0,1879    -3%
#   chatgpt/api          0,0515    0,0434   +19%   (la tabla sobra-estima)
#   gemini/api           0,0076    0,0087   -13%
#   perplexity/api       0,0132    0,0136    -3%   (el proveedor devuelve el costo)
#
# Para decidir CUÁNDO mirar, la estimación alcanza y el párrafo de arriba explica por qué.
# Para decidir CUÁNTO gastar, la diferencia del 19% en chatgpt sí mueve una
# cifra de presupuesto.
#
# AL REMEDIRLO, OJO CON GEMINI: `usage_metadata.candidates_token_count` NO
# incluye el razonamiento, que viene en `thoughts_token_count` aparte y SÍ se
# factura como salida. En esta corrida el razonamiento fue el 58% de la
# salida de Gemini (10,9 M contra 7,9 M visibles): sumar solo `candidates`
# deja la cifra 58% corta. `thinkingBudget: 0` tampoco lo apaga — el
# proveedor responde 200 y cobra igual.
#
# CAPTURA V2 (2026-11-19): las cinco tarifas api se reemplazaron por el costo
# REAL medido con los modelos v2 (gpt-6.2-sol, claude-sonnet-5-5,
# gemini-3.8-flash, perplexity/sonar por la Agent API, AI Mode por SerpApi),
# promedio ponderado por la batería de hoy: categoría (4 preguntas AFP ×
# 220) + marca con búsqueda (44 llamadas × 6.308) + marca sin búsqueda (9 ×
# 1.269). Medición y cálculo:
# `_archivo/segunlaia/captura-v2-preparacion-2026-11-19/reproyeccion.json`.
# Las de septiembre eran claude 0,1822 · chatgpt 0,0515 · ai_mode 0,0150 ·
# gemini 0,0076 · perplexity 0,0132. El TOPE de gasto ya no usa esta tabla
# (corta por costo real, `segunlaia/costo_real.py`): aquí solo dimensiona los
# trozos y cubre las filas sin `usage`.
COSTO_USD_POR_LLAMADA: dict[tuple[str, str], float] = {
    ("claude", "api"): 0.0865,
    ("chatgpt", "api"): 0.0979,
    ("google_ai_mode", "api"): 0.0100,
    ("gemini", "api"): 0.0281,
    # `usage.cost.total_cost` de la propia API de Perplexity.
    ("perplexity", "api"): 0.0052,
    # chatgpt scrapeado vía Apify: FUERA de la rutina por decisión del equipo
    # (142 s por llamada ⇒ 311 de las 487 horas del barrido secuencial, tal
    # como se midió cuando se tomó la decisión; con la batería de tres
    # registros las dos cifras bajan ~15%, la proporción no).
    # Sigue tabulado porque `METHODS=scraped` lo deja invocable para
    # revalidar, y sin precio dispararía checkpoints en el lugar equivocado.
    #
    # ANTES DE USAR LOS 142 s PARA DECIDIR ALGO, LEE LAS NOTAS DE
    # `alpha_job.py` (busca "OJO AL LEER LOS 142 s"). La medición es esa y
    # no se toca, pero acá está sin el contexto que cambia lo que significa,
    # y un número repetido en dos archivos donde solo uno tiene el contexto
    # se lee mal. En corto: los 142 s son de ESE actor corrido de a UNA
    # pregunta por corrida —un defecto del envoltorio de concurrencia,
    # corregido el 2026-09-21— así que son arranque del actor amortizado
    # sobre una sola pregunta, no velocidad de scraping. Con agrupamiento,
    # las 311 horas quedan del orden de 30-55 secuenciales. Ese 30-55 es
    # aritmética derivada de otro actor, no una medición.
    #
    # EL PRECIO DE ABAJO NO CAMBIA. Es por llamada y el agrupamiento no
    # mueve el costo en dólares, solo el reloj: las mismas preguntas se
    # pagan igual repartidas en menos corridas del actor. Los checkpoints
    # por gasto siguen cayendo donde tienen que caer.
    ("chatgpt", "scraped"): 0.0138,
    # Copilot scrapeado vía `apify/microsoft-copilot-search-scraper`, la
    # sexta superficie (2026-09-21). US$ 3,00 por cada 1.000 búsquedas es el
    # precio PUBLICADO del actor, no un gasto medido: la sonda guardó los
    # items del dataset, no el `usageTotalUsd` del run. Es el precio por
    # llamada más barato de la tabla (todas sus preguntas van con búsqueda:
    # scraped no tiene brazo de control).
    #
    # FUERA de la rutina, igual que chatgpt/scraped: `DEFAULT_PLATFORMS` es
    # todo api. Está tabulado porque `METHODS=scraped` lo deja invocable, y
    # sin precio propio caería en COSTO_USD_DESCONOCIDO (0,0550) —
    # 18 veces su costo real, o sea checkpoints en el lugar equivocado.
    ("copilot", "scraped"): 0.0030,
}

#: Costo de una superficie no tabulada. No es 0: una superficie sin precio
#: no puede costar "gratis", porque entonces jamás dispararía un checkpoint.
#: Se usa el promedio del barrido y se avisa por log.
COSTO_USD_DESCONOCIDO = 0.0550


class TopeDeGastoAlcanzado(SystemExit):
    """El costo REAL acumulado de la corrida llegó a `TOPE_GASTO_USD`: el
    barrido se detiene después de persistir y verificar el trozo que lo
    cruzó. Hereda de SystemExit como `CheckpointFailed`: el job termina con el
    mensaje completo y no sigue gastando."""


class CheckpointFailed(SystemExit):
    """Un checkpoint de integridad no cuadró: el barrido se ABORTA.

    Hereda de SystemExit por la misma razón que `AlphaCountMismatch` y
    `SchemaDriftError`: un job que la deja escapar termina con el mensaje
    completo, en vez de seguir gastando sobre datos que ya sabemos malos.
    Advertir y seguir anularía el sentido de pagar por los checkpoints.
    """


def costo_por_llamada(platform: str, method: str) -> float:
    precio = COSTO_USD_POR_LLAMADA.get((platform, method))
    if precio is None:
        log.warning(
            "sin precio tabulado para %s/%s — se usa el promedio del barrido "
            "(%.4f USD/llamada) para decidir cuándo verificar",
            platform, method, COSTO_USD_DESCONOCIDO)
        return COSTO_USD_DESCONOCIDO
    return precio


class AcumuladorDeGasto:
    """Lleva el gasto estimado del barrido y avisa cuando cruza otro
    múltiplo de `UMBRAL_USD`.

    `registrar()` devuelve True exactamente en la llamada en que se cruza un
    umbral nuevo. Si un solo trozo cruza DOS umbrales (trozo grande o precio
    alto), devuelve True una vez: un checkpoint verifica el estado completo
    acumulado, así que correrlo dos veces seguidas solo gastaría consultas
    sin mirar nada nuevo.

    SEGURO ANTE CONCURRENCIA. Con las superficies corriendo en paralelo,
    varios hilos llaman a `registrar()` a la vez. Sin el lock, el
    `total_usd += ...` es read-modify-write y se pierden sumas, y —peor— dos
    hilos pueden leer el mismo `checkpoints_hechos` y devolver True los dos
    (dos checkpoints por el mismo umbral) o ninguno (umbral saltado sin
    verificar). Con el lock, cada umbral dispara exactamente una vez.
    """

    def __init__(self, umbral_usd: float = UMBRAL_USD):
        self.umbral_usd = umbral_usd
        self.total_usd = 0.0
        self.checkpoints_hechos = 0
        self._lock = threading.Lock()

    def registrar(self, platform: str, method: str, n_llamadas: int) -> bool:
        """Suma la ESTIMACIÓN por llamada. El barrido usa `registrar_usd` con
        el costo real (`segunlaia/costo_real.py`); esto queda para quien no
        tenga las filas a mano."""
        return self.registrar_usd(costo_por_llamada(platform, method) * n_llamadas)

    def registrar_usd(self, costo: float) -> bool:
        """Suma un monto en USD (el costo real de un trozo) con la misma regla
        de umbrales que `registrar`."""
        with self._lock:
            self.total_usd += costo
            umbrales_cruzados = int(self.total_usd // self.umbral_usd)
            if umbrales_cruzados > self.checkpoints_hechos:
                self.checkpoints_hechos = umbrales_cruzados
                return True
            return False


# --- Consultas (solo agregación; nunca traen filas) ----------------------

SQL_INTEGRIDAD = """
SELECT
  platform,
  method,
  COUNT(*) AS filas,
  COUNT(DISTINCT response_id) AS response_ids_unicos,
  COUNTIF(reactivo_id IS NULL) AS sin_reactivo_id,
  COUNTIF(registro IS NULL) AS sin_registro,
  COUNTIF(web_search IS NULL) AS sin_web_search,
  COUNTIF(web_search = FALSE AND ARRAY_LENGTH(sources) > 0) AS sin_busqueda_con_fuentes,
  COUNTIF(level = 'category' AND category_id IN UNNEST(@retiradas)) AS filas_retiradas
FROM `{target}`
WHERE run_id = @run_id
GROUP BY platform, method
"""

# Histograma de "cuántos registros distintos tiene cada marca, por
# reactivo". Se agrega DOS veces para no devolver una fila por marca: la
# consulta trae unas pocas decenas de filas, no 427 por superficie.
SQL_REGISTROS = """
SELECT platform, method, reactivo_id, registros_por_marca, COUNT(*) AS marcas
FROM (
  SELECT platform, method, brand_id, reactivo_id,
         COUNT(DISTINCT registro) AS registros_por_marca
  FROM `{target}`
  WHERE run_id = @run_id AND level = 'brand' AND web_search
  GROUP BY platform, method, brand_id, reactivo_id
)
GROUP BY platform, method, reactivo_id, registros_por_marca
"""


def consultar_checkpoint(client, project: str, dataset: str, run_id: str,
                         table: str = "raw_responses",
                         retiradas: tuple[str, ...] = ()) -> tuple[list[dict], list[dict]]:
    """Corre las dos consultas y devuelve sus filas como dicts. Separada de
    la verificación para que los tests no necesiten BigQuery.

    `retiradas`: ids de `categorias_retiradas:`. Sus filas de rubro
    (`level = 'category'`) quedan en `filas_retiradas`: están en la tabla pero
    el universo vigente ya no las pregunta."""
    from google.cloud import bigquery  # lazy: los tests usan un doble

    target = f"{project}.{dataset}.{table}"
    params = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]
    config = bigquery.QueryJobConfig(query_parameters=params)
    config_integridad = bigquery.QueryJobConfig(query_parameters=[
        *params, bigquery.ArrayQueryParameter(
            "retiradas", "STRING", list(retiradas))])
    integridad = [dict(r) for r in
                  client.query(SQL_INTEGRIDAD.format(target=target),
                               job_config=config_integridad).result()]
    registros = [dict(r) for r in
                 client.query(SQL_REGISTROS.format(target=target),
                              job_config=config).result()]
    return integridad, registros


# --- Verificación (pura: recibe las filas ya traídas) --------------------

def verificar_checkpoint(integridad: list[dict], registros: list[dict], *,
                         despachado_por_superficie: dict[tuple[str, str], int],
                         registros_esperados: dict[tuple[str, str], dict[str, dict[int, int]]],
                         gasto_usd: float, numero: int) -> dict:
    """Contrasta lo persistido en BigQuery contra lo despachado. Lanza
    `CheckpointFailed` con superficie y números si algo no cuadra.

    `despachado_por_superficie`: (platform, method) → llamadas despachadas
    hasta ahora. El troceo despacha MARCAS ENTERAS, así que en todo
    checkpoint cada marca persistida está completa y estas igualdades son
    exactas, no aproximaciones con ventana de falso positivo.

    Las filas de rubro de una categoría retirada (`filas_retiradas`) están en
    la tabla pero no se despachan: se descuentan de `filas` antes de comparar.
    Cualquier otra fila que sobre sigue siendo un error.

    `registros_esperados`: (platform, method) → reactivo_id → {n_registros:
    n_marcas}. Derivado de los YAML sobre las marcas ya despachadas.
    """
    problemas: list[str] = []
    por_superficie = {(f["platform"], f["method"]): f for f in integridad}

    for superficie, esperadas in sorted(despachado_por_superficie.items()):
        platform, method = superficie
        etq = f"{platform}/{method}"
        fila = por_superficie.get(superficie)
        if fila is None:
            problemas.append(
                f"{etq}: se despacharon {esperadas} llamadas y BigQuery no "
                f"tiene NINGUNA fila para este run_id")
            continue

        # 1 · Conteo: detección directa de pérdida silenciosa en el MERGE.
        vigentes = fila["filas"] - fila.get("filas_retiradas", 0)
        if vigentes != esperadas:
            diferencia = esperadas - vigentes
            verbo = "faltan" if diferencia > 0 else "sobran"
            problemas.append(
                f"{etq}: despachadas {esperadas}, persistidas {vigentes} "
                f"({verbo} {abs(diferencia)})")

        # 2 · Unicidad: si colisionan, se sabe en el primer checkpoint.
        if fila["response_ids_unicos"] != fila["filas"]:
            colisiones = fila["filas"] - fila["response_ids_unicos"]
            problemas.append(
                f"{etq}: {fila['filas']} filas pero solo "
                f"{fila['response_ids_unicos']} response_id distintos "
                f"({colisiones} colisión/es — el MERGE va a descartar filas)")

        # 4 · Columnas nuevas pobladas en toda fila Alpha.
        for columna in ("reactivo_id", "registro", "web_search"):
            nulos = fila[f"sin_{columna}"]
            if nulos:
                problemas.append(f"{etq}: {nulos} fila(s) con {columna} NULL")

        # 5 · El brazo sin búsqueda de verdad no buscó.
        #
        # SOLO ESTA DIRECCIÓN, a propósito. La inversa ("toda fila con
        # web_search=true debe traer fuentes") NO se implementa: en Gemini
        # la búsqueda va OFRECIDA, no forzada (el SDK google-genai no expone
        # cómo forzar el tool google_search — asimetría declarada en
        # job.py), así que una respuesta sin fuentes es un resultado
        # legítimo. Las tasas reales de citación medidas por el operador en el
        # experimento anterior: 100% en ChatGPT API, 86% en Google AI Mode,
        # 81% en Gemini — y §11.4 muestra un brazo de Google que bajó a 43%.
        # Con la inversa puesta, el barrido abortaría SISTEMÁTICAMENTE en
        # Gemini, con datos buenos, probablemente en el primer checkpoint.
        # Si alguien la ve "incompleta" y la quiere agregar: estos son los
        # números por los que no está.
        #
        # Esta dirección, en cambio, es limpia y no es tautológica: en el
        # camino sin búsqueda los providers fijan sources=[] en duro
        # (api_providers.py). Ruteo correcto ⇒ sin fuentes; ruteo roto ⇒ la
        # tarea cae en un provider con search=True, toma el camino con
        # búsqueda y vuelve con fuentes reales.
        con_fuentes = fila["sin_busqueda_con_fuentes"]
        if con_fuentes:
            problemas.append(
                f"{etq}: {con_fuentes} fila(s) con web_search=false traen "
                f"fuentes citadas — el ruteo del brazo sin búsqueda se rompió "
                f"y se está pagando el control mientras se mide el brazo "
                f"normal dos veces")

    # 3 · Registros completos por marca.
    observados: dict[tuple[str, str], dict[str, dict[int, int]]] = {}
    for fila in registros:
        superficie = (fila["platform"], fila["method"])
        (observados.setdefault(superficie, {})
                   .setdefault(fila["reactivo_id"], {})[fila["registros_por_marca"]]) = fila["marcas"]
    for superficie, esperado_por_reactivo in sorted(registros_esperados.items()):
        platform, method = superficie
        etq = f"{platform}/{method}"
        visto = observados.get(superficie, {})
        for reactivo_id, histograma in sorted(esperado_por_reactivo.items()):
            real = visto.get(reactivo_id, {})
            if real != histograma:
                problemas.append(
                    f"{etq} reactivo {reactivo_id}: registros por marca "
                    f"esperados {dict(sorted(histograma.items()))}, "
                    f"observados {dict(sorted(real.items()))} "
                    f"(clave = cuántos registros distintos tiene una marca, "
                    f"valor = cuántas marcas)")

    resumen = {
        "checkpoint": numero,
        "gasto_usd_estimado": round(gasto_usd, 2),
        "superficies": {
            f"{p}/{m}": {"despachadas": n,
                         "persistidas": por_superficie.get((p, m), {}).get("filas", 0)}
            for (p, m), n in sorted(despachado_por_superficie.items())
        },
    }
    if problemas:
        raise CheckpointFailed(
            f"CHECKPOINT #{numero} FALLIDO (gasto estimado US$ {gasto_usd:.2f}) "
            f"— el barrido se aborta para no seguir gastando sobre datos que "
            f"ya sabemos malos:\n  - " + "\n  - ".join(problemas))
    log.info("checkpoint #%d OK (US$ %.2f estimados): %s",
             numero, gasto_usd, resumen["superficies"])
    return resumen
