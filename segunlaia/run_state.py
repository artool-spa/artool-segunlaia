"""Estado de corrida en Firestore `segunlaia_runs/{run_id}` (contrato C7).

T1 escribe; segunlaia-api (T2) lo expone en GET /runs/{run_id}.

ESTADO POR PLATAFORMA. Un mismo `run_id` puede tener varias ejecuciones: por
ejemplo, una recuperación que relanza solo la plataforma que falló
(`PLATFORMS=chatgpt`). BigQuery (C1) lo absorbe solo (mismo `run_id`, mismos
`response_id`, el MERGE reemplaza las filas de error), pero un documento que
se escribiera COMPLETO en cada transición quedaría con la vista estrecha de
la última ejecución: el total de tareas, los modelos y las caídas de las
demás plataformas se perderían.

Por eso el estado se lleva POR PLATAFORMA (`platform_status[<platform>/<método>]`,
persistido dentro del mismo documento) y los agregados de nivel-corrida
(`platforms`, `total_tasks`, `counters`, `platforms_down`, `api_models`) se
DERIVAN de ahí en cada escritura — nunca se pasan a mano. `build_state_doc`
recibe el documento EXISTENTE (`read_run_state`, lectura previa) y una
`platform_updates` con SOLO lo que la ejecución actual completó; el resto de
`platform_status` se conserva tal cual. Una recuperación parcial actualiza
únicamente su propia plataforma. El hecho histórico de una caída se conserva
en `platform_status[<key>].had_failure` (persiste aunque esa plataforma se
recupere después): es información, no ruido a limpiar.

COMPATIBILIDAD: los campos de nivel corrida (`platforms`, `total_tasks`,
`counters`, `platforms_down`, `api_web_search`, `api_models`) conservan
nombre y tipo; `platform_status` (map) es el único campo propio de este
diseño, y un consumidor que no lo conozca lo ignora. `platforms` y
`platforms_down` salen ordenados (`sorted()`).
"""
from __future__ import annotations

from datetime import datetime, timezone

COLLECTION = "segunlaia_runs"

STATES = ("running", "done", "done_with_errors", "failed")

_EMPTY_COUNTERS = {"ok": 0, "empty": 0, "error": 0}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def final_state(counters: dict) -> str:
    """Estado terminal según contadores {'ok','empty','error'}: 'done' si no
    hubo errores, 'done_with_errors' si hubo errores parciales, 'failed' si
    NINGUNA tarea terminó ok/empty (batch o corrida inservible). Se usa tanto
    para el estado GLOBAL de la corrida (con los contadores ya sumados) como
    para el estado de UNA plataforma (con sus propios contadores) — misma
    regla, distinta escala."""
    if counters["error"] == 0:
        return "done"
    if counters["ok"] == 0 and counters["empty"] == 0:
        return "failed"
    return "done_with_errors"


def build_state_doc(
    run_id: str,
    state: str,
    *,
    existing: dict | None,
    declared_platforms: list[str],
    methods: list[str],
    n_runs: int,
    started_at: str,
    finished_at: str | None = None,
    platform_updates: dict[str, dict] | None = None,
    api_web_search: bool | None = None,
) -> dict:
    """Documento C7 completo a escribir — combina `existing` (la corrida tal
    como estaba en Firestore antes de esta llamada, o `None` si `run_id` es
    nuevo) con `platform_updates` (SOLO las plataformas cuyo batch completó
    en ESTA llamada; formato `{'<platform>/<method>': {state, total_tasks,
    counters, started_at, finished_at, model}}`). Las plataformas de
    `existing` que no aparecen en `platform_updates` se conservan intactas —
    esto es lo que permite que una recuperación parcial (mismo `run_id`,
    subconjunto de plataformas) no borre el resto (ver docstring del módulo).

    `declared_platforms` son las claves 'plataforma/método' que ESTA
    ejecución cubre (de `expand_tasks`, conocidas de antemano) — se usan
    solo para que `platforms` (nivel-corrida) muestre el conjunto completo
    desde el primer write 'running', incluso antes de que algún batch
    termine; no crean una entrada en `platform_status` por sí solas.

    `state` sigue siendo un parámetro explícito (no derivado acá) — 'running'
    mientras el job.py que llama sigue en curso; el estado TERMINAL de nivel
    corrida lo decide el llamador con `final_state()` sobre los contadores
    derivados (ver job.py). El estado de CADA plataforma en `platform_status`
    sí es siempre terminal en el momento en que aparece en
    `platform_updates` (una plataforma cuyo batch ya completó no puede
    quedar 'running' — o terminó bien, mal, o entera en error)."""
    if state not in STATES:
        raise ValueError(f"state inválido: {state}")

    platform_status: dict[str, dict] = dict((existing or {}).get("platform_status") or {})
    for key, update in (platform_updates or {}).items():
        prev = platform_status.get(key) or {}
        had_failure = (
            bool(prev.get("had_failure"))
            or prev.get("state") == "failed"
            or update.get("state") == "failed"
        )
        platform_status[key] = {
            "state": update["state"],
            "total_tasks": update["total_tasks"],
            "counters": dict(update.get("counters") or _EMPTY_COUNTERS),
            "started_at": update.get("started_at"),
            "finished_at": update.get("finished_at"),
            "model": update.get("model"),
            "had_failure": had_failure,
        }

    all_keys = set(platform_status) | set(declared_platforms)
    platforms = sorted({key.split("/", 1)[0] for key in all_keys})
    total_tasks = sum(p.get("total_tasks", 0) for p in platform_status.values())
    counters = dict(_EMPTY_COUNTERS)
    for p in platform_status.values():
        c = p.get("counters") or {}
        for k in counters:
            counters[k] += c.get(k, 0)
    platforms_down = sorted(
        key for key, p in platform_status.items() if p.get("state") == "failed"
    )
    api_models = {
        key.split("/", 1)[0]: p["model"]
        for key, p in platform_status.items() if p.get("model")
    }

    prior_started_at = (existing or {}).get("started_at")
    effective_started_at = (
        min(started_at, prior_started_at) if prior_started_at else started_at
    )

    return {
        "run_id": run_id,
        "state": state,
        "platforms": platforms,
        "methods": methods,
        "n_runs": n_runs,
        "total_tasks": total_tasks,
        "started_at": effective_started_at,
        "finished_at": finished_at,
        "counters": counters,
        "platforms_down": platforms_down,
        "api_web_search": api_web_search,
        "api_models": api_models,
        "platform_status": platform_status,
        "updated_at": _now_iso(),
    }


def read_run_state(client, run_id: str) -> dict | None:
    """Lee el documento existente de `run_id`, o `None` si todavía no
    existe. `client` es google.cloud.firestore.Client (o doble con la misma
    superficie: collection().document().get() -> snapshot con .exists y
    .to_dict())."""
    snap = client.collection(COLLECTION).document(run_id).get()
    if not snap.exists:
        return None
    return snap.to_dict()


def write_run_state(client, doc: dict) -> None:
    """`client` es google.cloud.firestore.Client (o doble con la misma
    superficie: collection().document().set())."""
    client.collection(COLLECTION).document(doc["run_id"]).set(doc)
