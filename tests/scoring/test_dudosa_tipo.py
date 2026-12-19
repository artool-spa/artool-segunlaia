"""Clase de duda y fila hermana.

`menciones.dudosa_tipo` ∈ {'nombre_largo' (regla 9), 'alias_compartido'
(regla 10)}; NULL si y solo si no hay duda. Sin BigQuery.
"""
from __future__ import annotations

import hashlib

import pytest

from segunlaia.config import Brand
from segunlaia.scoring import dudosas as D
from segunlaia.scoring import menciones_bq as BQ
from segunlaia.scoring import polaridad_bq as PBQ
from segunlaia.scoring.menciones import (
    TIPO_ALIAS_COMPARTIDO, TIPO_NOMBRE_LARGO, TIPOS_DE_DUDA, MatcherAlias,
    Mencion,
)
from segunlaia.scoring.polaridad import ancla_id
from scripts.ddl import generar_menciones_dudosa_tipo as G

PLAT = "chatgpt"


def marca(brand_id, name, cat, aliases=()):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cat, segmento="B2C", riesgo_matching="bajo")


PENTA = [marca("penta-vida", "Penta Vida", "seguros", ["Penta"]),
         marca("empresas-penta", "Empresas Penta", "holdings", ["Penta"])]
BUPA = [marca("bupa-chile", "Bupa Chile", "salud", ["Bupa"]),
        marca("clinica-bupa-santiago", "Clínica Bupa Santiago", "salud",
              ["Clínica Bupa"])]


def filas(universo, texto, version="alias-v6", **kw):
    return {m.brand_id: m for m in MatcherAlias(universo, version).menciones(
        "r", "x", texto, plataforma=PLAT, **kw)}


# --------------------------------------------------------------------------
# El tipo que pone el matcher
# --------------------------------------------------------------------------

class TestTipoDelMatcher:
    def test_valores(self):
        assert (TIPO_NOMBRE_LARGO, TIPO_ALIAS_COMPARTIDO) == (
            "nombre_largo", "alias_compartido")
        assert TIPOS_DE_DUDA == ("nombre_largo", "alias_compartido")

    def test_regla_9_es_nombre_largo(self):
        r = filas(BUPA, "Clínica Bupa Santiago y después llamé a Bupa.",
                  categoria_id="salud")
        assert r["bupa-chile"].dudosa_por == "clinica-bupa-santiago"
        assert r["bupa-chile"].dudosa_tipo == TIPO_NOMBRE_LARGO
        assert r["clinica-bupa-santiago"].dudosa_tipo is None

    def test_regla_10_es_alias_compartido_en_las_dos_filas(self):
        r = filas(PENTA, "Penta es una buena opcion.", categoria_id="banca")
        assert {b: (m.dudosa_por, m.dudosa_tipo) for b, m in r.items()} == {
            "penta-vida": ("empresas-penta", TIPO_ALIAS_COMPARTIDO),
            "empresas-penta": ("penta-vida", TIPO_ALIAS_COMPARTIDO)}

    def test_regla_10_con_categoria_desconocida(self):
        r = filas(PENTA, "Penta es una buena opcion.", categoria_id=None)
        assert {m.dudosa_tipo for m in r.values()} == {TIPO_ALIAS_COMPARTIDO}

    def test_sin_duda_el_tipo_es_nulo(self):
        r = filas(PENTA, "Penta es una buena opcion.", categoria_id="seguros")
        assert r["penta-vida"].dudosa_por is None
        assert r["penta-vida"].dudosa_tipo is None

    def test_tipo_nulo_si_y_solo_si_dudosa_por_nulo(self):
        for u, t, c in [(PENTA, "Penta aparece.", "banca"),
                        (PENTA, "Penta aparece.", "seguros"),
                        (BUPA, "Clínica Bupa Santiago y Bupa.", "salud"),
                        (BUPA, "Solo Bupa.", "salud")]:
            for m in filas(u, t, categoria_id=c).values():
                assert (m.dudosa_por is None) == (m.dudosa_tipo is None)
                assert m.dudosa_tipo in (None, *TIPOS_DE_DUDA)

    def test_la_regla_9_gana_si_la_fila_cae_en_las_dos(self):
        # `x` tiene el alias compartido «Zeta» con `y` y ademas aparece suelta
        # junto a la larga «Zeta Grande»: dudosa por las dos razones.
        u = [marca("x", "Equis", "c", ["Zeta"]),
             marca("y", "Ygriega", "d", ["Zeta"]),
             marca("zg", "Zeta Grande", "e", ["Zeta Grande"])]
        r = filas(u, "Zeta Grande y despues solo Zeta.", categoria_id="q")
        assert r["x"].dudosa_por == "zg"
        assert r["x"].dudosa_tipo == TIPO_NOMBRE_LARGO
        assert r["y"].dudosa_tipo == TIPO_NOMBRE_LARGO

    @pytest.mark.parametrize("version", ["alias-v4", "alias-v5"])
    def test_v4_y_v5_nunca_marcan_tipo(self, version):
        for m in filas(BUPA + PENTA, "Clínica Bupa Santiago, Bupa y Penta.",
                       version).values():
            assert m.dudosa_tipo is None and m.dudosa_por is None

    def test_el_tipo_no_entra_en_mencion_id(self):
        base = dict(response_id="r", run_id="x", matcher_version="v",
                    brand_id="b", mencion="Penta", pos_char=1, veces=1,
                    metodo="alias", confianza=None)
        assert (Mencion(**base).mencion_id
                == Mencion(**base, dudosa_por="c",
                           dudosa_tipo=TIPO_ALIAS_COMPARTIDO).mencion_id)

    def test_filas_antiguas_sin_el_campo(self):
        """Compatibilidad: un `Mencion` armado como antes (sin el campo) vale
        lo mismo que antes, y el tipo queda NULL."""
        m = Mencion(response_id="r", run_id="x", matcher_version="v",
                    brand_id="b", mencion="Bupa", pos_char=1, veces=1,
                    metodo="alias", confianza=None, dudosa_por="l")
        assert m.dudosa_tipo is None
        assert D.es_dudosa(m)
        assert D.dudosa_de(m).dudosa_tipo is None


# --------------------------------------------------------------------------
# Cómo viaja
# --------------------------------------------------------------------------

class TestViaje:
    def test_la_fila_c10_lleva_el_tipo_solo_con_v6(self):
        ms = MatcherAlias(PENTA, "alias-v6").menciones(
            "r", "x", "Penta aparece.", plataforma=PLAT, categoria_id="banca")
        con = BQ.filas_de_respuesta(ms, con_dudosa=True)
        assert {f["dudosa_tipo"] for f in con} == {TIPO_ALIAS_COMPARTIDO}
        sin = BQ.filas_de_respuesta(ms)
        assert all("dudosa_tipo" not in f and "dudosa_por" not in f for f in sin)

    def test_el_esquema_y_el_merge_nombran_la_columna_solo_con_v6(self):
        assert "dudosa_tipo" not in BQ.merge_sql("t", "s")
        sql = BQ.merge_sql("t", "s", con_dudosa=True)
        assert "dudosa_por, dudosa_tipo" in sql and "S.dudosa_tipo" in sql
        assert "dudosa_tipo" not in [f["name"] for f in BQ.schema_api()]
        (f,) = [f for f in BQ.schema_api(True) if f["name"] == "dudosa_tipo"]
        assert f["type"] == "STRING" and f["mode"] == "NULLABLE"
        assert "alias_compartido" in f["description"]
        assert "nombre_largo" in f["description"]

    def test_tabla_con_dudosa_por_pero_sin_dudosa_tipo_falla_antes_de_escribir(self):
        from tests.scoring.test_doble_nombramiento import (
            COLUMNAS_DE_HOY, ClienteFalso)
        ms = MatcherAlias(PENTA, "alias-v6").menciones(
            "r", "x", "Penta.", plataforma=PLAT, categoria_id="banca")
        c = ClienteFalso(COLUMNAS_DE_HOY + ["dudosa_por"])
        with pytest.raises(BQ.ColumnaAusente) as e:
            BQ.escribir(c, "p", "d", BQ.filas_de_respuesta(ms, True),
                        con_dudosa=True)
        msg = str(e.value)
        assert "dudosa_tipo" in msg and "2026-10-09_menciones_dudosa_tipo.sql" in msg
        assert "2026-10-08" not in msg, "solo pide el DDL que falta"
        assert c.cargas == [] and c.queries == []

    def test_el_ddl_versionado_coincide_con_el_generador(self):
        assert G.ARCHIVO.read_text(encoding="utf-8") == G.generar(), (
            "regenerar: PYTHONPATH=. python -m scripts.ddl."
            "generar_menciones_dudosa_tipo")

    def test_el_ddl_solo_agrega_la_columna(self):
        sql = G.ARCHIVO.read_text(encoding="utf-8")
        cuerpo = "\n".join(l for l in sql.splitlines()
                           if not l.startswith("--")).upper()
        assert "ADD COLUMN IF NOT EXISTS DUDOSA_TIPO STRING" in cuerpo
        for prohibido in ("UPDATE ", "DELETE ", "DROP ", "TRUNCATE ",
                          "CREATE OR REPLACE"):
            assert prohibido not in cuerpo
        assert sql.startswith("-- NO EJECUTADO")

    def test_la_vista_versionada_coincide_y_expone_las_columnas(self):
        from scripts.ddl import generar_vista_dudosa_por as GV
        assert GV.ARCHIVO.read_text(encoding="utf-8") == GV.generar()
        assert PBQ.VISTA_COLUMNAS_DUDOSA[-3:] == (
            "dudosa_por", "dudosa_tipo", "ancla_hermana_id")
        sql = GV.generar()
        assert "du.dudosa_tipo AS dudosa_tipo" in sql
        assert "du.ancla_hermana_id AS ancla_hermana_id" in sql

    def test_la_vista_sin_dudosa_no_nombra_las_columnas_nuevas(self):
        sql = PBQ.create_view_sql("p", "d")
        assert "dudosa_tipo" not in sql and "ancla_hermana_id" not in sql

    def test_la_vista_exige_hermana_reciproca_y_unica_en_el_tramo(self):
        sql = PBQ.create_view_sql("p", "d", con_dudosa=True)
        assert "n_en_el_tramo = 2" in sql
        assert "h.brand_id = m.dudosa_por AND h.dudosa_por = m.brand_id" in sql
        assert "h.pos_char = m.pos_char" in sql
        assert "h.matcher_version = m.matcher_version" in sql

    def test_migrar_recrea_una_vista_que_solo_trae_dudosa_por(self):
        class T:
            def __init__(self, cols=(), q=""):
                self.schema = [type("F", (), {"name": c})() for c in cols]
                self.view_query = q

        class C:
            def __init__(self, viejo):
                self.q = []
                self.viejo = viejo

            def get_table(self, ref):
                if ref.endswith(".menciones"):
                    return T(["dudosa_por", "dudosa_tipo"])
                if self.viejo:
                    return T(q="... dudosa_por ... juez_version IN ('a')")
                return T(q="... ancla_hermana_id ... juez_version IN ('a')")

            def query(self, sql):
                self.q.append(sql)

        assert len(PBQ.migrar_vista_dudosa(C(True), "p", "d")) == 2
        assert PBQ.migrar_vista_dudosa(C(False), "p", "d") == []

    def test_migrar_pide_las_dos_columnas(self):
        class C:
            def get_table(self, ref):
                return type("T", (), {"schema": [
                    type("F", (), {"name": "dudosa_por"})()]})()
        with pytest.raises(RuntimeError, match="dudosa_tipo"):
            PBQ.migrar_vista_dudosa(C(), "p", "d")


# --------------------------------------------------------------------------
# La fila hermana
# --------------------------------------------------------------------------

def _d(brand, por, tipo=TIPO_ALIAS_COMPARTIDO, pos=1, rid="r", ver="v6"):
    return D.Dudosa(
        ancla_id=ancla_id("x", rid, brand, pos), response_id=rid, run_id="x",
        brand_id=brand, pos_char=pos, mencion="Penta", dudosa_por=por,
        mencion_id=f"{brand}{rid}", matcher_version=ver, dudosa_tipo=tipo)


def _dudosas(universo, texto, cat):
    ms = MatcherAlias(universo, "alias-v6").menciones(
        "r", "x", texto, plataforma=PLAT, categoria_id=cat)
    return [D.dudosa_de(m) for m in ms if D.es_dudosa(m)]


class TestHermana:
    def test_el_par_real_del_matcher_se_encuentra_mutuamente(self):
        ds = _dudosas(PENTA, "Penta es una buena opcion.", "banca")
        a, b = sorted(ds, key=lambda d: d.brand_id)
        assert D.hermana_de(a, ds) == b and D.hermana_de(b, ds) == a
        assert a.pos_char == b.pos_char

    def test_misma_aparicion_distinta_respuesta_no_se_cruza(self):
        a, b = _d("a", "b", rid="r1"), _d("b", "a", rid="r2")
        assert D.hermana_de(a, [a, b]) is None

    def test_tres_marcas_en_el_mismo_tramo_no_hay_hermana(self):
        u = PENTA + [marca("penta-x", "Penta X", "otra", ["Penta"])]
        ds = _dudosas(u, "Penta es una buena opcion.", "banca")
        assert len(ds) == 3
        assert all(D.hermana_de(d, ds) is None for d in ds)

    def test_pos_char_distinto_no_hay_hermana(self):
        a, b = _d("a", "b", pos=1), _d("b", "a", pos=9)
        assert D.hermana_de(a, [a, b]) is None

    def test_sin_reciprocidad_no_hay_hermana(self):
        a, b = _d("a", "b"), _d("b", "c")
        assert D.hermana_de(a, [a, b]) is None

    def test_nombre_largo_no_tiene_hermana(self):
        a = _d("bupa", "larga", tipo=TIPO_NOMBRE_LARGO)
        b = _d("larga", "bupa", tipo=TIPO_NOMBRE_LARGO)
        assert D.hermana_de(a, [a, b]) is None

    def test_fila_antigua_sin_tipo_no_tiene_hermana(self):
        a, b = _d("a", "b", tipo=None), _d("b", "a", tipo=None)
        assert D.hermana_de(a, [a, b]) is None

    def test_otra_version_de_matcher_no_es_hermana(self):
        a, b = _d("a", "b", ver="v6"), _d("b", "a", ver="v7")
        assert D.hermana_de(a, [a, b]) is None

    def test_ancla_de_la_hermana_coincide_con_el_sql_de_la_vista(self):
        """La vista calcula `sha256(run|resp|brand|pos)` en hex: debe ser la
        misma ancla que `polaridad.ancla_id` (clave estable)."""
        a, b = _d("a", "b", pos=5, rid="r1"), _d("b", "a", pos=5, rid="r1")
        esperado = hashlib.sha256("x|r1|b|5".encode()).hexdigest()
        assert D.hermana_de(a, [a, b]).ancla_id == esperado

    def test_una_dudosa_de_otra_clase_en_el_mismo_tramo_no_cuenta_en_el_grupo(self):
        a, b = _d("a", "b"), _d("b", "a")
        otra = _d("c", "larga", tipo=TIPO_NOMBRE_LARGO)
        assert D.hermana_de(a, [a, b, otra]) == b

    def test_una_nombre_largo_no_toma_hermana_de_dos_filas_ajenas(self):
        d = _d("d", "a", tipo=TIPO_NOMBRE_LARGO)
        a, b = _d("a", "d"), _d("b", "a")
        assert D.hermana_de(d, [d, a, b]) is None

    def test_si_yo_no_apunto_a_la_otra_no_hay_hermana(self):
        a, b = _d("a", "zzz"), _d("b", "a")
        assert D.hermana_de(a, [a, b]) is None
