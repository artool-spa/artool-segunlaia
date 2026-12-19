"""`scripts/extractor_cualitativo.py` con dobles: el seco nunca gasta ni
escribe, el despacho respeta el tope y no paga dos veces."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from apoyo_cualitativa import N_RESPUESTAS, respuestas_de_ejemplo  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("extractor_cualitativo",
                                               RAIZ / "scripts" / "extractor_cualitativo.py")
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)


class _Anthropic:
    def __init__(self, lotes=()):
        self.creados = []
        lotes = list(lotes)
        b = NS(create=lambda requests: (self.creados.append(requests), NS(id="L1"))[1],
               list=lambda limit=100: lotes, results=lambda lid: iter([]),
               retrieve=lambda lid: NS(processing_status="ended", results_url="u"))
        self.messages = NS(batches=b, count_tokens=lambda **k: NS(input_tokens=1000))


@pytest.fixture
def entorno(monkeypatch, respuestas_de_ejemplo, tmp_path):
    escritos = []
    ant = _Anthropic()
    monkeypatch.setattr(E, "cliente_bq", lambda: object())
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    monkeypatch.setattr(E.XB, "tabla_existe", lambda c, t: True)
    monkeypatch.setattr(E.XB, "seleccionar", lambda c, **k: list(respuestas_de_ejemplo))
    monkeypatch.setattr(E.XB, "escribir", lambda *a, **k: escritos.append(a + (k,)) or 0)
    monkeypatch.setattr(E.XB, "recogidas", lambda c, **k: set())
    monkeypatch.setattr(E, "salida_medida", lambda *a: {})
    monkeypatch.setattr(E, "aciertos_medidos", lambda *a: None)
    monkeypatch.setattr(E, "REGISTRO_DIR", tmp_path)
    return NS(ant=ant, escritos=escritos, tmp=tmp_path)


BASE = ["--run-id", "alpha-v1-20260919", "--categorias", "banca", "--imprimir", "0"]


def test_seco_no_gasta_ni_escribe(entorno, capsys):
    assert E.main(BASE) == 0
    assert entorno.ant.creados == [] and entorno.escritos == []
    out = capsys.readouterr().out
    assert "--seco: no se llamó al modelo" in out and f"respuestas pendientes: {N_RESPUESTAS}" in out


def test_seco_con_conteo_usa_la_api_de_conteo_y_no_despacha(entorno, capsys):
    assert E.main(BASE + ["--contar-tokens", "4"]) == 0
    assert entorno.ant.creados == []
    assert "medidos con la API de conteo" in capsys.readouterr().out


def test_despachar_exige_tope():
    with pytest.raises(SystemExit) as e:
        E.main(BASE + ["--despachar"])
    assert e.value.code == 2


def test_tope_superado_aborta_sin_despachar(entorno):
    assert E.main(BASE + ["--despachar", "--tope-usd", "0.0001"]) == 3
    assert entorno.ant.creados == []


def test_lote_en_curso_bloquea_el_despacho(entorno, monkeypatch):
    ant = _Anthropic(lotes=[NS(id="X", processing_status="in_progress")])
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    assert E.main(BASE + ["--despachar", "--tope-usd", "100"]) == 4
    assert ant.creados == []


def test_despacho_registra_el_lote(entorno):
    assert E.main(BASE + ["--despachar", "--tope-usd", "100"]) == 0
    assert len(entorno.ant.creados) == 1 and len(entorno.ant.creados[0]) == N_RESPUESTAS
    assert '"lote_id": "L1"' in (entorno.tmp / "lotes.jsonl").read_text()


def test_recoger_sin_tabla_no_escribe(entorno, monkeypatch):
    monkeypatch.setattr(E.XB, "tabla_existe", lambda c, t: False)
    assert E.main(BASE + ["--recoger"]) == 2
    assert entorno.escritos == []


def test_reintentar_saca_el_estado_de_los_pagados(entorno, monkeypatch, respuestas_de_ejemplo):
    vistos = {}
    monkeypatch.setattr(E.XB, "seleccionar",
                        lambda c, **k: vistos.update(k) or list(respuestas_de_ejemplo))
    E.main(BASE + ["--reintentar", "truncada"])
    assert vistos["pagados"] == {"ok", "invalida", "rechazada"}


def test_recoger_escribe_items_antes_que_respuestas(entorno, monkeypatch, respuestas_de_ejemplo):
    from segunlaia.cualitativa import version
    r = respuestas_de_ejemplo[2]  # 2.2
    v = version.extractor_version()
    cid = E.lote.custom_id(r.response_id, v)
    frag = r.answer_text[10:60].strip()
    texto = ('{"items": [{"seccion": "atributo", "campo": null, "tema": "precio", "tema_libre": null, '
             '"signo": "-", "valor": "x", "clave": null, "organismo": null, "anio": null, "monto": null, '
             '"sujeto": null, "sujeto_nombre": null, "cita": ' + __import__("json").dumps(frag) + '}]}')
    usage = NS(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0,
               cache_read_input_tokens=0, cache_creation=None)
    res = NS(custom_id=cid, result=NS(type="succeeded", message=NS(
        content=[NS(type="text", text=texto)], stop_reason="end_turn", model="m", usage=usage)))
    ant = _Anthropic(lotes=[NS(id="L", processing_status="ended", results_url="u")])
    ant.messages.batches.results = lambda lid: iter([res])
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    assert E.main(BASE + ["--recoger"]) == 0
    tablas = [a[1] for a in entorno.escritos]
    assert tablas == [E.XB.T_ITEMS, E.XB.T_RESPUESTAS]
    assert entorno.escritos[0][2][0]["verificacion"] == "exacta"


def test_ignorar_lote_permite_despachar_con_un_lote_ajeno_en_curso(entorno, monkeypatch):
    ant = _Anthropic(lotes=[NS(id="D3", processing_status="in_progress", results_url=None)])
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    assert E.main(BASE + ["--despachar", "--tope-usd", "100", "--ignorar-lote", "D3"]) == 0
    assert len(ant.creados) == 1


def test_seco_muestra_el_escenario_con_aciertos_medidos(entorno, monkeypatch, capsys):
    monkeypatch.setattr(E, "aciertos_medidos", lambda *a: 0.9989)
    assert E.main(BASE) == 0
    out = capsys.readouterr().out
    assert "medido 99.9%" in out and "con los aciertos de caché medidos" in out


# ── Vía síncrona (--despachar --sincrono) ─────────────────────────────────


def _mensaje(texto, mid="msg_1"):
    usage = NS(input_tokens=1000, output_tokens=1000, cache_creation_input_tokens=0,
               cache_read_input_tokens=0, cache_creation=None)
    return NS(id=mid, content=[NS(type="text", text=texto)], stop_reason="end_turn",
              model="m", usage=usage)


def _con_create(ant, fn):
    llamadas = []

    def create(**params):
        llamadas.append(params)
        return fn(params)
    ant.messages.create = create
    return llamadas


def test_sincrono_va_con_despachar():
    with pytest.raises(SystemExit) as e:
        E.main(BASE + ["--sincrono"])
    assert e.value.code == 2


def test_sincrono_llama_una_vez_por_respuesta_y_escribe_items_antes(entorno, respuestas_de_ejemplo):
    import json
    frags = {r.response_id: r.answer_text[10:60].strip() for r in respuestas_de_ejemplo}
    por_msg = {}

    def fn(params):
        contenido = params["messages"][0]["content"]
        rid = next(k for k, f in frags.items() if f in contenido)
        item = {"seccion": "atributo", "campo": None, "tema": "precio", "tema_libre": None,
                "signo": "-", "valor": "x", "clave": None, "organismo": None, "anio": None,
                "monto": None, "sujeto": None, "sujeto_nombre": None, "cita": frags[rid]}
        por_msg[rid] = f"msg_{rid[:6]}"
        return _mensaje(json.dumps({"items": [item]}), por_msg[rid])
    llamadas = _con_create(entorno.ant, fn)
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100", "--tanda", "100"]) == 0
    assert len(llamadas) == N_RESPUESTAS and entorno.ant.creados == []
    assert [a[1] for a in entorno.escritos] == [E.XB.T_ITEMS, E.XB.T_RESPUESTAS]
    filas_r = entorno.escritos[1][2]
    assert len(filas_r) == N_RESPUESTAS
    # 1000 de entrada y 1000 de salida a tarifa completa: 0,002 + 0,010
    assert all(abs(f["costo_usd"] - 0.012) < 1e-9 for f in filas_r)
    assert {f["lote_id"] for f in filas_r} == {"sincrono:" + m for m in por_msg.values()}
    assert '"evento": "sincrono"' in (entorno.tmp / "lotes.jsonl").read_text()


def test_sincrono_escribe_por_tandas(entorno):
    _con_create(entorno.ant, lambda p: _mensaje('{"items": []}'))
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100", "--tanda", "3"]) == 0
    respuestas = [a[2] for a in entorno.escritos if a[1] == E.XB.T_RESPUESTAS]
    assert N_RESPUESTAS == 7  # el ejemplo trae 7: dos tandas llenas y una de 1
    assert [len(x) for x in respuestas] == [3, 3, 1]


def test_sincrono_un_error_de_la_api_queda_como_fila_error(entorno):
    def fn(params):
        raise RuntimeError("caída")
    _con_create(entorno.ant, fn)
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100"]) == 0
    filas_r = [f for a in entorno.escritos if a[1] == E.XB.T_RESPUESTAS for f in a[2]]
    assert len(filas_r) == N_RESPUESTAS and {f["estado"] for f in filas_r} == {"error"}
    assert "caída" in filas_r[0]["detalle_error"]


def test_el_tope_de_la_via_sincrona_es_el_doble_del_de_lotes(entorno, monkeypatch):
    planes = []
    orig = E.plan
    monkeypatch.setattr(E, "plan", lambda *a: planes.append(orig(*a)) or planes[-1])
    llamadas = _con_create(entorno.ant, lambda p: _mensaje('{"items": []}'))
    assert E.main(BASE) == 0
    techo_lote = E.costo_techo(planes[0], False)
    assert E.costo_techo(planes[0], True) == pytest.approx(2 * techo_lote)
    tope = str(round(1.5 * techo_lote, 6))
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", tope]) == 3
    assert llamadas == []
    assert E.main(BASE + ["--despachar", "--tope-usd", tope]) == 0
    assert len(entorno.ant.creados) == 1


def test_sincrono_sin_tabla_no_llama_al_modelo(entorno, monkeypatch):
    monkeypatch.setattr(E.XB, "tabla_existe", lambda c, t: False)
    llamadas = _con_create(entorno.ant, lambda p: _mensaje('{"items": []}'))
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100"]) == 2
    assert llamadas == [] and entorno.escritos == []


def test_sincrono_respeta_el_bloqueo_de_lotes_en_curso(entorno, monkeypatch):
    ant = _Anthropic(lotes=[NS(id="X", processing_status="in_progress")])
    llamadas = _con_create(ant, lambda p: _mensaje('{"items": []}'))
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100"]) == 4
    assert llamadas == []


# ── Reintento (--reintentar) ──────────────────────────────────────────────


def _lote_terminado_con(monkeypatch, respuestas):
    from segunlaia.cualitativa import version
    v = version.extractor_version()
    res = [NS(custom_id=E.lote.custom_id(r.response_id, v)) for r in respuestas]
    ant = _Anthropic(lotes=[NS(id="LT", processing_status="ended", results_url="u")])
    ant.messages.batches.results = lambda lid: iter(res)
    monkeypatch.setattr(E, "cliente_anthropic", lambda: ant)
    return ant


def test_reintentar_no_se_bloquea_por_un_resultado_ya_recogido(entorno, monkeypatch,
                                                                 respuestas_de_ejemplo):
    """El lote terminado trae la `truncada` (custom_id determinista) pero su
    resultado ya está en BQ: no es «sin recoger»."""
    ant = _lote_terminado_con(monkeypatch, respuestas_de_ejemplo)
    ids = {r.response_id for r in respuestas_de_ejemplo}
    monkeypatch.setattr(E.XB, "recogidas", lambda c, **k: ids & set(k["response_ids"]))
    assert E.main(BASE + ["--despachar", "--tope-usd", "100",
                          "--reintentar", "truncada"]) == 0
    assert len(ant.creados) == 1


def test_resultado_sin_recoger_sigue_bloqueando(entorno, monkeypatch, respuestas_de_ejemplo):
    """Uno recogido y otro no: el no recogido bloquea (no se paga dos veces)."""
    ant = _lote_terminado_con(monkeypatch, respuestas_de_ejemplo[:2])
    solo_uno = {respuestas_de_ejemplo[0].response_id}
    monkeypatch.setattr(E.XB, "recogidas", lambda c, **k: solo_uno)
    assert E.main(BASE + ["--despachar", "--tope-usd", "100"]) == 4
    assert ant.creados == []


def test_sincrono_con_reintentar_reemplaza_las_filas_previas(entorno):
    _con_create(entorno.ant, lambda p: _mensaje('{"items": []}'))
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100",
                          "--reintentar", "truncada"]) == 0
    r = [a for a in entorno.escritos if a[1] == E.XB.T_RESPUESTAS]
    assert r and all(a[-1].get("reemplazar") == ("truncada",) for a in r)


def test_sincrono_sin_reintentar_no_reemplaza(entorno):
    _con_create(entorno.ant, lambda p: _mensaje('{"items": []}'))
    assert E.main(BASE + ["--despachar", "--sincrono", "--tope-usd", "100"]) == 0
    r = [a for a in entorno.escritos if a[1] == E.XB.T_RESPUESTAS]
    assert r and all(not a[-1].get("reemplazar") for a in r)


def test_sin_la_vista_fuentes_sale_con_codigo_2_y_nombra_el_paso(entorno, monkeypatch, capsys):
    """La selección lee la vista `fuentes`: sin ella, el script lo dice antes
    de consultar, en vez de terminar en un `NotFound` de BigQuery."""
    consultas = []
    monkeypatch.setattr(E.XB, "tabla_existe", lambda c, t: t != "fuentes")
    monkeypatch.setattr(E.XB, "seleccionar", lambda c, **k: consultas.append(k) or [])
    assert E.main(BASE) == 2
    out = capsys.readouterr().out
    assert "falta la vista `fuentes`" in out and "crear_vistas_iniciales" in out
    assert consultas == [] and entorno.ant.creados == []


def _sin_proyecto(*args):
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items()
           if k not in {"BQ_PROJECT", "GCP_PROJECT", "BQ_DATASET"}}
    env["PYTHONPATH"] = str(RAIZ)
    return subprocess.run([sys.executable, str(RAIZ / "scripts" / "extractor_cualitativo.py"), *args],
                          capture_output=True, text=True, env=env, cwd=RAIZ, timeout=120)


@pytest.mark.parametrize("opcion", ["--help", "-h"])
def test_la_ayuda_no_exige_el_proyecto(opcion):
    r = _sin_proyecto(opcion)
    assert r.returncode == 0, r.stderr
    assert "--run-id" in r.stdout and "--despachar" in r.stdout


def test_sin_ayuda_el_proyecto_sigue_siendo_obligatorio():
    r = _sin_proyecto("--run-id", "x", "--categorias", "banca")
    assert r.returncode != 0
    assert "falta" in r.stderr.lower() and "--run-id" not in r.stdout
