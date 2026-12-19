"""Escritura idempotente: el MERGE por response_id no duplica ni sobreescribe.

La garantía de idempotencia tiene dos mitades, cada una con su test:
  1. response_id determinístico (tests/test_models.py — vector del fixture);
  2. el MERGE inserta SOLO los response_id no existentes (acá).
CI no toca BigQuery: se usa un doble con la superficie mínima del cliente.
"""
import json
from pathlib import Path

import pytest

from segunlaia.bq import (
    RAW_RESPONSES_SCHEMA,
    SchemaDriftError,
    alter_table_add_columns_sql,
    ensure_schema,
    existing_response_ids,
    merge_sql,
    schema_diff,
    write_rows_idempotent,
)

FIXTURES = Path(__file__).parent / "fixtures" / "raw_responses"


class _Job:
    def __init__(self, affected=None):
        self.num_dml_affected_rows = affected

    def result(self):
        return self


class FakeBqClient:
    """Doble con la superficie que usa write_rows_idempotent. Simula un
    destino que ya contiene filas: `existing_ids` (comportamiento previo —
    ya existen, status arbitrario/no reemplazable) o `existing_rows`
    ({response_id: status}, para simular el modo replace_error_rows sobre
    filas 'error' concretas). El MERGE real solo reemplaza cuando la fila
    destino tiene status='error' Y el SQL trae la cláusula de reemplazo —
    acá se detecta esa cláusula inspeccionando el SQL producido (igual que
    ya hacía TestMergeSql con 'WHEN MATCHED' en el sql)."""

    def __init__(self, existing_ids=(), existing_rows=None):
        self.existing_rows: dict = dict(existing_rows or {})
        for rid in existing_ids:
            self.existing_rows.setdefault(rid, "ok")
        self.loaded_rows = None
        self.staging_table = None
        self.queries = []
        self.deleted = []

    @property
    def existing_ids(self):
        return set(self.existing_rows)

    def load_table_from_json(self, rows, table, job_config=None):
        self.loaded_rows = rows
        self.staging_table = table
        return _Job()

    def query(self, sql):
        self.queries.append(sql)
        replace_errors = "AND T.status = 'error'" in sql
        affected = 0
        for r in self.loaded_rows:
            rid = r["response_id"]
            if rid not in self.existing_rows:
                self.existing_rows[rid] = r["status"]
                affected += 1
            elif replace_errors and self.existing_rows[rid] == "error":
                self.existing_rows[rid] = r["status"]
                affected += 1
            # si ya existe y no aplica reemplazo: no se toca (default)
        return _Job(affected=affected)

    def delete_table(self, table, not_found_ok=False):
        self.deleted.append(table)


def _fila(nombre: str) -> dict:
    """Una fila de ejemplo (`<nombre>.ejemplo.json`) sin la `_nota`."""
    d = json.loads((FIXTURES / f"{nombre}.ejemplo.json").read_text())
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _rows():
    return [_fila("scraped_chatgpt_ok"), _fila("scraped_google_ai_mode_sources_vacias")]


class TestMergeSql:
    def test_solo_inserta_no_matcheados(self):
        sql = merge_sql("p.d.raw_responses", "p.d._staging_x")
        assert "T.response_id = S.response_id" in sql
        assert "WHEN NOT MATCHED" in sql
        # Sin UPDATE: una fila existente no se sobreescribe (primera captura gana)
        assert "WHEN MATCHED" not in sql

    def test_replace_error_rows_agrega_clausula_de_reemplazo(self):
        """Incidente real 2026-09-01 (run-poc11-api-nosearch-1/chatgpt): modo
        opt-in para no tener que borrar filas 'error' a mano en producción."""
        sql = merge_sql("p.d.raw_responses", "p.d._staging_x", replace_error_rows=True)
        assert "WHEN MATCHED AND T.status = 'error' THEN" in sql
        assert "UPDATE SET" in sql

    def test_replace_error_rows_false_no_agrega_clausula(self):
        """default explícito: mismo SQL que sin el parámetro."""
        sql = merge_sql("p.d.raw_responses", "p.d._staging_x", replace_error_rows=False)
        assert "WHEN MATCHED" not in sql


class TestWriteRowsIdempotent:
    def test_primera_escritura_inserta_todo(self):
        client = FakeBqClient()
        inserted = write_rows_idempotent(client, "p", "segunlaia", _rows())
        assert inserted == 2
        assert client.staging_table.startswith("p.segunlaia._staging_raw_responses_")
        assert client.queries and "MERGE" in client.queries[0]
        assert client.deleted == [client.staging_table]  # staging siempre se limpia

    def test_reproceso_no_duplica(self):
        rows = _rows()
        client = FakeBqClient(existing_ids=[r["response_id"] for r in rows])
        inserted = write_rows_idempotent(client, "p", "segunlaia", rows)
        assert inserted == 0

    def test_schema_cubre_el_contrato_c1(self):
        fixture = _fila("scraped_chatgpt_ok")
        schema_fields = {f["name"] for f in RAW_RESPONSES_SCHEMA}
        assert schema_fields == set(fixture.keys())

    # -- replace_error_rows (incidente real, 2026-09-01) -------------------

    def test_default_no_reemplaza_filas_error_existentes(self):
        """Sin replace_error_rows (default), una fila 'error' existente NO
        se toca — mismo comportamiento de siempre, aunque la nueva captura
        traiga un resultado 'ok' para el mismo response_id."""
        rows = _rows()
        client = FakeBqClient(existing_rows={rows[0]["response_id"]: "error"})
        inserted = write_rows_idempotent(client, "p", "segunlaia", rows)
        assert inserted == 1  # solo la fila 2, nunca vista
        assert client.existing_rows[rows[0]["response_id"]] == "error"  # intacta

    def test_replace_error_rows_reemplaza_solo_las_error(self):
        rows = _rows()
        client = FakeBqClient(existing_rows={
            rows[0]["response_id"]: "error",  # se reemplaza
            rows[1]["response_id"]: "ok",     # NUNCA se toca
        })
        inserted = write_rows_idempotent(
            client, "p", "segunlaia", rows, replace_error_rows=True)
        assert inserted == 1  # solo la que estaba en error
        assert client.existing_rows[rows[0]["response_id"]] == rows[0]["status"]
        assert client.existing_rows[rows[1]["response_id"]] == "ok"  # sin cambios

    def test_replace_error_rows_nunca_toca_una_fila_ok(self):
        """Guardia dura: aunque se pida replace_error_rows=True, una fila
        'ok' jamás se reemplaza — la condición vive en el SQL (T.status =
        'error'), no en una capa de Python que se pueda saltar."""
        rows = _rows()
        client = FakeBqClient(existing_rows={r["response_id"]: "ok" for r in rows})
        inserted = write_rows_idempotent(
            client, "p", "segunlaia", rows, replace_error_rows=True)
        assert inserted == 0
        assert all(v == "ok" for v in client.existing_rows.values())


class _FakeSelectResult:
    def __init__(self, rows):
        self._rows = rows

    def result(self):
        return self._rows


class _FakeSelectClient:
    """Doble mínimo para existing_response_ids (C8, Experimento Lente de
    Audiencia — resumibilidad sin re-pagar condiciones ya capturadas):
    ignora el SQL, devuelve `rows` fijas y graba el job_config recibido
    para verificar que run_id viaja parametrizado."""

    def __init__(self, rows):
        self._rows = rows
        self.calls: list[dict] = []

    def query(self, sql, job_config=None):
        self.calls.append({"sql": sql, "job_config": job_config})
        return _FakeSelectResult(self._rows)


class TestExistingResponseIds:
    def test_devuelve_el_set_de_response_id(self):
        client = _FakeSelectClient([{"response_id": "a"}, {"response_id": "b"}])
        ids = existing_response_ids(client, "p", "segunlaia", "run-x")
        assert ids == {"a", "b"}

    def test_set_vacio_si_no_hay_filas(self):
        client = _FakeSelectClient([])
        assert existing_response_ids(client, "p", "segunlaia", "run-x") == set()

    def test_run_id_viaja_como_parametro_de_query_no_interpolado(self):
        """No se concatena el run_id directo en el SQL (evita inyección) —
        viaja como bigquery.ScalarQueryParameter."""
        client = _FakeSelectClient([])
        existing_response_ids(client, "p", "segunlaia", "run-x'; DROP TABLE x --")
        sql = client.calls[0]["sql"]
        assert "run-x" not in sql  # el valor NUNCA se interpola en el texto
        assert "@run_id" in sql
        params = client.calls[0]["job_config"].query_parameters
        assert params[0].name == "run_id"
        assert params[0].value == "run-x'; DROP TABLE x --"

    def test_sql_referencia_la_tabla_correcta(self):
        client = _FakeSelectClient([])
        existing_response_ids(client, "myproject", "mydataset", "run-x")
        assert "`myproject.mydataset.raw_responses`" in client.calls[0]["sql"]


class _FakeRunRowsClient:
    """A diferencia de _FakeSelectClient (devuelve rows fijas SIN mirar el
    SQL), esta simula el filtro real por `status` — necesario para probar
    `exclude_statuses` como COMPORTAMIENTO, no solo como wiring de SQL."""

    def __init__(self, rows: list[dict]):
        self._rows = rows  # [{"response_id": ..., "status": ...}, ...]
        self.calls: list[dict] = []

    def query(self, sql, job_config=None):
        self.calls.append({"sql": sql, "job_config": job_config})
        excluded: set[str] = set()
        for p in (job_config.query_parameters if job_config else []):
            if p.name == "excluded_statuses":
                excluded = set(p.values)
        rows = [r for r in self._rows if r["status"] not in excluded]
        return _FakeSelectResult([{"response_id": r["response_id"]} for r in rows])


class TestExistingResponseIdsExcludeStatuses:
    """Hallazgo real (2026-09-13): sin esto, un relanzamiento saltaba
    las 360 filas status='error' del actor de Apify como "ya capturadas"
    — el barrido no reintentaba nada. La garantía de C1 (una fila 'ok'/
    'empty' nunca se toca) vive en el MERGE (write_rows_idempotent), no
    acá — acá solo se decide qué se vuelve a INTENTAR."""

    def test_sin_exclude_statuses_devuelve_todo_sin_filtrar(self):
        """Comportamiento de SIEMPRE, sin el parámetro nuevo — retrocompatible."""
        client = _FakeRunRowsClient([
            {"response_id": "ok1", "status": "ok"},
            {"response_id": "err1", "status": "error"},
        ])
        ids = existing_response_ids(client, "p", "segunlaia", "run-x")
        assert ids == {"ok1", "err1"}

    def test_exclude_error_saca_las_filas_en_error_del_set(self):
        """Las condiciones en error dejan de estar "ya capturadas" — el
        runner las va a reintentar."""
        client = _FakeRunRowsClient([
            {"response_id": "ok1", "status": "ok"},
            {"response_id": "empty1", "status": "empty"},
            {"response_id": "err1", "status": "error"},
        ])
        ids = existing_response_ids(
            client, "p", "segunlaia", "run-x", exclude_statuses=("error",))
        assert ids == {"ok1", "empty1"}
        assert "err1" not in ids

    def test_ok_y_empty_nunca_se_excluyen_aunque_se_pida(self):
        """Guardia conceptual: aunque alguien pase 'ok'/'empty' a
        exclude_statuses (uso indebido de la función), la garantía real de
        que esas filas nunca se re-pagan/reemplazan vive en el MERGE —
        pero esta función SÍ hace lo que se le pide literalmente (no tiene
        una lista blanca hardcodeada), así que este test documenta que la
        responsabilidad de nunca pasar 'ok'/'empty' es del LLAMADOR
        (audience_lens_job.py), no de esta función. Ver ese módulo."""
        client = _FakeRunRowsClient([{"response_id": "ok1", "status": "ok"}])
        ids = existing_response_ids(
            client, "p", "segunlaia", "run-x", exclude_statuses=("ok",))
        assert ids == set()  # la función obedece — el llamador es quien no debe pedir esto

    def test_no_agrega_la_clausula_si_exclude_statuses_esta_vacio(self):
        client = _FakeSelectClient([])
        existing_response_ids(client, "p", "segunlaia", "run-x")
        assert "excluded_statuses" not in client.calls[0]["sql"]

    def test_agrega_la_clausula_y_el_parametro_array_correcto(self):
        client = _FakeSelectClient([])
        existing_response_ids(
            client, "p", "segunlaia", "run-x", exclude_statuses=("error",))
        sql = client.calls[0]["sql"]
        assert "AND status NOT IN UNNEST(@excluded_statuses)" in sql
        params = client.calls[0]["job_config"].query_parameters
        array_param = next(p for p in params if p.name == "excluded_statuses")
        assert array_param.values == ["error"]


# ---------------------------------------------------------------------------
# Chequeo de schema vs. tabla real (incidente real, 2026-09-12): el
# ejecutor del Experimento Lente de Audiencia mandó un insert de 29
# columnas contra una tabla de 21 — el DDL de las 8 columnas nuevas de C8
# nunca se corrió contra BigQuery real. ensure_schema() detecta esto ANTES
# de gastar la primera llamada a un proveedor.
# ---------------------------------------------------------------------------

ALL_COLUMN_NAMES = [f["name"] for f in RAW_RESPONSES_SCHEMA]


class TestSchemaDiff:
    def test_sin_drift_devuelve_lista_vacia(self):
        client = _FakeSelectClient([{"column_name": n} for n in ALL_COLUMN_NAMES])
        assert schema_diff(client, "p", "segunlaia") == []

    def test_detecta_las_columnas_faltantes_del_incidente_real(self):
        """Reproduce el incidente real: la tabla tiene las 21 columnas
        viejas, faltan las 8 de C8.

        Las 4 columnas de la batería Alpha (2026-09-19) se excluyen acá
        junto con las de C8: el incidente que este test reproduce ocurrió
        cuando la tabla tenía 21 columnas, y ese 21 es un dato histórico,
        no el largo actual del schema. Toda extensión posterior de
        RAW_RESPONSES_SCHEMA tiene que restarse igual, o el test deja de
        reproducir el incidente y pasa a medir otra cosa."""
        c8_columns = {"arm", "audience", "induction_mode", "preamble_id",
                      "turn_count", "turn_index", "conversation_id", "variant_of"}
        alpha_columns = {"reactivo_id", "dimension", "registro", "web_search"}
        old_columns = [n for n in ALL_COLUMN_NAMES
                       if n not in c8_columns and n not in alpha_columns]
        assert len(old_columns) == 21  # el número real del incidente
        client = _FakeSelectClient([{"column_name": n} for n in old_columns])
        missing = schema_diff(client, "p", "segunlaia")
        assert set(missing) == c8_columns | alpha_columns

    def test_tabla_completamente_vacia_todas_faltan(self):
        client = _FakeSelectClient([])
        missing = schema_diff(client, "p", "segunlaia")
        assert set(missing) == set(ALL_COLUMN_NAMES)

    def test_consulta_information_schema_de_la_tabla_correcta(self):
        client = _FakeSelectClient([{"column_name": n} for n in ALL_COLUMN_NAMES])
        schema_diff(client, "myproject", "mydataset", table="raw_responses")
        sql = client.calls[0]["sql"]
        assert "myproject.mydataset`.INFORMATION_SCHEMA.COLUMNS" in sql
        params = client.calls[0]["job_config"].query_parameters
        assert params[0].value == "raw_responses"


class TestAlterTableAddColumnsSql:
    def test_genera_add_column_if_not_exists_por_cada_faltante(self):
        sql = alter_table_add_columns_sql(["arm", "turn_index"], "p", "segunlaia")
        assert "ADD COLUMN IF NOT EXISTS arm STRING" in sql
        assert "ADD COLUMN IF NOT EXISTS turn_index INT64" in sql
        assert "`p.segunlaia.raw_responses`" in sql

    def test_columna_repeated_escalar_usa_array(self):
        sql = alter_table_add_columns_sql(["query_fan_out"], "p", "segunlaia")
        assert "ADD COLUMN IF NOT EXISTS query_fan_out ARRAY<STRING>" in sql

    def test_columna_record_no_soportada_lanza_valueerror(self):
        """Un STRUCT nuevo se agrega a mano, con revisión explícita — el
        auto-DDL no adivina su definición completa."""
        with pytest.raises(ValueError, match="sources"):
            alter_table_add_columns_sql(["sources"], "p", "segunlaia")


class TestEnsureSchema:
    def test_sin_drift_no_hace_nada(self):
        client = _FakeSelectClient([{"column_name": n} for n in ALL_COLUMN_NAMES])
        ensure_schema(client, "p", "segunlaia")  # no debe lanzar
        assert len(client.calls) == 1  # solo el SELECT de schema_diff, ningún DDL

    def test_con_drift_y_sin_auto_migrate_lanza_con_el_ddl_exacto(self):
        old_columns = [n for n in ALL_COLUMN_NAMES if n != "arm"]
        client = _FakeSelectClient([{"column_name": n} for n in old_columns])
        with pytest.raises(SchemaDriftError, match="ADD COLUMN IF NOT EXISTS arm STRING"):
            ensure_schema(client, "p", "segunlaia", auto_migrate=False)
        assert len(client.calls) == 1  # NUNCA corrió ningún ALTER TABLE

    def test_con_drift_y_auto_migrate_corre_el_alter_table(self):
        old_columns = [n for n in ALL_COLUMN_NAMES if n != "arm"]
        client = _FakeSelectClient([{"column_name": n} for n in old_columns])
        ensure_schema(client, "p", "segunlaia", auto_migrate=True)  # no debe lanzar
        assert len(client.calls) == 2  # el SELECT + el ALTER TABLE
        assert "ALTER TABLE" in client.calls[1]["sql"]
        assert "ADD COLUMN IF NOT EXISTS arm STRING" in client.calls[1]["sql"]

    def test_schema_drift_error_es_systemexit(self):
        """Un job que no la captura explícitamente debe terminar el
        proceso con el mensaje completo — antes de construir ningún
        provider ni gastar ninguna llamada."""
        assert issubclass(SchemaDriftError, SystemExit)
