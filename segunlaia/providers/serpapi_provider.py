"""Provider 'api' para Google AI Mode vía SerpApi — Experimento Lente de
Audiencia (hallazgo en docs/FUNDAMENTOS.md §9).

POR QUÉ SerpApi Y NO APIFY PARA google_ai_mode EN ESTE EXPERIMENTO:
  - El actor oficial de Apify (`apify/google-ai-mode-scraper`, ya usado por
    `ApifyProvider`) no soporta multiturno: sus items solo traen
    `query`/`text`/`sources`, sin noción de conversación ni token de
    continuación.
  - El wrapper de comunidad `khadinakbar/google-ai-mode-scraper` (también
    sobre Apify) SÍ declara multiturno (`followUpQueries`, `conversationId`,
    `turn`) pero es un wrapper sobre SerpApi, v0.1, 1 usuario, 0% de runs
    exitosos según el store y 12,5× el precio del actor oficial — se
    descarta como camino de producción.
  - SerpApi expone el engine `google_ai_mode` de primera clase:
    `continuable=true` devuelve un `subsequent_request_token` que se
    reenvía junto al siguiente `q` para continuar la MISMA conversación real
    de Google AI Mode — **CONFIRMADO CONTRA LLAMADA REAL** (2026-09-12,
    3 llamadas/3 créditos): el token del turno 1
    reapareció como `search_parameters.subsequent_request_token` del turno 2
    en la respuesta real, y `gl`/`hl`/`location_requested`/`location_used`
    quedaron IDÉNTICOS entre ambos turnos — la preocupación de la especificación (que
    la continuación cayera a un default) NO se materializó. Los tests usan
    ejemplos escritos a mano con esa forma
    (`tests/fixtures/api/google_ai_mode/*.ejemplo.json`). El wrapper `khadinakbar` se descartó también con dato propio
    (2026-09-12): el actor devolvió
    HTTP 400 al intentar siquiera iniciar el run, sin llegar a ejecutarlo —
    coincide con el 0% de corridas exitosas del store, ahora con evidencia
    propia y no solo la estadística ajena.

DECISIÓN DE DISEÑO — `method`: esta clase declara **method='api'**, NO
'scraped', aunque conceptualmente "scrapea" la superficie de AI Mode. A
diferencia de los actores de Apify (regla D6, `segunlaia/models.py`: "los
actores de Apify no exponen configuración de locale/país/proxy" ⇒
`method='scraped'` EXIGE `locale='none'`), SerpApi SÍ expone `gl`/`hl`/
`location` configurables — es la característica que este mismo spike tiene
que verificar que sobrevive a la continuación multiturno ("cuidados
técnicos"). Declarar `method='scraped'` habría chocado con D6 y habría
obligado a `locale='none'` justo en el caso que hay que probar con
`locale='cl'`. `platform='google_ai_mode'` se mantiene igual — en BigQuery
(C1), las filas de este provider conviven con las de `ApifyProvider` bajo el
mismo `platform` pero `method` distinto: `(google_ai_mode, scraped)` = vía
Apify (batería normal), `(google_ai_mode, api)` = vía SerpApi (este
experimento). Cero cambio de enum en C1 (`METHODS`/`PLATFORMS` sin tocar).
Esta es una decisión de diseño mía, no una interpretación literal de un
contrato ya cerrado — reportada al operador explícitamente (no una re-litigación
silenciosa de C1).

LOCALIZACIÓN CHILE (`GL_CHILE`/`HL_CHILE`/`LOCATION_CHILE` abajo): valores
tomados de la convención de location de SerpApi para Google Search/Ads
(mismo servicio, mismo canonicalizer de `location`) — **VERIFICADO CONTRA
LLAMADA REAL** (2026-09-12): `google_ai_mode` acepta `gl='cl'`,
`hl='es-419'` y `location='Santiago, Santiago Metropolitan Region, Chile'`
sin error, y los ecoa en la respuesta bajo `search_parameters.gl`/`.hl`/
**`.location_requested`/`.location_used`** — NO bajo una clave `location`
plana (hallazgo real: `location_used` normaliza las comas sin espacio,
`"Santiago,Santiago Metropolitan Region,Chile"`, distinto byte a byte del
`location_requested` que se envió, pero semánticamente la misma ubicación).
`hl='es-419'` (español latinoamericano) fue aceptado tal cual, sin caer a
`'es'` a secas.

`uule` (visible en `search_metadata.google_ai_mode_url` de las capturas
reales): SerpApi traduce `location` a un parámetro `uule` codificado en la
URL real que arma contra Google — confirma que `location` sí se propaga
hasta la consulta real a Google, no solo hasta el nivel de SerpApi.

MULTITURNO (A2b): `harvest()` agrupa las tareas del batch por
`conversation_id` (C8, `segunlaia/models.py`). Una tarea sin
`conversation_id` es un turno único e independiente: 1 llamada,
`continuable=true`, sin `subsequent_request_token` de entrada. Una
conversación de 2 turnos hace 2 llamadas SECUENCIALES, en orden de
`turn_index`: la del turno 1 (inducción, sin pregunta) captura el
`subsequent_request_token` de su respuesta; la del turno 2 (pregunta
invariante) lo reenvía **junto con los MISMOS `gl`/`hl`/`location` del turno
1** — nunca se recalculan por turno (advertencia explícita de SerpApi citada
en la especificación: reutilizar los mismos valores de localización al usar el
token). El turno 1 de una conversación de 2 turnos se marca `status=
'induction'` cuando responde `ok` (se persiste, nunca entra al
scoring) — un turno 1 que falla queda `status='error'` de verdad, visible
para reintento, nunca enmascarado como inducción.

`no_cache=true` SIEMPRE, en cada llamada, sin excepción (invariante
dura — una respuesta cacheada por el proveedor rompe el supuesto de
corridas independientes y contamina el piso de ruido).

MODELO SERVIDO: la doc pública de SerpApi para este engine (consultada
2026-09-12) NO documenta un campo que identifique el modelo detrás de AI
Mode (a diferencia de los 4 `*ApiProvider`, que sí tienen un campo tipado en
su SDK respectivo — ver api_providers.py). Regla 7 del spec (§6): "se
registra el modelo que respondió, no el que se pidió; donde el motor no lo
expone, se registra como no resuelto en lugar de asumir". Por eso
`platform_detail` queda en la constante `PLATFORM_DETAIL` ('serpapi/
google_ai_mode', SIN número de versión de modelo) — NO se asume "Gemini 3.5
Flash" (mención informal de la especificación) hasta que una respuesta real confirme
si ese dato vive en algún campo del payload.

FORMA REAL DEL PAYLOAD (2026-09-12, 3 capturas reales: turno único y los dos
turnos de una conversación; los tests usan ejemplos escritos a mano con la
misma forma en `tests/fixtures/api/google_ai_mode/`):

  - `reconstructed_markdown` SIEMPRE vino poblado en las 3 capturas reales
    (incluida la del turno de inducción, que no tiene pregunta) — sigue
    siendo la fuente preferida de `answer_text` (ver `_answer_from`).
  - `text_blocks[].type` incluye `'paragraph'`, `'heading'` Y **`'list'`**
    (no documentado por la doc pública consultada) — un bloque `'list'` NO
    tiene `snippet` de nivel superior, sino un array `list` de
    `{snippet, ...}`, y ese array puede a su vez anidar OTRO `list` (visto
    en la captura real de Sodimac: "Formatos de Tienda:" con 3 sub-ítems
    anidados). El fallback de `_answer_from` (para cuando falte
    `reconstructed_markdown`, caso no observado todavía) se escribió
    recursivo para tolerar esto — no se pudo ejercitar contra una llamada
    real porque `reconstructed_markdown` estuvo presente en las 3.
  - `references` puede estar AUSENTE del payload entero (no `[]`) cuando la
    respuesta no cita nada — visto en la captura real del turno de
    inducción (A2b, sin pregunta). `_sources_from` ya lo tolera
    (`data.get("references") or []`).
  - `references[].index` es **0-based** en la captura real (`0,1,2,3...`),
    no 1-based — este provider no lo usa (normalize_sources asigna su
    propia `position` 1-based), así que no hay bug, pero se documenta para
    quien lea `raw_item` directamente.
  - `search_parameters` del turno 2 (continuación) NO repite `device`
    aparte de lo ya visto en el turno 1 — sin impacto, no es un campo que
    este provider dependa.
  - Ningún campo de la respuesta identifica el modelo servido (confirma la
    sección MODELO SERVIDO de arriba con dato real, no solo con la doc).
  - `no_cache` no se observa ecoado en `search_parameters` de ninguna
    captura — su efecto (forzar un fetch fresco en vez de cache) no es
    verificable DESDE la forma de la respuesta; se confía en que SerpApi
    honra el parámetro tal como lo documenta (mismo tipo de supuesto no
    verificable que ya acepta el proyecto para otros parámetros de
    proveedor sin eco en la respuesta).

CI NUNCA llama a SerpApi — los fixtures grabados en
`tests/fixtures/api/google_ai_mode/` son la única fuente para los tests de
este módulo (regla firme del proyecto, sin excepción para este experimento).
Los casos de error/vacío siguen sintéticos (`error.synthetic.json`,
`vacio.synthetic.json`) — no se observaron en las 3 llamadas reales del
spike (todas `status='ok'`/`'induction'`).
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import replace

from segunlaia.models import HarvestOutcome, HarvestTask, normalize_sources
from segunlaia.providers.base import HarvestProvider, ProviderError

SEARCH_URL = "https://serpapi.com/search"

# --- Redacción de api_key en logs (hallazgo real de producción, 2026-09-12) ---
#
# SerpApi documenta la autenticación SOLO por query param (`?api_key=...`)
# — confirmado contra su doc pública, no hay alternativa por header. `httpx`
# loguea a nivel INFO la URL completa de cada request
# (`"HTTP Request: %s %s ..."`, con `request.url` como argumento — un
# objeto `httpx.URL`, no un string, así que un filtro que solo mire
# strings no lo agarra) — eso significa que la key queda en texto plano en
# cualquier log de esta app en cuanto se usa este provider: en un archivo
# local (como lo encontró el operador en la corrida real) o, peor, en Cloud
# Logging de GCP de forma indefinida.
#
# Fix: un `logging.Filter` que redacta CUALQUIER `api_key=...` que aparezca
# en un log record de los loggers `httpx`/`httpcore`, sin importar el nivel
# configurado — el operador pidió explícitamente que NO dependiera de bajar el nivel
# a WARNING ("no basta si alguien sube el nivel"). Se instala como efecto
# de import de este módulo: en cuanto algo importa `SerpApiProvider`, la
# redacción queda activa para el resto del proceso.
_API_KEY_PATTERN = re.compile(r"(api_key=)[^&\s\"'>]+")


def _redact_api_key(value: object) -> object:
    """Si la representación en texto de `value` contiene 'api_key=', la
    redacta y devuelve un STRING (no el objeto original — un `httpx.URL`
    redactado ya no es válido como URL, pero para logging alcanza con el
    texto). Si no la contiene, devuelve `value` intacto."""
    text = str(value)
    if "api_key=" not in text:
        return value
    return _API_KEY_PATTERN.sub(r"\1***REDACTED***", text)


class _RedactApiKeyFilter(logging.Filter):
    """Nunca deja pasar un log record con `api_key=...` en claro, sea cual
    sea `record.msg`/`record.args` y sea cual sea el nivel del logger —
    un `Filter` corre SIEMPRE que el record llega al handler, no depende
    de comparar el nivel configurado."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and "api_key=" in record.msg:
            record.msg = _API_KEY_PATTERN.sub(r"\1***REDACTED***", record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: _redact_api_key(v) for k, v in record.args.items()}
            else:
                record.args = tuple(_redact_api_key(a) for a in record.args)
        return True


def _install_api_key_redaction() -> None:
    """Idempotente: seguro de llamar más de una vez (ej. si el módulo se
    reimporta) — no agrega el filtro dos veces al mismo logger.

    `httpx2` (2026-09-12, hallazgo del cuelgue de OpenAI — ver
    segunlaia/watchdog.py): el SDK `openai` 3.6.0 usa `httpx2` como
    transporte interno, con el MISMO patrón de logging que `httpx`
    (`logger = logging.getLogger("httpx2")`, confirmado leyendo el código
    fuente instalado — nombre plano, no depende de `__name__`, así que un
    filtro en ese logger exacto SÍ aplica, sin problema de propagación).
    OpenAI/Anthropic no autentican por query param, así que esto no es un
    fix de exposición de key como el de SerpApi — es la misma defensa
    aplicada por consistencia, ahora que se sabe que ese logger existe."""
    for name in ("httpx", "httpcore", "httpx2"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, _RedactApiKeyFilter) for f in logger.filters):
            logger.addFilter(_RedactApiKeyFilter())


_install_api_key_redaction()

# Localización Chile — ver docstring del módulo ("LOCALIZACIÓN CHILE"):
# verificado contra 3 llamadas reales (2026-09-12).
GL_CHILE = "cl"
HL_CHILE = "es-419"
LOCATION_CHILE = "Santiago, Santiago Metropolitan Region, Chile"

# Regla 7 del spec (§6): modelo servido "no resuelto" en vez de asumido — ver
# docstring del módulo ("MODELO SERVIDO").
PLATFORM_DETAIL = "serpapi/google_ai_mode"


def _flatten_text_block(block: dict) -> list[str]:
    """Un bloque de `text_blocks` es `'paragraph'`/`'heading'` (solo
    `snippet` de nivel superior), `'list'` (sin `snippet` propio, un array
    `list` de sub-bloques), o AMBOS a la vez: un sub-ítem puede traer
    `snippet` Y un `list` anidado en el MISMO objeto — visto en captura
    real, el bloque "Formatos de Tienda:" de Sodimac trae su propio
    `snippet` ("Formatos de Tienda:") y además un `list` con 3 sub-ítems.
    Por eso `snippet` y `list` NO son mutuamente excluyentes acá: se
    incluye el propio `snippet` (si lo hay) Y se recurre al `list` anidado
    (si lo hay), a cualquier profundidad."""
    parts: list[str] = []
    snippet = block.get("snippet")
    if snippet:
        parts.append(snippet)
    for sub in block.get("list") or []:
        parts.extend(_flatten_text_block(sub))
    return parts


def _answer_from(data: dict) -> str:
    """`reconstructed_markdown` es la fuente preferida — en las 3 capturas
    reales del spike (2026-09-12) vino SIEMPRE poblado, incluso en el
    turno de inducción sin pregunta. El fallback a `text_blocks` (para
    cuando falte, caso no observado todavía) usa `_flatten_text_block` para
    tolerar bloques `'list'` anidados — confirmado que existen en la forma
    real, aunque este camino específico no se pudo ejercitar contra una
    llamada real porque `reconstructed_markdown` siempre estuvo presente.

    Del markdown se guarda la respuesta **sin el bloque de fuentes**
    (`\n### References\n` hasta el final: las fuentes viajan en `sources`)
    y con el link real «Sitio web» de cada tarjeta de lugar en vez del
    redirector de Google: SerpApi no trae el título de la tarjeta y ese link
    es lo único que dice de qué lugar se trata
    (`segunlaia.scoring.ai_mode.respuesta_de_captura`)."""
    from segunlaia.scoring.ai_mode import respuesta_de_captura

    markdown = (data.get("reconstructed_markdown") or "").strip()
    if markdown:
        return respuesta_de_captura(markdown, data)
    blocks = data.get("text_blocks") or []
    parts = [p for b in blocks for p in _flatten_text_block(b)]
    return "\n\n".join(parts).strip()


def _sources_from(data: dict) -> list[dict]:
    """`references[].link` → `url` (normalize_sources espera esa clave;
    `references[].link` es el nombre real del campo, confirmado contra
    captura real). `references` puede estar AUSENTE del payload entero
    (no `[]`) cuando la respuesta no cita nada — visto en la captura real
    del turno de inducción de A2b; `data.get(...) or []` ya lo tolera.

    Desde noviembre de 2026 `link` puede llegar como redirector de Google
    (`google.com/goto?url=<token cifrado>`). Ahí el dominio sale del ícono
    (`source_icon`, `faviconV2?url=<sitio>`): se pasa como `icono` y
    `redirectores.dominio_de_fuente` lo usa solo para URLs envueltas; para
    links directos el dominio sigue saliendo de la URL. `url` se guarda tal
    como vino: la página exacta, si se pide, se resuelve después
    (`redirectores.resolver_jornada`, opcional)."""
    refs = data.get("references") or []
    raw = [{"title": r.get("title"), "url": r.get("link"),
            "icono": r.get("source_icon")} for r in refs]
    return normalize_sources(raw)


class SerpApiProvider(HarvestProvider):
    """method='api', platform='google_ai_mode' — ver docstring del módulo
    para la justificación de esta combinación."""

    platform = "google_ai_mode"
    method = "api"

    def __init__(self, api_key: str, timeout_s: int = 120, http_client=None):
        self.api_key = api_key
        self._timeout_s = timeout_s
        self._http = http_client  # inyectable en tests; lazy si None

    def _client(self):
        if self._http is None:
            import httpx  # lazy: los tests no requieren red

            self._http = httpx.Client(timeout=self._timeout_s)
        return self._http

    def harvest(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        self.validate_tasks(tasks)
        outcomes: list[HarvestOutcome | None] = [None] * len(tasks)

        # Agrupar por conversation_id (C8): turnos de una MISMA
        # conversación se procesan en orden y comparten el
        # subsequent_request_token; sin conversation_id, turno único e
        # independiente (paralelizable en espíritu, aunque acá se hace
        # secuencial por simplicidad — igual que los demás *ApiProvider).
        groups: dict[str, list[int]] = {}
        standalone: list[int] = []
        for i, t in enumerate(tasks):
            if t.conversation_id:
                groups.setdefault(t.conversation_id, []).append(i)
            else:
                standalone.append(i)

        for i in standalone:
            outcome, _next_token = self._call(tasks[i], token=None)
            outcomes[i] = outcome

        for _conv_id, idxs in groups.items():
            idxs_sorted = sorted(idxs, key=lambda i: tasks[i].turn_index or 1)
            token: str | None = None
            for i in idxs_sorted:
                task = tasks[i]
                outcome, token = self._call(task, token=token)
                # Turno de inducción (A2b): turno 1 de una
                # conversación de 2, con respuesta ok, se excluye del
                # scoring marcándolo 'induction' — un turno 1 que llegó con
                # status='error' de verdad NUNCA se enmascara (visibilidad
                # de fallos intacta para el runner/reintentos).
                if (task.turn_count == 2 and (task.turn_index or 1) == 1
                        and outcome.status == "ok"):
                    outcome = replace(outcome, status="induction")
                outcomes[i] = outcome

        return outcomes  # type: ignore[return-value]

    def _call(self, task: HarvestTask, token: str | None) -> tuple[HarvestOutcome, str | None]:
        params: dict = {
            "engine": "google_ai_mode",
            "api_key": self.api_key,
            "q": task.prompt_text,
            "no_cache": "true",     # invariante dura — SIEMPRE.
            "continuable": "true",
        }
        if token:
            params["subsequent_request_token"] = token
        if task.locale == "cl":
            # MISMOS gl/hl/location en cada turno, incluida la continuación
            # — advertencia explícita de SerpApi citada en la especificación: no se
            # recalculan por turno.
            params["gl"] = GL_CHILE
            params["hl"] = HL_CHILE
            params["location"] = LOCATION_CHILE
        elif task.locale != "none":
            raise ValueError(
                f"SerpApiProvider no soporta locale={task.locale!r} "
                f"(solo 'cl' o 'none')"
            )

        started = time.monotonic()
        try:
            resp = self._client().get(SEARCH_URL, params=params)
        except Exception as exc:  # error de red/HTTP: reintentable
            raise ProviderError(f"serpapi/google_ai_mode: {exc}") from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)

        if resp.status_code != 200:
            raise ProviderError(
                f"SerpApi HTTP {resp.status_code}: {resp.text[:300]}"
            )
        data = resp.json()
        raw_item = json.dumps(data, ensure_ascii=False)

        error = data.get("error")
        if error:
            return HarvestOutcome(
                status="error",
                error_message=str(error),
                latency_ms=elapsed_ms,
                platform_detail=PLATFORM_DETAIL,
                raw_item=raw_item,
            ), None

        answer = _answer_from(data)
        outcome = HarvestOutcome(
            answer_text=answer,
            sources=_sources_from(data),
            status="ok" if answer else "empty",
            latency_ms=elapsed_ms,
            platform_detail=PLATFORM_DETAIL,
            raw_item=raw_item,
        )
        return outcome, data.get("subsequent_request_token")
