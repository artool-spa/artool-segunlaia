"""Modelos del harvester: tareas, resultados y filas del contrato C1.

El schema normativo de `raw_responses` vive en el contrato C1. Este módulo
implementa sus reglas: `response_id` determinístico, normalización de
`sources`, semántica de `status`.
"""
from __future__ import annotations

import re

import hashlib
import json
from dataclasses import dataclass, field

from segunlaia.redirectores import dominio_de_fuente, dominio_de_url

# LOS VALORES LEGALES de `platform` en C1 — NO el set del barrido de rutina.
#
# Los dos conceptos comparten nombre en la cabeza de todos y durante meses
# también compartieron contenido, porque las cinco primeras plataformas
# tenían brazo `api`. `copilot` (2026-09-21) es la primera SOLO-SCRAPEADA:
# existe `copilot/scraped` y NO existe `copilot/api`.
#
# CONSECUENCIA PARA QUIEN AGREGUE LA PRÓXIMA: iterar esta tupla con
# `method="api"` inventa superficies que no existen. El set de la rutina
# vive en `alpha_job.DEFAULT_PLATFORMS`; los tests lo leen de ahí
# (`PLATAFORMAS_DE_RUTINA` en tests/test_alpha_config.py). Esta conflación
# ya fosilizó el total de 36.783 en un test y solo se hizo visible por
# casualidad, al entrar la primera plataforma scraped-only.
PLATFORMS = ("chatgpt", "gemini", "perplexity", "google_ai_mode", "claude",
             "copilot")
METHODS = ("scraped", "api")
# 'induction' (C8, Experimento Lente de Audiencia, 2026-09-12): turno 1 de
# una conversación A2b — se persiste (nunca se descarta) pero
# queda fuera del scoring. Nunca lo produce la batería normal (P1-P7); solo
# lo asignaba el ejecutor de ese experimento, que no viene en este repositorio.
STATUSES = ("ok", "error", "empty", "induction")

# Batería Alpha v3.1 (2026-09-19): registros de vocabulario del dominio.
# El hallazgo que los justifica está en docs/FUNDAMENTOS.md §9 — el
# vocabulario del dominio explica casi todo el efecto sobre la respuesta
# (+0,42 a +0,49 de macro-F1 contra 0,013 de piso de ruido del juez),
# mientras que declarar la identidad del hablante no aporta nada
# (-0,014/-0,014/+0,004). Por eso la batería varía LAS PALABRAS, no la
# persona.
#
# TRES, no cuatro: `periodistico` se descartó y el
# cambio es RETROACTIVO — el análisis de la medición actual también lo
# excluye. Las 5.124 filas ya capturadas se QUEDAN en BigQuery (decisión
# explícita del equipo, por si el ángulo vuelve a servir), así que esta tupla NO
# es el dominio de valores de la columna `registro` en la tabla: es lo que
# la batería GENERA de aquí en adelante. Una relectura de esas filas no
# pasa por `HarvestTask`, así que la validación de más abajo no las alcanza.
#
# Esta tupla y la lista `registros:` de data/reactivos.alpha.yaml tienen que
# declarar lo mismo, en el mismo orden: `load_reactivos` lo exige y falla al
# cargar si no. Cambiar una sin la otra es el modo de falla que esa guarda
# existe para hacer ruidoso — ver el encabezado del YAML.
#
# CÓMO SIMULAR UN CAMBIO DE REGISTROS.
# La constante VIVE acá, pero casi todo el mundo la usa a través del binding
# que `config.py` importa (`from segunlaia.models import REGISTROS`).
# Monkeypatchear `cfg.REGISTROS` reasigna SOLO ese binding: `load_reactivos`
# y `expected_alpha_counts` leen el parche y devuelven conteos correctos,
# mientras esta tupla —y con ella la validación de `HarvestTask.registro`,
# más abajo— sigue con la lista vieja. La simulación da bien por la razón
# equivocada y no avisa de que el cambio real es acá. Para simular de
# verdad, parchear `segunlaia.models.REGISTROS`, o mejor, cambiar esta
# línea y correr la suite.
REGISTROS = ("base", "financiero", "laboral")

# Campos de identidad de response_id, en el orden EXACTO del contrato C1.
#
# EXTENSIÓN C8 (Experimento Lente de Audiencia, 2026-09-12) — CRÍTICA:
# `arm`, `audience` y `turn_index` se agregan al final. Sin esto, las filas
# de A0/A1/A2/A3/A2b de una misma marca (mismo run_id/method/platform/
# locale/level/brand_id/category_id=None/prompt_id='P3'/run_index — todas
# reusan prompt_id='P3': "A0 es idéntico a P3") producían el MISMO
# response_id pese a ser 13 consultas reales distintas con `prompt_text`
# distinto (prompt_text NUNCA fue parte del hash, por diseño) — el MERGE
# insert-if-absent (bq.py) se quedaba con la primera y descartaba en
# silencio las otras 12 (regla C1: "una fila existente nunca se
# sobreescribe"). Ver tests/test_models.py::TestAudienceLensHash.
#
# IMPACTO DECLARADO (no oculto): esto cambia el response_id de TODA fila
# calculada con este código, no solo las del experimento — una tarea normal
# de la batería (arm=audience=turn_index=None) ahora serializa 3 campos
# vacíos extra al final de la cadena de identidad. No corrompe datos ya
# persistidos (un response_id viejo simplemente deja de coincidir con el
# nuevo cálculo para el mismo run_id — no hay colisión, hay divergencia); el
# riesgo real es solo si este código corriera sobre un run_id que YA existe
# en BigQuery calculado con la fórmula vieja, cosa que no ocurre en esta
# rama experimental (run_ids nuevos, dedicados). Reportado al operador explícitamente
# — no es una re-litigación silenciosa de C1, es la corrección que el spec
# pidió (§9, "Punto crítico").
#
# EXTENSIÓN ALPHA v3.1 (batería de 13 reactivos × 3 registros, 2026-09-19) —
# MISMA CLASE DE BUG QUE C8, por eso la misma clase de defensa: en esta
# batería una marca genera 15 instancias que comparten run_id/method/
# platform/locale/level/brand_id/category_id/run_index y se distinguen SOLO
# por el reactivo, el registro y si la búsqueda web iba encendida. Sin estos
# tres campos en la cadena de identidad, las 15 colapsan a 1 y el MERGE
# insert-if-absent (bq.py) descarta 14 en silencio — el modo de falla exacto
# que C8 documentó con 12 de cada 13. (Eran 18 y 17 hasta que se descartó el
# registro `periodistico`; la clase de bug es la misma, cambió el conteo.)
# Ver tests/test_models.py::TestAlphaHash.
#
# `dimension` NO entra a propósito: es función de `reactivo_id` (1.1→1,
# 4.3→4), así que no distingue dos tareas que el reactivo ya no distinguiera.
# Un campo redundante en un hash no rompe nada, pero sugiere al que lo lee
# que ahí hay una distinción que no existe.
_IDENTITY_FIELDS = (
    "run_id", "method", "platform", "locale", "level",
    "brand_id", "category_id", "prompt_id", "run_index",
    "arm", "audience", "turn_index",
    "reactivo_id", "registro", "web_search",
)


def response_id(
    *,
    run_id: str,
    method: str,
    platform: str,
    locale: str,
    level: str,
    brand_id: str | None,
    category_id: str | None,
    prompt_id: str,
    run_index: int,
    arm: str | None = None,
    audience: str | None = None,
    turn_index: int | None = None,
    reactivo_id: str | None = None,
    registro: str | None = None,
    web_search: bool | None = None,
) -> str:
    """Hash determinístico de identidad (regla C1, extendida por C8 y por la
    batería Alpha): sha256 de los campos de `_IDENTITY_FIELDS` unidos por
    "|", con nulls serializados como cadena vacía.

    `arm`/`audience`/`turn_index` son None (⇒ "") fuera del Experimento
    Lente de Audiencia; `reactivo_id`/`registro`/`web_search` son None fuera
    de la batería Alpha. Ver la nota de impacto arriba."""
    values = {
        "run_id": run_id, "method": method, "platform": platform,
        "locale": locale, "level": level, "brand_id": brand_id,
        "category_id": category_id, "prompt_id": prompt_id,
        "run_index": run_index, "arm": arm, "audience": audience,
        "turn_index": turn_index, "reactivo_id": reactivo_id,
        "registro": registro, "web_search": web_search,
    }
    identity = "|".join(
        "" if values[f] is None else str(values[f]) for f in _IDENTITY_FIELDS
    )
    return hashlib.sha256(identity.encode()).hexdigest()


def domain_of(url: str) -> str:
    """Dominio normalizado de una URL DIRECTA (netloc sin `www.`).

    Para derivar el dominio de una FUENTE usa `dominio_de_fuente`: hay URLs
    que no son la fuente sino un envoltorio de redirección, y para esas el
    netloc es el host del redirector. Ver `segunlaia/redirectores.py`."""
    return dominio_de_url(url)


def normalize_sources(raw_sources: list[dict] | None) -> list[dict]:
    """Normaliza sources del proveedor al struct C1
    (title/url/domain/position). Conserva las URLs tal cual (los marcadores
    tipo utm_source sirven para verificar correspondencia de plataforma).

    `domain` NO es siempre el netloc de `url`: cuando la URL es un
    envoltorio de redirección declarado, ese netloc sería el host del
    redirector —un único "dominio" para toda la superficie, el defecto que
    `redirectores.py` documenta— y el dominio real sale del `title`. La
    condición es la FORMA DE LA URL, no la plataforma: el mismo `gemini`
    tiene un brazo envuelto (`api`, 37.046 fuentes) y uno con URLs reales
    (`scraped`, 1.382). Desvío respecto de la letra de C1 ("`domain` =
    netloc sin www."), autorizado por el operador el 2026-09-22 y reportado para que
    C1 se actualice."""
    out: list[dict] = []
    for i, src in enumerate(raw_sources or [], start=1):
        url = src.get("url") or ""
        title = src.get("title")
        out.append({
            "title": title,
            "url": url,
            # `icono` no viaja a C1: solo informa el dominio de un envoltorio
            # que lo declara (`Redirector.dominio_en == 'icono'`).
            "domain": dominio_de_fuente(title, url, src.get("icono")),
            "position": i,
        })
    return out


@dataclass(frozen=True)
class HarvestTask:
    """Una consulta a ejecutar: identidad completa de la fila C1 resultante.

    Campos `arm`..`variant_of` (C8, Experimento Lente de Audiencia):
    todos NULLABLE, todos None fuera de ese experimento — cero impacto en la
    batería normal (P1-P7) salvo el cambio de `response_id` documentado en
    `_IDENTITY_FIELDS` arriba."""
    run_id: str
    method: str          # 'scraped' | 'api'
    platform: str
    locale: str          # 'cl' | 'none' — scraped SIEMPRE 'none' (D6)
    level: str           # 'brand' | 'category'
    brand_id: str | None
    category_id: str | None
    prompt_id: str
    prompt_text: str     # texto final, con {marca}/{categoria} sustituidos
    run_index: int
    # --- C8: Experimento Lente de Audiencia (todos nullable) ---
    arm: str | None = None                # 'A0'|'A1'|'A2'|'A3'|'A2b'
    audience: str | None = None           # 'general'|'inversionista'|'postulante'|'periodista'
    induction_mode: str | None = None     # 'none'|'explicit'|'implicit'|'placebo'
    preamble_id: str | None = None        # id del preámbulo en el panel
    turn_count: int | None = None         # 1 | 2
    turn_index: int | None = None         # 1 | 2 (posición del turno)
    conversation_id: str | None = None    # agrupa los turnos de una conversación
    variant_of: str | None = None         # 'P3' en este experimento
    # --- Batería Alpha v3.1 (2026-09-19, todos nullable) ---
    reactivo_id: str | None = None        # '1.1'..'5.2' (data/reactivos.alpha.yaml)
    dimension: int | None = None          # 1..5 — dimensión del reactivo
    registro: str | None = None           # uno de REGISTROS
    web_search: bool | None = None        # True/False por TAREA; None = no aplica

    def __post_init__(self) -> None:
        if self.method not in METHODS:
            raise ValueError(f"method inválido: {self.method}")
        if self.platform not in PLATFORMS:
            raise ValueError(f"platform inválida: {self.platform}")
        if self.method == "scraped" and self.locale != "none":
            # Regla D6: los actores de Apify no exponen configuración de locale.
            raise ValueError("method='scraped' exige locale='none' (D6)")
        if self.registro is not None and self.registro not in REGISTROS:
            raise ValueError(f"registro inválido: {self.registro!r}")
        # Una tarea Alpha sin `registro` sería una tarea cuyo response_id no
        # distingue el registro: exactamente la colisión que _IDENTITY_FIELDS
        # viene a evitar. Se rechaza al construirla, no aguas abajo.
        if self.reactivo_id is not None and self.registro is None:
            raise ValueError(
                f"reactivo_id={self.reactivo_id!r} exige registro "
                f"(sin él, las instancias de un mismo reactivo colisionan "
                f"en response_id)"
            )

    @property
    def response_id(self) -> str:
        return response_id(
            run_id=self.run_id, method=self.method, platform=self.platform,
            locale=self.locale, level=self.level, brand_id=self.brand_id,
            category_id=self.category_id, prompt_id=self.prompt_id,
            run_index=self.run_index, arm=self.arm, audience=self.audience,
            turn_index=self.turn_index, reactivo_id=self.reactivo_id,
            registro=self.registro, web_search=self.web_search,
        )


@dataclass
class HarvestOutcome:
    """Lo que devuelve un provider para una tarea."""
    answer_text: str = ""
    sources: list[dict] = field(default_factory=list)      # ya normalizadas C1
    query_fan_out: list[str] = field(default_factory=list)
    status: str = "ok"                                      # 'ok' | 'error' | 'empty'
    error_message: str | None = None
    provider_run_id: str | None = None
    latency_ms: int | None = None
    platform_detail: str = ""
    raw_item: str | None = None                             # JSON string del payload crudo


#: Secretos que una excepción de terceros puede arrastrar hasta `error_message`.
#:
#: POR QUÉ ACÁ Y NO EN CADA PROVIDER. Cuatro puntos interpolan una excepción
#: cruda —`serpapi_provider.py:366` y tres en `api_providers.py`— y el próximo
#: provider va a agregar un quinto. `build_row` es el borde ÚNICO por donde
#: pasa toda fila antes de BigQuery: saneando acá no hay camino que se escape,
#: ni hoy ni cuando alguien agregue una superficie.
#:
#: POR QUÉ NO ALCANZA EL FILTRO DE LOGGING. `serpapi_provider` instala uno al
#: importarse que redacta `api_key=` de cualquier record. Protege los LOGS.
#: `error_message` nunca pasa por ese filtro: va derecho a una columna de
#: BigQuery que leen otros equipos, y una fila persiste mucho más que un log
#: rotado.
#:
#: SerpApi lleva la llave en la query string, y los errores de `httpx` y de
#: los SDK suelen incluir la URL de la petición. De ahí el primer patrón; los
#: otros cubren las formas habituales de credencial en header o cuerpo.
_PATRONES_SENSIBLES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(api[_-]?key=)[^&\s\"'>]+", re.I), r"\1***REDACTADO***"),
    (re.compile(r"(access[_-]?token=|token=)[^&\s\"'>]+", re.I), r"\1***REDACTADO***"),
    (re.compile(r"(?i)(authorization:\s*bearer\s+)\S+", re.I), r"\1***REDACTADO***"),
    (re.compile(r"(?i)\b(sk-[A-Za-z0-9_\-]{8,})"), "***REDACTADO***"),
)


def sanear_error_message(texto: str | None) -> str | None:
    """Quita credenciales del texto que va a persistirse.

    Redacta EL VALOR y conserva el nombre del parámetro: un
    `api_key=***REDACTADO***` sigue diciendo qué falló y por dónde, que es
    para lo que existe la columna. Borrar el texto entero cambiaría un
    problema de seguridad por uno de diagnóstico.
    """
    if not texto:
        return texto
    for patron, reemplazo in _PATRONES_SENSIBLES:
        texto = patron.sub(reemplazo, texto)
    return texto


def build_row(task: HarvestTask, outcome: HarvestOutcome, captured_at: str) -> dict:
    """Fila C1 completa a partir de tarea + resultado."""
    if outcome.status not in STATUSES:
        raise ValueError(f"status inválido: {outcome.status}")
    if outcome.status == "error" and not outcome.error_message:
        raise ValueError("status='error' exige error_message (no descarte silencioso)")
    return {
        "response_id": task.response_id,
        "run_id": task.run_id,
        "captured_at": captured_at,
        "method": task.method,
        "platform": task.platform,
        "platform_detail": outcome.platform_detail,
        "locale": task.locale,
        "level": task.level,
        "brand_id": task.brand_id,
        "category_id": task.category_id,
        "prompt_id": task.prompt_id,
        "prompt_text": task.prompt_text,
        "run_index": task.run_index,
        "answer_text": outcome.answer_text or "",
        "sources": outcome.sources,
        "query_fan_out": outcome.query_fan_out,
        "status": outcome.status,
        "error_message": sanear_error_message(outcome.error_message),
        "provider_run_id": outcome.provider_run_id,
        "latency_ms": outcome.latency_ms,
        "raw_item": outcome.raw_item,
        # C8 — todas nullable, None fuera del Experimento Lente de Audiencia.
        "arm": task.arm,
        "audience": task.audience,
        "induction_mode": task.induction_mode,
        "preamble_id": task.preamble_id,
        "turn_count": task.turn_count,
        "turn_index": task.turn_index,
        "conversation_id": task.conversation_id,
        "variant_of": task.variant_of,
        # Batería Alpha v3.1 — nullable, None fuera de esa batería.
        # `web_search` es columna (y no solo `segunlaia_runs/{run_id}` de C7,
        # como en la POC 1.1) porque en Alpha el modo de búsqueda varía FILA
        # A FILA dentro de una misma corrida: 3.1/3.2/3.3 corren en los dos
        # brazos. Un campo a nivel de corrida ya no alcanza para saber si
        # ESTA fila buscó.
        "reactivo_id": task.reactivo_id,
        "dimension": task.dimension,
        "registro": task.registro,
        "web_search": task.web_search,
    }


def raw_item_json(item: dict) -> str:
    return json.dumps(item, ensure_ascii=False)
