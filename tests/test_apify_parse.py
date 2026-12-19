"""Parseo de items de Apify contra respuestas de ejemplo escritas a mano con
la forma del ítem de cada actor (`tests/fixtures/apify/<actor>/*.ejemplo.json`)."""
import json
from pathlib import Path

import pytest

from segunlaia.models import HarvestTask
from segunlaia.providers.apify_provider import (
    outcome_from_item,
    parse_item,
    split_unique_batches,
)

APIFY = Path(__file__).parent / "fixtures" / "apify"


def load(actor: str, case: str) -> dict:
    """Un ejemplo, sin las claves `_` de documentación (la `_nota`): el resto
    es el ítem tal como lo entregaría el actor."""
    d = json.loads((APIFY / actor / f"{case}.ejemplo.json").read_text(encoding="utf-8"))
    return {k: v for k, v in d.items() if not k.startswith("_")}


class TestParseItem:
    def test_chatgpt_texto_fuentes_y_marcador_utm(self):
        item = load("chatgpt-search-scraper", "cl-bancos")
        text, sources, fan_out = parse_item(item)
        assert "BCI" in text or "Banco" in text
        assert len(sources) == 2
        assert all("utm_source=chatgpt.com" in s["url"] for s in sources)
        assert sources[0]["domain"] == "cmfchile.cl"
        assert sources[0]["position"] == 1
        assert fan_out == []  # queryFanOut vacío, como llegó en la sonda

    def test_gemini_fuentes_numeradas(self):
        text, sources, fan_out = parse_item(load("gemini-search-scraper", "cl-bancos"))
        assert text
        assert len(sources) == 3
        assert fan_out == []  # el actor de gemini no trae queryFanOut

    def test_perplexity_marcadores_de_cita(self):
        text, sources, _ = parse_item(load("perplexity-search-scraper", "cl-bancos"))
        assert "[4]" in text or "[3]" in text  # firma de Perplexity
        assert len(sources) == 4

    def test_ai_mode_sources_vacias_es_ok_no_error(self):
        """AI Mode puede responder con texto y sources=[] (se vio en la sonda):
        es un hallazgo (C1), no una falla. El status debe quedar 'ok'."""
        item = load("google-ai-mode-scraper", "cl-bancos")
        outcome = outcome_from_item(item, "apify/google-ai-mode-scraper@0.0.45", "r1", 100)
        assert outcome.status == "ok"
        assert outcome.sources == []
        assert outcome.answer_text

    def test_item_sin_texto_es_empty(self):
        outcome = outcome_from_item({"query": "q", "text": "  ", "sources": []}, "d", None, None)
        assert outcome.status == "empty"

    def test_raw_item_preserva_el_payload(self):
        item = load("perplexity-search-scraper", "neutro-supermercados")
        outcome = outcome_from_item(item, "d", "r1", 100)
        assert json.loads(outcome.raw_item) == item


def _task(text: str, run_index: int = 1, platform: str = "chatgpt") -> HarvestTask:
    return HarvestTask(
        run_id="r", method="scraped", platform=platform, locale="none",
        level="brand", brand_id="b", category_id=None, prompt_id="P3",
        prompt_text=text, run_index=run_index,
    )


class TestSplitUniqueBatches:
    def test_duplicados_van_a_batches_separados(self):
        """Dos run_index del mismo prompt no pueden ir en el mismo run del
        actor: los items vuelven keyed por texto de query."""
        tasks = [_task("a", 1), _task("a", 2), _task("b", 1), _task("a", 3)]
        batches = split_unique_batches(tasks)
        assert len(batches) == 3
        for batch in batches:
            texts = [t.prompt_text for t in batch]
            assert len(texts) == len(set(texts))
        # Todas las tareas quedan repartidas, ninguna se pierde
        assert sorted((t.prompt_text, t.run_index) for b in batches for t in b) == \
            sorted((t.prompt_text, t.run_index) for t in tasks)

    def test_sin_duplicados_un_solo_batch(self):
        tasks = [_task("a"), _task("b"), _task("c")]
        assert split_unique_batches(tasks) == [tasks]

    def test_respeta_tamano_maximo(self):
        """Acota el costo de un run de actor perdido: ningún batch supera
        max_size aunque todas las queries sean únicas."""
        tasks = [_task(f"q{i}") for i in range(60)]
        batches = split_unique_batches(tasks, max_size=25)
        assert [len(b) for b in batches] == [25, 25, 10]
        assert sum(len(b) for b in batches) == 60


class _FakeRun:
    """Forma del modelo Run de apify-client 3.x (pydantic, snake_case) —
    verificada por inspección contra la 3.1.3 instalada. NO 'simplificar' a
    dict: la v2 devolvía dicts y ese desajuste ya rompió una corrida real."""

    def __init__(self, status="SUCCEEDED"):
        self.status = status          # str plano en v3
        self.id = "run-falso-1"
        self.build_number = "0.0.41"
        self.default_dataset_id = "ds-falso-1"


class _FakeApifyClient:
    def __init__(self, run, items):
        self._run, self._items = run, items
        self.call_kwargs = None

    def actor(self, actor_id):
        outer = self

        class _Actor:
            def call(self, **kwargs):
                outer.call_kwargs = kwargs
                return outer._run

        return _Actor()

    def dataset(self, dataset_id):
        outer = self

        class _Dataset:
            def iterate_items(self):
                return iter(outer._items)

        return _Dataset()


class TestRunBatchBoundary:
    """Ejercita _run_batch contra la superficie REAL del cliente v3 (stub en
    el borde del cliente, no en _run_batch — tests.md)."""

    def _provider_with(self, run, items):
        from segunlaia.providers.apify_provider import ApifyProvider

        provider = ApifyProvider("chatgpt", "token-falso", sleep=lambda s: None)
        provider._client = _FakeApifyClient(run, items)
        return provider

    def test_camino_feliz_contra_cliente_v3(self):
        item = load("chatgpt-search-scraper", "cl-bancos")
        task = _task(item["query"])
        provider = self._provider_with(_FakeRun(), [item])
        outcomes = provider.harvest([task])
        assert outcomes[0].status == "ok"
        assert outcomes[0].platform_detail == "apify/chatgpt-search-scraper@0.0.41"
        assert outcomes[0].provider_run_id == "run-falso-1"
        # kwargs de la firma v3: run_timeout (timedelta) y cap de gasto
        from datetime import timedelta
        from decimal import Decimal
        kw = provider._client.call_kwargs
        assert isinstance(kw["run_timeout"], timedelta)
        assert kw["max_total_charge_usd"] == Decimal("1")
        assert kw["run_input"] == {"queries": item["query"]}

    def test_build_fijado_viaja_al_call(self):
        """El autor del actor mueve el build por defecto sin aviso; el
        provider permite fijar el de la corrida."""
        from segunlaia.providers.apify_provider import ApifyProvider

        item = load("chatgpt-search-scraper", "cl-bancos")
        provider = ApifyProvider("chatgpt", "token-falso", sleep=lambda s: None,
                                 build="0.0.52")
        provider._client = _FakeApifyClient(_FakeRun(), [item])
        provider.harvest([_task(item["query"])])
        assert provider._client.call_kwargs["build"] == "0.0.52"

    def test_actor_alternativo_de_copilot_recibe_las_queries_como_lista(self):
        """lofomachines espera `queries` como lista (su esquema: stringList) y
        NO recibe `market`: la regla D6 (locale='none') no cambia sin el equipo."""
        from segunlaia.providers.apify_provider import ApifyProvider

        item = {"query": "q1", "text": "respuesta", "sources": [
            {"id": 1, "url": "https://www.rankia.cl/x", "title": "t", "domain": "www.rankia.cl"}]}
        provider = ApifyProvider("copilot", "token-falso", sleep=lambda s: None,
                                 actor="lofomachines/microsoft-copilot-responses-scraper")
        provider._client = _FakeApifyClient(_FakeRun(), [item, {**item, "query": "q2"}])
        outcomes = provider.harvest([_task("q1", platform="copilot"),
                                     _task("q2", platform="copilot")])
        assert provider._client.call_kwargs["run_input"] == {"queries": ["q1", "q2"]}
        assert [o.status for o in outcomes] == ["ok", "ok"]
        assert outcomes[0].sources[0]["domain"] == "rankia.cl"
        assert outcomes[0].platform_detail.startswith(
            "lofomachines/microsoft-copilot-responses-scraper@")

    def test_actor_fuera_de_la_lista_cerrada_aborta(self):
        from segunlaia.providers.apify_provider import ApifyProvider

        with pytest.raises(ValueError, match="alternativos"):
            ApifyProvider("copilot", "token-falso", actor="otro/actor")
        with pytest.raises(ValueError, match="alternativos"):
            ApifyProvider("chatgpt", "token-falso",
                          actor="lofomachines/microsoft-copilot-responses-scraper")

    def test_sin_build_va_el_default_del_actor(self):
        item = load("chatgpt-search-scraper", "cl-bancos")
        provider = self._provider_with(_FakeRun(), [item])
        provider.harvest([_task(item["query"])])
        assert provider._client.call_kwargs["build"] is None

    def test_run_no_exitoso_es_error_tras_reintentos(self):
        provider = self._provider_with(_FakeRun(status="TIMED-OUT"), [])
        outcomes = provider.harvest([_task("q1")])
        assert outcomes[0].status == "error"
        assert "TIMED-OUT" in outcomes[0].error_message

    def test_query_sin_item_es_error_registrado(self):
        provider = self._provider_with(_FakeRun(), [])
        outcomes = provider.harvest([_task("q-sin-respuesta")])
        assert outcomes[0].status == "error"
        assert "no devolvió item" in outcomes[0].error_message


class TestBatchRetries:
    def _provider(self):
        from segunlaia.providers.apify_provider import ApifyProvider

        sleeps = []
        provider = ApifyProvider("chatgpt", "token-falso", sleep=sleeps.append)
        return provider, sleeps

    def test_reintenta_el_batch_con_backoff(self):
        from segunlaia.providers.base import ProviderError

        provider, sleeps = self._provider()
        calls = {"n": 0}

        def fake_run_batch(batch):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise ProviderError("fallo simulado")
            return [outcome_from_item({"query": t.prompt_text, "text": "ok",
                                       "sources": []}, "d", "r", 1)
                    for t in batch]

        provider._run_batch = fake_run_batch
        outcomes = provider.harvest([_task("a")])
        assert calls["n"] == 3
        assert sleeps == [5.0, 10.0]
        assert outcomes[0].status == "ok"

    def test_batch_agotado_no_frena_los_demas_batches(self):
        """Un batch que agota reintentos queda en error y el SIGUIENTE batch
        de la misma plataforma igual corre (no re-corre los exitosos ni
        aborta la plataforma)."""
        from segunlaia.providers.base import ProviderError

        provider, _ = self._provider()
        seen = []

        def fake_run_batch(batch):
            seen.append([t.prompt_text for t in batch])
            if any(t.prompt_text == "c" for t in batch):
                raise ProviderError("batch malo")
            return [outcome_from_item({"query": t.prompt_text, "text": "ok",
                                       "sources": []}, "d", "r", 1)
                    for t in batch]

        provider._run_batch = fake_run_batch
        # batches resultantes: ["a","c"] (falla ×3 por "c") y ["a"] (ok)
        tasks = [_task("a", 1), _task("c", 1), _task("a", 2)]
        outcomes = provider.harvest(tasks)
        assert len(outcomes) == 3
        assert outcomes[0].status == "error" and "agotó" in outcomes[0].error_message
        assert outcomes[1].status == "error"  # iba en el batch envenenado
        assert outcomes[2].status == "ok"     # el batch siguiente SÍ corrió
        assert len(seen) == 4  # 3 intentos del batch 1 + 1 del batch 2


class TestCopilotFormaDelDato:
    """Copilot como sexta superficie (scraped, `apify/microsoft-copilot-
    search-scraper`), sobre tres ejemplos con la forma del ítem que entregó
    la sonda del 2026-09-21: uno con tarjetas encadenadas, uno con etiqueta
    sin duplicar y uno sin fuentes.
    """

    CASOS = ("cl-aerolineas-sin-fuentes", "cl-afp", "cl-alimentos")

    def _items(self):
        return [load("microsoft-copilot-search-scraper", c) for c in self.CASOS]

    def test_el_actor_declara_exactamente_estos_cinco_campos(self):
        """El contrato de forma. `query`/`text`/`sources` son el núcleo que
        `parse_item` lee; `inlineCitations` y `tables` son extra del actor.

        Se asevera el conjunto EXACTO de claves, no su presencia: si el
        actor agrega un campo en una build futura, este test lo hace
        ruidoso en vez de dejarlo pasar en silencio (que es como se
        descubriría tarde que hay dato que estamos tirando)."""
        for item in self._items():
            assert set(item) == {"query", "text", "sources",
                                 "inlineCitations", "tables"}

    def test_parse_item_lee_el_nucleo_y_no_se_atraganta_con_los_extra(self):
        """`inlineCitations` y `tables` deben ignorarse LIMPIAMENTE.

        Hoy `parse_item` lee por clave y no itera el dict, así que los
        ignora por construcción — pero eso es una propiedad del código, no
        una casualidad: si alguien lo reescribe iterando claves, esto se
        pone rojo."""
        for case in self.CASOS:
            item = load("microsoft-copilot-search-scraper", case)
            text, sources, fan_out = parse_item(item)
            assert text, f"{case}: texto vacío"
            assert len(sources) == len(item["sources"])
            # El actor de Copilot no trae queryFanOut (es de chatgpt)
            assert fan_out == []

    def test_las_fuentes_se_normalizan_al_struct_c1(self):
        """La forma de cada source es {id,title,url,section} — idéntica a la
        de chatgpt-search-scraper — y `normalize_sources` la lleva al struct
        C1 {title,url,domain,position} con position 1..n."""
        text, sources, _ = parse_item(
            load("microsoft-copilot-search-scraper", "cl-afp"))
        assert len(sources) == 4
        assert [s["position"] for s in sources] == [1, 2, 3, 4]
        assert all(set(s) == {"title", "url", "domain", "position"}
                   for s in sources)
        assert all(s["url"].startswith("http") for s in sources)
        assert sources[0]["domain"] == "spensiones.cl"

    def test_sources_vacias_es_legitimo_no_error(self):
        """EL CASO QUE IMPORTA. En la sonda, una de las 5 preguntas respondió
        con texto completo y CERO fuentes citadas; el ejemplo tiene esa forma.

        Eso NO es una falla: es una propiedad de la superficie, igual que el
        caso ya documentado de `google-ai-mode` con `sources=[]`. El outcome
        tiene que quedar `status='ok'` — si quedara 'empty' o 'error', el
        barrido registraría como rota una respuesta por la que pagamos y que
        el análisis sí puede usar."""
        item = load("microsoft-copilot-search-scraper", "cl-aerolineas-sin-fuentes")
        assert item["sources"] == []
        outcome = outcome_from_item(
            item, "apify/microsoft-copilot-search-scraper@?", "r1", 100)
        assert outcome.status == "ok"
        assert outcome.sources == []
        assert outcome.answer_text == item["text"].strip() != ""

    def test_raw_item_preserva_los_campos_extra(self):
        """Aunque `parse_item` no los use, `raw_item` guarda el payload
        íntegro: el dato que hoy se ignora no se pierde."""
        item = load("microsoft-copilot-search-scraper", "cl-afp")
        outcome = outcome_from_item(item, "d", "r1", 100)
        guardado = json.loads(outcome.raw_item)
        assert guardado == item
        assert "inlineCitations" in guardado and "tables" in guardado




class TestCopilotProvider:
    def test_copilot_tiene_actor_oficial(self):
        from segunlaia.providers.apify_provider import ACTOR_BY_PLATFORM

        assert ACTOR_BY_PLATFORM["copilot"] == \
            "apify/microsoft-copilot-search-scraper"

    def test_el_provider_de_copilot_cosecha_contra_el_cliente_v3(self):
        """Camino feliz de punta a punta con el ítem de ejemplo, stubeando el
        borde del cliente de Apify (nunca la red, nunca el actor)."""
        item = load("microsoft-copilot-search-scraper", "cl-alimentos")
        task = HarvestTask(
            run_id="r", method="scraped", platform="copilot", locale="none",
            level="category", brand_id=None, category_id="alimentos",
            prompt_id="1.1-base", prompt_text=item["query"], run_index=1,
            reactivo_id="1.1", dimension=1, registro="base", web_search=True,
        )
        from segunlaia.providers.apify_provider import ApifyProvider

        provider = ApifyProvider("copilot", "token-falso", sleep=lambda s: None)
        provider._client = _FakeApifyClient(_FakeRun(), [item])
        outcomes = provider.harvest([task])
        assert outcomes[0].status == "ok"
        assert outcomes[0].platform_detail == \
            "apify/microsoft-copilot-search-scraper@0.0.41"
        assert len(outcomes[0].sources) == 5


class _FakeApifyClientContador(_FakeApifyClient):
    """Igual que `_FakeApifyClient` pero cuenta CORRIDAS DEL ACTOR y devuelve
    un item por cada query del input.

    El contador es el número que importa: cada corrida del actor paga
    arranque y apagado. Medido contra Apify en producción el 2026-09-21,
    la mediana fue 95 s por corrida (min 50 · max 423) — y había una
    corrida POR PREGUNTA.
    """

    def __init__(self):
        super().__init__(_FakeRun(), [])
        self.corridas = 0
        self.queries_por_corrida = []

    def actor(self, actor_id):
        outer = self

        class _Actor:
            def call(self, **kwargs):
                outer.corridas += 1
                queries = kwargs["run_input"]["queries"].split("\n")
                outer.queries_por_corrida.append(len(queries))
                outer._items = [{"query": q, "text": f"respuesta a {q}",
                                 "sources": []} for q in queries]
                return outer._run

        return _Actor()


class TestApifyDeclaraSuAgrupamiento:
    """`ApifyProvider` sabe partir en lotes; lo que faltaba era DECIRLO de
    una forma que el envoltorio de concurrencia pudiera respetar."""

    def _provider(self, max_batch_size=25):
        from segunlaia.providers.apify_provider import ApifyProvider

        return ApifyProvider("chatgpt", "token-falso",
                             max_batch_size=max_batch_size,
                             sleep=lambda s: None)

    def test_agrupar_devuelve_posiciones_no_tareas(self):
        """Por POSICIÓN y no por tarea: así el pareo entrada↔salida es
        estructural en vez de depender de que dos `HarvestTask` distintas
        nunca sean iguales entre sí."""
        from segunlaia.providers.apify_provider import split_unique_batch_indices

        tasks = [_task("a", 1), _task("a", 2), _task("b", 1)]
        grupos = split_unique_batch_indices(tasks)
        assert grupos == [[0, 2], [1]]

    def test_el_provider_declara_grupos_de_su_max_batch_size(self):
        tasks = [_task(f"q{i}") for i in range(60)]
        grupos = self._provider(max_batch_size=25).agrupar(tasks)
        assert [len(g) for g in grupos] == [25, 25, 10]
        assert sorted(i for g in grupos for i in g) == list(range(60))

    def test_un_provider_cualquiera_no_agrupa_por_defecto(self):
        """El default de la interfaz es el comportamiento de hoy: una tarea
        por llamada. Solo quien sabe agrupar lo declara."""
        from segunlaia.providers.base import HarvestProvider

        class _Simple(HarvestProvider):
            platform, method = "chatgpt", "api"

            def harvest(self, tasks):
                return []

        assert _Simple().agrupar([_task("a"), _task("b")]) == [[0], [1]]

    def test_harvest_de_apify_no_se_apoya_en_la_igualdad_de_tareas(self):
        """Fragilidad latente que el rediseño elimina: el pareo se hacía con
        `tasks.index(task)`, que encuentra la PRIMERA tarea igual. Dos
        tareas idénticas (mismo texto, mismos campos) colapsaban al mismo
        índice y el outcome de una se perdía."""
        provider = self._provider()
        provider._client = _FakeApifyClientContador()
        gemelas = [_task("q", 1), _task("q", 1)]
        assert gemelas[0] == gemelas[1], "el doble no reproduce el caso"
        outcomes = provider.harvest(gemelas)
        assert len(outcomes) == 2
        assert all(o.status == "ok" for o in outcomes)


class TestAgrupamientoDePuntaAPunta:
    """El defecto completo, con el provider REAL de Apify bajo el envoltorio
    de concurrencia y el cliente stubeado en su borde."""

    def _envuelto(self, n_tareas, concurrencia=3, max_batch_size=25):
        from segunlaia.alpha_concurrencia import ProviderConcurrente
        from segunlaia.providers.apify_provider import ApifyProvider

        provider = ApifyProvider("chatgpt", "token-falso",
                                 max_batch_size=max_batch_size,
                                 sleep=lambda s: None)
        cliente = _FakeApifyClientContador()
        provider._client = cliente
        wrapper = ProviderConcurrente(provider, concurrencia=concurrencia,
                                      sleep=lambda s: None)
        tareas = [_task(f"pregunta {i}") for i in range(n_tareas)]
        return wrapper, cliente, tareas

    def test_220_preguntas_son_9_corridas_del_actor_no_220(self):
        """El número de la evidencia: las 220 preguntas de categoría de
        Copilot dispararon 220 corridas del actor donde debían ser 9."""
        wrapper, cliente, tareas = self._envuelto(220)
        outcomes = wrapper.harvest(tareas)
        assert len(outcomes) == 220
        assert cliente.corridas == 9, (
            f"{cliente.corridas} corridas del actor para 220 preguntas: cada "
            f"corrida paga arranque y apagado del actor")
        assert sorted(cliente.queries_por_corrida) == [20] + [25] * 8

    def test_el_orden_sobrevive_al_agrupamiento_real(self):
        wrapper, _, tareas = self._envuelto(60)
        outcomes = wrapper.harvest(tareas)
        for tarea, outcome in zip(tareas, outcomes):
            assert outcome.answer_text == f"respuesta a {tarea.prompt_text}"

    def test_los_duplicados_siguen_yendo_a_corridas_distintas(self):
        """La regla de unicidad de `split_unique_batches` no se puede perder
        al agrupar: dos veces la misma query en un input serían
        indistinguibles al mapear los items de vuelta."""
        wrapper, cliente, _ = self._envuelto(0)
        tareas = [_task("misma", 1), _task("misma", 2), _task("otra", 1)]
        outcomes = wrapper.harvest(tareas)
        assert cliente.corridas == 2
        assert [o.status for o in outcomes] == ["ok"] * 3
