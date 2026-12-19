"""Paralelización dentro del trozo, límite de tasa y reintentos.

Sin red ni servicios pagados: el provider interno es un doble y el `sleep`
se inyecta, así que los reintentos no cuestan tiempo real.
"""
import threading
import time

import pytest

from segunlaia.alpha_concurrencia import (
    MAX_INTENTOS,
    MAX_INTENTOS_GRUPO,
    ProviderConcurrente,
    es_limite_de_tasa,
    espera_de_reintento,
)
from segunlaia.models import HarvestOutcome, HarvestTask
from segunlaia.providers.base import ProviderError


def _tarea(i: int) -> HarvestTask:
    return HarvestTask(
        run_id="r", method="api", platform="chatgpt", locale="cl",
        level="brand", brand_id=f"marca-{i}", category_id=None,
        prompt_id=f"2.1-base-{i}", prompt_text="x", run_index=1,
        reactivo_id="2.1", dimension=2, registro="base", web_search=True)


class _Interno:
    """Doble del provider real: una tarea por llamada, como lo invoca el
    wrapper."""
    platform = "chatgpt"
    method = "api"

    def __init__(self, fallos=None, demora=0.0):
        self.fallos = dict(fallos or {})      # prompt_id -> nº de fallos
        self.demora = demora
        self.llamadas = []
        self.en_vuelo = 0
        self.max_en_vuelo = 0
        self._lock = threading.Lock()

    def harvest(self, tasks):
        (task,) = tasks
        with self._lock:
            self.llamadas.append(task.prompt_id)
            self.en_vuelo += 1
            self.max_en_vuelo = max(self.max_en_vuelo, self.en_vuelo)
        try:
            if self.demora:
                time.sleep(self.demora)
            restantes = self.fallos.get(task.prompt_id, 0)
            if restantes:
                self.fallos[task.prompt_id] = restantes - 1
                raise ProviderError("chatgpt/api: Error code: 429 - rate limit")
            return [HarvestOutcome(answer_text=f"ok {task.prompt_id}")]
        finally:
            with self._lock:
                self.en_vuelo -= 1

    def validate_tasks(self, tasks):
        pass


class TestParalelismo:
    def test_corre_en_paralelo_hasta_la_concurrencia_pedida(self):
        interno = _Interno(demora=0.02)
        wrapper = ProviderConcurrente(interno, concurrencia=4)
        wrapper.harvest([_tarea(i) for i in range(20)])
        assert interno.max_en_vuelo > 1, "no hubo paralelismo real"
        assert interno.max_en_vuelo <= 4, (
            f"se excedió la concurrencia pedida: {interno.max_en_vuelo} > 4")

    def test_concurrencia_1_es_secuencial(self):
        interno = _Interno(demora=0.01)
        ProviderConcurrente(interno, concurrencia=1).harvest(
            [_tarea(i) for i in range(6)])
        assert interno.max_en_vuelo == 1

    def test_el_orden_de_los_outcomes_sigue_al_de_las_tareas(self):
        """Si se desfasa, la respuesta de una marca se escribe en la fila de
        otra — y nada falla, porque ambas son respuestas válidas."""
        interno = _Interno(demora=0.005)
        tareas = [_tarea(i) for i in range(30)]
        outcomes = ProviderConcurrente(interno, concurrencia=8).harvest(tareas)
        assert len(outcomes) == len(tareas)
        for tarea, outcome in zip(tareas, outcomes):
            assert outcome.answer_text == f"ok {tarea.prompt_id}"

    def test_concurrencia_invalida_es_error_de_config(self):
        with pytest.raises(ValueError, match="concurrencia inválida"):
            ProviderConcurrente(_Interno(), concurrencia=0)

    def test_delega_atributos_del_provider_real(self):
        """El resto del sistema mira `platform`, `method`, `model`, `search`
        del provider. Envolverlo no puede esconderlos."""
        interno = _Interno()
        interno.model = "gpt-x"
        interno.search = False
        wrapper = ProviderConcurrente(interno, concurrencia=2)
        assert wrapper.platform == "chatgpt" and wrapper.method == "api"
        assert wrapper.model == "gpt-x" and wrapper.search is False


class TestLimiteDeTasa:
    def test_un_429_se_reintenta_y_termina_ok(self):
        interno = _Interno(fallos={"2.1-base-0": 1})
        wrapper = ProviderConcurrente(interno, concurrencia=2, sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(0), _tarea(1)])
        assert [o.status for o in outcomes] == ["ok", "ok"]
        assert wrapper.reintentos_por_tasa == 1

    def test_el_reintento_no_cuenta_doble_en_el_despacho(self):
        """EL invariante que pidió el operador: el ejecutor cuenta TAREAS, no
        llamadas. Con un 429 hay 3 llamadas al proveedor para 2 tareas, pero
        siguen siendo 2 outcomes y 2 filas. Si contara llamadas, el
        checkpoint vería 'sobran filas' y abortaría un barrido sano."""
        interno = _Interno(fallos={"2.1-base-0": 1})
        wrapper = ProviderConcurrente(interno, concurrencia=2, sleep=lambda s: None)
        tareas = [_tarea(0), _tarea(1)]
        outcomes = wrapper.harvest(tareas)
        assert len(interno.llamadas) == 3, "el doble no reintentó"
        assert len(outcomes) == len(tareas) == 2

    def test_un_429_persistente_termina_en_error_no_en_excepcion(self):
        """Nunca propaga: `harvest_with_retries` reintentaría el TROZO
        entero y re-pagaría las tareas que sí salieron bien."""
        interno = _Interno(fallos={"2.1-base-0": 99})
        wrapper = ProviderConcurrente(interno, concurrencia=2, sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(0), _tarea(1)])
        assert outcomes[0].status == "error"
        assert "agotados" in outcomes[0].error_message
        assert outcomes[1].status == "ok", (
            "una tarea fallida arrastró a la que sí funcionó")
        assert len(interno.llamadas) == MAX_INTENTOS + 1

    def test_un_fallo_no_re_paga_las_tareas_buenas_del_trozo(self):
        """El ahorro concreto del reintento por tarea: 499 llamadas buenas
        no se repiten porque la 500 dio 429."""
        interno = _Interno(fallos={"2.1-base-9": 1})
        wrapper = ProviderConcurrente(interno, concurrencia=4, sleep=lambda s: None)
        wrapper.harvest([_tarea(i) for i in range(10)])
        assert len(interno.llamadas) == 11, (
            f"se repitieron tareas buenas: {len(interno.llamadas)} llamadas "
            f"para 10 tareas con 1 reintento")

    @pytest.mark.parametrize("texto", [
        "Error code: 429", "rate limit exceeded", "RATE_LIMIT",
        "Too Many Requests", "quota exceeded", "overloaded_error", "529",
    ])
    def test_reconoce_las_señales_de_tasa(self, texto):
        assert es_limite_de_tasa(ProviderError(texto))

    def test_reconoce_status_code_en_la_excepcion_original(self):
        """Los SDKs exponen .status_code; no depender solo del texto."""
        class _SdkError(Exception):
            status_code = 429

        envuelta = ProviderError("chatgpt/api: algo")
        envuelta.__cause__ = _SdkError("x")
        assert es_limite_de_tasa(envuelta)

    def test_un_error_comun_no_se_confunde_con_tasa(self):
        assert not es_limite_de_tasa(ProviderError("connection reset by peer"))

    def test_un_error_comun_igual_se_reintenta_pero_con_espera_corta(self):
        """Degradar, no romper: si un proveedor cambia el texto de su 429,
        se sigue reintentando, solo que con la espera del caso común."""
        interno = _Interno()
        esperas = []

        def falla_una_vez(tasks):
            if not esperas:
                raise ProviderError("connection reset by peer")
            return [HarvestOutcome(answer_text="ok")]

        interno.harvest = falla_una_vez
        wrapper = ProviderConcurrente(interno, concurrencia=1,
                                      sleep=esperas.append)
        outcomes = wrapper.harvest([_tarea(0)])
        assert outcomes[0].status == "ok"
        assert wrapper.reintentos_por_error == 1
        assert wrapper.reintentos_por_tasa == 0


class TestEsperaDeReintento:
    def test_crece_y_es_mayor_para_limite_de_tasa(self):
        sin_jitter = lambda: 1.0
        tasa = [espera_de_reintento(i, True, sin_jitter) for i in (1, 2, 3)]
        error = [espera_de_reintento(i, False, sin_jitter) for i in (1, 2, 3)]
        assert tasa == sorted(tasa) and tasa[0] < tasa[-1]
        assert all(t > e for t, e in zip(tasa, error))

    def test_tiene_jitter(self):
        """Sin jitter, N llamadas que chocan con el mismo 429 reintentan
        todas exactamente a la vez y vuelven a chocar."""
        valores = {espera_de_reintento(2, True, lambda: v)
                   for v in (0.0, 0.25, 0.5, 0.75, 1.0)}
        assert len(valores) == 5, "la espera no depende del jitter"
        assert min(valores) < max(valores)


class TestHeartbeat:
    def test_late_una_vez_por_tarea_completada(self):
        """Con N llamadas en vuelo, 'avanza' ya no es 'terminó una unidad'
        sino 'completó alguna tarea'."""
        latidos = []
        interno = _Interno(demora=0.002)
        wrapper = ProviderConcurrente(interno, concurrencia=4,
                                      on_task_done=lambda: latidos.append(1))
        wrapper.harvest([_tarea(i) for i in range(12)])
        assert len(latidos) == 12

    def test_tambien_late_cuando_la_tarea_termina_en_error(self):
        """Si solo latiera en el camino feliz, una racha de errores se vería
        como un cuelgue y el watchdog mataría un proceso que funciona."""
        latidos = []
        interno = _Interno(fallos={"2.1-base-0": 99})
        wrapper = ProviderConcurrente(interno, concurrencia=2, sleep=lambda s: None,
                                      on_task_done=lambda: latidos.append(1))
        outcomes = wrapper.harvest([_tarea(0), _tarea(1)])
        assert outcomes[0].status == "error"
        assert len(latidos) == 2


# ---------------------------------------------------------------------------
# Agrupamiento: que un provider que sabe agrupar RECIBA grupos.
#
# El defecto que estos tests fijan (medido contra Apify en producción,
# 2026-09-21): el envoltorio llamaba al provider de a UNA tarea, así que
# `ApifyProvider` —que sabe partir en lotes de 25— nunca veía más de una y
# cada pregunta pagaba un arranque completo del actor. 27 corridas para 27
# preguntas, mediana 95 s cada una.
# ---------------------------------------------------------------------------


class _InternoQueAgrupa:
    """Doble de un provider que SÍ sabe agrupar (como `ApifyProvider`).

    Declara su agrupamiento por POSICIÓN —igual que el contrato real de
    `HarvestProvider.agrupar`— y registra el tamaño de cada lote que
    recibe, que es justamente lo que el defecto hacía siempre 1.
    """

    platform = "chatgpt"
    method = "api"

    def __init__(self, tamano=3, envenenadas=(), demora=0.0):
        self.tamano = tamano
        self.envenenadas = set(envenenadas)
        self.demora = demora
        self.lotes = []          # prompt_ids de cada llamada, en orden
        self.en_vuelo = 0
        self.max_en_vuelo = 0
        self._lock = threading.Lock()

    def agrupar(self, tasks):
        return [list(range(i, min(i + self.tamano, len(tasks))))
                for i in range(0, len(tasks), self.tamano)]

    def harvest(self, tasks):
        with self._lock:
            self.lotes.append([t.prompt_id for t in tasks])
            self.en_vuelo += 1
            self.max_en_vuelo = max(self.max_en_vuelo, self.en_vuelo)
        try:
            if self.demora:
                time.sleep(self.demora)
            malas = [t.prompt_id for t in tasks if t.prompt_id in self.envenenadas]
            if malas:
                # Un actor que se cae se lleva el lote ENTERO: no hay
                # resultado parcial que rescatar, por eso el modo de falla
                # que importa es "el grupo entero levanta".
                raise ProviderError(f"el actor murió por {malas}")
            return [HarvestOutcome(answer_text=f"ok {t.prompt_id}") for t in tasks]
        finally:
            with self._lock:
                self.en_vuelo -= 1

    def validate_tasks(self, tasks):
        pass

    @property
    def tamanos(self):
        return [len(lote) for lote in self.lotes]


class TestAgrupamiento:
    def test_un_provider_que_agrupa_recibe_grupos_no_tareas_sueltas(self):
        """EL test de regresión. Si alguien vuelve a hacer que el envoltorio
        llame de a una, esto se pone rojo en vez de romperse en silencio y
        multiplicar por diez el reloj de una corrida pagada."""
        interno = _InternoQueAgrupa(tamano=3)
        wrapper = ProviderConcurrente(interno, concurrencia=1)
        wrapper.harvest([_tarea(i) for i in range(10)])
        assert interno.tamanos == [3, 3, 3, 1], (
            f"el provider recibió lotes de {interno.tamanos}; se esperaba que "
            f"el envoltorio respetara el agrupamiento que el provider declara")
        assert len(interno.lotes) == 4, (
            f"{len(interno.lotes)} llamadas al proveedor para 10 tareas: el "
            f"agrupamiento no se está usando")

    def test_un_provider_que_no_agrupa_sigue_recibiendo_una_por_llamada(self):
        """Guarda: los 5 providers `api` no declaran agrupamiento y su
        comportamiento no puede cambiar — una llamada por tarea."""
        interno = _Interno()
        wrapper = ProviderConcurrente(interno, concurrencia=2)
        wrapper.harvest([_tarea(i) for i in range(6)])
        assert len(interno.llamadas) == 6

    def test_el_orden_se_preserva_aunque_el_agrupamiento_reordene(self):
        """La propiedad más cara del módulo. `split_unique_batches` REORDENA
        (empaqueta codiciosamente), así que concatenar los resultados de los
        grupos escribiría la respuesta de una marca en la fila de otra — y
        nada fallaría, porque ambas son respuestas válidas."""

        class _Reordena(_InternoQueAgrupa):
            def agrupar(self, tasks):
                impares = [i for i in range(len(tasks)) if i % 2]
                pares = [i for i in range(len(tasks)) if not i % 2]
                return [impares, pares]      # al revés, a propósito

        interno = _Reordena()
        tareas = [_tarea(i) for i in range(12)]
        outcomes = ProviderConcurrente(interno, concurrencia=4).harvest(tareas)
        assert len(outcomes) == len(tareas)
        for tarea, outcome in zip(tareas, outcomes):
            assert outcome.answer_text == f"ok {tarea.prompt_id}", (
                "desfase entrada↔salida: el outcome no corresponde a su tarea")

    def test_un_agrupamiento_que_no_es_particion_es_error_ruidoso(self):
        """El mecanismo tiene que ser explícito: un provider que declara un
        agrupamiento que pierde o duplica tareas falla AL TIRO, no deja
        filas en blanco a mitad de un barrido pagado."""

        class _Pierde(_InternoQueAgrupa):
            def agrupar(self, tasks):
                return [[0, 1]]              # se come las tareas 2 y 3

        class _Duplica(_InternoQueAgrupa):
            def agrupar(self, tasks):
                return [[0, 1], [1, 2, 3]]   # la 1 va dos veces

        tareas = [_tarea(i) for i in range(4)]
        for doble in (_Pierde(), _Duplica()):
            with pytest.raises(ValueError, match="partición"):
                ProviderConcurrente(doble, concurrencia=2).harvest(tareas)

    def test_la_concurrencia_se_aplica_a_grupos_no_a_tareas(self):
        """`concurrencia` siempre significó 'llamadas al proveedor en
        paralelo'. Con agrupamiento cada llamada lleva más tareas, pero el
        techo de llamadas simultáneas no se mueve."""
        interno = _InternoQueAgrupa(tamano=5, demora=0.02)
        wrapper = ProviderConcurrente(interno, concurrencia=3)
        wrapper.harvest([_tarea(i) for i in range(30)])
        assert interno.max_en_vuelo > 1, "no hubo paralelismo real"
        assert interno.max_en_vuelo <= 3, (
            f"se excedió la concurrencia pedida: {interno.max_en_vuelo} > 3")
        assert interno.tamanos == [5] * 6

    def test_el_heartbeat_late_una_vez_por_tarea_tambien_con_lotes(self):
        """El watchdog cuenta TAREAS completadas. Un lote de 5 que termina
        son 5 tareas completadas, no una."""
        latidos = []
        interno = _InternoQueAgrupa(tamano=5)
        wrapper = ProviderConcurrente(interno, concurrencia=2,
                                      on_task_done=lambda: latidos.append(1))
        wrapper.harvest([_tarea(i) for i in range(20)])
        assert len(latidos) == 20


class TestLoteQueFallaEntero:
    """QUÉ PASA CON LAS 24 QUE IBAN BIEN.

    DECISIÓN (2026-09-21): un lote que agota sus intentos NO se marca entero
    en error — **cae a individual**. Cada tarea del lote se vuelve a
    despachar sola, con su propio presupuesto de reintentos, en paralelo.

    Por qué no "todas a error": cuando el actor se cae no hay resultado
    parcial que rescatar, pero tampoco hay evidencia de que las 25 estén
    malas. Lo típico es que UNA query envenene la corrida. Marcarlas todas
    convierte un agujero de 1 fila en uno de 25, y el checkpoint las ve
    como preguntadas.

    Por qué no "reintentar el lote hasta agotar `MAX_INTENTOS`": re-pagar 25
    queries cuatro veces para descubrir que una está mala es caro y además
    no diagnostica. Por eso el lote tiene un presupuesto CORTO
    (`MAX_INTENTOS_GRUPO`) y el resto del presupuesto se gasta en la caída a
    individual, que sí aísla al culpable.

    Cota: la caída es de UN nivel (los grupos de fase 2 son de una tarea y
    no pueden volver a caer), así que el peor caso son
    `MAX_INTENTOS_GRUPO` corridas del lote más `MAX_INTENTOS` por tarea —
    del mismo orden que el peor caso de hoy sin agrupar.
    """

    def test_el_lote_tiene_presupuesto_MAS_CORTO_que_una_tarea_suelta(self):
        """LA DESIGUALDAD ES LA DECISIÓN, y va en su propio test porque los
        de más abajo leen `MAX_INTENTOS_GRUPO` para armar su expectativa y
        por lo tanto NO pueden detectar que el número cambie (mutante M8 del
        2026-09-21: subirlo a 4 dejaba la suite entera en verde).

        Re-pagar un lote de 25 es caro y no diagnostica nada: el lote tiene
        que agotarse ANTES que una tarea suelta, para que el resto del
        presupuesto se gaste aislando al culpable. Si alguien iguala los dos
        presupuestos, la caída a individual llega tarde y después de haber
        re-pagado el lote cuatro veces.
        """
        assert MAX_INTENTOS_GRUPO < MAX_INTENTOS, (
            f"el lote se reintenta {MAX_INTENTOS_GRUPO} veces y una tarea "
            f"suelta {MAX_INTENTOS}: re-pagar el lote dejó de ser lo caro")

    def test_el_lote_conserva_UN_reintento_antes_de_caer(self):
        """El otro lado de la misma decisión: sin ningún reintento, un blip
        transitorio del actor mandaría el lote entero a la caída a
        individual y se perdería justamente el ahorro del agrupamiento."""
        assert MAX_INTENTOS_GRUPO >= 2

    def test_el_lote_se_intenta_como_lote_y_recien_despues_cae_a_individual(self):
        interno = _InternoQueAgrupa(tamano=5, envenenadas={"2.1-base-3"})
        wrapper = ProviderConcurrente(interno, concurrencia=1,
                                      sleep=lambda s: None)
        wrapper.harvest([_tarea(i) for i in range(5)])
        assert interno.tamanos[:MAX_INTENTOS_GRUPO] == [5] * MAX_INTENTOS_GRUPO, (
            f"el lote no se reintentó como lote: {interno.tamanos}")
        assert all(t == 1 for t in interno.tamanos[MAX_INTENTOS_GRUPO:]), (
            f"tras agotar el lote no se cayó a individual: {interno.tamanos}")
        assert wrapper.grupos_caidos_a_individual == 1

    def test_solo_la_tarea_culpable_queda_en_error(self):
        """La decisión, medida en filas: 4 respuestas salvadas de 5."""
        interno = _InternoQueAgrupa(tamano=5, envenenadas={"2.1-base-3"})
        wrapper = ProviderConcurrente(interno, concurrencia=2,
                                      sleep=lambda s: None)
        tareas = [_tarea(i) for i in range(5)]
        outcomes = wrapper.harvest(tareas)
        assert [o.status for o in outcomes] == ["ok", "ok", "ok", "error", "ok"]
        for i in (0, 1, 2, 4):
            assert outcomes[i].answer_text == f"ok {tareas[i].prompt_id}"
        assert "agotados" in outcomes[3].error_message

    def test_un_grupo_de_una_tarea_no_cae_a_individual_y_termina_en_error(self):
        """Sin esto la caída sería recursiva y un fallo duro no terminaría
        nunca. Un grupo de 1 agota `MAX_INTENTOS` y produce el outcome de
        error de siempre."""
        interno = _InternoQueAgrupa(tamano=1, envenenadas={"2.1-base-0"})
        wrapper = ProviderConcurrente(interno, concurrencia=1,
                                      sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(0), _tarea(1)])
        assert outcomes[0].status == "error" and outcomes[1].status == "ok"
        assert interno.tamanos == [1] * (MAX_INTENTOS + 1)
        assert wrapper.grupos_caidos_a_individual == 0

    def test_el_heartbeat_no_cuenta_doble_una_tarea_que_cayo_a_individual(self):
        """Una tarea completa UNA vez, la haya resuelto el lote o la caída.
        Si latiera en las dos fases, el contador de tareas completadas
        mentiría y con él el heartbeat del watchdog."""
        latidos = []
        interno = _InternoQueAgrupa(tamano=5, envenenadas={"2.1-base-3"})
        wrapper = ProviderConcurrente(interno, concurrencia=2,
                                      sleep=lambda s: None,
                                      on_task_done=lambda: latidos.append(1))
        wrapper.harvest([_tarea(i) for i in range(5)])
        assert len(latidos) == 5

    def test_un_lote_envenenado_no_arrastra_a_los_otros_lotes(self):
        interno = _InternoQueAgrupa(tamano=3, envenenadas={"2.1-base-7"})
        wrapper = ProviderConcurrente(interno, concurrencia=2,
                                      sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(i) for i in range(9)])
        assert [o.status for o in outcomes] == (
            ["ok"] * 7 + ["error"] + ["ok"])
        assert wrapper.grupos_caidos_a_individual == 1

    def test_el_lote_que_se_recupera_al_reintentar_no_cae_a_individual(self):
        """Un fallo transitorio del actor se arregla reintentando el lote:
        no hay que pagar el diagnóstico de la caída a individual."""
        interno = _InternoQueAgrupa(tamano=4)
        fallos = {"n": 0}
        original = interno.harvest

        def falla_la_primera(tasks):
            fallos["n"] += 1
            if fallos["n"] == 1:
                interno.lotes.append([t.prompt_id for t in tasks])
                raise ProviderError("timeout transitorio del actor")
            return original(tasks)

        interno.harvest = falla_la_primera
        wrapper = ProviderConcurrente(interno, concurrencia=1,
                                      sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(i) for i in range(4)])
        assert [o.status for o in outcomes] == ["ok"] * 4
        assert interno.tamanos == [4, 4]
        assert wrapper.grupos_caidos_a_individual == 0

    def test_un_lote_con_menos_outcomes_que_tareas_no_pasa_callado(self):
        """El contrato de `harvest` (un outcome por tarea, en orden) se
        verifica también con lotes: si el provider devuelve de menos, el
        pareo tarea↔outcome se desfasaría."""

        class _DevuelveDeMenos(_InternoQueAgrupa):
            def harvest(self, tasks):
                self.lotes.append([t.prompt_id for t in tasks])
                return [HarvestOutcome(answer_text="ok")] * (len(tasks) - 1) \
                    if len(tasks) > 1 else [HarvestOutcome(answer_text="ok")]

        interno = _DevuelveDeMenos(tamano=3)
        wrapper = ProviderConcurrente(interno, concurrencia=1,
                                      sleep=lambda s: None)
        outcomes = wrapper.harvest([_tarea(i) for i in range(3)])
        # el lote se rechaza y cae a individual, donde sí cuadra
        assert [o.status for o in outcomes] == ["ok"] * 3
        assert wrapper.grupos_caidos_a_individual == 1
