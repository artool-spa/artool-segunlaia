"""Costo REAL de una fila de `raw_responses`, desde el `usage` que guarda `raw_item`.

Existe para el tope de gasto de la captura v2 (US$ 2.500: «medido por costo real»). `alpha_checkpoint.COSTO_USD_POR_LLAMADA` es
una tarifa fija por llamada que sirve para decidir CUÁNDO mirar; para decidir
CUÁNTO se gastó se desvió hasta 4-5× (Gemini 0,0076 tabulado contra 0,032
medido el 2026-11-18, casi todo grounding).

Cómo se calcula, por plataforma (`method='api'`):

  chatgpt         tokens de entrada (los cacheados a su tarifa) y de salida
                  (incluye razonamiento) + US$ 0,01 por cada ítem
                  `web_search_call` de `output`. Responses API (con búsqueda)
                  o Chat Completions (`prompt_tokens`, brazo sin búsqueda).
  claude          input + escritura de caché + lectura de caché + output
                  + US$ 0,01 por `usage.server_tool_use.web_search_requests`.
                  Suma también las vueltas de `pause_turn` anteriores a la
                  última (`CLAVE_USOS_PAUSE_TURN`, las guarda el provider).
  gemini          (prompt + tool_use_prompt) a tarifa de entrada,
                  (candidates + thoughts) a tarifa de salida — el razonamiento
                  se factura como salida y NO viene en `candidates` — + US$ 0,014
                  por consulta de grounding (`web_search_queries`). Las 5.000
                  consultas gratis al mes no se descuentan: el tope sobreestima,
                  que es la dirección segura.
  perplexity      `usage.cost.total_cost`, el costo que informa la propia API.
  scraped (Apify) el costo que anotó el provider en `raw_item`
                  (`_costo_apify_usd`): eventos cobrados × precio del run, con
                  piso de ítems devueltos × precio por ítem, sumando los
                  reintentos de la pregunta y los runs que terminaron FAILED,
                  ABORTED o TIMED-OUT (esos dejan una fila 'error' cuyo
                  `raw_item` trae solo el costo). Fuente 'apify'.
  google_ai_mode  US$ 0,01 por llamada: plan Production de SerpApi
                  (US$ 150 / 15.000 búsquedas). No hay costo por respuesta.

Cuando no se puede calcular —sin `raw_item`, `raw_item` que no es JSON, modelo
sin tarifa, superficie scrapeada cuyo `raw_item` no trae `_costo_apify_usd`— se usa la
tarifa estimada por llamada de `alpha_checkpoint` y la fila se marca con fuente
`tabla`. Nunca 0: una fila sin precio que costara cero haría que el tope no
cortara nunca. Excepción declarada: una fila `status='error'` SIN `raw_item`
cuenta 0, porque el error vino del proveedor antes de responder (HTTP 4xx/5xx,
timeout de conexión) y en ese caso no hay cobro por tokens.

Costo arrastrado (`_costo_intentos_previos_usd`, cualquier plataforma): con
`BQ_REPLACE_ERROR_ROWS=on`, la fila nueva reemplaza en BigQuery a la fila
'error' del mismo `response_id`, y con ella a su `raw_item`. Lo que esa fila
'error' costó (p. ej. los runs de Apify fallidos) viaja en la fila nueva bajo
esta clave y se suma a su costo propio; sin eso, el gasto ya pagado
desaparecería del total del run_id al reanudar. Un `raw_item` que solo trae
esta clave se trata, para el costo propio, como si no hubiera `raw_item`.

Tarifas en USD por millón de tokens, consultadas el 2026-11-18:
  OpenAI     https://developers.openai.com/api/docs/pricing
  Anthropic  https://platform.claude.com/docs/en/about-claude/pricing
  Google     https://aistudio.google.com/docs/pricing  (Flash cambia el 2027-01-01)
  SerpApi    https://serpapi.com/account.json
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from segunlaia.alpha_checkpoint import costo_por_llamada
from segunlaia.providers.api_providers import CLAVE_USOS_PAUSE_TURN
from segunlaia.providers.apify_provider import CLAVE_COSTO_APIFY_USD

log = logging.getLogger("segunlaia.costo_real")

#: USD por búsqueda web, por plataforma.
USD_POR_BUSQUEDA = {"chatgpt": 0.010, "claude": 0.010, "gemini": 0.014}

#: USD por llamada de Google AI Mode vía SerpApi (plan Production).
USD_POR_LLAMADA_SERPAPI = 0.010


@dataclass(frozen=True)
class Tarifa:
    entrada: float
    salida: float
    entrada_cache: float | None = None   # lectura de caché
    escritura_cache: float | None = None  # solo Anthropic


#: (prefijo de modelo, vigente desde 'AAAA-MM-DD' inclusive, tarifa). Se elige el
#: prefijo más largo que calce y, dentro de él, la vigencia más reciente que no
#: sea posterior a la fecha de captura de la fila.
TARIFAS: list[tuple[str, str, Tarifa]] = [
    ("gpt-6.2-sol", "2000-01-01", Tarifa(2.00, 10.0, entrada_cache=0.10)),
    ("chat-latest", "2000-01-01", Tarifa(5.00, 30.0, entrada_cache=0.50)),
    ("gpt-4o", "2000-01-01", Tarifa(2.50, 10.0, entrada_cache=1.25)),
    ("claude-sonnet-5-5", "2000-01-01", Tarifa(2.00, 10.0, entrada_cache=0.10, escritura_cache=2.50)),
    ("claude-sonnet-4-6", "2000-01-01", Tarifa(3.00, 15.0, entrada_cache=0.30, escritura_cache=3.75)),
    ("gemini-3.8-flash", "2000-01-01", Tarifa(0.75, 3.75)),
    ("gemini-3.8-flash", "2027-01-01", Tarifa(1.50, 7.50)),
    ("gemini-3.6-flash", "2000-01-01", Tarifa(0.75, 3.75)),
    ("gemini-3.6-flash", "2027-01-01", Tarifa(1.50, 7.50)),
    ("gemini-4-hydrogen", "2000-01-01", Tarifa(1.50, 7.50)),
]


def tarifa_de(modelo: str | None, fecha: str) -> Tarifa | None:
    if not modelo:
        return None
    modelo = modelo.removeprefix("models/")
    candidatos = [(p, d, t) for p, d, t in TARIFAS if modelo.startswith(p) and d <= fecha[:10]]
    if not candidatos:
        return None
    largo = max(len(p) for p, _, _ in candidatos)
    return max((c for c in candidatos if len(c[0]) == largo), key=lambda c: c[1])[2]


def _n(valor) -> int:
    return int(valor or 0)


def _chatgpt(raw: dict, fecha: str) -> float | None:
    t = tarifa_de(raw.get("model"), fecha)
    u = raw.get("usage")
    if t is None or not u:
        return None
    if "prompt_tokens" in u:
        # Chat Completions (brazo sin búsqueda): otros nombres de campo. Sin
        # esta rama la fila costaba 0 «por usage» (visto en la medición de
        # marcas del 2026-11-19).
        entrada = _n(u.get("prompt_tokens"))
        cache = _n((u.get("prompt_tokens_details") or {}).get("cached_tokens"))
        salida = _n(u.get("completion_tokens"))
    else:
        entrada = _n(u.get("input_tokens"))
        cache = _n((u.get("input_tokens_details") or {}).get("cached_tokens"))
        salida = _n(u.get("output_tokens"))
    busquedas = sum(1 for it in raw.get("output") or [] if it.get("type") == "web_search_call")
    return ((entrada - cache) * t.entrada + cache * (t.entrada_cache or t.entrada)
            + salida * t.salida) / 1e6 + busquedas * USD_POR_BUSQUEDA["chatgpt"]


def _claude_usage(u: dict, t: Tarifa) -> float:
    return (_n(u.get("input_tokens")) * t.entrada
            + _n(u.get("cache_creation_input_tokens")) * (t.escritura_cache or t.entrada)
            + _n(u.get("cache_read_input_tokens")) * (t.entrada_cache or t.entrada)
            + _n(u.get("output_tokens")) * t.salida) / 1e6 + _n(
        (u.get("server_tool_use") or {}).get("web_search_requests")) * USD_POR_BUSQUEDA["claude"]


def _claude(raw: dict, fecha: str) -> float | None:
    t = tarifa_de(raw.get("model"), fecha)
    if t is None or not raw.get("usage"):
        return None
    usos = [raw["usage"], *(raw.get(CLAVE_USOS_PAUSE_TURN) or [])]
    return sum(_claude_usage(u, t) for u in usos)


def _gemini(raw: dict, fecha: str) -> float | None:
    t = tarifa_de(raw.get("model_version"), fecha)
    u = raw.get("usage_metadata")
    if t is None or not u:
        return None
    entrada = _n(u.get("prompt_token_count")) + _n(u.get("tool_use_prompt_token_count"))
    salida = _n(u.get("candidates_token_count")) + _n(u.get("thoughts_token_count"))
    cands = raw.get("candidates") or [{}]
    gm = (cands[0] or {}).get("grounding_metadata") or {}
    consultas = len(gm.get("web_search_queries") or [])
    return (entrada * t.entrada + salida * t.salida) / 1e6 + consultas * USD_POR_BUSQUEDA["gemini"]


def _perplexity(raw: dict, fecha: str) -> float | None:
    total = ((raw.get("usage") or {}).get("cost") or {}).get("total_cost")
    return float(total) if total is not None else None


_POR_PLATAFORMA = {"chatgpt": _chatgpt, "claude": _claude, "gemini": _gemini,
                   "perplexity": _perplexity}


def _costo_apify(crudo) -> float | None:
    """`_costo_apify_usd` del `raw_item` de una fila scrapeada, o None."""
    try:
        raw = json.loads(crudo) if isinstance(crudo, str) else crudo
        valor = raw.get(CLAVE_COSTO_APIFY_USD)
    except (ValueError, TypeError, AttributeError):
        return None
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor < 0:
        return None
    return float(valor)


#: Clave del `raw_item` con el costo de la fila 'error' que esta fila
#: reemplazó en BigQuery (ver docstring del módulo).
CLAVE_COSTO_PREVIO_USD = "_costo_intentos_previos_usd"


def _sin_arrastre(crudo) -> tuple[float, object]:
    """(costo arrastrado, `raw_item` sin la clave del arrastre). Si el
    `raw_item` solo traía esa clave, el segundo valor es `{}`, que
    `_costo_propio` trata como fila sin `raw_item`."""
    try:
        raw = json.loads(crudo) if isinstance(crudo, str) else crudo
        valor = raw.get(CLAVE_COSTO_PREVIO_USD)
    except (ValueError, TypeError, AttributeError):
        return 0.0, crudo
    if valor is None:
        return 0.0, crudo
    resto = {k: v for k, v in raw.items() if k != CLAVE_COSTO_PREVIO_USD}
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor < 0:
        valor = 0.0
    return float(valor), resto


def costo_real_de_fila(fila: dict) -> tuple[float, str]:
    """(USD, fuente) de una fila C1. Fuente: 'usage', 'serpapi', 'apify', 'sin_respuesta'
    o 'tabla' (la estimación por llamada; ver docstring del módulo). Incluye
    el costo arrastrado de la fila 'error' que reemplazó."""
    arrastrado, crudo = _sin_arrastre(fila.get("raw_item"))
    usd, fuente = _costo_propio(fila, crudo)
    return usd + arrastrado, fuente


def _costo_propio(fila: dict, crudo) -> tuple[float, str]:
    platform, method = fila.get("platform"), fila.get("method")
    if method == "api" and platform == "google_ai_mode":
        return USD_POR_LLAMADA_SERPAPI, "serpapi"
    if not crudo:
        if fila.get("status") == "error":
            return 0.0, "sin_respuesta"
        return costo_por_llamada(platform, method), "tabla"
    if method == "scraped":
        anotado = _costo_apify(crudo)
        if anotado is not None:
            return anotado, "apify"
    calcular = _POR_PLATAFORMA.get(platform) if method == "api" else None
    costo = None
    if calcular is not None:
        try:
            raw = json.loads(crudo) if isinstance(crudo, str) else crudo
            costo = calcular(raw, str(fila.get("captured_at") or "9999-12-31"))
        except (ValueError, TypeError, AttributeError) as exc:
            log.warning("raw_item ilegible en %s/%s (%s): se usa la tarifa estimada",
                        platform, method, exc)
    if costo is None:
        return costo_por_llamada(platform, method), "tabla"
    return costo, "usage"


def costo_real_de_filas(filas: list[dict]) -> tuple[float, dict[str, int]]:
    """Suma de `costo_real_de_fila` y cuántas filas salieron de cada fuente."""
    total, fuentes = 0.0, {}
    for fila in filas:
        usd, fuente = costo_real_de_fila(fila)
        total += usd
        fuentes[fuente] = fuentes.get(fuente, 0) + 1
    return total, fuentes
