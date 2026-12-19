"""Ejecutor de la batería Alpha: ruteo de los dos brazos de búsqueda,
chequeo de schema antes de pagar y verificación de conteo al cierre.

Ningún test llama a un servicio pagado: los providers son dobles y el
cliente de BigQuery es un stub.
"""
import threading
import time
from pathlib import Path

import pytest

from segunlaia import alpha_checkpoint as ck
from segunlaia import alpha_job
from segunlaia import config as cfg
from segunlaia.config import AlphaCountMismatch, RunConfig, verify_alpha_counts
from segunlaia.models import HarvestOutcome, build_row

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="module")
def alpha():
    return (cfg.load_alpha_brands(DATA / "brands.alpha.yaml"),
            cfg.load_alpha_categories(DATA / "categories.alpha.yaml"),
            cfg.load_reactivos(DATA / "reactivos.alpha.yaml"))


@pytest.fixture(autouse=True)
def _sin_gasto_previo(monkeypatch):
    """Los tests que dan `GCP_PROJECT` usan un cliente de BigQuery falso que
    no sabe leer `raw_item`: el gasto previo del run_id parte en 0. Los que
    prueban el tope o la resumabilidad del gasto lo vuelven a parchear."""
    monkeypatch.setattr(alpha_job, "gasto_previo_real", lambda *a, **kw: (0.0, {}))


@pytest.fixture(autouse=True)
def _resolucion_de_citas_espiada(monkeypatch):
    """La resolución de cierre toca BigQuery y la red: acá se espía. Cada
    llamada queda en `llamadas` con lo que `resolver_jornada` recibió."""
    from segunlaia import redirectores
    llamadas: list[dict] = []

    def falsa(client, project, dataset, **kw):
        llamadas.append({"project": project, "dataset": dataset, **kw})
        return {"ok": 1}
    monkeypatch.setattr(redirectores, "resolver_jornada", falsa)
    return llamadas


def _rows_de(tasks, status="ok"):
    # status='error' EXIGE error_message (regla C1: no hay descarte
    # silencioso); el doble tiene que respetar el contrato real o el test
    # estaría midiendo una fila que el código nunca construiría.
    error_message = "fallo simulado" if status == "error" else None
    return [build_row(t, HarvestOutcome(answer_text="x", status=status,
                                        error_message=error_message),
                      "2026-09-19T00:00:00Z") for t in tasks]


class TestRuteoDelBrazoSinBusqueda:
    """El modo de falla que esto evita es SILENCIOSO: `search` es parámetro
    de constructor y el runner rutea por `(platform, method)`, así que una
    tarea `web_search=False` mezclada con las demás correría CON búsqueda
    sin que nada falle — pagaríamos el brazo de control y mediríamos el
    normal dos veces."""

    def test_split_separa_los_dos_brazos(self, alpha):
        brands, categories, reactivos = alpha
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        con, sin = alpha_job.split_by_search_arm(tasks)
        assert len(con) + len(sin) == len(tasks)
        assert all(t.web_search is not False for t in con)
        assert all(t.web_search is False for t in sin)
        assert sin, "la superficie chatgpt/api debería tener brazo de control"

    def test_cada_brazo_se_construye_con_su_propio_search(self, monkeypatch):
        construidos = []

        class FakeProvider:
            # `platform`/`method` no son decoración: todo provider real los
            # declara y el ejecutor los usa para resolver la concurrencia y
            # el ruteo. Un doble sin ellos probaba contra una forma que no
            # existe.
            platform = "chatgpt"
            method = "api"
            supports_no_search = True

            def __init__(self, api_key, model=None, temperature=0, seed=None,
                         search=True):
                self.search = search
                construidos.append(search)

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (FakeProvider, "OPENAI_API_KEY", "OPENAI_MODEL")})
        env = {"OPENAI_API_KEY": "k"}
        con = alpha_job.build_alpha_providers(["chatgpt"], ["api"],
                                              search=True, env=env)
        sin = alpha_job.build_alpha_providers(["chatgpt"], ["api"],
                                              search=False, env=env)
        assert [p.search for p in con] == [True]
        assert [p.search for p in sin] == [False]

    def test_perplexity_no_aparece_en_el_brazo_sin_busqueda(self):
        """Sonar no tiene modo memoria. La plataforma no se construye para
        ese brazo, y `expand_alpha_tasks` tampoco le genera tareas: las dos
        mitades de la regla tienen que coincidir, o el runner registraría
        'sin provider configurado' (status='error') para tareas que nunca
        debieron existir."""
        env = {"OPENAI_API_KEY": "k", "PERPLEXITY_API_KEY": "k",
               "GOOGLE_AI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}
        platforms = ["chatgpt", "perplexity", "gemini", "claude"]
        sin = alpha_job.build_alpha_providers(platforms, ["api"],
                                              search=False, env=env)
        assert {p.platform for p in sin} == {"chatgpt", "gemini", "claude"}

    def test_las_tareas_sin_busqueda_tienen_provider_en_su_brazo(self, alpha):
        """Cierre del lazo: para CADA superficie con tareas sin búsqueda
        tiene que existir un provider de ese brazo. Si alguien agrega una
        plataforma a NO_SEARCH_CAPABLE_SURFACES sin que el provider lo
        soporte, esto se pone rojo."""
        brands, categories, reactivos = alpha
        platforms = ["chatgpt", "perplexity", "gemini", "claude"]
        config = RunConfig(run_id="r", platforms=platforms, methods=["api"],
                           n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        _, sin_tasks = alpha_job.split_by_search_arm(tasks)
        env = {"OPENAI_API_KEY": "k", "PERPLEXITY_API_KEY": "k",
               "GOOGLE_AI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}
        providers = alpha_job.build_alpha_providers(platforms, ["api"],
                                                    search=False, env=env)
        cubiertas = {(p.platform, p.method) for p in providers}
        necesarias = {(t.platform, t.method) for t in sin_tasks}
        assert necesarias <= cubiertas, (
            f"tareas sin búsqueda sin provider para ese brazo: "
            f"{necesarias - cubiertas}")


class TestVerificacionDeConteo:
    """Una omisión deliberada y una fila perdida por un bug son idénticas
    aguas abajo. Por eso esto aborta en vez de advertir."""

    @pytest.fixture(scope="class")
    def tasks(self, alpha):
        brands, categories, reactivos = alpha
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        return cfg.expand_alpha_tasks(config, brands, categories, reactivos)

    def test_una_cosecha_completa_pasa(self, alpha, tasks):
        brands, categories, reactivos = alpha
        resumen = verify_alpha_counts(_rows_de(tasks), brands, categories,
                                      reactivos, n_runs=1)
        assert resumen["chatgpt/api"]["esperado"] == resumen["chatgpt/api"]["real"]

    def test_una_sola_fila_perdida_lo_hace_fallar(self, alpha, tasks):
        """EL test del DoD: se ve fallar. Una fila de 9.000 y pico."""
        brands, categories, reactivos = alpha
        rows = _rows_de(tasks)
        perdida = rows.pop(1234)
        with pytest.raises(AlphaCountMismatch) as exc:
            verify_alpha_counts(rows, brands, categories, reactivos, n_runs=1)
        mensaje = str(exc.value)
        assert "cosechadas" in mensaje
        # El mensaje tiene que nombrar al SUJETO afectado, no solo el total:
        # con 428 marcas, "falta 1" sin decir cuál es inaccionable. Se
        # resuelve el sujeto ANTES de aseverar, porque una fila de marca
        # tiene category_id=None (regla C1) y compararlo contra el mensaje
        # reventaría con un TypeError — un rojo por la razón equivocada.
        sujeto = perdida["brand_id"] or perdida["category_id"]
        assert sujeto, "la fila perdida no tiene ni brand_id ni category_id"
        assert sujeto in mensaje, (
            f"el chequeo detectó el faltante pero no dijo de quién: {sujeto!r} "
            f"no aparece en el mensaje. Un total que no cuadra sin nombrar al "
            f"sujeto obliga a reconstruir a mano cuál de 428 marcas falló.\n"
            f"{mensaje[:400]}")

    def test_una_fila_de_mas_tambien_falla(self, alpha, tasks):
        """No solo faltantes: duplicar una fila también rompe el conteo —
        es el síntoma de una expansión que generó dos veces lo mismo."""
        brands, categories, reactivos = alpha
        rows = _rows_de(tasks)
        rows.append(dict(rows[0]))
        with pytest.raises(AlphaCountMismatch):
            verify_alpha_counts(rows, brands, categories, reactivos, n_runs=1)

    def test_las_filas_en_error_cuentan_como_preguntadas(self, alpha, tasks):
        """El chequeo afirma 'se preguntó todo', no 'todo respondió bien'.
        Una fila status='error' cuenta: la pregunta se hizo y se pagó. Lo
        que no respondió se ve en los contadores del resumen, no acá."""
        brands, categories, reactivos = alpha
        rows = _rows_de(tasks[:50], status="error") + _rows_de(tasks[50:])
        verify_alpha_counts(rows, brands, categories, reactivos, n_runs=1)

    def test_n_runs_se_respeta(self, alpha):
        brands, categories, reactivos = alpha
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=2)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        verify_alpha_counts(_rows_de(tasks), brands, categories, reactivos,
                            n_runs=2)
        with pytest.raises(AlphaCountMismatch):
            verify_alpha_counts(_rows_de(tasks), brands, categories, reactivos,
                                n_runs=1)

    def test_el_esperado_baja_a_14_donde_se_omite_41base(self, alpha):
        """La defensa concreta: si el chequeo usara 15 fijo para todas, las
        37 marcas de las 5 categorías omitentes darían falso positivo en
        cada corrida y alguien terminaría apagando el chequeo.

        Eran 18 y 17 antes de sacar el registro `periodistico`; la brecha de 1 entre omitentes y no omitentes es lo que
        el test fija, y esa no cambió."""
        brands, categories, reactivos = alpha
        expected = cfg.expected_alpha_counts(brands, categories, reactivos,
                                             no_search_capable=False)
        # Gremios: minería ya no omite 4.1-base desde que minería, salmón y forestal preguntan 4.1 base como vecina.
        mineras = [b.brand_id for b in brands
                   if b.category_id == "gremios-asociaciones"]
        assert mineras
        for brand_id in mineras:
            assert expected["per_brand"][brand_id] == 12  # la 2.1 va solo en base
        otra = next(b for b in brands if b.category_id == "aerolineas")
        assert expected["per_brand"][otra.brand_id] == 13


class TestSchemaAntesDePagar:
    def test_ensure_schema_corre_antes_de_construir_providers(self, alpha,
                                                              monkeypatch):
        """Incidente real 2026-09-12: el insert explotó DESPUÉS de pagar la
        primera llamada. Esta batería agrega 4 columnas, así que el drift es
        el caso ESPERADO en la primera corrida, no una hipótesis."""
        orden = []

        def fake_ensure_schema(client, project, dataset, table="raw_responses",
                               auto_migrate=False):
            orden.append("ensure_schema")
            raise cfg.AlphaConfigError("drift simulado")

        class NoDebeConstruirse:
            supports_no_search = True

            def __init__(self, *a, **kw):
                orden.append("provider")

        import segunlaia.bq as bq
        monkeypatch.setattr(bq, "ensure_schema", fake_ensure_schema)
        monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (NoDebeConstruirse, "OPENAI_API_KEY",
                                         "OPENAI_MODEL")})
        env = {"RUN_ID": "run-alpha-test", "GCP_PROJECT": "p",
               "PLATFORMS": "chatgpt", "METHODS": "api", "N_RUNS": "1",
               "OPENAI_API_KEY": "k"}
        with pytest.raises(cfg.AlphaConfigError, match="drift simulado"):
            alpha_job.main(env)
        assert orden == ["ensure_schema"], (
            f"se construyó un provider antes/pese al chequeo de schema: {orden}")


class TestCorridaCompletaEnSeco:
    """Corrida end-to-end con providers dobles: sin red, sin BigQuery."""

    def test_sin_escribir_cosecha_todo_y_el_conteo_cuadra(self, alpha, monkeypatch):
        brands, categories, reactivos = alpha

        class FakeProvider:
            method = "api"
            supports_no_search = True

            def __init__(self, api_key, model=None, temperature=0, seed=None,
                         search=True):
                self.search = search
                self.model = model or "fake-model"

            def harvest(self, tasks):
                # Se afirma la coherencia del ruteo DENTRO del provider: si
                # una tarea del brazo equivocado llega acá, explota.
                for t in tasks:
                    esperado = t.web_search is not False
                    assert esperado == self.search, (
                        f"tarea {t.prompt_id} (web_search={t.web_search}) "
                        f"ruteada a un provider con search={self.search}")
                return [HarvestOutcome(answer_text="ok",
                                       platform_detail=self.model)
                        for _ in tasks]

        class FakeChatgpt(FakeProvider):
            platform = "chatgpt"

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (FakeChatgpt, "OPENAI_API_KEY",
                                         "OPENAI_MODEL")})
        env = {"RUN_ID": "run-alpha-seco", "PLATFORMS": "chatgpt",
               "METHODS": "api", "N_RUNS": "1", "OPENAI_API_KEY": "k",
               "SIN_ESCRIBIR_BQ": "on"}
        assert alpha_job.main(env) == 0

    def test_si_el_job_pierde_filas_no_termina_en_verde(self, alpha, monkeypatch):
        """Control del control: un provider que devuelve bien pero cuyas
        filas se pierden entre medio tiene que abortar el job. Simula el bug
        que el chequeo existe para atrapar."""
        class FakeChatgpt:
            platform = "chatgpt"
            method = "api"
            supports_no_search = True

            def __init__(self, api_key, model=None, temperature=0, seed=None,
                         search=True):
                self.search = search
                self.model = "fake"

            def harvest(self, tasks):
                return [HarvestOutcome(answer_text="ok") for _ in tasks]

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (FakeChatgpt, "OPENAI_API_KEY",
                                         "OPENAI_MODEL")})
        # Un `run_harvest_incremental` que "pierde" el último lote de filas.
        real = alpha_job.run_harvest_incremental

        def perdedor(providers, tasks, on_rows, **kw):
            return real(providers, tasks, lambda rows: on_rows(rows[:-1]), **kw)

        monkeypatch.setattr(alpha_job, "run_harvest_incremental", perdedor)
        env = {"RUN_ID": "run-alpha-perdido", "PLATFORMS": "chatgpt",
               "METHODS": "api", "N_RUNS": "1", "OPENAI_API_KEY": "k",
               "SIN_ESCRIBIR_BQ": "on"}
        with pytest.raises(AlphaCountMismatch):
            alpha_job.main(env)


class _BigQueryFalso:
    """Doble de BigQuery que acumula filas y calcula las MISMAS agregaciones
    que el SQL del checkpoint.

    Replica la semántica de las consultas reales (incluido el filtro
    `web_search = TRUE` del histograma de registros) en vez de devolver
    números inventados: un doble que inventa la forma del agregado haría
    pasar el test con un SQL roto.
    """

    def __init__(self):
        self.rows: list[dict] = []
        self.perdidas = 0

    def persistir(self, rows, replace_error_rows=False):
        """Replica la semántica del MERGE real, no un `append`.

        Por defecto es **insert-if-absent**: una fila con un `response_id`
        que ya existe NO se toca (regla C1). Con `replace_error_rows`,
        además reemplaza las existentes cuyo estado actual sea 'error' —
        nunca 'ok' ni 'empty', igual que la condición que vive en el SQL.

        Un doble que hiciera `extend` a secas duplicaría filas y haría
        pasar —o fallar— los tests por razones que el código real no tiene.
        """
        # `perdidas` simula el bug que el checkpoint existe para atrapar:
        # filas que el job cree escritas y BigQuery no tiene.
        entrantes = rows[self.perdidas:] if self.perdidas else rows
        por_id = {r["response_id"]: i for i, r in enumerate(self.rows)}
        for fila in entrantes:
            existente = por_id.get(fila["response_id"])
            if existente is None:
                por_id[fila["response_id"]] = len(self.rows)
                self.rows.append(fila)
            elif replace_error_rows and self.rows[existente]["status"] == "error":
                self.rows[existente] = fila

    def response_ids(self, run_id, exclude_statuses=()):
        """Replica `existing_response_ids`: los response_id ya persistidos
        para el run_id, excluyendo los estados pedidos. Un doble que
        devolviera siempre vacío escondería justo el comportamiento nuevo."""
        return {r["response_id"] for r in self.rows
                if r["run_id"] == run_id and r["status"] not in exclude_statuses}

    def agregar(self, run_id, retiradas=(), table=None):
        mias = [r for r in self.rows if r["run_id"] == run_id]
        integridad = {}
        for r in mias:
            k = (r["platform"], r["method"])
            f = integridad.setdefault(k, {
                "platform": k[0], "method": k[1], "filas": 0,
                "_ids": set(), "sin_reactivo_id": 0, "sin_registro": 0,
                "sin_web_search": 0, "sin_busqueda_con_fuentes": 0,
                "filas_retiradas": 0})
            f["filas"] += 1
            if r["level"] == "category" and r["category_id"] in retiradas:
                f["filas_retiradas"] += 1
            f["_ids"].add(r["response_id"])
            for col in ("reactivo_id", "registro", "web_search"):
                if r[col] is None:
                    f[f"sin_{col}"] += 1
            if r["web_search"] is False and r["sources"]:
                f["sin_busqueda_con_fuentes"] += 1
        filas_integridad = []
        for f in integridad.values():
            f["response_ids_unicos"] = len(f.pop("_ids"))
            filas_integridad.append(f)

        por_marca: dict[tuple, set] = {}
        for r in mias:
            if r["level"] != "brand" or not r["web_search"]:
                continue
            por_marca.setdefault(
                (r["platform"], r["method"], r["brand_id"], r["reactivo_id"]),
                set()).add(r["registro"])
        histo: dict[tuple, int] = {}
        for (platform, method, _brand, reactivo_id), registros in por_marca.items():
            clave = (platform, method, reactivo_id, len(registros))
            histo[clave] = histo.get(clave, 0) + 1
        filas_registros = [
            {"platform": p, "method": m, "reactivo_id": rid,
             "registros_por_marca": n, "marcas": marcas}
            for (p, m, rid, n), marcas in histo.items()]
        return filas_integridad, filas_registros


class _ProviderFalso:
    method = "api"
    supports_no_search = True

    def __init__(self, api_key, model=None, temperature=0, seed=None, search=True):
        self.search = search
        self.model = "fake"

    def harvest(self, tasks):
        for t in tasks:
            assert (t.web_search is not False) == self.search, (
                f"tarea {t.prompt_id} ruteada al brazo equivocado")
        # Con búsqueda se citan fuentes; sin búsqueda, no hay ninguna — es
        # lo que hacen los providers reales (api_providers.py fija
        # sources=[] en el camino sin búsqueda).
        return [HarvestOutcome(
            answer_text="ok", platform_detail="fake",
            sources=[{"title": "t", "url": "u", "domain": "d", "position": 1}]
            if self.search else [])
            for _ in tasks]


class _Chatgpt(_ProviderFalso):
    platform = "chatgpt"


def _correr_job_con_bq(monkeypatch, bq, env_extra=None, provider_cls=None,
                       sin_resumabilidad=False):
    """Corre alpha_job.main contra el BigQuery falso, sin red.

    Los puntos de variación van como PARÁMETROS, no parcheando después de
    llamar: este helper re-parchea todo lo que toca, así que un
    `monkeypatch.setattr` hecho antes queda pisado y el test mide otra cosa
    sin avisar. Ya pasó tres veces.

    `sin_resumabilidad=True` reproduce el comportamiento previo al
    2026-09-20 (no se consulta qué hay ya capturado).
    """
    monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                        {"chatgpt": (provider_cls or _Chatgpt, "OPENAI_API_KEY",
                                     "OPENAI_MODEL")})
    monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
    import segunlaia.bq as bqmod
    monkeypatch.setattr(bqmod, "ensure_schema",
                        lambda *a, **kw: None)
    monkeypatch.setattr(bqmod, "write_rows_idempotent",
                        lambda client, project, dataset, rows, **kw: (
                            bq.persistir(rows, kw.get("replace_error_rows", False))
                            or len(rows)))
    monkeypatch.setattr(
        bqmod, "existing_response_ids",
        (lambda *a, **kw: set()) if sin_resumabilidad else
        (lambda c, p, d, run_id, table="raw_responses", exclude_statuses=():
         bq.response_ids(run_id, exclude_statuses)))
    monkeypatch.setattr(alpha_job, "consultar_checkpoint",
                        lambda client, project, dataset, run_id, table="raw_responses", retiradas=():
                        bq.agregar(run_id, retiradas))
    from segunlaia.costo_real import costo_real_de_filas
    monkeypatch.setattr(alpha_job, "gasto_previo_real",
                        lambda client, project, dataset, run_id: costo_real_de_filas(
                            [r for r in bq.rows if r["run_id"] == run_id]))
    from segunlaia.costo_real import costo_real_de_fila
    monkeypatch.setattr(alpha_job, "costo_previo_de_errores",
                        lambda client, project, dataset, run_id: {
                            r["response_id"]: costo_real_de_fila(r)[0] for r in bq.rows
                            if r["run_id"] == run_id and r["status"] == "error"
                            and costo_real_de_fila(r)[0] > 0})
    env ={"RUN_ID": "run-alpha-ck", "GCP_PROJECT": "p", "PLATFORMS": "chatgpt",
           "METHODS": "api", "N_RUNS": "1", "OPENAI_API_KEY": "k"}
    env.update(env_extra or {})
    return alpha_job.main(env)


class TestCheckpointsEnElBarrido:
    def test_barrido_completo_con_checkpoints_verdes(self, monkeypatch, alpha):
        """End-to-end troceado: ~9.150 tareas de chatgpt, checkpoints cada
        US$100 contra el BigQuery falso, y el conteo final cuadra."""
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq) == 0
        brands, categories, reactivos = alpha
        esperado = cfg.expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)["total"]
        assert len(bq.rows) == esperado

    def test_el_checkpoint_corre_despues_de_persistir(self, monkeypatch):
        """Si corriera ANTES de persistir el trozo, compararía contra filas
        que todavía no están escritas y abortaría por una pérdida que no
        existe — que es exactamente lo que pasaría sin trocear."""
        orden = []
        bq = _BigQueryFalso()
        persistir_real = bq.persistir

        def persistir_espiado(rows, replace_error_rows=False):
            orden.append(("persist", len(rows)))
            persistir_real(rows, replace_error_rows)

        bq.persistir = persistir_espiado
        agregar_real = bq.agregar

        def agregar_espiado(run_id, table=None):
            orden.append(("checkpoint", len(bq.rows)))
            return agregar_real(run_id)

        bq.agregar = agregar_espiado
        assert _correr_job_con_bq(monkeypatch, bq) == 0
        assert orden[0][0] == "persist", "el primer efecto no fue persistir"
        # Todo checkpoint tiene que ver EXACTAMENTE lo persistido hasta ese
        # momento. Esta es la propiedad de verdad, y es más fuerte que
        # "el evento anterior fue un persist": si el checkpoint corriera
        # antes de escribir su trozo, vería de menos y esto explotaría.
        #
        # No se exige que el evento inmediatamente anterior sea un persist:
        # dos checkpoints SÍ pueden quedar pegados cuando el último trozo
        # cruza un umbral de gasto y enseguida corre el checkpoint de
        # cierre. Con la batería de 4 registros no pasaba (el gasto de
        # el último umbral quedaba lejos del final); con la de 3 el último
        # umbral queda
        # pegado al cierre. Era una coincidencia aritmética, no la regla.
        persistidas = 0
        vio_persist = False
        for evento, n in orden:
            if evento == "persist":
                persistidas += n
                vio_persist = True
            else:
                assert vio_persist, "un checkpoint corrió antes del primer persist"
                assert n > 0, "un checkpoint miró una tabla vacía"
                assert n == persistidas, (
                    f"el checkpoint vio {n} filas y se habían persistido "
                    f"{persistidas}: corrió antes de escribir su trozo")

    def test_una_fila_perdida_aborta_el_barrido(self, monkeypatch):
        """EL test del encargo: el job NO puede terminar en verde si
        BigQuery no tiene lo que el job cree haber escrito."""
        bq = _BigQueryFalso()
        bq.perdidas = 1          # se pierde una fila de cada trozo
        with pytest.raises(ck.CheckpointFailed) as exc:
            _correr_job_con_bq(monkeypatch, bq)
        assert "chatgpt/api" in str(exc.value)
        assert "faltan" in str(exc.value)

    def test_aborta_no_advierte(self, monkeypatch):
        """Mutante pedido por el operador: que el checkpoint advierta en vez de
        abortar. `CheckpointFailed` hereda de SystemExit, así que un job que
        no la capture termina — nunca sigue gastando sobre datos malos."""
        bq = _BigQueryFalso()
        bq.perdidas = 1
        with pytest.raises(ck.CheckpointFailed) as exc:
            _correr_job_con_bq(monkeypatch, bq)
        assert isinstance(exc.value, SystemExit)
        # Y se corta en el PRIMER checkpoint fallido, no al final: quedan
        # filas sin cosechar.
        esperado_total = 10790  # marcas de diciembre en el catálogo
        assert len(bq.rows) < esperado_total, (
            "el barrido siguió hasta el final pese al checkpoint fallido")

    def test_el_brazo_sin_busqueda_con_fuentes_aborta(self, monkeypatch):
        """El otro modo de falla: el ruteo se rompe y las filas del brazo de
        control vuelven con fuentes. Se simula con un provider que busca
        siempre, ignorando `search` — que es exactamente lo que pasaría si
        el troceo mandara el brazo equivocado."""
        class _SiempreBusca(_Chatgpt):
            def harvest(self, tasks):
                return [HarvestOutcome(
                    answer_text="ok", platform_detail="fake",
                    sources=[{"title": "t", "url": "u", "domain": "d",
                              "position": 1}]) for _ in tasks]

        bq = _BigQueryFalso()
        with pytest.raises(ck.CheckpointFailed, match="ruteo del brazo sin búsqueda"):
            _correr_job_con_bq(monkeypatch, bq, provider_cls=_SiempreBusca)

    def test_sin_escribir_avisa_que_omite_los_checkpoints(self, monkeypatch, caplog):
        """Sin GCP_PROJECT no hay dónde verificar. Se avisa por log en vez
        de fingir que se verificó (las llamadas igual se pagaron)."""
        import logging

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_Chatgpt, "OPENAI_API_KEY", "OPENAI_MODEL")})
        env = {"RUN_ID": "run-seco", "PLATFORMS": "chatgpt", "METHODS": "api",
               "N_RUNS": "1", "OPENAI_API_KEY": "k", "SIN_ESCRIBIR_BQ": "on"}
        with caplog.at_level(logging.WARNING):
            assert alpha_job.main(env) == 0
        assert any("checkpoint" in r.message and "omitido" in r.message
                   for r in caplog.records)

    def test_el_resumen_reporta_gasto_y_checkpoints(self, monkeypatch, capsys):
        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        import json
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["gasto_usd_estimado"] > 0
        assert salida["checkpoints"], "no quedó registro de los checkpoints"
        primero = salida["checkpoints"][0]
        assert "gasto_usd_estimado" in primero and "superficies" in primero

    def test_bajar_el_umbral_produce_mas_checkpoints(self, monkeypatch, capsys):
        """Con los defaults, una corrida de ensayo sobre una superficie
        barata NO cruza ningún umbral (Gemini entero queda bajo los 100) y
        validaría solo el checkpoint final — justo la máquina que el ensayo
        viene a probar contra BigQuery real quedaría sin ejercitar.

        El test OBSERVA EL EFECTO (cuántos checkpoints corrieron), no solo
        que el job termine: una aserción sobre el conteo de filas pasa igual
        con la env var ignorada."""
        import json

        _correr_job_con_bq(monkeypatch, _BigQueryFalso())
        con_default = json.loads(
            capsys.readouterr().out.strip().splitlines()[-1])["checkpoints"]

        _correr_job_con_bq(monkeypatch, _BigQueryFalso(),
                           env_extra={"CHECKPOINT_UMBRAL_USD": "10"})
        con_umbral_bajo = json.loads(
            capsys.readouterr().out.strip().splitlines()[-1])["checkpoints"]

        # Un cruce por cada US$ 100 de la tabla más el final obligatorio
        # (chatgpt ⇒ 9 + 1 con la tabla v2 y las 147 marcas nuevas de la
        # batería v2; eran 7 + 1 antes; 10 + 1
        # con las marcas de diciembre en el catálogo).
        assert len(con_default) == 11
        assert len(con_umbral_bajo) > len(con_default) * 3, (
            f"CHECKPOINT_UMBRAL_USD no tuvo efecto: {len(con_umbral_bajo)} "
            f"checkpoints con umbral 10, contra {len(con_default)} con el "
            f"default")

        # EL TROZO PONE UN TECHO AL NÚMERO DE CHECKPOINTS, y eso importa
        # para configurar un ensayo. Un trozo dispara COMO MUCHO un
        # checkpoint, aunque cruce tres umbrales de una: verificar dos veces
        # seguidas el mismo estado acumulado solo gastaría consultas. Así
        # que con trozos de US$25 y umbral de US$10, el número de
        # checkpoints lo fija el trozo (~19), no el umbral (~47).
        #
        # Consecuencia práctica: para un ensayo hay que bajar LOS DOS. Bajar
        # solo el umbral no ejercita más el checkpoint de lo que permita el
        # tamaño del trozo.
        _correr_job_con_bq(monkeypatch, _BigQueryFalso(),
                           env_extra={"CHECKPOINT_UMBRAL_USD": "10",
                                      "TROZO_OBJETIVO_USD": "5"})
        con_los_dos = json.loads(
            capsys.readouterr().out.strip().splitlines()[-1])["checkpoints"]
        assert len(con_los_dos) > len(con_umbral_bajo) * 2, (
            f"bajar también el trozo tiene que destrabar el techo: "
            f"{len(con_los_dos)} contra {len(con_umbral_bajo)}")

    def test_bajar_el_objetivo_produce_mas_trozos(self, monkeypatch):
        """Mismo criterio: se cuenta cuántas veces se persistió, que es el
        número de trozos. Sin observar eso, la env var podría estar
        ignorada y el test pasaría igual."""
        def contar_persists(env_extra=None):
            bq = _BigQueryFalso()
            persists = []
            real = bq.persistir
            bq.persistir = lambda rows, rep=False: (persists.append(len(rows)),
                                                     real(rows, rep))
            _correr_job_con_bq(monkeypatch, bq, env_extra=env_extra)
            return len(persists)

        default = contar_persists()
        chico = contar_persists({"TROZO_OBJETIVO_USD": "5"})
        assert chico > default * 2, (
            f"TROZO_OBJETIVO_USD no tuvo efecto: {chico} trozos con objetivo "
            f"5 contra {default} con el default de 25")

    def test_los_defaults_no_cambian(self, monkeypatch, capsys):
        """Las dos env vars son para ensayos: sin ellas, el comportamiento
        es exactamente el de siempre (US$25 por trozo, US$100 de umbral)."""
        import json

        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        # chatgpt con la tabla v2 y las 147 marcas nuevas de la batería v2
        # ⇒ 9 cruces de US$100 + el final (eran 7 + 1 antes); 10 + 1 con las
        # marcas de diciembre en el catálogo.
        assert len(salida["checkpoints"]) == 11
        assert salida["checkpoints"][0]["gasto_usd_estimado"] == pytest.approx(
            100, abs=5)


class TestConcurrenciaConfigurable:
    def test_default_conservador_salvo_claude(self):
        """Claude arranca en 8 por decisión del equipo (ver
        CONCURRENCIA_POR_PLATAFORMA); el resto en 4."""
        assert alpha_job.concurrencia_de("chatgpt", {}) == 4
        assert alpha_job.concurrencia_de("claude", {}) == 8

    def test_override_por_plataforma_gana_sobre_el_general(self):
        """Los límites de tasa no son los mismos en cada proveedor, y Claude
        —el cuello— es el más caro de reventar contra un 429."""
        env = {"CONCURRENCIA": "16", "CONCURRENCIA_CLAUDE": "2"}
        assert alpha_job.concurrencia_de("claude", env) == 2
        assert alpha_job.concurrencia_de("chatgpt", env) == 16
        assert alpha_job.concurrencia_de("gemini", env) == 16

    def test_cero_o_negativo_es_error_de_config(self):
        with pytest.raises(ValueError, match="CONCURRENCIA"):
            alpha_job.concurrencia_de("claude", {"CONCURRENCIA": "0"})

    def test_los_providers_se_construyen_con_su_concurrencia(self, monkeypatch):
        class _Fake:
            platform = "chatgpt"
            method = "api"
            supports_no_search = True

            def __init__(self, *a, **kw):
                self.search = kw.get("search", True)

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_Fake, "OPENAI_API_KEY", "OPENAI_MODEL")})
        providers = alpha_job.build_alpha_providers(
            ["chatgpt"], ["api"], search=True,
            env={"OPENAI_API_KEY": "k", "CONCURRENCIA_CHATGPT": "7"})
        assert [p.concurrencia for p in providers] == [7]


class TestApifyFueraDelDefaultPeroInvocable:
    def test_el_default_de_rutina_no_trae_scraping(self):
        """El equipo lo sacó de la rutina: 311 de las 487 horas del barrido
        secuencial, 142 s por llamada, para una sola superficie."""
        assert alpha_job.DEFAULT_METHODS == "api"
        assert "scraped" not in alpha_job.DEFAULT_METHODS

    def test_sigue_siendo_invocable_con_methods_scraped(self, monkeypatch):
        """No se borra: cumplió su papel de control en el experimento (§11.2,
        el efecto era MÁS fuerte en la superficie real que por API) y va a
        volver a hacer falta para revalidar."""
        construidos = []

        class _FakeApify:
            method = "scraped"

            def __init__(self, platform, token, build=None):
                self.platform = platform
                construidos.append((platform, token, build))

        monkeypatch.setattr(alpha_job, "ApifyProvider", _FakeApify)
        providers = alpha_job.build_alpha_providers(
            ["chatgpt", "claude"], ["scraped"], search=True,
            env={"APIFY_TOKEN": "t"})
        # claude no tiene actor (D5); chatgpt sí. Sin APIFY_BUILD_* corre el
        # build por defecto del actor.
        assert construidos == [("chatgpt", "t", None)]
        assert [p.platform for p in providers] == ["chatgpt"]

    def test_apify_build_por_plataforma_fija_el_build(self, monkeypatch):
        """El build por defecto de un actor lo mueve su autor sin aviso
        (Copilot: 0.0.52 en septiembre, 0.0.92 el 2026-11-18);
        `APIFY_BUILD_<PLATAFORMA>` fija el build de la corrida."""
        construidos = []

        class _FakeApify:
            method = "scraped"

            def __init__(self, platform, token, build=None):
                self.platform = platform
                construidos.append((platform, build))

        monkeypatch.setattr(alpha_job, "ApifyProvider", _FakeApify)
        alpha_job.build_alpha_providers(
            ["chatgpt", "copilot"], ["scraped"], search=True,
            env={"APIFY_TOKEN": "t", "APIFY_BUILD_COPILOT": " 0.0.52 "})
        assert construidos == [("chatgpt", None), ("copilot", "0.0.52")]

    def test_apify_actor_por_plataforma_elige_el_alternativo(self, monkeypatch):
        """`APIFY_ACTOR_COPILOT` cambia el actor solo de Copilot; sin ella,
        el provider se construye como siempre (sin el kwarg)."""
        construidos = []

        class _FakeApify:
            method = "scraped"

            def __init__(self, platform, token, build=None, **kw):
                self.platform = platform
                construidos.append((platform, kw))

        monkeypatch.setattr(alpha_job, "ApifyProvider", _FakeApify)
        alpha_job.build_alpha_providers(
            ["chatgpt", "copilot"], ["scraped"], search=True,
            env={"APIFY_TOKEN": "t",
                 "APIFY_ACTOR_COPILOT": " lofomachines/microsoft-copilot-responses-scraper "})
        assert construidos == [
            ("chatgpt", {}),
            ("copilot", {"actor": "lofomachines/microsoft-copilot-responses-scraper"})]

    def test_scraped_sin_token_es_error_de_config(self):
        with pytest.raises(SystemExit, match="APIFY_TOKEN"):
            alpha_job.build_alpha_providers(["chatgpt"], ["scraped"],
                                            search=True, env={})

    def test_scraped_no_participa_del_brazo_sin_busqueda(self, monkeypatch):
        """Ningún actor de Apify expone interruptor de búsqueda, y
        `expand_alpha_tasks` tampoco le genera tareas de ese brazo: las dos
        mitades de la regla tienen que coincidir."""
        monkeypatch.setattr(alpha_job, "ApifyProvider",
                            lambda platform, token: None)
        assert alpha_job.build_alpha_providers(
            ["chatgpt"], ["scraped"], search=False,
            env={"APIFY_TOKEN": "t"}) == []
        assert not cfg.surface_allows_no_search("chatgpt", "scraped")


class TestObservabilidadYWatchdog:
    def test_cada_trozo_deja_una_linea_de_log(self, monkeypatch, caplog):
        """Hueco que el operador encontró en el ensayo: media hora sin saber si el
        bucle avanzaba o estaba colgado, y hubo que consultar BigQuery para
        confirmarlo. Un proceso vivo pero colgado se ve idéntico a uno
        trabajando."""
        import logging

        bq = _BigQueryFalso()
        with caplog.at_level(logging.INFO, logger="segunlaia.alpha_job"):
            _correr_job_con_bq(monkeypatch, bq)
        lineas = [r.message for r in caplog.records if r.message.startswith("trozo ")]
        # Los trozos se arman por COSTO (US$25 objetivo), así que su número
        # se mueve con el tamaño de la batería: eran ~19 con 4 registros,
        # son ~17 con 3. Lo que el test fija no es cuántos son, sino que no
        # falte ninguno: la numeración tiene que ir 1..N sin saltos.
        assert len(lineas) >= 15, f"solo {len(lineas)} líneas de trozo"
        numeros = [int(ln.split()[1]) for ln in lineas]
        assert numeros == list(range(1, len(lineas) + 1)), (
            f"faltan líneas de trozo o vienen desordenadas: {numeros}")
        primera = lineas[0]
        for dato in ("chatgpt/api", "tareas", "despachadas", "costo real del trozo",
                     "gasto real acumulado", "estimado por tarifa"):
            assert dato in primera, f"la línea no dice {dato!r}: {primera!r}"

    def test_el_watchdog_late_con_cada_tarea_completada(self, monkeypatch):
        """Con N llamadas en vuelo, 'no avanza' ya no puede ser 'no terminó
        una unidad': una unidad tarda más justamente porque hay N en
        paralelo. El criterio pasa a ser 'ninguna tarea completó'."""
        latidos = []

        class _WatchdogFalso:
            def __init__(self, timeout_s):
                self.timeout_s = timeout_s

            def start(self):
                pass

            def heartbeat(self, context=""):
                latidos.append(context)

            def stop(self):
                latidos.append("stop")

        import segunlaia.watchdog as wd
        monkeypatch.setattr(wd, "Watchdog", _WatchdogFalso)
        _correr_job_con_bq(monkeypatch, _BigQueryFalso())
        assert latidos[-1] == "stop"
        assert len(latidos) - 1 == 11038, (  # rubros eléctricos y marcas de diciembre; 9.878 antes
            f"se esperaba un latido por tarea completada, hubo {len(latidos) - 1}")

    def test_watchdog_desactivable_avisando(self, monkeypatch, caplog):
        import logging

        with caplog.at_level(logging.WARNING, logger="segunlaia.alpha_job"):
            _correr_job_con_bq(monkeypatch, _BigQueryFalso(),
                               env_extra={"WATCHDOG_TIMEOUT_S": "0"})
        assert any("watchdog DESACTIVADO" in r.message for r in caplog.records)


class TestSuperficiesDeRutina:
    def test_la_scrapeada_que_sale_es_chatgpt_no_google_ai_mode(self):
        """`google_ai_mode` va por SerpApi (6,0 s) y SE QUEDA; la que sale
        es `chatgpt/scraped` (142,4 s). El set completo se fija en
        TestConfigFinalDelBarrido."""
        assert "google_ai_mode" in alpha_job.DEFAULT_PLATFORMS
        assert alpha_job.DEFAULT_METHODS == "api"
        assert ck.costo_por_llamada("google_ai_mode", "api") < ck.costo_por_llamada(
            "chatgpt", "api")

    def test_google_ai_mode_se_construye_con_serpapi(self, monkeypatch):
        """No está en API_PROVIDER_CLASSES porque su provider es SerpApi,
        con constructor propio (no toma model/temperature/seed/search)."""
        construidos = []

        class _FakeSerpApi:
            platform = "google_ai_mode"
            method = "api"

            def __init__(self, api_key):
                construidos.append(api_key)

        monkeypatch.setattr(alpha_job, "SerpApiProvider", _FakeSerpApi)
        providers = alpha_job.build_alpha_providers(
            ["google_ai_mode"], ["api"], search=True,
            env={"SERPAPI_API_KEY": "sk"})
        assert construidos == ["sk"]
        assert [p.platform for p in providers] == ["google_ai_mode"]

    def test_google_ai_mode_sin_key_es_error_de_config(self):
        with pytest.raises(SystemExit, match="SERPAPI_API_KEY"):
            alpha_job.build_alpha_providers(["google_ai_mode"], ["api"],
                                            search=True, env={})

    def test_google_ai_mode_no_tiene_brazo_sin_busqueda(self, monkeypatch):
        """La búsqueda ES la superficie: no hay interruptor que apagar, y
        `expand_alpha_tasks` tampoco le genera tareas de ese brazo."""
        monkeypatch.setattr(alpha_job, "SerpApiProvider",
                            lambda api_key: pytest.fail("no debió construirse"))
        assert alpha_job.build_alpha_providers(
            ["google_ai_mode"], ["api"], search=False,
            env={"SERPAPI_API_KEY": "sk"}) == []

    def test_una_plataforma_sin_provider_api_falla_fuerte(self):
        """ERA UN SALTO SILENCIOSO, y por poco cuesta caro: google_ai_mode
        no está en API_PROVIDER_CLASSES, así que pedirla habría salteado la
        superficie ENTERA —7.797 tareas— sin decir nada. El runner las
        habría marcado 'sin provider configurado' (status='error') y el
        checkpoint las habría contado como persistidas, porque verifica que
        se preguntó todo, no que todo respondiera."""
        with pytest.raises(SystemExit, match="No hay provider para inventada/api"):
            alpha_job.build_alpha_providers(["inventada"], ["api"],
                                            search=True, env={})

    def test_validar_superficies_acepta_la_rutina(self):
        alpha_job.validar_superficies(
            alpha_job.DEFAULT_PLATFORMS.split(","), ["api"])

    def test_validar_superficies_rechaza_lo_que_no_tiene_provider(self):
        """claude es la única sin actor de Apify (D5). perplexity,
        google_ai_mode y gemini SÍ tienen — verificado contra
        ACTOR_BY_PLATFORM, no supuesto."""
        from segunlaia.providers.apify_provider import ACTOR_BY_PLATFORM

        assert "claude" not in ACTOR_BY_PLATFORM
        assert {"chatgpt", "gemini", "perplexity", "google_ai_mode"} <= set(
            ACTOR_BY_PLATFORM)
        with pytest.raises(SystemExit, match="claude/scraped"):
            alpha_job.validar_superficies(["chatgpt", "claude"], ["scraped"])
        with pytest.raises(SystemExit, match="inventada/api"):
            alpha_job.validar_superficies(["inventada"], ["api"])

    def test_perplexity_sigue_siendo_invocable_por_config(self):
        """Quedó fuera de la rutina por omisión, no por decisión. Si el equipo la
        suma, entra por config y no por código."""
        alpha_job.validar_superficies(["perplexity"], ["api"])
        assert cfg.surface_allows_no_search("perplexity", "api") is False


class TestSuperficiesEnParalelo:
    """Los límites de tasa son por proveedor, así que las superficies no
    contienden: el total pasa de ser la suma a ser la más lenta."""

    class _ProviderLento:
        method = "api"
        supports_no_search = True

        def __init__(self, api_key, model=None, temperature=0, seed=None,
                     search=True):
            self.search = search
            self.model = "fake"

        def harvest(self, tasks):
            time.sleep(0.001)
            return [HarvestOutcome(
                answer_text="ok", platform_detail="fake",
                sources=[{"title": "t", "url": "u", "domain": "d",
                          "position": 1}] if self.search else [])
                for _ in tasks]

    def _correr(self, monkeypatch, bq, env_extra=None):
        clases = {}
        for plat, key in (("chatgpt", "OPENAI_API_KEY"),
                          ("gemini", "GOOGLE_AI_API_KEY")):
            clases[plat] = (type(f"_P{plat}", (self._ProviderLento,),
                                 {"platform": plat}), key, f"{plat.upper()}_MODEL")
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", clases)
        monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
        import segunlaia.bq as bqmod
        monkeypatch.setattr(bqmod, "ensure_schema", lambda *a, **kw: None)
        monkeypatch.setattr(bqmod, "write_rows_idempotent",
                            lambda c, p, d, rows, **kw: (
                                bq.persistir(rows, kw.get("replace_error_rows", False))
                                or len(rows)))
        monkeypatch.setattr(bqmod, "existing_response_ids",
                            lambda c, p, d, run_id, table="raw_responses",
                            exclude_statuses=(): bq.response_ids(
                                run_id, exclude_statuses))
        monkeypatch.setattr(alpha_job, "consultar_checkpoint",
                            lambda c, p, d, run_id, table="raw_responses", retiradas=(): bq.agregar(run_id, retiradas))
        env = {"RUN_ID": "run-par", "GCP_PROJECT": "p",
               "PLATFORMS": "chatgpt,gemini", "METHODS": "api", "N_RUNS": "1",
               "OPENAI_API_KEY": "k", "GOOGLE_AI_API_KEY": "k",
               "CHECKPOINT_UMBRAL_USD": "5", "TROZO_OBJETIVO_USD": "2"}
        env.update(env_extra or {})
        return alpha_job.main(env)

    def test_las_superficies_se_solapan_cuando_se_activa(self, monkeypatch):
        """Prueba del paralelismo real entre SUPERFICIES (no dentro de una).
        Hay que pedirlo: el default es 'off' por decisión del operador."""
        estado = self._espiar_superficies(monkeypatch)
        assert self._correr(monkeypatch, _BigQueryFalso(),
                            {"SUPERFICIES_EN_PARALELO": "on"}) == 0
        assert estado["max"] > 1, (
            "las superficies no se solaparon: siguen corriendo en serie")

    def _espiar_superficies(self, monkeypatch):
        """Cuenta cuántas SUPERFICIES DISTINTAS cosechan a la vez.

        Contar llamadas en vuelo no sirve acá: dentro de una superficie
        `ProviderConcurrente` ya corre 4 en paralelo, así que el solapamiento
        de llamadas es >1 aunque las superficies vayan en serie. Lo que se
        mide es el paralelismo ENTRE superficies."""
        estado = {"max": 0, "en_vuelo": set()}
        lock = threading.Lock()
        original = self._ProviderLento.harvest

        def espiado(self_provider, tasks):
            with lock:
                estado["en_vuelo"].add(self_provider.platform)
                estado["max"] = max(estado["max"], len(estado["en_vuelo"]))
            try:
                return original(self_provider, tasks)
            finally:
                with lock:
                    estado["en_vuelo"].discard(self_provider.platform)

        monkeypatch.setattr(self._ProviderLento, "harvest", espiado)
        return estado

    def test_en_serie_POR_DEFECTO(self, monkeypatch):
        """El default lleva la decisión del operador, no solo la documentación: si
        fuera 'on', olvidarse de la variable daría lo que se congeló."""
        estado = self._espiar_superficies(monkeypatch)
        self._correr(monkeypatch, _BigQueryFalso())      # sin env var
        assert estado["max"] == 1, (
            f"el default corrió {estado['max']} superficies a la vez; "
            f"tiene que ser en serie salvo que se pida lo contrario")

    def test_en_serie_si_se_apaga_explicitamente(self, monkeypatch):
        estado = self._espiar_superficies(monkeypatch)
        self._correr(monkeypatch, _BigQueryFalso(),
                     {"SUPERFICIES_EN_PARALELO": "off"})
        assert estado["max"] == 1

    def test_ningun_checkpoint_da_falso_positivo_con_superficies_a_la_vez(
            self, monkeypatch, capsys):
        """LA CARRERA QUE LA SECCIÓN CRÍTICA EVITA. El orden por trozo es
        persistir y después incrementar `despachado`. Si un checkpoint de
        OTRA superficie se colara entre esos dos pasos, vería en BigQuery
        filas que `despachado` todavía no cuenta y reportaría 'sobran
        filas': abortaría un barrido sano.

        Con umbral y trozo bajos, acá corren decenas de checkpoints mientras
        dos superficies escriben en paralelo. Ninguno debe fallar, y cada
        uno debe ver despachadas == persistidas."""
        import json

        bq = _BigQueryFalso()
        assert self._correr(monkeypatch, bq,
                            {"SUPERFICIES_EN_PARALELO": "on"}) == 0
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        checkpoints = salida["checkpoints"]
        assert len(checkpoints) > 10, (
            f"muy pocos checkpoints para ejercitar la carrera: {len(checkpoints)}")
        for ck_resumen in checkpoints:
            for superficie, datos in ck_resumen["superficies"].items():
                assert datos["despachadas"] == datos["persistidas"], (
                    f"checkpoint #{ck_resumen['checkpoint']} vio "
                    f"{superficie} con despachadas={datos['despachadas']} y "
                    f"persistidas={datos['persistidas']} — la publicación no "
                    f"fue atómica respecto del checkpoint")

    def test_un_checkpoint_fallido_en_un_hilo_aborta_el_barrido(self, monkeypatch):
        """HUECO REAL que encontró la mutación: sin `f.result()`, una
        excepción lanzada dentro del hilo de una superficie queda atrapada
        en su Future —`ThreadPoolExecutor.__exit__` espera pero NO
        re-lanza— y **el barrido sigue y termina en verde**. Con superficies
        en paralelo ésa es la única vía por la que un checkpoint puede
        fallar, así que perderla anula la defensa en el modo paralelo.

        EL TEST TIENE QUE AISLAR ESA VÍA. Mi primera versión perdía una fila
        de cada trozo, así que el checkpoint FINAL —que corre en el hilo
        principal— también fallaba y la excepción llegaba igual: el test
        pasaba con el mutante vivo, verde por la razón equivocada. Acá falla
        SOLO el primer checkpoint, que es el que ocurre dentro de un hilo:
        si no se propaga, el resto de la corrida es sana y `main` devuelve 0.
        """
        class _SoloElPrimero(Exception):
            pass

        bq = _BigQueryFalso()
        llamadas = {"n": 0}
        agregar_real = bq.agregar

        def agregar(run_id, table=None):
            llamadas["n"] += 1
            if llamadas["n"] == 1:
                raise _SoloElPrimero("checkpoint reventado dentro del hilo")
            return agregar_real(run_id)

        bq.agregar = agregar
        with pytest.raises(_SoloElPrimero):
            self._correr(monkeypatch, bq, {"SUPERFICIES_EN_PARALELO": "on"})

    def test_los_trozos_de_una_superficie_no_se_solapan(self, monkeypatch):
        """Los trozos de UNA superficie van en serie. Es lo que acota la
        pérdida ante una caída a un trozo (~US$25) y lo que hace predecible
        cuánto hay en vuelo; si se paralelizaran, el tamaño de trozo dejaría
        de significar lo que dice significar."""
        import collections

        en_vuelo = collections.Counter()
        maximo = {"n": 0}
        lock = threading.Lock()
        original = self._ProviderLento.harvest

        def espiado(self_provider, tasks):
            clave = self_provider.platform
            with lock:
                en_vuelo[clave] += 1
                maximo["n"] = max(maximo["n"], en_vuelo[clave])
            try:
                return original(self_provider, tasks)
            finally:
                with lock:
                    en_vuelo[clave] -= 1

        monkeypatch.setattr(self._ProviderLento, "harvest", espiado)
        self._correr(monkeypatch, _BigQueryFalso(),
                     {"SUPERFICIES_EN_PARALELO": "on", "CONCURRENCIA": "1"})
        # Con CONCURRENCIA=1 no hay paralelismo DENTRO del trozo, así que
        # todo solapamiento en una misma superficie vendría de trozos
        # corriendo a la vez.
        assert maximo["n"] == 1, (
            f"hubo {maximo['n']} llamadas a la vez en una misma superficie "
            f"con CONCURRENCIA=1: los trozos se están paralelizando")

    def test_el_conteo_final_cuadra_con_las_dos_superficies(self, monkeypatch,
                                                            alpha):
        brands, categories, reactivos = alpha
        bq = _BigQueryFalso()
        assert self._correr(monkeypatch, bq) == 0
        esperado = 2 * cfg.expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)["total"]
        assert len(bq.rows) == esperado


class TestConfigFinalDelBarrido:
    def test_las_cinco_superficies_por_omision(self):
        assert alpha_job.DEFAULT_PLATFORMS.split(",") == [
            "chatgpt", "claude", "gemini", "google_ai_mode", "perplexity"]
        assert alpha_job.DEFAULT_METHODS == "api"

    def test_claude_arranca_en_8_y_el_resto_en_4(self):
        """Lo justifica el dato: como las superficies corren en paralelo, el
        total lo manda la más lenta, y Claude son 104 de las 175 horas
        secuenciales."""
        assert alpha_job.concurrencia_de("claude", {}) == 8
        for otra in ("chatgpt", "gemini", "google_ai_mode", "perplexity"):
            assert alpha_job.concurrencia_de(otra, {}) == 4

    def test_el_env_sigue_ganando_sobre_el_default_por_plataforma(self):
        """Si Claude devuelve 429 sostenido hay que poder bajarlo sin tocar
        código."""
        assert alpha_job.concurrencia_de("claude", {"CONCURRENCIA_CLAUDE": "2"}) == 2
        assert alpha_job.concurrencia_de("claude", {"CONCURRENCIA": "6"}) == 6

    def test_perplexity_no_tiene_brazo_de_control(self):
        """Sonar no tiene modo memoria: su esperado son 6.528, igual que
        google_ai_mode."""
        assert not cfg.surface_allows_no_search("perplexity", "api")


class TestResumabilidad:
    """Incidente real 2026-09-20: `alpha_job` no llamaba a
    `existing_response_ids`, así que relanzar un barrido cortado re-pagaba
    TODO lo ya capturado. El MERGE da idempotencia de DATOS —no duplica
    filas— pero no evita volver a LLAMAR y volver a pagar."""

    def test_no_se_re_pide_lo_ya_capturado(self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)          # primera corrida completa
        filas_primera = len(bq.rows)
        assert filas_primera == 11038  # rubros eléctricos y marcas de diciembre; 9.878 antes

        llamadas = {"n": 0}

        class _Contador(_Chatgpt):
            def harvest(self, tasks):
                llamadas["n"] += len(tasks)
                return super().harvest(tasks)

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Contador)
        assert llamadas["n"] == 0, (
            f"se re-pidieron {llamadas['n']} tareas ya capturadas — eso es "
            f"re-pagar lo que ya está en BigQuery")
        assert len(bq.rows) == filas_primera, "se duplicaron filas"

    def test_las_filas_en_error_SI_se_reintentan(self, monkeypatch):
        """Con BQ_REPLACE_ERROR_ROWS=on, lo que quedó en error se vuelve a
        pedir — que es exactamente el caso del corte de crédito de Claude.
        Sin eso, un barrido con 7.168 errores quedaría tullido para
        siempre."""
        bq = _BigQueryFalso()

        class _Rompe(_Chatgpt):
            def harvest(self, tasks):
                return [HarvestOutcome(status="error",
                                       error_message="credito agotado")
                        for _ in tasks]

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Rompe,
                           env_extra={"BQ_REPLACE_ERROR_ROWS": "on"})
        assert all(r["status"] == "error" for r in bq.rows)
        en_error = len(bq.rows)

        llamadas = {"n": 0}

        class _Contador(_Chatgpt):
            def harvest(self, tasks):
                llamadas["n"] += len(tasks)
                return super().harvest(tasks)

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Contador,
                           env_extra={"BQ_REPLACE_ERROR_ROWS": "on"})
        assert llamadas["n"] == en_error, (
            f"se reintentaron {llamadas['n']} de {en_error} filas en error")

    def test_sin_replace_error_rows_no_se_reintenta_lo_que_no_se_podria_escribir(
            self, monkeypatch):
        """La atadura es deliberada: sin el flag, el MERGE insert-if-absent
        rebota la fila nueva, así que reintentar sería pagar una llamada que
        no se va a poder escribir."""
        bq = _BigQueryFalso()

        class _Rompe(_Chatgpt):
            def harvest(self, tasks):
                return [HarvestOutcome(status="error", error_message="x")
                        for _ in tasks]

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Rompe)
        llamadas = {"n": 0}

        class _Contador(_Chatgpt):
            def harvest(self, tasks):
                llamadas["n"] += len(tasks)
                return super().harvest(tasks)

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Contador)
        assert llamadas["n"] == 0

    def test_lo_salteado_cuenta_como_despachado(self, monkeypatch, capsys):
        """Si no contara, el checkpoint vería en BigQuery MÁS filas de las
        que esta ejecución despachó y reportaría 'sobran filas': abortaría
        un relanzamiento sano."""
        import json

        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        capsys.readouterr()
        _correr_job_con_bq(monkeypatch, bq)          # todo salteado
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        final = salida["checkpoints"][-1]["superficies"]["chatgpt/api"]
        assert final["despachadas"] == final["persistidas"] == 11038  # rubros eléctricos y marcas de diciembre; 9.878 antes


class TestSinEscribirBqExplicito:
    """Incidente real: una corrida sin escribir HACE y PAGA todas las llamadas, no escribe
    nada, y terminaba con exit 0 y el conteo en verde porque contaba las
    filas en memoria. Olvidar GCP_PROJECT no puede costar una superficie entera en
    silencio."""

    def test_sin_gcp_project_y_sin_pedir_sin_escribir_aborta(self, monkeypatch):
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_Chatgpt, "OPENAI_API_KEY", "OPENAI_MODEL")})
        with pytest.raises(SystemExit, match="SIN_ESCRIBIR_BQ"):
            alpha_job.main({"RUN_ID": "r", "PLATFORMS": "chatgpt",
                            "METHODS": "api", "N_RUNS": "1",
                            "OPENAI_API_KEY": "k"})

    def test_aborta_ANTES_de_construir_providers(self, monkeypatch):
        """El mensaje tiene que llegar antes de la primera llamada pagada,
        no después."""
        construidos = []

        class _NoDebe:
            platform, method, supports_no_search = "chatgpt", "api", True

            def __init__(self, *a, **kw):
                construidos.append(1)

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_NoDebe, "OPENAI_API_KEY", "OPENAI_MODEL")})
        with pytest.raises(SystemExit):
            alpha_job.main({"RUN_ID": "r", "PLATFORMS": "chatgpt",
                            "METHODS": "api", "N_RUNS": "1",
                            "OPENAI_API_KEY": "k"})
        assert construidos == []

    @pytest.mark.parametrize("valor", ["on", "off", ""])
    def test_el_nombre_anterior_aborta_con_cualquier_valor(self, monkeypatch, valor):
        """`DRY_RUN` sugería una corrida sin costo. No se ignora ni se acepta
        como sinónimo: aborta antes de construir un proveedor, nombra la
        variable nueva y avisa que igual se paga."""
        construidos = []

        class _NoDebe:
            platform, method, supports_no_search = "chatgpt", "api", True

            def __init__(self, *a, **kw):
                construidos.append(1)

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_NoDebe, "OPENAI_API_KEY", "OPENAI_MODEL")})
        with pytest.raises(SystemExit) as e:
            alpha_job.main({"RUN_ID": "r", "DRY_RUN": valor, "PLATFORMS": "chatgpt",
                            "METHODS": "api", "N_RUNS": "1", "OPENAI_API_KEY": "k"})
        mensaje = str(e.value)
        assert "SIN_ESCRIBIR_BQ" in mensaje
        assert "se pagan" in mensaje
        assert construidos == []

    def test_el_nombre_anterior_aborta_tambien_con_solo_estimar(self):
        with pytest.raises(SystemExit, match="SIN_ESCRIBIR_BQ"):
            alpha_job.main({"RUN_ID": "r", "DRY_RUN": "on", "SOLO_ESTIMAR": "on"})

    def test_sin_escribir_con_gcp_project_es_ambiguo_y_aborta(self, monkeypatch):
        with pytest.raises(SystemExit, match="ambiguo"):
            alpha_job.main({"RUN_ID": "r", "GCP_PROJECT": "p",
                            "SIN_ESCRIBIR_BQ": "on", "PLATFORMS": "chatgpt",
                            "METHODS": "api", "OPENAI_API_KEY": "k"})

    def test_la_corrida_sin_escribir_se_rotula_en_el_resumen(self, monkeypatch, capsys):
        """El JSON final de una corrida sin escribir era indistinguible del de una
        corrida exitosa: exit 0, ok=10790, conteo esperado==real."""
        import json

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_Chatgpt, "OPENAI_API_KEY", "OPENAI_MODEL")})
        monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
        alpha_job.main({"RUN_ID": "r", "PLATFORMS": "chatgpt", "METHODS": "api",
                        "N_RUNS": "1", "OPENAI_API_KEY": "k", "SIN_ESCRIBIR_BQ": "on"})
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["sin_escribir_bq"] is True
        assert "memoria" in salida["conteo"]["fuente"]
        assert "SIN_ESCRIBIR_BQ" in salida["conteo"]["fuente"]

    def test_con_proyecto_el_conteo_declara_bigquery_como_fuente(
            self, monkeypatch, capsys):
        import json

        _correr_job_con_bq(monkeypatch, _BigQueryFalso())
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["conteo"]["fuente"] == "bigquery"
        assert "sin_escribir_bq" not in salida


class TestLogDeGasto:
    def test_el_primer_trozo_ya_reporta_gasto(self, monkeypatch, caplog):
        """Iba al revés: el log salía ANTES de `gasto.registrar`, así que el
        primer trozo siempre decía US$ 0.00 y cada línea quedaba un trozo
        atrasada. En un incidente real costó tiempo de lectura y además
        indujo un diagnóstico equivocado."""
        import logging
        import re

        with caplog.at_level(logging.INFO, logger="segunlaia.alpha_job"):
            _correr_job_con_bq(monkeypatch, _BigQueryFalso())
        primera = next(r.message for r in caplog.records
                       if r.message.startswith("trozo 1 "))
        gasto = float(re.search(r"US\$ ([\d.]+)", primera).group(1))
        assert gasto > 0, f"el primer trozo reportó US$ {gasto}: {primera}"


class TestIncidente20260920:
    """El caso real: 71 llamadas pagadas, cero filas escritas, cero errores.

    MECANISMO (derivado del SQL, no inferido): al relanzar sin
    resumabilidad, el primer trozo vuelve a pedir tareas que YA estaban
    capturadas con `status='ok'`. El MERGE entonces no dispara ninguna de
    sus dos cláusulas:

        WHEN NOT MATCHED          → no, el response_id SÍ existe
        WHEN MATCHED AND
             T.status = 'error'   → no, el estado es 'ok'

    Resultado: 0 filas afectadas, ninguna excepción, la staging se crea y el
    `finally` la borra. Desde afuera es indistinguible de "no se intentó
    escribir" — que es justo lo que despistó el diagnóstico.

    Detalle que lo hizo tan confuso: el primer trozo son tareas de
    CATEGORÍA (reactivos 1.1–1.4, `brand_id IS NULL`), que son las primeras
    de la expansión y por lo tanto las primeras capturadas del barrido
    original. O sea, las que con más seguridad ya estaban en 'ok'.
    """

    def test_el_merge_no_hace_NADA_si_la_fila_ya_esta_ok(self):
        """El mecanismo, aislado: re-escribir una fila que ya está 'ok' no
        inserta (el response_id existe) ni actualiza (la cláusula exige
        `T.status = 'error'`). Cero filas afectadas, ninguna excepción.

        Desde afuera es idéntico a "no se intentó escribir", que es lo que
        despistó el diagnóstico durante horas."""
        from segunlaia.bq import merge_sql

        # La condición vive en el SQL, no en Python: se afirma sobre el SQL.
        sql = merge_sql("P.D.raw_responses", "P.D._staging", replace_error_rows=True)
        assert "WHEN NOT MATCHED THEN" in sql
        assert "WHEN MATCHED AND T.status = 'error' THEN" in sql

        bq = _BigQueryFalso()
        fila = {"response_id": "abc", "run_id": "r", "status": "ok",
                "platform": "claude", "method": "api", "level": "category",
                "brand_id": None, "category_id": "acuicultura",
                "reactivo_id": "1.1", "registro": "base", "web_search": True,
                "sources": []}
        bq.persistir([fila], replace_error_rows=True)
        assert len(bq.rows) == 1

        # Se vuelve a pedir la misma tarea (se PAGA) y se re-escribe.
        de_nuevo = {**fila, "answer_text": "respuesta nueva y cara"}
        bq.persistir([de_nuevo], replace_error_rows=True)
        assert len(bq.rows) == 1, "insertó una fila duplicada"
        assert "answer_text" not in bq.rows[0], (
            "pisó una fila 'ok': el MERGE solo puede tocar las 'error'")

    def test_el_checkpoint_SI_habria_cazado_el_incidente(self, monkeypatch):
        """Contracara: con el barrido ya poblado y sin resumabilidad, el
        checkpoint ve en BigQuery más filas de las que esta ejecución
        despachó y **aborta**.

        O sea que la defensa funcionaba: en el incidente real no saltó
        porque el umbral es de US$100 y cada trozo costaba US$10,20 — hacían
        falta ~10 trozos de 308 s (unos 51 min) y el proceso se mató a los
        ~8. La ventana de detección era de diez trozos, no infinita."""
        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        with pytest.raises(ck.CheckpointFailed, match="sobran"):
            _correr_job_con_bq(monkeypatch, bq, sin_resumabilidad=True,
                               env_extra={"BQ_REPLACE_ERROR_ROWS": "on"})

    def test_con_resumabilidad_el_mismo_caso_no_paga_nada(self, monkeypatch):
        """El arreglo: las mismas tareas ya 'ok' se saltean y no se pagan."""
        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        llamadas = {"n": 0}

        class _Contador(_Chatgpt):
            def harvest(self, tasks):
                llamadas["n"] += len(tasks)
                return super().harvest(tasks)

        _correr_job_con_bq(monkeypatch, bq, provider_cls=_Contador,
                           env_extra={"BQ_REPLACE_ERROR_ROWS": "on"})
        assert llamadas["n"] == 0

    def test_el_primer_trozo_son_tareas_de_categoria(self, alpha):
        """Por qué el incidente cayó justo donde más confundía: la expansión
        emite primero los reactivos de CATEGORÍA (1.1–1.4), así que el trozo
        1 de cualquier superficie son tareas con `brand_id IS NULL` — las
        primeras capturadas del barrido original y por lo tanto las que con
        más seguridad ya estaban en 'ok'. Eran 56 con la tabla de septiembre
        (claude 0,1822); con la v2 (0,0865) un trozo de US$ 10 lleva 116."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["claude"],
                               methods=["api"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        con, _ = alpha_job.split_by_search_arm(tasks)
        primer = alpha_job.trozos_por_costo(con, 10.0)[0]
        assert len(primer) == 116
        assert {t.level for t in primer} == {"category"}
        assert {t.brand_id for t in primer} == {None}
        assert {t.reactivo_id for t in primer} == {"1.1", "1.2", "1.3", "1.4"}


class TestLocaleDelBrazoDeControl:
    """El brazo de control va con `locale='none'` en TODA superficie.

    POR QUÉ: `api_providers._check_locale` rechaza `locale='cl'` cuando el
    provider se construyó con `search=False` —incluso en chatgpt y claude,
    que declaran `supports_locale_cl = True`—. Con `API_LOCALE=cl`, que es
    el default, el brazo de control era IMPOSIBLE de correr en todas las
    superficies salvo gemini, que se salvaba por una excepción escrita a
    mano. Verificado empíricamente por el operador el 2026-09-20: todas las tareas
    `*-nosearch` de chatgpt fallaban con ese ValueError.

    Semánticamente `locale='none'` es lo correcto, no un parche: sin
    búsqueda web no hay nada que localizar a nivel de API. El geo del
    cuestionario viaja en el TEXTO del reactivo ("...en Chile"), no en este
    campo.
    """

    def _tareas(self, alpha, platform, locale="cl"):
        brands, categories, reactivos = alpha
        config = RunConfig(run_id="r", platforms=[platform], methods=["api"],
                           n_runs=1, api_locale=locale)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        return alpha_job.aplicar_excepciones_de_locale(tasks)

    @pytest.mark.parametrize("platform", ["chatgpt", "claude", "gemini"])
    def test_el_control_va_con_locale_none_en_las_tres_superficies(
            self, alpha, platform):
        tasks = self._tareas(alpha, platform)
        _, sin = alpha_job.split_by_search_arm(tasks)
        assert sin, f"{platform}/api debería tener brazo de control"
        assert {t.locale for t in sin} == {"none"}

    def test_el_brazo_con_busqueda_NO_se_toca(self, alpha):
        """Guarda de mutación: la corrección no puede ser "poner todo en
        none". El brazo normal de chatgpt/claude conserva 'cl' —es el que
        mide la localización— y gemini sigue en 'none' por su excepción
        propia, que es anterior y por otra razón (no soporta locale='cl' ni
        siquiera con búsqueda)."""
        for platform in ("chatgpt", "claude"):
            con, _ = alpha_job.split_by_search_arm(self._tareas(alpha, platform))
            assert {t.locale for t in con} == {"cl"}, platform
        con_gemini, _ = alpha_job.split_by_search_arm(self._tareas(alpha, "gemini"))
        assert {t.locale for t in con_gemini} == {"none"}

    def test_con_api_locale_none_no_cambia_nada(self, alpha):
        """Si la corrida ya pidió 'none', la excepción es un no-op."""
        tasks = self._tareas(alpha, "chatgpt", locale="none")
        assert {t.locale for t in tasks} == {"none"}

    def test_el_response_id_del_control_se_deriva_con_locale_none(self, alpha):
        """`locale` es campo de identidad de `response_id` (models.py, C1),
        así que la excepción TIENE que aplicarse antes de derivarlo. Este
        test fija que el id que el job persiste es el de 'none', no el de
        'cl': si alguien mueve la transformación aguas abajo del cálculo,
        las filas del control quedan con un id que nadie puede reproducir.

        No hay retrocompatibilidad que romper: verificado contra BigQuery el
        2026-09-20, hay 0 filas con `web_search = FALSE` sobre 23.414.
        """
        from segunlaia.models import response_id as rid

        tasks = self._tareas(alpha, "chatgpt")
        _, sin = alpha_job.split_by_search_arm(tasks)
        t = next(x for x in sin if x.level == "brand")
        # TODOS los campos de identidad, no solo los que importan acá: el
        # hash los incluye a todos (`_IDENTITY_FIELDS`) y una llamada
        # incompleta compara contra un id que el código nunca produce.
        comunes = dict(
            run_id=t.run_id, method=t.method, platform=t.platform,
            level=t.level, brand_id=t.brand_id, category_id=t.category_id,
            prompt_id=t.prompt_id, run_index=t.run_index,
            reactivo_id=t.reactivo_id, registro=t.registro,
            web_search=t.web_search)
        esperado = rid(locale="none", **comunes)
        con_cl = rid(locale="cl", **comunes)
        assert t.response_id == esperado
        assert t.response_id != con_cl, (
            "si esto falla, `locale` dejó de entrar al hash y el test no "
            "está midiendo lo que cree")

    @pytest.mark.parametrize("platform,provider_attr", [
        ("chatgpt", "OpenAiApiProvider"),
        ("claude", "AnthropicApiProvider"),
        ("gemini", "GeminiApiProvider"),
    ])
    def test_el_control_pasa_el_check_locale_REAL_del_provider(
            self, alpha, platform, provider_attr):
        """El test que cierra el círculo: corre el `_check_locale` de verdad
        —el método real, con los atributos de clase reales— sobre las tareas
        que el job produce. Sin la excepción generalizada esto levanta el
        ValueError que el operador reprodujo en vivo.

        Se invoca el método sin construir el provider a propósito: el
        constructor real abre un cliente HTTP del SDK, y lo que este test
        verifica es la interacción entre el estado del provider y la tarea,
        no el SDK.
        """
        import types

        from segunlaia.providers import api_providers as ap

        provider_cls = getattr(ap, provider_attr)
        falso = types.SimpleNamespace(
            platform=platform, search=False,
            supports_locale_cl=provider_cls.supports_locale_cl)

        _, sin = alpha_job.split_by_search_arm(self._tareas(alpha, platform))
        for tarea in sin[:50]:
            provider_cls._check_locale(falso, tarea)   # no debe levantar

    def test_el_check_locale_real_SIGUE_rechazando_locale_cl_sin_busqueda(self):
        """Contraparte del anterior: el guardia de `api_providers` sigue
        vivo. Si este test se pone verde solo, alguien "arregló" el defecto
        allá y esta excepción del job pasó a ser redundante — vale la pena
        enterarse por un test y no por una corrida."""
        import types

        from segunlaia.models import HarvestTask
        from segunlaia.providers import api_providers as ap

        falso = types.SimpleNamespace(platform="chatgpt", search=False,
                                      supports_locale_cl=True)
        tarea = HarvestTask(
            run_id="r", platform="chatgpt", method="api", locale="cl",
            level="category", brand_id=None, category_id="c",
            prompt_id="3.2-base-nosearch", prompt_text="t", run_index=0,
            web_search=False, reactivo_id="3.2", registro="base")
        with pytest.raises(ValueError, match="no soporta locale='cl'"):
            ap.OpenAiApiProvider._check_locale(falso, tarea)


class TestFiltroDeBrazos:
    """`BRAZOS=con|sin|ambos` (default `ambos`). Existe para correr un brazo
    cuando el otro está bloqueado por cuota de la superficie: Gemini tiene
    su brazo con búsqueda topado a 1.500/día por la cuota de grounding, y
    sus 1.281 de control no tienen por qué esperar horas de 429.

    `BRAZOS=sin` rompe A PROPÓSITO la invariante del orden en serie (el
    comentario de `alpha_job.py`: primero con búsqueda, después sin), de la
    que dependía el chequeo exacto de registros del checkpoint.
    """

    def _rows_por_brazo(self, bq):
        return (sum(1 for r in bq.rows if r["web_search"]),
                sum(1 for r in bq.rows if r["web_search"] is False))

    def _esperado(self, alpha):
        brands, categories, reactivos = alpha
        con_control = cfg.expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)["total"]
        sin_control = cfg.expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=False)["total"]
        return sin_control, con_control - sin_control

    def test_el_default_es_ambos(self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq) == 0
        con, sin = self._rows_por_brazo(bq)
        assert (con, sin) == self._esperado(alpha)

    def test_ambos_explicito_es_igual_al_default(self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq,
                                  env_extra={"BRAZOS": "ambos"}) == 0
        assert self._rows_por_brazo(bq) == self._esperado(alpha)

    def test_brazos_con_no_paga_el_control(self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq,
                                  env_extra={"BRAZOS": "con"}) == 0
        esperado_con, _ = self._esperado(alpha)
        assert self._rows_por_brazo(bq) == (esperado_con, 0)

    def test_brazos_sin_no_paga_el_brazo_normal(self, monkeypatch, alpha):
        """El caso de Gemini. Y —lo que importa— NO da falso rojo: el
        checkpoint corre igual y tiene que pasar, aunque el brazo con
        búsqueda no exista para este run_id."""
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq,
                                  env_extra={"BRAZOS": "sin"}) == 0
        _, esperado_sin = self._esperado(alpha)
        assert self._rows_por_brazo(bq) == (0, esperado_sin)

    def test_brazos_sin_no_da_falso_rojo_en_el_histograma_de_registros(
            self, monkeypatch):
        """La causa exacta del falso rojo, aislada.

        `SQL_REGISTROS` filtra `AND web_search`, o sea el histograma mira
        SOLO el brazo con búsqueda. Si `marcas_despachadas` se poblara con
        las marcas del control, el checkpoint exigiría el histograma
        completo ({4: 390, 3: 37} para el reactivo 4.1) contra un BigQuery
        que para esas marcas no tiene NINGUNA fila con búsqueda, y abortaría
        una corrida sana. Se fuerza un umbral bajo para que corran varios
        checkpoints intermedios, no solo el final.
        """
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(
            monkeypatch, bq,
            env_extra={"BRAZOS": "sin", "CHECKPOINT_UMBRAL_USD": "5"}) == 0

    def test_brazos_sin_despues_de_con_sigue_cuadrando(self, monkeypatch, alpha):
        """El uso real: primero se corre el brazo normal, después el de
        control sobre el MISMO run_id. La segunda corrida no puede reportar
        "sobran filas" por las del brazo que ya está en la tabla — la
        siembra de `despachado` tiene que seguir mirando los DOS brazos.
        """
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq,
                                  env_extra={"BRAZOS": "con"}) == 0
        assert _correr_job_con_bq(monkeypatch, bq,
                                  env_extra={"BRAZOS": "sin"}) == 0
        esperado_con, esperado_sin = self._esperado(alpha)
        assert self._rows_por_brazo(bq) == (esperado_con, esperado_sin)

    @pytest.mark.parametrize("valor", ["todos", "si", "ninguno", "0", "con,sin",
                                       "both", "sin busqueda"])
    def test_un_valor_invalido_aborta(self, valor):
        with pytest.raises(SystemExit, match="BRAZOS"):
            alpha_job.validar_brazos(valor)

    @pytest.mark.parametrize("valor", ["con", "sin", "ambos", "AMBOS", " con ",
                                       "CON "])
    def test_los_valores_validos_se_normalizan(self, valor):
        assert alpha_job.validar_brazos(valor) == valor.strip().lower()

    @pytest.mark.parametrize("valor", [None, "", "   "])
    def test_ausente_o_vacio_es_ambos(self, valor):
        """Vacío se trata como no seteado, igual que el resto de las
        variables del job (`SUPERFICIES_EN_PARALELO`, `SIN_ESCRIBIR_BQ`,
        `WATCHDOG_TIMEOUT_S`). Un `BRAZOS=` colgando en un YAML de Cloud Run
        no puede abortar el barrido."""
        assert alpha_job.validar_brazos(valor) == "ambos"

    def test_brazos_invalido_aborta_ANTES_de_construir_providers(self, monkeypatch):
        """Igual que `validar_superficies`: el mensaje llega antes de la
        primera llamada pagada, no después."""
        construidos = []

        class _NoDebe:
            platform, method, supports_no_search = "chatgpt", "api", True

            def __init__(self, *a, **kw):
                construidos.append(1)

        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_NoDebe, "OPENAI_API_KEY", "OPENAI_MODEL")})
        with pytest.raises(SystemExit, match="BRAZOS"):
            alpha_job.main({"RUN_ID": "r", "GCP_PROJECT": "p",
                            "PLATFORMS": "chatgpt", "METHODS": "api",
                            "N_RUNS": "1", "OPENAI_API_KEY": "k",
                            "BRAZOS": "todos"})
        assert construidos == []

    def test_el_brazo_corrido_queda_en_el_resumen(self, monkeypatch, capsys):
        """Una corrida de un solo brazo tiene que ser legible como tal en el
        JSON de cierre: si no, nadie puede distinguir "corrí solo el
        control" de "perdí el brazo normal"."""
        import json

        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq, env_extra={"BRAZOS": "sin"})
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["brazos"] == "sin"


class TestConteoDeCierreConUnSoloBrazo:
    """El cierre con SIN_ESCRIBIR_BQ=on también daba falso rojo con un solo brazo.

    Es un gate distinto del checkpoint: `cfg.verify_alpha_counts` solo se
    llama cuando NO hay `GCP_PROJECT` (en una corrida real la fuente de
    verdad es el checkpoint contra BigQuery). Igual importa: la corrida sin escribir es
    justo donde se ensaya una corrida nueva antes de gastar, y que aborte
    con un rojo falso enseña a ignorar el rojo.

    ALCANCE REDUCIDO, DECLARADO: con un solo brazo se verifica el TOTAL por
    superficie, no el conteo por marca. El chequeo por marca vive dentro de
    `cfg.verify_alpha_counts`, que deriva el esperado internamente con
    `surface_allows_no_search` y no admite un solo brazo; ampliarlo toca
    `segunlaia/config.py`, que es de otro dominio. Reportado al operador.
    """

    def _sin_escribir(self, monkeypatch, brazos, pierde_filas=False):
        monkeypatch.setattr(
            alpha_job, "API_PROVIDER_CLASSES",
            {"chatgpt": (_Chatgpt, "OPENAI_API_KEY", "OPENAI_MODEL")})
        if pierde_filas:
            # Se pierden las filas ENTRE la cosecha y el conteo, igual que
            # `test_si_el_job_pierde_filas_no_termina_en_verde`. Un provider
            # que devolviera menos outcomes que tareas no simula este bug:
            # rompe el contrato del runner y dispara sus reintentos.
            real = alpha_job.run_harvest_incremental

            def perdedor(providers, tasks, on_rows, **kw):
                return real(providers, tasks, lambda rows: on_rows(rows[:-1]), **kw)

            monkeypatch.setattr(alpha_job, "run_harvest_incremental", perdedor)
        alpha_job.main({"RUN_ID": "r", "PLATFORMS": "chatgpt", "METHODS": "api",
                        "N_RUNS": "1", "OPENAI_API_KEY": "k", "SIN_ESCRIBIR_BQ": "on",
                        "BRAZOS": brazos})

    @pytest.mark.parametrize("brazos", ["con", "sin"])
    def test_un_solo_brazo_no_aborta_en_falso(self, monkeypatch, capsys, brazos):
        self._sin_escribir(monkeypatch, brazos)
        import json
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["brazos"] == brazos
        assert salida["conteo"]["alcance"] == f"brazo-unico-completo ({brazos})"
        # La verificación es COMPLETA para ese brazo (Opción 1), no un total
        # por superficie: el detalle trae el esperado real y cuadra.
        detalle = salida["conteo"]["detalle"]["chatgpt/api"]
        assert detalle["esperado"] == detalle["real"] > 0
        # Y declara explícitamente lo que NO cubre.
        assert "no dice nada" in salida["conteo"]["nota"]

    def test_ambos_conserva_el_chequeo_completo(self, monkeypatch, capsys):
        """Guarda de regresión: el camino normal —el del barrido de verdad—
        sigue corriendo `cfg.verify_alpha_counts` con todo su detalle por
        marca. Si esto se pusiera en 'reducido', habríamos apagado la
        verificación entera para ahorrarnos un caso de borde."""
        import json
        self._sin_escribir(monkeypatch, "ambos")
        salida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert salida["conteo"]["alcance"] == "completo"
        assert salida["conteo"]["detalle"]["chatgpt/api"]["esperado"] == \
            salida["conteo"]["detalle"]["chatgpt/api"]["real"]

    @pytest.mark.parametrize("brazos", ["con", "sin", "ambos"])
    def test_el_chequeo_reducido_NO_es_un_sello_de_goma(self, monkeypatch, brazos):
        """Lo que impide que "no dar falso rojo" se convierta en "no
        verificar nada": si el job pierde filas, el cierre tiene que abortar
        igual, también con un solo brazo."""
        with pytest.raises(AlphaCountMismatch):
            self._sin_escribir(monkeypatch, brazos, pierde_filas=True)


class TestVerifyAlphaCountsPorBrazo:
    """El kwarg `brazos` de `cfg.verify_alpha_counts` (Opción 1, autorizada
    por el operador el 2026-09-20).

    Los tests unitarios de esta función viven normalmente en
    `tests/test_alpha_config.py`; van acá para no tocar el archivo de tests
    de otro dominio por un cambio que nació en éste. Reportado al operador.
    """

    def _brazos(self, alpha, platform="chatgpt"):
        brands, categories, reactivos = alpha
        config = RunConfig(run_id="r", platforms=[platform], methods=["api"],
                           n_runs=1)
        tasks = alpha_job.aplicar_excepciones_de_locale(
            cfg.expand_alpha_tasks(config, brands, categories, reactivos))
        return alpha_job.split_by_search_arm(tasks)

    def test_el_default_sigue_exigiendo_los_dos_brazos(self, alpha):
        """La condición que puso el operador: el default no cambia nada. Con solo un
        brazo cosechado, el default TIENE que seguir fallando."""
        brands, categories, reactivos = alpha
        con, sin = self._brazos(alpha)
        with pytest.raises(AlphaCountMismatch):
            verify_alpha_counts(_rows_de(con), brands, categories, reactivos,
                                n_runs=1)
        resumen = verify_alpha_counts(_rows_de(con + sin), brands, categories,
                                      reactivos, n_runs=1)
        assert resumen["chatgpt/api"]["esperado"] == len(con) + len(sin)

    @pytest.mark.parametrize("brazo", ["con", "sin"])
    def test_cada_brazo_se_verifica_contra_lo_que_ESE_brazo_declaro(
            self, alpha, brazo):
        brands, categories, reactivos = alpha
        con, sin = self._brazos(alpha)
        propio, ajeno = (con, sin) if brazo == "con" else (sin, con)
        resumen = verify_alpha_counts(_rows_de(propio), brands, categories,
                                      reactivos, n_runs=1, brazos=brazo)
        assert resumen["chatgpt/api"] == {"esperado": len(propio),
                                          "real": len(propio)}
        # Y el brazo ajeno no pasa por el esperado de éste: si pasara, el
        # kwarg no estaría discriminando nada.
        with pytest.raises(AlphaCountMismatch):
            verify_alpha_counts(_rows_de(ajeno), brands, categories,
                                reactivos, n_runs=1, brazos=brazo)

    def test_una_superficie_sin_brazo_de_control_espera_cero(self, alpha):
        """`perplexity/api` no tiene brazo de control (no tiene modo
        memoria). Con `brazos='sin'` su esperado es 0, no el total."""
        brands, categories, reactivos = alpha
        con, sin = self._brazos(alpha, platform="perplexity")
        assert sin == []
        with pytest.raises(AlphaCountMismatch, match="esperadas 0"):
            verify_alpha_counts(_rows_de(con), brands, categories, reactivos,
                                n_runs=1, brazos="sin")

    def test_el_detalle_por_MARCA_vuelve_con_un_solo_brazo(self, alpha):
        """Lo que la Opción 1 recupera y el chequeo reducido no tenía: si
        falta una marca entera del brazo de control, el mensaje la nombra.
        Se quitan las filas de UNA marca y se agregan otras tantas de otra,
        para que el total por superficie cuadre y el único modo de
        detectarlo sea el conteo por marca."""
        brands, categories, reactivos = alpha
        _, sin = self._brazos(alpha)
        victima = sin[0].brand_id
        assert victima
        quitadas = [t for t in sin if t.brand_id == victima]
        quedan = [t for t in sin if t.brand_id != victima]
        relleno = quedan[:len(quitadas)]
        filas = _rows_de(quedan) + _rows_de(relleno)
        for i, fila in enumerate(filas[-len(relleno):]):
            fila["response_id"] = f"relleno-{i}"   # no colisionan
        assert len(filas) == len(sin), "el total por superficie debe cuadrar"
        with pytest.raises(AlphaCountMismatch, match=victima):
            verify_alpha_counts(filas, brands, categories, reactivos,
                                n_runs=1, brazos="sin")

    @pytest.mark.parametrize("valor", ["todos", "", None, "CON"])
    def test_un_brazo_desconocido_es_error_de_programacion(self, alpha, valor):
        brands, categories, reactivos = alpha
        con, _ = self._brazos(alpha)
        with pytest.raises(ValueError, match="brazos"):
            verify_alpha_counts(_rows_de(con), brands, categories, reactivos,
                                n_runs=1, brazos=valor)


class TestWatchdogConProvidersQueAgrupan:
    """El watchdog exige un latido cada `timeout_s`, y el latido lo emite
    CADA TAREA QUE COMPLETA. Con un provider que agrupa, las tareas completan
    de a lote: el hueco entre latidos deja de ser la duración de una pregunta
    (~95 s medidos contra Apify) y pasa a ser la de un lote de 25 (~250-450 s
    estimados). El default de 600 s quedaba demasiado justo y habría matado
    corridas sanas — que es exactamente el modo de falla que el watchdog
    existe para NO tener.
    """

    def test_el_default_sube_cuando_hay_un_provider_que_agrupa(self):
        from segunlaia.alpha_job import (
            WATCHDOG_AGRUPADO_S,
            WATCHDOG_DEFAULT_S,
            watchdog_timeout_de,
        )

        assert watchdog_timeout_de(["api"], env={}) == WATCHDOG_DEFAULT_S
        assert watchdog_timeout_de(["scraped"], env={}) == WATCHDOG_AGRUPADO_S
        assert watchdog_timeout_de(["api", "scraped"], env={}) == WATCHDOG_AGRUPADO_S
        assert WATCHDOG_AGRUPADO_S > WATCHDOG_DEFAULT_S

    def test_la_variable_de_entorno_sigue_ganando(self):
        from segunlaia.alpha_job import watchdog_timeout_de

        assert watchdog_timeout_de(
            ["scraped"], env={"WATCHDOG_TIMEOUT_S": "60"}) == 60.0
        assert watchdog_timeout_de(
            ["api"], env={"WATCHDOG_TIMEOUT_S": "0"}) == 0.0

    def test_scraped_es_exactamente_el_metodo_que_agrupa(self):
        """El default de arriba se elige por MÉTODO, así que esa equivalencia
        tiene que ser verdad y no un supuesto: hoy el único provider que
        declara agrupamiento es el de Apify, y Apify es todo lo `scraped`.
        Si mañana un provider `api` aprende a agrupar, este test cae y obliga
        a revisar el default en vez de dejar el watchdog corto en silencio.
        """
        from segunlaia.job import API_PROVIDER_CLASSES
        from segunlaia.providers.apify_provider import ApifyProvider
        from segunlaia.providers.base import HarvestProvider
        from segunlaia.providers.serpapi_provider import SerpApiProvider

        assert ApifyProvider.agrupar is not HarvestProvider.agrupar, \
            "el provider de Apify dejó de declarar su agrupamiento"
        api = [c for c, _, _ in API_PROVIDER_CLASSES.values()] + [SerpApiProvider]
        for cls in api:
            assert cls.agrupar is HarvestProvider.agrupar, (
                f"{cls.__name__} (api) declara agrupamiento: revisar "
                f"WATCHDOG_AGRUPADO_S, que hoy se elige por método")


class TestTemperaturaPorPlataforma:
    """`omitir` existe porque los modelos vigentes rechazan `temperature`
    con 400 (gpt-6.2-sol, chat-latest, todo Anthropic con la API 2026-10-21;
    medido el 2026-11-18). El default sigue en 0."""

    def test_default_es_cero(self):
        assert alpha_job.temperatura_de("chatgpt", env={}) == 0.0

    def test_omitir_devuelve_none(self):
        assert alpha_job.temperatura_de("claude", env={"API_TEMPERATURE": " Omitir "}) is None

    def test_la_variable_por_plataforma_gana(self):
        env = {"API_TEMPERATURE": "omitir", "API_TEMPERATURE_GEMINI": "0"}
        assert alpha_job.temperatura_de("gemini", env=env) == 0.0
        assert alpha_job.temperatura_de("chatgpt", env=env) is None

    def test_valor_invalido_aborta(self):
        with pytest.raises(ValueError):
            alpha_job.temperatura_de("chatgpt", env={"API_TEMPERATURE": "sin"})

    def test_build_alpha_providers_aplica_la_temperatura_por_plataforma(self):
        """El cableado, no solo el parser: con API_TEMPERATURE=omitir y un
        override para gemini, cada provider recibe la suya."""
        env = {"OPENAI_API_KEY": "k", "GOOGLE_AI_API_KEY": "k",
               "ANTHROPIC_API_KEY": "k", "API_TEMPERATURE": "omitir",
               "API_TEMPERATURE_GEMINI": "0.5"}
        providers = alpha_job.build_alpha_providers(
            ["chatgpt", "claude", "gemini"], ["api"], search=True, env=env)
        temps = {p.platform: p.inner.temperature for p in providers}
        assert temps == {"chatgpt": None, "claude": None, "gemini": 0.5}


class TestModelosDeLaCapturaV2:
    """Los modelos de la v2 son el valor por omisión de la
    captura Alpha; `<PLATAFORMA>_MODEL` sigue ganando."""

    ENV = {"OPENAI_API_KEY": "k", "GOOGLE_AI_API_KEY": "k",
           "ANTHROPIC_API_KEY": "k", "PERPLEXITY_API_KEY": "k"}

    def test_por_omision(self):
        providers = alpha_job.build_alpha_providers(
            ["chatgpt", "claude", "gemini", "perplexity"], ["api"],
            search=True, env=dict(self.ENV))
        assert {p.platform: p.inner.model for p in providers} == {
            "chatgpt": "gpt-6.2-sol",
            "claude": "claude-sonnet-5-5",
            "gemini": "gemini-3.8-flash",
            "perplexity": "perplexity/sonar",
        }

    def test_la_variable_de_modelo_gana(self):
        env = dict(self.ENV, OPENAI_MODEL="chat-latest")
        providers = alpha_job.build_alpha_providers(
            ["chatgpt"], ["api"], search=True, env=env)
        assert providers[0].inner.model == "chat-latest"

    def test_brazo_sin_busqueda_usa_los_mismos_modelos(self):
        providers = alpha_job.build_alpha_providers(
            ["chatgpt", "claude", "gemini"], ["api"], search=False, env=dict(self.ENV))
        assert {p.platform: p.inner.model for p in providers} == {
            "chatgpt": "gpt-6.2-sol", "claude": "claude-sonnet-5-5",
            "gemini": "gemini-3.8-flash"}


# ---------------------------------------------------------------------------
# Tope de gasto por COSTO REAL (captura v2)
# ---------------------------------------------------------------------------

#: `usage` de una respuesta de gpt-6.2-sol que cuesta exactamente US$ 1,00:
#: 100.000 tokens de entrada × US$ 2/M = 0,20 + 50.000 de salida × US$ 10/M
#: = 0,50 + 30 búsquedas × US$ 0,01 = 0,30.
_RAW_UN_DOLAR = {
    "model": "gpt-6.2-sol",
    "usage": {"input_tokens": 100_000, "output_tokens": 50_000,
              "input_tokens_details": {"cached_tokens": 0}},
    "output": [{"type": "web_search_call"}] * 30,
}


class _ChatgptDeUnDolar(_Chatgpt):
    """Cada respuesta cuesta US$ 1,00 reales; la tarifa estimada de
    chatgpt/api es mucho menor. Es la brecha que un tope por estimación no ve."""

    def harvest(self, tasks):
        import json as _json

        salida = super().harvest(tasks)
        return [HarvestOutcome(**{**o.__dict__, "raw_item": _json.dumps(_RAW_UN_DOLAR)})
                for o in salida]


def _tareas_chatgpt():
    brands, categories, reactivos = alpha_job.load_alpha_data({})
    rc = RunConfig(run_id="run-alpha-ck", platforms=["chatgpt"], methods=["api"],
                   n_runs=1, api_locale="cl")
    return alpha_job.aplicar_excepciones_de_locale(
        cfg.expand_alpha_tasks(rc, brands, categories, reactivos))


class TestTopeDeGastoPorCostoReal:
    def test_tope_por_omision_es_2500(self):
        assert alpha_job.tope_de_gasto_de({}) == 2500.0

    def test_off_explicito_desactiva(self):
        assert alpha_job.tope_de_gasto_de({"TOPE_GASTO_USD": " OFF "}) is None

    def test_monto_valido(self):
        assert alpha_job.tope_de_gasto_de({"TOPE_GASTO_USD": "18.5"}) == 18.5

    @pytest.mark.parametrize("valor", ["0", "-5", "dos mil", "sin"])
    def test_valor_invalido_aborta_antes_de_gastar(self, valor):
        with pytest.raises(SystemExit, match="TOPE_GASTO_USD"):
            alpha_job.tope_de_gasto_de({"TOPE_GASTO_USD": valor})

    def test_corta_por_costo_real_y_no_por_la_estimacion(self, monkeypatch):
        """Con la tarifa estimada, el primer trozo de ~US$ 25 «costaría» ~25
        y un tope de 50 no cortaría ahí. Con el costo real (US$ 1 por
        respuesta) el primer trozo ya pasa los US$ 50: el job se detiene tras
        ese trozo, con lo pagado persistido."""
        bq = _BigQueryFalso()
        with pytest.raises(ck.TopeDeGastoAlcanzado, match="TOPE DE GASTO"):
            _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                               env_extra={"TOPE_GASTO_USD": "50"})
        primer_trozo = alpha_job.trozos_por_costo(
            [t for t in _tareas_chatgpt() if t.web_search is not False])[0]
        assert len(bq.rows) == len(primer_trozo)
        assert len(bq.rows) > 50   # se pagó un trozo entero y quedó escrito

    def test_sin_tope_el_mismo_barrido_termina(self, monkeypatch):
        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                                  env_extra={"TOPE_GASTO_USD": "off"}) == 0
        assert len(bq.rows) == len(_tareas_chatgpt())

    def test_el_resumen_trae_el_gasto_real_y_el_estimado(self, monkeypatch, capsys):
        import json as _json

        bq = _BigQueryFalso()
        assert _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                                  env_extra={"TOPE_GASTO_USD": "off"}) == 0
        resumen = _json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        n = len(_tareas_chatgpt())
        assert resumen["gasto_usd_real"] == pytest.approx(n * 1.0, abs=0.01)
        assert resumen["gasto_usd_estimado"] == pytest.approx(
            n * ck.costo_por_llamada("chatgpt", "api"), abs=0.01)

    def test_relanzar_cuenta_lo_ya_gastado(self, monkeypatch):
        """El tope es del run_id, no de cada ejecución: un relanzamiento con
        el mismo tope, sobre un run_id que ya lo alcanzó, no despacha nada."""
        bq = _BigQueryFalso()
        with pytest.raises(ck.TopeDeGastoAlcanzado):
            _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                               env_extra={"TOPE_GASTO_USD": "50"})
        filas_antes = len(bq.rows)
        with pytest.raises(ck.TopeDeGastoAlcanzado, match="no se despacha nada"):
            _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                               env_extra={"TOPE_GASTO_USD": "50"})
        assert len(bq.rows) == filas_antes

    def test_relanzar_con_tope_mayor_retoma(self, monkeypatch):
        bq = _BigQueryFalso()
        with pytest.raises(ck.TopeDeGastoAlcanzado):
            _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                               env_extra={"TOPE_GASTO_USD": "50"})
        filas_antes = len(bq.rows)
        assert _correr_job_con_bq(monkeypatch, bq, provider_cls=_ChatgptDeUnDolar,
                                  env_extra={"TOPE_GASTO_USD": "off"}) == 0
        assert len(bq.rows) == len(_tareas_chatgpt()) > filas_antes


class TestGastoPrevioReal:
    """`gasto_previo_real` contra un cliente de BigQuery falso: una consulta
    parametrizada por run_id y la suma del costo real de cada fila."""

    def test_suma_las_filas_del_run_id(self, monkeypatch):
        import json as _json

        import segunlaia.alpha_job as aj

        llamadas = []

        class _Resultado:
            def result(self):
                return [{"platform": "chatgpt", "method": "api", "status": "ok",
                         "captured_at": "2026-11-20", "raw_item": _json.dumps(_RAW_UN_DOLAR)},
                        {"platform": "google_ai_mode", "method": "api", "status": "ok",
                         "captured_at": "2026-11-20", "raw_item": "{}"}]

        class _Cliente:
            def query(self, sql, job_config=None):
                llamadas.append((sql, job_config))
                return _Resultado()

        monkeypatch.undo()   # sin el doble autouse: se prueba la función real
        total, fuentes = aj.gasto_previo_real(_Cliente(), "p", "d", "run-x")
        assert total == pytest.approx(1.01)
        assert fuentes == {"usage": 1, "serpapi": 1}
        sql, config = llamadas[0]
        assert "`p.d.raw_responses`" in sql and "@run_id" in sql
        assert config.query_parameters[0].value == "run-x"


class TestResolucionDeCitasAlCierre:
    """Al terminar cada ejecución, las citas pendientes del RUN_ID se
    resuelven; apagable; y su fallo no cambia el resultado de la captura."""

    def test_exito_resuelve_el_run_y_las_plataformas_capturadas(
            self, monkeypatch, _resolucion_de_citas_espiada):
        assert _correr_job_con_bq(monkeypatch, _BigQueryFalso()) == 0
        (ll,) = _resolucion_de_citas_espiada
        assert ll["run_id"] == "run-alpha-ck" and ll["plataformas"] == ["chatgpt"]
        assert ll["hasta"] is not None and ll["al_lote"] is not None

    def test_tras_el_tope_de_gasto_resuelve_y_la_excepcion_sigue(
            self, monkeypatch, _resolucion_de_citas_espiada):
        with pytest.raises(ck.TopeDeGastoAlcanzado):
            _correr_job_con_bq(monkeypatch, _BigQueryFalso(),
                               provider_cls=_ChatgptDeUnDolar,
                               env_extra={"TOPE_GASTO_USD": "50"})
        assert len(_resolucion_de_citas_espiada) == 1

    def test_tras_un_checkpoint_fallido_resuelve_y_la_excepcion_sigue(
            self, monkeypatch, _resolucion_de_citas_espiada):
        bq = _BigQueryFalso()
        bq.perdidas = 1
        with pytest.raises(ck.CheckpointFailed):
            _correr_job_con_bq(monkeypatch, bq)
        assert len(_resolucion_de_citas_espiada) == 1

    def test_interruptor_off_no_resuelve(self, monkeypatch, _resolucion_de_citas_espiada):
        assert _correr_job_con_bq(monkeypatch, _BigQueryFalso(),
                                  env_extra={"RESOLVER_CITAS": "off"}) == 0
        assert _resolucion_de_citas_espiada == []

    def test_sin_escribir_no_resuelve(self, monkeypatch, _resolucion_de_citas_espiada):
        """Sin GCP_PROJECT no se persiste nada: no hay qué resolver."""
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES",
                            {"chatgpt": (_Chatgpt, "OPENAI_API_KEY", "OPENAI_MODEL")})
        monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
        alpha_job.main({"RUN_ID": "r", "PLATFORMS": "chatgpt", "METHODS": "api",
                        "N_RUNS": "1", "OPENAI_API_KEY": "k",
                        "SIN_ESCRIBIR_BQ": "on"})
        assert _resolucion_de_citas_espiada == []

    def test_si_la_resolucion_falla_la_captura_sigue_verde(
            self, monkeypatch, caplog):
        from segunlaia import redirectores

        def rompe(*a, **kw):
            raise RuntimeError("BigQuery caído")
        bq = _BigQueryFalso()
        monkeypatch.setattr(redirectores, "resolver_jornada", rompe)
        with caplog.at_level("ERROR"):
            assert _correr_job_con_bq(monkeypatch, bq) == 0
        assert "resolución de citas FALLÓ" in caplog.text
        assert len(bq.rows) == len(_tareas_chatgpt())   # lo capturado, intacto

    def test_sin_filas_nuevas_igual_retoma_los_pendientes_de_una_ejecucion_muerta(
            self, monkeypatch, _resolucion_de_citas_espiada):
        bq = _BigQueryFalso()
        _correr_job_con_bq(monkeypatch, bq)
        _resolucion_de_citas_espiada.clear()
        _correr_job_con_bq(monkeypatch, bq)          # todo salteado
        assert [c["plataformas"] for c in _resolucion_de_citas_espiada] == [["chatgpt"]]
