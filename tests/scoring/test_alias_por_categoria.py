"""Alias compartido entre marcas: cuenta solo para la marca de la
categoría de la respuesta; si ninguna o más de una lo es, queda DUDOSA.

Sin BigQuery. Universos mínimos para que el motivo del resultado sea legible.
La regla vive solo en `alias-v6`; `alias-v4` y `alias-v5` no la conocen.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from segunlaia.config import Brand
from segunlaia.scoring import menciones_bq as BQ
from segunlaia.scoring.menciones import (
    CONFIGS, ConfigMatcher, MatcherAlias, config_de_version, version_de_config,
)

PLAT = "chatgpt"


def marca(brand_id, name, cat, aliases=(), extra=(), riesgo="bajo"):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cat, categorias_extra=tuple(extra),
                 segmento="B2C", riesgo_matching=riesgo)


@pytest.fixture
def penta():
    return [marca("penta-vida", "Penta Vida", "seguros", ["Penta"]),
            marca("empresas-penta", "Empresas Penta", "holdings", ["Penta"])]


@pytest.fixture
def consorcio():
    return [marca("banco-consorcio", "Banco Consorcio", "banca", ["Consorcio"]),
            marca("consorcio-seguros", "Consorcio Seguros", "seguros",
                  ["Consorcio"])]


def filas(universo, texto, version="alias-v6", **kw):
    return {m.brand_id: m for m in MatcherAlias(universo, version).menciones(
        "r", "x", texto, plataforma=PLAT, **kw)}


# --------------------------------------------------------------------------
# La regla
# --------------------------------------------------------------------------

class TestRegla:
    def test_penta_en_seguros_cuenta_solo_para_penta_vida(self, penta):
        r = filas(penta, "Penta es una buena opcion.", categoria_id="seguros")
        assert set(r) == {"penta-vida"}
        assert r["penta-vida"].dudosa_por is None

    def test_penta_en_banca_ninguna_es_de_la_categoria_queda_dudosa(self, penta):
        r = filas(penta, "Penta es una buena opcion.", categoria_id="banca")
        assert set(r) == {"penta-vida", "empresas-penta"}
        assert r["penta-vida"].dudosa_por == "empresas-penta"
        assert r["empresas-penta"].dudosa_por == "penta-vida"

    def test_consorcio_en_banca_cuenta_para_banco_consorcio(self, consorcio):
        r = filas(consorcio, "Consorcio ofrece creditos.", categoria_id="banca")
        assert set(r) == {"banco-consorcio"}
        assert r["banco-consorcio"].dudosa_por is None

    def test_consorcio_en_seguros_cuenta_para_consorcio_seguros(self, consorcio):
        r = filas(consorcio, "Consorcio ofrece seguros.", categoria_id="seguros")
        assert set(r) == {"consorcio-seguros"}

    def test_dos_marcas_de_la_categoria_quedan_dudosas(self):
        u = [marca("a", "Alfa", "c", ["Zeta"]), marca("b", "Beta", "c", ["Zeta"])]
        r = filas(u, "Zeta aparece.", categoria_id="c")
        assert r["a"].dudosa_por == "b" and r["b"].dudosa_por == "a"

    def test_la_categoria_extra_tambien_cuenta(self):
        u = [marca("a", "Alfa", "x", ["Zeta"], extra=("seguros",)),
             marca("b", "Beta", "y", ["Zeta"])]
        r = filas(u, "Zeta aparece.", categoria_id="seguros")
        assert set(r) == {"a"} and r["a"].dudosa_por is None

    def test_categoria_desconocida_es_dudosa(self, penta):
        r = filas(penta, "Penta ofrece.", categoria_id=None)
        assert {b: m.dudosa_por for b, m in r.items()} == {
            "penta-vida": "empresas-penta", "empresas-penta": "penta-vida"}

    def test_tres_marcas_una_de_la_categoria(self):
        u = [marca("a", "Alfa", "x", ["Zeta"]), marca("b", "Beta", "y", ["Zeta"]),
             marca("c", "Gama", "z", ["Zeta"])]
        assert set(filas(u, "Zeta.", categoria_id="y")) == {"b"}

    def test_tres_marcas_ninguna_rival_es_la_de_brand_id_menor(self):
        u = [marca("a", "Alfa", "x", ["Zeta"]), marca("b", "Beta", "y", ["Zeta"]),
             marca("c", "Gama", "z", ["Zeta"])]
        r = filas(u, "Zeta.", categoria_id="otra")
        assert {b: m.dudosa_por for b, m in r.items()} == {
            "a": "b", "b": "a", "c": "a"}

    def test_rival_entre_varios_tramos_es_el_de_brand_id_menor(self):
        # x comparte «Zeta» con z y «Beta» con b; en el texto aparece primero
        # el tramo de b y despues el de z: no gana el ultimo, gana el menor.
        u = [marca("x", "Xx", "c", ["Zeta", "Beta"]),
             marca("z", "Zz", "d", ["Zeta"]), marca("b", "Bb", "d", ["Beta"])]
        r = filas(u, "Beta y Zeta.", categoria_id="otra")
        assert r["x"].dudosa_por == "b"

    def test_rival_no_depende_del_orden_de_iteracion(self):
        # El orden de los grupos sale del de las marcas (un set con hash
        # aleatorio): se fuerzan TODOS los ordenes posibles llamando al metodo
        # con apariciones falsas. x comparte un tramo con z y otro con b.
        import itertools
        u = [marca("x", "Xx", "c"), marca("z", "Zz", "d"), marca("b", "Bb", "d")]
        m = MatcherAlias(u, "alias-v6")

        def aparicion(ini, fin):
            return SimpleNamespace(start=lambda: ini, end=lambda: fin)
        tz, tb = (10, 14), (0, 4)     # tramo con z, tramo con b
        for marcas in itertools.permutations(["x", "z", "b"]):
            for x_en_orden in ([tz, tb], [tb, tz]):
                ap = {"x": [aparicion(*t) for t in x_en_orden],
                      "z": [aparicion(*tz)], "b": [aparicion(*tb)]}
                ap = {k: ap[k] for k in marcas}
                _, duda = m._alias_por_categoria(ap, {}, "otra")
                assert duda["x"] == "b", (marcas, x_en_orden)

    def test_alias_no_compartido_no_cambia(self, penta):
        u = penta + [marca("banco-estado", "Banco Estado", "banca")]

        def forma(r):
            return [(m.brand_id, m.mencion, m.pos_char, m.veces, m.dudosa_por)
                    for m in r.values()]
        t = "Penta Vida compite con Banco Estado."
        for cat in ("seguros", "banca", None):
            # el nombre propio de una marca no es un alias compartido: la
            # categoria no lo toca (comparado con la misma config sin ella)
            assert forma(filas(u, t, categoria_id=cat)) == forma(filas(u, t))
        t2 = "Banco Estado atiende."
        for cat in ("seguros", "banca", None):
            assert forma(filas(u, t2, categoria_id=cat)) == forma(
                filas(u, t2, "alias-v5"))

    def test_la_marca_con_aparicion_limpia_ignora_la_ambigua(self, penta):
        # «Penta» suelto es ambiguo; «Penta Vida» nombra solo a una marca.
        t = "Penta lo dice; Penta Vida tambien."
        r = filas(penta, t, categoria_id="banca")
        # Ahi «Penta Vida» contiene a «Penta» (solape): solo cuentan las
        # apariciones sueltas. La suelta es ambigua.
        assert r["empresas-penta"].dudosa_por == "penta-vida"
        # penta-vida tiene una aparicion limpia («Penta Vida»): la ambigua
        # no la acredita ni la vuelve dudosa.
        assert r["penta-vida"].veces == 1
        assert r["penta-vida"].mencion == "Penta Vida"
        assert r["penta-vida"].dudosa_por is None

    def test_un_nombre_largo_no_compartido_gana_por_solape(self, consorcio):
        # «Banco Consorcio» suprime el «Consorcio» interno de las dos marcas
        # antes de que la categoria intervenga (el solape va primero).
        r = filas(consorcio, "Banco Consorcio abrio.", categoria_id="seguros")
        assert set(r) == {"banco-consorcio"}
        assert r["banco-consorcio"].dudosa_por is None

    def test_la_duda_del_doble_nombramiento_conserva_su_contenedora(self):
        u = [marca("a", "Alfa", "x", ["Zeta"]), marca("b", "Beta", "y", ["Zeta"]),
             marca("l", "Gran Zeta", "w")]
        r = filas(u, "Gran Zeta y Zeta.", categoria_id="otra")
        assert r["a"].dudosa_por == "l" and r["b"].dudosa_por == "l"

    def test_invariante_substr_de_c10(self, penta):
        t = "Hoy, **Penta** crecio."
        for cat in ("seguros", "banca"):
            for m in filas(penta, t, categoria_id=cat).values():
                assert t[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion
        assert filas(penta, t, categoria_id="seguros")["penta-vida"].pos_char == 8

    def test_omitir_la_categoria_deja_el_comportamiento_de_antes(self, penta):
        r = filas(penta, "Penta ofrece.")
        assert set(r) == {"penta-vida", "empresas-penta"}
        assert all(m.dudosa_por is None for m in r.values())


# --------------------------------------------------------------------------
# Solo alias-v6
# --------------------------------------------------------------------------

class TestSoloV6:
    def test_exp_con_solapes_pero_sin_categoria_ignora_la_categoria(self, penta):
        for cat in ("seguros", "banca"):
            r = {m.brand_id: m for m in MatcherAlias(
                penta, "exp:solapes").menciones(
                    "r", "x", "Penta ofrece.", plataforma=PLAT,
                    categoria_id=cat)}
            assert set(r) == {"penta-vida", "empresas-penta"}
            assert all(m.dudosa_por is None for m in r.values())

    @pytest.mark.parametrize("v", ["alias-v4", "alias-v5"])
    def test_v4_y_v5_ignoran_la_categoria(self, penta, v):
        base = filas(penta, "Penta ofrece.", v)
        for cat in ("seguros", "banca", None):
            r = filas(penta, "Penta ofrece.", v, categoria_id=cat)
            assert set(r) == set(base) == {"penta-vida", "empresas-penta"}
            assert all(m.dudosa_por is None for m in r.values())

    def test_solo_v6_a_v13_la_activan(self):
        assert [v for v, c in CONFIGS.items() if c.alias_por_categoria] == [
            "alias-v6", "alias-v7", "alias-v8", "alias-v9", "alias-v10",
            "alias-v11", "alias-v12", "alias-v13"]

    def test_el_default_es_v10(self):
        """El default pasó a `alias-v6`, luego a `alias-v7`, luego
        a `alias-v8`; la madre en su hija, a `alias-v9`; AI Mode sin fuentes,
        a `alias-v10`. Todos conservan esta regla."""
        from segunlaia.scoring.menciones import MATCHER_VERSION
        assert MATCHER_VERSION == "alias-v10"

    def test_rotulo_exp_de_la_perilla_ida_y_vuelta(self):
        c = ConfigMatcher(alias_por_categoria=True)
        v = version_de_config(c)
        assert v == "exp:categoria" and config_de_version(v) == c

    def test_v6_conserva_su_rotulo(self):
        c = CONFIGS["alias-v6"]
        assert version_de_config(c) == "alias-v6"


# --------------------------------------------------------------------------
# Categoria de la respuesta
# --------------------------------------------------------------------------

class TestCategoriaDe:
    @pytest.fixture
    def m(self, consorcio):
        u = consorcio + [marca("sin-cat", "Sin Cat", ""),
                         marca("multi", "Multi", "banca", extra=("seguros",))]
        return MatcherAlias(u, "alias-v6")

    def test_respuesta_de_categoria_usa_su_category_id(self, m):
        assert m.categoria_de("category", "seguros", None) == "seguros"

    def test_respuesta_de_marca_usa_la_categoria_principal_de_la_preguntada(self, m):
        assert m.categoria_de("brand", None, "banco-consorcio") == "banca"
        assert m.categoria_de("brand", None, "multi") == "banca"

    def test_marca_desconocida_o_sin_categoria_es_none(self, m):
        assert m.categoria_de("brand", None, "no-existe") is None
        assert m.categoria_de("brand", None, "sin-cat") is None
        assert m.categoria_de("brand", None, None) is None

    def test_respuesta_de_marca_decide_el_alias(self, m):
        cat = m.categoria_de("brand", None, "banco-consorcio")
        r = {x.brand_id for x in m.menciones(
            "r", "x", "Consorcio es solido.", plataforma=PLAT,
            categoria_id=cat)}
        assert r == {"banco-consorcio"}


# --------------------------------------------------------------------------
# Camino de BigQuery (sin consultar)
# --------------------------------------------------------------------------

class TestLecturaBQ:
    def test_sql_sin_categoria_es_el_de_siempre(self):
        base = BQ.respuestas_sql("p", "d", "r", None, None)
        assert BQ.respuestas_sql("p", "d", "r", None, None,
                                 con_categoria=False) == base
        assert "category_id" not in base

    def test_sql_con_categoria_agrega_las_tres_columnas(self):
        sql = BQ.respuestas_sql("p", "d", "r", None, None, con_categoria=True)
        assert "r.level, r.category_id, r.brand_id" in sql

    def test_sql_con_ruido_y_categoria(self):
        sql = BQ.respuestas_sql("p", "d", "r", None, None, con_ruido=True,
                                con_categoria=True)
        assert ("r.answer_text, r.platform, r.sources, "
                "r.level, r.category_id, r.brand_id") in sql

    def test_argumentos_vacios_fuera_de_v6(self, consorcio):
        fila = SimpleNamespace(level="category", category_id="banca",
                               brand_id=None)
        for v in ("alias-v4", "alias-v5"):
            assert BQ.argumentos_de_categoria(
                MatcherAlias(consorcio, v), fila) == {}

    def test_argumentos_v6(self, consorcio):
        mm = MatcherAlias(consorcio, "alias-v6")
        assert BQ.argumentos_de_categoria(mm, SimpleNamespace(
            level="category", category_id="banca", brand_id=None)) == {
                "categoria_id": "banca"}
        assert BQ.argumentos_de_categoria(mm, SimpleNamespace(
            level="brand", category_id=None, brand_id="consorcio-seguros")) == {
                "categoria_id": "seguros"}
        assert BQ.argumentos_de_categoria(mm, SimpleNamespace(
            level="brand", category_id=None, brand_id="x")) == {
                "categoria_id": None}


class _FakeBQ:
    class ScalarQueryParameter:
        def __init__(self, name, tipo, value):
            self.name, self.value = name, value

    class QueryJobConfig:
        def __init__(self, query_parameters=None):
            self.query_parameters = query_parameters or []


class _Cli:
    def __init__(self, filas):
        self.filas, self.sql = filas, []

    def query(self, sql, job_config=None):
        self.sql.append(sql)
        filas = self.filas

        class _R:
            def result(self_inner):
                return filas
        return _R()


def _fila(rid, texto, level, category_id, brand_id):
    return SimpleNamespace(response_id=rid, run_id="run", answer_text=texto,
                           platform=PLAT, sources=[], level=level,
                           category_id=category_id, brand_id=brand_id)


class TestPoblar:
    def _correr(self, universo, monkeypatch, filas, version):
        from scripts import poblar_menciones as PM
        args = PM.parse_args(["--matcher-version", version])
        escritas = []
        monkeypatch.setattr(
            PM.MBQ, "escribir",
            lambda c, p, d, f, tabla=None, **kw: escritas.extend(f) or len(f))
        cli = _Cli(filas)
        PM.barrer_corrida(args, cli, PM.construir_matcher(args, universo),
                          _FakeBQ, "run")
        return escritas, cli.sql[0]

    def test_v6_lee_la_categoria_y_la_pasa_al_matcher(self, consorcio, monkeypatch):
        filas_ = [_fila("1", "Consorcio ofrece.", "category", "banca", None),
                  _fila("2", "Consorcio ofrece.", "category", "seguros", None),
                  _fila("3", "Consorcio ofrece.", "brand", None,
                        "consorcio-seguros")]
        escritas, sql = self._correr(consorcio, monkeypatch, filas_, "alias-v6")
        assert "r.level, r.category_id, r.brand_id" in sql
        por = {f["response_id"]: (f["brand_id"], f["dudosa_por"])
               for f in escritas}
        assert por == {"1": ("banco-consorcio", None),
                       "2": ("consorcio-seguros", None),
                       "3": ("consorcio-seguros", None)}

    def test_v6_dudosa_si_la_categoria_no_coincide(self, consorcio, monkeypatch):
        escritas, _ = self._correr(
            consorcio, monkeypatch,
            [_fila("1", "Consorcio ofrece.", "category", "inmobiliarias", None)],
            "alias-v6")
        assert {(f["brand_id"], f["dudosa_por"]) for f in escritas} == {
            ("banco-consorcio", "consorcio-seguros"),
            ("consorcio-seguros", "banco-consorcio")}

    @pytest.mark.parametrize("v", ["alias-v4", "alias-v5"])
    def test_v4_y_v5_no_leen_la_categoria(self, consorcio, monkeypatch, v):
        filas_ = [SimpleNamespace(response_id="1", run_id="run",
                                  answer_text="Consorcio ofrece.",
                                  platform=PLAT, sources=[])]
        escritas, sql = self._correr(consorcio, monkeypatch, filas_, v)
        assert "category_id" not in sql
        assert {f["brand_id"] for f in escritas} == {
            "banco-consorcio", "consorcio-seguros"}
        assert all("dudosa_por" not in f for f in escritas)

    def test_la_perilla_sola_tambien_escribe_dudosa_por(self, consorcio,
                                                         monkeypatch):
        from scripts import poblar_menciones as PM
        args = PM.parse_args(["--matcher-version", "exp:categoria"])
        llamadas = []
        monkeypatch.setattr(
            PM.MBQ, "escribir",
            lambda c, p, d, f, tabla=None, **kw: llamadas.append((f, kw)) or 1)
        PM.barrer_corrida(
            args, _Cli([_fila("1", "Consorcio.", "category", "x", None)]),
            PM.construir_matcher(args, consorcio), _FakeBQ, "run")
        ((f, kw),) = llamadas
        assert kw == {"con_dudosa": True} and all("dudosa_por" in x for x in f)
