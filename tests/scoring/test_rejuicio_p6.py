"""Re-juicio P6 por lotes: armado verificado, envío con tope por costo real,
recolección de los tres proveedores (la red simulada en
`polaridad_batch._http`, lo más afuera posible), reanudación, decisiones y
filas de BigQuery."""
from __future__ import annotations

import json
import pathlib
import re
import types

import pytest

from segunlaia.config import Brand
from segunlaia.scoring import menciones as MEN
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_batch as PB
from segunlaia.scoring import rejuicio_p6 as R
from scripts import escribir_rejuicio_p6 as E
from scripts import rejuicio_p6 as S


def marca(bid, nombre, alias=()):
    return Brand(brand_id=bid, name=nombre, aliases=list(alias),
                 category_id="c", segmento="B2C", riesgo_matching="bajo")


UNIVERSO = [marca("bchile", "Banco de Chile", ["Banchile"]),
            marca("santander", "Santander"), marca("bci", "BCI")]
MATCHER = MEN.MatcherAlias(UNIVERSO)
TEXTOS = {
    "r12": ("1.2", "Elige Banco de Chile. Santander es caro. Banchile "
                   "también."),
    "r13": ("1.3", "Santander tuvo una multa. BCI es confiable. Santander "
                   "mejoró."),
    "r14": ("1.4", "Considera BCI y Banco de Chile; evita Santander."),
}


def filas_bq_falsas(textos=TEXTOS, persona=None):
    """Lo que devuelve la consulta de `scripts/rejuicio_p6`: una fila por
    respuesta con sus apariciones (`atribucion.apariciones_sql`)."""
    out = []
    for rid, (r, t) in sorted(textos.items()):
        ms = [{"brand_id": m.brand_id, "mencion": m.mencion,
               "pos_char": m.pos_char, "veces": m.veces, "origen": "matcher",
               "mencion_id": m.mencion_id}
              for m in MATCHER.menciones(rid, "run", t, plataforma="claude",
                                         categoria_id="c")]
        if persona and rid in persona:
            ms.append(persona[rid])
        out.append({"response_id": rid, "platform": "claude",
                    "category_id": "c", "reactivo_id": r, "answer_text": t,
                    "menciones": ms})
    return out


def armado(**k):
    return R.armar(filas_bq_falsas(**k), {}, MATCHER,
                   {b.brand_id: b.name for b in UNIVERSO}, "run",
                   MATCHER.matcher_version)


# ------------------------------------------------------------- armado

def test_armar_lleva_todas_las_apariciones_verificadas():
    a = armado()
    assert not a.no_cuadran and len(a.casos) == 3
    c = next(x for x in a.casos if x.response_id == "r12")
    bch = next(m for m in c.menciones if m.brand_id == "bchile")
    assert [c.answer_text[i:j] for i, j in bch.apariciones] == \
        ["Banco de Chile", "Banchile"]
    assert bch.veces == 2


def test_armar_separa_la_respuesta_que_no_cuadra():
    filas = filas_bq_falsas()
    filas[0]["menciones"][0]["veces"] += 1
    a = R.armar(filas, {}, MATCHER, {}, "run", MATCHER.matcher_version)
    assert [x["response_id"] for x in a.no_cuadran] == [filas[0]["response_id"]]
    assert "veces" in a.no_cuadran[0]["problemas"][0]
    assert filas[0]["response_id"] not in {c.response_id for c in a.casos}


def test_armar_falla_con_otro_matcher():
    with pytest.raises(ValueError, match="no serían las contadas"):
        R.armar(filas_bq_falsas(), {}, MATCHER, {}, "run",
                "alias-v8+u-bb8ab51319ab")


def test_armar_reporta_marcas_sin_fila():
    filas = filas_bq_falsas()
    filas[0]["menciones"] = filas[0]["menciones"][:1]
    a = R.armar(filas, {}, MATCHER, {}, "run", MATCHER.matcher_version)
    assert filas[0]["response_id"] in a.sin_fila


def test_la_aparicion_de_una_persona_va_sin_apariciones():
    t = TEXTOS["r14"][1]
    persona = {"r14": {"brand_id": "otra", "mencion": "evita",
                       "pos_char": t.index("evita") + 1, "veces": 1,
                       "origen": "persona", "mencion_id": "persona:x"}}
    a = armado(persona=persona)
    c = next(x for x in a.casos if x.response_id == "r14")
    p = next(m for m in c.menciones if m.brand_id == "otra")
    assert p.apariciones is None and p.veces is None
    assert "⟦" in P.mensaje_usuario_p6(c)


def test_el_caso_sobrevive_al_archivo():
    for c in armado().casos:
        assert R.caso_de_dict(json.loads(json.dumps(R.caso_a_dict(c)))) == c


def test_la_muestra_es_fija_y_no_depende_del_orden():
    cs = armado().casos
    assert R.muestra(cs, 2) == R.muestra(list(reversed(cs)), 2)
    assert len(R.muestra(cs, 50)) == 3


# --------------------------------------------------------------- costo

def test_costo_real_es_uso_por_precio_de_lote():
    assert R.costo_real(P.JUEZ_ANTHROPIC, {"in": 1_000_000, "out": 0}) == \
        pytest.approx(2.0)   # US$ 4 / M de entrada, −50 %
    assert R.costo_real(P.JUEZ_OPENAI, {"in": 0, "out": 10,
                                        "razonamiento": 1_000_000}) == \
        pytest.approx(0.25)


BATERIA = pathlib.Path("archivo/"
                       "bateria-prompts-2026-11-04-p6")




# ---------------------------------------------------------- red falsa

class Red:
    """`polaridad_batch._http` simulado: crea lotes, contesta su estado y
    devuelve resultados con la forma de cada proveedor."""

    def __init__(self, contenido, listo=True, faltan=()):
        self.contenido = contenido      # (juez, rid) -> str
        self.listo, self.faltan = listo, set(faltan)
        self.lotes = {}                 # batch_id -> (proveedor, [rid])
        self.creados = 0

    def __call__(self, metodo, url, headers, cuerpo=None, binario=None,
                 timeout=600):
        if metodo == "POST" and url.endswith("/v1/files"):
            ids = re.findall(r'"custom_id": "([^"]+)"', binario.decode())
            self._pend = ids
            return 200, {"id": "file-1"}
        if metodo == "POST" and url.endswith("/v1/batches"):
            return 200, self._nuevo("openai", self._pend, "validating")
        if metodo == "POST" and "batchGenerateContent" in url:
            ids = [x["metadata"]["key"] for x in
                   cuerpo["batch"]["inputConfig"]["requests"]["requests"]]
            b = self._nuevo("google", ids, None)
            return 200, {"name": b["id"],
                         "metadata": {"state": "BATCH_STATE_PENDING"}}
        if metodo == "POST" and url.endswith("/messages/batches"):
            ids = [x["custom_id"] for x in cuerpo["requests"]]
            b = self._nuevo("anthropic", ids, None)
            return 200, {"id": b["id"], "processing_status": "in_progress"}
        return self._get(url)

    def _nuevo(self, prov, ids, st):
        self.creados += 1
        bid = f"{prov}-{self.creados}"
        self.lotes[bid] = (prov, ids)
        return {"id": bid, "status": st}

    def _salidas(self, bid, juez):
        prov, ids = self.lotes[bid]
        return [(r, self.contenido[(juez, r)]) for r in ids
                if (juez, r) not in self.faltan]

    def _get(self, url):
        for bid, (prov, ids) in self.lotes.items():
            if prov == "openai" and url.endswith(f"/batches/{bid}"):
                return 200, {"status": "completed" if self.listo
                             else "in_progress", "output_file_id": bid}
            if prov == "openai" and url.endswith(f"/files/{bid}/content"):
                return 200, "\n".join(json.dumps({
                    "custom_id": r, "response": {"body": {
                        "choices": [{"message": {"content": c}}],
                        "usage": {"prompt_tokens": 1000,
                                  "completion_tokens": 300},
                        "model": "gpt-6-luna-2026"}}})
                    for r, c in self._salidas(bid, "luna"))
            if prov == "google" and f"/{bid}?key=" in url:
                return 200, {
                    "metadata": {"state": "BATCH_STATE_SUCCEEDED"
                                 if self.listo else "BATCH_STATE_RUNNING"},
                    "response": {"inlinedResponses": {"inlinedResponses": [
                        {"metadata": {"key": r}, "response": {
                            "candidates": [{"content": {"parts": [
                                {"text": c}]}}],
                            "usageMetadata": {"promptTokenCount": 1000,
                                              "candidatesTokenCount": 100,
                                              "thoughtsTokenCount": 50},
                            "modelVersion": "gemini-3.8-flash"}}
                        for r, c in self._salidas(bid, "flash")]}}}
            if prov == "anthropic" and url.endswith(f"/batches/{bid}"):
                return 200, {"processing_status": "ended" if self.listo
                             else "in_progress",
                             "results_url": f"https://res/{bid}"}
            if prov == "anthropic" and url == f"https://res/{bid}":
                return 200, "\n".join(json.dumps({
                    "custom_id": r, "result": {"type": "succeeded",
                                               "message": {
                        "content": [{"type": "text", "text": c}],
                        "usage": {"input_tokens": 2000, "output_tokens": 400},
                        "model": "claude-opus-5-5"}}})
                    for r, c in self._salidas(bid, "opus"))
        raise AssertionError(f"URL inesperada {PB.url_segura(url)}")


def salida(caso, etiquetas: list[str]) -> str:
    """La respuesta JSON de un juez P6 para `caso`, con estas etiquetas en
    el orden del prompt."""
    items = []
    for i, e in enumerate(etiquetas, start=1):
        it = {"i": i}
        if caso.reactivo_id != "1.2":
            it |= {"aspectos_positivos": ["x"], "aspectos_negativos": []}
        it |= ({"polaridad": e, "no_es_la_marca": False}
               if caso.reactivo_id == "1.3" else {"etiqueta": e})
        items.append(it)
    return json.dumps({"menciones": items})


VOTOS = {   # por reactivo, la etiqueta que da cada juez a todas las marcas
    "1.2": {"luna": "mixta", "flash": "mixta", "opus": "recomendada"},
    "1.3": {"luna": "positivo", "flash": "negativo", "opus": "mixto"},
    "1.4": {"luna": "evitar", "flash": "evitar", "opus": "evitar"},
}


def contenidos(casos):
    return {(j.nombre, c.response_id): salida(
        c, [VOTOS[c.reactivo_id][j.nombre]] * len(c.menciones))
        for c in casos for j in R.JUECES}


def despachar(j, lineas, et):
    return PB.despachar(j, "llave", lineas, et)


def recoger(carpeta, casos):
    return R.recoger(carpeta, {c.response_id: c for c in casos},
                     lambda j, bid: PB.ESTADO[j.proveedor]("llave", bid),
                     lambda j, info: PB.RECOLECCION[j.proveedor]("llave",
                                                                 info))


@pytest.fixture
def red(monkeypatch):
    casos = armado().casos
    r = Red(contenidos(casos))
    monkeypatch.setattr(PB, "_http", r)
    return r


# ------------------------------------------------------- ciclo completo

def test_ciclo_enviar_recoger_decidir(tmp_path, red):
    casos = armado().casos
    lotes = R.armar_lotes(casos, R.estado(tmp_path), tamano=500)
    assert [l.juez.nombre for l in lotes] == ["luna", "flash", "opus"]
    env = R.enviar(tmp_path, lotes, 55.0, despachar, "p6-prueba")
    assert len(env.enviados) == 3 and env.retenido is None
    assert R.estado(tmp_path).comprometido == pytest.approx(
        sum(l.estimado_usd for l in lotes), abs=1e-5)
    r = recoger(tmp_path, casos)
    assert len(r["recogidos"]) == 3 and not r["pendientes"]
    est = R.estado(tmp_path)
    assert len(est.hechos) == 9 and not est.en_vuelo
    # costo real = uso devuelto × precio de lote, por respuesta
    esperado = 3 * (R.costo_real(P.JUEZ_OPENAI, {"in": 1000, "out": 300})
                    + R.costo_real(P.JUEZ_GOOGLE, {"in": 1000, "out": 150})
                    + R.costo_real(P.JUEZ_ANTHROPIC, {"in": 2000,
                                                      "out": 400}))
    assert est.gastado == pytest.approx(esperado)
    res = R.leer_jsonl(tmp_path / "resultados.jsonl")
    ds = {(d.response_id, d.brand_id): d for d in R.decisiones(casos, res)}
    assert ds[("r12", "bchile")].etiqueta == "mixta"
    assert ds[("r14", "santander")].etiqueta == "evitar"
    assert ds[("r14", "santander")].unanime is True
    k = ds[("r13", "bci")]
    assert (k.etiqueta, k.motivo_pendiente) == ("pendiente", "sin_mayoria")
    assert set(k.votos) == {P.juez_version_p6(j) for j in R.JUECES}


def test_filas_de_bigquery_con_el_rotulo_p6(tmp_path, red):
    casos = armado().casos
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    recoger(tmp_path, casos)
    pol, rec = R.filas_bq(casos, R.leer_jsonl(tmp_path / "resultados.jsonl"),
                          "p6-x", "2026-11-05T00:00:00+00:00")
    n13 = sum(len(c.menciones) for c in casos if c.reactivo_id == "1.3")
    nrec = sum(len(c.menciones) for c in casos if c.reactivo_id != "1.3")
    assert len(pol) == 3 * n13 and len(rec) == 3 * nrec
    assert {f["juez_version"] for f in pol} == set(P.lente_p6())
    assert {f["prompt_sha"] for f in pol + rec} == {P.PROMPT_SHA_P6}
    assert {f["etiqueta"] for f in rec if f["reactivo_id"] == "1.2"} == \
        {"mixta", "recomendada"}
    assert len({f["veredicto_id"] for f in pol + rec}) == len(pol + rec)
    assert all(f["batch_id"] and f["modelo_efectivo"] for f in pol + rec)
    from segunlaia.scoring import polaridad_bq as PBQ
    from segunlaia.scoring import recomendacion_bq as RB
    assert set(pol[0]) == {c["name"] for c in PBQ.SCHEMA}
    assert set(rec[0]) == {c["name"] for c in RB.SCHEMA}


# ------------------------------------------------------- tope de costo

class Espia:
    def __init__(self):
        self.llamadas = 0

    def __call__(self, j, lineas, et):
        self.llamadas += 1
        return f"b{self.llamadas}", "ok"


def test_no_envia_el_lote_que_superaria_el_tope(tmp_path):
    casos = armado().casos
    lotes = R.armar_lotes(casos, R.estado(tmp_path), 500)
    esp = Espia()
    # el segundo cabe solo, pero no sumado al primero, que ya va en vuelo
    assert lotes[1].estimado_usd > lotes[0].estimado_usd
    tope = lotes[1].estimado_usd + lotes[0].estimado_usd / 2
    r = R.enviar(tmp_path, lotes, tope, esp, "e")
    assert esp.llamadas == 1, "envió un lote que superaba el tope"
    assert r.retenido is lotes[1]
    ev = R.leer_jsonl(tmp_path / "lotes.jsonl")
    assert [e["evento"] for e in ev] == ["intento", "enviado"]


def test_el_tope_cuenta_lo_gastado_y_lo_comprometido(tmp_path):
    casos = armado().casos
    lotes = R.armar_lotes(casos, R.estado(tmp_path), 500)
    R.agregar_jsonl(tmp_path / "resultados.jsonl", [
        {"lote": "viejo", "juez": "x", "response_id": "y",
         "costo_usd": 55.0 - lotes[0].estimado_usd / 2, "error": None}])
    esp = Espia()
    r = R.enviar(tmp_path, lotes, 55.0, esp, "e")
    assert esp.llamadas == 0 and r.retenido is lotes[0]
    # sin gasto, pero con un lote en vuelo que ya compromete el tope
    (tmp_path / "resultados.jsonl").unlink()
    R.agregar_jsonl(tmp_path / "lotes.jsonl", [
        {"evento": "intento", "lote": "L", "juez": "opus",
         "response_ids": ["z"],
         "estimado_usd": 55.0 - lotes[0].estimado_usd / 2},
        {"evento": "enviado", "lote": "L", "batch_id": "b"}])
    r = R.enviar(tmp_path, lotes, 55.0, esp, "e")
    assert esp.llamadas == 0 and r.retenido is lotes[0]


def test_un_intento_sin_registro_de_envio_bloquea(tmp_path):
    R.agregar_jsonl(tmp_path / "lotes.jsonl", [
        {"evento": "intento", "lote": "L", "juez": "opus",
         "response_ids": ["r12"], "estimado_usd": 1.0}])
    esp = Espia()
    with pytest.raises(R.EstadoInconsistente, match="pagar dos veces"):
        R.enviar(tmp_path, R.armar_lotes(armado().casos,
                                         R.estado(tmp_path), 500), 55.0,
                 esp, "e")
    assert esp.llamadas == 0


def test_un_fallo_del_proveedor_se_registra_y_detiene(tmp_path):
    def roto(j, lineas, et):
        raise SystemExit("openai: creación falló HTTP 500 {}")
    casos = armado().casos
    r = R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500),
                 55.0, roto, "e")
    assert "HTTP 500" in r.error and not r.enviados
    est = R.estado(tmp_path)
    assert not est.huerfanos and not est.en_vuelo
    assert len(R.pendientes(casos, est)["luna"]) == 3


# --------------------------------------------------------- reanudación

def test_reanuda_pide_solo_lo_que_falta(tmp_path, monkeypatch):
    casos = armado().casos
    c = contenidos(casos)
    c[("opus", "r13")] = "{no es json"
    red = Red(c, faltan={("flash", "r12")})
    monkeypatch.setattr(PB, "_http", red)
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    # en vuelo: nada pendiente que reenviar
    assert all(not v for v in R.pendientes(casos, R.estado(tmp_path)).values())
    recoger(tmp_path, casos)
    est = R.estado(tmp_path)
    falta = {k: [x.response_id for x in v]
             for k, v in R.pendientes(casos, est).items()}
    assert falta == {"luna": [], "flash": ["r12"], "opus": ["r13"]}
    res = R.leer_jsonl(tmp_path / "resultados.jsonl")
    err = {(r["juez"], r["response_id"]): r for r in res if r["error"]}
    assert err[("flash", "r12")]["error"] == "sin_resultado"
    assert err[("flash", "r12")]["costo_usd"] == 0
    assert err[("opus", "r13")]["error"].startswith("ilegible")
    assert err[("opus", "r13")]["costo_usd"] > 0   # se pagó igual
    lotes = R.armar_lotes(casos, est, 500)
    assert [(l.juez.nombre, [x.response_id for x in l.casos])
            for l in lotes] == [("flash", ["r12"]), ("opus", ["r13"])]


def test_lote_sin_terminar_no_escribe_nada(tmp_path, monkeypatch):
    casos = armado().casos
    red = Red(contenidos(casos), listo=False)
    monkeypatch.setattr(PB, "_http", red)
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    r = recoger(tmp_path, casos)
    assert len(r["pendientes"]) == 3 and not r["recogidos"]
    assert not (tmp_path / "resultados.jsonl").exists()
    assert len(R.estado(tmp_path).en_vuelo) == 3


def test_bajar_dos_veces_un_lote_no_duplica_el_gasto(tmp_path, red):
    casos = armado().casos
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    recoger(tmp_path, casos)
    antes = R.estado(tmp_path).gastado
    # corte entre los resultados y el evento `recogido`: se vuelven a bajar
    res = R.leer_jsonl(tmp_path / "resultados.jsonl")
    R.agregar_jsonl(tmp_path / "resultados.jsonl", res)
    assert R.estado(tmp_path).gastado == pytest.approx(antes)


def test_tras_max_intentos_no_se_vuelve_a_pedir(tmp_path):
    casos = armado().casos
    R.agregar_jsonl(tmp_path / "resultados.jsonl", [
        {"lote": f"L{i}", "juez": "opus", "response_id": "r12",
         "costo_usd": 0.0, "error": "sin_resultado"}
        for i in range(R.MAX_INTENTOS)])
    p = R.pendientes(casos, R.estado(tmp_path))
    assert "r12" not in [c.response_id for c in p["opus"]]
    assert "r12" in [c.response_id for c in p["luna"]]


# --------------------------------------------------------------- lotes

def test_lotes_intercalados_por_juez_y_cortados_por_tamano_y_bytes(tmp_path):
    casos = armado().casos
    lotes = R.armar_lotes(casos, R.estado(tmp_path), tamano=2)
    assert [(l.juez.nombre, len(l.casos)) for l in lotes] == [
        ("luna", 2), ("flash", 2), ("opus", 2),
        ("luna", 1), ("flash", 1), ("opus", 1)]
    uno = R.armar_lotes(casos, R.estado(tmp_path), tamano=500, max_bytes=1)
    assert all(len(l.casos) == 1 for l in uno) and len(uno) == 9


def test_decisiones_rechazan_un_orden_distinto(tmp_path, red):
    casos = armado().casos
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    recoger(tmp_path, casos)
    res = R.leer_jsonl(tmp_path / "resultados.jsonl")
    res[0]["orden"] = list(reversed(res[0]["orden"]))
    with pytest.raises(R.EstadoInconsistente):
        R.decisiones(casos, res)


# ----------------------------------------------------- antes y después



def test_alcance_con_todas_no_recorta_a_las_categorias_de_d3():
    """`rec-f7` declara su alcance en `RJ.CATEGORIAS`; el informe calcula el
    después en todos los rubros. Sin `todas`, el recorte de siempre."""
    from segunlaia.scoring import formula as F
    from segunlaia.scoring import recomendacion_juez as RJ
    from scripts import dimension_alpha as DA
    fuera = "otra"
    assert fuera not in RJ.CATEGORIAS
    por_cat = {c: [] for c in RJ.CATEGORIAS} | {fuera: []}
    assert fuera not in DA.alcance(por_cat, F.rec_f7("D"))
    assert set(DA.alcance(por_cat, F.rec_f7("D"), todas=True)) == set(por_cat)






def test_marcar_fallido_destraba_solo_un_huerfano(tmp_path):
    from scripts import rejuicio_p6 as S
    R.agregar_jsonl(tmp_path / "lotes.jsonl", [
        {"evento": "intento", "lote": "L", "juez": "opus",
         "response_ids": ["r12"], "estimado_usd": 1.0}])
    base = ["--matcher-version", "x", "--carpeta", str(tmp_path)]
    assert S.main(base + ["--marcar-fallido", "OTRO"]) == 2
    assert R.estado(tmp_path).huerfanos
    assert S.main(base + ["--marcar-fallido", "L"]) == 0
    est = R.estado(tmp_path)
    assert not est.huerfanos and not est.en_vuelo




# ------------------------------------------- juicio de las anclas sin veredicto

def ancla(rid, brand):
    """`(response_id, brand_id, pos_char)` de la fila del matcher."""
    f = next(f for f in filas_bq_falsas() if f["response_id"] == rid)
    return (rid, brand, next(m["pos_char"] for m in f["menciones"]
                             if m["brand_id"] == brand))


def test_acotar_deja_solo_las_respuestas_con_anclas_exigidas():
    exigidas = {ancla("r14", "bci")}
    filas = R.acotar_a_anclas(filas_bq_falsas(), exigidas)
    assert [f["response_id"] for f in filas] == ["r14"], (
        "se re-juzgaría una respuesta que no tiene anclas sin veredicto")
    # la respuesta va ENTERA: el juez numera todas sus marcas
    assert {m["brand_id"] for m in filas[0]["menciones"]} == \
        {"bci", "bchile", "santander"}


def test_anclas_no_cubiertas_por_los_casos_armados():
    a = armado()
    exigidas = {ancla("r14", "bci"), ("r14", "bci", 999), ("rX", "bci", 1)}
    assert R.anclas_no_cubiertas(a.casos, exigidas) == {
        ("r14", "bci", 999), ("rX", "bci", 1)}
    assert R.anclas_no_cubiertas(a.casos, {ancla("r12", "bchile")}) == set()


def test_filas_bq_con_anclas_escribe_solo_las_exigidas(tmp_path, red):
    """Las anclas que ya tenían veredicto en la respuesta re-juzgada no se
    reescriben: el veredicto nuevo se une por ancla solo donde faltaba."""
    casos = armado().casos
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    recoger(tmp_path, casos)
    res = R.leer_jsonl(tmp_path / "resultados.jsonl")
    exigidas = {ancla("r14", "bci"), ancla("r13", "santander")}
    ids = {P.ancla_id("run", *a) for a in exigidas}
    pol, rec = R.filas_bq(casos, res, "p6-x", "2026-11-16T00:00:00+00:00",
                          anclas=ids)
    assert {f["ancla_id"] for f in pol + rec} == ids, (
        "se escribió un veredicto de un ancla que no lo pedía")
    assert len(pol) == 3 and len(rec) == 3     # un voto por juez
    todas_pol, todas_rec = R.filas_bq(casos, res, "p6-x",
                                      "2026-11-16T00:00:00+00:00")
    assert len(todas_pol) + len(todas_rec) > len(pol) + len(rec)


def test_serial_envia_un_lote_y_espera_el_costo_real(tmp_path):
    """Con `serial`, cada lote se decide con el gasto REAL de los anteriores
    (nada en vuelo): se envía uno y, mientras no se recoja, ninguno más."""
    casos = armado().casos
    lotes = R.armar_lotes(casos, R.estado(tmp_path), 500)
    esp = Espia()
    r = R.enviar(tmp_path, lotes, 55.0, esp, "e", serial=True)
    assert esp.llamadas == 1 and len(r.enviados) == 1
    r = R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500),
                 55.0, esp, "e", serial=True)
    assert esp.llamadas == 1, "envió con un lote en vuelo"
    assert r.esperando and not r.enviados


# ------------------------- scripts/rejuicio_p6 --solo-anclas-sin-veredicto
# BigQuery se reemplaza por las filas falsas y las anclas que la guardia
# `FaltanJuicios` exigiría; ningún proveedor ni secreto se toca.

MV = MATCHER.matcher_version



@pytest.fixture
def bq(monkeypatch):
    """`armar_desde_bq` sin BigQuery: las filas falsas de `test_rejuicio_p6`
    y las anclas que la guardia exigiría."""
    visto = {"exigidas": {ancla("r14", "bci")}, "pedidas": []}

    def filas(args):
        return filas_bq_falsas(), {}, {}

    def faltantes(args):
        visto["pedidas"].append(args.matcher_version)
        return set(visto["exigidas"])

    monkeypatch.setattr(S, "leer_bq", filas)
    monkeypatch.setattr(S, "anclas_sin_veredicto", faltantes)
    monkeypatch.setattr(S, "cargar_universo", lambda c: UNIVERSO)
    return visto


def test_seco_lista_solo_las_respuestas_con_anclas_sin_veredicto(
        tmp_path, bq, capsys):
    assert S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                   "--solo-anclas-sin-veredicto", "--seco"]) == 0
    out = capsys.readouterr().out
    assert "anclas sin veredicto: 1 en 1 respuestas" in out
    assert "respuestas: 1 (1.4: 1)" in out
    assert "llamadas pendientes: 3" in out
    assert "r14" in out and "bci" in out
    assert bq["pedidas"] == [MV]
    assert not (tmp_path / "casos.jsonl").exists()


def test_preparar_guarda_las_anclas_en_meta(tmp_path, bq):
    assert S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                   "--solo-anclas-sin-veredicto", "--preparar"]) == 0
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["anclas_exigidas"] == [list(ancla("r14", "bci"))]
    casos = R.leer_jsonl(tmp_path / "casos.jsonl")
    assert [c["response_id"] for c in casos] == ["r14"]


def test_un_ancla_exigida_que_no_esta_en_los_casos_detiene(tmp_path, bq):
    bq["exigidas"].add(("r14", "bci", 999))
    with pytest.raises(SystemExit, match="no están en las respuestas"):
        S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                "--solo-anclas-sin-veredicto", "--preparar"])
    assert not (tmp_path / "casos.jsonl").exists()


def test_no_mezcla_con_la_carpeta_del_re_juicio_completo(bq):
    with pytest.raises(SystemExit, match="carpeta propia"):
        S.main(["--matcher-version", MV, "--solo-anclas-sin-veredicto",
                "--preparar"])


def test_sin_anclas_sin_veredicto_no_guarda_nada(tmp_path, bq, capsys):
    bq["exigidas"].clear()
    assert S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                   "--solo-anclas-sin-veredicto", "--preparar"]) == 0
    assert "nada que juzgar" in capsys.readouterr().out
    assert not (tmp_path / "casos.jsonl").exists()


def test_escribir_lleva_solo_las_anclas_de_meta(tmp_path, bq, red, capsys):
    S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
            "--solo-anclas-sin-veredicto", "--preparar"])
    casos = S.cargar_casos(__import__("argparse").Namespace(carpeta=tmp_path,
                                                matcher_version=MV))
    R.enviar(tmp_path, R.armar_lotes(casos, R.estado(tmp_path), 500), 55.0,
             despachar, "e")
    recoger(tmp_path, casos)
    assert E.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                   "--sin-bq"]) == 0
    out = capsys.readouterr().out
    assert "recomendacion_veredictos: 3 filas, 1 anclas" in out, out
    assert "solo las 1 anclas de meta.json" in out


def test_sin_menciones_de_la_version_no_dice_nada_que_juzgar(
        tmp_path, bq, monkeypatch):
    """Antes de poblar las menciones de la versión, la guardia no ve ningún
    ancla y el cero sería falso: se detiene diciendo por qué. Las
    apariciones asignadas por una persona no dependen de la versión, así
    que su presencia no cuenta como «hay menciones»."""
    f = filas_bq_falsas()[0]
    solo_persona = [{**f, "menciones": [{**f["menciones"][0],
                                         "origen": "persona"}]}]
    monkeypatch.setattr(S, "leer_bq", lambda args: (solo_persona, {}, {}))
    bq["exigidas"].clear()
    with pytest.raises(SystemExit, match="no hay menciones"):
        S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                "--solo-anclas-sin-veredicto", "--seco"])


# ------------- la guardia con --categorias en una corrida por etapas
# Sin BigQuery: `anclas_sin_veredicto` corre la guardia REAL
# (`dimension_alpha.anclas_faltantes`) sobre un corpus de un solo rubro.

def _guardia_real(monkeypatch, con_datos):
    """Cliente BigQuery falso y corpus solo de `con_datos`: el resto de las
    categorías que la fórmula calcula no tiene datos (aún no se capturan)."""
    from google.cloud import bigquery
    from segunlaia.scoring import recomendacion_juez as RJ
    from segunlaia.scoring.visibilidad import Respuesta
    from scripts import dimension_alpha as DA
    assert con_datos in RJ.CATEGORIAS
    r = Respuesta(response_id="r1", platform="chatgpt",
                  menciones={"a": 10}, grupos_lista=(), polaridades={})
    monkeypatch.setattr(bigquery, "Client", lambda **k: object())
    monkeypatch.setattr(DA.CAT, "cargar_universo", lambda d: ([], []))
    # el universo trae siempre carnes-avicola y lacteos (sin pregunta)
    monkeypatch.setattr(DA.CAT, "marcas_por_categoria",
                        lambda b, c: {con_datos: ["a"],
                                      "carnes-avicola": ["a"],
                                      "lacteos": ["a"]})
    monkeypatch.setattr(DA, "cargar_corpus",
                        lambda *a, **k: {con_datos: [(1, r)]})
    monkeypatch.setattr(DA, "cargar_polaridades", lambda *a, **k: [])


def test_anclas_sin_veredicto_con_categorias_no_exige_los_rubros_sin_datos(
        monkeypatch):
    """Falla de 2026-11-20: la guardia se llamaba sin `rubros` y exigía datos
    de TODAS las categorías de la fórmula; con la captura por etapas
    levantaba «declara categorías sin datos»."""
    from segunlaia.scoring import recomendacion_juez as RJ
    rubro = "alimentos"  # la beta puntúa en él carnes-avicola y lacteos
    _guardia_real(monkeypatch, rubro)
    args = types.SimpleNamespace(run_id="beta-v1-20261119", matcher_version=MV,
                                 categorias=[rubro])
    assert S.anclas_sin_veredicto(args) == {("r1", "a", 10)}


def test_rubros_de_la_guardia_son_los_pedidos():
    """La guardia se acota a los rubros pedidos, sin agregar otros: un
    alcance de otro rubro no exige datos de `alimentos`."""
    assert S.rubros_de_la_guardia(["bebidas-cervezas"]) == {"bebidas-cervezas"}
    assert S.rubros_de_la_guardia(None) is None
    assert S.rubros_de_la_guardia([]) is None


def test_las_anclas_de_rubros_de_mas_no_cuentan(tmp_path, bq):
    """Un ancla que la guardia trae de fuera del alcance no está en las
    respuestas armadas: no debe detener ni guardarse."""
    bq["exigidas"].add(("r-de-alimentos", "otra", 7))
    assert S.main(["--matcher-version", MV, "--carpeta", str(tmp_path),
                   "--categorias", "banca",
                   "--solo-anclas-sin-veredicto", "--preparar"]) == 0
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["anclas_exigidas"] == [list(ancla("r14", "bci"))]


def test_anclas_sin_veredicto_sin_categorias_sigue_exigiendo_todas(
        monkeypatch):
    """Sin `--categorias` no se acota nada: la guardia completa de siempre."""
    from segunlaia.scoring import recomendacion_juez as RJ
    _guardia_real(monkeypatch, "alimentos")
    args = types.SimpleNamespace(run_id="beta-v1-20261119", matcher_version=MV,
                                 categorias=None)
    with pytest.raises(ValueError, match="categorías sin datos"):
        S.anclas_sin_veredicto(args)
