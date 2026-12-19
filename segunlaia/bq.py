"""Escritura idempotente en BigQuery `segunlaia.raw_responses` (contrato C1).

Estrategia: staging table + MERGE por `response_id`. Reprocesar la misma
corrida no duplica filas (el `response_id` es determinístico — regla C1); por
DEFECTO una fila existente NO se sobreescribe (la primera captura gana, el
reproceso es para completar huecos).

MODO DE REEMPLAZO DE FILAS EN ERROR. Una corrida que falló en parte (por
ejemplo, un proveedor sin crédito) deja filas `status='error'`, y el
insert-if-absent rebotaría su recaptura. `write_rows_idempotent(..., replace_error_rows=True)`
es un modo explícito y OPT-IN (default `False`, sin cambio de comportamiento)
que además reemplaza filas EXISTENTES cuyo `status` actual sea 'error' — la
condición `T.status = 'error'` vive en el propio SQL del MERGE, no en una
capa de Python aparte que se pueda saltar por error: una fila `status='ok'`
o `'empty'` JAMÁS se toca, tenga `replace_error_rows` el valor que tenga.
Ver C6 (`BQ_REPLACE_ERROR_ROWS`).
"""
from __future__ import annotations

import uuid

RAW_RESPONSES_SCHEMA = [
    {"name": "response_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "captured_at", "type": "TIMESTAMP", "mode": "REQUIRED"},
    {"name": "method", "type": "STRING", "mode": "REQUIRED"},
    {"name": "platform", "type": "STRING", "mode": "REQUIRED"},
    {"name": "platform_detail", "type": "STRING", "mode": "REQUIRED"},
    {"name": "locale", "type": "STRING", "mode": "REQUIRED"},
    {"name": "level", "type": "STRING", "mode": "REQUIRED"},
    {"name": "brand_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "category_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "prompt_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "prompt_text", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_index", "type": "INT64", "mode": "REQUIRED"},
    {"name": "answer_text", "type": "STRING", "mode": "REQUIRED"},
    {"name": "sources", "type": "RECORD", "mode": "REPEATED", "fields": [
        {"name": "title", "type": "STRING", "mode": "NULLABLE"},
        {"name": "url", "type": "STRING", "mode": "NULLABLE"},
        {"name": "domain", "type": "STRING", "mode": "NULLABLE"},
        {"name": "position", "type": "INT64", "mode": "NULLABLE"},
    ]},
    {"name": "query_fan_out", "type": "STRING", "mode": "REPEATED"},
    {"name": "status", "type": "STRING", "mode": "REQUIRED"},
    {"name": "error_message", "type": "STRING", "mode": "NULLABLE"},
    {"name": "provider_run_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "latency_ms", "type": "INT64", "mode": "NULLABLE"},
    {"name": "raw_item", "type": "STRING", "mode": "NULLABLE"},
    # C8 (Experimento Lente de Audiencia, 2026-09-12) — todas NULLABLE,
    # null fuera de ese experimento. Ver models.py.
    {"name": "arm", "type": "STRING", "mode": "NULLABLE"},
    {"name": "audience", "type": "STRING", "mode": "NULLABLE"},
    {"name": "induction_mode", "type": "STRING", "mode": "NULLABLE"},
    {"name": "preamble_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "turn_count", "type": "INT64", "mode": "NULLABLE"},
    {"name": "turn_index", "type": "INT64", "mode": "NULLABLE"},
    {"name": "conversation_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "variant_of", "type": "STRING", "mode": "NULLABLE"},
    # --- Batería Alpha v3.1 (2026-09-19) — todas NULLABLE, null fuera de
    # esa batería. COLUMNAS NUEVAS, no reúso de `arm`/`audience`/
    # `induction_mode` (decisión reportada al operador antes de correr):
    #   · `audience` ya tiene enum cerrado en C8 ('general'|'inversionista'|
    #     'postulante'|'periodista') y 3.300 filas persistidas con ese
    #     significado. Meter los registros Alpha ahí vuelve ambiguo todo
    #     filtro aguas abajo y funde las dos baterías para siempre; con
    #     columnas propias se separan con un predicado (`reactivo_id IS
    #     NULL` = experimento, `arm IS NULL` = Alpha).
    #   · `dimension` es INT64 y `arm` es STRING: reusar obliga a mentir en
    #     el tipo o a castear en cada query.
    #   · Cuatro columnas NULLABLE cuestan un ALTER TABLE aditivo, que es
    #     exactamente lo que ensure_schema()/AUTO_MIGRATE_SCHEMA ya cubren;
    #     un reúso mal elegido no se revierte sin reescribir historia.
    #
    # `web_search` es columna y no un campo de corrida: en la POC 1.1 el
    # modo de búsqueda era uno por corrida entera y vivía en
    # `segunlaia_runs/{run_id}.api_web_search` (C6/C7 — C1 explícitamente NO
    # ganó columna, y estaba bien). En Alpha 3.1/3.2/3.3 corren en los DOS
    # brazos dentro de la MISMA corrida, así que el campo de C7 ya no
    # distingue filas y el brazo de control sería indistinguible del normal.
    {"name": "reactivo_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "dimension", "type": "INT64", "mode": "NULLABLE"},
    {"name": "registro", "type": "STRING", "mode": "NULLABLE"},
    {"name": "web_search", "type": "BOOL", "mode": "NULLABLE"},
]

_MERGE_SQL = """
MERGE `{target}` T
USING `{staging}` S
ON T.response_id = S.response_id
WHEN NOT MATCHED THEN
  INSERT ROW
"""

# Solo se agrega cuando replace_error_rows=True (ver merge_sql). La condición
# T.status = 'error' es la ÚNICA guarda — vive en el SQL mismo, no en Python.
_REPLACE_ERROR_ROWS_CLAUSE = """WHEN MATCHED AND T.status = 'error' THEN
  UPDATE SET
    captured_at = S.captured_at,
    platform_detail = S.platform_detail,
    answer_text = S.answer_text,
    sources = S.sources,
    query_fan_out = S.query_fan_out,
    status = S.status,
    error_message = S.error_message,
    provider_run_id = S.provider_run_id,
    latency_ms = S.latency_ms,
    raw_item = S.raw_item
"""


def merge_sql(target: str, staging: str, replace_error_rows: bool = False) -> str:
    """SQL del MERGE. Por defecto (`replace_error_rows=False`): inserta SOLO
    response_id no existentes — una fila existente nunca se sobreescribe,
    sea cual sea su `status` (comportamiento histórico, sin cambios).

    Con `replace_error_rows=True` (opt-in explícito, ver docstring del
    módulo y BQ_REPLACE_ERROR_ROWS en C6): agrega una segunda cláusula que
    además reemplaza filas EXISTENTES con `status='error'` — nunca 'ok' ni
    'empty', esa condición está en el propio SQL."""
    sql = _MERGE_SQL.format(target=target, staging=staging)
    if replace_error_rows:
        sql += _REPLACE_ERROR_ROWS_CLAUSE
    return sql


def write_rows_idempotent(client, project: str, dataset: str, rows: list[dict],
                          table: str = "raw_responses",
                          replace_error_rows: bool = False) -> int:
    """Carga `rows` a una staging table y las mergea a `dataset.table` por
    response_id. Devuelve cuántas filas se insertaron (y, con
    `replace_error_rows=True`, también cuántas filas 'error' se
    reemplazaron — `num_dml_affected_rows` de BigQuery cuenta ambas para un
    MERGE, no se separan).

    `client` es un google.cloud.bigquery.Client (o un doble de test con la
    misma superficie: load_table_from_json, query, delete_table).
    """
    from google.cloud import bigquery  # lazy: los tests usan un doble

    target = f"{project}.{dataset}.{table}"
    staging = f"{project}.{dataset}._staging_{table}_{uuid.uuid4().hex[:12]}"

    schema = [bigquery.SchemaField.from_api_repr(f) for f in RAW_RESPONSES_SCHEMA]
    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    client.load_table_from_json(rows, staging, job_config=job_config).result()
    try:
        job = client.query(merge_sql(target, staging, replace_error_rows=replace_error_rows))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


def existing_response_ids(client, project: str, dataset: str, run_id: str,
                          table: str = "raw_responses",
                          exclude_statuses: tuple[str, ...] = ()) -> set[str]:
    """`response_id` ya persistidos para un `run_id` — UNA query de solo
    lectura al arrancar (no por condición). Usado por el ejecutor del
    Experimento Lente de Audiencia (C8) para no re-pagar
    condiciones ya capturadas al reanudar una corrida cortada — el MERGE
    (arriba) ya da idempotencia de DATOS (no duplica filas), pero por sí
    solo no evita volver a LLAMAR (y volver a pagar) al proveedor por una
    condición cuya fila ya existe.

    `exclude_statuses` (2026-09-13, hallazgo real de producción — ver
    README.md Gotchas y `audience_lens.py`): el actor de Apify falló
    360/420 condiciones scraped por un bug de formato del prompt (saltos
    de línea). Sin este parámetro, esta función devolvía TODOS los
    response_id sin filtrar por estado, así que un relanzamiento saltaba
    las 360 filas `status='error'` como "ya capturadas" — el barrido
    completo no habría reintentado nada. Pasar `('error',)` para que esas
    condiciones se reintenten. **Nunca** poner `'ok'` ni `'empty'` acá: la
    garantía de `write_rows_idempotent` (arriba, y C1) es
    que esas filas no se tocan jamás — este parámetro solo decide qué se
    vuelve a INTENTAR (llamar al proveedor de nuevo), la garantía de qué
    se sobreescribe en BigQuery sigue viviendo enteramente en el SQL del
    MERGE (`replace_error_rows`), no acá.

    `client` es un google.cloud.bigquery.Client (o un doble de test con la
    superficie mínima: `query(sql, job_config=...)` devolviendo un objeto
    con `.result()` iterable de filas indexables por nombre de columna,
    ej. `row["response_id"]`)."""
    from google.cloud import bigquery  # lazy: los tests usan un doble

    sql = f"SELECT response_id FROM `{project}.{dataset}.{table}` WHERE run_id = @run_id"
    query_parameters = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]
    if exclude_statuses:
        sql += " AND status NOT IN UNNEST(@excluded_statuses)"
        query_parameters.append(bigquery.ArrayQueryParameter(
            "excluded_statuses", "STRING", list(exclude_statuses)))
    job_config = bigquery.QueryJobConfig(query_parameters=query_parameters)
    rows = client.query(sql, job_config=job_config).result()
    return {row["response_id"] for row in rows}


# --- Chequeo de esquema contra la tabla real --------------------------------
#
# Si el código declara columnas (RAW_RESPONSES_SCHEMA) que la tabla física
# todavía no tiene, el insert falla recién en la primera escritura, es decir
# DESPUÉS de pagar la primera llamada al proveedor.
#
# Defensa: `ensure_schema()` se llama al ARRANCAR el job (audience_lens_job.py
# y job.py), ANTES de construir ningún provider ni gastar ninguna llamada.
# Por defecto (`auto_migrate=False`) NO toca la tabla — solo detecta el
# drift y aborta con el DDL exacto para copiar y pegar (mismo criterio que
# el resto del proyecto: una mutación de infraestructura real nunca es
# automática por defecto, ver BQ_REPLACE_ERROR_ROWS). Con
# `AUTO_MIGRATE_SCHEMA=on` (opt-in explícito, mismo patrón que esa env var)
# el propio `ensure_schema` corre el `ALTER TABLE ... ADD COLUMN IF NOT
# EXISTS` — SIEMPRE aditivo y NULLABLE (nunca borra, nunca cambia tipos):
# las columnas que faltan son exactamente las que YA están declaradas y
# revisadas en el código, solo faltaba aplicarlas a la tabla física.

def schema_diff(client, project: str, dataset: str,
                table: str = "raw_responses") -> list[str]:
    """Nombres de columnas de `RAW_RESPONSES_SCHEMA` que el CÓDIGO declara
    pero que NO existen todavía en la tabla real — consulta
    `INFORMATION_SCHEMA.COLUMNS`, una vez, de solo lectura."""
    from google.cloud import bigquery  # lazy: los tests usan un doble

    sql = (
        f"SELECT column_name FROM `{project}.{dataset}`.INFORMATION_SCHEMA.COLUMNS "
        "WHERE table_name = @table"
    )
    job_config = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("table", "STRING", table),
    ])
    rows = client.query(sql, job_config=job_config).result()
    existing = {row["column_name"] for row in rows}
    expected = [f["name"] for f in RAW_RESPONSES_SCHEMA]
    return [name for name in expected if name not in existing]


def _bq_add_column_type(field: dict) -> str:
    """Tipo BigQuery para un `ALTER TABLE ... ADD COLUMN` — soporta
    escalares NULLABLE/REPEATED. Los tipos RECORD (structs, ej. `sources`)
    no están soportados acá a propósito: agregar un STRUCT con ALTER TABLE
    exige la definición completa de sus subcampos y esta función solo
    existe para el caso real de C8 (columnas escalares nuevas) — un STRUCT
    nuevo se agrega a mano, con revisión explícita."""
    if field["type"] == "RECORD":
        raise ValueError(
            f"auto-DDL no soporta columnas RECORD (campo {field['name']!r}) "
            f"— agrégala a mano, con revisión explícita del STRUCT"
        )
    if field.get("mode") == "REPEATED":
        return f"ARRAY<{field['type']}>"
    return field["type"]


def alter_table_add_columns_sql(missing: list[str], project: str, dataset: str,
                                table: str = "raw_responses") -> str:
    """DDL exacto (aditivo, NULLABLE) para agregar las columnas que
    `schema_diff` marcó como faltantes."""
    by_name = {f["name"]: f for f in RAW_RESPONSES_SCHEMA}
    clauses = [
        f"  ADD COLUMN IF NOT EXISTS {name} {_bq_add_column_type(by_name[name])}"
        for name in missing
    ]
    return f"ALTER TABLE `{project}.{dataset}.{table}`\n" + ",\n".join(clauses) + ";"


class SchemaDriftError(SystemExit):
    """El código declara columnas que la tabla real todavía no tiene —
    nunca se descubre en silencio ni recién al primer insert (ya con
    llamadas pagadas). Hereda de SystemExit: un job que la deja escapar
    sin capturarla termina el proceso con el mensaje completo, antes de
    construir ningún provider."""


def ensure_schema(client, project: str, dataset: str, table: str = "raw_responses",
                  auto_migrate: bool = False) -> None:
    """Llamar SIEMPRE al arrancar un job que escribe en `raw_responses`,
    ANTES de construir providers o gastar ninguna llamada. Sin drift: no
    hace nada. Con drift y `auto_migrate=False` (default): lanza
    `SchemaDriftError` con el DDL exacto. Con `auto_migrate=True`
    (`AUTO_MIGRATE_SCHEMA=on`, opt-in explícito): corre ese DDL ella misma."""
    missing = schema_diff(client, project, dataset, table)
    if not missing:
        return
    ddl = alter_table_add_columns_sql(missing, project, dataset, table)
    if not auto_migrate:
        raise SchemaDriftError(
            f"Schema drift en `{project}.{dataset}.{table}`: el código declara "
            f"{len(missing)} columna(s) que la tabla real no tiene todavía: "
            f"{', '.join(missing)}. Corre este DDL antes de continuar (o "
            f"relanza con AUTO_MIGRATE_SCHEMA=on para aplicarlo automático "
            f"— siempre aditivo y NULLABLE):\n\n{ddl}\n"
        )
    client.query(ddl).result()
