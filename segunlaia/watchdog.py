"""Watchdog de corridas largas y secuenciales — hallazgo real de
producción (2026-09-12): el barrido del Experimento Lente de Audiencia
se colgó **68 minutos**, sin morir ni loguear nada, DESPUÉS de recibir un
200 OK de la API de OpenAI. Evidencia verificada por el operador:

  - La última línea de log fue la respuesta HTTP exitosa
    (`POST https://api.openai.com/v1/responses "HTTP/1.1 200 OK"`) — el
    cuelgue es posterior a recibir la respuesta, no esperando la red.
  - 0% CPU durante todo el cuelgue — no es un bucle ni parseo pesado, es
    un BLOQUEO (I/O, lock, o pool de conexiones esperando indefinidamente).

**Pista real, verificada, no especulativa:** `openai` 3.6.0 (el SDK
instalado) usa `httpx2` como transporte interno — confirmado leyendo la
firma real de `openai.OpenAI.__init__` (`http_client: httpx2.Client |
None`), un cliente DISTINTO del `httpx` que usan `SerpApiProvider`/
`PerplexityApiProvider` en este proyecto. El default de timeout del SDK
(`openai._base_client.DEFAULT_TIMEOUT` = `Timeout(connect=5.0, read=600,
write=600, pool=600)`, verificado contra el paquete instalado) debería
haber cortado esto en 10 minutos — que el cuelgue real haya durado 68
minutos sugiere que ese timeout NO se está honrando en `httpx2` 2.12.0 en
algún escenario (hipótesis razonable, no confirmada con un repro aislado:
agotamiento/deadlock del pool de conexiones tras cientos de llamadas
secuenciales sobre el mismo cliente reusado, que es exactamente el patrón
de uso de este proyecto — un solo `OpenAiApiProvider` reusado para cientos
de tareas).

**Por qué la mitigación es un watchdog EXTERNO y no "arreglar el timeout":**
un timeout configurado (`api_providers.py` ahora también lo pasa
explícito, ver ese módulo) depende de que la capa que se cuelga LO
RESPETE — si el bug está en el manejo del propio timeout (la hipótesis de
arriba), configurar uno más explícito no lo garantiza. Un watchdog en un
HILO APARTE no depende de que el código bloqueado coopere: lo mata desde
afuera, sin importar en qué capa (SDK, parsing, lo que sea) ocurrió el
bloqueo. Con la resumibilidad ya existente
(`segunlaia.bq.existing_response_ids`), matar el proceso y relanzar el
MISMO `RUN_ID` es seguro — se pierde como mucho la unidad que estaba en
vuelo, nunca las ya completadas.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("segunlaia.watchdog")

# 10 min — generoso contra los ~20-30s que tarda una llamada real (incluso
# con los 3 reintentos de harvest_with_retries y su backoff, el peor caso
# normal queda muy por debajo de esto). Ver docstring del módulo.
DEFAULT_TIMEOUT_S = 600.0


class Watchdog:
    """Hilo en background que exige un `heartbeat()` cada `timeout_s`
    segundos como máximo — si no llega, corre `on_timeout(elapsed,
    context)`. El default de `on_timeout` loguea CRITICAL y mata el
    proceso entero con `os._exit()`: a diferencia de lanzar una excepción
    o pedirle al hilo principal que se detenga, `os._exit()` desde OTRO
    hilo termina el proceso aunque el hilo principal esté genuinamente
    bloqueado (no coopera, no puede cooperar — por eso el watchdog no
    depende de él)."""

    def __init__(
        self,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        on_timeout=None,
        check_interval_s: float = 5.0,
        clock=time.monotonic,
    ):
        self._timeout_s = timeout_s
        self._check_interval_s = check_interval_s
        self._clock = clock
        self._on_timeout = on_timeout or self._default_on_timeout
        self._last_heartbeat = clock()
        self._context = ""
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._fired = False
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="segunlaia-watchdog")

    def start(self) -> None:
        self._thread.start()

    def heartbeat(self, context: str = "") -> None:
        """Llamar cada vez que el trabajo protegido avanza — reinicia el
        reloj del watchdog. `context` (opcional) queda disponible para el
        mensaje de timeout (ej. "superficie X, marca Y, arm Z")."""
        with self._lock:
            self._last_heartbeat = self._clock()
            if context:
                self._context = context

    def stop(self) -> None:
        """Detiene el hilo — llamar SIEMPRE al terminar el trabajo
        protegido (éxito o excepción manejada), para que el watchdog no
        dispare después de que ya no hay nada que vigilar."""
        self._stop_event.set()

    def _run(self) -> None:
        while not self._stop_event.wait(self._check_interval_s):
            with self._lock:
                elapsed = self._clock() - self._last_heartbeat
                context = self._context
                if elapsed <= self._timeout_s or self._fired:
                    continue
                self._fired = True
            self._on_timeout(elapsed, context)
            return

    def _default_on_timeout(self, elapsed: float, context: str) -> None:
        log.critical(
            "WATCHDOG: %.0fs sin heartbeat (límite %.0fs) — contexto: %s. "
            "Terminando el proceso (os._exit) — un cuelgue no puede quedar "
            "invisible. Es seguro relanzar el MISMO RUN_ID: la corrida es "
            "resumible sin re-pagar lo ya capturado (bq.existing_response_ids).",
            elapsed, self._timeout_s, context or "(sin contexto)",
        )
        os._exit(1)
