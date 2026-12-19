"""Orquestación de una corrida: reintentos con backoff, aislamiento por
plataforma (una plataforma caída no tumba la corrida) y garantía de que
NINGUNA tarea se descarta en silencio (flujos alternativos)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from segunlaia.models import HarvestOutcome, HarvestTask, build_row
from segunlaia.providers.base import HarvestProvider, ProviderError

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3          # spec: reintento con backoff hasta 3 veces
BACKOFF_BASE_S = 5.0      # 5s, 10s, 20s


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def harvest_with_retries(
    provider: HarvestProvider,
    tasks: list[HarvestTask],
    sleep=time.sleep,
) -> list[HarvestOutcome]:
    """Ejecuta el batch con hasta MAX_ATTEMPTS intentos y backoff exponencial.
    Si se agotan, devuelve un outcome status='error' POR TAREA con el mensaje
    del último fallo — nunca menos outcomes que tareas."""
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            outcomes = provider.harvest(tasks)
            if len(outcomes) != len(tasks):
                raise ProviderError(
                    f"{provider.platform}/{provider.method} devolvió "
                    f"{len(outcomes)} outcomes para {len(tasks)} tareas"
                )
            return outcomes
        except ProviderError as exc:
            last_error = exc
            log.warning("intento %d/%d falló en %s/%s: %s",
                        attempt, MAX_ATTEMPTS, provider.platform,
                        provider.method, exc)
            if attempt < MAX_ATTEMPTS:
                sleep(BACKOFF_BASE_S * (2 ** (attempt - 1)))
    message = f"agotados {MAX_ATTEMPTS} intentos: {last_error}"
    return [HarvestOutcome(status="error", error_message=message)
            for _ in tasks]


def run_harvest_incremental(
    providers: list[HarvestProvider],
    tasks: list[HarvestTask],
    on_rows,
    on_progress=None,
    sleep=time.sleep,
) -> dict:
    """Ejecuta la corrida entregando las filas POR LOTES — un lote por
    provider, vía `on_rows(rows)` apenas ese provider termina. Un job que
    muere a mitad de corrida no pierde las plataformas ya cosechadas y
    persistidas (la escritura es idempotente: reprocesar completa los huecos).

    `on_progress(summary)` (opcional) se invoca tras cada lote con los
    contadores acumulados. Si una plataforma completa cae, sus tareas quedan
    con status='error' y la corrida CONTINÚA con las demás.
    """
    summary: dict = {"total": len(tasks), "ok": 0, "empty": 0, "error": 0,
                     "platforms_down": [], "by_platform": {}}
    provider_by_key = {(p.platform, p.method): p for p in providers}

    claimed: set[int] = set()
    for key, provider in provider_by_key.items():
        indices = [i for i, t in enumerate(tasks)
                   if (t.platform, t.method) == key]
        claimed.update(indices)
        provider_tasks = [tasks[i] for i in indices]
        if not provider_tasks:
            continue
        outcomes = harvest_with_retries(provider, provider_tasks, sleep=sleep)
        captured_at = _now_iso()
        counts = {"ok": 0, "empty": 0, "error": 0}
        for outcome in outcomes:
            counts[outcome.status] += 1
        down = counts["ok"] == 0 and counts["empty"] == 0
        if down:
            summary["platforms_down"].append(f"{key[0]}/{key[1]}")
        # by_platform (C7, 2026-09-01): desglose por plataforma/método del
        # batch que ACABA de completar en ESTA ejecución — job.py lo usa para
        # actualizar SOLO la contribución de esta plataforma en Firestore,
        # sin pisar el resto (ver run_state.py).
        #
        # platform_detail (2026-09-01, hallazgo alias-vs-snapshot, ver
        # docs/FUNDAMENTOS.md §2): el modelo/versión que el PROVEEDOR reportó de
        # verdad en su respuesta (lo mismo que puebla platform_detail en
        # C1) — se toma del primer outcome con el campo no vacío. Si el
        # batch entero fue error (nunca llegó a responder), queda '' y
        # job.py cae al modelo CONFIGURADO (ver _platform_updates_from_summary).
        reported_model = next(
            (o.platform_detail for o in outcomes if o.platform_detail), "")
        summary["by_platform"][f"{key[0]}/{key[1]}"] = {
            "total": len(provider_tasks), **counts, "down": down,
            "platform_detail": reported_model,
        }
        rows = []
        for task, outcome in zip(provider_tasks, outcomes):
            rows.append(build_row(task, outcome, captured_at))
            summary[outcome.status] += 1
        on_rows(rows)
        if on_progress:
            on_progress(dict(summary))

    unclaimed = [tasks[i] for i in range(len(tasks)) if i not in claimed]
    if unclaimed:
        # Tarea sin provider configurado: también se registra, no se descarta.
        captured_at = _now_iso()
        rows = []
        counts_by_key: dict[str, dict] = {}
        for task in unclaimed:
            key = f"{task.platform}/{task.method}"
            outcome = HarvestOutcome(
                status="error",
                error_message=(f"sin provider configurado para "
                               f"{task.platform}/{task.method}"),
            )
            rows.append(build_row(task, outcome, captured_at))
            summary["error"] += 1
            entry = counts_by_key.setdefault(
                key, {"total": 0, "ok": 0, "empty": 0, "error": 0})
            entry["total"] += 1
            entry["error"] += 1
        # Sin provider configurado = 100% error para esa plataforma/método:
        # se registra en by_platform (down=True) para que el total_tasks/
        # counters derivados de C7 no la pierdan. NO se agrega a
        # platforms_down (ese conteo sigue siendo, como antes, solo batches
        # de un provider real que falló — no cambia el comportamiento ya
        # cubierto por test_runner.py).
        for key, counts in counts_by_key.items():
            summary["by_platform"][key] = {
                **counts, "down": True, "platform_detail": "",
            }
        on_rows(rows)
        if on_progress:
            on_progress(dict(summary))
    return summary


def run_harvest(
    providers: list[HarvestProvider],
    tasks: list[HarvestTask],
    sleep=time.sleep,
) -> tuple[list[dict], dict]:
    """Variante en memoria de run_harvest_incremental: acumula todas las
    filas y las devuelve al final. Útil para corridas chicas y tests."""
    rows: list[dict] = []
    summary = run_harvest_incremental(providers, tasks, rows.extend, sleep=sleep)
    return rows, summary
