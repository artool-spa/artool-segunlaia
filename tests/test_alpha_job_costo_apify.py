"""El costo de los runs de Apify que fallan llega al gasto informado y al tope
de la captura, y sigue contando cuando el job se reanuda.

Camino completo de `alpha_job.main`: `ApifyProvider` real con el cliente de
Apify reemplazado en su borde (runs FAILED o SUCCEEDED, sin red) y el
BigQuery falso de `tests/test_alpha_job.py`, que replica el MERGE
(insert-if-absent, y reemplazo de filas 'error' con BQ_REPLACE_ERROR_ROWS).
Superficie: copilot/scraped con NIVEL=rubro (236 tareas).
"""
import json
from types import SimpleNamespace

import pytest

import segunlaia.alpha_checkpoint as ck
from segunlaia import alpha_job
from segunlaia.costo_real import costo_real_de_filas
from segunlaia.providers.apify_provider import ApifyProvider
from tests.test_alpha_job import _BigQueryFalso, _correr_job_con_bq

LOFO = "lofomachines/microsoft-copilot-responses-scraper"
ITEM = "apify-default-dataset-item"
PRECIO_ITEM = 0.0055
COSTO_RUN_FALLIDO = 0.10
N_TAREAS = 236


class _ClienteApify:
    """Cliente de Apify sin estado compartido entre llamadas (el provider
    corre lotes en paralelo): cada run guarda sus ítems por dataset."""

    def __init__(self, falla: bool):
        self.falla = falla
        self.runs = 0
        self._datasets: dict[str, list] = {}

    def actor(self, actor_id):
        outer = self

        class _Actor:
            def call(self, **kwargs):
                outer.runs += 1
                n = outer.runs
                queries = kwargs["run_input"]["queries"]
                ds = f"ds-{n}-{id(kwargs)}"
                precios = SimpleNamespace(pricing_per_event=SimpleNamespace(
                    actor_charge_events={ITEM: SimpleNamespace(event_price_usd=PRECIO_ITEM)}))
                if outer.falla:
                    outer._datasets[ds] = []
                    return SimpleNamespace(
                        status="FAILED", id=f"run-{n}", build_number="1.2.7",
                        default_dataset_id=ds, usage_total_usd=COSTO_RUN_FALLIDO,
                        charged_event_counts={}, pricing_info=precios)
                outer._datasets[ds] = [{"query": q, "text": f"respuesta a {q}", "sources": []}
                                       for q in queries]
                return SimpleNamespace(
                    status="SUCCEEDED", id=f"run-{n}", build_number="1.2.7",
                    default_dataset_id=ds, usage_total_usd=PRECIO_ITEM * len(queries),
                    charged_event_counts={ITEM: len(queries)}, pricing_info=precios)

        return _Actor()

    def dataset(self, dataset_id):
        items = self._datasets[dataset_id]
        return SimpleNamespace(iterate_items=lambda: iter(items))


def _con_apify(monkeypatch, cliente):
    def fabrica(platform, token, **kw):
        provider = ApifyProvider(platform, token, sleep=lambda s: None, **kw)
        provider._client = cliente
        return provider

    monkeypatch.setattr(alpha_job, "ApifyProvider", fabrica)


ENV = {"PLATFORMS": "copilot", "METHODS": "scraped", "APIFY_TOKEN": "t",
       "APIFY_ACTOR_COPILOT": LOFO, "NIVEL": "rubro", "WATCHDOG_TIMEOUT_S": "0",
       "RESOLVER_CITAS": "off"}


def _resumen(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_el_gasto_informado_incluye_los_runs_fallidos(monkeypatch, capsys):
    cliente = _ClienteApify(falla=True)
    _con_apify(monkeypatch, cliente)
    bq = _BigQueryFalso()
    _correr_job_con_bq(monkeypatch, bq, env_extra={**ENV, "TOPE_GASTO_USD": "off"})
    assert len(bq.rows) == N_TAREAS
    assert {r["status"] for r in bq.rows} == {"error"}
    pagado = cliente.runs * COSTO_RUN_FALLIDO
    assert pagado > 0
    assert _resumen(capsys)["gasto_usd_real"] == pytest.approx(pagado, abs=0.01)
    # Y queda persistido: lo que un relanzamiento leería de BigQuery.
    assert costo_real_de_filas(bq.rows)[0] == pytest.approx(pagado, abs=0.01)


def test_el_tope_corta_por_el_costo_de_runs_fallidos(monkeypatch):
    """Todo falla y la tarifa estimada de la superficie entera es US$ 0,71:
    un tope de US$ 1 solo puede cortar si cuenta lo que cobraron los runs."""
    cliente = _ClienteApify(falla=True)
    _con_apify(monkeypatch, cliente)
    bq = _BigQueryFalso()
    with pytest.raises(ck.TopeDeGastoAlcanzado, match="TOPE DE GASTO"):
        _correr_job_con_bq(monkeypatch, bq, env_extra={
            **ENV, "TOPE_GASTO_USD": "1", "TROZO_OBJETIVO_USD": "0.05"})
    assert 0 < len(bq.rows) < N_TAREAS


def test_reanudar_reemplazando_errores_conserva_lo_pagado_por_los_fallidos(
        monkeypatch, capsys):
    """1.ª ejecución: todos los runs fallan. 2.ª, con BQ_REPLACE_ERROR_ROWS=on:
    los mismos lotes salen bien y sus filas reemplazan a las de error. Lo
    pagado en la 1.ª no desaparece de BigQuery con el reemplazo, y la 2.ª
    no lo cuenta dos veces."""
    bq = _BigQueryFalso()
    fallido = _ClienteApify(falla=True)
    _con_apify(monkeypatch, fallido)
    _correr_job_con_bq(monkeypatch, bq, env_extra={**ENV, "TOPE_GASTO_USD": "off"})
    pagado_1 = fallido.runs * COSTO_RUN_FALLIDO
    capsys.readouterr()

    bueno = _ClienteApify(falla=False)
    _con_apify(monkeypatch, bueno)
    assert _correr_job_con_bq(monkeypatch, bq, env_extra={
        **ENV, "TOPE_GASTO_USD": "off", "BQ_REPLACE_ERROR_ROWS": "on"}) == 0
    assert {r["status"] for r in bq.rows} == {"ok"}
    pagado_2 = N_TAREAS * PRECIO_ITEM
    assert _resumen(capsys)["gasto_usd_real"] == pytest.approx(pagado_1 + pagado_2, abs=0.01)
    assert costo_real_de_filas(bq.rows)[0] == pytest.approx(pagado_1 + pagado_2, abs=0.01)


class TestCostoPrevioDeErrores:
    def test_consulta_solo_las_filas_error_del_run_id_y_omite_las_sin_costo(self):
        llamadas = []
        filas = [
            {"response_id": "a", "platform": "copilot", "method": "scraped", "status": "error",
             "captured_at": "2026-12-14", "raw_item": json.dumps({"_costo_apify_usd": 0.3})},
            {"response_id": "b", "platform": "copilot", "method": "scraped", "status": "error",
             "captured_at": "2026-12-14", "raw_item": None},
        ]

        class _Cliente:
            def query(self, sql, job_config=None):
                llamadas.append((sql, job_config))
                return SimpleNamespace(result=lambda: filas)

        assert alpha_job.costo_previo_de_errores(_Cliente(), "p", "d", "run-x") == {"a": 0.3}
        sql, config = llamadas[0]
        assert "`p.d.raw_responses`" in sql and "status = 'error'" in sql
        assert config.query_parameters[0].value == "run-x"


class TestArrastrarCostoPrevio:
    def test_anota_el_previo_y_lo_consume(self):
        filas = [{"response_id": "a", "raw_item": json.dumps({"text": "t"})},
                 {"response_id": "b", "raw_item": None},
                 {"response_id": "c", "raw_item": None}]
        previos = {"a": 0.3, "b": 0.2}
        assert alpha_job.arrastrar_costo_previo(filas, previos) == pytest.approx(0.5)
        assert json.loads(filas[0]["raw_item"]) == {
            "text": "t", "_costo_intentos_previos_usd": 0.3}
        assert json.loads(filas[1]["raw_item"]) == {"_costo_intentos_previos_usd": 0.2}
        assert filas[2]["raw_item"] is None
        assert previos == {}
        # Una segunda vez no arrastra nada: ya se consumió.
        assert alpha_job.arrastrar_costo_previo(filas[:1], previos) == 0.0

    def test_raw_item_que_no_es_objeto_no_se_toca(self):
        filas = [{"response_id": "a", "raw_item": "[1, 2]"}]
        assert alpha_job.arrastrar_costo_previo(filas, {"a": 0.3}) == 0.0
        assert filas[0]["raw_item"] == "[1, 2]"
