"""Cliente de Message Batches con un doble (nunca llama a la API)."""
import re
from types import SimpleNamespace as NS

import pytest

from apoyo_cualitativa import item_modelo, salida, respuestas_de_ejemplo, una  # noqa: F401
from segunlaia.cualitativa import esquema, lote, prompt, version

V = "xc1-abcdefabcdef"


class _Batches:
    def __init__(self, lotes=None, resultados=None):
        self.creados = []
        self.lotes = lotes or []
        self.resultados = resultados or {}

    def create(self, requests):
        self.creados.append(requests)
        return NS(id=f"lote{len(self.creados)}")

    def list(self, limit=100):
        return list(self.lotes)

    def retrieve(self, lid):
        return next(x for x in self.lotes if x.id == lid)

    def results(self, lid):
        # como el SDK: un lote sin `results_url` levanta en vez de devolver vacío
        lt = next((x for x in self.lotes if x.id == lid), None)
        if lt is not None and not getattr(lt, "results_url", None):
            import anthropic
            raise anthropic.AnthropicError(
                f"No `results_url` for the given batch; Has it finished processing? {lt.processing_status}")
        return iter(self.resultados.get(lid, []))


def _lt(lid, estado="ended", url="https://api/resultados"):
    return NS(id=lid, processing_status=estado, results_url=url if estado == "ended" else None)


def _cliente(**k):
    return NS(messages=NS(batches=_Batches(**k)))


def _ok(cid, texto, stop="end_turn"):
    usage = NS(input_tokens=100, output_tokens=50, cache_creation_input_tokens=0,
               cache_read_input_tokens=2000, cache_creation=None)
    msg = NS(content=[NS(type="text", text=texto)], stop_reason=stop,
             model="claude-sonnet-5-5", usage=usage, stop_details=None)
    return NS(custom_id=cid, result=NS(type="succeeded", message=msg))


def test_custom_id_cabe_en_el_patron_de_la_api():
    cid = lote.custom_id("a" * 64, V)
    assert re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", cid) and len(cid) == 61
    assert lote.es_de_la_version(cid, V)
    assert not lote.es_de_la_version(cid, "xc1-000000000000")


def test_parametros_de_la_peticion(una):
    r = una("3.1")
    p = lote.parametros(r, "Banco de Chile", ["Banchile"])
    assert p["model"] == "claude-sonnet-5-5"
    assert p["system"][0]["text"] == prompt.SISTEMA
    assert p["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": version.CACHE_TTL}
    assert p["output_config"]["format"] == {"type": "json_schema", "schema": esquema.ESQUEMA}
    assert p["thinking"] == version.PARAMETROS["thinking"]
    assert r.answer_text in p["messages"][0]["content"]  # completa, sin recortar
    assert "Sección: episodio" in p["messages"][0]["content"]
    assert "sin búsqueda web" in p["messages"][0]["content"]


def test_el_prefijo_de_sistema_no_varia_entre_peticiones(respuestas_de_ejemplo):
    ps = [lote.parametros(r, "Banco de Chile", []) for r in respuestas_de_ejemplo]
    assert len({repr(p["system"]) for p in ps}) == 1
    assert len({repr(p["output_config"]) for p in ps}) == 1
    assert len(prompt.SISTEMA) > 2048  # sobre el mínimo cacheable (512 tokens)


def test_peticiones_repetidas_levantan(una):
    r = una("2.2")
    with pytest.raises(ValueError):
        lote.peticiones([r, r], {r.brand_id: ("Banco de Chile", [])}, V)


def test_despachar_parte_en_lotes(monkeypatch):
    monkeypatch.setattr(lote, "MAX_PETICIONES_LOTE", 2)
    c = _cliente()
    assert lote.despachar(c, [{"custom_id": str(i)} for i in range(5)]) == ["lote1", "lote2", "lote3"]
    assert [len(x) for x in c.messages.batches.creados] == [2, 2, 1]


def test_recoger_ignora_otra_version_y_lo_ya_escrito(una):
    r, otra = una("2.2", "gemini"), una("2.2", "perplexity")
    cid = lote.custom_id(r.response_id, V)
    res = [_ok(cid, salida(item_modelo(seccion="atributo", tema="precio", signo="-", valor="x", cita="y"))),
           _ok(lote.custom_id(r.response_id, "xc1-000000000000"), "{}"),
           _ok(lote.custom_id(otra.response_id, V), "{}")]
    c = _cliente(lotes=[_lt("L")], resultados={"L": res})
    pares = list(lote.recoger(c, "L", {cid: r}, V))
    assert len(pares) == 1 and pares[0][0] is r
    rr = pares[0][1]
    assert rr.tipo == "succeeded" and rr.lote_id == "L" and rr.tokens_cache_lectura == 2000
    assert rr.costo_usd == pytest.approx((100 * 2 + 50 * 10 + 2000 * 0.2) * 0.5e-6)


def test_recoger_un_lote_sin_terminar_levanta():
    c = _cliente(lotes=[_lt("L", "in_progress")])
    with pytest.raises(RuntimeError):
        list(lote.recoger(c, "L", {}, V))


def test_resultado_de_error_y_rechazo():
    err = NS(custom_id="x", result=NS(type="errored", error=NS(type="error", error=NS(message="overloaded"))))
    r = lote.resultado(err, "L")
    assert r.tipo == "errored" and "overloaded" in r.detalle and r.costo_usd is None
    rech = _ok("x", "", stop="refusal")
    rech.result.message.stop_details = NS(category="cyber")
    r2 = lote.resultado(rech, "L")
    assert r2.stop_reason == "refusal" and r2.detalle == "refusal: cyber"


def test_ttl_escrito_se_lee_del_desglose():
    u = NS(cache_creation=NS(ephemeral_1h_input_tokens=5, ephemeral_5m_input_tokens=0))
    assert lote._ttl_escrito(u) == "1h"
    assert lote._ttl_escrito(NS(cache_creation=None)) == "5m"


def test_bloqueos_de_despacho():
    cid = lote.custom_id("b" * 64, V)
    en_curso = _cliente(lotes=[_lt("A", "in_progress")])
    assert "A" in lote.bloqueos_de_despacho(en_curso, V, {cid})[0]
    sin_recoger = _cliente(lotes=[_lt("B")],
                           resultados={"B": [_ok(cid, "{}")]})
    assert "B" in lote.bloqueos_de_despacho(sin_recoger, V, {cid})[0]
    ajeno = _cliente(lotes=[_lt("C")],
                     resultados={"C": [_ok(lote.custom_id("b" * 64, "xc1-000000000000"), "{}")]})
    assert lote.bloqueos_de_despacho(ajeno, V, {cid}) == []


def test_lotes_de_la_version():
    cid = lote.custom_id("c" * 64, V)
    c = _cliente(lotes=[_lt("A"), _lt("B"), _lt("C", "in_progress"), _lt("D", url=None)],
                 resultados={"A": [_ok(cid, "{}")], "B": [_ok("otro_000000000000", "{}")]})
    assert lote.lotes_de_la_version(c, V) == ["A"]


def test_lote_terminado_sin_resultados_no_rompe_la_guardia():
    """Reproduce la caída del primer despacho del piloto: lotes de más de 29
    días terminan sin `results_url` y el SDK levanta al pedir resultados."""
    cid = lote.custom_id("d" * 64, V)
    c = _cliente(lotes=[_lt("viejo", url=None), _lt("E")], resultados={"E": []})
    assert lote.bloqueos_de_despacho(c, V, {cid}) == []
    assert lote.lotes_de_la_version(c, V) == []


def _404():
    import anthropic
    import httpx
    req = httpx.Request("GET", "https://api/resultados")
    return anthropic.NotFoundError(
        "has no available results", response=httpx.Response(404, request=req), body=None)


class _BatchesVencido(_Batches):
    """Como la API real con un lote de más de 29 días: conserva `results_url`
    pero `results` levanta 404 «has no available results»."""
    def results(self, lid):
        raise _404()


def test_lote_con_url_pero_resultados_vencidos_no_rompe_la_guardia():
    cid = lote.custom_id("e" * 64, V)
    c = NS(messages=NS(batches=_BatchesVencido(lotes=[_lt("vencido")])))
    assert lote.bloqueos_de_despacho(c, V, {cid}) == []
    assert lote.lotes_de_la_version(c, V) == []


def test_otros_errores_de_la_api_no_se_ocultan():
    """Un 500 o un corte de red no son «vencido»: tragárselos dejaría despachar
    peticiones que quizá ya se pagaron."""
    import anthropic
    import httpx

    class _Caido(_Batches):
        def results(self, lid):
            raise anthropic.APIConnectionError(request=httpx.Request("GET", "https://api"))
    c = NS(messages=NS(batches=_Caido(lotes=[_lt("A")])))
    with pytest.raises(anthropic.APIConnectionError):
        lote.bloqueos_de_despacho(c, V, set())


def test_recoger_un_lote_sin_resultados_lo_dice():
    c = _cliente(lotes=[_lt("viejo", url=None)])
    with pytest.raises(RuntimeError, match="sin resultados"):
        list(lote.recoger(c, "viejo", {}, V))


def test_lote_en_curso_ignorado_explicitamente_no_bloquea():
    c = _cliente(lotes=[_lt("D3", "in_progress"), _lt("otro", "canceling")])
    razones = lote.bloqueos_de_despacho(c, V, set(), frozenset({"D3"}))
    assert razones == ["el lote otro está canceling"]


def test_resultado_ya_recogido_no_bloquea_pero_el_no_recogido_si():
    a, b = lote.custom_id("a" * 64, V), lote.custom_id("b" * 64, V)
    c = _cliente(lotes=[_lt("L")], resultados={"L": [_ok(a, "{}"), _ok(b, "{}")]})
    assert lote.bloqueos_de_despacho(c, V, {a}, recogidos={a}) == []
    r = lote.bloqueos_de_despacho(c, V, {a, b}, recogidos={a})
    assert len(r) == 1 and "ya trae 1 de estas" in r[0]
