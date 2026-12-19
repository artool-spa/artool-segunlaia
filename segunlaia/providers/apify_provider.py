"""Provider 'scraped' vía actores oficiales de Apify.

Forma del dato VERIFICADA contra capturas reales (tests/fixtures/apify/,
sonda 2026-08-28) — no deducida de la documentación:

  chatgpt-search-scraper   {query, text, sources[{id,title,url,section}], queryFanOut[], widgets[]}
  gemini-search-scraper    {query, text, sources[{id,title,url}]}
  google-ai-mode-scraper   {query, text, sources[]}          # sources puede ser []
  perplexity-search-scraper{query, text, sources[{title,url,snippet,...}],
                            citationUrls[], images[], relatedQuestions[]}

Y la sexta superficie, sonda propia (2026-09-21, 5 preguntas reales de
categoría, run SUCCEEDED 5/5, fixture en
tests/fixtures/apify/microsoft-copilot-search-scraper/):

  microsoft-copilot-search-scraper
                           {query, text, sources[{id,title,url,section}],
                            inlineCitations[], tables[]}

`sources` de Copilot tiene la MISMA forma que la de chatgpt-search-scraper,
así que `normalize_sources` la consume sin cambios. `inlineCitations` y
`tables` son campos extra que `parse_item` ignora (llegaron `[]` en los 5
items de la sonda); el payload íntegro igual se conserva en `raw_item`, así
que si mañana traen dato no se perdió, solo no se está leyendo.

OJO CON `sources` EN COPILOT: en la sonda vino [0, 4, 5, 16, 16] — una de
las cinco respondió con texto completo y CERO fuentes. Es propiedad de la
superficie, NO un error, igual que el caso ya documentado de
google-ai-mode. `parse_item` lo conserva como [] y el outcome queda 'ok'.

Los actores solo aceptan `queries` (una por línea) — sin locale/país/proxy
(evidencia: los input schemas de los actores). Por eso este provider exige
locale='none' (regla D6, ya validada en HarvestTask). Copilot la hereda sin
excepción: D6 está escrita por MÉTODO, no por plataforma.
"""
from __future__ import annotations

import json
import logging
import os
import time

from segunlaia.models import HarvestOutcome, HarvestTask, normalize_sources, raw_item_json
from segunlaia.providers.base import (
    HarvestProvider,
    ProviderError,
    validar_particion,
)

log = logging.getLogger("segunlaia.apify_provider")

#: Clave que este provider agrega al `raw_item` con el costo REAL en USD que
#: Apify cobró por la fila (su parte del run, más el de los intentos previos
#: si la fila se reintentó). `costo_real.py` la lee: Apify no informa costo por
#: ítem, y sin esta clave el tope de gasto cae a la tarifa por llamada.
CLAVE_COSTO_APIFY_USD = "_costo_apify_usd"

#: Plataformas cuyas filas VACÍAS se reintentan en un run posterior. Copilot
#: (lofomachines): hay preguntas que vuelven `unavailable`
#: ("RESPONSE_UNAVAILABLE ... Try this question again later", sin texto), y
#: Apify las cobra igual. El mensaje del propio actor pide reintentar.
PLATAFORMAS_REINTENTO_VACIOS = frozenset({"copilot"})

#: Intentos TOTALES por pregunta (el primero incluido) cuando sale vacía.
INTENTOS_VACIOS_POR_OMISION = 2
#: Espera antes de cada run de reintento: "Try this question again later".
ESPERA_REINTENTO_VACIOS_S = 60.0

#: Eventos de cobro de Apify que forman el piso del costo de un run.
_EVENTO_ITEM = "apify-default-dataset-item"
_EVENTO_ARRANQUE = "apify-actor-start"

#: plataforma C1 → actor oficial
ACTOR_BY_PLATFORM = {
    "chatgpt": "apify/chatgpt-search-scraper",
    "gemini": "apify/gemini-search-scraper",
    "perplexity": "apify/perplexity-search-scraper",
    "google_ai_mode": "apify/google-ai-mode-scraper",
    # Sexta superficie (2026-09-21). Es la más barata de las seis
    # (US$ 0,0030 por llamada; ver COSTO_USD_POR_LLAMADA en
    # alpha_checkpoint.py) y NO entra al barrido de rutina, que es todo api.
    "copilot": "apify/microsoft-copilot-search-scraper",
}

#: Actores ALTERNATIVOS que `APIFY_ACTOR_<PLATAFORMA>` puede elegir, por
#: plataforma. Lista cerrada: un id mal escrito aborta al construir, no corre
#: un actor desconocido. Copilot (2026-11-19): el actor oficial devuelve 0
#: items en todos sus builds; `lofomachines/microsoft-copilot-responses-scraper`
#: respondió 4/4 con texto y fuentes, US$ 0,0055 por consulta, ítem con la
#: misma forma {query, text, sources} (medición en
#: `_archivo/segunlaia/captura-v2-preparacion-2026-11-19/copilot_resumen.txt`).
#: Se le pasa SOLO `queries`: su `market` (por omisión en-US) no se fija, para
#: no cambiar la regla D6 (los actores van con locale='none') sin decisión del equipo.
ACTORES_ALTERNATIVOS = {
    "copilot": frozenset({"lofomachines/microsoft-copilot-responses-scraper"}),
}

#: Actores cuyo `queries` es una lista y no un texto con una pregunta por línea.
QUERIES_COMO_LISTA = frozenset({"lofomachines/microsoft-copilot-responses-scraper"})


def parse_item(item: dict) -> tuple[str, list[dict], list[str]]:
    """(answer_text, sources C1, query_fan_out) desde un item crudo de Apify.

    Los 5 actores comparten el núcleo {query, text, sources}; queryFanOut solo
    existe en el actor de ChatGPT. `sources` vacío es legítimo (casos reales
    de google-ai-mode y de copilot) y se conserva como [] — no es error.

    Los campos que un actor trae de más (`inlineCitations`/`tables` en
    copilot, `citationUrls`/`images` en perplexity, `widgets` en chatgpt) se
    ignoran acá y sobreviven en `raw_item`. Se leen POR CLAVE a propósito:
    quien reescriba esto iterando el dict rompe esa propiedad.
    """
    answer_text = (item.get("text") or "").strip()
    sources = normalize_sources(item.get("sources"))
    query_fan_out = [q for q in (item.get("queryFanOut") or []) if q]
    return answer_text, sources, query_fan_out


def outcome_from_item(item: dict, platform_detail: str, provider_run_id: str | None,
                      latency_ms: int | None) -> HarvestOutcome:
    answer_text, sources, fan_out = parse_item(item)
    return HarvestOutcome(
        answer_text=answer_text,
        sources=sources,
        query_fan_out=fan_out,
        status="ok" if answer_text else "empty",
        provider_run_id=provider_run_id,
        latency_ms=latency_ms,
        platform_detail=platform_detail,
        raw_item=raw_item_json(item),
    )


def costo_run_usd(run, n_items: int) -> float | None:
    """USD cobrados por un run de Apify, sin subestimar. None si no hay dato.

    Medido el 2026-11-19: `usage_total_usd` leído justo al terminar el run
    marcó US$ 0,022 y el valor asentado fue US$ 0,033 (6 ítems cobrados, 3 de
    ellos `unavailable`). Por eso se toma el MAYOR de tres cifras:

      1. `usage_total_usd` tal como viene;
      2. eventos cobrados × precio de cada evento (`charged_event_counts` y
         `pricing_info.pricing_per_event`), cuando el actor cobra por evento;
      3. un piso: ítems del dataset × precio del evento por ítem, más el
         arranque. Cada ítem que el actor devuelve se cobra, esté vacío o no,
         así que ese piso vale aunque los contadores del run aún no se
         hayan asentado.
    """
    candidatos: list[float] = []
    usage = getattr(run, "usage_total_usd", None)
    if usage is not None:
        candidatos.append(float(usage))
    precios: dict[str, float] = {}
    por_evento = getattr(getattr(run, "pricing_info", None), "pricing_per_event", None)
    eventos = getattr(por_evento, "actor_charge_events", None) or {}
    for nombre, ev in eventos.items():
        precio = getattr(ev, "event_price_usd", None)
        if precio is not None:
            precios[nombre] = float(precio)
    conteos = getattr(run, "charged_event_counts", None) or {}
    por_eventos = sum(n * precios[e] for e, n in conteos.items() if e in precios)
    if por_eventos:
        candidatos.append(por_eventos)
    if _EVENTO_ITEM in precios:
        candidatos.append(n_items * precios[_EVENTO_ITEM] + precios.get(_EVENTO_ARRANQUE, 0.0))
    return max(candidatos) if candidatos else None


class RunNoExitoso(ProviderError):
    """Un run que terminó FAILED, ABORTED o TIMED-OUT. Lleva lo que Apify
    cobró por él (`costo_usd`): un run fallido paga igual el arranque y los
    ítems que el actor alcanzó a empujar, y ese monto tiene que llegar a las
    filas del lote aunque ninguna tenga respuesta."""

    def __init__(self, mensaje: str, costo_usd: float = 0.0):
        super().__init__(mensaje)
        self.costo_usd = costo_usd


def costo_de_outcome(outcome: HarvestOutcome) -> float:
    """El costo Apify ya anotado en el `raw_item` del outcome (0 si no hay)."""
    if not outcome.raw_item:
        return 0.0
    try:
        valor = json.loads(outcome.raw_item).get(CLAVE_COSTO_APIFY_USD)
    except (ValueError, AttributeError):
        return 0.0
    return float(valor) if isinstance(valor, (int, float)) else 0.0


def anotar_costo(outcome: HarvestOutcome, usd: float) -> None:
    """Escribe `usd` como costo Apify del outcome, en su `raw_item`."""
    if usd <= 0:
        return
    try:
        crudo = json.loads(outcome.raw_item) if outcome.raw_item else {}
    except ValueError:
        return
    if not isinstance(crudo, dict):
        return
    crudo[CLAVE_COSTO_APIFY_USD] = round(usd, 6)
    outcome.raw_item = raw_item_json(crudo)


def repartir_costo(outcomes: list[HarvestOutcome], usd: float) -> None:
    """Suma `usd` en partes iguales al costo Apify de cada outcome. Al de
    una fila sin `raw_item` (un error) le crea uno con solo el costo, para
    que el monto quede persistido con la fila."""
    if usd <= 0 or not outcomes:
        return
    parte = usd / len(outcomes)
    for outcome in outcomes:
        anotar_costo(outcome, costo_de_outcome(outcome) + parte)


def split_unique_batch_indices(
    tasks: list[HarvestTask], max_size: int = 25,
) -> list[list[int]]:
    """La regla de agrupamiento de Apify, expresada como una partición de las
    POSICIONES de `tasks`.

    Unicidad: el input del actor es "una query por línea" y los items vuelven
    keyed por texto de query — dos líneas idénticas (mismo prompt, distinto
    run_index) serían indistinguibles al mapear de vuelta.
    Tamaño: acota el costo de un run de actor perdido (timeout/falla) — a 25
    queries, un batch fallido cuesta como máximo ~USD 0.33 de resultados
    parciales ya cobrados, no la plataforma completa.

    POR POSICIÓN Y NO POR TAREA (2026-09-21): es la forma que pide
    `HarvestProvider.agrupar`, y además hace estructural el pareo
    entrada↔salida. La versión anterior devolvía sublistas de tareas y
    `harvest` las volvía a ubicar con `tasks.index(task)`, que encuentra la
    PRIMERA tarea igual: dos tareas idénticas colapsaban al mismo índice y
    el resultado era un `KeyError` a mitad de un trozo ya pagado. El
    agrupamiento greedy (llenar el primer batch que acepte la tarea) se
    conserva tal cual.
    """
    batches: list[list[int]] = []
    for i, task in enumerate(tasks):
        placed = False
        for batch in batches:
            if len(batch) < max_size and all(
                tasks[j].prompt_text != task.prompt_text for j in batch
            ):
                batch.append(i)
                placed = True
                break
        if not placed:
            batches.append([i])
    return batches


def split_unique_batches(
    tasks: list[HarvestTask], max_size: int = 25,
) -> list[list[HarvestTask]]:
    """Igual que `split_unique_batch_indices`, pero materializando las
    tareas. Se conserva porque expresa la regla de forma legible y es lo que
    fijan los tests de la regla; el camino de producción usa la versión por
    índice."""
    return [[tasks[i] for i in grupo]
            for grupo in split_unique_batch_indices(tasks, max_size)]


class ApifyProvider(HarvestProvider):
    method = "scraped"

    #: reintentos POR BATCH (spec: backoff hasta 3 veces). El reintento vive
    #: acá y no en el runner para no re-correr batches ya exitosos de la
    #: misma plataforma (cada re-corrida de actor cobra de nuevo).
    MAX_BATCH_ATTEMPTS = 3
    BACKOFF_BASE_S = 5.0

    def __init__(self, platform: str, token: str, timeout_s: int = 3600,
                 max_batch_size: int = 25, sleep=time.sleep,
                 build: str | None = None, actor: str | None = None,
                 max_intentos_vacios: int | None = None,
                 espera_reintento_vacios_s: float = ESPERA_REINTENTO_VACIOS_S):
        if platform not in ACTOR_BY_PLATFORM:
            raise ValueError(f"Sin actor oficial para plataforma: {platform}")
        if actor is not None and actor not in ACTORES_ALTERNATIVOS.get(platform, ()):
            raise ValueError(
                f"Actor {actor!r} no está entre los alternativos de {platform}: "
                f"{sorted(ACTORES_ALTERNATIVOS.get(platform, ()))}")
        from apify_client import ApifyClient  # lazy: tests no requieren red ni cliente

        self.platform = platform
        self.actor_id = actor or ACTOR_BY_PLATFORM[platform]
        self._client = ApifyClient(token)
        self._timeout_s = timeout_s
        self._max_batch_size = max_batch_size
        self._sleep = sleep
        # Build fijado del actor (p. ej. '0.0.88'). None = el build por
        # defecto del actor, que su autor mueve sin aviso (Copilot estaba en
        # 0.0.52 en septiembre y en 0.0.92 el 2026-11-18; 0.0.52 ya no
        # existe). Fijarlo hace reproducible la corrida, pero no arregla una
        # caída del lado del actor: el 2026-11-18 los builds 0.0.88, 0.0.92
        # y 0.99.349 devolvieron cero items con "400 Bad Request — This
        # dataset does not support collection" en el log. `platform_detail`
        # registra el build que corrió de verdad, fijado o no.
        self._build = build
        # Intentos totales por pregunta que sale vacía (solo plataformas de
        # `PLATAFORMAS_REINTENTO_VACIOS`). 1 = sin reintento. Configurable
        # por argumento o por APIFY_MAX_INTENTOS_VACIOS.
        if max_intentos_vacios is None:
            crudo = (os.environ.get("APIFY_MAX_INTENTOS_VACIOS") or "").strip()
            try:
                max_intentos_vacios = int(crudo) if crudo else INTENTOS_VACIOS_POR_OMISION
            except ValueError:
                raise ValueError(
                    f"APIFY_MAX_INTENTOS_VACIOS={crudo!r} no es un entero >= 1") from None
        if max_intentos_vacios < 1:
            raise ValueError(f"max_intentos_vacios debe ser >= 1, llegó {max_intentos_vacios}")
        self._max_intentos_vacios = max_intentos_vacios
        self._espera_vacios_s = espera_reintento_vacios_s

    def agrupar(self, tasks: list[HarvestTask]) -> list[list[int]]:
        """Este provider SÍ agrupa: un run del actor lleva hasta
        `max_batch_size` queries, sin repetir texto.

        Declararlo es lo que permite que el envoltorio de concurrencia
        (`ProviderConcurrente`) le entregue lotes en vez de tareas sueltas.
        Sin esto el agrupamiento existía pero nunca se ejercía: el
        envoltorio llamaba de a una y cada pregunta pagaba un arranque
        completo del actor (medido 2026-09-21: 220 corridas para 220
        preguntas, mediana 95 s).
        """
        return split_unique_batch_indices(tasks, self._max_batch_size)

    def harvest(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        """Un outcome por tarea, EN EL ORDEN DE ENTRADA.

        El agrupamiento reordena (empaqueta codiciosamente), así que los
        resultados se devuelven a su posición original en vez de
        concatenarse. Se hace por índice: la versión anterior usaba
        `tasks.index(task)` y colapsaba dos tareas iguales en la misma
        posición.
        """
        self.validate_tasks(tasks)
        grupos = self.agrupar(tasks)
        validar_particion(grupos, len(tasks))
        outcomes: list[HarvestOutcome | None] = [None] * len(tasks)
        for grupo in grupos:
            batch = [tasks[i] for i in grupo]
            for posicion, outcome in zip(grupo, self._run_batch_with_retries(batch)):
                outcomes[posicion] = outcome
        if self.platform in PLATAFORMAS_REINTENTO_VACIOS:
            self._reintentar_vacios(tasks, outcomes)
        return outcomes

    def _reintentar_vacios(self, tasks: list[HarvestTask],
                           outcomes: list[HarvestOutcome | None]) -> None:
        """Re-corre, en un run POSTERIOR, las preguntas que salieron vacías.

        Un item `unavailable` del actor llega como status='empty' (sin
        texto) y se cobra. Se espera `_espera_vacios_s` antes de cada ronda
        ("Try this question again later"), y cada ronda es un run nuevo del
        actor, no un reintento inmediato. Hasta `_max_intentos_vacios`
        intentos por pregunta contando el primero. Si sigue vacía, queda
        'empty' como antes. El costo de cada intento se suma en el
        `raw_item` de la fila (el tope de gasto lo lee de ahí).
        """
        for intento in range(2, self._max_intentos_vacios + 1):
            pendientes = [i for i, o in enumerate(outcomes) if o.status == "empty"]
            if not pendientes:
                return
            log.info("%s: %d preguntas vacías, intento %d de %d",
                     self.platform, len(pendientes), intento, self._max_intentos_vacios)
            self._sleep(self._espera_vacios_s)
            sub = [tasks[i] for i in pendientes]
            grupos = self.agrupar(sub)
            validar_particion(grupos, len(sub))
            for grupo in grupos:
                nuevos = self._run_batch_with_retries([sub[j] for j in grupo])
                for j, nuevo in zip(grupo, nuevos):
                    i = pendientes[j]
                    previo = outcomes[i]
                    gastado = costo_de_outcome(previo) + costo_de_outcome(nuevo)
                    # Un reintento que falla (error) no reemplaza al vacío
                    # real que ya teníamos.
                    elegido = previo if nuevo.status == "error" else nuevo
                    anotar_costo(elegido, gastado)
                    outcomes[i] = elegido

    def _run_batch_with_retries(self, batch: list[HarvestTask]) -> list[HarvestOutcome]:
        """Backoff ×3 por batch; agotados los intentos, el batch queda con
        outcomes status='error' (nunca excepción hacia arriba: los demás
        batches de la plataforma continúan).

        Lo que cobraron los intentos fallidos (`RunNoExitoso.costo_usd`) se
        reparte entre las filas del lote: las del intento exitoso, o las de
        error si no hubo ninguno. Sin eso, un lote que falla sus tres
        intentos pagaba tres runs y sus filas costaban cero."""
        last_error: Exception | None = None
        pagado_en_fallidos = 0.0
        for attempt in range(1, self.MAX_BATCH_ATTEMPTS + 1):
            try:
                outcomes = self._run_batch(batch)
            except ProviderError as exc:
                last_error = exc
                pagado_en_fallidos += getattr(exc, "costo_usd", 0.0)
                if attempt < self.MAX_BATCH_ATTEMPTS:
                    self._sleep(self.BACKOFF_BASE_S * (2 ** (attempt - 1)))
                continue
            repartir_costo(outcomes, pagado_en_fallidos)
            return outcomes
        message = (f"batch agotó {self.MAX_BATCH_ATTEMPTS} intentos: {last_error}")
        outcomes = [HarvestOutcome(status="error", error_message=message)
                    for _ in batch]
        repartir_costo(outcomes, pagado_en_fallidos)
        return outcomes

    def _costo_de_run_fallido(self, run) -> float:
        """Lo que Apify cobró por un run no exitoso. Los ítems que el actor
        alcanzó a empujar al dataset fijan el piso (`costo_run_usd`); si el
        dataset no se puede leer, el piso es solo el arranque. Leer el
        dataset no tiene costo."""
        try:
            n_items = sum(1 for _ in self._client.dataset(
                run.default_dataset_id).iterate_items())
        except Exception as exc:  # noqa: BLE001 — el run ya falló; no se tapa con otro error
            log.warning("no se pudo leer el dataset del run fallido %s: %s",
                        getattr(run, "id", None), exc)
            n_items = 0
        return costo_run_usd(run, n_items) or 0.0

    def _run_batch(self, batch: list[HarvestTask]) -> list[HarvestOutcome]:
        # Firma verificada contra apify-client 3.1.3 (modelo Run pydantic,
        # snake_case; status es str; run_timeout/wait_duration son timedelta).
        # La v2 usaba dicts y timeout_secs — NO retroceder sin re-verificar.
        from datetime import timedelta
        from decimal import Decimal

        preguntas = [t.prompt_text for t in batch]
        queries = preguntas if self.actor_id in QUERIES_COMO_LISTA else "\n".join(preguntas)
        started = time.monotonic()
        run = self._client.actor(self.actor_id).call(
            run_input={"queries": queries},
            build=self._build,
            run_timeout=timedelta(seconds=self._timeout_s),
            # Cinturón de presupuesto: aborta el run si supera USD 1
            # (un batch de 25 queries cuesta ≤ ~0.33 en tier BRONZE).
            max_total_charge_usd=Decimal("1"),
            # Sin streaming de logs del actor (ruido en Cloud Logging).
            logger=None,
        )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if run is None or run.status != "SUCCEEDED":
            raise RunNoExitoso(
                f"Run de {self.actor_id} no exitoso: "
                f"status={run.status if run else None}, "
                f"run_id={run.id if run else None}",
                costo_usd=self._costo_de_run_fallido(run) if run is not None else 0.0,
            )
        platform_detail = f"{self.actor_id}@{run.build_number or '?'}"
        run_id = run.id
        items = list(self._client.dataset(run.default_dataset_id).iterate_items())
        by_query = {item.get("query"): item for item in items}

        # Costo real del run, repartido en partes iguales entre sus filas.
        costo_run = costo_run_usd(run, len(items))
        parte_usd = (costo_run / len(batch)) if costo_run else 0.0

        outcomes: list[HarvestOutcome] = []
        for task in batch:
            item = by_query.get(task.prompt_text)
            if item is None:
                # El actor loguea las queries fallidas aparte: sin item = falla
                # de esa query. Se registra, nunca se descarta en silencio.
                outcomes.append(HarvestOutcome(
                    status="error",
                    error_message=(
                        f"El run {run_id} de {self.actor_id} no devolvió item "
                        f"para la query (falla del lado del actor)"
                    ),
                    provider_run_id=run_id,
                    latency_ms=elapsed_ms,
                    platform_detail=platform_detail,
                ))
            else:
                outcomes.append(outcome_from_item(
                    item, platform_detail, run_id, elapsed_ms,
                ))
            anotar_costo(outcomes[-1], parte_usd)
        return outcomes
