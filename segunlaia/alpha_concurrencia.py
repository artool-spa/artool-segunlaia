"""Paralelización de llamadas DENTRO de un trozo, con manejo de límite de
tasa.

POR QUÉ: el barrido corre secuencial y son días enteros por medición. La POC
eran 1.536 llamadas y el problema no existía.

DE DÓNDE SALE EL NÚMERO, porque cambió dos veces y conviene no volver a
arrastrarlo mal. La cifra original —"43.188 llamadas, ~20 días"— era la de
la OPCIÓN E, y sus 487 horas incluían `chatgpt/scraped` a 142 s por llamada:
311 de esas 487 horas eran solo scraping (ver alpha_checkpoint.py). Desde
entonces se movieron dos cosas:

  · `chatgpt/scraped` SALIÓ de la rutina y entró `perplexity` (5,8 s), o sea
    que se fue justamente lo que dominaba el reloj;
  · el 21-09-2026 se descartó el registro `periodistico`: 43.188 -> 36.783.

Con las 5 superficies api de hoy quedan ~176 horas escaladas al conteo
nuevo, del orden de **8 días**, no 20. El argumento de paralelizar se
sostiene igual —una medición que toma más de una semana en serie es
inmanejable—, pero el "~20 días" ya no describe la rutina y presupuestarlo
sería presupuestar de más. La estimación fina no se volvió a medir; si
alguien la necesita exacta, hay que cronometrar, no escalar.

DÓNDE VA EL PARALELISMO — Y DÓNDE NO. Se paraleliza DENTRO del trozo; el
trozo sigue siendo la unidad de persistencia y de checkpoint. Paralelizar
trozos enteros habría roto las dos propiedades que el troceo compró:
  · el chequeo de "registros completos" deja de ser exacto si hay varias
    marcas a medio despachar a la vez;
  · la pérdida ante una caída deja de estar acotada a un trozo.

CÓMO, SIN TOCAR `runner.py`: esto es un `HarvestProvider` que envuelve a
otro y reparte sus tareas en un pool de hilos. Para
`run_harvest_incremental` es un provider más, así que los reintentos, el
aislamiento por plataforma, el armado de filas y los contadores siguen
funcionando igual.

QUÉ SE LE ENTREGA AL PROVIDER REAL: GRUPOS, NO TAREAS SUELTAS
(corrección del 2026-09-21 — el defecto costó un factor diez de reloj).

Hasta hoy el envoltorio delegaba de a UNA tarea (`inner.harvest([task])`).
Para los 5 providers `api` eso es correcto: una llamada HTTP por pregunta.
Para `ApifyProvider` era un desastre silencioso: sabe partir en lotes de 25
—porque un run del actor acepta muchas queries— pero nunca recibía más de
una, así que **cada pregunta se convertía en una corrida completa del
actor** y pagaba su arranque y su apagado.

Medido contra Apify en producción, corriendo las 220 preguntas de categoría
de Copilot:

  corridas del actor terminadas : 27  (una por pregunta, no una por lote)
  mediana por corrida           : 95 s   (min 50 · max 423)

  de a una  : 220 preguntas / concurrencia 3 x 95 s  = 116 min
  en lotes  : 9 lotes / concurrencia 3 x ~250 s      =  12 min

Nada fallaba. El resultado y el costo en dólares eran idénticos; lo único
que se pagaba de más era el reloj. Por eso hacía falta que el mecanismo
fuera EXPLÍCITO y no una coincidencia entre dos módulos: ahora el provider
DECLARA su agrupamiento (`HarvestProvider.agrupar`, una partición de las
posiciones de la entrada) y el envoltorio lo respeta. El default de la
interfaz es una tarea por grupo, o sea el comportamiento de siempre para
todo lo `api`.

`concurrencia` sigue significando lo mismo que siempre —LLAMADAS AL
PROVEEDOR en paralelo—, solo que ahora cada llamada puede llevar varias
tareas.

NUNCA PROPAGA UNA EXCEPCIÓN, Y ESO ES DELIBERADO. `harvest_with_retries`
reintenta el BATCH ENTERO ante un `ProviderError`: con trozos de cientos de
tareas, un fallo en la última haría re-pagar todas las anteriores. Acá el
reintento es POR GRUPO, así que un 429 en una llamada no re-paga las otras
499. El wrapper convierte lo que no se pudo recuperar en un outcome
`status='error'` — que es la regla de siempre (C1: ninguna tarea se
descarta en silencio), solo que resuelta un nivel más abajo.

QUÉ PASA CON LAS 24 QUE IBAN BIEN cuando un lote de 25 falla entero.
Un grupo que agota sus intentos NO se marca entero en error: **cae a
individual**. Cada una de sus tareas se vuelve a despachar sola, en
paralelo, con su propio presupuesto de reintentos.

  · No "todas a error": cuando el actor se cae no hay resultado parcial que
    rescatar, pero tampoco hay evidencia de que las 25 estén malas. Lo
    típico es que UNA query envenene la corrida. Marcarlas todas convierte
    un agujero de 1 fila en uno de 25 — y el checkpoint las cuenta como
    preguntadas, así que el agujero además queda tapado.
  · No "reintentar el lote hasta agotar `MAX_INTENTOS`": re-pagar 25 queries
    cuatro veces para descubrir que una está mala es caro y no diagnostica
    nada. Por eso el grupo tiene un presupuesto CORTO
    (`MAX_INTENTOS_GRUPO`) y el resto se gasta en la caída a individual,
    que sí aísla al culpable.
  · La caída es de UN nivel: los grupos de la segunda vuelta son de una
    tarea y no pueden volver a caer. El peor caso son `MAX_INTENTOS_GRUPO`
    corridas del lote más `MAX_INTENTOS` por tarea — del mismo orden que el
    peor caso de hoy sin agrupar, y solo se llega ahí cuando el lote ya
    falló dos veces.

DÓNDE QUEDA EL WATCHDOG. El heartbeat sigue siendo UNO POR TAREA
COMPLETADA, pero con lotes las tareas completan de a 25 y el hueco entre
latidos pasa a ser la duración de un lote, no la de una pregunta. Eso
excede el default de 600 s del watchdog, y por eso `alpha_job.py` sube el
default cuando hay un provider que agrupa en juego (ver
`watchdog_timeout_de`).

EL REINTENTO NO PUEDE CONTAR DOBLE EN EL DESPACHO. El ejecutor cuenta
TAREAS (`len(trozo)`), no llamadas, y este wrapper devuelve exactamente un
outcome por tarea pase lo que pase — el runner ya lo exige y lo verifica.
Un reintento es invisible para el contador, que es lo que mantiene válido
el checkpoint.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from segunlaia.models import HarvestOutcome, HarvestTask
from segunlaia.providers.base import HarvestProvider, validar_particion

log = logging.getLogger("segunlaia.alpha_concurrencia")

#: Llamadas en paralelo por defecto. Conservador a propósito: preferimos
#: subir con evidencia antes que descubrir el techo de un proveedor con
#: miles de llamadas en vuelo, y Claude —que es el cuello— es también el
#: más caro de reventar contra un 429.
CONCURRENCIA_DEFAULT = 4

#: Intentos por TAREA (no por trozo). El primero más 3 reintentos.
MAX_INTENTOS = 4

#: Intentos para un GRUPO de más de una tarea, antes de caer a individual.
MAX_INTENTOS_GRUPO = 2

#: Espera base del reintento por límite de tasa, en segundos. Crece
#: exponencial y lleva jitter: sin jitter, N llamadas que chocan contra el
#: mismo 429 reintentan todas EXACTAMENTE a la vez y vuelven a chocar —el
#: rebaño sincronizado es peor que la espera larga.
ESPERA_BASE_TASA_S = 20.0
#: Espera base para un error que NO es de tasa (transitorio de red/SDK).
ESPERA_BASE_ERROR_S = 5.0

# Señales de límite de tasa. El provider envuelve la excepción del SDK en
# ProviderError con el texto, así que se mira el texto Y la excepción
# original vía __cause__ (los SDKs suelen exponer .status_code).
#
# ES DETECCIÓN POR HEURÍSTICA Y HAY QUE SABERLO: si un proveedor cambia el
# texto de su error, un 429 pasa a tratarse como error común — se reintenta
# igual, solo que con la espera corta. Degrada, no rompe. Por eso el
# fallback también reintenta.
_CODIGOS_DE_TASA = (429, 529)
_TEXTOS_DE_TASA = (
    "429", "529", "rate limit", "rate_limit", "ratelimit",
    "too many requests", "quota", "overloaded", "capacity",
)


def es_limite_de_tasa(exc: BaseException) -> bool:
    for candidata in (exc, getattr(exc, "__cause__", None)):
        if candidata is None:
            continue
        if getattr(candidata, "status_code", None) in _CODIGOS_DE_TASA:
            return True
        if getattr(getattr(candidata, "response", None), "status_code",
                   None) in _CODIGOS_DE_TASA:
            return True
    texto = f"{exc} {getattr(exc, '__cause__', '')}".lower()
    return any(señal in texto for señal in _TEXTOS_DE_TASA)


#: Prefijo del `error_message` de una tarea que NO se pudo hacer porque la
#: cuota DIARIA del proveedor se agotó (Gemini con búsqueda: 1.500/día por
#: proyecto). No es un error de la pregunta: mañana se puede hacer. El
#: ejecutor (`alpha_job`) reconoce el prefijo y NO persiste esa fila, para
#: que no quede como `status='error'` definitivo que impida recapturarla.
MARCA_CUOTA_DIARIA = "CUOTA_DIARIA_AGOTADA"

#: Señales de que el 429 es de cuota DIARIA y no de tasa por minuto. Los
#: `quotaId` de Google la llevan en el nombre (`...RequestsPerDay...`).
#: HEURÍSTICA sobre el texto del error, no verificada contra un 429 diario
#: real de grounding (no hay llamadas pagadas en el desarrollo): si el texto
#: real no calza, el 429 se trata como tasa (comportamiento de siempre).
#: Falso positivo = una tarea queda para mañana, que es el lado seguro.
_TEXTOS_DE_CUOTA_DIARIA = ("perday", "per day", "per_day", "daily", "diaria")


def es_cuota_diaria(exc: BaseException) -> bool:
    """429 por cuota de PEDIDOS POR DÍA: esperar segundos no lo cura."""
    if not es_limite_de_tasa(exc):
        return False
    texto = f"{exc} {getattr(exc, '__cause__', '')}".lower()
    return any(señal in texto for señal in _TEXTOS_DE_CUOTA_DIARIA)


def espera_de_reintento(intento: int, por_tasa: bool,
                        aleatorio=random.random) -> float:
    """Espera exponencial con jitter completo. `intento` es 1-based."""
    base = ESPERA_BASE_TASA_S if por_tasa else ESPERA_BASE_ERROR_S
    tope = base * (2 ** (intento - 1))
    return tope * (0.5 + 0.5 * aleatorio())


class ProviderConcurrente(HarvestProvider):
    """Envuelve un `HarvestProvider` y corre sus tareas en paralelo.

    `on_task_done` se llama al completar CADA tarea (ok o error) — es lo que
    alimenta el heartbeat del watchdog. Ver la nota sobre qué significa "no
    avanza" con N llamadas en vuelo en `alpha_job.py`.
    """

    def __init__(self, inner: HarvestProvider, concurrencia: int = CONCURRENCIA_DEFAULT,
                 max_intentos: int = MAX_INTENTOS,
                 max_intentos_grupo: int = MAX_INTENTOS_GRUPO,
                 sleep=time.sleep, on_task_done=None):
        if concurrencia < 1:
            raise ValueError(f"concurrencia inválida: {concurrencia}")
        self.inner = inner
        self.platform = inner.platform
        self.method = inner.method
        self.concurrencia = concurrencia
        self.max_intentos = max_intentos
        self.max_intentos_grupo = max_intentos_grupo
        self._sleep = sleep
        self._on_task_done = on_task_done
        # Cuentan REINTENTOS (llamadas re-hechas), no tareas afectadas: un
        # 429 sobre un lote de 25 suma 1, igual que un 429 sobre una tarea
        # suelta. Es la misma definición de antes — antes coincidían porque
        # cada llamada llevaba exactamente una tarea.
        self.reintentos_por_tasa = 0
        self.reintentos_por_error = 0
        #: Lotes que agotaron sus intentos y se re-despacharon de a una.
        #: Es el diagnóstico de "algo en este lote está envenenado": si sube,
        #: hay queries que voltean al actor.
        self.grupos_caidos_a_individual = 0
        #: Se levanta con el primer 429 de cuota diaria. Desde ahí las tareas
        #: que faltan NO llaman al proveedor: salen marcadas (MARCA_CUOTA_DIARIA)
        #: sin gastar reintentos ni esperas.
        self.cuota_diaria_agotada = threading.Event()
        self._lock = threading.Lock()

    # Delegación: el resto del sistema mira atributos del provider real
    # (p. ej. `model` para C7, `search` para el ruteo de brazos).
    def __getattr__(self, nombre):
        return getattr(self.inner, nombre)

    def agrupar(self, tasks: list[HarvestTask]) -> list[list[int]]:
        """Delega en el provider real: el envoltorio no inventa grupos.

        La regla de agrupamiento vive con quien la conoce (ver
        `HarvestProvider.agrupar`). Un doble de test o un provider que no
        herede de `HarvestProvider` puede no declararla; en ese caso se
        asume que no agrupa —una tarea por llamada—, que es el
        comportamiento de siempre.
        """
        agrupar_inner = getattr(self.inner, "agrupar", None)
        if agrupar_inner is None:
            return [[i] for i in range(len(tasks))]
        return agrupar_inner(tasks)

    def harvest(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        self.validate_tasks(tasks)
        if not tasks:
            return []
        grupos = self.agrupar(tasks)
        # El agrupamiento es dato de otro módulo: se valida antes de gastar.
        # Un grupo que pierde o duplica una posición dejaría filas sin
        # outcome o escribiría dos veces la misma respuesta, y las dos cosas
        # se descubrirían recién con el trozo ya pagado.
        validar_particion(grupos, len(tasks))
        resultados: list[HarvestOutcome | None] = [None] * len(tasks)

        caidos = self._despachar(tasks, grupos, resultados)
        if caidos:
            # Segunda vuelta: las tareas de los lotes que no salieron, cada
            # una por su cuenta y en paralelo. Grupos de UNA, así que no
            # pueden volver a caer (la recursión termina acá por
            # construcción, no por un contador).
            log.warning(
                "%s/%s: %d lote(s) agotaron %d intentos; %d tarea(s) se "
                "re-despachan de a una para aislar a la culpable",
                self.platform, self.method, len(caidos),
                self.max_intentos_grupo, sum(len(g) for g in caidos))
            sueltas = [[i] for grupo in caidos for i in grupo]
            self._despachar(tasks, sueltas, resultados)

        faltantes = [i for i, o in enumerate(resultados) if o is None]
        if faltantes:
            # No debería poder pasar: la partición está validada y un grupo
            # de una tarea siempre produce outcome. Si pasa, es un error de
            # programación y vale más romper acá que entregarle `None` al
            # runner, que lo escribiría como fila.
            raise RuntimeError(
                f"{self.platform}/{self.method}: {len(faltantes)} tareas sin "
                f"outcome tras despachar (posiciones {faltantes[:10]})")
        return resultados

    def _despachar(self, tasks: list[HarvestTask], grupos: list[list[int]],
                   resultados: list) -> list[list[int]]:
        """Corre `grupos` en el pool y deja cada outcome EN LA POSICIÓN de su
        tarea. Devuelve los grupos que agotaron sus intentos.

        El pareo se hace por posición y no concatenando: el agrupamiento
        reordena (`split_unique_batch_indices` empaqueta codiciosamente), y
        un desfase acá escribiría la respuesta de una marca en la fila de
        otra — sin que nada falle, porque ambas son respuestas válidas.
        """
        workers = min(self.concurrencia, len(grupos))
        with ThreadPoolExecutor(max_workers=workers,
                                thread_name_prefix=f"harvest-{self.platform}") as pool:
            salidas = list(pool.map(
                lambda grupo: self._cosechar_grupo(tasks, grupo), grupos))
        caidos: list[list[int]] = []
        for grupo, outcomes in zip(grupos, salidas):
            if outcomes is None:
                caidos.append(grupo)
                continue
            for posicion, outcome in zip(grupo, outcomes):
                resultados[posicion] = outcome
        return caidos

    def _cosechar_grupo(self, tasks: list[HarvestTask],
                        indices: list[int]) -> list[HarvestOutcome] | None:
        """Una llamada al provider real por las tareas de `indices`.

        Devuelve `None` —y solo si el grupo tiene más de una tarea— cuando
        agotó sus intentos: eso es la señal de "cae a individual". Un grupo
        de una tarea nunca devuelve `None`: agota `max_intentos` y produce
        el outcome de error de siempre.
        """
        lote = [tasks[i] for i in indices]
        es_grupo = len(lote) > 1
        max_intentos = self.max_intentos_grupo if es_grupo else self.max_intentos
        ultimo_error: BaseException | None = None
        for intento in range(1, max_intentos + 1):
            if self.cuota_diaria_agotada.is_set():
                return self._por_cuota_diaria(lote, "cuota ya agotada")
            try:
                outcomes = self.inner.harvest(lote)
                if len(outcomes) != len(lote):
                    # Contrato de `harvest`: un outcome por tarea, en orden.
                    # Si no cuadra no se puede parear nada, y adivinar sería
                    # justamente el desfase silencioso que se evita.
                    raise RuntimeError(
                        f"{self.platform}/{self.method} devolvió "
                        f"{len(outcomes)} outcomes para {len(lote)} tarea(s)")
                return [self._completar(o) for o in outcomes]
            except Exception as exc:
                if es_cuota_diaria(exc):
                    if not self.cuota_diaria_agotada.is_set():
                        log.warning(
                            "%s/%s: CUOTA DIARIA agotada (%s) — no se "
                            "reintenta; lo que falta queda para otro día",
                            self.platform, self.method, exc)
                    self.cuota_diaria_agotada.set()
                    return self._por_cuota_diaria(lote, str(exc))
                ultimo_error = exc
                por_tasa = es_limite_de_tasa(exc)
                with self._lock:
                    if por_tasa:
                        self.reintentos_por_tasa += 1
                    else:
                        self.reintentos_por_error += 1
                if intento >= max_intentos:
                    break
                espera = espera_de_reintento(intento, por_tasa)
                log.warning(
                    "%s/%s %s en %s (intento %d/%d): %s — reintento en %.1fs",
                    self.platform, self.method,
                    "LÍMITE DE TASA" if por_tasa else "error",
                    self._describir(lote), intento, max_intentos, exc, espera)
                self._sleep(espera)
        if es_grupo:
            with self._lock:
                self.grupos_caidos_a_individual += 1
            return None
        # Agotados los intentos de una tarea suelta: outcome de error, nunca
        # una excepción que haría re-pagar el trozo entero (ver docstring).
        return [self._completar(HarvestOutcome(
            status="error",
            error_message=(f"agotados {max_intentos} intentos: "
                           f"{ultimo_error}")))]

    def _por_cuota_diaria(self, lote: list[HarvestTask],
                          detalle: str) -> list[HarvestOutcome]:
        """Un outcome marcado por tarea (el contrato exige uno por tarea).
        Nunca devuelve `None`: un lote no cae a individual por cuota."""
        return [self._completar(HarvestOutcome(
            status="error",
            error_message=f"{MARCA_CUOTA_DIARIA}: {detalle}"[:500]))
            for _ in lote]

    @staticmethod
    def _describir(lote: list[HarvestTask]) -> str:
        if len(lote) == 1:
            return lote[0].prompt_id
        return f"lote de {len(lote)} ({lote[0].prompt_id}...{lote[-1].prompt_id})"

    def _completar(self, outcome: HarvestOutcome) -> HarvestOutcome:
        """Late UNA vez por tarea completada.

        Un lote que cae a individual no late en la primera vuelta: sus
        tareas todavía no completaron. Laten en la segunda, una sola vez —
        si latiera en las dos, el contador de tareas completadas que
        alimenta al watchdog mentiría.
        """
        if self._on_task_done is not None:
            self._on_task_done()
        return outcome
