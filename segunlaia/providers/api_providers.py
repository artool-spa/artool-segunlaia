"""Providers 'api': OpenAI, Anthropic, Google y Perplexity.

CONFIGURABILIDAD DE LOCALE POR PROVEEDOR (a diferencia de los actores de
Apify, acá el locale SÍ es configurable en 3 de 4):

  chatgpt / OpenAI      SÍ — `user_location {type: approximate, country: CL}` en el web_search tool
  claude / Anthropic    SÍ — `user_location {type: approximate, ...}` en web_search_20260209
  perplexity / Agent    SÍ — `tools[web_search].user_location {country: CL}`
  gemini / Google       NO — el grounding con Google Search no expone ubicación del usuario
                             (GeminiApiProvider rechaza locale='cl')

MODELOS. **La medición publicada no usa los valores por omisión de este
módulo.** La captura vigente (`alpha_job.py`) fija sus modelos en
`alpha_job.MODELOS_CAPTURA_V2` (gpt-6.2-sol, claude-sonnet-5-5,
gemini-3.8-flash, perplexity/sonar) y los pasa a cada provider al
construirlo. Los `DEFAULT_MODELS` de acá son los de la primera prueba
(`job.py`) y los fija `tests/test_job.py`; cambiarlos no cambia lo que mide
la captura vigente, pero sí lo que reproduce la primera prueba.

Primera prueba (POC 1.1, D16): los defaults son EXACTAMENTE los modelos de
referencia de la primera medición — gpt-4o, claude-sonnet-4-6,
gemini-2.5-flash, sonar-pro — NO los modelos más nuevos del proyecto. D16 es
decisión cerrada: cualquier diferencia con modelos nuevos sería ruido
inseparable del efecto que se quiere medir. Configurables por env var
(OPENAI_MODEL / ANTHROPIC_MODEL / GEMINI_MODEL / PERPLEXITY_MODEL, ver C6 y
job.py) — job.py debe pasarlos explícitamente al construir cada provider; el
override en la llamada siempre gana sobre DEFAULT_MODELS.

**DESVIACIÓN FORZADA DE D16 — GEMINI (D19, 2026-08-31):** el default de
gemini ya NO es `gemini-2.5-flash` (el modelo de referencia) sino
**`gemini-3.6-flash`**. Esto NO es una elección de arquitectura de este
proyecto — es un hallazgo sobre la reproducibilidad de este tipo de
estudios: `gemini-2.5-flash` devolvió HTTP 404 en el smoke real con el
mensaje literal de Google *"This model models/gemini-2.5-flash is no longer
available to new users. Please update your code to use
models/gemini-3.6-flash"*. El modelo de referencia de julio 2026 ya no se le
sirve a una cuenta creada hoy — un mes de diferencia bastó para que la
réplica exacta (D16) dejara de ser posible en una de las 4 plataformas.
`gemini-3.6-flash` es la sustitución, declarada explícitamente como
desviación forzada, no como decisión de diseño. `GEMINI_MODEL` sigue
permitiendo overridear (sin cambios en ese mecanismo).

**RIESGO CERRADO (2026-08-31, smoke final del operador):** `gemini-3.6-flash`
efectivamente respondió con la misma forma de `GenerateContentResponse`
asumida por el parser (candidates/content/parts,
grounding_metadata/grounding_chunks/web_search_queries) — confirmado contra
una llamada real, no solo contra la continuidad razonable de la misma
API/SDK. Los tests usan `tests/fixtures/api/gemini/cl-bancos.ejemplo.json`,
un ejemplo escrito a mano con esa forma.
Hallazgo aparte (no del modelo, de cómo Gemini entrega `grounding_chunks`):
ver la nota de verificación de los 4 proveedores más abajo en este mismo
docstring.

**HALLAZGO DE LA MISMA FAMILIA QUE D19 — ALIAS VS. SNAPSHOT (2026-09-01):**
`OPENAI_MODEL` default `gpt-4o` es un ALIAS que OpenAI reapunta del lado del
servidor a un snapshot fechado (confirmado real: la corrida 1
—`run-poc11-api-search-1`— configuró `gpt-4o` y la API respondió
`gpt-4o-2024-08-06` en las 384 llamadas). D19 mostró que un proveedor puede
RETIRAR un snapshot entero (`gemini-2.5-flash` → 404); esto muestra el otro
lado del mismo riesgo: un proveedor puede REAPUNTAR un alias a otro snapshot
sin que el nombre configurado cambie — dos corridas que declaran el mismo
`OPENAI_MODEL=gpt-4o` podrían, en teoría, estar midiendo dos modelos
distintos sin que C6/C7 lo note, si OpenAI mueve el alias entre una corrida
y la siguiente. Por eso `api_models` (C7) YA NO guarda el alias configurado:
guarda el snapshot que el proveedor reportó de verdad en la respuesta (lo
mismo que puebla `platform_detail` en C1), cayendo al configurado SOLO
cuando el proveedor no llegó a responder (ver `_platform_updates_from_summary`
en `job.py`). Un estudio que declara "usamos gpt-4o" no está declarando lo
que midió — declara una promesa que el proveedor puede incumplir en
silencio; "usamos gpt-4o-2024-08-06" sí es reproducible.

**Asimetría entre proveedores en si el modelo reportado es GARANTIZADO
(hallazgo, no una elección de este código):** verificado contra los tipos
del SDK instalado, no contra memoria de la doc — OpenAI (`Response.model`,
`ChatCompletion.model`) y Anthropic (`Message.model`) son campos
`Required` en el SDK: SIEMPRE vienen poblados, no hay caso en que el
proveedor "no informe". Gemini (`GenerateContentResponse.model_version`) es
`Optional[str]` en el SDK — puede venir `None` según su propia
documentación ("Output only. The model version used to generate the
response."), aunque en la única captura real que existe vino poblado.
Perplexity no tiene SDK propio (HTTP crudo): su campo `model` en el JSON de
respuesta sigue siendo SUPUESTO DOCUMENTADO — nunca verificado contra un
tipo, solo contra la doc pública y la única captura real disponible (donde
sí vino poblado). Los 4 proveedores tienen fallback al modelo configurado
para el caso "no informó nada" (`_platform_updates_from_summary` en
`job.py`), pero el RIESGO de que eso ocurra no es parejo entre los 4.

TEMPERATURE Y SEED (POC 1.1, D16/D17):
  temperature=0 por defecto en los 4 proveedores (parámetro estándar en las
  4 APIs). Configurable vía API_TEMPERATURE (job.py/C6).

  seed fija: Gemini SIEMPRE la soporta (`GenerateContentConfig.seed`,
  confirmado contra el SDK `google-genai` 2.20.0 instalado). OpenAI la
  soporta SOLO en modo sin búsqueda (`search=False`, Fase 2 — ver más abajo):
  la Responses API (que usa el modo con búsqueda) no expone `seed` en su
  superficie (confirmado contra la firma de `Responses.create` del SDK
  `openai` 3.6.0 instalado — tiene `temperature`, no tiene `seed`), pero la
  Chat Completions API antigua (`client.chat.completions.create`, la que usa
  el modo sin búsqueda) SÍ tiene `seed` como kwarg tipado — confirmado con
  `inspect.signature` contra el SDK instalado. Anthropic y Perplexity NUNCA
  la soportan:
    - Anthropic Messages API: no existe un parámetro `seed` en la API —
      confirmado contra la doc vigente (skill claude-api, 2026); nunca lo
      tuvo, no es una regresión reciente.
    - Perplexity (sonar): su API (compatible con chat completions) no
      documenta `seed`. SUPUESTO DOCUMENTADO, sin SDK propio que verificar.
  `_ApiProvider` rechaza (ValueError) que se pase seed a un provider/modo sin
  soporte, para no degradarlo en silencio.

  HALLAZGO PARA REPORTAR (asimetría metodológica con la configuración de
  referencia, corrida 1 CON búsqueda): esa configuración declara "seed fija
  (en ChatGPT)". Si se usó Chat Completions con `seed` mientras había
  búsqueda activa (con tools), nuestra corrida 1 vía Responses API no puede
  replicar ese control exacto — pero la
  corrida 2 (Fase 2, sin búsqueda) SÍ puede fijar `seed` en ChatGPT porque ahí
  usamos Chat Completions sin tools.

BÚSQUEDA WEB: ACTIVA Y OBLIGATORIA, no solo ofrecida (D18, Fase 2 — hallazgo
del smoke real del operador: chatgpt volvió `status=ok` con 0 fuentes porque el
`tool_choice` original era `"auto"` y gpt-4o decidió no buscar; ese bug era
INVISIBLE en la respuesta). Estado por proveedor, verificado contra la firma
real del SDK instalado (no contra memoria de la doc):

  - **OpenAI**: `tool_choice="required"` en `responses.create()` — confirmado
    como opción válida (`Literal['none', 'auto', 'required']` es una de las
    ramas del tipo `ToolChoice` de `responses.create`, `openai` 3.6.0). Con
    un solo tool declarado (`web_search`), "required" fuerza exactamente ese
    tool. Con `"auto"`, el modelo puede decidir no buscar.
  - **Anthropic**: `tool_choice={"type": "tool", "name": "web_search"}` en
    `messages.stream()`, MÁS `allowed_callers: ["direct"]` en el tool
    (`web_search_20260209` los necesita juntos — ver abajo). El tipo
    `ToolChoiceToolParam` existe en el SDK `anthropic` 1.2.0 instalado y la
    doc de "Forcing tool use" no declara ninguna exclusión para server tools
    como web_search. **EL RIESGO ABIERTO QUE ESTA MISMA NOTA MARCABA SIN
    VERIFICAR SE MATERIALIZÓ EN EL SMOKE REAL (2026-08-31):** forzar
    `tool_choice` sobre `web_search_20260209` sin `allowed_callers` devolvía
    HTTP 400 (`"tool_choice.name 'web_search' cannot be used because this
    tool only allows calls from ['code_execution_20260120']"`) — esa versión
    del tool viene con dynamic filtering por default, que solo permite
    invocación desde code execution, no directa; forzar `tool_choice` a un
    tool sin invocación directa es inválido. Fix (doc oficial de Anthropic,
    sección "Dynamic filtering" de la página de web search):
    `allowed_callers: ["direct"]` en la definición del tool. Esto DESACTIVA
    el dynamic filtering — trade-off deliberado, documentado en detalle en
    el docstring de `AnthropicApiProvider._web_search_tool` (sube el costo
    de Claude, la plataforma más cara de la corrida, a cambio de búsqueda
    garantizada — mismo criterio que motivó forzar `tool_choice` en primer
    lugar). **CONFIRMADO EN EL SMOKE FINAL (2026-08-31, 4/4 verde):** con
    el fix puesto, la llamada real buscó (`usage.server_tool_use.
    web_search_requests=1`), extrajo 6 fuentes vía `web_search_result_location`,
    y cerró con `stop_reason='end_turn'` — el forzado NO impidió que el
    modelo cerrara el turno con texto libre tras la búsqueda. `pause_turn`
    sigue sin observarse en una llamada real (no ocurrió en este caso de una
    sola búsqueda) — su comportamiento con `tool_choice` forzado en cada
    reenvío del loop sigue siendo teórico, pendiente de un caso que
    efectivamente pause.
  - **Gemini**: NO SE PUEDE FORZAR — confirmado contra el SDK `google-genai`
    2.20.0 instalado, no es un supuesto. `google_search` es un tool
    BUILT-IN (`types.Tool(google_search=types.GoogleSearch())`), no una
    `FunctionDeclaration`. El único mecanismo de forzado del SDK,
    `GenerateContentConfig.tool_config.function_calling_config.mode=ANY`,
    solo aplica vía `allowed_function_names`, que su propio docstring dice
    que "debe matchear `FunctionDeclaration.name`" — no tiene efecto sobre
    tools built-in como el grounding de Google Search. `retrieval_config`
    (el otro campo de `ToolConfig`) solo expone `lat_lng`/`language_code`,
    nada de forzado. Este es un hallazgo real para reportar al equipo: D18
    ("búsqueda activa") no se puede garantizar estructuralmente en Gemini
    como sí en OpenAI/Anthropic.
  - **Perplexity**: no aplica — Sonar siempre busca (no tiene modo sin
    búsqueda/memoria), no hay nada que forzar.

MODO SIN BÚSQUEDA (`search=False`, Fase 2 POC 1.1 — corrida 2/experimento B,
comparación en experimento C): parámetro de constructor `search`, default
`True` (retrocompatible con la Fase 1/corrida 1). Con `search=False`:
  - **OpenAI** cambia de la Responses API a la Chat Completions API
    (`client.chat.completions.create`) — sin `tools` sin necesidad de la
    Responses API (esa API solo se requería por el tool `web_search`), y
    Chat Completions SÍ expone `seed` (a diferencia de Responses). Esto
    resuelve para la corrida 2 la limitación de seed documentada arriba.
  - **Anthropic** y **Gemini**: se omite el tool de búsqueda (`tools` no se
    pasa en Anthropic; `tools` no se pasa en `GenerateContentConfig` de
    Gemini) — el modelo responde solo de memoria.
  - **Perplexity**: `supports_no_search = False` — Sonar no tiene modo
    memoria, pasar `search=False` es error de config (`ValueError`), igual
    que el guard de `seed`. Perplexity NO participa en la corrida 2.
  - `locale='cl'` no tiene sentido sin búsqueda (nada que geolocalizar):
    `_ApiProvider.harvest()` lo rechaza igual que el caso
    `supports_locale_cl=False` — job.py fuerza `locale='none'` para toda la
    corrida cuando `API_WEB_SEARCH=off` (ver C6).

SEPARACIÓN DE CORRIDAS PARA SCORING (experimento C): NO se agrega un campo
nuevo a `raw_responses` (C1) ni un valor nuevo a `platform_detail` — eso
sería un cambio de contrato y se reporta al operador antes de tocarlo (instrucción
explícita del launch). La separación usa el mecanismo YA EXISTENTE en C1:
`run_id` distinto por corrida (mismo patrón que la combinación de runs de
D9-C en C3) — la corrida 1 (con búsqueda) y la corrida 2 (sin búsqueda, seed
fija) usan RUN_ID's distintos y auto-descriptivos (convención operativa, no
de schema); scoring separa con `WHERE run_id = '<...>'`, sin ambigüedad.

VERIFICACIÓN CONTRA LLAMADA REAL — LOS 4 PROVEEDORES (smoke FINAL del operador,
2026-08-31, 4/4 verde): el disclaimer que venía arrastrándose desde antes de
la POC 1.0 ("la forma de la RESPONSE es supuesto hasta la primera llamada
real") queda cerrado: la forma se confirmó con una captura real de producción
para las 4 plataformas. Los tests usan
`tests/fixtures/api/<plataforma>/cl-bancos.ejemplo.json`, ejemplos escritos a
mano con esa forma y validados contra el tipo pydantic del SDK. Hallazgos
de esa verificación, por plataforma:

  - **chatgpt**: `response.output` puede traer un item `type='web_search_call'`
    ANTES del item `type='message'` — el parser lo salta sin problema, pero
    NO por el filtro `type=='message': continue` en sí (verificado con
    mutación: quitar ese filtro no rompe este caso, porque
    `ResponseFunctionWebSearch` — el tipo pydantic del item
    `web_search_call` — directamente NO TIENE atributo `.content`, así que
    `getattr(item, "content", None) or []` ya lo neutraliza solo). El filtro
    explícito sigue siendo la guarda correcta y se queda (documenta la
    intención y protege contra un futuro item type con forma parecida a
    `message`), pero el motivo real de que este caso funcione es la
    `getattr` defensiva, no el filtro — dicho explícito, no por casualidad
    disfrazada de diseño. `tool_choice='required'` (Tarea 1) SÍ forzó la
    búsqueda en producción (4 fuentes; con `auto`, la respuesta llegaba con 0
    fuentes).
  - **claude**: las citas llegan como `web_search_result_location` en
    bloques `text.citations` (confirmado el shape exacto, incluida la
    posibilidad de decenas de bloques de texto con citas repetidas al mismo
    URL — el parser ya deduplicaba por URL, funcionó sin ajuste). El forzado
    de `tool_choice` + `allowed_callers=['direct']` (fix real, ver
    `AnthropicApiProvider`) cerró el turno con `stop_reason='end_turn'` — no
    impidió texto libre tras la búsqueda en este caso; `pause_turn` sigue
    sin observarse en una llamada real.
  - **gemini**: `groundingMetadata.grounding_chunks[].web.uri` es un link de
    REDIRECCIÓN de Google (`vertexaisearch.cloud.google.com/...`), no la URL
    directa del sitio citado, y `web.domain` viene `null` — el dominio real
    aparece informalmente en `web.title`. El parser extrae `url`/`title`
    correctamente tal como los da la API; era el campo `domain` derivado
    (C1, `normalize_sources`) el que quedaba sin valor analítico para esta
    plataforma (siempre el host de Google, nunca el sitio real citado).
    ARREGLADO el 2026-09-22 en `segunlaia/redirectores.py`, autorizado por
    El operador: cuando la URL es un envoltorio declarado, `domain` sale del `title`.
    La condición es la FORMA DE LA URL y no la plataforma — medido: el
    brazo `gemini/scraped` entrega URLs reales y títulos de artículo, así
    que una regla por plataforma habría roto sus 1.382 fuentes buenas. Las
    filas ya persistidas no se reescriben; su rescate es la tabla lateral
    `urls_resueltas`. Con `gemini-3.6-flash` (D19) SÍ buscó en este caso
    puntual (3 fuentes) pese a no poder forzarse (D18, mejor esfuerzo).
  - **perplexity**: confirma `usage.cost.total_cost` (costo exacto en USD
    por llamada) y `search_results[].date`/`last_updated`, ninguno anticipado
    en la doc pública genérica de la API.

CI nunca llama a estas APIs — los fixtures son la única fuente de verdad
para los tests.
"""
from __future__ import annotations

import json
import time

from segunlaia.models import HarvestOutcome, HarvestTask
from segunlaia.providers.base import HarvestProvider, ProviderError

# Modelos por defecto — EXACTAMENTE los de referencia de la primera medición
# (D16), no los modelos nuevos del proyecto. Parametrizados por env var en job.py, nunca hardcodeados en
# las llamadas (ver docstring del módulo).
#
# EXCEPCIÓN gemini (D19, desviación FORZADA de D16, no una elección de
# arquitectura): gemini-2.5-flash (el modelo de referencia) devuelve HTTP
# 404 — Google ya no lo sirve a cuentas nuevas ("...no longer available to
# new users..."). Sustituido por gemini-3.6-flash. Ver
# docstring del módulo para el encuadre completo (hallazgo de
# reproducibilidad, no bug de este código).
DEFAULT_MODELS = {
    "chatgpt": "gpt-4o",
    "claude": "claude-sonnet-4-6",
    "gemini": "gemini-3.6-flash",  # D19 — ver nota arriba, no es D16 sin editar
    # Desviación FORZADA de D16, como gemini: `sonar-pro` no existe en la
    # Agent API (único camino vigente desde el 2026-09-27; ver
    # PerplexityApiProvider). El modelo propio de Perplexity que queda es
    # `perplexity/sonar`, el mismo de la captura vigente.
    "perplexity": "perplexity/sonar",
}

DEFAULT_TEMPERATURE = 0.0

# TEMPERATURE OMITIDA (`temperature=None`, prueba de modelos 2026-11-18).
# Los modelos vigentes rechazan el parámetro con HTTP 400, medido con las
# claves reales: `gpt-6.2-sol` y `chat-latest` ("Unsupported parameter:
# 'temperature' is not supported with this model"), y en Anthropic TODO
# modelo, incluido `claude-sonnet-4-6`, desde que el SDK manda
# `anthropic-version: 2026-10-21` ("temperature: Extra inputs are not
# permitted"). Con `None` el provider no envía el parámetro y el proveedor usa
# su default. No se omite en silencio por modelo: la corrida lo pide explícito
# (`API_TEMPERATURE=omitir` en alpha_job.py) y un 0 contra un modelo que lo
# rechaza sigue fallando con el 400, que es barato y visible.

# Modelos de Anthropic que rechazan `tool_choice` forzado (`tool`/`any`) con
# HTTP 400 ('tool_choice: type "tool" and "any" are not supported for this
# model.'). Verificado contra la API solo para `claude-sonnet-5-5`
# (2026-11-18); el resto sale de la guía de migración de Anthropic. Con ellos
# la búsqueda queda ofrecida (`auto`) y no garantizada, igual que en Gemini:
# el outcome lo delata en `raw_item.usage.server_tool_use.web_search_requests`
# (en la prueba AFP, sonnet-5-5 buscó en las 4 preguntas: 1, 2, 3 y 2 veces).
ANTHROPIC_SIN_TOOL_CHOICE_FORZADO = (
    "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-1", "claude-fable-5-2",
    "claude-mythos-5-1", "claude-mythos-5-2",
)


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


class _ApiProvider(HarvestProvider):
    """Base común: harvest secuencial por tarea, un outcome por tarea, error
    capturado por tarea (nunca descarte silencioso)."""

    method = "api"
    supports_locale_cl = True
    supports_seed = False  # solo Gemini lo soporta siempre (ver docstring del módulo)
    supports_no_search = True  # False solo en Perplexity (Sonar no tiene modo memoria)

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        temperature: float | None = DEFAULT_TEMPERATURE,
        seed: int | None = None,
        search: bool = True,
    ):
        self.api_key = api_key
        self.model = model or DEFAULT_MODELS[self.platform]
        self.temperature = temperature
        self.search = search
        if not search and not self.supports_no_search:
            raise ValueError(
                f"{self.platform}/api no soporta modo sin búsqueda (search=False) "
                f"— no tiene modo memoria, no participa en la corrida 2 (hallazgo "
                f"documentado en el módulo, no se inventa un equivalente)"
            )
        if seed is not None and not self._seed_supported():
            raise ValueError(
                f"{self.platform}/api no soporta seed fija en este modo "
                f"(search={search}) — corrige la config de corrida (hallazgo "
                f"documentado en el módulo, no se degrada en silencio)"
            )
        self.seed = seed

    def _seed_supported(self) -> bool:
        """Punto de extensión: por defecto sigue el flag de clase, pero
        OpenAI la overridea porque su soporte de seed depende del modo
        (solo Chat Completions, es decir search=False)."""
        return self.supports_seed

    def harvest(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        self.validate_tasks(tasks)
        # Camino ORIGINAL, SIN CAMBIOS, cuando ninguna tarea trae
        # conversation_id — la batería normal (P1-P7) nunca lo setea, así
        # que este es el 100% de las corridas de producción hasta ahora.
        # El camino multiturno (C8, Experimento Lente de Audiencia, A2b) es
        # un `if` aparte más abajo, nunca se mezcla con este bucle.
        if not any(t.conversation_id for t in tasks):
            outcomes = []
            for task in tasks:
                self._check_locale(task)
                started = time.monotonic()
                try:
                    outcomes.append(self._harvest_one(task, started))
                except ProviderError:
                    raise
                except Exception as exc:  # error del SDK/HTTP: reintentable
                    raise ProviderError(f"{self.platform}/api: {exc}") from exc
            return outcomes
        return self._harvest_with_conversations(tasks)

    def _check_locale(self, task: HarvestTask) -> None:
        if task.locale == "cl" and (not self.supports_locale_cl or not self.search):
            raise ValueError(
                f"{self.platform}/api no soporta locale='cl' con la config actual "
                f"(search={self.search}) — corrige la config de corrida (hallazgo "
                f"documentado en el módulo)"
            )

    def _harvest_with_conversations(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        """C8 (Experimento Lente de Audiencia, A2b): agrupa por
        `conversation_id` — mismo patrón que `SerpApiProvider.harvest()`
        (ver ese módulo). Tareas SIN `conversation_id` en el mismo batch
        (mezcla posible si el runner agrupa varias condiciones) se procesan
        por el camino de siempre, `_harvest_one`, sin estado."""
        outcomes: list[HarvestOutcome | None] = [None] * len(tasks)
        groups: dict[str, list[int]] = {}
        standalone: list[int] = []
        for i, t in enumerate(tasks):
            if t.conversation_id:
                groups.setdefault(t.conversation_id, []).append(i)
            else:
                standalone.append(i)

        for i in standalone:
            task = tasks[i]
            self._check_locale(task)
            started = time.monotonic()
            try:
                outcomes[i] = self._harvest_one(task, started)
            except ProviderError:
                raise
            except Exception as exc:
                raise ProviderError(f"{self.platform}/api: {exc}") from exc

        for _conv_id, idxs in groups.items():
            idxs_sorted = sorted(idxs, key=lambda i: tasks[i].turn_index or 1)
            state = None  # estado de conversación específico del proveedor
            for i in idxs_sorted:
                task = tasks[i]
                self._check_locale(task)
                started = time.monotonic()
                try:
                    outcome, state = self._harvest_turn(task, started, state)
                except ProviderError:
                    raise
                except Exception as exc:
                    raise ProviderError(f"{self.platform}/api: {exc}") from exc
                # Turno de inducción (A2b): turno 1 de una
                # conversación de 2, con respuesta ok, se excluye del
                # scoring marcándolo 'induction' — un turno 1 que de verdad
                # falló nunca se enmascara (queda 'error', visible para
                # reintento). Mismo criterio que SerpApiProvider.
                if (task.turn_count == 2 and (task.turn_index or 1) == 1
                        and outcome.status == "ok"):
                    from dataclasses import replace
                    outcome = replace(outcome, status="induction")
                outcomes[i] = outcome
        return outcomes  # type: ignore[return-value]

    def _harvest_one(self, task: HarvestTask, started: float) -> HarvestOutcome:
        raise NotImplementedError

    def _harvest_turn(
        self, task: HarvestTask, started: float, state,
    ) -> tuple[HarvestOutcome, object]:
        """Punto de extensión para multiturno real (C8, A2b): recibe el
        estado de la conversación (None en el turno 1; lo que devolvió el
        turno anterior en los siguientes) y devuelve `(outcome, nuevo
        estado)`. El tipo de `state` es específico de cada proveedor —
        OpenAI usa el `response.id` anterior (`previous_response_id`, ver
        `OpenAiApiProvider`); Gemini acumula el historial de `Content`
        (ver `GeminiApiProvider`). Default (Anthropic, Perplexity —
        NO PARTICIPAN de A2b en esta corrida, D5/no soporta memoria):
        cada turno es independiente, sin memoria real — degrada a
        `_harvest_one` normal en vez de fallar, para que el runner nunca se
        caiga por un proveedor sin soporte, pero el turno 2 en ese caso NO
        tendría contexto del turno 1 (no usar A2b con estos 2 proveedores;
        el spec ya los excluye del tramo API multiturno)."""
        return self._harvest_one(task, started), None


class AnthropicApiProvider(_ApiProvider):
    """NOTA (D16/verificación contra el SDK `anthropic` 1.2.0 instalado, no
    solo la doc): `temperature` YA NO es un parámetro tipado de
    `messages.stream()`/`.create()` en este SDK — pasarlo como kwarg directo
    revienta con TypeError. Se envía vía `extra_body={"temperature": ...}`,
    que SÍ llega al JSON del request (verificado con un httpx2.MockTransport
    capturando el body saliente). El default claude-sonnet-4-6 acepta
    sampling en la API (Opus 4.6/Sonnet 4.6, ver skill claude-api); si
    ANTHROPIC_MODEL se sobreescribe a un modelo de la familia Fable 5 / Opus 5
    / Sonnet 5 / Opus 4.7 / 4.8, la API devuelve 400 ante cualquier parámetro
    de sampling — no es un caso que este código intente adivinar/corregir.

    `seed`: NO existe como parámetro en la API de Anthropic (no está ni en el
    SDK ni en la doc) — confirmado, no es supuesto.

    Búsqueda forzada (D18, Fase 2): `tool_choice={"type": "tool", "name":
    "web_search"}` cuando `search=True`.

    **Fix real, encontrado en el smoke (2026-08-31, tras resolverse la
    key identity-linked de D20):** el riesgo abierto documentado en el
    módulo se materializó — `tool_choice` forzado sobre `web_search` sin más
    devolvía HTTP 400: `"tool_choice.name 'web_search' cannot be used
    because this tool only allows calls from ['code_execution_20260120'].
    Tools specified in tool_choice must allow 'direct' calls from the
    model."`. Causa: `web_search_20260209` (la versión con dynamic
    filtering) trae por default `allowed_callers: ["code_execution_20260120"]`
    — el tool solo se puede invocar DESDE code execution, no directamente, y
    forzar `tool_choice` a un tool que no admite invocación directa es un
    error de validación. Fix (doc oficial de Anthropic,
    platform.claude.com/.../web-search-tool, sección "Dynamic filtering"):
    declarar `allowed_callers: ["direct"]` en el tool.

    **Trade-off deliberado que esto introduce (documentar en el informe, no
    solo aplicar):** `allowed_callers: ["direct"]` DESACTIVA el dynamic
    filtering — sin él, Claude ya no prefiltra los resultados de búsqueda
    con código antes de que entren al contexto; TODOS los resultados crudos
    entran. Esto sube el costo por llamada de Claude (mismo fenómeno que ya
    midió el operador en chatgpt al empezar a buscar de verdad: su `input_tokens`
    saltó de 310 a 17.097 al pasar de "no buscó" a "buscó"). Se elige de
    todas formas porque **D18 exige búsqueda ACTIVA, y esta POC ya comprobó
    que "ofrecida" puede significar "nunca usada" sin que nada en la
    respuesta lo delate** (le pasó a chatgpt con `auto`) — entre
    "garantizar que buscó" y "contexto filtrado más barato", gana lo
    primero. Efecto colateral positivo: deja a Claude en la misma condición
    que ChatGPT, que tampoco filtra sus resultados de búsqueda — la
    comparación entre plataformas del experimento A no queda contaminada
    por que una filtre y otra no. Impacto en la estimación de costo:
    Claude es la plataforma más cara de la corrida 1 (docs/FUNDAMENTOS.md §2,
    costo por llamada) — el trade-off empeora esa proyección, no la
    mejora, y hay que decirlo así al reportar presupuesto."""

    platform = "claude"
    supports_locale_cl = True

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        temperature: float | None = DEFAULT_TEMPERATURE,
        seed: int | None = None,
        search: bool = True,
    ):
        super().__init__(api_key, model, temperature, seed, search)
        import anthropic  # lazy

        self.fuerza_busqueda = not self.model.startswith(ANTHROPIC_SIN_TOOL_CHOICE_FORZADO)

        # timeout explícito (2026-09-12, ver segunlaia/watchdog.py): defensa
        # EN CAPAS, no LA defensa — un cuelgue real de 68 min en OpenAI
        # sugiere que el SDK puede no honrar su propio timeout ante cierto
        # bug de su transporte interno, así que esto no está probado que
        # alcance por sí solo; el watchdog es la garantía real.
        self._client = anthropic.Anthropic(api_key=api_key, timeout=120.0)

    def _web_search_tool(self, locale: str) -> dict:
        # allowed_callers=["direct"] (fix real del smoke, ver docstring de
        # la clase): sin esto, tool_choice forzado sobre web_search_20260209
        # revienta con 400 — esa versión del tool solo admite invocación
        # desde code_execution por default. Trade-off: desactiva el dynamic
        # filtering (sube el costo, ver docstring), elegido a propósito
        # porque D18 exige búsqueda garantizada.
        tool: dict = {
            "type": "web_search_20260209",
            "name": "web_search",
            "allowed_callers": ["direct"],
        }
        if locale == "cl":
            tool["user_location"] = {
                "type": "approximate",
                "city": "Santiago",
                "region": "Región Metropolitana",
                "country": "CL",
                "timezone": "America/Santiago",
            }
        return tool

    def _harvest_one(self, task: HarvestTask, started: float) -> HarvestOutcome:
        messages: list[dict] = [{"role": "user", "content": task.prompt_text}]
        extra_kwargs: dict = {}
        if self.search:
            extra_kwargs["tools"] = [self._web_search_tool(task.locale)]
            # Forzado (D18/Tarea 1 Fase 2): sin esto, el modelo decide si
            # busca o no (ver docstring).
            # Los modelos de ANTHROPIC_SIN_TOOL_CHOICE_FORZADO responden 400
            # al forzado: con ellos se omite (queda `auto`, mejor esfuerzo).
            if self.fuerza_busqueda:
                extra_kwargs["tool_choice"] = {"type": "tool", "name": "web_search"}
        if self.temperature is not None:
            # temperature no es kwarg tipado en este SDK — va por
            # extra_body (verificado con MockTransport, ver docstring).
            # None = no se envía (ver nota TEMPERATURE OMITIDA).
            extra_kwargs["extra_body"] = {"temperature": self.temperature}

        response = None
        # `usage` de cada vuelta de `pause_turn` que NO es la última. Cada
        # vuelta es una llamada facturada aparte y `raw_item` solo guarda la
        # última respuesta: sin esto, el costo real de la fila (tope de gasto
        # de la v2, `segunlaia/costo_real.py`) omitiría las vueltas previas.
        usos_previos: list[dict] = []
        for _ in range(5):  # continuación de pause_turn (server tools)
            with self._client.messages.stream(
                model=self.model,
                max_tokens=16000,
                messages=messages,
                **extra_kwargs,
            ) as stream:
                response = stream.get_final_message()
            if response.stop_reason != "pause_turn":
                break
            usos_previos.append(response.usage.model_dump(mode="json"))
            messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            return HarvestOutcome(
                status="error",
                error_message=f"Anthropic refusal (category={category})",
                provider_run_id=response.id,
                latency_ms=_elapsed_ms(started),
                platform_detail=response.model,
            )

        texts, sources, seen = [], [], set()
        for block in response.content:
            if block.type == "text":
                texts.append(block.text)
                for cit in (getattr(block, "citations", None) or []):
                    url = getattr(cit, "url", None)
                    if url and url not in seen:
                        seen.add(url)
                        sources.append({"title": getattr(cit, "title", None), "url": url})
        from segunlaia.models import normalize_sources
        answer = "".join(texts).strip()
        return HarvestOutcome(
            answer_text=answer,
            sources=normalize_sources(sources),
            status="ok" if answer else "empty",
            provider_run_id=response.id,
            latency_ms=_elapsed_ms(started),
            platform_detail=response.model,
            raw_item=_raw_con_usos_previos(response, usos_previos),
        )


#: Llave que `AnthropicApiProvider` agrega a `raw_item` con el `usage` de las
#: vueltas de `pause_turn` anteriores a la última (solo si las hubo).
CLAVE_USOS_PAUSE_TURN = "_usos_pause_turn_previos"


def _raw_con_usos_previos(response, usos_previos: list[dict]) -> str:
    if not usos_previos:
        return response.model_dump_json()
    datos = json.loads(response.model_dump_json())
    datos[CLAVE_USOS_PAUSE_TURN] = usos_previos
    return json.dumps(datos, ensure_ascii=False)


class OpenAiApiProvider(_ApiProvider):
    """Con `search=True` (default, corrida 1) usa la Responses API
    (`client.responses.create`) con el tool `web_search` FORZADO vía
    `tool_choice="required"` (con `tool_choice="auto"` gpt-4o puede decidir
    no buscar, devolviendo `status=ok` con 0 fuentes; ver docstring del módulo).
    `seed` NO se envía en este modo — la Responses API no lo expone en su
    superficie documentada (confirmado contra la firma del SDK instalado).

    Con `search=False` (Fase 2, corrida 2) usa la Chat Completions API
    (`client.chat.completions.create`), SIN `tools` — ya no hace falta la
    Responses API porque esa API solo se requería por el tool `web_search`.
    Chat Completions SÍ tiene `seed` como kwarg tipado (confirmado contra la
    firma del SDK instalado), lo que resuelve para la corrida 2 la asimetría
    de seed con la configuración de referencia documentada para la
    corrida 1."""

    platform = "chatgpt"
    supports_locale_cl = True

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        temperature: float | None = DEFAULT_TEMPERATURE,
        seed: int | None = None,
        search: bool = True,
    ):
        super().__init__(api_key, model, temperature, seed, search)
        import openai  # lazy

        # timeout explícito (hallazgo real, 2026-09-12): un cuelgue real de
        # 68 minutos en producción, 0% CPU, DESPUÉS de recibir un 200 OK —
        # openai 3.6.0 usa `httpx2` internamente (confirmado en la firma de
        # `openai.OpenAI.__init__`), no el `httpx` de este proyecto. El
        # default del SDK (`Timeout(connect=5, read=600, write=600,
        # pool=600)`, verificado contra el paquete instalado) YA debería
        # cortar en 10 min — que el cuelgue real haya durado 68 sugiere que
        # ese timeout no se está honrando en algún escenario de httpx2
        # 2.12.0 (posible deadlock de pool tras cientos de llamadas
        # secuenciales sobre el mismo cliente). Este `timeout=120` explícito
        # es defensa EN CAPAS, no LA defensa — no hay evidencia de que
        # arregle el cuelgue real (si es un deadlock, ningún timeout de
        # request lo interrumpe). La garantía real es el watchdog externo,
        # ver segunlaia/watchdog.py.
        self._client = openai.OpenAI(api_key=api_key, timeout=120.0)

    def _seed_supported(self) -> bool:
        # Solo Chat Completions (search=False) expone seed — Responses no.
        return not self.search

    def _harvest_one(self, task: HarvestTask, started: float) -> HarvestOutcome:
        if self.search:
            return self._harvest_one_responses(task, started)
        return self._harvest_one_chat_completions(task, started)

    def _harvest_turn(self, task: HarvestTask, started: float, state):
        """C8 (Experimento Lente de Audiencia, A2b) — multiturno vía
        `previous_response_id`: la Responses API guarda la conversación del
        lado del servidor (`store` por default `True`, confirmado en la
        firma del SDK instalado) y `previous_response_id=<id de la
        respuesta anterior>` la continúa sin reenviar el historial — mismo
        principio que el `subsequent_request_token` de SerpApi, pero acá
        el "token" es simplemente el `response.id` que YA veníamos
        guardando en `provider_run_id`. Con `search=False` (Chat
        Completions) no existe un equivalente documentado — cada turno se
        trata como independiente (ver docstring de la clase; A2b vía
        Chat Completions no está soportado, este experimento corre con
        `search=True`)."""
        if not self.search:
            return self._harvest_one_chat_completions(task, started), None
        outcome = self._harvest_one_responses(
            task, started, previous_response_id=state)
        return outcome, outcome.provider_run_id

    def _harvest_one_responses(
        self, task: HarvestTask, started: float,
        previous_response_id: str | None = None,
    ) -> HarvestOutcome:
        tool: dict = {"type": "web_search"}
        if task.locale == "cl":
            tool["user_location"] = {"type": "approximate", "country": "CL"}
        kwargs: dict = {
            "model": self.model, "input": task.prompt_text, "tools": [tool],
            # Forzado (D18/Tarea 1 Fase 2): "required" con un solo tool
            # declarado fuerza exactamente ese tool — ver docstring del
            # módulo.
            "tool_choice": "required",
        }
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if previous_response_id:
            # C8/A2b: continúa la conversación anterior del lado del
            # servidor de OpenAI — `input` es SOLO el mensaje nuevo, no el
            # historial completo (confirmado contra la firma de
            # `Responses.create`, openai 3.6.0).
            kwargs["previous_response_id"] = previous_response_id
        response = self._client.responses.create(**kwargs)
        sources, seen = [], set()
        for item in response.output or []:
            if getattr(item, "type", None) != "message":
                continue
            for part in getattr(item, "content", None) or []:
                for ann in getattr(part, "annotations", None) or []:
                    url = getattr(ann, "url", None)
                    if getattr(ann, "type", None) == "url_citation" and url and url not in seen:
                        seen.add(url)
                        sources.append({"title": getattr(ann, "title", None), "url": url})
        from segunlaia.models import normalize_sources
        answer = (response.output_text or "").strip()
        return HarvestOutcome(
            answer_text=answer,
            sources=normalize_sources(sources),
            status="ok" if answer else "empty",
            provider_run_id=response.id,
            latency_ms=_elapsed_ms(started),
            platform_detail=getattr(response, "model", self.model),
            raw_item=response.model_dump_json(),
        )

    def _harvest_one_chat_completions(self, task: HarvestTask, started: float) -> HarvestOutcome:
        kwargs: dict = {
            "model": self.model,
            "messages": [{"role": "user", "content": task.prompt_text}],
        }
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.seed is not None:
            kwargs["seed"] = self.seed
        response = self._client.chat.completions.create(**kwargs)
        answer = (response.choices[0].message.content or "").strip()
        return HarvestOutcome(
            answer_text=answer,
            sources=[],  # sin búsqueda: no hay fuentes que citar (D18 Fase 2)
            status="ok" if answer else "empty",
            provider_run_id=response.id,
            latency_ms=_elapsed_ms(started),
            platform_detail=getattr(response, "model", self.model),
            raw_item=response.model_dump_json(),
        )


class GeminiApiProvider(_ApiProvider):
    """Único de los 4 proveedores API con `seed` SIEMPRE documentado en el
    SDK (`GenerateContentConfig.seed`, reproducibilidad best-effort — la
    presencia del parámetro está confirmada contra el SDK; su EFECTO
    reproductor, es decir si dos llamadas con la misma seed devuelven
    resultados comparables, no se ha probado con 2 llamadas reales — fuera
    de alcance de un smoke de 1 llamada por proveedor).

    Modelo default: `gemini-3.6-flash` (D19, desviación FORZADA de D16 — ver
    docstring del módulo). `gemini-2.5-flash`, el modelo de referencia,
    devolvió HTTP 404 en el smoke real del operador ("no longer available to new
    users") y se sustituyó. La forma de la respuesta con este
    modelo nuevo quedó CONFIRMADA contra una llamada real en el smoke final
    (2026-08-31); `tests/fixtures/api/gemini/cl-bancos.ejemplo.json` es un
    ejemplo escrito a mano con esa forma.

    Búsqueda: NO se puede forzar (hallazgo confirmado contra el SDK, ver
    docstring del módulo) — `google_search` es un tool built-in, no una
    FunctionDeclaration, y el único mecanismo de forzado del SDK
    (`function_calling_config.mode=ANY`) no aplica a tools built-in. Con
    `search=True` se declara el tool igual que antes (mejor esfuerzo: Gemini
    suele buscar cuando la pregunta lo amerita, pero sin garantía
    estructural); con `search=False` simplemente no se declara el tool."""

    platform = "gemini"
    supports_locale_cl = False  # hallazgo: grounding sin ubicación configurable
    supports_seed = True

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        temperature: float | None = DEFAULT_TEMPERATURE,
        seed: int | None = None,
        search: bool = True,
    ):
        super().__init__(api_key, model, temperature, seed, search)
        from google import genai  # lazy

        self._client = genai.Client(api_key=api_key)

    def _harvest_one(self, task: HarvestTask, started: float) -> HarvestOutcome:
        from google.genai import types

        config_kwargs: dict = {}
        if self.temperature is not None:
            config_kwargs["temperature"] = self.temperature
        if self.search:
            config_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        if self.seed is not None:
            config_kwargs["seed"] = self.seed
        response = self._client.models.generate_content(
            model=self.model,
            contents=task.prompt_text,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        return self._outcome_from_response(response, started)

    def _harvest_turn(self, task: HarvestTask, started: float, state):
        """C8 (Experimento Lente de Audiencia, A2b) — multiturno vía
        historial completo: a diferencia de OpenAI/SerpApi, Gemini no tiene
        un id/token de conversación del lado del servidor (confirmado
        contra la firma de `Models.generate_content`, `google-genai`
        2.20.0: solo `model`/`contents`/`config`) — la forma documentada de
        continuar es reenviar el historial completo como una lista de
        `types.Content` con `role='user'`/`'model'` alternados. `state` es
        esa lista acumulada (`None` en el turno 1)."""
        from google.genai import types

        history = state or []
        contents = history + [types.Content(
            role="user", parts=[types.Part(text=task.prompt_text)])]
        config_kwargs: dict = {}
        if self.temperature is not None:
            config_kwargs["temperature"] = self.temperature
        if self.search:
            config_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
        if self.seed is not None:
            config_kwargs["seed"] = self.seed
        response = self._client.models.generate_content(
            model=self.model, contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        outcome = self._outcome_from_response(response, started)
        new_history = contents + [types.Content(
            role="model", parts=[types.Part(text=outcome.answer_text or "")])]
        return outcome, new_history

    def _outcome_from_response(self, response, started: float) -> HarvestOutcome:
        sources, fan_out = [], []
        candidate = (response.candidates or [None])[0]
        grounding = getattr(candidate, "grounding_metadata", None) if candidate else None
        if grounding:
            for chunk in grounding.grounding_chunks or []:
                web = getattr(chunk, "web", None)
                if web and web.uri:
                    sources.append({"title": web.title, "url": web.uri})
            fan_out = list(grounding.web_search_queries or [])
        from segunlaia.models import normalize_sources
        answer = (response.text or "").strip()
        return HarvestOutcome(
            answer_text=answer,
            sources=normalize_sources(sources),
            query_fan_out=fan_out,
            status="ok" if answer else "empty",
            latency_ms=_elapsed_ms(started),
            # Hallazgo real (2026-09-01, ver docstring del módulo):
            # esto usaba self.model (el configurado) SIEMPRE — a diferencia de
            # los otros 3 proveedores, que sí leen el modelo reportado por la
            # respuesta. GenerateContentResponse.model_version SÍ existe en el
            # SDK ("Output only. The model version used to generate the
            # response.") y no se estaba usando. Fix: preferirlo, cayendo a
            # self.model solo si el campo viene vacío.
            platform_detail=getattr(response, "model_version", None) or self.model,
            raw_item=response.model_dump_json() if hasattr(response, "model_dump_json") else None,
        )


class PerplexityApiProvider(_ApiProvider):
    """Perplexity por la **Agent API** (`POST /v1/agent`), pidiendo el modelo
    explícito (`perplexity/sonar` por omisión).

    POR QUÉ NO SONAR CHAT COMPLETIONS (`/chat/completions`, el camino de la
    corrida de septiembre): Perplexity le quitó el soporte el 2026-09-27 y
    hoy reformula esas llamadas como llamadas de la Agent API
    (https://docs.perplexity.ai/docs/agent-api/migrate-from-sonar/overview).
    El reemplazo «oficial» de `sonar-pro` es `effort=fast`, y ese preset lo
    responde **otro modelo** (`openai/gpt-6-luna`, medido el 2026-11-18).
    `perplexity/sonar-pro` NO existe en la Agent API (400 «model
    "perplexity/sonar-pro" is not supported», 2026-11-19) y no aparece en
    `GET /v1/models`; `perplexity/sonar` sí.

    GUARDIA DEL MODELO: la Agent API enruta entre proveedores (OpenAI,
    Anthropic, Google…), así que «Perplexity» solo significa algo si
    respondió el modelo que se pidió. Si `model` de la respuesta no es el
    pedido, el outcome sale `status='error'` con los dos nombres, y
    `platform_detail` guarda el que respondió. No se lanza `ProviderError` a
    propósito: el runner lo reintentaría hasta 4 veces y pagaríamos 4
    respuestas del modelo equivocado; como error de fila queda visible en
    `raw_responses` y en la superficie caída del resumen.

    Búsqueda: `web_search` declarado con `user_location` si `locale='cl'`.
    `tool_choice` no se puede forzar: la API acepta `"required"` y responde
    con `tool_choice: "auto"` (medido el 2026-11-19); en la práctica
    `perplexity/sonar` buscó en todas las llamadas medidas. Sin modo
    memoria declarado para la v2: `supports_no_search=False`, igual que antes.

    `temperature`: la Agent API la acepta (con 0 la respuesta la devuelve en
    0, medido). `seed`: no documentado, no se envía.

    Costo: `usage.cost.total_cost` de la respuesta, en USD.
    """

    platform = "perplexity"
    supports_locale_cl = True
    supports_no_search = False

    BASE_URL = "https://api.perplexity.ai/v1/agent"

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        temperature: float | None = DEFAULT_TEMPERATURE,
        seed: int | None = None,
        search: bool = True,
        timeout_s: int = 120,
    ):
        super().__init__(api_key, model, temperature, seed, search)
        import httpx  # lazy

        self._http = httpx.Client(timeout=timeout_s)

    def _harvest_one(self, task: HarvestTask, started: float) -> HarvestOutcome:
        tool: dict = {"type": "web_search"}
        if task.locale == "cl":
            tool["user_location"] = {"country": "CL"}
        payload: dict = {"model": self.model, "input": task.prompt_text, "tools": [tool]}
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        resp = self._http.post(
            self.BASE_URL, json=payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        if resp.status_code != 200:
            raise ProviderError(f"Perplexity API HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        textos: list[str] = []
        raw_sources: list[dict] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "search_results":
                raw_sources.extend(
                    {"title": r.get("title"), "url": r.get("url")}
                    for r in item.get("results") or [] if r.get("url"))
            elif item.get("type") == "message":
                textos.extend(c.get("text") or "" for c in item.get("content") or []
                              if c.get("type") == "output_text")
        from segunlaia.models import normalize_sources
        answer = "".join(textos).strip()
        respondio = data.get("model")
        status, error = ("ok" if answer else "empty"), None
        if respondio != self.model:
            status = "error"
            error = (f"Perplexity respondió con el modelo {respondio!r} y se pidió "
                     f"{self.model!r}: la fila no es de la superficie medida")
        if data.get("status") not in (None, "completed") and status != "error":
            status = "error"
            error = f"Perplexity Agent API status={data.get('status')!r}"
        return HarvestOutcome(
            answer_text=answer,
            sources=normalize_sources(raw_sources),
            status=status,
            error_message=error,
            provider_run_id=data.get("id"),
            latency_ms=_elapsed_ms(started),
            platform_detail=respondio or "",
            raw_item=json.dumps(data, ensure_ascii=False),
        )
