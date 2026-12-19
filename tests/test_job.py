"""Construcción de providers desde env vars (C6) — Tarea 4 de la POC 1.1:
verificar que PLATFORMS=chatgpt,gemini,perplexity,claude + METHODS=api arma
exactamente los 4 providers api (google_ai_mode sin api no se cuela), y que
modelo/temperature/seed viajan de env var a provider tal como documenta C6.

Ningún test de este archivo llama a una API paga: build_providers solo
INSTANCIA los providers (que abren un cliente SDK/HTTP en memoria), nunca
invoca `.harvest()`.
"""
import pytest

from segunlaia.job import (
    API_PROVIDER_CLASSES,
    _api_models_by_platform,
    _api_web_search_state,
    _declared_platform_keys,
    _effective_api_locale,
    _parse_replace_error_rows,
    _parse_web_search,
    _platform_updates_from_summary,
    _total_tasks_by_key,
    build_providers,
)
from segunlaia.models import HarvestTask

ALL_API_KEYS_ENV = {
    "OPENAI_API_KEY": "k-openai",
    "ANTHROPIC_API_KEY": "k-anthropic",
    "GOOGLE_AI_API_KEY": "k-google",
    "PERPLEXITY_API_KEY": "k-perplexity",
}


class TestApiProviderClassesRegistry:
    def test_las_4_plataformas_api_tienen_key_var_y_model_var(self):
        assert set(API_PROVIDER_CLASSES) == {"chatgpt", "claude", "gemini", "perplexity"}
        for _cls, key_var, model_var in API_PROVIDER_CLASSES.values():
            assert key_var.endswith("_API_KEY")
            assert model_var.endswith("_MODEL")


class TestBuildProvidersApi:
    def test_config_exacta_de_la_corrida_api_poc11(self):
        """PLATFORMS=chatgpt,gemini,perplexity,claude METHODS=api (D16-D18):
        arma los 4 providers api, uno por plataforma."""
        providers = build_providers(
            ["chatgpt", "gemini", "perplexity", "claude"], ["api"],
            env=dict(ALL_API_KEYS_ENV),
        )
        assert {p.platform for p in providers} == {"chatgpt", "gemini", "perplexity", "claude"}
        assert all(p.method == "api" for p in providers)
        assert len(providers) == 4

    def test_google_ai_mode_sin_provider_api_no_se_cuela(self):
        """google_ai_mode no tiene vía api (D3): pedirlo en PLATFORMS no debe
        producir un provider ni reventar — se ignora, tal como claude se
        ignora hoy en METHODS=scraped (mismo patrón ya usado con actores)."""
        providers = build_providers(
            ["chatgpt", "gemini", "perplexity", "claude", "google_ai_mode"], ["api"],
            env=dict(ALL_API_KEYS_ENV),
        )
        assert "google_ai_mode" not in {p.platform for p in providers}
        assert len(providers) == 4

    def test_falta_api_key_es_error_explicito_no_silencioso(self):
        env = dict(ALL_API_KEYS_ENV)
        del env["ANTHROPIC_API_KEY"]
        with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
            build_providers(["claude"], ["api"], env=env)

    def test_default_temperature_es_cero(self):
        providers = build_providers(["chatgpt"], ["api"], env=dict(ALL_API_KEYS_ENV))
        assert providers[0].temperature == 0.0

    def test_api_temperature_override(self):
        env = dict(ALL_API_KEYS_ENV, API_TEMPERATURE="0.7")
        providers = build_providers(["chatgpt"], ["api"], env=env)
        assert providers[0].temperature == 0.7

    def test_default_model_es_exactamente_el_de_referencia_d16(self):
        """Sin overrides de *_MODEL, cada provider debe instanciarse con el
        modelo de referencia de la primera medición — no con un modelo más
        nuevo del proyecto.

        EXCEPCIÓN gemini (D19, 2026-08-31): gemini-2.5-flash (el modelo de
        referencia) devolvió HTTP 404 real en el smoke — Google ya no lo sirve a
        cuentas nuevas. gemini-3.6-flash es una desviación FORZADA
        de D16, no una elección de arquitectura (ver api_providers.py)."""
        providers = build_providers(
            ["chatgpt", "claude", "gemini", "perplexity"], ["api"],
            env=dict(ALL_API_KEYS_ENV),
        )
        by_platform = {p.platform: p.model for p in providers}
        assert by_platform == {
            "chatgpt": "gpt-4o",
            "claude": "claude-sonnet-4-6",
            "gemini": "gemini-3.6-flash",  # D19 — no gemini-2.5-flash (404)
            # Forzado como D19: sonar-pro no existe en la Agent API, único
            # camino vigente de Perplexity desde el 2026-09-27.
            "perplexity": "perplexity/sonar",
        }

    def test_model_override_por_env_var(self):
        env = dict(ALL_API_KEYS_ENV, GEMINI_MODEL="gemini-2.5-pro")
        providers = build_providers(["gemini"], ["api"], env=env)
        assert providers[0].model == "gemini-2.5-pro"

    def test_api_seed_solo_aplica_a_gemini(self):
        env = dict(ALL_API_KEYS_ENV, API_SEED="42")
        providers = build_providers(["gemini"], ["api"], env=env)
        assert providers[0].seed == 42

    def test_api_seed_vacio_no_se_pasa(self):
        """API_SEED='' (env var seteada pero vacía) debe comportarse como no
        seteada — no como seed=0, que rompería el guard de otros providers."""
        env = dict(ALL_API_KEYS_ENV, API_SEED="")
        providers = build_providers(["chatgpt"], ["api"], env=env)
        assert providers[0].seed is None

    def test_api_seed_en_provider_sin_soporte_es_error_no_degradacion_silenciosa(self):
        env = dict(ALL_API_KEYS_ENV, API_SEED="42")
        with pytest.raises(ValueError, match="seed"):
            build_providers(["chatgpt"], ["api"], env=env)

    # -- Fase 2 (D18): API_WEB_SEARCH -------------------------------------

    def test_default_api_web_search_es_on(self):
        """Retrocompatible con la Fase 1/corrida 1: sin la env var, los
        providers buscan (search=True)."""
        providers = build_providers(["chatgpt", "claude", "gemini"], ["api"],
                                    env=dict(ALL_API_KEYS_ENV))
        assert all(p.search for p in providers)

    def test_api_web_search_off_propaga_a_los_providers(self):
        env = dict(ALL_API_KEYS_ENV, API_WEB_SEARCH="off")
        providers = build_providers(["chatgpt", "claude", "gemini"], ["api"], env=env)
        assert all(not p.search for p in providers)

    def test_api_web_search_off_permite_seed_en_chatgpt(self):
        """Corrida 2 (Fase 2): sin búsqueda, ChatGPT usa Chat Completions y
        SÍ acepta seed fija (ver api_providers.py)."""
        env = dict(ALL_API_KEYS_ENV, API_WEB_SEARCH="off", API_SEED="42")
        providers = build_providers(["chatgpt"], ["api"], env=env)
        assert providers[0].seed == 42

    def test_api_web_search_off_con_perplexity_es_error_no_degradacion_silenciosa(self):
        """Sonar no tiene modo memoria (D18): Perplexity no participa en la
        corrida 2 — incluirla con API_WEB_SEARCH=off es error de config."""
        env = dict(ALL_API_KEYS_ENV, API_WEB_SEARCH="off")
        with pytest.raises(ValueError, match="búsqueda"):
            build_providers(["perplexity"], ["api"], env=env)

    def test_api_web_search_valor_invalido_es_error(self):
        env = dict(ALL_API_KEYS_ENV, API_WEB_SEARCH="maybe")
        with pytest.raises(ValueError, match="API_WEB_SEARCH"):
            build_providers(["chatgpt"], ["api"], env=env)


class TestParseWebSearch:
    def test_default_es_on(self):
        assert _parse_web_search({}) is True

    def test_off_explicito(self):
        assert _parse_web_search({"API_WEB_SEARCH": "off"}) is False

    def test_valor_invalido_es_valueerror(self):
        with pytest.raises(ValueError, match="API_WEB_SEARCH"):
            _parse_web_search({"API_WEB_SEARCH": "sí"})


class TestParseReplaceErrorRows:
    """BQ_REPLACE_ERROR_ROWS (incidente real, 2026-09-01) — default 'off'
    preserva el comportamiento de siempre sin que nadie tenga que pedirlo."""

    def test_default_es_off(self):
        assert _parse_replace_error_rows({}) is False

    def test_on_explicito(self):
        assert _parse_replace_error_rows({"BQ_REPLACE_ERROR_ROWS": "on"}) is True

    def test_valor_invalido_es_valueerror(self):
        with pytest.raises(ValueError, match="BQ_REPLACE_ERROR_ROWS"):
            _parse_replace_error_rows({"BQ_REPLACE_ERROR_ROWS": "sí"})


class TestEffectiveApiLocale:
    def test_con_busqueda_respeta_api_locale(self):
        assert _effective_api_locale({"API_LOCALE": "cl"}, True) == "cl"

    def test_con_busqueda_default_es_cl(self):
        assert _effective_api_locale({}, True) == "cl"

    def test_sin_busqueda_fuerza_none_aunque_api_locale_diga_cl(self):
        """Corrida 2 (Fase 2): API_LOCALE se ignora si API_WEB_SEARCH=off —
        no hay nada que geolocalizar sin búsqueda (guard a nivel de corrida,
        no solo por plataforma como el degrade de gemini)."""
        assert _effective_api_locale({"API_LOCALE": "cl"}, False) == "none"


class TestApiWebSearchState:
    """C7 (Fase 2, ampliación 2026-08-31): el valor a persistir en
    segunlaia_runs es None (no aplica) cuando 'api' no está en methods —
    nunca un booleano que sugiera 'off' por default."""

    def test_none_si_api_no_esta_en_methods(self):
        assert _api_web_search_state(["scraped"], True) is None
        assert _api_web_search_state(["scraped"], False) is None

    def test_true_si_api_en_methods_y_on(self):
        assert _api_web_search_state(["api"], True) is True

    def test_false_si_api_en_methods_y_off(self):
        assert _api_web_search_state(["api"], False) is False

    def test_mixto_scraped_y_api_respeta_el_valor(self):
        assert _api_web_search_state(["scraped", "api"], False) is False


class TestApiModelsByPlatform:
    """C7 (Fase 2, ampliación 2026-08-31 a pedido del operador): modelo EFECTIVO por
    plataforma para que la corrida quede auto-descriptiva en Firestore."""

    def test_solo_incluye_providers_metodo_api(self):
        from segunlaia.providers.apify_provider import ApifyProvider

        api_providers = build_providers(["chatgpt", "gemini"], ["api"],
                                        env=dict(ALL_API_KEYS_ENV))
        scraped = ApifyProvider("chatgpt", "fake-token")
        assert _api_models_by_platform(api_providers + [scraped]) == {
            "chatgpt": "gpt-4o", "gemini": "gemini-3.6-flash",  # D19
        }

    def test_vacio_sin_providers_api(self):
        from segunlaia.providers.apify_provider import ApifyProvider

        assert _api_models_by_platform([ApifyProvider("chatgpt", "fake-token")]) == {}

    def test_refleja_override_de_modelo(self):
        env = dict(ALL_API_KEYS_ENV, GEMINI_MODEL="gemini-2.5-pro")
        providers = build_providers(["gemini"], ["api"], env=env)
        assert _api_models_by_platform(providers) == {"gemini": "gemini-2.5-pro"}


def _task(platform: str, method: str = "api") -> HarvestTask:
    return HarvestTask(
        run_id="r", method=method, platform=platform, locale="none",
        level="brand", brand_id="b", category_id=None,
        prompt_id="P3", prompt_text="x", run_index=1,
    )


class TestDeclaredPlatformKeys:
    """C7 (rediseño por plataforma, 2026-09-01): claves conocidas de
    antemano por expand_tasks, antes de que corra ningún provider."""

    def test_agrupa_por_plataforma_y_metodo_ordenado(self):
        tasks = [_task("gemini"), _task("chatgpt"), _task("chatgpt")]
        assert _declared_platform_keys(tasks) == ["chatgpt/api", "gemini/api"]

    def test_distingue_metodo(self):
        tasks = [_task("chatgpt", "api"), _task("chatgpt", "scraped")]
        assert _declared_platform_keys(tasks) == ["chatgpt/api", "chatgpt/scraped"]


class TestTotalTasksByKey:
    def test_cuenta_tareas_por_clave(self):
        tasks = [_task("chatgpt"), _task("chatgpt"), _task("gemini")]
        assert _total_tasks_by_key(tasks) == {"chatgpt/api": 2, "gemini/api": 1}


class TestPlatformUpdatesFromSummary:
    """C7 (rediseño por plataforma, 2026-09-01): traduce el by_platform del
    runner a la forma de platform_updates — cada plataforma completada queda
    con estado TERMINAL propio, sin importar que la corrida global siga
    'running'."""

    def test_plataforma_ok_queda_done(self):
        summary = {"by_platform": {
            "chatgpt/api": {"total": 384, "ok": 384, "empty": 0, "error": 0, "down": False},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/api": 384}, {"chatgpt/api": "gpt-4o"}, "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/api"]["state"] == "done"
        assert updates["chatgpt/api"]["total_tasks"] == 384
        assert updates["chatgpt/api"]["counters"] == {"ok": 384, "empty": 0, "error": 0}
        assert updates["chatgpt/api"]["model"] == "gpt-4o"
        assert updates["chatgpt/api"]["finished_at"]

    def test_plataforma_agotada_queda_failed(self):
        summary = {"by_platform": {
            "chatgpt/api": {"total": 384, "ok": 0, "empty": 0, "error": 384, "down": True},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/api": 384}, {}, "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/api"]["state"] == "failed"

    def test_plataforma_no_completada_no_aparece(self):
        """Si el batch de una plataforma no ha terminado en esta ejecución,
        no debe inventarse una entrada — build_state_doc conserva lo que
        había antes en platform_status para esa clave."""
        updates = _platform_updates_from_summary(
            {"by_platform": {}}, {"chatgpt/api": 384}, {}, "2026-09-01T09:00:00+00:00")
        assert updates == {}

    def test_sin_modelo_para_plataforma_scraped(self):
        summary = {"by_platform": {
            "chatgpt/scraped": {"total": 10, "ok": 10, "empty": 0, "error": 0, "down": False},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/scraped": 10}, {}, "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/scraped"]["model"] is None

    # -- hallazgo alias-vs-snapshot (2026-09-01) ----------------------------

    def test_prioriza_el_modelo_reportado_sobre_el_configurado(self):
        """C6 define api_models como 'el modelo EFECTIVO... el que corrió de
        verdad'. Con un alias (ej. 'gpt-4o'), lo configurado y lo que
        respondió el proveedor pueden diferir sin que nada lo note — mismo
        riesgo que voló gemini-2.5-flash en D19. platform_detail es la
        verdad del dato (poblado con lo que el proveedor reportó, ver
        runner.py); model_by_key es solo el fallback."""
        summary = {"by_platform": {
            "chatgpt/api": {"total": 384, "ok": 384, "empty": 0, "error": 0,
                             "down": False, "platform_detail": "gpt-4o-2024-08-06"},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/api": 384}, {"chatgpt/api": "gpt-4o"},
            "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/api"]["model"] == "gpt-4o-2024-08-06"  # NO 'gpt-4o'

    def test_cae_al_configurado_si_el_proveedor_no_informo_nada(self):
        """Batch entero en error: platform_detail queda '' (nunca llegó a
        responder) — cae al modelo configurado, no se deja sin dato."""
        summary = {"by_platform": {
            "chatgpt/api": {"total": 384, "ok": 0, "empty": 0, "error": 384,
                             "down": True, "platform_detail": ""},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/api": 384}, {"chatgpt/api": "gpt-4o"},
            "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/api"]["model"] == "gpt-4o"

    def test_scraped_ignora_platform_detail_no_contamina_api_models(self):
        """Un scraped nunca debe poblar 'model' aunque venga platform_detail
        (ej. 'apify/actor@build') — api_models es semánticamente solo del
        método 'api' (C6/C7); scraped no tiene 'modelo configurado' que
        ofrecer como fallback tampoco."""
        summary = {"by_platform": {
            "chatgpt/scraped": {"total": 10, "ok": 10, "empty": 0, "error": 0,
                                 "down": False,
                                 "platform_detail": "apify/chatgpt-search-scraper@0.0.41"},
        }}
        updates = _platform_updates_from_summary(
            summary, {"chatgpt/scraped": 10}, {}, "2026-09-01T09:00:00+00:00")
        assert updates["chatgpt/scraped"]["model"] is None


# ---------------------------------------------------------------------------
# main() end-to-end (integración liviana): cierra el hueco de mutación real
# encontrado en BQ_REPLACE_ERROR_ROWS — _parse_replace_error_rows() solo
# prueba el parseo, no que main() de verdad lo pase a write_rows_idempotent.
# Un mutante que hardcodee replace_error_rows=False en main() sobrevivía a
# toda la suite antes de este test.
# ---------------------------------------------------------------------------

class _FakeFsSnapshot:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return self._data


class _FakeFsDoc:
    def __init__(self, store, doc_id):
        self._store = store
        self._id = doc_id

    def get(self):
        return _FakeFsSnapshot(self._store.get(self._id))

    def set(self, doc):
        self._store[self._id] = doc


class _FakeFsCollection:
    def __init__(self, store):
        self._store = store

    def document(self, doc_id):
        return _FakeFsDoc(self._store, doc_id)


class _FakeFsClient:
    def __init__(self):
        self._collections: dict = {}

    def collection(self, name):
        return _FakeFsCollection(self._collections.setdefault(name, {}))


class _FakeBqClientForMain:
    """Superficie mínima de write_rows_idempotent — solo registra el SQL
    producido para poder inspeccionar si trae la cláusula de reemplazo.

    También responde al chequeo de schema (ensure_schema, incidente real
    2026-09-01... 2026-09-12) simulando una tabla SIN drift — todas las
    columnas de RAW_RESPONSES_SCHEMA ya "existen" — para que estos tests
    (sobre replace_error_rows, no sobre schema) no se vean afectados por
    el chequeo nuevo que main() corre antes de todo lo demás."""

    def __init__(self):
        self.queries: list[str] = []

    def load_table_from_json(self, rows, table, job_config=None):
        class _Job:
            def result(self_inner):
                return self_inner
        return _Job()

    def query(self, sql, job_config=None):
        self.queries.append(sql)

        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            from segunlaia.bq import RAW_RESPONSES_SCHEMA

            class _SelectResult:
                def result(self_inner):
                    return [{"column_name": f["name"]} for f in RAW_RESPONSES_SCHEMA]
            return _SelectResult()

        class _Job:
            num_dml_affected_rows = 1

            def result(self_inner):
                return self_inner
        return _Job()

    def delete_table(self, table, not_found_ok=False):
        pass


def _write_min_dataset(tmp_path):
    brands = tmp_path / "brands.yaml"
    brands.write_text(
        "brands:\n  - brand_id: b1\n    name: Marca Uno\n    aliases: []\n"
        "    industry: test\n    segment: b2c\n")
    categories = tmp_path / "categories.yaml"
    categories.write_text("categories: []\n")
    prompts = tmp_path / "prompts.yaml"
    prompts.write_text(
        "prompts:\n  - prompt_id: P3\n    level: brand\n"
        "    template: \"Cuéntame sobre {marca}.\"\n")
    return brands, categories, prompts


class TestMainReplaceErrorRowsWiring:
    def test_bq_replace_error_rows_on_llega_al_sql_del_merge(self, tmp_path, monkeypatch):
        from segunlaia import job as job_module
        from segunlaia.models import HarvestOutcome

        brands, categories, prompts = _write_min_dataset(tmp_path)

        class _OneOkProvider:
            platform = "chatgpt"
            method = "scraped"

            def harvest(self, tasks):
                return [HarvestOutcome(answer_text="hola", status="ok",
                                       platform_detail="fake@1") for _ in tasks]

        fake_bq = _FakeBqClientForMain()
        monkeypatch.setattr(job_module, "build_providers", lambda *a, **k: [_OneOkProvider()])
        monkeypatch.setattr(job_module, "_fs_client", lambda project: _FakeFsClient())
        monkeypatch.setattr(job_module, "_bq_client", lambda project: fake_bq)
        monkeypatch.setenv("RUN_ID", "run-test-replace")
        monkeypatch.setenv("PLATFORMS", "chatgpt")
        monkeypatch.setenv("METHODS", "scraped")
        monkeypatch.setenv("N_RUNS", "1")
        monkeypatch.setenv("LEVELS", "brand")
        monkeypatch.setenv("BRANDS_PATH", str(brands))
        monkeypatch.setenv("CATEGORIES_PATH", str(categories))
        monkeypatch.setenv("PROMPTS_PATH", str(prompts))
        monkeypatch.setenv("GCP_PROJECT", "test-project")
        monkeypatch.setenv("BQ_REPLACE_ERROR_ROWS", "on")

        exit_code = job_module.main()

        assert exit_code == 0
        assert fake_bq.queries, "write_rows_idempotent no llegó a correr el MERGE"
        assert any("AND T.status = 'error'" in q for q in fake_bq.queries), (
            "BQ_REPLACE_ERROR_ROWS=on no llegó al SQL del MERGE — "
            "el wiring de main() está roto (esto es justo el mutante que "
            "sobrevivió antes de este test)")

    def test_bq_replace_error_rows_off_no_llega_al_sql_del_merge(self, tmp_path, monkeypatch):
        from segunlaia import job as job_module
        from segunlaia.models import HarvestOutcome

        brands, categories, prompts = _write_min_dataset(tmp_path)

        class _OneOkProvider:
            platform = "chatgpt"
            method = "scraped"

            def harvest(self, tasks):
                return [HarvestOutcome(answer_text="hola", status="ok",
                                       platform_detail="fake@1") for _ in tasks]

        fake_bq = _FakeBqClientForMain()
        monkeypatch.setattr(job_module, "build_providers", lambda *a, **k: [_OneOkProvider()])
        monkeypatch.setattr(job_module, "_fs_client", lambda project: _FakeFsClient())
        monkeypatch.setattr(job_module, "_bq_client", lambda project: fake_bq)
        monkeypatch.setenv("RUN_ID", "run-test-no-replace")
        monkeypatch.setenv("PLATFORMS", "chatgpt")
        monkeypatch.setenv("METHODS", "scraped")
        monkeypatch.setenv("N_RUNS", "1")
        monkeypatch.setenv("LEVELS", "brand")
        monkeypatch.setenv("BRANDS_PATH", str(brands))
        monkeypatch.setenv("CATEGORIES_PATH", str(categories))
        monkeypatch.setenv("PROMPTS_PATH", str(prompts))
        monkeypatch.setenv("GCP_PROJECT", "test-project")
        # BQ_REPLACE_ERROR_ROWS sin setear: default 'off'.

        job_module.main()

        assert fake_bq.queries
        assert not any("AND T.status = 'error'" in q for q in fake_bq.queries)


class _FakeBqClientWithDrift(_FakeBqClientForMain):
    """Como _FakeBqClientForMain pero simula que a la tabla real le falta
    una columna (`arm`, C8) — para probar que ensure_schema corta main()
    ANTES de llamar a ningún provider."""

    def query(self, sql, job_config=None):
        if "INFORMATION_SCHEMA.COLUMNS" in sql:
            from segunlaia.bq import RAW_RESPONSES_SCHEMA

            class _SelectResult:
                def result(self_inner):
                    return [{"column_name": f["name"]} for f in RAW_RESPONSES_SCHEMA
                            if f["name"] != "arm"]
            self.queries.append(sql)
            return _SelectResult()
        return super().query(sql, job_config=job_config)


class TestMainSchemaCheck:
    """Incidente real (2026-09-12): main() debe abortar ANTES de gastar
    ninguna llamada a un proveedor si la tabla real de BigQuery no tiene
    todas las columnas que el código declara."""

    def test_con_drift_aborta_antes_de_llamar_a_ningun_provider(self, tmp_path, monkeypatch):
        from segunlaia import job as job_module
        from segunlaia.bq import SchemaDriftError

        brands, categories, prompts = _write_min_dataset(tmp_path)

        class _ProviderQueNuncaDeberiaLlamarse:
            platform = "chatgpt"
            method = "scraped"

            def harvest(self, tasks):
                raise AssertionError(
                    "el provider fue invocado pese al schema drift — "
                    "ensure_schema debería haber cortado main() antes"
                )

        fake_bq = _FakeBqClientWithDrift()
        monkeypatch.setattr(job_module, "build_providers",
                            lambda *a, **k: [_ProviderQueNuncaDeberiaLlamarse()])
        monkeypatch.setattr(job_module, "_fs_client", lambda project: _FakeFsClient())
        monkeypatch.setattr(job_module, "_bq_client", lambda project: fake_bq)
        monkeypatch.setenv("RUN_ID", "run-test-drift")
        monkeypatch.setenv("PLATFORMS", "chatgpt")
        monkeypatch.setenv("METHODS", "scraped")
        monkeypatch.setenv("N_RUNS", "1")
        monkeypatch.setenv("LEVELS", "brand")
        monkeypatch.setenv("BRANDS_PATH", str(brands))
        monkeypatch.setenv("CATEGORIES_PATH", str(categories))
        monkeypatch.setenv("PROMPTS_PATH", str(prompts))
        monkeypatch.setenv("GCP_PROJECT", "test-project")

        with pytest.raises(SchemaDriftError, match="arm"):
            job_module.main()
        # Ningún MERGE ni ningún insert llegó a correr:
        assert not any("MERGE" in q for q in fake_bq.queries)
