"""Juez de D3: dominio, prompt, parseo, consenso, filas y DDL. Sin red."""
from __future__ import annotations

import json

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ


def _caso(reactivo="1.4", texto="Considera Bci y Banco Estado. Evita Ripley.",
          marcas=(("bci", "Bci", "Bci", 11),
                  ("bancoestado", "BancoEstado", "Banco Estado", 17),
                  ("ripley", "Ripley", "Ripley", 37))):
    return P.RespuestaCaso(
        response_id="r1", run_id="run", reactivo_id=reactivo,
        platform="chatgpt", categoria="banca", answer_text=texto,
        menciones=tuple(P.MencionCaso(b, n, m, pos, f"m-{b}")
                        for b, n, m, pos in marcas),
        matcher_version="alias-v8+u-x")


def test_dominio_por_reactivo_y_signos():
    assert RJ.ETIQUETAS["1.2"] == ("recomendada", "neutra", "desaconsejada")
    assert RJ.ETIQUETAS["1.4"] == ("considerar", "neutra", "evitar")
    for r, (pos, neu, neg) in RJ.ETIQUETAS.items():
        assert (RJ.SIGNO[pos], RJ.SIGNO[neu], RJ.SIGNO[neg]) == (1, 0, -1)
    assert set(RJ.SIGNO) == {e for t in RJ.ETIQUETAS.values() for e in t}
    with pytest.raises(ValueError):
        RJ.dominio("1.3")


def test_el_prompt_de_cada_reactivo_lista_solo_sus_etiquetas():
    for r, propias in RJ.ETIQUETAS.items():
        texto = RJ.INSTRUCCIONES[r]
        for e in propias:
            assert f"'{e}'" in texto
        otras = {e for t in RJ.ETIQUETAS.values() for e in t} - set(propias)
        for e in otras:
            assert f"'{e}'" not in texto, (r, e)


def test_el_mensaje_marca_las_anclas_y_trae_la_pregunta():
    c = _caso()
    msg = RJ.mensaje_usuario(c)
    assert "PREGUNTA:" in msg and "evitar" in msg
    assert "⟦1⟧Bci" in msg and "⟦3⟧Ripley" in msg
    assert "MARCAS A CLASIFICAR (3)" in msg


def test_la_huella_del_prompt_entra_en_el_juez_version():
    jv = RJ.juez_version(P.JUEZ_OPENAI)
    assert jv == f"rec-gpt-6-luna@default-v2+p-{RJ.PROMPT_SHA}"
    assert len(RJ.PROMPT_SHA) == 16
    # distinto del rótulo de polaridad: las filas no se pueden confundir
    assert jv != P.juez_version(P.JUEZ_OPENAI)


@pytest.mark.parametrize("juez", P.JUECES_PILOTO, ids=lambda j: j.proveedor)
def test_linea_batch_lleva_el_prompt_y_el_schema_del_reactivo(juez):
    c = _caso("1.2")
    linea = json.dumps(RJ.linea_batch(juez, c), ensure_ascii=False)
    assert "recomendada" in linea and "desaconsejada" in linea
    assert "evitar\"" not in linea
    assert c.response_id in linea
    assert RJ.INSTRUCCIONES["1.2"][:40] in linea


def test_parsear_acepta_lo_valido():
    contenido = json.dumps({"menciones": [
        {"i": 1, "etiqueta": "considerar", "conflicto": False},
        {"i": 2, "etiqueta": "neutra", "conflicto": True},
        {"i": 3, "etiqueta": "evitar", "conflicto": False}]})
    out = RJ.parsear(contenido, 3, "1.4")
    assert out == {1: "considerar", 2: "neutra", 3: "evitar"}
    assert RJ.parsear_conflictos(contenido, 3, "1.4")[1] == {
        1: False, 2: True, 3: False}


@pytest.mark.parametrize("contenido", [
    "no es json",
    json.dumps({"x": []}),
    json.dumps({"menciones": [{"i": 1, "etiqueta": "recomendada"}]}),  # de 1.2
    json.dumps({"menciones": [{"i": 2, "etiqueta": "neutra"}]}),       # rango
    json.dumps({"menciones": [{"i": True, "etiqueta": "neutra"}]}),
    json.dumps({"menciones": [{"i": 1, "etiqueta": "neutra"},
                              {"i": 1, "etiqueta": "evitar"}]}),
    json.dumps({"menciones": []}),                                     # falta
    json.dumps({"menciones": [{"i": 1, "etiqueta": "neutra"}]}),       # sin conflicto
    json.dumps({"menciones": [{"i": 1, "etiqueta": "neutra",
                               "conflicto": "no"}]}),
])
def test_parsear_rechaza(contenido):
    with pytest.raises(P.SalidaIlegible):
        RJ.parsear(contenido, 1, "1.4")


@pytest.mark.parametrize("votos, esperado", [
    ({"a": "evitar", "b": "evitar", "c": "evitar"}, ("evitar", None, True)),
    ({"a": "evitar", "b": "evitar", "c": "neutra"}, ("evitar", None, False)),
    ({"a": "evitar", "b": "neutra", "c": "considerar"},
     ("pendiente", "sin_mayoria", False)),
    ({"a": "evitar", "b": "neutra"}, ("pendiente", "desacuerdo", False)),
    ({"a": "neutra", "b": "neutra"}, ("neutra", None, True)),
    ({"a": "neutra"}, ("pendiente", "un_solo_juez", None)),
    ({}, ("pendiente", "sin_veredicto", None)),
])
def test_consenso(votos, esperado):
    c = RJ.consenso(votos, "1.4")
    assert (c.etiqueta, c.motivo_pendiente, c.unanime) == esperado


def test_consenso_rechaza_una_etiqueta_del_otro_reactivo():
    with pytest.raises(ValueError):
        RJ.consenso({"a": "recomendada"}, "1.4")


def test_fila_valida_dominio_y_calcula_el_ancla_de_polaridad():
    c = _caso()
    m = c.menciones[2]
    f = RB.fila(c, m, "evitar", P.JUEZ_GOOGLE, None, "b1", "d3-x",
                "2026-10-18T00:00:00+00:00")
    assert f["ancla_id"] == P.ancla_id("run", "r1", "ripley", 37)
    assert f["veredicto_id"] == P.veredicto_id(
        f["ancla_id"], RJ.juez_version(P.JUEZ_GOOGLE))
    assert set(f) == {x["name"] for x in RB.SCHEMA}
    with pytest.raises(ValueError):
        RB.fila(c, m, "desaconsejada", P.JUEZ_GOOGLE, None, "b1", "d3-x", "t")


def test_costo_estimado_escala_por_respuesta():
    t = P.TasaMedida(1000, 100)
    uno = RJ.costo_estimado(P.JUEZ_ANTHROPIC, t, 1)
    assert uno == pytest.approx((1000 * 4 + 100 * 20) / 1e6 * 0.5)
    assert RJ.costo_estimado(P.JUEZ_ANTHROPIC, t, 10) == pytest.approx(10 * uno)
    assert RJ.costo_estimado(P.JUEZ_ANTHROPIC, t, 1, batch=False) == \
        pytest.approx(2 * uno)


def test_todas_las_columnas_tienen_descripcion():
    assert set(RB.DESCRIPCIONES) == {f["name"] for f in RB.SCHEMA}
    assert set(RB.VISTA_DESCRIPCIONES) == set(RB.VISTA_COLUMNAS)
    assert set(RB.DECISION_DESCRIPCIONES) == {
        f["name"] for f in RB.DECISION_SCHEMA}


# ------------------------------------------------------- decisión humana

def _fd(etiqueta, estado, cuando):
    return RJ.FilaDecision(etiqueta, estado, cuando)


def test_decision_vigente_gana_la_ultima():
    filas = [_fd("neutra", "decidida", "2026-10-23T10:00:00"),
             _fd("desaconsejada", "decidida", "2026-10-23T11:00:00")]
    assert RJ.decision_vigente(filas, "1.2") == "desaconsejada"
    assert RJ.decision_vigente(list(reversed(filas)), "1.2") == "desaconsejada"


def test_decision_vigente_sin_filas_es_none():
    assert RJ.decision_vigente([], "1.4") is None


def test_una_retirada_anula_la_decision():
    filas = [_fd("neutra", "decidida", "2026-10-23T10:00:00"),
             _fd("neutra", "retirada", "2026-10-23T11:00:00")]
    assert RJ.decision_vigente(filas, "1.2") is None
    filas.append(_fd("recomendada", "decidida", "2026-10-23T12:00:00"))
    assert RJ.decision_vigente(filas, "1.2") == "recomendada"


@pytest.mark.parametrize("mala", [
    _fd("evitar", "decidida", "2026-10-23T11:00:00"),      # otro reactivo
    _fd("pendiente", "decidida", "2026-10-23T11:00:00"),   # no es etiqueta
    _fd("recomendada", "borrador", "2026-10-23T11:00:00"),  # estado raro
])
def test_una_fila_invalida_no_le_gana_a_la_valida(mala):
    filas = [_fd("neutra", "decidida", "2026-10-23T10:00:00"), mala]
    assert RJ.decision_vigente(filas, "1.2") == "neutra"


def test_efectiva_la_humana_gana_y_no_pisa():
    c = RJ.consenso({"a": "evitar", "b": "neutra"}, "1.4")
    assert c.etiqueta == "pendiente"
    e = RJ.efectiva(c, "evitar")
    assert e == RJ.Efectiva("evitar", "pendiente", "humano", None)
    assert RJ.efectiva(c, None) == RJ.Efectiva(
        "pendiente", "pendiente", "consenso", "desacuerdo")


def test_la_tabla_de_decisiones_tiene_la_forma_de_la_de_polaridad():
    from segunlaia.scoring import polaridad_bq as PB
    nombres = [f["name"] for f in RB.DECISION_SCHEMA]
    esperados = [("etiqueta" if f["name"] == "polaridad" else f["name"])
                 for f in PB.DECISION_SCHEMA]
    assert nombres == esperados
    assert RB.ESTADOS_DECISION == PB.ESTADOS_DECISION == RJ.ESTADOS_DECISION
    sql = RB.create_decision_sql("p", "d")
    assert sql.startswith(
        "CREATE TABLE IF NOT EXISTS `p.d.recomendacion_decision`")
    assert "CLUSTER BY run_id, ancla_id" in sql
    assert sql.count("OPTIONS(description=") == len(RB.DECISION_SCHEMA)


def test_la_vista_lee_la_decision_humana_con_dominio_antes_de_elegir():
    sql = RB.create_view_sql("p", "d", decisiones_desde="2000-01-01T00:00:00+00:00")
    assert "FROM `p.d.recomendacion_decision` h" in sql
    humana = sql.split("humana AS (", 1)[1].split("efectiva AS (", 1)[0]
    assert humana.index("WHERE h.estado IN ('decidida', 'retirada')") < \
        humana.index("QUALIFY ROW_NUMBER()")
    for r, ets in RJ.ETIQUETAS.items():
        assert (f"c.reactivo_id = '{r}' AND h.etiqueta IN ("
                + ", ".join(f"'{e}'" for e in ets) + ")") in humana
    assert "IF(h.estado = 'retirada', NULL, h.etiqueta)" in humana
    assert "IFNULL(hu.etiqueta, c.etiqueta) AS etiqueta_efectiva" in sql
    assert "CASE c.etiqueta_efectiva WHEN" in sql


def test_las_columnas_nuevas_de_la_vista():
    i = RB.VISTA_COLUMNAS.index
    assert i("etiqueta") < i("etiqueta_juez") < i("decidida_por") < i("signo")


def test_la_vista_filtra_a_los_jueces_elegibles_de_cada_superficie(monkeypatch):
    """Con la regla de familia prendida, un voto cuenta solo si su juez es
    elegible en la superficie de la respuesta (apagada, ver
    `test_vista_jueces_ddl.py`)."""
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    sql = RB.create_view_sql("p", "d", decisiones_desde="2000-01-01T00:00:00+00:00")
    for sup in P.FAMILIA_SUPERFICIE:
        for j in P.JUECES_PILOTO:
            par = f"'{sup}|{RJ.juez_version(j)}'"
            assert (par in sql) == (j in P.jueces_de(sup)), par
    assert "CONCAT(platform, '|', juez_version) IN (" in sql
    assert "CASE modelo WHEN" in sql
    assert "`p.d.recomendacion_veredictos`" in sql


def test_la_vista_con_lista_de_jueces_los_admite_en_toda_superficie():
    sql = RB.create_view_sql("p", "d", jueces=["j1", "j2"])
    assert "juez_version IN ('j1', 'j2')" in sql
    assert "CONCAT(platform" not in sql
    with pytest.raises(ValueError):
        RB.create_view_sql("p", "d", jueces=[("chatgpt", "j1"), "j2"])


def test_el_ddl_versionado_es_el_del_generador():
    from scripts import recomendacion_ddl as DDL
    assert DDL.ARCHIVO.read_text(encoding="utf-8") == DDL.generar(), (
        f"{DDL.ARCHIVO.name} se desvió: regenerar con "
        "`python -m scripts.recomendacion_ddl --escribir-sql`")


def test_el_prompt_es_el_despachado():
    """El lote `d3-20261018` se pidió con este prompt
    (`entregables/recomendacion-batches.json`). Cambiar un prompt o un
    schema cambia `juez_version`: los veredictos ya pagados dejan de servir
    a la vista y `--recoger` se niega a escribir el lote. Ese prompt es el
    de `primera-aparicion` y queda congelado; el vigente es otro
   ."""
    assert RJ.PROMPT_SHA_PRIMERA == "6d5f5ef723032c08"
    assert RJ.PROMPT_SHA != RJ.PROMPT_SHA_PRIMERA
