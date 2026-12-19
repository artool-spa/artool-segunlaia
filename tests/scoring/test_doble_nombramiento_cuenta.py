"""la dudosa va a Atribución y no cuenta para la corta hasta que una
persona diga que sí es la marca. Scoring: la regla, la vista y los lectores.

Sin BigQuery. **Qué NO se prueba aquí:** que el SQL corra y signifique lo que
creemos en BigQuery (no hay intérprete SQL en memoria en el repo ni acceso a
GCP desde esta tarea). Lo que sí: la regla escrita en Python con su tabla
de estados, la forma exacta del SQL, y que con `alias-v4`/`alias-v5` los
lectores y la vista sean los de hoy, sin nombrar la columna nueva.
"""
from __future__ import annotations

import re

import pytest

from segunlaia.scoring import polaridad_bq as B
from segunlaia.scoring import supresiones as S
from segunlaia.scoring import formula as F
from segunlaia.scoring.polaridad import ancla_id
from scripts import sensibilidad_pesos as SP
from scripts import visibilidad_alpha as VA
from scripts.ddl import generar_vista_dudosa_por as G

V4 = "alias-v4+u-5c8d9a914c33"
V6 = "alias-v6+u-5c8d9a914c33"


# --------------------------------------------------------------------------
# La regla: qué cuenta para la corta en cada estado
# --------------------------------------------------------------------------

class TestLaRegla:
    @pytest.mark.parametrize("estado", [None, "sospecha", "confirmado",
                                        "rechazado", "retirada"])
    def test_sin_dudosa_siempre_cuenta(self, estado):
        """Una sospecha común cuenta hasta que alguien la confirma: eso no
        cambia."""
        assert S.cuenta_para_la_corta(None, estado) is True

    def test_dudosa_pendiente_no_cuenta(self):
        assert S.cuenta_para_la_corta("larga", None) is False
        assert S.cuenta_para_la_corta("larga", "sospecha") is False

    def test_dudosa_confirmada_como_no_es_la_marca_no_cuenta(self):
        assert S.cuenta_para_la_corta("larga", "confirmado") is False

    def test_dudosa_rechazada_o_sea_que_si_es_la_marca_cuenta(self):
        assert S.cuenta_para_la_corta("larga", "rechazado") is True

    def test_una_retirada_vuelve_a_pendiente(self):
        assert S.cuenta_para_la_corta("larga", "retirada") is False

    def test_solo_rechazado_hace_contar(self):
        assert S.ESTADOS_DONDE_LA_DUDOSA_CUENTA == {"rechazado"}


class TestElSqlDeLosLectores:
    """La lectura de las fórmulas sin regla de atribución (`vis-f2`,
    `conf-f2`). La de `vis-f3`/`conf-f3` está en `test_atribucion.py`."""
    def _sql(self):
        return S.menciones_sin_regla_de_atribucion_sql("p", "d")

    def test_filtra_por_la_regla(self):
        sql = self._sql()
        assert "m.dudosa_por IS NULL OR rv.estado IN ('rechazado')" in sql
        assert "m.matcher_version = @matcher_version" in sql

    def test_el_ancla_se_calcula_como_la_de_python(self):
        sql = " ".join(self._sql().split())
        assert ("TO_HEX(SHA256(CONCAT( m.run_id, '|', m.response_id, '|', "
                "m.brand_id, '|', CAST(m.pos_char AS STRING))))") in sql
        assert ancla_id("r", "x", "b", 7) == __import__("hashlib").sha256(
            b"r|x|b|7").hexdigest()

    def test_la_decision_vigente_es_la_mas_reciente_y_la_retirada_es_nada(self):
        sql = self._sql()
        assert "ORDER BY decidido_en DESC" in sql
        assert "IF(estado = 'retirada', NULL, estado)" in sql
        assert "WHERE run_id = @run_id" in sql

    def test_es_un_left_join_para_que_una_sin_decision_no_desaparezca(self):
        assert "LEFT JOIN (" in self._sql()


class TestVisibilidad:
    ANTES = """
SELECT r.response_id, r.platform, r.category_id, r.run_index, r.answer_text,
       r.reactivo_id, m.brand_id, m.pos_char, LENGTH(m.mencion) AS largo_mencion
FROM `p.d.raw_responses` r
LEFT JOIN `p.d.menciones` m
  ON m.response_id = r.response_id
 AND m.matcher_version = @matcher_version
WHERE r.run_id = @run_id
  AND r.level = 'category'
  AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos)
"""

    def test_sin_dudosa_el_sql_es_el_de_hoy(self):
        assert VA.consulta("p", "d") == self.ANTES
        assert VA.consulta("p", "d", False) == self.ANTES
        assert "dudosa_por" not in VA.consulta("p", "d")

    def test_con_dudosa_lee_las_menciones_que_cuentan(self):
        sql = VA.consulta("p", "d", True)
        assert "rv.estado IN ('rechazado')" in sql
        assert "LEFT JOIN `p.d.menciones` m" not in sql
        assert "LEFT JOIN (\n  SELECT m.*" in sql
        # La respuesta sin menciones sigue apareciendo (LEFT JOIN externo).
        assert re.search(r"\) m\n  ON m\.response_id = r\.response_id", sql)

    class _Cli:
        def __init__(self):
            self.sql = []

        def query(self, sql, job_config=None):
            self.sql.append(sql)

            class _R:
                def result(self_):
                    return []
            return _R()

    def _leer(self, version, formula=None):
        c = self._Cli()
        VA.cargar_corpus(c, "p", "d", "run", version,
                         formula or F.vis_f2())
        return c.sql[0]

    @pytest.mark.parametrize("version", [V4, "alias-v4", "alias-v5"])
    def test_v4_y_v5_leen_como_hoy(self, version):
        assert self._leer(version) == self.ANTES

    def test_v6_pide_las_que_cuentan(self):
        assert "m.dudosa_por IS NULL" in self._leer(V6)

    def test_un_exp_con_solapes_tambien(self):
        assert "m.dudosa_por IS NULL" in self._leer(
            "exp:sinr1+sinr2+r1refinada+ruido+solapes")

    def test_con_regla_de_atribucion_lee_las_apariciones(self):
        sql = self._leer(V6, F.vis_f3())
        assert "WHERE a.cuenta" in sql
        assert "m.dudosa_por IS NULL OR rv.estado" not in sql

    def test_con_regla_de_atribucion_y_sin_solapes_levanta(self):
        with pytest.raises(ValueError, match="dudosa_por"):
            self._leer(V4, F.vis_f3())


class TestSensibilidadDePesos:
    def test_v4_es_el_sql_de_hoy(self):
        f2 = F.vis_f2()
        assert SP.consulta("p", "d", V4, f2) == SP.SQL.format(p="p", d="d")
        assert "dudosa_por" not in SP.consulta("p", "d", "alias-v5", f2)

    def test_v6_sin_regla_lee_las_que_cuentan_para_la_corta(self):
        sql = SP.consulta("p", "d", V6, F.vis_f2())
        assert "rv.estado IN ('rechazado')" in sql
        assert "LEFT JOIN `p.d.menciones` m" not in sql

    def test_la_vigente_lee_las_apariciones(self):
        sql = SP.consulta("p", "d", V6)
        assert "WHERE a.cuenta" in sql
        assert "LEFT JOIN `p.d.menciones` m" not in sql
        with pytest.raises(ValueError, match="dudosa_por"):
            SP.consulta("p", "d", V4)


# --------------------------------------------------------------------------
# La vista
# --------------------------------------------------------------------------

class TestLaVista:
    def test_sin_la_bandera_la_vista_es_la_de_hoy(self):
        sql = B.create_view_sql("p", "d")
        assert "dudosa" not in sql
        assert len(B.VISTA_COLUMNAS) == 25
        assert "dudosa_por" not in B.VISTA_COLUMNAS

    def test_con_la_bandera_expone_la_columna_al_final(self):
        sql = B.create_view_sql("p", "d", con_dudosa=True)
        assert B.VISTA_COLUMNAS_DUDOSA == B.VISTA_COLUMNAS + (
            "dudosa_por", "dudosa_tipo", "ancla_hermana_id")
        assert "du.dudosa_por AS dudosa_por" in sql
        assert re.search(r"dudosa_por OPTIONS\(description", sql)
        for c in B.VISTA_COLUMNAS_DUDOSA:
            assert re.search(rf"\b{c} OPTIONS\(description", sql), c

    def test_la_duda_entra_a_la_cola_aunque_los_jueces_no_la_sospechen(self):
        sql = " ".join(B.create_view_sql("p", "d", con_dudosa=True).split())
        assert ("IFNULL(r.estado, IF(b.nem_si * 2 > b.n_jueces OR "
                "du.dudosa_por IS NOT NULL, 'sospecha', NULL))") in sql

    def test_la_sospecha_de_los_jueces_sigue_siendo_un_hecho_de_los_jueces(self):
        sql = " ".join(B.create_view_sql("p", "d", con_dudosa=True).split())
        assert "(b.nem_si * 2 > b.n_jueces) AS sospecha_no_es_la_marca" in sql

    def test_la_dudosa_sin_decidir_no_cuenta_como_recomendacion(self):
        sql = " ".join(B.create_view_sql("p", "d", con_dudosa=True).split())
        assert ("AND IFNULL(r.estado, '') != 'confirmado' AND "
                "(du.dudosa_por IS NULL OR IFNULL(r.estado, '') = "
                "'rechazado')) AS cuenta_como_recomendacion") in sql

    def test_junta_por_las_cuatro_coordenadas_y_no_por_matcher_version(self):
        sql = B.create_view_sql("p", "d", con_dudosa=True)
        assert "du.run_id = b.run_id AND du.response_id = b.response_id" in sql
        assert "du.brand_id = b.brand_id AND du.pos_char = b.pos_char" in sql
        cte = sql[sql.index("dudosas AS ("):sql.index("SELECT b.*")]
        # La unica comparacion de matcher_version es la de la fila hermana
        # (las dos filas de un par son de la misma corrida); la
        # agregacion por ancla sigue siendo por las cuatro coordenadas.
        assert cte.count("matcher_version =") == 1
        assert "h.matcher_version = m.matcher_version" in cte
        assert "GROUP BY run_id, response_id, brand_id, pos_char" in cte
        assert "FROM `p.d.menciones`" in cte
        union = sql[sql.index("LEFT JOIN dudosas du"):]
        assert "matcher_version" not in union[:union.index("LEFT JOIN (")]

    def test_los_parentesis_cuadran(self):
        for con in (False, True):
            sql = B.create_view_sql("p", "d", con_dudosa=con)
            sin_comentarios = re.sub(r"--[^\n]*", "", sin_cadenas(sql))
            assert sin_comentarios.count("(") == sin_comentarios.count(")"), con

    def test_la_vigente_pasa_la_bandera(self):
        sql = B.create_view_vigente_sql("p", "d", ["j1", "j2"], con_dudosa=True)
        assert "juez_version IN ('j1', 'j2')" in sql
        assert "du.dudosa_por IS NOT NULL" in sql
        assert "dudosa" not in B.create_view_vigente_sql("p", "d", ["j1"])

    def test_las_descripciones_nuevas_advierten_lo_que_cambia(self):
        d = B.VISTA_DESCRIPCIONES_DUDOSA
        assert "MIENTRAS NADIE DECIDA NO CUENTA" in d["dudosa_por"]
        assert "'sospecha'" in d["estado_revision"]
        assert "rechazado" in d["cuenta_como_recomendacion"]
        assert d["estado_revision"].startswith(
            B.VISTA_DESCRIPCIONES["estado_revision"])


def sin_cadenas(sql: str) -> str:
    """Quita literales entre comillas (`'sospecha (x'`) y descripciones, que
    traen paréntesis sueltos y no son SQL."""
    sql = re.sub(r'"""(.*?)"""', '""', sql, flags=re.S)
    return re.sub(r"'[^']*'", "''", sql)


class _Tabla:
    def __init__(self, columnas=(), view_query=""):
        self.schema = [type("F", (), {"name": c})() for c in columnas]
        self.view_query = view_query


class _Cliente:
    def __init__(self, columnas, cruda="SELECT 1", vigente="WHERE juez_version "
                 "IN ('j1', 'j2')"):
        self._t = {"polaridad_consenso": _Tabla(view_query=cruda),
                   "polaridad_consenso_vigente": _Tabla(view_query=vigente),
                   "menciones": _Tabla(columnas)}
        self.queries = []

    def get_table(self, ref):
        return self._t[ref.rsplit(".", 1)[1]]

    def query(self, sql, job_config=None):
        self.queries.append(sql)

        class _J:
            def result(self_):
                return []
        return _J()


class TestLaMigracion:
    def test_sin_la_columna_levanta_y_no_escribe(self):
        c = _Cliente(["mencion_id"])
        with pytest.raises(RuntimeError, match="no tiene la columna dudosa_por"):
            B.migrar_vista_dudosa(c, "p", "d", escribir=True)
        assert c.queries == []

    def test_seca_por_defecto_devuelve_las_dos_vistas(self):
        c = _Cliente(["mencion_id", "dudosa_por", "dudosa_tipo"])
        s = B.migrar_vista_dudosa(c, "p", "d")
        assert len(s) == 2 and c.queries == []
        assert all("du.dudosa_por" in x for x in s)
        assert "polaridad_consenso_vigente" in s[1]
        assert "juez_version IN ('j1', 'j2')" in s[1]

    def test_con_escribir_corre_las_dos(self):
        c = _Cliente(["dudosa_por", "dudosa_tipo"])
        B.migrar_vista_dudosa(c, "p", "d", escribir=True)
        assert len(c.queries) == 2

    def test_es_idempotente(self):
        c = _Cliente(["dudosa_por", "dudosa_tipo"],
                     cruda="... ancla_hermana_id ...",
                     vigente="... ancla_hermana_id ...")
        assert B.migrar_vista_dudosa(c, "p", "d", escribir=True) == []
        assert c.queries == []

    def test_sin_lista_de_jueces_se_planta(self):
        c = _Cliente(["dudosa_por", "dudosa_tipo"], vigente="SELECT 1")
        with pytest.raises(RuntimeError, match="juez_version IN"):
            B.migrar_vista_dudosa(c, "p", "d", escribir=True)


class TestElDdlDeLaVista:
    def test_coincide_con_el_generador(self):
        assert G.ARCHIVO.read_text(encoding="utf-8") == G.generar(), (
            "regenerar: PYTHONPATH=. python -m scripts.ddl."
            "generar_vista_dudosa_por")

    def test_dice_que_no_esta_ejecutado_y_el_orden(self):
        ddl = G.ARCHIVO.read_text(encoding="utf-8")
        assert ddl.startswith("-- NO EJECUTADO")
        assert "menciones_dudosa_por.sql" in ddl
        assert "LA_VISTA_TRAE_DUDOSA_POR" in ddl
        assert "CREATE OR REPLACE VIEW `mi-proyecto.segunlaia." \
               "polaridad_consenso`" in ddl

    def test_no_toca_datos(self):
        cuerpo = "\n".join(l for l in G.ARCHIVO.read_text(
            encoding="utf-8").splitlines() if not l.startswith("--")).upper()
        for prohibido in ("UPDATE ", "DELETE ", "DROP ", "TRUNCATE ",
                          "INSERT ", "MERGE "):
            assert prohibido not in cuerpo
