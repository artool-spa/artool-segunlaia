"""Atribución: la regla en Python, la frontera con el back-office, la huella
de decisiones, la fórmula y la guardia de doble descuento. Sin BigQuery.

Lo que el SQL significa al correrlo (apariciones, una por marca, retirada,
creación, tabla de verdad del `CASE`) está en `test_atribucion_viva.py`.
"""
from __future__ import annotations

import inspect
import itertools
import json
import re
import types

import pytest

from segunlaia.scoring import atribucion as A
from segunlaia.scoring import formula as F
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring import polaridad_bq as B
from segunlaia.scoring import supresiones as S
from segunlaia.scoring.visibilidad import Respuesta
from scripts import dimension_alpha as DA
from scripts import polaridad_piloto as PP
from scripts import visibilidad_alpha as VA
from scripts.ddl import generar_revision_coordenadas as G

MV = "alias-v7+u-bb8ab51319ab"


# --------------------------------------------------------------------------
# cuenta(): la tabla de C11 § 1
# --------------------------------------------------------------------------

@pytest.mark.parametrize("origen, dudosa_por, decision, esperado", [
    ("matcher", None, "no_es_la_marca", False),
    ("matcher", "larga", "no_es_la_marca", False),
    ("persona", None, "no_es_la_marca", False),
    ("matcher", None, "es_la_marca", True),
    ("matcher", "larga", "es_la_marca", True),
    ("persona", None, "es_la_marca", True),
    ("matcher", None, None, True),
    ("matcher", "larga", None, False),
    ("persona", None, None, False),
])
def test_cuenta_sigue_la_tabla_del_contrato(origen, dudosa_por, decision,
                                            esperado):
    assert A.cuenta(origen, dudosa_por, decision) is esperado


@pytest.mark.parametrize("args", [("juez", None, None),
                                  ("matcher", None, "rechazado"),
                                  ("matcher", None, "retirada")])
def test_cuenta_rechaza_valores_fuera_de_dominio(args):
    """El vocabulario de la tabla (`rechazado`, `retirada`) no es una
    decisión: confundirlos haría contar lo retirado."""
    with pytest.raises(A.ErrorAtribucion):
        A.cuenta(*args)


def test_el_case_del_sql_nombra_las_mismas_tres_columnas_y_valores():
    assert A.CUENTA_SQL.startswith("CASE ")
    for c in ("decision", "origen", "dudosa_por", "'no_es_la_marca'",
              "'es_la_marca'", "'matcher'"):
        assert c in A.CUENTA_SQL
    assert f"{A.CUENTA_SQL} AS cuenta" in A.apariciones_sql("p", "d")


# --------------------------------------------------------------------------
# estado(): precedencia
# --------------------------------------------------------------------------

@pytest.mark.parametrize("args, esperado", [
    (("matcher", "x", "no_es_la_marca", True, True), "no_es_la_marca"),
    (("persona", None, "es_la_marca", True, True), "asignada"),
    (("matcher", "x", "es_la_marca", True, True), "es_la_marca"),
    (("matcher", "x", None, True, True), "dudosa"),
    (("matcher", None, None, True, True), "sospecha"),
    (("matcher", None, None, False, True), "acordada"),
    (("matcher", None, None, False, False), "sin_juicio"),
])
def test_estado_toma_la_primera_condicion_que_se_cumple(args, esperado):
    assert A.estado(*args) == esperado


def test_estados_en_orden_y_cola_por_decidir():
    assert A.ESTADOS == ("no_es_la_marca", "asignada", "es_la_marca",
                         "dudosa", "sospecha", "acordada", "sin_juicio")
    assert A.ESTADOS_POR_DECIDIR == ("dudosa", "sospecha")


def test_cada_estado_es_alcanzable_y_cuenta_como_dice_el_contrato():
    cuenta_por_estado = {"no_es_la_marca": False, "asignada": True,
                         "es_la_marca": True, "dudosa": False,
                         "sospecha": True, "acordada": True,
                         "sin_juicio": True}
    vistos = {}
    for origen, dudosa, dec, sos, juz in itertools.product(
            A.ORIGENES, (None, "x"), A.DECISIONES + (None,),
            (False, True), (False, True)):
        if origen == "persona" and (dudosa is not None
                                    or dec != "es_la_marca"):
            continue   # una asignada existe solo con «es la marca»
        e = A.estado(origen, dudosa, dec, sos, juz)
        vistos.setdefault(e, set()).add(A.cuenta(origen, dudosa, dec))
    assert set(vistos) == set(A.ESTADOS)
    assert {e: v.pop() for e, v in vistos.items() if len(v) == 1} == (
        cuenta_por_estado)


def test_frontera_con_el_back_office():
    """Nombres y firmas que consume B1 (C11 § 1). Cambiarlos rompe el
    back-office."""
    assert list(inspect.signature(A.apariciones_sql).parameters)[:2] == [
        "project", "dataset"]
    assert list(inspect.signature(A.cuenta).parameters) == [
        "origen", "dudosa_por", "decision"]
    assert list(inspect.signature(A.estado).parameters) == [
        "origen", "dudosa_por", "decision", "sospecha", "juzgada"]
    sql = A.apariciones_sql("p", "d")
    for col in ("ancla_id", "run_id", "response_id", "reactivo_id",
                "category_id", "platform", "brand_id", "pos_char", "largo",
                "mencion", "veces", "origen", "mencion_id", "dudosa_por",
                "dudosa_tipo", "ancla_hermana_id", "decision",
                "decision_revisor", "decision_en", "decision_motivo",
                "ancla_par", "retirada_por", "retirada_en",
                "retirada_motivo", "cuenta"):
        assert re.search(rf"\b{col}\b", sql), col
    assert "@run_id" in sql and "@matcher_version" in sql


# --------------------------------------------------------------------------
# Decisiones: la huella
# --------------------------------------------------------------------------

def _dec(*filas):
    return A.Decisiones(tuple(filas), "r", "t")


def test_decisiones_vacias_tienen_huella_propia():
    assert A.vacio("r").version == "atr-0+e3b0c44298fc"
    assert len(A.vacio("r")) == 0


def test_la_huella_es_del_contenido():
    base = _dec(("a1", "no_es_la_marca", None), ("b2", "es_la_marca", 7))
    assert base.version.startswith("atr-2+")
    assert base.version == _dec(("a1", "no_es_la_marca", None),
                                ("b2", "es_la_marca", 7)).version
    otras = [
        _dec(("a1", "es_la_marca", None), ("b2", "es_la_marca", 7)),
        _dec(("a1", "no_es_la_marca", None), ("b2", "es_la_marca", 8)),
        _dec(("a1", "no_es_la_marca", None), ("b2", "es_la_marca", None)),
        _dec(("a1", "no_es_la_marca", None), ("b3", "es_la_marca", 7)),
        _dec(("a1", "no_es_la_marca", None)),
    ]
    assert len({o.version for o in otras} | {base.version}) == 6


@pytest.mark.parametrize("filas, motivo", [
    ((("b", "es_la_marca", None), ("a", "es_la_marca", None)), "ordenadas"),
    ((("a", "es_la_marca", None), ("a", "no_es_la_marca", None)), "repetida"),
    ((("a", "rechazado", None),), "fuera de dominio"),
    ((("a", "no_es_la_marca", 4),), "largo"),
    ((("a", "es_la_marca", 0),), "largo"),
])
def test_decisiones_incoherentes_levantan(filas, motivo):
    with pytest.raises(A.ErrorAtribucion, match=motivo):
        _dec(*filas)


def test_decision_de_un_ancla():
    d = _dec(("a1", "no_es_la_marca", None))
    assert d.decision("a1") == "no_es_la_marca" and d.decision("zz") is None


def _clave(decisiones):
    return IBQ.Clave(run_id="r", matcher_version=MV, formula=F.vis_f3(),
                     dimension="visibilidad", brand_id="b", category_id="c",
                     confianza="90", supresiones=decisiones)


def test_dimension_id_cambia_con_las_decisiones_y_no_sin_ellas():
    """(e) El mismo conjunto da el mismo id; otro conjunto, otro id; y el
    rótulo viaja en `supresiones_version`."""
    uno = _dec(("a1", "no_es_la_marca", None))
    otro = _dec(("a1", "es_la_marca", None))
    assert _clave(uno).dimension_id == _clave(
        _dec(("a1", "no_es_la_marca", None))).dimension_id
    assert _clave(uno).dimension_id != _clave(otro).dimension_id
    assert _clave(uno).dimension_id != _clave(A.vacio("r")).dimension_id
    assert _clave(uno).columnas()["supresiones_version"] == uno.version
    assert _clave(A.vacio("r")).columnas()["supresiones_version"] == (
        "atr-0+e3b0c44298fc")


def test_decisiones_sql_lee_la_ultima_fila_y_solo_decisiones():
    sql = " ".join(A.decisiones_sql("p", "d").split())
    assert "ORDER BY decidido_en DESC) = 1" in sql
    assert "WHERE run_id = @run_id" in sql
    assert "WHERE decision IS NOT NULL ORDER BY ancla_id" in sql
    assert "IF(decision = 'es_la_marca', largo, NULL) AS largo" in sql


# --------------------------------------------------------------------------
# La lectura del índice
# --------------------------------------------------------------------------

def test_menciones_que_cuentan_es_una_por_marca_la_de_menor_pos_char():
    sql = " ".join(S.menciones_que_cuentan_sql("p", "d").split())
    assert "WHERE a.cuenta" in sql
    assert ("QUALIFY ROW_NUMBER() OVER (PARTITION BY a.response_id, "
            "a.brand_id ORDER BY a.pos_char, a.ancla_id) = 1") in sql
    assert A.apariciones_sql("p", "d") in S.menciones_que_cuentan_sql("p", "d")


def test_el_despacho_de_jueces_lee_las_apariciones():
    sql = PP.sql_respuestas("p", "d")
    assert A.apariciones_sql("p", "d") in sql
    assert "JOIN `p.d.menciones`" not in sql
    assert "@run_id" in sql and "@matcher_version" in sql


class _Cli:
    """BigQuery falso: contesta a las decisiones con `decisiones` (una lista
    por llamada) y al corpus con `corpus`."""
    def __init__(self, corpus=(), decisiones=()):
        self.corpus, self.decisiones = list(corpus), list(decisiones)
        self.sql = []

    def query(self, sql, job_config=None):
        self.sql.append(sql)
        filas = (self.decisiones.pop(0) if "WHERE decision IS NOT NULL" in sql
                 else self.corpus)
        return types.SimpleNamespace(result=lambda: list(filas))


def _fila_corpus(rid, b, pos):
    return types.SimpleNamespace(
        response_id=rid, platform="chatgpt", category_id="cat", run_index=1,
        answer_text="x" * 50, reactivo_id="1.1", brand_id=b, pos_char=pos,
        largo_mencion=3)


def test_las_decisiones_se_leen_antes_y_despues_del_corpus():
    d = {"ancla_id": "a1", "decision": "no_es_la_marca", "largo": None}
    cli = _Cli([_fila_corpus("r1", "a", 1)], [[d], [d]])
    corpus, dec = VA.cargar_corpus_con_decisiones(
        cli, "p", "d", "run", MV, F.vis_f3())
    assert dec.version == _dec(("a1", "no_es_la_marca", None)).version
    assert [("decision IS NOT NULL" in s) for s in cli.sql] == [
        True, False, True]
    assert "WHERE a.cuenta" in cli.sql[1]


def test_si_las_decisiones_cambian_mientras_se_lee_no_hay_numero():
    d = {"ancla_id": "a1", "decision": "no_es_la_marca", "largo": None}
    cli = _Cli([_fila_corpus("r1", "a", 1)], [[], [d]])
    with pytest.raises(A.DecisionesCambiaron, match="atr-0"):
        VA.cargar_corpus_con_decisiones(cli, "p", "d", "run", MV, F.vis_f3())


def test_sin_regla_de_atribucion_no_lee_decisiones():
    cli = _Cli([_fila_corpus("r1", "a", 1)])
    corpus, dec = VA.cargar_corpus_con_decisiones(
        cli, "p", "d", "run", MV, F.vis_f2())
    assert dec is None and len(cli.sql) == 1
    assert "WHERE a.cuenta" not in cli.sql[0]


def test_dos_filas_de_la_misma_marca_en_una_respuesta_levantan():
    cli = _Cli([_fila_corpus("r1", "a", 1), _fila_corpus("r1", "a", 9)])
    with pytest.raises(ValueError, match="dos apariciones"):
        VA.cargar_corpus(cli, "p", "d", "run", MV, F.vis_f3())


# --------------------------------------------------------------------------
# La fórmula
# --------------------------------------------------------------------------

def test_regla_de_atribucion_entra_a_la_huella_solo_si_existe():
    assert "regla_atribucion" not in json.loads(F.vis_f2().canonico())
    assert "regla_atribucion" not in json.loads(F.conf_f2().canonico())
    c3 = json.loads(F.vis_f3().canonico())
    assert c3["regla_atribucion"] == {
        "fuente": "atribucion.apariciones_sql.cuenta",
        "una_por_marca": "menor_pos_char"}
    assert F.vis_f2("D").version == "vis-f2+f-0cf163b58758"
    assert F.conf_f2("D").version == "conf-f2+f-cf15ca309a11"
    import dataclasses
    sin = dataclasses.replace(F.vis_f3(), regla_atribucion=None)
    assert sin.huella != F.vis_f3().huella


def test_f3_es_f2_mas_la_regla():
    import dataclasses
    for f2, f3 in ((F.vis_f2(), F.vis_f3()), (F.conf_f2(), F.conf_f3())):
        assert f3.nombre == f2.nombre.replace("f2", "f3")
        assert f3.regla_atribucion is F.ATRIBUCION_C11
        assert dataclasses.replace(f3, nombre=f2.nombre,
                                   regla_atribucion=None) == f2
    assert F.conf_f3().regla_signo == F.conf_f2().regla_signo


def test_las_dimensiones_del_indice_usan_la_regla_de_atribucion():
    # vis-f5 = vis-f4 (vis-f3 + puesto estricto) + rango medio en el empate
    # de posición; conf-f6 = conf-f5 (neutral fuera, jueces en la huella) +
    # rango medio; conf-f7 = conf-f6 con la polaridad de la respuesta
    # completa; conf-f8 = conf-f7 con los jueces P6.
    assert F.de_dimension("visibilidad").nombre == "vis-f5"
    assert F.de_dimension("confiabilidad").nombre == "conf-f8"
    for d in ("visibilidad", "confiabilidad"):
        assert F.de_dimension(d).regla_atribucion == F.ATRIBUCION_C11
    assert F.VIGENTE.nombre == "vis-f3"


def test_regla_atribucion_sin_campos_levanta():
    with pytest.raises(F.ErrorFormula):
        F.ReglaAtribucion(fuente="", una_por_marca="menor_pos_char")


# --------------------------------------------------------------------------
# Confiabilidad: la guardia de doble descuento
# --------------------------------------------------------------------------

def _pol(rid, b, pos, eliminada):
    return {"response_id": rid, "brand_id": b, "pos_char": pos,
            "polaridad": "positivo", "mencion_eliminada": eliminada}


def test_con_regla_una_eliminada_en_el_corpus_levanta():
    corpus = {"cat": [(1, Respuesta("r1", "chatgpt", {"a": 1, "b": 9}))]}
    pols = [_pol("r1", "a", 1, True), _pol("r1", "b", 9, False)]
    with pytest.raises(DA.AtribucionDiscrepa, match="no dicen lo mismo"):
        DA.adjuntar_polaridades(corpus, pols, {"cat": ["a", "b"]},
                                con_regla_atribucion=True)
    with pytest.raises(DA.AtribucionDiscrepa):
        DA.adjuntar_polaridades(corpus, pols, {"cat": ["a", "b"]}, [],
                                con_regla_atribucion=True)


def test_sin_regla_la_eliminada_sale_del_corpus():
    corpus = {"cat": [(1, Respuesta("r1", "chatgpt", {"a": 1, "b": 9}))]}
    pols = [_pol("r1", "a", 1, True), _pol("r1", "b", 9, False)]
    salida = DA.adjuntar_polaridades(corpus, pols, {"cat": ["a", "b"]})
    assert salida["cat"][0][1].menciones == {"b": 9}


def test_con_regla_y_sin_eliminadas_adjunta_igual():
    corpus = {"cat": [(1, Respuesta("r1", "chatgpt", {"a": 1}))]}
    salida = DA.adjuntar_polaridades(corpus, [_pol("r1", "a", 1, False)],
                                     {"cat": ["a"]},
                                     con_regla_atribucion=True)
    assert salida["cat"][0][1].polaridades == {"a": "positivo"}


# --------------------------------------------------------------------------
# polaridad_revision: columnas nuevas y su DDL
# --------------------------------------------------------------------------

def test_revision_gana_cinco_columnas_nullable_con_descripcion():
    por_nombre = {f["name"]: f for f in B.REVISION_SCHEMA}
    assert B.COLUMNAS_COORDENADAS_REVISION == (
        "response_id", "brand_id", "pos_char", "largo", "ancla_par")
    tipos = {"response_id": "STRING", "brand_id": "STRING",
             "pos_char": "INT64", "largo": "INT64", "ancla_par": "STRING"}
    for c, t in tipos.items():
        assert por_nombre[c] == {"name": c, "type": t, "mode": "NULLABLE"}
        assert B.REVISION_DESCRIPCIONES[c].strip()
    assert [f["name"] for f in B.REVISION_SCHEMA][:8] == [
        "ancla_id", "run_id", "estado", "alcance", "revisor", "motivo",
        "alias_corregido", "decidido_en"], "las columnas viejas no se mueven"


def test_el_ddl_coincide_con_el_generador():
    assert G.ARCHIVO.read_text(encoding="utf-8") == G.generar(), (
        "regenerar: PYTHONPATH=. python -m scripts.ddl."
        "generar_revision_coordenadas")


def test_el_ddl_solo_agrega_columnas_y_no_toca_filas():
    ddl = G.ARCHIVO.read_text(encoding="utf-8")
    assert ddl.startswith("-- NO EJECUTADO")
    cuerpo = "\n".join(l for l in ddl.splitlines()
                       if not l.startswith("--"))
    assert cuerpo.count("ADD COLUMN IF NOT EXISTS") == 5
    sin_desc = re.sub(r'"""(.*?)"""', '""', cuerpo, flags=re.S).upper()
    for prohibido in ("UPDATE ", "DELETE ", "DROP ", "TRUNCATE ", "INSERT ",
                      "MERGE ", "CREATE ", "ALTER COLUMN"):
        assert prohibido not in sin_desc, prohibido
    for c in B.COLUMNAS_COORDENADAS_REVISION:
        assert f"ADD COLUMN IF NOT EXISTS {c} " in cuerpo


# --------------------------------------------------------------------------
# calcular(): el rótulo de las filas sale del conjunto aplicado
# --------------------------------------------------------------------------

class _Ruteado:
    def __init__(self, corpus, pols, decisiones):
        self.corpus, self.pols, self.decisiones = corpus, pols, decisiones
        from tests.scoring.vistas_falsas import get_table
        self.get_table = get_table("primera-aparicion")

    def query(self, sql, job_config=None):
        if "WHERE decision IS NOT NULL" in sql:
            filas = self.decisiones
        elif "polaridad_consenso_vigente" in sql:
            filas = self.pols
        else:
            filas = self.corpus
        return types.SimpleNamespace(result=lambda: list(filas))


@pytest.mark.parametrize("clave", ["visibilidad", "confiabilidad"])
def test_calcular_rotula_las_filas_con_las_decisiones(monkeypatch, tmp_path,
                                                      clave):
    import argparse
    from tests.scoring.test_confiabilidad_signo import _corpus_ab, _universo
    DA_ = _universo(monkeypatch, tmp_path)
    corpus, pols = _corpus_ab()
    d = [{"ancla_id": "a1", "decision": "no_es_la_marca", "largo": None}]
    args = argparse.Namespace(project="p", dataset="d",
                              run_id="alpha-v1-20260919",
                              matcher_version=MV, confianza="90")
    con = DA_.calcular(_Ruteado(corpus, pols, d), args, clave, "D")
    sin = DA_.calcular(_Ruteado(corpus, pols, []), args, clave, "D")
    version = _dec(("a1", "no_es_la_marca", None)).version
    assert {f["supresiones_version"] for f in con["filas"]} == {version}
    assert {f["supresiones_version"] for f in sin["filas"]} == {
        "atr-0+e3b0c44298fc"}
    ids_con = {f["dimension_id"] for f in con["filas"]}
    assert not ids_con & {f["dimension_id"] for f in sin["filas"]}
    assert ids_con == {f["dimension_id"] for f in con["detalle"]}


# --------------------------------------------------------------------------
# La vista de consenso con la duda de una sola generación
# --------------------------------------------------------------------------

def test_la_vista_fijada_filtra_la_generacion_solo_en_la_duda():
    sin = B.create_view_sql("p", "d", con_dudosa=True)
    con = B.create_view_sql("p", "d", con_dudosa=True,
                            matcher_version="alias-v7+u-x")
    assert con.replace("\n        AND matcher_version = 'alias-v7+u-x'",
                       "", 1) == sin
    assert "WHERE dudosa_por IS NOT NULL\n        AND matcher_version = " \
           "'alias-v7+u-x'" in con
    vig = B.create_view_vigente_sql("p", "d", ["j1"], con_dudosa=True,
                                    matcher_version="alias-v7+u-x")
    assert "AND matcher_version = 'alias-v7+u-x'" in vig


@pytest.mark.parametrize("kw", [dict(matcher_version="x"),
                                dict(con_dudosa=True, matcher_version="a'b"),
                                dict(con_dudosa=True, matcher_version="")])
def test_la_vista_fijada_rechaza_combinaciones_invalidas(kw):
    with pytest.raises(ValueError):
        B.create_view_sql("p", "d", **kw)


class _CliVista:
    def __init__(self, n):
        self.n, self.queries = n, []

    def query(self, sql, job_config=None):
        self.queries.append(sql)
        return types.SimpleNamespace(result=lambda: [{"n": self.n}])

    def get_table(self, ref):
        if ref.endswith(B.VISTA_P6):
            from google.api_core.exceptions import NotFound
            raise NotFound("sin _p6")
        return types.SimpleNamespace(
            view_query="WHERE juez_version IN ('j1', 'j2')")


def test_migrar_vista_generacion_es_seca_y_exige_la_generacion():
    c = _CliVista(10)
    s = B.migrar_vista_generacion(c, "p", "d", "alias-v7+u-x")
    assert len(s) == 2 and len(c.queries) == 1      # solo el conteo
    assert all("AND matcher_version = 'alias-v7+u-x'" in x for x in s)
    assert "juez_version IN ('j1', 'j2')" in s[1]
    B.migrar_vista_generacion(c, "p", "d", "alias-v7+u-x", escribir=True)
    assert len(c.queries) == 4
    with pytest.raises(RuntimeError, match="no tiene filas"):
        B.migrar_vista_generacion(_CliVista(0), "p", "d", "alias-v9",
                                  escribir=True)


def test_el_sql_de_la_vista_fijada_coincide_con_el_generador():
    from scripts.ddl import generar_vista_dudosa_generacion as GV
    assert GV.ARCHIVO.read_text(encoding="utf-8") == GV.generar()
    assert f"AND matcher_version = '{GV.GENERACION}'" in GV.generar()
    cuerpo = "\n".join(l for l in GV.generar().splitlines()
                       if not l.startswith("--"))
    for prohibido in ("UPDATE ", "DELETE ", "DROP ", "INSERT ", "MERGE "):
        assert prohibido not in re.sub(r'"""(.*?)"""', '""', cuerpo,
                                       flags=re.S).upper()
