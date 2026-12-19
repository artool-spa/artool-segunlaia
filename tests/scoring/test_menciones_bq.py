"""Tests de la persistencia de `segunlaia.menciones` (C10).

Doble de test con la misma superficie del cliente de BigQuery
(`load_table_from_json`, `query`, `delete_table`): ninguna llamada real.
"""
from __future__ import annotations

import re

import pytest

from segunlaia.scoring.menciones import Mencion
from segunlaia.scoring.menciones_bq import (
    CLUSTERING, MENCIONES_SCHEMA, Progreso, create_table_sql, escribir, fila,
    filas_de_respuesta, merge_sql, respuestas_sql,
)


def m(brand_id="bci", pos=10, veces=1, mencion="Bci", metodo="alias",
      confianza="medio", response_id="r1"):
    return Mencion(response_id=response_id, run_id="alpha-v1-20260919",
                   matcher_version="alias-v1", brand_id=brand_id,
                   mencion=mencion, pos_char=pos, veces=veces, metodo=metodo,
                   confianza=confianza)


class _Job:
    def __init__(self, filas=None, afectadas=0):
        self._filas = filas or []
        self.num_dml_affected_rows = afectadas

    def result(self):
        return self._filas


class ClienteFalso:
    """Superficie mínima del cliente de BigQuery que usa `escribir`."""

    def __init__(self, afectadas=0):
        self.cargas, self.queries, self.borradas = [], [], []
        self._afectadas = afectadas

    def load_table_from_json(self, filas, destino, job_config=None):
        self.cargas.append((list(filas), destino, job_config))
        return _Job()

    def query(self, sql, job_config=None):
        self.queries.append(sql)
        return _Job(afectadas=self._afectadas)

    def delete_table(self, tabla, not_found_ok=False):
        self.borradas.append(tabla)


# --------------------------------------------------------------------------
# Schema y DDL
# --------------------------------------------------------------------------

class TestSchema:
    def test_las_once_columnas_de_c10(self):
        nombres = [f["name"] for f in MENCIONES_SCHEMA]
        assert nombres == [
            "mencion_id", "response_id", "run_id", "matcher_version",
            "brand_id", "mencion", "orden", "pos_char", "veces", "metodo",
            "confianza"]

    def test_modos_del_contrato(self):
        modos = {f["name"]: f["mode"] for f in MENCIONES_SCHEMA}
        assert modos["brand_id"] == "NULLABLE"
        assert modos["confianza"] == "NULLABLE"
        for req in ("mencion_id", "response_id", "run_id", "matcher_version",
                    "mencion", "orden", "pos_char", "veces", "metodo"):
            assert modos[req] == "REQUIRED"

    def test_ddl_agrupa_y_no_particiona(self):
        ddl = create_table_sql("p", "d")
        assert "CREATE TABLE IF NOT EXISTS `p.d.menciones`" in ddl
        assert f"CLUSTER BY {', '.join(CLUSTERING)}" in ddl
        assert "PARTITION BY" not in ddl, "~90.000 filas: partir no ahorra escaneo"

    def test_ddl_marca_los_not_null(self):
        ddl = create_table_sql("p", "d")
        assert "mencion_id STRING NOT NULL" in ddl
        assert "brand_id STRING" in ddl and "brand_id STRING NOT NULL" not in ddl


# --------------------------------------------------------------------------
# MERGE
# --------------------------------------------------------------------------

class TestMerge:
    def test_es_insert_if_absent(self):
        sql = merge_sql("p.d.menciones", "p.d._stg")
        assert "WHEN NOT MATCHED THEN INSERT" in sql
        assert "WHEN MATCHED" not in sql, "nunca sobreescribe"
        assert "UPDATE" not in sql
        assert "DELETE" not in sql and "TRUNCATE" not in sql

    def test_la_llave_es_mencion_id(self):
        assert "ON T.mencion_id = S.mencion_id" in merge_sql("t", "s")

    def test_inserta_las_once_columnas(self):
        sql = merge_sql("t", "s")
        for f in MENCIONES_SCHEMA:
            assert re.search(rf"\b{f['name']}\b", sql), f"falta {f['name']}"


class TestEscribir:
    def test_carga_mergea_y_limpia_el_staging(self):
        c = ClienteFalso(afectadas=3)
        n = escribir(c, "p", "d", [fila(m(), 1)])
        assert n == 3
        assert len(c.cargas) == 1 and len(c.queries) == 1
        staging = c.cargas[0][1]
        assert "_staging_menciones_" in staging
        assert c.borradas == [staging], "el staging se borra siempre"

    def test_el_staging_se_borra_aunque_el_merge_falle(self):
        class Explota(ClienteFalso):
            def query(self, sql, job_config=None):
                raise RuntimeError("boom")
        c = Explota()
        with pytest.raises(RuntimeError):
            escribir(c, "p", "d", [fila(m(), 1)])
        assert len(c.borradas) == 1, "un staging huérfano por corrida fallida"

    def test_sin_filas_no_toca_bigquery(self):
        c = ClienteFalso()
        assert escribir(c, "p", "d", []) == 0
        assert not c.cargas and not c.queries

    def test_cada_lote_usa_un_staging_distinto(self):
        c = ClienteFalso()
        escribir(c, "p", "d", [fila(m(), 1)])
        escribir(c, "p", "d", [fila(m(), 1)])
        assert c.cargas[0][1] != c.cargas[1][1]


# --------------------------------------------------------------------------
# Filas
# --------------------------------------------------------------------------

class TestFilas:
    def test_orden_por_pos_char(self):
        filas = filas_de_respuesta([m("b", pos=30), m("a", pos=10), m("c", pos=20)])
        assert [f["brand_id"] for f in filas] == ["a", "c", "b"]
        assert [f["orden"] for f in filas] == [1, 2, 3]

    def test_mencion_id_va_en_la_fila(self):
        men = m()
        assert fila(men, 1)["mencion_id"] == men.mencion_id

    def test_respuesta_sin_menciones(self):
        assert filas_de_respuesta([]) == []

    def test_la_fila_tiene_exactamente_las_columnas_del_schema(self):
        assert set(fila(m(), 1)) == {f["name"] for f in MENCIONES_SCHEMA}


# --------------------------------------------------------------------------
# Resumibilidad
# --------------------------------------------------------------------------

class TestResumibilidad:
    """El retome es por anti-join, no por marca de agua.

    La primera versión retomaba desde `MAX(response_id)` y estaba mal:
    `response_id` es un SHA-256, así que una fila nueva cae en una posición
    uniformemente aleatoria del orden. Medido sobre la corrida real, que sigue
    creciendo: de 354 respuestas pendientes, **las 354 estaban por debajo de
    la marca** y ninguna por encima. El job las salteaba todas y reportaba
    "0 respuestas" — indistinguible de haber terminado.
    """

    def test_es_anti_join_contra_menciones(self):
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert "LEFT JOIN" in sql
        assert "m.response_id IS NULL" in sql

    def test_el_anti_join_filtra_por_version(self):
        """Sin esto, las filas de una versión taparían a las de la otra y la
        segunda nunca se poblaría."""
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert "matcher_version = @matcher_version" in sql

    def test_el_anti_join_filtra_por_corrida(self):
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert sql.count("@run_id") >= 2, "la corrida acota los dos lados"

    def test_no_quedan_rastros_de_la_marca_de_agua(self):
        """Control de regresión del defecto, no solo del arreglo."""
        import segunlaia.scoring.menciones_bq as mod
        assert not hasattr(mod, "watermark_sql")
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert "MAX(response_id)" not in sql
        assert "@desde" not in sql
        assert "response_id >" not in sql

    def test_solo_status_ok(self):
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert "r.status = 'ok'" in sql

    def test_orden_total_estable(self):
        sql = respuestas_sql("p", "d", "run-1", None, None)
        assert "ORDER BY r.response_id" in sql

    def test_filtro_de_nivel_opcional(self):
        assert "r.level = @nivel" in respuestas_sql("p", "d", "r", "category", None)
        assert "@nivel" not in respuestas_sql("p", "d", "r", None, None)

    def test_limite_es_entero_no_interpolacion_libre(self):
        """El límite viene de la CLI y va interpolado en el SQL (LIMIT no
        acepta parámetro en BigQuery). El `int()` es la defensa, y falla
        fuerte en vez de dejar pasar la cadena."""
        assert "LIMIT 5" in respuestas_sql("p", "d", "r", None, "5")
        with pytest.raises(ValueError):
            respuestas_sql("p", "d", "r", None, "5; DROP TABLE x")

    def test_progreso_arranca_en_cero(self):
        pr = Progreso()
        assert (pr.respuestas, pr.menciones, pr.insertadas) == (0, 0, 0)
