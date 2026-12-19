"""Doble nombramiento: la corta suelta junto a la larga queda DUDOSA.

Sin BigQuery y sin jueces. Los casos de Bupa y Falabella usan el YAML real; los
bordes usan universos mínimos para que el motivo del resultado sea legible.
"""
from __future__ import annotations

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring import menciones_bq as BQ
from segunlaia.scoring.dudosas import (
    casos_para_jueces, dudosa_de, es_dudosa, plan_de_dudosas,
)
from segunlaia.scoring.menciones import (
    ConfigMatcher, MatcherAlias, Mencion, mencion_id,
)
from segunlaia.scoring.polaridad import RespuestaCaso, ancla_id
from scripts.ddl import generar_menciones_dudosa_por as G

PLAT = "chatgpt"


@pytest.fixture(scope="module")
def alpha():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


def marca(brand_id, name, aliases=(), riesgo="bajo"):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id="c", segmento="B2C", riesgo_matching=riesgo)


def correr(universo, version, texto):
    return {m.brand_id: m for m in MatcherAlias(universo, version).menciones(
        "r", "x", texto, plataforma=PLAT)}


def dudosas(universo, texto):
    return {b: m.dudosa_por for b, m in correr(universo, "alias-v6", texto).items()
            if m.dudosa_por}


# --------------------------------------------------------------------------
# Los casos del encargo, con el universo real
# --------------------------------------------------------------------------

class TestBupa:
    LARGA_Y_CORTA = "Fui a la Clínica Bupa y después llamé a Bupa."

    def test_larga_y_corta_suelta_marca_la_corta_como_dudosa(self, alpha):
        r = correr(alpha, "alias-v6", self.LARGA_Y_CORTA)
        assert set(r) == {"clinica-bupa-santiago", "bupa-chile"}
        corta = r["bupa-chile"]
        assert corta.dudosa_por == "clinica-bupa-santiago"
        assert corta.pos_char == self.LARGA_Y_CORTA.rindex("Bupa") + 1
        assert corta.veces == 1
        assert r["clinica-bupa-santiago"].dudosa_por is None

    def test_solo_la_larga_suprime_la_corta_y_no_hay_dudosa(self, alpha):
        r = correr(alpha, "alias-v6", "Fui a la Clínica Bupa ayer.")
        assert set(r) == {"clinica-bupa-santiago"}
        assert all(m.dudosa_por is None for m in r.values())

    def test_solo_la_corta_cuenta_normal(self, alpha):
        r = correr(alpha, "alias-v6", "Llamé a Bupa ayer.")
        assert set(r) == {"bupa-chile"}
        assert r["bupa-chile"].dudosa_por is None
        assert r["bupa-chile"].veces == 1

    def test_corta_antes_que_la_larga_tambien_es_dudosa(self, alpha):
        t = "Llamé a Bupa y después fui a la Clínica Bupa."
        r = correr(alpha, "alias-v6", t)
        assert r["bupa-chile"].dudosa_por == "clinica-bupa-santiago"
        assert r["bupa-chile"].pos_char == t.index("Bupa") + 1

    def test_dos_sueltas_son_una_fila_dudosa_con_veces_2(self, alpha):
        t = "Clínica Bupa; llamé a Bupa. Bupa respondió."
        m = correr(alpha, "alias-v6", t)["bupa-chile"]
        assert m.dudosa_por == "clinica-bupa-santiago"
        assert m.veces == 2
        assert m.pos_char == t.index("Bupa.") + 1


class TestFalabella:
    def test_banco_falabella_y_falabella_suelta(self, alpha):
        t = "Banco Falabella ofrece créditos; en Falabella compré un sofá."
        r = correr(alpha, "alias-v6", t)
        assert set(r) == {"banco-falabella", "falabella"}
        assert r["falabella"].dudosa_por == "banco-falabella"
        assert r["banco-falabella"].dudosa_por is None

    def test_solo_banco_falabella_no_cuenta_la_tienda(self, alpha):
        r = correr(alpha, "alias-v6", "Banco Falabella ofrece créditos.")
        assert set(r) == {"banco-falabella"}

    def test_solo_falabella_cuenta_normal(self, alpha):
        r = correr(alpha, "alias-v6", "Compré en Falabella.")
        assert set(r) == {"falabella"}
        assert r["falabella"].dudosa_por is None

    def test_seguros_falabella_y_banco_falabella_gana_el_tramo_mas_largo(self):
        u = [marca("falabella", "Falabella"),
             marca("banco-falabella", "Banco Falabella"),
             marca("seguros-falabella", "Seguros Falabella")]
        t = "Banco Falabella y Seguros Falabella, pero Falabella tienda es otra."
        assert dudosas(u, t) == {"falabella": "seguros-falabella"}

    def test_solo_seguros_falabella_y_falabella_suelta(self):
        u = [marca("falabella", "Falabella"),
             marca("seguros-falabella", "Seguros Falabella")]
        t = "Contraté Seguros Falabella. Falabella tienda me despachó."
        assert dudosas(u, t) == {"falabella": "seguros-falabella"}

    def test_igual_largo_gana_el_brand_id_menor(self):
        u = [marca("x", "Xyz"), marca("b", "Alfa Xyz"), marca("a", "Beta Xyz")]
        t = "Alfa Xyz, Beta Xyz y Xyz."
        assert dudosas(u, t) == {"x": "a"}


# --------------------------------------------------------------------------
# Bordes
# --------------------------------------------------------------------------

class TestBordes:
    def test_cadena_x_en_y_en_z(self):
        u = [marca("x", "Sol"), marca("y", "Gran Sol"),
             marca("z", "El Gran Sol Austral")]
        t = "El Gran Sol Austral, el Gran Sol y el Sol."
        d = dudosas(u, t)
        assert d == {"y": "z", "x": "z"}

    def test_la_corta_solo_dentro_de_dos_largas_no_deja_fila(self):
        u = [marca("f", "Falabella"), marca("b", "Banco Falabella"),
             marca("s", "Seguros Falabella")]
        r = correr(u, "alias-v6", "Banco Falabella y Seguros Falabella.")
        assert set(r) == {"b", "s"}

    def test_larga_rechazada_por_r1_no_hace_dudosa(self):
        u = [marca("red", "Red"), marca("lared", "La Red", riesgo="alto")]
        r = correr(u, "alias-v6", "una la red amplia")
        assert "red" in r and r["red"].dudosa_por is None

    def test_mismo_tramo_exacto_no_es_doble_nombramiento(self):
        u = [marca("a", "Zeta"), marca("b", "Otra", aliases=["Zeta"])]
        assert dudosas(u, "Zeta y Zeta") == {}

    def test_solape_parcial_no_es_doble_nombramiento(self):
        u = [marca("a", "Alfa Beta"), marca("b", "Beta Gamma")]
        assert dudosas(u, "Alfa Beta Gamma y Beta Gamma") == {}

    def test_marcas_distintas_sin_contencion(self):
        u = [marca("a", "Banco Alfa"), marca("b", "Beta")]
        assert dudosas(u, "Banco Alfa y Beta compiten.") == {}

    def test_invariante_substr_de_c10_tambien_en_la_dudosa(self, alpha):
        t = "**Clínica Bupa** abrió; luego llamé a **Bupa**, la de seguros."
        filas = MatcherAlias(alpha, "alias-v6").menciones(
            "r", "x", t, plataforma=PLAT)
        d = [m for m in filas if m.dudosa_por]
        assert [m.brand_id for m in d] == ["bupa-chile"]
        for m in filas:
            assert t[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion

    def test_la_marca_no_entra_en_el_mencion_id(self):
        base = dict(response_id="r", run_id="x", matcher_version="alias-v6+u-0",
                    brand_id="a", mencion="A", pos_char=1, veces=1,
                    metodo="alias", confianza=None)
        sin = Mencion(**base)
        con = Mencion(**base, dudosa_por="b")
        assert sin.mencion_id == con.mencion_id == mencion_id(
            "r", "a", "A", "alias-v6+u-0")


class TestSinCambioEnLasVersionesViejas:
    TEXTOS = [
        "Fui a la Clínica Bupa y después llamé a Bupa.",
        "Banco Falabella ofrece créditos; en Falabella compré un sofá.",
        "El Gran Sol Austral, el Gran Sol y el Sol.",
    ]

    def test_v4_y_v5_nunca_marcan(self, alpha):
        for t in self.TEXTOS:
            for v in ("alias-v4", "alias-v5"):
                assert all(m.dudosa_por is None
                           for m in correr(alpha, v, t).values()), (v, t)

    def test_v6_solo_agrega_la_marca_y_no_cambia_las_filas(self, alpha):
        """Mismas filas (marca, mención, pos_char, veces) con y sin el campo:
        la marca no mueve nada del contrato anterior."""
        sin_marca = ConfigMatcher(r1_refinada=True, enmascarar_ruido=True,
                                  suprimir_solapes=True)
        for t in self.TEXTOS:
            a = [(m.brand_id, m.mencion, m.pos_char, m.veces)
                 for m in MatcherAlias(alpha, "alias-v6").menciones(
                     "r", "x", t, plataforma=PLAT)]
            b = [(m.brand_id, m.mencion, m.pos_char, m.veces)
                 for m in MatcherAlias(alpha, config=sin_marca).menciones(
                     "r", "x", t, plataforma=PLAT)]
            assert a == b

    def test_sin_supresion_no_hay_dudosa_aunque_el_texto_la_tenga(self):
        u = [marca("b", "Bupa"), marca("c", "Clínica Bupa")]
        t = "Clínica Bupa y Bupa"
        r = correr(u, "alias-v5", t)
        assert set(r) == {"b", "c"} and r["b"].dudosa_por is None


# --------------------------------------------------------------------------
# Cómo viaja: fila de C10, esquema, MERGE y DDL
# --------------------------------------------------------------------------

class TestViaje:
    def test_la_fila_c10_lleva_dudosa_por_solo_con_v6(self, alpha):
        t = "Clínica Bupa y Bupa."
        ms = MatcherAlias(alpha, "alias-v6").menciones(
            "r", "x", t, plataforma=PLAT)
        filas = BQ.filas_de_respuesta(ms, con_dudosa=True)
        por_marca = {f["brand_id"]: f for f in filas}
        assert por_marca["bupa-chile"]["dudosa_por"] == "clinica-bupa-santiago"
        assert por_marca["clinica-bupa-santiago"]["dudosa_por"] is None
        assert {f["orden"] for f in filas} == {1, 2}

    def test_el_esquema_la_declara_nullable_y_descrita(self):
        assert BQ.COLUMNAS_V6 == [
            {"name": "dudosa_por", "type": "STRING", "mode": "NULLABLE"},
            {"name": "dudosa_tipo", "type": "STRING", "mode": "NULLABLE"}]
        assert set(BQ.DESCRIPCIONES_V6) == {"dudosa_por", "dudosa_tipo"}
        assert all(f["description"]
                   for f in BQ.schema_api(con_dudosa=True))

    def test_el_ddl_versionado_coincide_con_el_generador(self):
        assert G.ARCHIVO.read_text(encoding="utf-8") == G.generar(), (
            "regenerar: PYTHONPATH=. python -m scripts.ddl."
            "generar_menciones_dudosa_por")

    def test_el_ddl_solo_agrega_la_columna_y_no_toca_filas(self):
        sql = G.ARCHIVO.read_text(encoding="utf-8")
        sentencias = [l for l in sql.splitlines() if not l.startswith("--")]
        cuerpo = "\n".join(sentencias).upper()
        assert "ADD COLUMN IF NOT EXISTS DUDOSA_POR STRING" in cuerpo
        for prohibido in ("UPDATE ", "DELETE ", "DROP ", "TRUNCATE ",
                          "CREATE OR REPLACE"):
            assert prohibido not in cuerpo
        assert sql.startswith("-- NO EJECUTADO")


# --------------------------------------------------------------------------
# Alimentación del ciclo de jueces, con dobles
# --------------------------------------------------------------------------

def _fila(brand, pos, dudosa=None, rid="r1", mencion="Bupa"):
    return Mencion(response_id=rid, run_id="x", matcher_version="alias-v6+u-0",
                   brand_id=brand, mencion=mencion, pos_char=pos, veces=1,
                   metodo="alias", confianza=None, dudosa_por=dudosa)


def _respuesta(rid="r1", texto="Clínica Bupa y Bupa"):
    return RespuestaCaso(response_id=rid, run_id="x", reactivo_id="1.2",
                         platform=PLAT, categoria="salud", answer_text=texto,
                         menciones=())


class TestAlimentacion:
    def test_selecciona_solo_las_dudosas(self):
        ms = [_fila("clinica", 1), _fila("bupa", 15, "clinica")]
        plan = plan_de_dudosas(ms, anclas_con_veredicto=[])
        assert [d.brand_id for d in plan.dudosas] == ["bupa"]
        assert plan.dudosas[0].dudosa_por == "clinica"
        assert plan.dudosas[0].ancla_id == ancla_id("x", "r1", "bupa", 15)
        assert es_dudosa(ms[1]) and not es_dudosa(ms[0])

    def test_las_ya_juzgadas_no_se_vuelven_a_pagar(self):
        ms = [_fila("bupa", 15, "clinica"), _fila("falabella", 9, "banco",
                                                  mencion="Falabella")]
        ya = ancla_id("x", "r1", "bupa", 15)
        plan = plan_de_dudosas(ms, anclas_con_veredicto=[ya])
        assert [d.brand_id for d in plan.ya_juzgadas] == ["bupa"]
        assert [d.brand_id for d in plan.a_juzgar] == ["falabella"]

    def test_un_pos_char_movido_es_un_ancla_nueva(self):
        """La etiqueta de la aparición de alias-v4 (dentro del nombre largo) no
        cubre a la suelta: otro pos_char, otra ancla, sin veredicto."""
        vieja = ancla_id("x", "r1", "bupa", 8)
        plan = plan_de_dudosas([_fila("bupa", 22, "clinica")], [vieja])
        assert len(plan.a_juzgar) == 1 and not plan.ya_juzgadas

    def test_es_determinista_y_no_depende_del_orden_de_entrada(self):
        ms = [_fila("b", 30, "z", rid="r2"), _fila("a", 5, "z", rid="r1"),
              _fila("c", 2, "z", rid="r1")]
        a = plan_de_dudosas(ms, []).a_juzgar
        b = plan_de_dudosas(list(reversed(ms)), []).a_juzgar
        assert a == b
        assert [(d.response_id, d.pos_char) for d in a] == [
            ("r1", 2), ("r1", 5), ("r2", 30)]

    def test_sin_dudosas_no_hay_nada_que_juzgar(self):
        plan = plan_de_dudosas([_fila("a", 1)], [])
        assert plan.dudosas == plan.a_juzgar == plan.ya_juzgadas == ()
        assert casos_para_jueces(plan, {}, {}) == []

    def test_dudosa_de_levanta_con_una_mencion_que_no_lo_es(self):
        with pytest.raises(ValueError, match="no es dudosa"):
            dudosa_de(_fila("a", 1))

    def test_casos_para_jueces_solo_lleva_las_que_faltan(self):
        t = "Clínica Bupa y Bupa; Banco Falabella y Falabella."
        ms = [_fila("bupa", t.index("Bupa;") + 1, "clinica"),
              _fila("falabella", t.index("Falabella.") + 1, "banco",
                    mencion="Falabella")]
        ya = ancla_id("x", "r1", "bupa", t.index("Bupa;") + 1)
        plan = plan_de_dudosas(ms, [ya])
        (caso,) = casos_para_jueces(
            plan, {"r1": _respuesta(texto=t)},
            {"falabella": "Falabella", "bupa": "Bupa Chile"})
        assert [m.brand_id for m in caso.menciones] == ["falabella"]
        m = caso.menciones[0]
        assert m.marca_nombre == "Falabella"
        assert t[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion
        assert caso.matcher_version == "alias-v6+u-0"
        assert caso.answer_text == t

    def test_el_caso_alimenta_la_ventana_del_juez_sin_desfase(self):
        from segunlaia.scoring.polaridad import marcar
        t = "Clínica Bupa y después llamé a Bupa."
        pos = t.rindex("Bupa") + 1
        plan = plan_de_dudosas([_fila("bupa", pos, "clinica")], [])
        (caso,) = casos_para_jueces(plan, {"r1": _respuesta(texto=t)},
                                    {"bupa": "Bupa Chile"})
        texto, orden = marcar(caso.answer_text, caso.menciones)
        assert texto.endswith("llamé a ⟦1⟧Bupa.")
        assert len(orden) == 1

    def test_una_respuesta_que_falta_levanta(self):
        plan = plan_de_dudosas([_fila("bupa", 15, "clinica", rid="r9")], [])
        with pytest.raises(KeyError, match="faltan 1 respuestas"):
            casos_para_jueces(plan, {"r1": _respuesta()}, {})

    def test_de_punta_a_punta_con_el_matcher_real(self, alpha):
        t = "Fui a la Clínica Bupa y después llamé a Bupa."
        menciones = MatcherAlias(alpha, "alias-v6").menciones(
            "r1", "x", t, plataforma=PLAT)
        plan = plan_de_dudosas(menciones, [])
        assert [d.brand_id for d in plan.a_juzgar] == ["bupa-chile"]
        (caso,) = casos_para_jueces(
            plan, {"r1": _respuesta(texto=t)}, {"bupa-chile": "Bupa Chile"})
        assert caso.menciones[0].pos_char == t.rindex("Bupa") + 1


# --------------------------------------------------------------------------
# Compatibilidad hacia atrás: v4 y v5 escriben EXACTAMENTE lo de hoy
# --------------------------------------------------------------------------

#: El MERGE de `origin/main` antes de `dudosa_por`, pegado a mano: si alguien
#: lo cambia, este test lo ve.
MERGE_DE_HOY = """
MERGE `t` T
USING `s` S
ON T.mencion_id = S.mencion_id
WHEN NOT MATCHED THEN INSERT (
  mencion_id, response_id, run_id, matcher_version, brand_id,
  mencion, orden, pos_char, veces, metodo, confianza
) VALUES (
  S.mencion_id, S.response_id, S.run_id, S.matcher_version, S.brand_id,
  S.mencion, S.orden, S.pos_char, S.veces, S.metodo, S.confianza
)
"""

COLUMNAS_DE_HOY = ["mencion_id", "response_id", "run_id", "matcher_version",
                   "brand_id", "mencion", "orden", "pos_char", "veces",
                   "metodo", "confianza"]


class _Job:
    num_dml_affected_rows = 1

    def result(self):
        return []


class _Tabla:
    def __init__(self, columnas):
        self.schema = [type("F", (), {"name": c})() for c in columnas]


class ClienteFalso:
    def __init__(self, columnas):
        self._columnas = columnas
        self.cargas, self.queries, self.borradas, self.get_table_llamado = (
            [], [], [], 0)

    def get_table(self, ref):
        self.get_table_llamado += 1
        return _Tabla(self._columnas)

    def load_table_from_json(self, filas, destino, job_config=None):
        self.cargas.append((list(filas), destino, job_config))
        return _Job()

    def query(self, sql, job_config=None):
        self.queries.append(sql)
        return _Job()

    def delete_table(self, tabla, not_found_ok=False):
        self.borradas.append(tabla)


class TestCompatibilidadHaciaAtras:
    def test_el_merge_por_defecto_es_el_de_hoy(self):
        assert BQ.merge_sql("t", "s") == MERGE_DE_HOY
        assert BQ.merge_sql("t", "s", con_dudosa=False) == MERGE_DE_HOY
        assert "dudosa_por" not in BQ.merge_sql("t", "s")

    def test_el_merge_v6_agrega_la_columna(self):
        sql = BQ.merge_sql("t", "s", con_dudosa=True)
        assert "confianza, dudosa_por" in sql and "S.dudosa_por" in sql

    def test_el_schema_por_defecto_es_el_de_hoy(self):
        assert [f["name"] for f in BQ.MENCIONES_SCHEMA] == COLUMNAS_DE_HOY
        assert [f["name"] for f in BQ.schema_api()] == COLUMNAS_DE_HOY
        assert [f["name"] for f in BQ.schema_api(True)] == COLUMNAS_DE_HOY + [
            "dudosa_por", "dudosa_tipo"]

    def test_la_fila_por_defecto_no_trae_la_columna(self, alpha):
        ms = MatcherAlias(alpha, "alias-v4").menciones("r", "x", "Compro en Jumbo")
        for f in BQ.filas_de_respuesta(ms):
            assert list(f) == COLUMNAS_DE_HOY

    @pytest.mark.parametrize("version", ["alias-v4", "alias-v5"])
    def test_v4_y_v5_escriben_sin_la_columna_y_sin_mirar_la_tabla(
            self, alpha, version):
        """Aunque la tabla NO tenga `dudosa_por`: no falla y no la nombra."""
        ms = MatcherAlias(alpha, version).menciones(
            "r", "x", "Compro en Jumbo", plataforma=PLAT)
        c = ClienteFalso(COLUMNAS_DE_HOY)
        BQ.escribir(c, "p", "d", BQ.filas_de_respuesta(ms))
        assert c.get_table_llamado == 0
        (filas, _, cfg), = c.cargas
        assert all("dudosa_por" not in f for f in filas)
        assert [f.name for f in cfg.schema] == COLUMNAS_DE_HOY
        assert "dudosa_por" not in c.queries[0]

    def test_v6_con_la_columna_la_escribe(self, alpha):
        ms = MatcherAlias(alpha, "alias-v6").menciones(
            "r", "x", "Clínica Bupa y Bupa", plataforma=PLAT)
        c = ClienteFalso(COLUMNAS_DE_HOY + ["dudosa_por", "dudosa_tipo"])
        BQ.escribir(c, "p", "d", BQ.filas_de_respuesta(ms, True),
                    con_dudosa=True)
        (filas, _, cfg), = c.cargas
        assert {f["dudosa_por"] for f in filas} == {None, "clinica-bupa-santiago"}
        assert "dudosa_por" in [f.name for f in cfg.schema]
        assert "S.dudosa_por" in c.queries[0]

    def test_v6_sin_la_columna_falla_fuerte_y_antes_de_escribir(self, alpha):
        ms = MatcherAlias(alpha, "alias-v6").menciones(
            "r", "x", "Clínica Bupa y Bupa", plataforma=PLAT)
        c = ClienteFalso(COLUMNAS_DE_HOY)
        with pytest.raises(BQ.ColumnaAusente) as e:
            BQ.escribir(c, "p", "d", BQ.filas_de_respuesta(ms, True),
                        con_dudosa=True)
        msg = str(e.value)
        assert "dudosa_por" in msg and "p.d.menciones" in msg
        assert "2026-10-08_menciones_dudosa_por.sql" in msg
        assert "2026-10-09_menciones_dudosa_tipo.sql" in msg
        assert "No se escribió nada" in msg
        assert c.cargas == [] and c.queries == [] and c.borradas == []

    def test_sin_filas_no_hace_nada_ni_mira_la_tabla(self):
        c = ClienteFalso(COLUMNAS_DE_HOY)
        assert BQ.escribir(c, "p", "d", [], con_dudosa=True) == 0
        assert c.get_table_llamado == 0

    def test_create_table_sql_sigue_siendo_el_de_hoy(self):
        sql = BQ.create_table_sql("p", "d")
        assert "dudosa_por" not in sql


class _FakeBQ:
    class ScalarQueryParameter:
        def __init__(self, name, tipo, value):
            self.name, self.value = name, value

    class QueryJobConfig:
        def __init__(self, query_parameters=None):
            self.query_parameters = query_parameters or []


class _Cli:
    class _Fila:
        response_id, run_id = "resp-1", "alpha-v1-20260919"
        answer_text = "Clínica Bupa y Bupa"
        platform, sources = PLAT, []
        level, category_id, brand_id = "category", "c", None

    def query(self, sql, job_config=None):
        fila = self._Fila

        class _R:
            def result(self_inner):
                return [fila]
        return _R()


class TestPoblarMenciones:
    def _correr(self, alpha, monkeypatch, *argv):
        from scripts import poblar_menciones as PM
        args = PM.parse_args(list(argv))
        llamadas = []

        def _escribir(client, project, dataset, filas, tabla=None, **kw):
            llamadas.append((list(filas), kw))
            return len(filas)

        monkeypatch.setattr(PM.MBQ, "escribir", _escribir)
        PM.barrer_corrida(args, _Cli(), PM.construir_matcher(args, alpha),
                          _FakeBQ, "alpha-v1-20260919")
        return llamadas

    @pytest.mark.parametrize("v", ["alias-v4", "alias-v5"])
    def test_v4_y_v5_llaman_a_escribir_como_hoy(self, alpha, monkeypatch, v):
        ((filas, kw),) = self._correr(alpha, monkeypatch,
                                      "--matcher-version", v)
        assert kw == {}, "la llamada no debe traer argumentos nuevos"
        assert filas and all(list(f) == COLUMNAS_DE_HOY for f in filas)

    def test_v6_pide_la_columna(self, alpha, monkeypatch):
        ((filas, kw),) = self._correr(alpha, monkeypatch,
                                      "--matcher-version", "alias-v6")
        assert kw == {"con_dudosa": True}
        assert {f["dudosa_por"] for f in filas} == {None, "clinica-bupa-santiago"}

    def test_exp_con_solapes_tambien(self, alpha, monkeypatch):
        ((_, kw),) = self._correr(alpha, monkeypatch, "--matcher-version",
                                  "alias-v6", "--sin-reglas-ambiguas")
        assert kw == {"con_dudosa": True}
