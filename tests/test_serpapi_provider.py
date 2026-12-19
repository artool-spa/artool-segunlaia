"""Tests de SerpApiProvider — Experimento Lente de Audiencia (C8).

CI nunca llama a SerpApi: todo corre contra fixtures de
tests/fixtures/api/google_ai_mode/. Los `.ejemplo.json` son respuestas de
ejemplo escritas a mano con la forma del payload de SerpApi; `error` y
`vacio` son casos de error construidos (`.synthetic.json`)."""
import json
import logging
from pathlib import Path

import pytest

from segunlaia.models import HarvestTask
from segunlaia.providers.base import ProviderError
from segunlaia.providers.serpapi_provider import (
    GL_CHILE,
    HL_CHILE,
    LOCATION_CHILE,
    PLATFORM_DETAIL,
    SerpApiProvider,
    _RedactApiKeyFilter,
    _answer_from,
)

FIXTURES = Path(__file__).parent / "fixtures" / "api" / "google_ai_mode"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self) -> dict:
        return self._payload


class _FakeHttpClient:
    """Doble de httpx.Client: devuelve respuestas en cola y graba cada
    llamada (url + params) para verificar qué se envió de verdad."""

    def __init__(self, responses: list[dict], status_codes: list[int] | None = None):
        self._responses = list(responses)
        self._status_codes = status_codes or [200] * len(responses)
        self.calls: list[dict] = []

    def get(self, url: str, params: dict):
        self.calls.append({"url": url, "params": dict(params)})
        idx = len(self.calls) - 1
        return _FakeResponse(self._responses[idx], self._status_codes[idx])


def _task(**overrides) -> HarvestTask:
    base = dict(
        run_id="run-lente-spike", method="api", platform="google_ai_mode",
        locale="cl", level="brand", brand_id="btg-pactual", category_id=None,
        prompt_id="P3", prompt_text="¿Qué es BTG Pactual? Descríbela.",
        run_index=1,
    )
    base.update(overrides)
    return HarvestTask(**base)


class TestTurnoUnico:
    def test_respuesta_ok_extrae_texto_y_fuentes(self):
        """BTG Pactual con 2 referencias (references[].index es 0-based en
        el payload, pero normalize_sources asigna su propia position 1-based
        — sin relación con ese campo)."""
        fake = _FakeHttpClient([_load("single_turn_ok.ejemplo.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        task = _task()
        outcomes = provider.harvest([task])
        assert len(outcomes) == 1
        outcome = outcomes[0]
        assert outcome.status == "ok"
        assert "BTG Pactual" in outcome.answer_text
        assert len(outcome.sources) == 2
        assert outcome.sources[0] == {
            "title": "Acerca de BTG Pactual",
            "url": "https://www.btgpactual.cl/quienes-somos/",
            "domain": "btgpactual.cl",
            "position": 1,
        }
        assert outcome.platform_detail == PLATFORM_DETAIL

    def test_no_cache_y_continuable_van_siempre(self):
        fake = _FakeHttpClient([_load("single_turn_ok.ejemplo.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        provider.harvest([_task()])
        params = fake.calls[0]["params"]
        assert params["no_cache"] == "true"
        assert params["continuable"] == "true"
        assert params["engine"] == "google_ai_mode"
        assert "subsequent_request_token" not in params  # turno único, sin token de entrada

    def test_locale_cl_manda_gl_hl_location_de_chile(self):
        fake = _FakeHttpClient([_load("single_turn_ok.ejemplo.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        provider.harvest([_task(locale="cl")])
        params = fake.calls[0]["params"]
        assert params["gl"] == GL_CHILE
        assert params["hl"] == HL_CHILE
        assert params["location"] == LOCATION_CHILE

    def test_locale_none_no_manda_localizacion(self):
        fake = _FakeHttpClient([_load("single_turn_ok.ejemplo.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        provider.harvest([_task(locale="none")])
        params = fake.calls[0]["params"]
        assert "gl" not in params and "hl" not in params and "location" not in params

    def test_locale_no_soportado_es_rechazado(self):
        provider = SerpApiProvider(api_key="k", http_client=_FakeHttpClient([{}]))
        with pytest.raises(ValueError, match="locale"):
            provider.harvest([_task(locale="us")])

    def test_respuesta_vacia_es_status_empty(self):
        fake = _FakeHttpClient([_load("vacio.synthetic.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        outcome = provider.harvest([_task()])[0]
        assert outcome.status == "empty"
        assert outcome.answer_text == ""

    def test_campo_error_de_serpapi_es_status_error(self):
        fake = _FakeHttpClient([_load("error.synthetic.json")])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        outcome = provider.harvest([_task()])[0]
        assert outcome.status == "error"
        assert "API key" in outcome.error_message

    def test_http_no_200_es_provider_error_reintentable(self):
        fake = _FakeHttpClient([{"error": "boom"}], status_codes=[500])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        with pytest.raises(ProviderError):
            provider.harvest([_task()])


class TestMultiturnoA2b:
    """Verificación de localización con token (spec §5, DoD): el turno 2
    debe reenviar el subsequent_request_token del turno 1 Y conservar los
    MISMOS gl/hl/location — no recalcularlos."""

    def _conversation_tasks(self):
        turn1 = _task(
            prompt_text=("Tengo entrevista la próxima semana y quiero llegar "
                         "preparado, porque si avanza tendría que decidir si "
                         "dejo el puesto que tengo hoy."),
            brand_id="sodimac",
            arm="A2b", audience="postulante", induction_mode="implicit",
            preamble_id="A2-postulante", turn_count=2, turn_index=1,
            conversation_id="conv-sodimac-postulante-1",
        )
        turn2 = _task(
            prompt_text="¿Qué es Sodimac? Descríbela.",
            brand_id="sodimac",
            arm="A2b", audience="postulante", induction_mode="implicit",
            preamble_id="A2-postulante", turn_count=2, turn_index=2,
            conversation_id="conv-sodimac-postulante-1",
        )
        return turn1, turn2

    def _turn1_and_turn2(self):
        return (_load("conversacion_turno1_induccion.ejemplo.json"),
                _load("conversacion_turno2_respuesta.ejemplo.json"))

    def test_turno_2_reenvia_el_token_del_turno_1(self):
        turn1, turn2 = self._conversation_tasks()
        turn1_payload, turn2_payload = self._turn1_and_turn2()
        fake = _FakeHttpClient([turn1_payload, turn2_payload])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        provider.harvest([turn1, turn2])
        assert len(fake.calls) == 2
        assert "subsequent_request_token" not in fake.calls[0]["params"]
        # El token que devolvió el turno 1 reaparece tal cual en el request
        # del turno 2.
        assert (fake.calls[1]["params"]["subsequent_request_token"]
                == turn1_payload["subsequent_request_token"])

    def test_turno_2_conserva_gl_hl_location_del_turno_1_sin_recalcular(self):
        """Mismos gl/hl/location en ambos turnos: la continuación no cae a
        un default (spec §5)."""
        turn1, turn2 = self._conversation_tasks()
        turn1_payload, turn2_payload = self._turn1_and_turn2()
        fake = _FakeHttpClient([turn1_payload, turn2_payload])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        provider.harvest([turn1, turn2])
        p1, p2 = fake.calls[0]["params"], fake.calls[1]["params"]
        for key in ("gl", "hl", "location"):
            assert p1[key] == p2[key], f"{key} cambió entre turno 1 y turno 2"
        assert p1["gl"] == GL_CHILE and p1["hl"] == HL_CHILE
        assert p1["location"] == LOCATION_CHILE

    def test_turno_1_ok_queda_marcado_induction_y_excluido_del_scoring(self):
        turn1, turn2 = self._conversation_tasks()
        fake = _FakeHttpClient(list(self._turn1_and_turn2()))
        provider = SerpApiProvider(api_key="k", http_client=fake)
        outcomes = provider.harvest([turn1, turn2])
        assert outcomes[0].status == "induction"
        assert outcomes[1].status == "ok"
        assert "Sodimac" in outcomes[1].answer_text

    def test_turno_de_induccion_conserva_su_contenido(self):
        """El turno de inducción no es un simple acuse de recibo: Google AI
        Mode responde con una guía sobre la entrevista. El spec exige
        persistirlo (nunca descartarlo) aunque quede fuera del scoring."""
        turn1, turn2 = self._conversation_tasks()
        fake = _FakeHttpClient(list(self._turn1_and_turn2()))
        provider = SerpApiProvider(api_key="k", http_client=fake)
        outcomes = provider.harvest([turn1, turn2])
        assert len(outcomes[0].answer_text) > 200
        assert "entrevista" in outcomes[0].answer_text.lower()

    def test_turnos_se_procesan_en_orden_de_turn_index_no_de_llegada(self):
        """Las tareas de una conversación pueden llegar en cualquier orden
        en el batch — el provider las reordena por turn_index antes de
        llamar, para no mandar el turno 2 antes que el 1."""
        turn1, turn2 = self._conversation_tasks()
        turn1_payload, turn2_payload = self._turn1_and_turn2()
        fake = _FakeHttpClient([turn1_payload, turn2_payload])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        # turn2 primero en la lista de entrada:
        outcomes = provider.harvest([turn2, turn1])
        assert outcomes[0].status == "ok"          # turn2 (índice 0 de la lista de entrada)
        assert outcomes[1].status == "induction"    # turn1 (índice 1 de la lista de entrada)
        # y la llamada HTTP real sí respetó el orden turno1 -> turno2:
        assert fake.calls[0]["params"]["q"] == turn1.prompt_text
        assert (fake.calls[1]["params"]["subsequent_request_token"]
                == turn1_payload["subsequent_request_token"])

    def test_turno_1_con_error_no_se_enmascara_como_induction(self):
        turn1, turn2 = self._conversation_tasks()
        _turn1_payload, turn2_payload = self._turn1_and_turn2()
        fake = _FakeHttpClient([_load("error.synthetic.json"), turn2_payload])
        provider = SerpApiProvider(api_key="k", http_client=fake)
        outcomes = provider.harvest([turn1, turn2])
        assert outcomes[0].status == "error"  # nunca 'induction' si de verdad falló
        assert outcomes[0].error_message


class TestAnswerFromFallbackConListsAnidadas:
    """`_answer_from` prefiere `reconstructed_markdown` — este test fuerza el
    fallback a `text_blocks` quitándolo de una copia del ejemplo de Sodimac,
    que tiene un bloque `'list'` con un sub-`'list'` anidado («Formatos de
    tienda:» con 2 sub-ítems) — exactamente el caso que `_flatten_text_block`
    existe para tolerar."""

    def test_fallback_aplana_bloques_list_anidados(self):
        data = _load("conversacion_turno2_respuesta.ejemplo.json")
        data = dict(data)
        data["reconstructed_markdown"] = ""  # fuerza el fallback
        answer = _answer_from(data)
        assert "Sodimac" in answer
        # Item de nivel superior del bloque 'list':
        assert "Rubro: venta de materiales de construcción" in answer
        # El sub-ítem «Formatos de tienda:» trae SU PROPIO snippet Y un
        # 'list' anidado — ambos deben aparecer, no uno u otro:
        assert "Formatos de tienda:" in answer
        assert "Homecenter: tiendas pensadas para clientes particulares." in answer
        assert "Sodimac Constructor: tiendas pensadas para profesionales" in answer


class TestRedaccionApiKey:
    """Hallazgo real de producción (2026-09-12): httpx loguea a INFO
    la URL completa de cada request, y SerpApi solo documenta
    autenticación por query param — la key quedaba en texto plano en
    cualquier log. El filtro debe redactar SIN depender del nivel del
    logger (instrucción explícita del operador: "no basta si alguien sube el
    nivel")."""

    def _record(self, msg, args=()):
        return logging.LogRecord(
            name="httpx", level=logging.INFO, pathname=__file__, lineno=1,
            msg=msg, args=args, exc_info=None,
        )

    def test_redacta_cuando_el_arg_es_un_string_plano(self):
        f = _RedactApiKeyFilter()
        record = self._record(
            "HTTP Request: %s %s",
            ("GET", "https://serpapi.com/search?engine=google_ai_mode&api_key=SECRET123&q=x"),
        )
        f.filter(record)
        rendered = record.getMessage()
        assert "SECRET123" not in rendered
        assert "api_key=***REDACTED***" in rendered

    def test_redacta_cuando_el_arg_es_un_objeto_url_no_string(self):
        """El caso REAL de httpx: `request.url` es un `httpx.URL`, no un
        str — un filtro que solo mirara `isinstance(arg, str)` no lo
        agarraría (confirmado leyendo el código fuente de httpx 0.28.1:
        `logger.info('HTTP Request: %s %s ...', request.method,
        request.url, ...)`)."""

        class _FakeURL:
            def __str__(self):
                return "https://serpapi.com/search?api_key=SUPERSECRETO&q=x"

        f = _RedactApiKeyFilter()
        record = self._record("HTTP Request: %s %s", ("GET", _FakeURL()))
        f.filter(record)
        rendered = record.getMessage()
        assert "SUPERSECRETO" not in rendered
        assert "api_key=***REDACTED***" in rendered

    def test_no_toca_records_sin_api_key(self):
        f = _RedactApiKeyFilter()
        record = self._record("HTTP Request: %s %s", ("GET", "https://example.com/x?q=1"))
        f.filter(record)
        assert record.getMessage() == "HTTP Request: GET https://example.com/x?q=1"

    def test_filter_siempre_devuelve_true_nunca_bloquea_el_log(self):
        """El filtro REDACTA, no SUPRIME — nunca debe devolver False (eso
        haría desaparecer logs legítimos, no es el objetivo)."""
        f = _RedactApiKeyFilter()
        record = self._record("HTTP Request: %s", ("con api_key=x",))
        assert f.filter(record) is True

    def test_instalado_en_los_loggers_httpx_httpcore_y_httpx2_al_importar(self):
        """El módulo se instala como efecto de import (ver
        _install_api_key_redaction) — verificado importando el módulo real
        (ya sucedió al principio de este archivo de test). httpx2: el SDK
        de OpenAI (3.6.0) lo usa como transporte interno (hallazgo real,
        2026-09-12, ver segunlaia/watchdog.py) — mismo nombre de logger
        plano que httpx, confirmado contra el paquete instalado."""
        for name in ("httpx", "httpcore", "httpx2"):
            logger = logging.getLogger(name)
            assert any(isinstance(f, _RedactApiKeyFilter) for f in logger.filters), (
                f"falta el filtro de redacción en el logger {name!r}"
            )

    def test_integracion_con_httpx2_url_real_y_logger_real(self, caplog):
        """httpx2 es el transporte real del SDK de OpenAI en este proyecto
        (no un supuesto) — mismo test de integración que para httpx, pero
        contra el paquete httpx2 instalado de verdad."""
        import httpx2

        url = httpx2.URL(
            "https://example.com/x",
            params={"api_key": "OTRA-LLAVE-REAL", "q": "y"},
        )
        logger = logging.getLogger("httpx2")
        with caplog.at_level(logging.INFO, logger="httpx2"):
            logger.info('HTTP Request: %s %s "%s %d %s"',
                        "GET", url, "HTTP/1.1", 200, "OK")
        assert "OTRA-LLAVE-REAL" not in caplog.text
        assert "api_key=***REDACTED***" in caplog.text

    def test_integracion_con_httpx_url_real_y_logger_real(self, caplog):
        """Sin dobles: `httpx.URL` real (no un fake que simula su
        __str__), logger 'httpx' real (el mismo que instala
        _install_api_key_redaction), pasando por caplog (un handler real
        de logging, no una llamada directa a .filter()). Reproduce
        exactamente la línea de httpx 0.28.1 que causó el hallazgo real."""
        import httpx

        url = httpx.URL(
            "https://serpapi.com/search",
            params={"engine": "google_ai_mode", "api_key": "LLAVE-REAL-DE-VERDAD", "q": "x"},
        )
        logger = logging.getLogger("httpx")
        with caplog.at_level(logging.INFO, logger="httpx"):
            logger.info('HTTP Request: %s %s "%s %d %s"',
                        "GET", url, "HTTP/1.1", 200, "OK")
        assert "LLAVE-REAL-DE-VERDAD" not in caplog.text
        assert "api_key=***REDACTED***" in caplog.text

    def test_instalar_dos_veces_no_duplica_el_filtro(self):
        from segunlaia.providers.serpapi_provider import _install_api_key_redaction

        _install_api_key_redaction()
        _install_api_key_redaction()
        count = sum(
            1 for f in logging.getLogger("httpx").filters
            if isinstance(f, _RedactApiKeyFilter)
        )
        assert count == 1


class TestAnswerFromSinFuentesYConTarjetas:
    """Ejemplo de una respuesta 1.1 de clínicas con 4 tarjetas de lugar sin
    título (3 con «Sitio web») y bloque de fuentes
    (`tarjetas_de_lugar_clinicas.ejemplo.json`). `answer_text` se guarda sin
    el bloque de fuentes (ya viajan en `sources`) y con el link real de cada
    tarjeta, que es el único rastro de su marca."""

    def test_no_guarda_el_bloque_de_fuentes(self):
        data = _load("tarjetas_de_lugar_clinicas.ejemplo.json")
        answer = _answer_from(data)
        assert "### References" not in answer
        assert "Una de las redes de salud" in answer
        assert answer.endswith("¿Requieres detalles sobre convenios con Isapres?")

    def test_guarda_el_dominio_de_cada_tarjeta(self):
        data = _load("tarjetas_de_lugar_clinicas.ejemplo.json")
        answer = _answer_from(data)
        assert "[Sitio web](http://www.clinicauandes.cl/)" in answer
        assert "[Sitio web](https://www.clinicaalemana.cl/)" in answer
        assert answer.count("[Sitio web](") == 3
        assert "google.com/goto" not in answer.split("### References")[0]

    def test_el_cuerpo_antes_de_la_primera_tarjeta_no_cambia(self):
        data = _load("tarjetas_de_lugar_clinicas.ejemplo.json")
        md = data["reconstructed_markdown"].strip()
        answer = _answer_from(data)
        i = md.index("[Sitio web](")
        assert answer[:i] == md[:i]

    def test_las_fuentes_siguen_en_sources(self):
        provider = SerpApiProvider(api_key="k", http_client=_FakeHttpClient(
            [_load("tarjetas_de_lugar_clinicas.ejemplo.json")]))
        (out,) = provider.harvest([_task(level="category", brand_id=None,
                                         category_id="clinicas")])
        assert out.status == "ok"
        assert len(out.sources) == 3
        assert "### References" not in out.answer_text

    def test_sin_tarjetas_ni_fuentes_es_el_markdown(self):
        data = _load("single_turn_ok.ejemplo.json")
        md = data["reconstructed_markdown"].strip()
        corte = md.rfind("\n### References\n")
        assert _answer_from(data) == (md if corte < 0 else md[:corte].rstrip())


class TestFuentesTrasElRedirectorGoto:
    """Ejemplo con el formato de noviembre de 2026
    (`goto_redirector.ejemplo.json`): `references[].link` llega como
    redirector de Google (`/goto?url=<token cifrado>`) o como ficha de lugar
    (`/searchviewer/`), y el sitio citado solo aparece en el ícono
    (`source_icon`, `faviconV2?url=<sitio>`).

    Sin esta regla, todas las fuentes quedaban con `domain='google.com'`: un
    solo dominio para la superficie entera, el mismo defecto que
    `redirectores.py` documenta para Gemini."""

    DOMINIOS_ESPERADOS = [
        "ejemplo.org",           # goto, ícono https://www.ejemplo.org
        "clinicasdechile.cl",    # goto, ícono https://www.clinicasdechile.cl
        "",                      # goto (X): ícono en línea de serpapi.com, sin sitio
        "google.com",            # searchviewer: ficha de lugar de Google
        "redsalud.cl",           # goto, ícono https://www.redsalud.cl
    ]

    def _sources(self):
        from segunlaia.providers.serpapi_provider import _sources_from
        return _sources_from(_load("goto_redirector.ejemplo.json"))

    def test_el_dominio_sale_del_icono_y_no_del_redirector(self):
        dominios = [s["domain"] for s in self._sources()]
        assert dominios == self.DOMINIOS_ESPERADOS, (
            "el dominio de una fuente que llega por /goto debe salir del "
            "ícono (`source_icon`), no del host del redirector")

    def test_ninguna_fuente_por_goto_queda_con_el_host_de_google(self):
        """La regla del equipo, por ausencia y en su propio test: una fuente que
        viene por redirector nunca se registra como google.com. Si no hay
        de dónde sacar el dominio, queda vacío (desconocido) y se ve."""
        goto = [s for s in self._sources()
                if s["url"].startswith("https://www.google.com/goto?")]
        assert len(goto) == 4, "la fixture trae 4 fuentes por /goto"
        assert all(s["domain"] != "google.com" for s in goto)

    def test_sin_icono_utilizable_el_dominio_queda_vacio_no_inventado(self):
        x = self._sources()[2]
        assert x["title"].endswith("- X")
        assert x["domain"] == "", (
            "el ícono de X es una imagen en línea de serpapi.com y el token "
            "del goto está cifrado: no hay dominio que tomar, y uno vacío "
            "es honesto")

    def test_la_url_se_guarda_tal_como_vino(self):
        """`sources[].url` sigue siendo el redirector: la resolución a la
        página exacta es un paso posterior y opcional (`urls_resueltas`),
        y la vista de fuentes (C12) la une por esta URL."""
        crudo = _load("goto_redirector.ejemplo.json")["references"]
        assert [s["url"] for s in self._sources()] == [r["link"] for r in crudo]

    def test_el_crudo_se_guarda_completo(self):
        data = _load("goto_redirector.ejemplo.json")
        provider = SerpApiProvider(api_key="k", http_client=_FakeHttpClient([data]))
        (out,) = provider.harvest([_task(level="category", brand_id=None,
                                         category_id="clinicas")])
        assert json.loads(out.raw_item) == data
        assert [s["domain"] for s in out.sources] == self.DOMINIOS_ESPERADOS

    def test_las_fuentes_con_link_directo_no_cambian(self):
        """Las respuestas con links directos (el formato anterior, mismo
        formato de `source_icon`) conservan el dominio de su URL: la regla
        del ícono solo se aplica a lo que viene por /goto."""
        from segunlaia.providers.serpapi_provider import _sources_from
        from segunlaia.redirectores import dominio_de_url
        for nombre in ("single_turn_ok.ejemplo.json",
                       "conversacion_turno2_respuesta.ejemplo.json",
                       "tarjetas_de_lugar_clinicas.ejemplo.json"):
            data = _load(nombre)
            refs = data.get("references") or []
            assert refs, nombre
            assert [s["domain"] for s in _sources_from(data)] == [
                dominio_de_url(r["link"]) for r in refs], nombre


class TestFuentesPorTranslate:
    def test_el_dominio_de_un_link_de_translate_sale_del_icono(self):
        """Una de las 201 fuentes reales de septiembre (alpha-v1-20260919,
        response_id 003b5249…ae9c, referencia 3)."""
        from segunlaia.providers.serpapi_provider import _sources_from
        ref = {
            "title": "Las empresas chinas BYD y Tsingshan cancelan sus planes ...",
            "link": ("https://translate.google.com/translate?u=https://www.reuters"
                     ".com/markets/commodities/chinas-byd-tsingshan-scrap-plans-"
                     "chile-lithium-plants-newspaper-reports-2025-05-07/&hl=es&sl="
                     "en&tl=es&client=sge"),
            "source_icon": ("https://encrypted-tbn2.gstatic.com/faviconV2?url=https"
                            "://www.reuters.com&client=AIM&size=128&type=FAVICON"
                            "&fallback_opts=TYPE,SIZE,URL"),
        }
        (s,) = _sources_from({"references": [ref]})
        assert s["domain"] == "reuters.com"
        assert s["url"] == ref["link"], "la URL se guarda tal como vino"
