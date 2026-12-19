"""Runner: reintentos con backoff, ninguna tarea descartada en silencio,
una plataforma caída no tumba la corrida."""
from segunlaia.models import HarvestOutcome, HarvestTask
from segunlaia.providers.base import HarvestProvider, ProviderError
from segunlaia.runner import MAX_ATTEMPTS, harvest_with_retries, run_harvest


def _task(platform: str, method: str = "scraped", run_index: int = 1) -> HarvestTask:
    return HarvestTask(
        run_id="r", method=method, platform=platform,
        locale="none" if method == "scraped" else "cl",
        level="brand", brand_id="b", category_id=None,
        prompt_id="P3", prompt_text=f"prompt {platform} {run_index}",
        run_index=run_index,
    )


class FakeProvider(HarvestProvider):
    """Falla `fail_times` veces y luego responde ok."""

    method = "scraped"

    def __init__(self, platform: str, fail_times: int = 0):
        self.platform = platform
        self.fail_times = fail_times
        self.calls = 0

    def harvest(self, tasks):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise ProviderError(f"fallo simulado #{self.calls}")
        return [HarvestOutcome(answer_text=f"respuesta {t.prompt_text}",
                               platform_detail="fake@1") for t in tasks]


class TestHarvestWithRetries:
    def test_reintenta_con_backoff_y_termina_ok(self):
        provider = FakeProvider("chatgpt", fail_times=2)
        sleeps = []
        outcomes = harvest_with_retries(
            provider, [_task("chatgpt")], sleep=sleeps.append)
        assert provider.calls == 3
        assert sleeps == [5.0, 10.0]  # backoff exponencial
        assert outcomes[0].status == "ok"

    def test_agotados_los_intentos_registra_error_por_tarea(self):
        provider = FakeProvider("chatgpt", fail_times=99)
        tasks = [_task("chatgpt", run_index=i) for i in (1, 2, 3)]
        outcomes = harvest_with_retries(provider, tasks, sleep=lambda s: None)
        assert provider.calls == MAX_ATTEMPTS
        assert len(outcomes) == len(tasks)  # nunca menos outcomes que tareas
        assert all(o.status == "error" for o in outcomes)
        assert all("fallo simulado" in o.error_message for o in outcomes)

    def test_conteo_de_outcomes_incorrecto_es_error_no_silencio(self):
        class ShortProvider(FakeProvider):
            def harvest(self, tasks):
                return []  # bug simulado: pierde tareas

        outcomes = harvest_with_retries(
            ShortProvider("chatgpt"), [_task("chatgpt")], sleep=lambda s: None)
        assert outcomes[0].status == "error"
        assert "outcomes" in outcomes[0].error_message


class TestRunHarvest:
    def test_plataforma_caida_no_tumba_la_corrida(self):
        ok = FakeProvider("chatgpt")
        down = FakeProvider("gemini", fail_times=99)
        tasks = [_task("chatgpt"), _task("gemini")]
        rows, summary = run_harvest([ok, down], tasks, sleep=lambda s: None)
        assert len(rows) == 2  # TODAS las tareas registradas
        by_platform = {r["platform"]: r for r in rows}
        assert by_platform["chatgpt"]["status"] == "ok"
        assert by_platform["gemini"]["status"] == "error"
        assert summary["platforms_down"] == ["gemini/scraped"]
        assert summary["ok"] == 1 and summary["error"] == 1

    def test_tarea_sin_provider_queda_registrada_con_error(self):
        tasks = [_task("chatgpt"), _task("perplexity")]
        rows, summary = run_harvest([FakeProvider("chatgpt")], tasks,
                                    sleep=lambda s: None)
        assert len(rows) == 2
        errored = [r for r in rows if r["status"] == "error"]
        assert len(errored) == 1
        assert "sin provider" in errored[0]["error_message"]

    def test_filas_cumplen_c1(self):
        rows, _ = run_harvest([FakeProvider("chatgpt")], [_task("chatgpt")],
                              sleep=lambda s: None)
        row = rows[0]
        assert row["response_id"] and row["captured_at"]
        assert row["locale"] == "none"
        assert row["platform_detail"] == "fake@1"


class TestRunHarvestIncremental:
    def test_un_lote_por_provider_y_progreso_acumulado(self):
        """Persistencia incremental: cada provider entrega su lote apenas
        termina — un job muerto a mitad de corrida no pierde lo anterior."""
        from segunlaia.runner import run_harvest_incremental

        providers = [FakeProvider("chatgpt"), FakeProvider("gemini")]
        tasks = [_task("chatgpt"), _task("gemini"), _task("perplexity")]
        lotes, progresos = [], []
        summary = run_harvest_incremental(
            providers, tasks, lotes.append,
            on_progress=progresos.append, sleep=lambda s: None)
        # 2 lotes de providers + 1 lote de tareas sin provider
        assert [len(l) for l in lotes] == [1, 1, 1]
        assert sum(len(l) for l in lotes) == summary["total"] == 3
        assert summary["ok"] == 2 and summary["error"] == 1
        # el progreso se reporta tras cada lote y es acumulativo
        assert len(progresos) == 3
        assert progresos[-1]["ok"] == 2 and progresos[-1]["error"] == 1
        assert progresos[0]["ok"] + progresos[0]["error"] <= 1

    def test_lote_de_plataforma_caida_tambien_se_entrega(self):
        from segunlaia.runner import run_harvest_incremental

        down = FakeProvider("gemini", fail_times=99)
        lotes = []
        summary = run_harvest_incremental(
            [down], [_task("gemini")], lotes.append, sleep=lambda s: None)
        assert len(lotes) == 1 and lotes[0][0]["status"] == "error"
        assert summary["platforms_down"] == ["gemini/scraped"]

    def test_by_platform_incluye_el_platform_detail_reportado(self):
        """C7 (hallazgo alias-vs-snapshot, 2026-09-01): by_platform lleva el
        modelo/versión que el proveedor reportó de verdad (platform_detail
        del outcome), no uno que job.py tenga que adivinar — es la base del
        fix de api_models en run_state.py/job.py."""
        from segunlaia.runner import run_harvest_incremental

        ok = FakeProvider("chatgpt")  # outcomes con platform_detail='fake@1'
        summary = run_harvest_incremental(
            [ok], [_task("chatgpt")], lambda rows: None, sleep=lambda s: None)
        assert summary["by_platform"]["chatgpt/scraped"]["platform_detail"] == "fake@1"

    def test_by_platform_platform_detail_vacio_si_el_batch_fallo_entero(self):
        """Un batch 100% error nunca reportó un modelo real — job.py debe
        caer al configurado, no inventar uno acá."""
        from segunlaia.runner import run_harvest_incremental

        down = FakeProvider("gemini", fail_times=99)
        summary = run_harvest_incremental(
            [down], [_task("gemini")], lambda rows: None, sleep=lambda s: None)
        assert summary["by_platform"]["gemini/scraped"]["platform_detail"] == ""

    def test_by_platform_tarea_sin_provider_tiene_platform_detail_vacio(self):
        from segunlaia.runner import run_harvest_incremental

        summary = run_harvest_incremental(
            [], [_task("perplexity")], lambda rows: None, sleep=lambda s: None)
        assert summary["by_platform"]["perplexity/scraped"]["platform_detail"] == ""
