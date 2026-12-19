"""Entrypoint del job de captura de la batería de la primera prueba.

La captura vigente es `alpha_job.py`; este módulo corre la batería anterior.
Se configura por variables de entorno, porque un job de Cloud Run no recibe
cuerpo:

  RUN_ID          obligatorio — id de la corrida
  PLATFORMS       csv, por omisión: chatgpt,gemini,perplexity,google_ai_mode
  METHODS         csv, por omisión: scraped
  N_RUNS          por omisión 3
  API_LOCALE      por omisión 'cl' (solo el método api; scraped va siempre
                   con 'none')
  API_TEMPERATURE por omisión '0' — temperature de los proveedores api
  API_SEED        opcional — seed fija. Gemini la acepta siempre; ChatGPT
                   solo con API_WEB_SEARCH=off (Chat Completions expone
                   seed, Responses no); Anthropic y Perplexity nunca. Pasarla
                   a un proveedor o modo que no la acepta es un ValueError
                   en api_providers.py: no se ignora en silencio.
  API_WEB_SEARCH  'on' (por omisión) | 'off'. 'on': búsqueda web forzada en
                   los proveedores que lo permiten. 'off': respuesta de
                   memoria, sin herramientas de búsqueda; habilita la seed
                   fija en ChatGPT y fuerza locale='none' en todas las
                   tareas api. Perplexity no tiene modo sin búsqueda:
                   pedirla con 'off' es un ValueError. El valor y el modelo
                   efectivo de cada plataforma quedan registrados en el
                   estado de la corrida (`run_state.py`).
  OPENAI_MODEL / ANTHROPIC_MODEL / GEMINI_MODEL / PERPLEXITY_MODEL
                  modelo por plataforma; por omisión, DEFAULT_MODELS de
                  api_providers.py
  BQ_REPLACE_ERROR_ROWS  'off' (por omisión) | 'on'. 'on': el MERGE de
                   BigQuery (bq.py) reemplaza también las filas existentes
                   con status='error' por la captura nueva, para poder
                   relanzar una corrida que falló (por ejemplo, por un
                   proveedor sin crédito) sin borrar filas a mano. Nunca toca
                   filas 'ok' o 'empty': la condición vive en el SQL. 'off':
                   solo inserta lo que falta; ninguna fila existente cambia.
  GCP_PROJECT     obligatorio para escribir
  BQ_DATASET      por omisión 'segunlaia'
  BRANDS_PATH / CATEGORIES_PATH / PROMPTS_PATH   por omisión: data/*.yaml

Secretos (los inyecta la definición del job desde Secret Manager):
  APIFY_TOKEN, OPENAI_API_KEY, ANTHROPIC_API_KEY, GOOGLE_AI_API_KEY,
  PERPLEXITY_API_KEY

Gemini por API solo OFRECE la búsqueda web: el SDK `google-genai` no expone
cómo forzar la herramienta `google_search` (ver `GeminiApiProvider`). Con
API_WEB_SEARCH=on, Gemini puede responder de memoria en alguna tarea, a
diferencia de ChatGPT y Claude.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

from segunlaia import config as cfg
from segunlaia.providers.apify_provider import ACTOR_BY_PLATFORM, ApifyProvider
from segunlaia.providers.api_providers import (
    AnthropicApiProvider,
    GeminiApiProvider,
    OpenAiApiProvider,
    PerplexityApiProvider,
)
from segunlaia.runner import run_harvest_incremental

log = logging.getLogger("segunlaia.job")

API_PROVIDER_CLASSES = {
    "chatgpt": (OpenAiApiProvider, "OPENAI_API_KEY", "OPENAI_MODEL"),
    "claude": (AnthropicApiProvider, "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"),
    "gemini": (GeminiApiProvider, "GOOGLE_AI_API_KEY", "GEMINI_MODEL"),
    "perplexity": (PerplexityApiProvider, "PERPLEXITY_API_KEY", "PERPLEXITY_MODEL"),
}


def build_providers(platforms: list[str], methods: list[str], env=os.environ) -> list:
    providers = []
    if "scraped" in methods:
        token = (env.get("APIFY_TOKEN") or "").strip()  # .strip(): gotcha trailing newline
        if not token:
            raise SystemExit("Falta APIFY_TOKEN para el método scraped")
        for platform in platforms:
            if platform in ACTOR_BY_PLATFORM:  # claude no tiene actor (D5)
                providers.append(ApifyProvider(platform, token))
    if "api" in methods:
        temperature = float(env.get("API_TEMPERATURE", "0"))
        seed_raw = (env.get("API_SEED") or "").strip()
        seed = int(seed_raw) if seed_raw else None
        search = _parse_web_search(env)
        for platform in platforms:
            if platform not in API_PROVIDER_CLASSES:
                continue
            provider_cls, key_var, model_var = API_PROVIDER_CLASSES[platform]
            api_key = (env.get(key_var) or "").strip()
            if not api_key:
                raise SystemExit(f"Falta {key_var} para {platform}/api")
            model = (env.get(model_var) or "").strip() or None
            # seed=None si no vino API_SEED: nunca se le pasa a un provider
            # que no la soporta (ver ValueError en _ApiProvider.__init__).
            providers.append(provider_cls(api_key, model=model,
                                          temperature=temperature, seed=seed,
                                          search=search))
    return providers


def _parse_web_search(env) -> bool:
    """API_WEB_SEARCH (C6, Fase 2): 'on' (default) | 'off'. Un valor
    desconocido es error de config explícito, no un default silencioso."""
    raw = (env.get("API_WEB_SEARCH") or "on").strip().lower()
    if raw not in ("on", "off"):
        raise ValueError(f"API_WEB_SEARCH inválido: {raw!r} (esperado 'on'/'off')")
    return raw == "on"


def _parse_replace_error_rows(env) -> bool:
    """BQ_REPLACE_ERROR_ROWS: 'on' | 'off' (por omisión). Con 'on', una
    ejecución de recuperación reemplaza las filas `status='error'` existentes
    del mismo `run_id`, sin borrarlas antes (ver segunlaia/bq.py). Con 'off',
    solo se inserta lo que falta y ninguna fila existente cambia."""
    raw = (env.get("BQ_REPLACE_ERROR_ROWS") or "off").strip().lower()
    if raw not in ("on", "off"):
        raise ValueError(
            f"BQ_REPLACE_ERROR_ROWS inválido: {raw!r} (esperado 'on'/'off')")
    return raw == "on"


def _effective_api_locale(env, api_web_search: bool) -> str:
    """Fase 2 (D18): sin búsqueda no hay nada que geolocalizar — se fuerza
    'none' para TODA la corrida, sin importar API_LOCALE (mismo espíritu que
    el degrade de gemini en main(), pero a nivel de corrida completa)."""
    return "none" if not api_web_search else env.get("API_LOCALE", "cl")


def _api_web_search_state(methods: list[str], api_web_search: bool) -> bool | None:
    """C7 (Fase 2, ampliación 2026-08-31): valor a persistir en
    `segunlaia_runs/{run_id}.api_web_search`. `None` cuando 'api' no está en
    `methods` (no aplica — una corrida solo-scraped no tiene modo de
    búsqueda que declarar), nunca un booleano por default que sugiera
    'off' cuando en realidad es 'no corresponde'."""
    return api_web_search if "api" in methods else None


def _api_models_by_platform(providers: list) -> dict[str, str]:
    """C7 (Fase 2, ampliación 2026-08-31): modelo EFECTIVO por plataforma del
    método 'api' — el que corrió de verdad (incluye overrides de
    *_MODEL), no el default de código. `{}` si no hay providers 'api'
    (p.ej. corrida solo-scraped)."""
    return {p.platform: p.model for p in providers if p.method == "api"}


def _declared_platform_keys(tasks: list) -> list[str]:
    """C7 (rediseño por plataforma, 2026-09-01): claves 'plataforma/método'
    que ESTA ejecución cubre, conocidas de antemano por expand_tasks (no hace
    falta esperar a que un batch termine para saber cuántas tareas tiene)."""
    return sorted({f"{t.platform}/{t.method}" for t in tasks})


def _total_tasks_by_key(tasks: list) -> dict[str, int]:
    """C7: cantidad de tareas por 'plataforma/método' en ESTA ejecución."""
    counts: dict[str, int] = {}
    for t in tasks:
        key = f"{t.platform}/{t.method}"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _platform_updates_from_summary(
    summary: dict,
    total_tasks_by_key: dict[str, int],
    model_by_key: dict[str, str],
    platform_started_at: str,
) -> dict[str, dict]:
    """C7 (rediseño por plataforma, 2026-09-01): traduce el `by_platform` del
    runner a la forma que espera `run_state.build_state_doc(platform_updates=)`.
    Cada plataforma que YA completó su batch en esta ejecución queda con
    estado TERMINAL propio (done/done_with_errors/failed, vía
    `run_state.final_state` aplicado a SUS PROPIOS contadores) — independiente
    de si la corrida completa (otras plataformas) sigue 'running'. Esto es lo
    que permite que una recuperación parcial (ej. solo chatgpt tras agotar
    crédito) reporte su propio resultado sin tocar el de las demás.

    `model` (hallazgo alias-vs-snapshot, 2026-09-01; docs/FUNDAMENTOS.md §2):
    prioriza el modelo que el PROVEEDOR reportó de verdad
    (`by_platform[key]['platform_detail']`, lo mismo que puebla
    `platform_detail` en C1) sobre el configurado (`model_by_key`, un alias
    como 'gpt-4o' puede reapuntar a un snapshot distinto entre corridas sin
    que nada lo registre — el mismo riesgo de D19). Cae al configurado SOLO
    si el proveedor no informó nada (batch entero en error, nunca llegó a
    responder). Nunca aplica a métodos != 'api' (scraped no tiene concepto
    de "modelo configurado" que ofrecer como fallback)."""
    from segunlaia.run_state import final_state

    updates: dict[str, dict] = {}
    now = _now_iso()
    for key, counts in (summary.get("by_platform") or {}).items():
        platform_counters = {k: counts[k] for k in ("ok", "empty", "error")}
        if key.endswith("/api"):
            model = counts.get("platform_detail") or model_by_key.get(key)
        else:
            model = None
        updates[key] = {
            "state": final_state(platform_counters),
            "total_tasks": total_tasks_by_key.get(key, counts["total"]),
            "counters": platform_counters,
            "started_at": platform_started_at,
            "finished_at": now,
            "model": model,
        }
    return updates


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    env = os.environ
    run_id = env.get("RUN_ID")
    if not run_id:
        log.error("RUN_ID es obligatorio")
        return 2
    # Defaults C6 (2026-08-28, vigentes también en POC 1.1): sin overrides,
    # el job sigue corriendo solo 'scraped' con las 4 plataformas con actor
    # (retrocompatibilidad con la POC 1.0). La corrida API de la POC 1.1
    # (D16-D18) se dispara con overrides EXPLÍCITOS:
    # PLATFORMS=chatgpt,gemini,perplexity,claude METHODS=api (claude entra —
    # su única vía es api; google_ai_mode sale — sin api). Ver docstring del
    # módulo y C6.
    platforms = [p for p in env.get(
        "PLATFORMS", "chatgpt,gemini,perplexity,google_ai_mode"
    ).split(",") if p]
    methods = [m for m in env.get("METHODS", "scraped").split(",") if m]
    levels = [l for l in env.get("LEVELS", "brand,category").split(",") if l]
    api_web_search = _parse_web_search(env)
    api_locale = _effective_api_locale(env, api_web_search)
    run_config = cfg.RunConfig(
        run_id=run_id, platforms=platforms, methods=methods,
        n_runs=int(env.get("N_RUNS", "3")),
        api_locale=api_locale,
    )
    data_dir = cfg.DATA_DIR
    brands = cfg.load_brands(Path(env.get("BRANDS_PATH", data_dir / "brands.yaml")))
    categories = cfg.load_categories(
        Path(env.get("CATEGORIES_PATH", data_dir / "categories.yaml")))
    prompts = cfg.load_prompts(Path(env.get("PROMPTS_PATH", data_dir / "prompts.yaml")))
    prompts = cfg.filter_prompts_by_level(prompts, levels)  # selector LEVELS (C6)

    tasks = cfg.expand_tasks(run_config, brands, categories, prompts)
    # Gemini API no soporta locale='cl' (hallazgo): esas tareas van con 'none'.
    tasks = [
        t.__class__(**{**t.__dict__, "locale": "none"})
        if t.method == "api" and t.platform == "gemini" and t.locale == "cl" else t
        for t in tasks
    ]
    log.info("corrida %s: %d tareas (%s × %s × n_runs=%d)",
             run_id, len(tasks), platforms, methods, run_config.n_runs)

    providers = build_providers(platforms, methods)
    project = env.get("GCP_PROJECT")
    started_at = _now_iso()
    # C7 (ver run_state.py): el estado se lleva POR PLATAFORMA y los agregados de
    # nivel-corrida se derivan de ahí en cada escritura, nunca se pasan a
    # mano — así una ejecución PARCIAL sobre un run_id existente (ej.
    # recuperar solo la plataforma que se cayó) actualiza únicamente su
    # propia contribución sin pisar el resto.
    declared_platforms = _declared_platform_keys(tasks)
    total_tasks_by_key = _total_tasks_by_key(tasks)
    model_by_key = {f"{platform}/api": model
                    for platform, model in _api_models_by_platform(providers).items()}
    run_state_kwargs = dict(declared_platforms=declared_platforms,
                            methods=methods, n_runs=run_config.n_runs,
                            started_at=started_at,
                            api_web_search=_api_web_search_state(methods, api_web_search))
    inserted_total = 0

    if project:
        from segunlaia.bq import ensure_schema, write_rows_idempotent
        from segunlaia.run_state import build_state_doc, read_run_state, write_run_state

        # Chequeo de esquema (ver segunlaia/bq.py::ensure_schema): SIEMPRE
        # antes de gastar la primera llamada a un proveedor. Por defecto
        # (AUTO_MIGRATE_SCHEMA=off) aborta con el DDL exacto si el código
        # declara columnas que la tabla real todavía no tiene.
        auto_migrate = (env.get("AUTO_MIGRATE_SCHEMA") or "off").strip().lower() == "on"
        ensure_schema(_bq_client(project), project,
                     env.get("BQ_DATASET", "segunlaia"), auto_migrate=auto_migrate)

        fs_client = _fs_client(project)
        existing_doc = read_run_state(fs_client, run_id)
        existing_doc = build_state_doc(
            run_id, "running", existing=existing_doc, **run_state_kwargs)
        write_run_state(fs_client, existing_doc)
        replace_error_rows = _parse_replace_error_rows(env)

        def persist(rows: list[dict]) -> None:
            # Persistencia INCREMENTAL (una plataforma a la vez): si el job
            # muere a mitad de corrida, lo ya cosechado queda en BigQuery.
            nonlocal inserted_total
            if rows:
                inserted_total += write_rows_idempotent(
                    _bq_client(project), project,
                    env.get("BQ_DATASET", "segunlaia"), rows,
                    replace_error_rows=replace_error_rows)

        def progress(partial: dict) -> None:
            nonlocal existing_doc
            platform_updates = _platform_updates_from_summary(
                partial, total_tasks_by_key, model_by_key, started_at)
            existing_doc = build_state_doc(
                run_id, "running", existing=existing_doc,
                platform_updates=platform_updates, **run_state_kwargs)
            write_run_state(fs_client, existing_doc)
    else:
        log.warning("GCP_PROJECT no definido: filas NO persistidas (dry run)")
        persist = lambda rows: None  # noqa: E731
        progress = None
        existing_doc = None

    summary = run_harvest_incremental(providers, tasks, persist,
                                      on_progress=progress)
    summary["bq_inserted"] = inserted_total if project else None

    if project:
        from segunlaia.run_state import build_state_doc, final_state, write_run_state
        platform_updates = _platform_updates_from_summary(
            summary, total_tasks_by_key, model_by_key, started_at)
        final_doc = build_state_doc(
            run_id, final_state(summary), existing=existing_doc,
            finished_at=_now_iso(), platform_updates=platform_updates,
            **run_state_kwargs)
        write_run_state(fs_client, final_doc)

    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["error"] == 0 else 1


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _fs_client(project: str):
    from google.cloud import firestore

    return firestore.Client(project=project)


def _bq_client(project: str):
    from google.cloud import bigquery

    return bigquery.Client(project=project)


if __name__ == "__main__":
    sys.exit(main())
