"""Jueces P6 síncronos: red simulada en `polaridad_batch._http`, estado en la
carpeta de `rejuicio_p6`, reanudación sin pagar dos veces y tope por costo
real."""
from __future__ import annotations

import json

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_batch as PB
from segunlaia.scoring import rejuicio_p6 as R
from scripts import jueces_p6_sincrono as J
from scripts import polaridad_piloto
from scripts import rejuicio_p6 as S

from tests.scoring.test_rejuicio_p6 import MATCHER, armado


def _salida(n, reactivo):
    if reactivo == "1.3":
        items = [{"i": i, "polaridad": "positivo", "no_es_la_marca": False,
                  "aspectos_positivos": [], "aspectos_negativos": []}
                 for i in range(1, n + 1)]
    else:
        et = "considerar" if reactivo == "1.4" else "recomendada"
        items = [{"i": i, "etiqueta": et, "aspectos_positivos": [],
                  "aspectos_negativos": []} for i in range(1, n + 1)]
    return json.dumps({"menciones": items})


@pytest.fixture
def carpeta(tmp_path, monkeypatch):
    a = armado()
    R.agregar_jsonl(tmp_path / "casos.jsonl", [R.caso_a_dict(x) for x in a.casos])
    (tmp_path / "meta.json").write_text(json.dumps(
        {"matcher_version": MATCHER.matcher_version,
         "prompt_sha": P.PROMPT_SHA_P6}))
    monkeypatch.setattr(polaridad_piloto, "secreto", lambda nombre: "k")
    return tmp_path, {c.response_id: c for c in a.casos}


def _red(casos, llamadas, falla=()):
    """Simula los tres proveedores; cuenta las llamadas por (url, rid)."""
    def http(metodo, url, headers, cuerpo=None, **k):
        if "openai" in url:
            texto = cuerpo["messages"][1]["content"]
        elif "anthropic" in url:
            texto = cuerpo["messages"][0]["content"]
        else:
            texto = cuerpo["contents"][0]["parts"][0]["text"]
        caso = next(c for c in casos.values()
                    if P.mensaje_usuario_p6(c) == texto)
        prov = ("openai" if "openai" in url else
                "anthropic" if "anthropic" in url else "google")
        llamadas.append((prov, caso.response_id))
        if (prov, caso.response_id) in falla:
            return 500, "caído"
        n = len(R.orden(caso))
        s = _salida(n, caso.reactivo_id)
        if prov == "openai":
            return 200, {"choices": [{"message": {"content": s}}],
                         "usage": {"prompt_tokens": 1000,
                                   "completion_tokens": 100},
                         "model": "gpt-6-luna"}
        if prov == "anthropic":
            return 200, {"content": [{"type": "text", "text": s}],
                         "usage": {"input_tokens": 1000, "output_tokens": 100},
                         "model": "claude-opus-5-5"}
        return 200, {"candidates": [{"content": {"parts": [
            {"text": "pienso", "thought": True}, {"text": s}]}}],
            "usageMetadata": {"promptTokenCount": 1000,
                              "candidatesTokenCount": 60,
                              "thoughtsTokenCount": 40},
            "modelVersion": "gemini-3.8-flash"}
    return http


def _args(c, tope=30.0, extra=()):
    return ["--carpeta", str(c), "--matcher-version", MATCHER.matcher_version,
            "--tope-usd", str(tope), "--hilos", "2", *extra]


def test_juzga_todo_y_deja_el_estado_de_rejuicio(carpeta, monkeypatch):
    c, casos = carpeta
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas))
    assert J.main(_args(c, extra=["--ejecutar"])) == 0
    est = R.estado(c)
    assert len(est.hechos) == 3 * len(casos) and not est.errores
    assert len(llamadas) == 3 * len(casos)
    # el costo real es el SÍNCRONO (precio de lista), no el de lote
    pag = J.leer_sincrono(c).values()
    opus = next(x for x in pag if x["juez"] == "opus")
    assert opus["costo_usd_sincrono"] == pytest.approx(
        1000 / 1e6 * 4.0 + 100 / 1e6 * 20.0)
    # gemini: se salta la parte de razonamiento y cuenta sus tokens
    flash = next(x for x in pag if x["juez"] == "flash")
    assert flash["uso"] == {"in": 1000, "out": 100}
    assert json.loads(flash["contenido"])["menciones"]
    # las decisiones salen igual que con el lote
    assert R.decisiones(list(casos.values()), R.leer_jsonl(c / "resultados.jsonl"))


def test_reanudar_no_paga_dos_veces(carpeta, monkeypatch):
    c, casos = carpeta
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas))
    J.main(_args(c, extra=["--ejecutar"]))
    antes = len(llamadas)
    assert J.main(_args(c, extra=["--ejecutar"])) == 0
    assert len(llamadas) == antes


def test_un_tramo_cortado_se_completa_sin_repetir_lo_pagado(carpeta, monkeypatch):
    c, casos = carpeta
    # Simula un corte: intento registrado y una de las salidas ya pagada.
    caso = sorted(casos.values(), key=lambda x: x.response_id)[0]
    R.agregar_jsonl(c / "lotes.jsonl", [{
        "evento": "intento", "lote": "L1", "juez": "luna",
        "proveedor": "openai", "modelo": "gpt-6-luna",
        "prompt_sha": P.PROMPT_SHA_P6,
        "response_ids": sorted(casos), "estimado_usd": 0.0, "en": "t"}])
    R.agregar_jsonl(c / J.ARCHIVO, [{
        "lote": "L1", "juez": "luna", "response_id": caso.response_id,
        "contenido": _salida(len(R.orden(caso)), caso.reactivo_id),
        "uso": {"in": 1, "out": 1}, "modelo_efectivo": "gpt-6-luna",
        "error": None, "costo_usd_sincrono": 0.0, "en": "t"}])
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas))
    assert J.main(_args(c, extra=["--ejecutar"])) == 0
    assert ("openai", caso.response_id) not in llamadas
    assert len(R.estado(c).hechos) == 3 * len(casos)


def test_el_tope_corta_antes_de_llamar(carpeta, monkeypatch):
    c, casos = carpeta
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas))
    assert J.main(_args(c, tope=0.0000001, extra=["--ejecutar"])) == 2
    assert llamadas == []


def test_un_error_http_se_reintenta_y_no_se_cuenta_como_juicio(carpeta, monkeypatch):
    c, casos = carpeta
    rid = sorted(casos)[0]
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas,
                                          falla={("anthropic", rid)}))
    J.main(_args(c, extra=["--ejecutar"]))
    est = R.estado(c)
    assert ("opus", rid) not in est.hechos
    assert est.errores[("opus", rid)] == R.MAX_INTENTOS
    assert llamadas.count(("anthropic", rid)) == R.MAX_INTENTOS


def test_seco_no_llama(carpeta, monkeypatch):
    c, casos = carpeta
    llamadas = []
    monkeypatch.setattr(PB, "_http", _red(casos, llamadas))
    assert J.main(_args(c)) == 0
    assert llamadas == [] and not (c / J.ARCHIVO).exists()
