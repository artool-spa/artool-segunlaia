"""La vista `recomendacion_consenso_vigente`, corrida en BigQuery con datos en
línea (cero bytes): sus tres tablas se reemplazan por `UNNEST`. Compara la
vista contra `recomendacion_juez` caso por caso: el consenso de los jueces
(`consenso`), la decisión humana vigente (`decision_vigente`) y la etiqueta
efectiva (`efectiva`).

Sin credenciales se salta; `SEGUNLAIA_EXIGIR_VIVA=1` lo vuelve rojo.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ
from tests.scoring.test_vista_viva import _unnest

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("SEGUNLAIA_EXIGIR_VIVA") == "1"
#: juez_version -> modelo, de los jueces de base.
MODELO = {RJ.juez_version(j): j.modelo for j in P.JUECES_PILOTO}
FAMILIA = {RJ.juez_version(j): j.familia for j in P.JUECES_PILOTO}
_POR_MODELO = {j.modelo: RJ.juez_version(j) for j in P.JUECES_PILOTO}
LUNA = _POR_MODELO["gpt-6-luna"]
FLASH = _POR_MODELO["gemini-3.8-flash"]
OPUS = _POR_MODELO["claude-opus-5-5"]
AJENO = "rec-otro@default-v1+p-0000000000000000"
PARES = set(RJ.pares_elegibles())

#: (ancla, reactivo, superficie, [(juez, etiqueta)], última revisión de
#: atribución o None, [(etiqueta, estado, decidido_en)] de decisión humana)
CASOS = [
    ("A3", "1.4", "perplexity",
     [(LUNA, "evitar"), (FLASH, "evitar"), (OPUS, "evitar")], None, []),
    ("A21", "1.4", "perplexity",
     [(LUNA, "evitar"), (FLASH, "evitar"), (OPUS, "neutra")], None, []),
    ("A111", "1.4", "perplexity",
     [(LUNA, "evitar"), (FLASH, "neutra"), (OPUS, "considerar")], None, []),
    ("A2d", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra")], None, []),
    ("A2u", "1.2", "perplexity",
     [(LUNA, "desaconsejada"), (FLASH, "desaconsejada")], None, []),
    ("A1", "1.2", "perplexity", [(LUNA, "recomendada")], None, []),
    # el juez ajeno no vota: queda 1 contra 1
    ("Aaj", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra"), (AJENO, "neutra")], None, []),
    # una etiqueta del otro reactivo no vota
    ("Adom", "1.4", "perplexity",
     [(LUNA, "considerar"), (FLASH, "considerar"), (OPUS, "recomendada")],
     None, []),
    ("Aeli", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "recomendada"), (OPUS, "recomendada")],
     "confirmado", []),
    ("Aret", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "recomendada"), (OPUS, "recomendada")],
     "retirada", []),
    # sin regla de familia: en chatgpt luna (openai) también vota
    ("Afam", "1.2", "chatgpt",
     [(LUNA, "desaconsejada"), (FLASH, "desaconsejada"), (OPUS, "neutra")],
     None, []),
    # --- decisión humana ---
    # sin mayoría: decide la persona
    ("Hdec", "1.4", "perplexity",
     [(LUNA, "evitar"), (FLASH, "neutra"), (OPUS, "considerar")], None,
     [("evitar", "decidida", "2026-10-23 10:00:00")]),
    # corrige su decisión: gana la última
    ("Hcor", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra")], None,
     [("neutra", "decidida", "2026-10-23 10:00:00"),
      ("desaconsejada", "decidida", "2026-10-23 11:00:00")]),
    # retira: vuelve al consenso (pendiente)
    ("Hret", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra")], None,
     [("neutra", "decidida", "2026-10-23 10:00:00"),
      ("neutra", "retirada", "2026-10-23 11:00:00")]),
    # una etiqueta del otro reactivo no le gana a la decisión válida anterior
    ("Hdom", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra")], None,
     [("recomendada", "decidida", "2026-10-23 10:00:00"),
      ("evitar", "decidida", "2026-10-23 11:00:00")]),
    # un estado desconocido tampoco
    ("Hest", "1.2", "perplexity",
     [(LUNA, "recomendada"), (FLASH, "neutra")], None,
     [("neutra", "decidida", "2026-10-23 10:00:00"),
      ("recomendada", "borrador", "2026-10-23 11:00:00")]),
    # sobre una mayoría: la persona también gana
    ("Hmay", "1.4", "perplexity",
     [(LUNA, "evitar"), (FLASH, "evitar"), (OPUS, "neutra")], None,
     [("considerar", "decidida", "2026-10-23 10:00:00")]),
]

COLS_VER = [(f["name"], f["type"]) for f in RB.SCHEMA]
COLS_REV = [("ancla_id", "STRING"), ("estado", "STRING"),
            ("decidido_en", "TIMESTAMP")]
COLS_DEC = [(f["name"], f["type"]) for f in RB.DECISION_SCHEMA]


def _filas():
    ver, rev, dec = [], [], []
    for ancla, reactivo, sup, votos, revision, humanas in CASOS:
        for jv, et in votos:
            fila = {"veredicto_id": f"{ancla}|{jv}", "ancla_id": ancla,
                    "run_id": "r", "response_id": f"resp-{ancla}",
                    "brand_id": "b", "pos_char": 1, "mencion": "B",
                    "matcher_version": "mv", "reactivo_id": reactivo,
                    "platform": sup, "categoria": "banca",
                    "etiqueta": et, "juez_version": jv,
                    "modelo": MODELO.get(jv, "otro"),
                    "modelo_efectivo": None, "prompt_sha": RJ.PROMPT_SHA,
                    "batch_id": None, "lote": "t",
                    "creado_en": "2026-10-18 00:00:00"}
            ver.append([fila[c] for c, _ in COLS_VER])
        if revision:
            rev.append([ancla, "confirmado", "2026-10-18 10:00:00"])
            if revision == "retirada":
                rev.append([ancla, "retirada", "2026-10-18 11:00:00"])
        for et, estado, cuando in humanas:
            fila = {"ancla_id": ancla, "run_id": "r", "etiqueta": et,
                    "estado": estado, "revisor": "p@ejemplo.org",
                    "motivo": None, "decidido_en": cuando}
            dec.append([fila[c] for c, _ in COLS_DEC])
    return ver, rev, dec


def _esperado(reactivo, sup, votos, humanas):
    validas = RJ.dominio(reactivo)
    propios = {jv: e for jv, e in votos
               if (sup, jv) in PARES and e in validas}
    c = RJ.consenso(propios, reactivo)
    h = RJ.decision_vigente(
        [RJ.FilaDecision(et, est, cuando) for et, est, cuando in humanas],
        reactivo)
    return c, RJ.efectiva(c, h), len(propios)


@pytest.fixture(scope="module")
def vista():
    try:
        from google.cloud import bigquery
        cliente = bigquery.Client(project="mi-proyecto")
        cliente.query("SELECT 1").result()
    except Exception as e:
        motivo = f"sin BigQuery: la vista de D3 queda sin correr ({e!r})"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    ver, rev, dec = _filas()
    sql = RB.create_view_sql("p", "d", decisiones_desde="2000-01-01T00:00:00+00:00")
    cuerpo = sql.split(") AS\n", 1)[1]
    cuerpo = cuerpo.replace("`p.d.recomendacion_veredictos`",
                            f"({_unnest(COLS_VER, ver)})")
    cuerpo = cuerpo.replace("`p.d.polaridad_revision`",
                            f"({_unnest(COLS_REV, rev)})")
    cuerpo = cuerpo.replace("`p.d.recomendacion_decision`",
                            f"({_unnest(COLS_DEC, dec)})")
    assert "`p.d." not in cuerpo
    job = cliente.query(cuerpo, job_config=bigquery.QueryJobConfig(
        use_query_cache=False))
    filas = {f["ancla_id"]: dict(f) for f in job.result()}
    assert not job.referenced_tables
    return filas


def test_una_fila_por_ancla_con_las_columnas_declaradas(vista):
    assert set(vista) == {c[0] for c in CASOS}
    for f in vista.values():
        assert tuple(f) == RB.VISTA_COLUMNAS


@pytest.mark.parametrize("caso", CASOS, ids=lambda c: c[0])
def test_la_vista_es_la_regla_de_python(vista, caso):
    ancla, reactivo, sup, votos, _, humanas = caso
    c, e, n = _esperado(reactivo, sup, votos, humanas)
    f = vista[ancla]
    assert f["n_jueces"] == n
    assert f["etiqueta_juez"] == c.etiqueta
    assert (f["etiqueta"], f["decidida_por"], f["motivo_pendiente"]) == (
        e.etiqueta, e.decidida_por, e.motivo_pendiente)
    assert f["unanime"] == bool(c.unanime)
    assert f["signo"] == RJ.SIGNO.get(e.etiqueta)


def test_el_juez_ajeno_y_la_etiqueta_fuera_de_dominio_no_votan(vista):
    assert vista["Aaj"]["n_jueces"] == 2
    assert vista["Adom"]["n_jueces"] == 2
    assert vista["Adom"]["etiqueta"] == "considerar"


def test_sin_regla_de_familia_luna_vota_en_chatgpt(vista):
    f = vista["Afam"]
    assert f["n_jueces"] == 3 and LUNA in f["jueces"]
    assert f["etiqueta"] == "desaconsejada"


def test_la_decision_humana_gana_y_no_pisa(vista):
    f = vista["Hdec"]
    assert (f["etiqueta"], f["etiqueta_juez"], f["decidida_por"]) == (
        "evitar", "pendiente", "humano")
    assert f["motivo_pendiente"] is None and f["signo"] == -1
    assert vista["Hcor"]["etiqueta"] == "desaconsejada"
    assert vista["Hmay"]["etiqueta"] == "considerar"
    assert vista["Hmay"]["etiqueta_juez"] == "evitar"


def test_la_retirada_devuelve_al_consenso(vista):
    f = vista["Hret"]
    assert (f["etiqueta"], f["decidida_por"], f["motivo_pendiente"]) == (
        "pendiente", "consenso", "desacuerdo")
    assert f["signo"] is None


def test_una_fila_invalida_no_le_gana_a_la_decision_anterior(vista):
    assert vista["Hdom"]["etiqueta"] == "recomendada"
    assert vista["Hest"]["etiqueta"] == "neutra"


def test_mencion_eliminada_lee_la_ultima_revision(vista):
    assert vista["Aeli"]["mencion_eliminada"] is True
    assert vista["Aret"]["mencion_eliminada"] is False
    assert vista["A3"]["mencion_eliminada"] is False
