"""Copilot (lofomachines): reintento de vacíos y costo real del run de Apify.

Evidencia: _archivo/segunlaia/prueba-copilot-lofomachines-2026-11-19/ (3 de 14
items `unavailable` sin texto y cobrados; 4 `partial` con texto; `usage_total_usd`
0,022 leído al terminar vs 0,033 asentado, con 6 ítems cobrados).

Stub en el borde del cliente de Apify. El run imita la forma de apify-client
3.x (`usage_total_usd`, `charged_event_counts`,
`pricing_info.pricing_per_event.actor_charge_events`), campos verificados
contra `apify_client._models.Run` 3.1.3.
"""
import json
from types import SimpleNamespace

import pytest

from segunlaia.providers.apify_provider import ApifyProvider, costo_run_usd
from tests.test_apify_parse import _FakeApifyClient, _FakeRun, _task

LOFO = "lofomachines/microsoft-copilot-responses-scraper"
PRECIO_ITEM, PRECIO_ARRANQUE = 0.0055, 0.00005
ITEM = "apify-default-dataset-item"


def _run_pagado(run_id, usage, conteos):
    run = _FakeRun()
    run.id = run_id
    run.usage_total_usd = usage
    run.charged_event_counts = conteos
    run.pricing_info = SimpleNamespace(pricing_per_event=SimpleNamespace(actor_charge_events={
        ITEM: SimpleNamespace(event_price_usd=PRECIO_ITEM),
        "apify-actor-start": SimpleNamespace(event_price_usd=PRECIO_ARRANQUE)}))
    return run


def _item_ok(q):
    return {"query": q, "status": "success", "responseComplete": True,
            "text": f"respuesta a {q}", "sources": []}


def _item_unavailable(q):
    # Forma real del item vacío (respuestas_crudas.jsonl de la prueba).
    return {"query": q, "status": "unavailable", "text": "", "sources": [],
            "responseComplete": False,
            "error": {"code": "RESPONSE_UNAVAILABLE",
                      "message": "A complete public response was not available. "
                                 "Try this question again later."}}


class _ClienteGuionado:
    """La k-ésima corrida devuelve el (run, items) k-ésimo; `eventos` anota el
    orden de corridas y esperas."""

    def __init__(self, guion, eventos):
        self._guion, self._eventos, self.queries = list(guion), eventos, []

    def actor(self, actor_id):
        outer = self

        class _Actor:
            def call(self, **kwargs):
                outer._eventos.append("run")
                outer.queries.append(list(kwargs["run_input"]["queries"]))
                outer._actual = outer._guion.pop(0)
                return outer._actual[0]

        return _Actor()

    def dataset(self, dataset_id):
        outer = self

        class _Dataset:
            def iterate_items(self):
                return iter(outer._actual[1])

        return _Dataset()


def _copilot(guion, **kw):
    eventos = []
    provider = ApifyProvider("copilot", "token-falso", actor=LOFO,
                             sleep=lambda s: eventos.append(("sleep", s)), **kw)
    provider._client = _ClienteGuionado(guion, eventos)
    return provider, eventos


def _vacio_pagado(i):
    return (_run_pagado(f"r{i}", 0.0055, {ITEM: 1}), [_item_unavailable("a")])


class TestReintentaVacios:
    def test_unavailable_se_reintenta_en_un_run_posterior_tras_esperar(self):
        provider, eventos = _copilot([
            (_run_pagado("r1", 0.011, {ITEM: 2}), [_item_ok("a"), _item_unavailable("b")]),
            (_run_pagado("r2", 0.0055, {ITEM: 1}), [_item_ok("b")]),
        ])
        out = provider.harvest([_task("a", platform="copilot"), _task("b", platform="copilot")])
        assert [o.status for o in out] == ["ok", "ok"]
        assert out[1].answer_text == "respuesta a b"
        assert out[1].provider_run_id == "r2"
        # Dos runs y, ENTRE ellos, una espera: no es un reintento inmediato.
        assert eventos == ["run", ("sleep", 60.0), "run"]
        # El segundo run lleva solo la pregunta vacía.
        assert provider._client.queries == [["a", "b"], ["b"]]

    def test_sigue_vacio_tras_los_intentos_queda_empty(self):
        provider, _ = _copilot([_vacio_pagado(1), _vacio_pagado(2)])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "empty"
        assert len(provider._client.queries) == 2  # por omisión: 2 intentos en total

    def test_max_intentos_es_configurable(self):
        provider, _ = _copilot([_vacio_pagado(i) for i in range(5)], max_intentos_vacios=4)
        provider.harvest([_task("a", platform="copilot")])
        assert len(provider._client.queries) == 4
        provider, _ = _copilot([_vacio_pagado(i) for i in range(5)], max_intentos_vacios=1)
        provider.harvest([_task("a", platform="copilot")])
        assert len(provider._client.queries) == 1  # 1 = sin reintento

    def test_max_intentos_por_variable_de_entorno_y_validacion(self, monkeypatch):
        monkeypatch.setenv("APIFY_MAX_INTENTOS_VACIOS", "3")
        provider, _ = _copilot([])
        assert provider._max_intentos_vacios == 3
        monkeypatch.setenv("APIFY_MAX_INTENTOS_VACIOS", "cero")
        with pytest.raises(ValueError, match="APIFY_MAX_INTENTOS_VACIOS"):
            _copilot([])
        with pytest.raises(ValueError, match=">= 1"):
            _copilot([], max_intentos_vacios=0)

    def test_partial_con_texto_se_acepta_como_ok_y_no_se_reintenta(self):
        parcial = {**_item_ok("a"), "status": "partial", "responseComplete": False}
        provider, _ = _copilot([(_run_pagado("r1", 0.0055, {ITEM: 1}), [parcial])])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "ok"
        assert len(provider._client.queries) == 1
        # El esquema C1 no tiene columna para "parcial": solo queda en raw_item.
        assert json.loads(out[0].raw_item)["responseComplete"] is False

    def test_un_reintento_fallido_no_reemplaza_al_vacio_ni_pierde_su_costo(self):
        provider, _ = _copilot([_vacio_pagado(1), (_run_pagado("r2", 0.0, {}), [])])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "empty"
        raw = json.loads(out[0].raw_item)
        assert raw["status"] == "unavailable"
        # 1.er run: ítem + arranque; el reintento sin ítems igual pagó su arranque.
        assert raw["_costo_apify_usd"] == pytest.approx(PRECIO_ITEM + 2 * PRECIO_ARRANQUE, abs=1e-6)

    def test_otras_plataformas_no_reintentan_vacios(self):
        esperas = []
        provider = ApifyProvider("chatgpt", "token-falso", sleep=esperas.append)
        provider._client = _FakeApifyClient(_FakeRun(), [{"query": "a", "text": "", "sources": []}])
        out = provider.harvest([_task("a")])
        assert out[0].status == "empty"
        assert esperas == []


class TestCostoRealDelRun:
    def test_cada_intento_suma_al_costo_de_la_fila(self):
        provider, _ = _copilot([
            (_run_pagado("r1", 0.0, {ITEM: 1}), [_item_unavailable("a")]),
            (_run_pagado("r2", 0.0, {ITEM: 1}), [_item_ok("a")]),
        ])
        out = provider.harvest([_task("a", platform="copilot")])
        costo = json.loads(out[0].raw_item)["_costo_apify_usd"]
        assert costo == pytest.approx(2 * (PRECIO_ITEM + PRECIO_ARRANQUE), abs=1e-6), (
            "la fila debe llevar el costo del intento vacío (cobrado) MÁS el del reintento")

    def test_usage_total_leido_al_terminar_no_subestima(self):
        """Caso medido: usage_total_usd=0,022 (4 ítems asentados) cuando el run
        devolvió 6 ítems cobrados → 0,03305 asentado."""
        run = _run_pagado("r", 0.022, {"apify-actor-start": 1, ITEM: 4})
        assert costo_run_usd(run, n_items=6) == pytest.approx(0.03305)

    def test_eventos_por_precio_cuando_usage_viene_en_cero(self):
        run = _run_pagado("r", 0.0, {"apify-actor-start": 1, ITEM: 6})
        assert costo_run_usd(run, n_items=6) == pytest.approx(0.03305)

    def test_eventos_cobrados_mandan_aunque_el_dataset_traiga_menos_items(self):
        run = _run_pagado("r", 0.0, {"apify-actor-start": 1, ITEM: 6})
        assert costo_run_usd(run, n_items=4) == pytest.approx(0.03305)

    def test_piso_por_items_cuando_los_contadores_aun_no_se_asientan(self):
        run = _run_pagado("r", 0.022, {})
        assert costo_run_usd(run, n_items=6) == pytest.approx(0.03305)

    def test_usage_mayor_que_el_calculo_se_respeta(self):
        run = _run_pagado("r", 0.05, {ITEM: 1})
        assert costo_run_usd(run, n_items=1) == pytest.approx(0.05)

    def test_sin_datos_de_costo_no_inventa_ninguno(self):
        assert costo_run_usd(_FakeRun(), n_items=3) is None

    def test_el_costo_del_run_se_reparte_entre_las_filas_del_lote(self):
        provider, _ = _copilot([
            (_run_pagado("r1", 0.022, {ITEM: 4}), [_item_ok(q) for q in "abcdef"]),
        ])
        out = provider.harvest([_task(q, platform="copilot") for q in "abcdef"])
        total = sum(json.loads(o.raw_item)["_costo_apify_usd"] for o in out)
        assert total == pytest.approx(0.03305, abs=1e-5)
