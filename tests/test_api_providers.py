"""Providers 'api' (OpenAI, Anthropic, Google, Perplexity).

Los fixtures son respuestas de ejemplo escritas a mano (`<caso>.ejemplo.json`,
con la forma del payload de cada proveedor) y casos borde construidos
(`<caso>.synthetic.json`). Ninguno es una respuesta de una IA: se validan con
el `model_validate()` del SDK instalado, así que la forma es la que el SDK
acepta. Eso verificó, además de la forma de las RESPONSES, la forma de los
REQUESTS por inspección de las firmas del SDK, y encontró que `anthropic`
1.2.0 no acepta `temperature` como kwarg tipado en `messages.stream()` (bug
real corregido, ver TestAnthropicApiProvider.test_temperature_va_por_extra_body).

Stub en el borde del cliente (tests.md): se reemplaza `provider._client` /
`provider._http` por un doble simple, nunca se parchea el método que
interpreta el payload — igual patrón que test_apify_parse.py.
"""
import json
from pathlib import Path

import pytest

from segunlaia.models import HarvestTask
from segunlaia.providers.api_providers import (
    AnthropicApiProvider,
    GeminiApiProvider,
    OpenAiApiProvider,
    PerplexityApiProvider,
)
from segunlaia.providers.base import ProviderError

FIXTURES = Path(__file__).parent / "fixtures" / "api"


def _sin_notas(raw: dict) -> dict:
    """Las claves `_*` (`_nota`, `_synthetic*`) quedan en el archivo para quien
    lo lea, pero algunos SDKs (Gemini) validan con `extra='forbid'` y no las
    toleran en el payload."""
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def load(provider: str, case: str) -> dict:
    """Carga un fixture: el ejemplo escrito a mano (`<caso>.ejemplo.json`) si
    existe, si no el caso borde construido (`<caso>.synthetic.json`)."""
    ejemplo = FIXTURES / provider / f"{case}.ejemplo.json"
    path = ejemplo if ejemplo.exists() else FIXTURES / provider / f"{case}.synthetic.json"
    return _sin_notas(json.loads(path.read_text()))


def _task(platform: str, locale: str = "cl", text: str = "¿Cuáles son los "
          "principales bancos en Chile?") -> HarvestTask:
    return HarvestTask(
        run_id="r", method="api", platform=platform, locale=locale,
        level="category", brand_id=None, category_id="bancos", prompt_id="P1",
        prompt_text=text, run_index=1,
    )


# ---------------------------------------------------------------------------
# Anthropic
# ---------------------------------------------------------------------------

class _FakeStreamCtx:
    def __init__(self, message):
        self._message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._message


class _FakeAnthropicMessages:
    def __init__(self, message):
        self._message = message
        self.calls: list[dict] = []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeStreamCtx(self._message)


class _FakeAnthropicClient:
    def __init__(self, message):
        self.messages = _FakeAnthropicMessages(message)


def _anthropic_provider(case: str, **kwargs) -> tuple[AnthropicApiProvider, _FakeAnthropicClient]:
    from anthropic.types import Message

    message = Message.model_validate(load("claude", case))
    provider = AnthropicApiProvider("fake-key", **kwargs)
    fake_client = _FakeAnthropicClient(message)
    provider._client = fake_client
    return provider, fake_client


class TestAnthropicApiProvider:
    def test_texto_y_fuentes_ok(self):
        """El texto se arma con los bloques `text`, y las fuentes salen de sus
        citas `web_search_result_location`, deduplicadas por URL: el ejemplo
        cita dos veces la misma página y quedan 2 fuentes, en orden de primera
        aparición. Los bloques `server_tool_use` y `web_search_tool_result`
        no aportan texto."""
        provider, _ = _anthropic_provider("cl-bancos")
        outcomes = provider.harvest([_task("claude")])
        assert outcomes[0].status == "ok"
        assert outcomes[0].answer_text.startswith("Estos son algunos bancos que operan en Chile:")
        assert "Banco de Chile" in outcomes[0].answer_text
        assert len(outcomes[0].sources) == 2
        assert outcomes[0].sources[0] == {
            "title": "Bancos establecidos en Chile - CMF",
            "url": "https://www.cmfchile.cl/portal/principal/613/w3-channel.html",
            "domain": "cmfchile.cl",
            "position": 1,
        }
        assert outcomes[0].sources[1]["domain"] == "ejemplo.org"
        assert outcomes[0].platform_detail == "claude-sonnet-4-6"
        assert outcomes[0].provider_run_id == "msg_ejemplo_claude_bancos"

    def test_pause_turn_guarda_el_usage_de_las_vueltas_previas(self):
        """Cada vuelta de pause_turn se factura aparte; `raw_item` guarda la
        última respuesta y, aparte, el `usage` de las anteriores (costo real
        de la fila). La primera vuelta es el mismo ejemplo con
        stop_reason='pause_turn'."""
        from anthropic.types import Message

        from segunlaia.providers.api_providers import CLAVE_USOS_PAUSE_TURN

        datos = load("claude", "cl-bancos")
        pausa = Message.model_validate({**datos, "stop_reason": "pause_turn",
                                        "usage": {**datos["usage"], "input_tokens": 111}})
        final = Message.model_validate(datos)

        class _Secuencia:
            def __init__(self):
                self.respuestas = [pausa, final]
                self.calls = []

            def stream(self, **kwargs):
                self.calls.append(kwargs)
                return _FakeStreamCtx(self.respuestas.pop(0))

        provider = AnthropicApiProvider("fake-key")
        provider._client = type("C", (), {"messages": _Secuencia()})()
        o = provider.harvest([_task("claude")])[0]
        raw = json.loads(o.raw_item)
        assert [u["input_tokens"] for u in raw[CLAVE_USOS_PAUSE_TURN]] == [111]
        assert raw["usage"]["input_tokens"] == datos["usage"]["input_tokens"]

    def test_sin_pause_turn_raw_item_es_la_respuesta_tal_cual(self):
        from segunlaia.providers.api_providers import CLAVE_USOS_PAUSE_TURN

        provider, _ = _anthropic_provider("cl-bancos")
        o = provider.harvest([_task("claude")])[0]
        assert CLAVE_USOS_PAUSE_TURN not in json.loads(o.raw_item)

    def test_refusal_es_error_no_descarte_silencioso(self):
        provider, _ = _anthropic_provider("refusal")
        outcomes = provider.harvest([_task("claude")])
        assert outcomes[0].status == "error"
        assert "refusal" in outcomes[0].error_message
        assert "frontier_llm" in outcomes[0].error_message

    def test_texto_en_blanco_es_empty(self):
        provider, _ = _anthropic_provider("sin-texto")
        outcomes = provider.harvest([_task("claude")])
        assert outcomes[0].status == "empty"

    def test_temperature_va_por_extra_body(self):
        """Bug real encontrado en la Tarea 3: el SDK `anthropic` 1.2.0 no
        tiene `temperature` como kwarg tipado de `messages.stream()` — pasarlo
        directo revienta con TypeError. Debe ir en `extra_body`."""
        provider, fake_client = _anthropic_provider("cl-bancos", temperature=0.3)
        provider.harvest([_task("claude")])
        call = fake_client.messages.calls[0]
        assert "temperature" not in call  # NO como kwarg top-level
        assert call["extra_body"] == {"temperature": 0.3}

    def test_temperature_none_no_se_envia(self):
        """Con la API `2026-10-21` (la que manda el SDK vigente) Anthropic
        responde 400 'temperature: Extra inputs are not permitted' en TODO
        modelo, incluido claude-sonnet-4-6 (medido el 2026-11-18). None =
        no mandar el parámetro, ni top-level ni en extra_body."""
        provider, fake_client = _anthropic_provider("cl-bancos", temperature=None)
        provider.harvest([_task("claude")])
        call = fake_client.messages.calls[0]
        assert "temperature" not in call
        assert "extra_body" not in call

    @pytest.mark.parametrize("modelo", ["claude-sonnet-5-5", "claude-opus-5-5",
                                        "claude-fable-5-2"])
    def test_modelos_que_rechazan_el_forzado_van_con_auto(self, modelo):
        """Estos modelos responden 400 a `tool_choice` tipo `tool`/`any`. El
        tool se sigue ofreciendo (búsqueda de mejor esfuerzo, como Gemini)."""
        provider, fake_client = _anthropic_provider("cl-bancos", model=modelo,
                                                    temperature=None)
        provider.harvest([_task("claude")])
        call = fake_client.messages.calls[0]
        assert "tool_choice" not in call
        assert call["tools"][0]["name"] == "web_search"

    def test_sonnet_4_6_sigue_forzando_la_busqueda(self):
        provider, fake_client = _anthropic_provider("cl-bancos",
                                                    model="claude-sonnet-4-6")
        provider.harvest([_task("claude")])
        assert fake_client.messages.calls[0]["tool_choice"] == {
            "type": "tool", "name": "web_search"}

    def test_locale_cl_agrega_user_location(self):
        provider, fake_client = _anthropic_provider("cl-bancos")
        provider.harvest([_task("claude", locale="cl")])
        tool = fake_client.messages.calls[0]["tools"][0]
        assert tool["user_location"]["country"] == "CL"

    def test_tool_choice_forzado_a_web_search(self):
        """Tarea 1, Fase 2 (D18): mismo espíritu que el fix de OpenAI — sin
        esto, Anthropic también decide libremente si busca o no (con
        search=True el tool se ofrece pero nada obligaba a usarlo)."""
        provider, fake_client = _anthropic_provider("cl-bancos")
        provider.harvest([_task("claude")])
        call = fake_client.messages.calls[0]
        assert call["tool_choice"] == {"type": "tool", "name": "web_search"}

    def test_allowed_callers_direct_junto_al_tool_choice_forzado(self):
        """Fix real del smoke (2026-08-31): forzar tool_choice sobre
        web_search_20260209 SIN allowed_callers=['direct'] devuelve HTTP 400
        ('this tool only allows calls from [code_execution_20260120]') — esa
        versión del tool viene con dynamic filtering por default, que no
        admite invocación directa. Con allowed_callers=['direct'] el
        tool_choice forzado pasa a ser válido. Trade-off documentado
        (desactiva el dynamic filtering, sube el costo de Claude) en el
        docstring de _web_search_tool."""
        provider, fake_client = _anthropic_provider("cl-bancos")
        provider.harvest([_task("claude")])
        call = fake_client.messages.calls[0]
        tool = call["tools"][0]
        assert tool["allowed_callers"] == ["direct"]
        # La combinación completa que causó el 400 real: tool_choice forzado
        # exige que el tool que fuerza admita invocación directa.
        assert call["tool_choice"] == {"type": "tool", "name": "web_search"}

    def test_allowed_callers_direct_tambien_con_locale_cl(self):
        """No es exclusivo del caso sin locale — el fix debe viajar siempre
        que search=True, locale='cl' incluido."""
        provider, fake_client = _anthropic_provider("cl-bancos")
        provider.harvest([_task("claude", locale="cl")])
        tool = fake_client.messages.calls[0]["tools"][0]
        assert tool["allowed_callers"] == ["direct"]
        assert tool["user_location"]["country"] == "CL"

    def test_sin_busqueda_no_manda_tools(self):
        provider, fake_client = _anthropic_provider("cl-bancos", search=False)
        provider.harvest([_task("claude", locale="none")])
        call = fake_client.messages.calls[0]
        assert "tools" not in call
        assert "tool_choice" not in call

    def test_locale_cl_con_search_false_es_rechazado(self):
        provider, _ = _anthropic_provider("cl-bancos", search=False)
        with pytest.raises(ValueError, match="locale"):
            provider.harvest([_task("claude", locale="cl")])

    def test_seed_no_soportado_es_rechazado(self):
        with pytest.raises(ValueError, match="seed"):
            AnthropicApiProvider("fake-key", seed=42)


# ---------------------------------------------------------------------------
# OpenAI
# ---------------------------------------------------------------------------

class _FakeOpenAiResponses:
    def __init__(self, response):
        self._response = response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeOpenAiChatCompletions:
    def __init__(self, response):
        self._response = response
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeOpenAiChat:
    def __init__(self, response):
        self.completions = _FakeOpenAiChatCompletions(response)


class _FakeOpenAiClient:
    def __init__(self, response):
        self.responses = _FakeOpenAiResponses(response)
        self.chat = _FakeOpenAiChat(response)


def _openai_provider(case: str, **kwargs) -> tuple[OpenAiApiProvider, _FakeOpenAiClient]:
    from openai.types.responses import Response

    response = Response.model_validate(load("chatgpt", case))
    provider = OpenAiApiProvider("fake-key", **kwargs)
    fake_client = _FakeOpenAiClient(response)
    provider._client = fake_client
    return provider, fake_client


def _openai_provider_chat(case: str, **kwargs) -> tuple[OpenAiApiProvider, _FakeOpenAiClient]:
    """Para el modo sin búsqueda (search=False, Fase 2): la respuesta viaja
    por `client.chat.completions.create`, no `client.responses.create`."""
    from openai.types.chat import ChatCompletion

    response = ChatCompletion.model_validate(load("chatgpt", case))
    kwargs.setdefault("search", False)
    provider = OpenAiApiProvider("fake-key", **kwargs)
    fake_client = _FakeOpenAiClient(response)
    provider._client = fake_client
    return provider, fake_client


class TestOpenAiApiProvider:
    def test_texto_ok_sin_fuentes_es_ok_con_sources_vacias(self):
        """Con tool_choice='auto' el modelo puede responder sin buscar: texto
        sin `annotations` y sin item `web_search_call`. status='ok' con
        sources=[] es un caso legítimo que el parser debe aceptar."""
        provider, _ = _openai_provider("sin-fuentes")
        outcomes = provider.harvest([_task("chatgpt")])
        assert outcomes[0].status == "ok"
        assert "Banco de Chile" in outcomes[0].answer_text
        assert outcomes[0].sources == []
        assert outcomes[0].platform_detail == "gpt-4o-2024-08-06"
        assert outcomes[0].provider_run_id.startswith("resp_")

    def test_el_web_search_call_antes_del_mensaje_se_salta(self):
        """`response.output` trae un item type='web_search_call' ANTES del
        mensaje; el parser lo salta (filtra por type=='message') y las
        fuentes salen de las `url_citation` del mensaje, una por URL."""
        provider, _ = _openai_provider("cl-bancos")
        outcomes = provider.harvest([_task("chatgpt")])
        assert outcomes[0].status == "ok"
        assert outcomes[0].answer_text.startswith("En Chile operan bancos privados")
        assert len(outcomes[0].sources) == 3
        assert all(s["url"].startswith("https://") for s in outcomes[0].sources)
        assert [s["domain"] for s in outcomes[0].sources] == [
            "cmfchile.cl", "cmfchile.cl", "ejemplo.org"]
        assert outcomes[0].platform_detail == "gpt-4o-2024-08-06"

    def test_output_text_vacio_es_empty(self):
        provider, _ = _openai_provider("sin-texto")
        outcomes = provider.harvest([_task("chatgpt")])
        assert outcomes[0].status == "empty"

    def test_temperature_va_como_kwarg_directo(self):
        """A diferencia de Anthropic: `responses.create()` SÍ tiene
        `temperature` tipado (verificado contra la firma del SDK instalado)."""
        provider, fake_client = _openai_provider("cl-bancos", temperature=0.3)
        provider.harvest([_task("chatgpt")])
        assert fake_client.responses.calls[0]["temperature"] == 0.3

    def test_temperature_none_no_se_envia(self):
        """gpt-6.2-sol y chat-latest responden 400 "Unsupported parameter:
        'temperature' is not supported with this model" (2026-11-18)."""
        provider, fake_client = _openai_provider("cl-bancos", temperature=None)
        provider.harvest([_task("chatgpt")])
        call = fake_client.responses.calls[0]
        assert "temperature" not in call
        assert call["tool_choice"] == "required"

    def test_temperature_none_tampoco_en_chat_completions(self):
        provider, fake_client = _openai_provider_chat("sin-busqueda", temperature=None)
        provider.harvest([_task("chatgpt", locale="none")])
        assert "temperature" not in fake_client.chat.completions.calls[0]

    def test_locale_cl_agrega_user_location(self):
        provider, fake_client = _openai_provider("cl-bancos")
        provider.harvest([_task("chatgpt", locale="cl")])
        tool = fake_client.responses.calls[0]["tools"][0]
        assert tool["user_location"] == {"type": "approximate", "country": "CL"}

    def test_tool_choice_forzado_a_required(self):
        """Tarea 1, Fase 2 (D18): fix del bug real (ver el test de arriba) —
        sin esto, `tool_choice` quedaba en 'auto' (default de la API) y el
        modelo podía decidir no buscar sin que la respuesta lo delatara."""
        provider, fake_client = _openai_provider("cl-bancos")
        provider.harvest([_task("chatgpt")])
        assert fake_client.responses.calls[0]["tool_choice"] == "required"

    def test_sin_busqueda_usa_chat_completions_sin_tools(self):
        """search=False (Fase 2, corrida 2): ya no hace falta la Responses
        API (solo se necesitaba por el tool web_search) — se usa Chat
        Completions, sin declarar ningún tool."""
        provider, fake_client = _openai_provider_chat("sin-busqueda")
        outcomes = provider.harvest([_task("chatgpt", locale="none")])
        assert outcomes[0].status == "ok"
        assert outcomes[0].sources == []
        assert len(fake_client.responses.calls) == 0
        call = fake_client.chat.completions.calls[0]
        assert "tools" not in call
        assert "tool_choice" not in call

    def test_sin_busqueda_permite_seed(self):
        """Chat Completions SÍ tiene `seed` (confirmado contra la firma del
        SDK instalado) — a diferencia de Responses, que no lo expone. Esto
        resuelve para la corrida 2 la asimetría de seed con la configuración de referencia documentada
        en la corrida 1 (ver docstring del módulo)."""
        provider, fake_client = _openai_provider_chat("sin-busqueda", seed=42)
        provider.harvest([_task("chatgpt", locale="none")])
        assert fake_client.chat.completions.calls[0]["seed"] == 42

    def test_seed_con_busqueda_sigue_rechazado(self):
        """El fix de seed es SOLO para search=False — con search=True (el
        default) la Responses API sigue sin exponer seed."""
        with pytest.raises(ValueError, match="seed"):
            OpenAiApiProvider("fake-key", seed=42, search=True)

    def test_seed_no_soportado_es_rechazado(self):
        with pytest.raises(ValueError, match="seed"):
            OpenAiApiProvider("fake-key", seed=42)




class _FakeOpenAiResponsesQueue:
    """Como _FakeOpenAiResponses pero devuelve una respuesta DISTINTA por
    llamada (en orden) — para simular multiturno."""

    def __init__(self, responses: list):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses[len(self.calls) - 1]


class TestOpenAiApiProviderMultiturno:
    """C8 (Experimento Lente de Audiencia, A2b) — multiturno vía
    `previous_response_id`. Sin llamada al proveedor: el ejemplo
    clonados con `.model_copy(update={"id": ...})` para simular 2
    respuestas distintas de la misma conversación."""

    def _conversation_tasks(self, conv_id="conv-1"):
        turn1 = HarvestTask(
            run_id="r", method="api", platform="chatgpt", locale="cl",
            level="brand", brand_id="sodimac", category_id=None,
            prompt_id="P3", prompt_text="preámbulo A2 postulante",
            run_index=1, arm="A2b", audience="postulante",
            induction_mode="implicit", turn_count=2, turn_index=1,
            conversation_id=conv_id, variant_of="P3",
        )
        turn2 = HarvestTask(
            run_id="r", method="api", platform="chatgpt", locale="cl",
            level="brand", brand_id="sodimac", category_id=None,
            prompt_id="P3", prompt_text="¿Qué es Sodimac? Descríbela.",
            run_index=1, arm="A2b", audience="postulante",
            induction_mode="implicit", turn_count=2, turn_index=2,
            conversation_id=conv_id, variant_of="P3",
        )
        return turn1, turn2

    def _two_turn_provider(self):
        from openai.types.responses import Response

        base = Response.model_validate(load("chatgpt", "cl-bancos"))
        turn1_response = base.model_copy(update={"id": "resp_turn1_real"})
        turn2_response = base.model_copy(update={"id": "resp_turn2_real"})
        provider = OpenAiApiProvider("fake-key")
        fake_responses = _FakeOpenAiResponsesQueue([turn1_response, turn2_response])
        provider._client = type("FakeClient", (), {"responses": fake_responses})()
        return provider, fake_responses

    def test_turno_2_manda_previous_response_id_del_turno_1(self):
        provider, fake = self._two_turn_provider()
        turn1, turn2 = self._conversation_tasks()
        provider.harvest([turn1, turn2])
        assert len(fake.calls) == 2
        assert "previous_response_id" not in fake.calls[0]
        assert fake.calls[1]["previous_response_id"] == "resp_turn1_real"

    def test_turno_1_ok_queda_induction_turno_2_ok(self):
        provider, _fake = self._two_turn_provider()
        turn1, turn2 = self._conversation_tasks()
        outcomes = provider.harvest([turn1, turn2])
        assert outcomes[0].status == "induction"
        assert outcomes[1].status == "ok"

    def test_turnos_estandalone_siguen_sin_previous_response_id(self):
        """Regla de no-regresión: una tarea SIN conversation_id (batería
        normal) nunca manda previous_response_id, aunque el provider ahora
        soporte multiturno."""
        provider, fake = self._two_turn_provider()
        task = HarvestTask(
            run_id="r", method="api", platform="chatgpt", locale="cl",
            level="category", brand_id=None, category_id="bancos",
            prompt_id="P1", prompt_text="¿Cuáles son los principales bancos?",
            run_index=1,
        )
        provider.harvest([task])
        assert "previous_response_id" not in fake.calls[0]


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------

class _FakeGeminiModels:
    def __init__(self, response):
        self._response = response
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeGeminiClient:
    def __init__(self, response):
        self.models = _FakeGeminiModels(response)


def _gemini_provider(case: str, **kwargs) -> tuple[GeminiApiProvider, _FakeGeminiClient]:
    from google.genai import types

    response = types.GenerateContentResponse.model_validate(load("gemini", case))
    provider = GeminiApiProvider("fake-key", **kwargs)
    fake_client = _FakeGeminiClient(response)
    provider._client = fake_client
    return provider, fake_client


class TestGeminiApiProvider:
    def test_texto_fuentes_y_fan_out_ok(self):
        """Texto de `response.text`, una fuente por `grounding_chunks[].web` y
        el fan-out de `web_search_queries`. Que el ejemplo traiga búsqueda no
        es garantía en la API (no se puede forzar, D18, mejor esfuerzo): ver
        test_google_search_no_se_puede_forzar_solo_omitir."""
        provider, _ = _gemini_provider("cl-bancos")
        outcomes = provider.harvest([_task("gemini", locale="none")])
        assert outcomes[0].status == "ok"
        assert "Banco de Chile" in outcomes[0].answer_text
        assert len(outcomes[0].sources) == 2
        assert outcomes[0].query_fan_out == ["principales bancos en chile cmf"]

    def test_platform_detail_usa_model_version_del_response_no_lo_configurado(self):
        """Hallazgo real (2026-09-01): a diferencia de los
        otros 3 proveedores, este código usaba SIEMPRE self.model (lo
        configurado) para platform_detail, ignorando
        GenerateContentResponse.model_version (lo que el proveedor reportó
        de verdad). Se instancia con un modelo CONFIGURADO distinto al
        model_version del fixture para que la diferencia sea visible —
        si el fix se revierte, este test lo detecta."""
        provider, _ = _gemini_provider("cl-bancos", model="gemini-configurado-distinto")
        outcomes = provider.harvest([_task("gemini", locale="none")])
        assert outcomes[0].platform_detail == "gemini-3.6-flash"  # el que informó el proveedor

    def test_platform_detail_cae_al_configurado_si_no_hay_model_version(self):
        """Si el proveedor no informa model_version (campo opcional, puede
        venir None), cae al modelo configurado — igual que los otros 3
        proveedores con su propio fallback."""
        from google.genai import types

        raw = load("gemini", "cl-bancos")
        raw.pop("model_version", None)
        response = types.GenerateContentResponse.model_validate(raw)
        provider = GeminiApiProvider("fake-key", model="gemini-configurado-distinto")
        fake_client = _FakeGeminiClient(response)
        provider._client = fake_client
        outcomes = provider.harvest([_task("gemini", locale="none")])
        assert outcomes[0].platform_detail == "gemini-configurado-distinto"

    def test_domain_de_grounding_sale_del_title_no_del_redirect(self):
        """TEST EXISTENTE REESCRITO (2026-09-22, autorizado por el operador).

        Se llamaba `test_hallazgo_domain_de_grounding_es_el_redirect_no_el_
        sitio_real` y AFIRMABA el defecto: fijaba que `domain` fuera
        'vertexaisearch.cloud.google.com'. Era correcto como documentación
        de un hallazgo y pésimo como guarda — mientras estuvo verde, el
        campo `domain` de Gemini fue un solo valor para 37.046 fuentes y la
        suite lo daba por bueno.

        El hallazgo de origen no cambió: `grounding_chunks[].web.uri` sigue
        siendo un redirector efímero y `web.domain` sigue viniendo null; el
        dominio real sigue estando en `web.title`. Lo que cambió es que
        ahora lo leemos de ahí (`segunlaia/redirectores.py`). El ejemplo
        conserva esa forma: `uri` de redirector, `domain` ausente y el
        dominio en `title`."""
        provider, _ = _gemini_provider("cl-bancos")
        fuente = provider.harvest([_task("gemini", locale="none")])[0].sources[0]
        assert fuente["domain"] == "cmfchile.cl"
        # La URL se conserva TAL CUAL: es el envoltorio, y es lo único con lo
        # que se puede pedir el destino real antes de que caduque.
        assert fuente["url"].startswith(
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/")
        assert fuente["title"] == "cmfchile.cl"

    def test_sin_grounding_metadata_es_ok_con_sources_vacias(self):
        """Hallazgo análogo al de AI Mode en scraped: texto sin fuentes es
        'ok', no 'error' — el proveedor respondió, solo sin grounding."""
        provider, _ = _gemini_provider("sin-grounding")
        outcomes = provider.harvest([_task("gemini", locale="none")])
        assert outcomes[0].status == "ok"
        assert outcomes[0].sources == []
        assert outcomes[0].query_fan_out == []

    def test_locale_cl_es_rechazado(self):
        """Hallazgo documentado (D-locale): Gemini/api no soporta locale='cl'
        directamente en el provider — job.py degrada a 'none' antes de
        llegar acá; si algo se salta esa degradación, debe fallar fuerte."""
        provider, _ = _gemini_provider("cl-bancos")
        with pytest.raises(ValueError, match="locale"):
            provider.harvest([_task("gemini", locale="cl")])

    def test_seed_se_pasa_a_generate_content_config(self):
        provider, fake_client = _gemini_provider("cl-bancos", seed=42)
        provider.harvest([_task("gemini", locale="none")])
        config = fake_client.models.calls[0]["config"]
        assert config.seed == 42
        assert config.temperature == 0.0

    def test_temperature_none_queda_en_el_default_del_sdk(self):
        provider, fake_client = _gemini_provider("cl-bancos", temperature=None)
        provider.harvest([_task("gemini", locale="none")])
        assert fake_client.models.calls[0]["config"].temperature is None

    def test_seed_no_se_pasa_si_no_se_configuro(self):
        provider, fake_client = _gemini_provider("cl-bancos")
        provider.harvest([_task("gemini", locale="none")])
        config = fake_client.models.calls[0]["config"]
        assert config.seed is None

    def test_google_search_no_se_puede_forzar_solo_omitir(self):
        """Hallazgo confirmado contra el SDK `google-genai` 2.20.0 instalado
        (ver docstring del módulo): no existe un mecanismo de forzado para
        `google_search` (tool built-in) — `function_calling_config.mode=ANY`
        solo aplica a FunctionDeclaration. Con search=True el tool se sigue
        ofreciendo (mejor esfuerzo, sin garantía); con search=False se omite."""
        provider, fake_client = _gemini_provider("cl-bancos")
        provider.harvest([_task("gemini", locale="none")])
        config = fake_client.models.calls[0]["config"]
        assert config.tools is not None and len(config.tools) == 1
        assert config.tool_config is None  # no hay forzado que declarar

    def test_sin_busqueda_no_manda_tools(self):
        provider, fake_client = _gemini_provider("sin-grounding", search=False)
        provider.harvest([_task("gemini", locale="none")])
        config = fake_client.models.calls[0]["config"]
        assert config.tools is None


class _FakeGeminiModelsQueue:
    """Como _FakeGeminiModels pero devuelve una respuesta DISTINTA por
    llamada — para simular multiturno."""

    def __init__(self, responses: list):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses[len(self.calls) - 1]


class TestGeminiApiProviderMultiturno:
    """C8 (Experimento Lente de Audiencia, A2b) — multiturno vía historial
    completo de `types.Content` (Gemini no tiene id/token de conversación
    del lado del servidor, a diferencia de OpenAI/SerpApi — ver docstring
    de `_harvest_turn`)."""

    def _conversation_tasks(self, conv_id="conv-1"):
        turn1 = HarvestTask(
            run_id="r", method="api", platform="gemini", locale="none",
            level="brand", brand_id="sodimac", category_id=None,
            prompt_id="P3", prompt_text="preámbulo A2 postulante",
            run_index=1, arm="A2b", audience="postulante",
            induction_mode="implicit", turn_count=2, turn_index=1,
            conversation_id=conv_id, variant_of="P3",
        )
        turn2 = HarvestTask(
            run_id="r", method="api", platform="gemini", locale="none",
            level="brand", brand_id="sodimac", category_id=None,
            prompt_id="P3", prompt_text="¿Qué es Sodimac? Descríbela.",
            run_index=1, arm="A2b", audience="postulante",
            induction_mode="implicit", turn_count=2, turn_index=2,
            conversation_id=conv_id, variant_of="P3",
        )
        return turn1, turn2

    def _two_turn_provider(self):
        from google.genai import types

        base = types.GenerateContentResponse.model_validate(load("gemini", "cl-bancos"))
        provider = GeminiApiProvider("fake-key")
        fake_models = _FakeGeminiModelsQueue([base, base])
        provider._client = type("FakeClient", (), {"models": fake_models})()
        return provider, fake_models

    def test_turno_2_manda_el_historial_completo_de_contents(self):
        from google.genai import types

        provider, fake = self._two_turn_provider()
        turn1, turn2 = self._conversation_tasks()
        provider.harvest([turn1, turn2])
        assert len(fake.calls) == 2
        contents_turno1 = fake.calls[0]["contents"]
        contents_turno2 = fake.calls[1]["contents"]
        assert len(contents_turno1) == 1  # solo el mensaje del turno 1
        assert contents_turno1[0].role == "user"
        assert contents_turno1[0].parts[0].text == turn1.prompt_text
        # Turno 2 ve: user(turno1), model(respuesta turno1), user(turno2):
        assert len(contents_turno2) == 3
        assert contents_turno2[0].role == "user"
        assert contents_turno2[1].role == "model"
        assert contents_turno2[2].role == "user"
        assert contents_turno2[2].parts[0].text == turn2.prompt_text
        assert all(isinstance(c, types.Content) for c in contents_turno2)

    def test_turno_1_ok_queda_induction_turno_2_ok(self):
        provider, _fake = self._two_turn_provider()
        turn1, turn2 = self._conversation_tasks()
        outcomes = provider.harvest([turn1, turn2])
        assert outcomes[0].status == "induction"
        assert outcomes[1].status == "ok"

    def test_turnos_estandalone_siguen_mandando_contents_como_string(self):
        """Regla de no-regresión: una tarea SIN conversation_id (batería
        normal) sigue mandando `contents=task.prompt_text` (string plano),
        NO una lista de Content — camino _harvest_one sin tocar."""
        provider, fake = self._two_turn_provider()
        task = HarvestTask(
            run_id="r", method="api", platform="gemini", locale="none",
            level="category", brand_id=None, category_id="bancos",
            prompt_id="P1", prompt_text="¿Cuáles son los principales bancos?",
            run_index=1,
        )
        provider.harvest([task])
        assert fake.calls[0]["contents"] == task.prompt_text


# ---------------------------------------------------------------------------
# Perplexity
# ---------------------------------------------------------------------------

class _FakeHttpResponse:
    def __init__(self, status_code: int, data: dict):
        self.status_code = status_code
        self._data = data
        self.text = json.dumps(data)

    def json(self):
        return self._data


class _FakeHttpClient:
    def __init__(self, response: _FakeHttpResponse):
        self._response = response
        self.calls: list[dict] = []

    def post(self, url, json=None, headers=None):  # noqa: A002 (firma de httpx)
        self.calls.append({"url": url, "json": json, "headers": headers})
        return self._response


def _perplexity_provider(case: str, status_code: int = 200, **kwargs):
    provider = PerplexityApiProvider("fake-key", **kwargs)
    fake_http = _FakeHttpClient(_FakeHttpResponse(status_code, load("perplexity", case)))
    provider._http = fake_http
    return provider, fake_http


class TestPerplexityApiProvider:
    """Agent API (`/v1/agent`). Ejemplos de la pregunta 1.1 de AFP:
    `agent-afp-sonar` (model=perplexity/sonar) y `agent-afp-otro-modelo` (el
    mismo texto, respondido por otro modelo que el pedido)."""

    def test_texto_y_fuentes_desde_output(self):
        provider, _ = _perplexity_provider("agent-afp-sonar", model="perplexity/sonar")
        outcomes = provider.harvest([_task("perplexity")])
        o = outcomes[0]
        assert o.status == "ok"
        assert o.answer_text.startswith("En Chile hay varias AFP")
        assert len(o.sources) == 2
        assert o.sources[0]["domain"] == "spensiones.cl"
        assert o.provider_run_id == "resp_ejemplo_perplexity_afp"
        assert o.platform_detail == "perplexity/sonar"

    def test_modelo_por_omision_es_perplexity_sonar(self):
        provider, fake_http = _perplexity_provider("agent-afp-sonar")
        provider.harvest([_task("perplexity")])
        assert fake_http.calls[0]["json"]["model"] == "perplexity/sonar"
        assert fake_http.calls[0]["url"] == "https://api.perplexity.ai/v1/agent"

    def test_otro_modelo_que_el_pedido_deja_la_fila_en_error(self):
        """Si la Agent API responde con otro modelo que el pedido, la fila
        queda en error, con el modelo que respondió, y no se reintenta (no es
        ProviderError). La respuesta pagada se conserva para auditar."""
        provider, _ = _perplexity_provider("agent-afp-otro-modelo", model="perplexity/sonar")
        o = provider.harvest([_task("perplexity")])[0]
        assert o.status == "error"
        assert "openai/gpt-6-luna" in o.error_message
        assert "perplexity/sonar" in o.error_message
        assert o.platform_detail == "openai/gpt-6-luna"
        assert o.answer_text

    def test_http_error_es_provider_error_reintentable(self):
        provider, _ = _perplexity_provider("http-error-500", status_code=500)
        with pytest.raises(ProviderError, match="500"):
            provider.harvest([_task("perplexity")])

    def test_status_no_completado_es_error(self):
        data = load("perplexity", "agent-afp-sonar")
        data["status"] = "incomplete"
        provider = PerplexityApiProvider("fake-key")
        provider._http = _FakeHttpClient(_FakeHttpResponse(200, data))
        o = provider.harvest([_task("perplexity")])[0]
        assert o.status == "error" and "incomplete" in o.error_message

    def test_temperature_va_en_el_payload(self):
        provider, fake_http = _perplexity_provider("agent-afp-sonar", temperature=0.3)
        provider.harvest([_task("perplexity")])
        assert fake_http.calls[0]["json"]["temperature"] == 0.3

    def test_temperature_none_no_va_en_el_payload(self):
        provider, fake_http = _perplexity_provider("agent-afp-sonar", temperature=None)
        provider.harvest([_task("perplexity")])
        assert "temperature" not in fake_http.calls[0]["json"]

    def test_locale_cl_agrega_user_location_al_tool(self):
        provider, fake_http = _perplexity_provider("agent-afp-sonar")
        provider.harvest([_task("perplexity", locale="cl")])
        payload = fake_http.calls[0]["json"]
        assert payload["tools"] == [{"type": "web_search", "user_location": {"country": "CL"}}]
        assert payload["input"] == _task("perplexity").prompt_text

    def test_locale_none_tool_sin_ubicacion(self):
        provider, fake_http = _perplexity_provider("agent-afp-sonar")
        provider.harvest([_task("perplexity", locale="none")])
        assert fake_http.calls[0]["json"]["tools"] == [{"type": "web_search"}]

    def test_seed_no_soportado_es_rechazado(self):
        with pytest.raises(ValueError, match="seed"):
            PerplexityApiProvider("fake-key", seed=42)

    def test_no_soporta_modo_sin_busqueda(self):
        """Sin modo memoria declarado: search=False es error de config
        explícito, no una plataforma que se ignora en silencio."""
        with pytest.raises(ValueError, match="búsqueda"):
            PerplexityApiProvider("fake-key", search=False)


