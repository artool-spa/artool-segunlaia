"""Las apariciones, corridas POR BIGQUERY con datos en línea (cero bytes).

Mismo patrón que `test_vista_viva.py`: el SQL real de
`atribucion.apariciones_sql` / `supresiones.menciones_que_cuentan_sql` /
`atribucion.decisiones_sql`, con `raw_responses`, `menciones` y
`polaridad_revision` reemplazadas por `UNNEST`. Ninguna consulta lee una
tabla (se comprueba en cada job) ni escribe nada.

Los casos de D1 y D2 pasan por el código de cálculo de verdad
(`visibilidad_alpha.cargar_corpus_con_decisiones`,
`dimension_alpha.adjuntar_polaridades`, `visibilidad_categoria`) con un
cliente que solo cambia los nombres de las tablas.

Sin credenciales se salta; `SEGUNLAIA_EXIGIR_VIVA=1` lo vuelve rojo.
"""
from __future__ import annotations

import itertools
import os

import pytest

from segunlaia.scoring import atribucion as A
from segunlaia.scoring import formula as F
from segunlaia.scoring import supresiones as S
from segunlaia.scoring.visibilidad import visibilidad_categoria
from scripts import dimension_alpha as DA
from scripts import visibilidad_alpha as VA
from tests.scoring.test_vista_viva import _ancla, _lit, _unnest

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("SEGUNLAIA_EXIGIR_VIVA") == "1"
P, D = "p", "d"
RUN = "r1"
MV = "alias-v7+u-bb8ab51319ab"
T10, T11, T12 = ("2026-10-16 10:00:00", "2026-10-16 11:00:00",
                 "2026-10-16 12:00:00")

COLS_RAW = [("response_id", "STRING"), ("run_id", "STRING"),
            ("level", "STRING"), ("status", "STRING"),
            ("reactivo_id", "STRING"), ("category_id", "STRING"),
            ("platform", "STRING"), ("run_index", "INT64"),
            ("answer_text", "STRING")]
COLS_MEN = [("mencion_id", "STRING"), ("response_id", "STRING"),
            ("run_id", "STRING"), ("matcher_version", "STRING"),
            ("brand_id", "STRING"), ("mencion", "STRING"),
            ("pos_char", "INT64"), ("veces", "INT64"),
            ("dudosa_por", "STRING"), ("dudosa_tipo", "STRING")]
COLS_REV = [("ancla_id", "STRING"), ("run_id", "STRING"),
            ("estado", "STRING"), ("alcance", "STRING"),
            ("revisor", "STRING"), ("motivo", "STRING"),
            ("decidido_en", "TIMESTAMP"), ("response_id", "STRING"),
            ("brand_id", "STRING"), ("pos_char", "INT64"),
            ("largo", "INT64"), ("ancla_par", "STRING")]

#: «Alfa» (pos 1, largo 4) es de `a`; «Gama» (pos 20) es de `c`; «Beta»
#: (pos 36) aparece suelta. Una respuesta de 1.1 (D1) y otra de 1.3 (D2).
TEXTO = "Alfa lidera, luego Gama y al final Beta."
assert TEXTO[0:4] == "Alfa" and TEXTO[19:23] == "Gama" and TEXTO[35:39] == "Beta"
RESPUESTAS = [("x11", RUN, "category", "ok", "1.1", "cat", "chatgpt", 1, TEXTO),
              ("x13", RUN, "category", "ok", "1.3", "cat", "chatgpt", 1, TEXTO),
              ("xmarca", RUN, "brand", "ok", "1.1", "cat", "chatgpt", 1, TEXTO)]
MARCAS = ["a", "b", "c"]


def _men(rid, b, pos, mencion, dudosa_por=None, dudosa_tipo=None, mv=MV):
    return (f"m-{rid}-{b}-{pos}", rid, RUN, mv, b, mencion, pos, 1,
            dudosa_por, dudosa_tipo)


#: El matcher: `a` en 1 y `c` en 20, en las dos respuestas.
BASE = [_men(r, "a", 1, "Alfa") for r in ("x11", "x13")] + [
    _men(r, "c", 20, "Gama") for r in ("x11", "x13")]


def _rev(rid, b, pos, estado, t, largo=None, alcance="aparicion",
         ancla_par=None, coordenadas=True, ancla=None):
    return (ancla or _ancla(RUN, rid, b, pos), RUN, estado, alcance,
            "persona@ejemplo.org", None, t,
            rid if coordenadas else None, b if coordenadas else None,
            pos if coordenadas else None, largo, ancla_par)


def _negar(b, pos, t=T10):
    return [_rev(r, b, pos, "confirmado", t) for r in ("x11", "x13")]


def _crear(b, pos, largo, t=T10):
    """«Es otra marca»: el tramo de `pos` pasa a `b` en las dos respuestas."""
    return [_rev(r, b, pos, "rechazado", t, largo=largo) for r in ("x11", "x13")]


# --------------------------------------------------------------------------
# El arnés
# --------------------------------------------------------------------------

class ClienteEnLinea:
    """El cliente real con las tres tablas cambiadas por `UNNEST`."""
    def __init__(self, cliente, menciones, revision, respuestas=RESPUESTAS):
        self.cliente = cliente
        self.ctes = {"raw_responses": ("t_raw", _unnest(COLS_RAW, respuestas)),
                     "menciones": ("t_men", _unnest(COLS_MEN, menciones)),
                     "polaridad_revision": ("t_rev",
                                            _unnest(COLS_REV, revision))}
        self.jobs = []

    def query(self, sql, job_config=None):
        from google.cloud import bigquery
        for tabla, (cte, _) in self.ctes.items():
            sql = sql.replace(f"`{P}.{D}.{tabla}`", cte)
        assert f"`{P}.{D}." not in sql, "quedó una tabla real sin reemplazar"
        con = ",\n".join(f"{cte} AS ({cuerpo})"
                         for cte, cuerpo in self.ctes.values())
        cfg = job_config or bigquery.QueryJobConfig()
        cfg.use_query_cache = False
        job = self.cliente.query(f"WITH {con}\n{sql}", job_config=cfg)
        self.jobs.append(job)
        return job

    def filas(self, sql, **params):
        from google.cloud import bigquery
        p = [bigquery.ScalarQueryParameter("run_id", "STRING", RUN),
             bigquery.ScalarQueryParameter("matcher_version", "STRING", MV)]
        job = self.query(sql, bigquery.QueryJobConfig(query_parameters=p))
        filas = [dict(f) for f in job.result()]
        self.sin_tablas()
        return filas

    def sin_tablas(self):
        for job in self.jobs:
            job.result()
            assert not job.referenced_tables, (
                f"la consulta leyó tablas reales {job.referenced_tables}")


@pytest.fixture(scope="module")
def cliente():
    try:
        from google.cloud import bigquery
        c = bigquery.Client(project="mi-proyecto")
        c.query("SELECT 1").result()
    except Exception as e:
        motivo = f"no se pudo abrir BigQuery: {e!r} — queda sin verificar " \
                 f"todo este archivo"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    return c


def _apariciones(cliente, menciones, revision):
    c = ClienteEnLinea(cliente, menciones, revision)
    return c.filas(f"SELECT * FROM {A.apariciones_sql(P, D)} "
                   f"ORDER BY response_id, pos_char, brand_id")


def _cuentan(cliente, menciones, revision, rid="x11"):
    """`(brand_id, pos_char, origen)` de las que cuentan en `rid`."""
    c = ClienteEnLinea(cliente, menciones, revision)
    filas = c.filas(f"SELECT * FROM {S.menciones_que_cuentan_sql(P, D)} "
                    f"ORDER BY response_id, pos_char, brand_id")
    return [(f["brand_id"], f["pos_char"], f["origen"])
            for f in filas if f["response_id"] == rid]


def _corpus(cliente, menciones, revision, formula):
    c = ClienteEnLinea(cliente, menciones, revision)
    corpus, dec = VA.cargar_corpus_con_decisiones(c, P, D, RUN, MV, formula)
    c.sin_tablas()
    return corpus, dec


def _d1(cliente, menciones, revision):
    corpus, dec = _corpus(cliente, menciones, revision, F.vis_f3())
    rs = [r for _, r in corpus["cat"]]
    q = visibilidad_categoria(rs, MARCAS, pesos={"chatgpt": 1.0},
                              formula=F.vis_f3())
    return {b: q[b].visibilidad for b in MARCAS}, rs, dec


def _pol(b, pos, eliminada=False):
    return {"response_id": "x13", "brand_id": b, "pos_char": pos,
            "polaridad": "positivo", "mencion_eliminada": eliminada}


def _d2(cliente, menciones, revision, polaridades):
    corpus, _ = _corpus(cliente, menciones, revision, F.conf_f3())
    corpus = DA.adjuntar_polaridades(corpus, polaridades, {"cat": MARCAS},
                                     con_regla_atribucion=True)
    rs = [r for _, r in corpus["cat"]]
    q = visibilidad_categoria(rs, MARCAS, pesos={"chatgpt": 1.0},
                              formula=F.conf_f3())
    return {b: q[b].visibilidad for b in MARCAS}


# --------------------------------------------------------------------------
# (d) cuenta() contra el CASE, en toda la tabla de verdad
# --------------------------------------------------------------------------

def test_d_cuenta_y_el_case_coinciden_en_toda_la_tabla(cliente):
    casos = list(itertools.product(A.ORIGENES, (None, "larga"),
                                   (None,) + A.DECISIONES))
    filas = ", ".join(
        f"STRUCT({_lit(o, 'STRING')} AS origen, {_lit(d, 'STRING')} AS "
        f"dudosa_por, {_lit(x, 'STRING')} AS decision, {i} AS i)"
        for i, (o, d, x) in enumerate(casos))
    c = ClienteEnLinea(cliente, [], [])
    res = c.filas(f"SELECT i, {A.CUENTA_SQL} AS cuenta "
                  f"FROM UNNEST([{filas}]) ORDER BY i")
    assert len(res) == len(casos) == 12
    for (o, d, x), f in zip(casos, res):
        assert f["cuenta"] is A.cuenta(o, d, x), (o, d, x)


# --------------------------------------------------------------------------
# Apariciones
# --------------------------------------------------------------------------

def test_sin_decisiones_son_las_filas_del_matcher_de_nivel_categoria(cliente):
    filas = _apariciones(cliente, BASE + [_men("xmarca", "a", 1, "Alfa")], [])
    assert [(f["response_id"], f["brand_id"], f["origen"], f["cuenta"])
            for f in filas] == [("x11", "a", "matcher", True),
                                ("x11", "c", "matcher", True),
                                ("x13", "a", "matcher", True),
                                ("x13", "c", "matcher", True)]
    f = filas[0]
    assert f["ancla_id"] == _ancla(RUN, "x11", "a", 1)
    assert (f["reactivo_id"], f["category_id"], f["platform"]) == (
        "1.1", "cat", "chatgpt")
    assert (f["largo"], f["mencion"], f["decision"]) == (4, "Alfa", None)


def test_otra_matcher_version_no_entra(cliente):
    otra = [_men("x11", "b", 36, "Beta", mv="alias-v6+u-2aaefb9bb6a0")]
    assert [f["brand_id"] for f in _apariciones(cliente, BASE + otra, [])
            if f["response_id"] == "x11"] == ["a", "c"]


def test_la_creacion_es_una_aparicion_de_origen_persona(cliente):
    rev = [_rev("x11", "b", 1, "rechazado", T10, largo=4,
                ancla_par=_ancla(RUN, "x11", "a", 1))]
    filas = [f for f in _apariciones(cliente, BASE, rev)
             if f["response_id"] == "x11"]
    b = next(f for f in filas if f["brand_id"] == "b")
    assert (b["origen"], b["mencion"], b["veces"], b["largo"]) == (
        "persona", "Alfa", 1, 4)
    assert b["mencion_id"] == "persona:" + _ancla(RUN, "x11", "b", 1)
    assert (b["decision"], b["cuenta"], b["dudosa_por"]) == (
        "es_la_marca", True, None)
    assert b["ancla_par"] == _ancla(RUN, "x11", "a", 1)
    assert b["decision_revisor"] == "persona@ejemplo.org"


def test_largo_nulo_no_crea(cliente):
    """«Es la marca» sin `largo` es una decisión sobre una fila del matcher;
    sin fila del matcher, no hay aparición."""
    rev = [_rev("x11", "b", 1, "rechazado", T10)]
    assert "b" not in {f["brand_id"] for f in _apariciones(cliente, BASE, rev)}


def test_coordenadas_que_no_calzan_con_el_ancla_no_crean(cliente):
    otra = _ancla(RUN, "x11", "b", 2)
    rev = [_rev("x11", "b", 1, "rechazado", T10, largo=4, ancla=otra)]
    assert "b" not in {f["brand_id"] for f in _apariciones(cliente, BASE, rev)}


def test_una_creacion_en_una_respuesta_de_nivel_marca_no_entra(cliente):
    rev = [_rev("xmarca", "b", 1, "rechazado", T10, largo=4)]
    assert "xmarca" not in {f["response_id"]
                            for f in _apariciones(cliente, BASE, rev)}


def test_ultima_fila_de_otro_alcance_es_sin_decision(cliente):
    rev = [_rev("x11", "a", 1, "confirmado", T10),
           _rev("x11", "a", 1, "confirmado", T11, alcance="alias")]
    a = next(f for f in _apariciones(cliente, BASE, rev)
             if (f["response_id"], f["brand_id"]) == ("x11", "a"))
    assert (a["decision"], a["cuenta"]) == (None, True)


def test_la_retirada_se_ve_y_no_es_decision(cliente):
    rev = [_rev("x11", "a", 1, "confirmado", T10),
           _rev("x11", "a", 1, "retirada", T11)]
    a = next(f for f in _apariciones(cliente, BASE, rev)
             if (f["response_id"], f["brand_id"]) == ("x11", "a"))
    assert (a["decision"], a["cuenta"]) == (None, True)
    assert a["retirada_por"] == "persona@ejemplo.org"
    assert a["decision_revisor"] is None and a["ancla_par"] is None


def test_hermana_de_un_alias_compartido(cliente):
    men = BASE + [_men("x11", "b", 36, "Beta", "d", "alias_compartido"),
                  _men("x11", "d", 36, "Beta", "b", "alias_compartido")]
    filas = {f["brand_id"]: f for f in _apariciones(cliente, men, [])
             if f["response_id"] == "x11"}
    assert filas["b"]["ancla_hermana_id"] == _ancla(RUN, "x11", "d", 36)
    assert filas["d"]["ancla_hermana_id"] == _ancla(RUN, "x11", "b", 36)
    assert filas["a"]["ancla_hermana_id"] is None
    assert not filas["b"]["cuenta"] and not filas["d"]["cuenta"]


# --------------------------------------------------------------------------
# Lo que cuenta: una por marca, la de menor pos_char
# --------------------------------------------------------------------------

def test_dudosa_sin_decidir_no_cuenta_y_con_es_la_marca_si(cliente):
    men = BASE + [_men("x11", "b", 36, "Beta", "bb", "nombre_largo")]
    assert ("b", 36, "matcher") not in _cuentan(cliente, men, [])
    rev = [_rev("x11", "b", 36, "rechazado", T10)]
    assert ("b", 36, "matcher") in _cuentan(cliente, men, rev)


def test_dos_anclas_de_b_queda_la_de_menor_pos_char(cliente):
    """Persona en 1 (el tramo de a) y matcher en 36: queda 1. Y al revés:
    persona en 36 y matcher en 20: queda 20."""
    men = BASE + [_men("x11", "b", 36, "Beta")]
    rev = _negar("a", 1) + _crear("b", 1, 4)
    assert _cuentan(cliente, men, rev) == [("b", 1, "persona"),
                                           ("c", 20, "matcher")]
    men = [_men("x11", "b", 20, "Gama")]
    rev = [_rev("x11", "b", 36, "rechazado", T10, largo=4)]
    assert _cuentan(cliente, men, rev) == [("b", 20, "matcher")]


def test_creacion_con_fila_posterior_del_matcher_no_duplica(cliente):
    """El alias de b se agrega y el matcher encuentra el mismo tramo: misma
    ancla, una sola aparición, de origen matcher, decidida."""
    rev = _negar("a", 1) + _crear("b", 1, 4)
    men = BASE + [_men(r, "b", 1, "Alfa") for r in ("x11", "x13")]
    filas = [f for f in _apariciones(cliente, men, rev)
             if (f["response_id"], f["brand_id"]) == ("x11", "b")]
    assert len(filas) == 1
    assert (filas[0]["origen"], filas[0]["decision"]) == (
        "matcher", "es_la_marca")
    assert _cuentan(cliente, men, rev) == [("b", 1, "matcher"),
                                           ("c", 20, "matcher")]


# --------------------------------------------------------------------------
# (c) D1 y D2 por el código de cálculo
# --------------------------------------------------------------------------

def test_c_negar_una_no_dudosa_la_saca_de_d1_y_de_d2(cliente):
    base, _, _ = _d1(cliente, BASE, [])
    assert base["a"] == 100.0 and base["c"] == 80.0
    d1, rs, dec = _d1(cliente, BASE, _negar("a", 1))
    assert d1["a"] == 0.0 and d1["c"] == 100.0
    assert rs[0].menciones == {"c": 20}
    assert dec.version.startswith("atr-2+")
    # La vista ya la da por eliminada: no está en el corpus, no se descuenta
    # otra vez ni levanta.
    d2 = _d2(cliente, BASE, _negar("a", 1),
             [_pol("a", 1, eliminada=True), _pol("c", 20)])
    assert d2["a"] == 0.0 and d2["c"] == 100.0


def test_c_crear_suma_a_b_en_d1_y_en_d2_exige_juicio(cliente):
    rev = _negar("a", 1) + _crear("b", 1, 4)
    d1, rs, _ = _d1(cliente, BASE, rev)
    assert rs[0].menciones == {"b": 1, "c": 20}
    assert d1["b"] == 100.0 and d1["a"] == 0.0
    with pytest.raises(DA.FaltanJuicios, match="faltan 1 anclas"):
        _d2(cliente, BASE, rev, [_pol("a", 1, eliminada=True), _pol("c", 20)])
    d2 = _d2(cliente, BASE, rev, [_pol("a", 1, eliminada=True),
                                  _pol("b", 1), _pol("c", 20)])
    assert d2["b"] == 100.0


def test_c_la_retirada_deshace_la_creacion_y_la_negacion(cliente):
    rev = (_negar("a", 1) + _crear("b", 1, 4)
           + [_rev(r, "b", 1, "retirada", T11) for r in ("x11", "x13")]
           + [_rev(r, "a", 1, "retirada", T12) for r in ("x11", "x13")])
    d1, rs, dec = _d1(cliente, BASE, rev)
    assert rs[0].menciones == {"a": 1, "c": 20}
    assert d1["a"] == 100.0 and d1["b"] == 0.0
    assert dec.version == A.vacio(RUN).version


def test_c_la_mencion_de_la_vista_eliminada_que_si_esta_en_el_corpus_detiene(
        cliente):
    """Las apariciones no tienen la negación (p. ej. de otro alcance) y la
    vista sí: discrepan y el cálculo se detiene."""
    with pytest.raises(DA.AtribucionDiscrepa):
        _d2(cliente, BASE, [], [_pol("a", 1, eliminada=True), _pol("c", 20)])


# --------------------------------------------------------------------------
# Decisiones leídas de la tabla
# --------------------------------------------------------------------------

def test_decisiones_cargadas_son_las_vigentes(cliente):
    rev = (_negar("a", 1) + _crear("b", 1, 4)
           + [_rev("x13", "b", 1, "retirada", T11),
              _rev("x11", "c", 20, "confirmado", T10, alcance="par"),
              _rev("x11", "a", 1, "sospecha", T12)])
    dec = A.cargar(ClienteEnLinea(cliente, BASE, rev), P, D, RUN)
    esperado = sorted([
        (_ancla(RUN, "x13", "a", 1), "no_es_la_marca", None),
        (_ancla(RUN, "x11", "b", 1), "es_la_marca", 4)])
    assert list(dec.filas) == esperado


def test_las_decisiones_de_otra_corrida_no_se_aplican(cliente):
    """Mismas coordenadas, otra corrida: su ancla es otra y no decide nada
    aquí, ni como negación ni como creación."""
    otra = [(_ancla("r2", r, b, 1), "r2", est, "aparicion", "persona@ejemplo.org",
             None, T10, r, b, 1, largo, None)
            for r in ("x11", "x13")
            for b, est, largo in (("a", "confirmado", None),
                                  ("b", "rechazado", 4))]
    assert _cuentan(cliente, BASE, otra) == [("a", 1, "matcher"),
                                             ("c", 20, "matcher")]
    dec = A.cargar(ClienteEnLinea(cliente, BASE, otra), P, D, RUN)
    assert len(dec) == 0
