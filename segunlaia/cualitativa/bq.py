"""BigQuery del extractor cualitativo (C19): esquema, DDL, selección de lo que
falta extraer y escritura idempotente.

El esquema se declara UNA vez (`ESQUEMA_RESPUESTAS`, `ESQUEMA_ITEMS`) y de
ahí salen el DDL, la carga a staging y el chequeo contra la tabla real.
`client` es un `google.cloud.bigquery.Client` o un doble de test.
"""
from __future__ import annotations

import uuid

from segunlaia import entorno as _entorno
from segunlaia.cualitativa.filas import PAGADOS, Respuesta

# Del entorno (`BQ_PROJECT`/`GCP_PROJECT` y `BQ_DATASET`); sin ellos, el proyecto anterior.
PROJECT = _entorno.proyecto()
DATASET = _entorno.dataset()
T_RESPUESTAS = "extraccion_respuestas"
T_ITEMS = "extraccion_items"

_ID = [
    ("response_id", "STRING", "REQUIRED", "Respuesta de raw_responses (C1)"),
    ("run_id", "STRING", "REQUIRED", "Corrida; filtrar siempre"),
    ("extractor_version", "STRING", "REQUIRED",
     "Rótulo derivado del prompt, el esquema, las taxonomías, el modelo y los parámetros; filtrar siempre"),
    ("brand_id", "STRING", "REQUIRED", "De C1"),
    ("platform", "STRING", "REQUIRED", "De C1"),
    ("reactivo_id", "STRING", "REQUIRED", "De C1"),
    ("registro", "STRING", "REQUIRED", "De C1"),
    ("web_search", "BOOL", "REQUIRED", "De C1: si la respuesta se obtuvo con búsqueda web"),
]

ESQUEMA_RESPUESTAS = _ID + [
    ("estado", "STRING", "REQUIRED", "ok | invalida | rechazada | truncada | error (C19)"),
    ("modelo", "STRING", "NULLABLE", "Modelo que respondió"),
    ("lote_id", "STRING", "NULLABLE", "Id del batch de Anthropic, o sincrono:<id del mensaje>"),
    ("salida_cruda", "STRING", "NULLABLE", "JSON tal como lo devolvió el modelo"),
    ("detalle_error", "STRING", "NULLABLE", "Motivo de invalida o error; ítems descartados"),
    ("tokens_entrada", "INT64", "NULLABLE", "Entrada sin caché"),
    ("tokens_cache_escritura", "INT64", "NULLABLE", "Entrada escrita en caché"),
    ("tokens_cache_lectura", "INT64", "NULLABLE", "Entrada leída de caché"),
    ("tokens_salida", "INT64", "NULLABLE", "Salida"),
    ("costo_usd", "FLOAT64", "NULLABLE", "Tarifa de la vía usada (batch o síncrona) con los tokens de esta fila"),
    ("n_items", "INT64", "REQUIRED", "Filas escritas en extraccion_items"),
    ("n_items_descartados", "INT64", "REQUIRED", "Ítems que violaban una regla de su sección"),
    ("n_citas_no_encontradas", "INT64", "REQUIRED", "Ítems cuya cita no aparece en el texto"),
    ("con_fuente", "BOOL", "REQUIRED", "La respuesta tiene al menos una fila en la vista fuentes (C12)"),
    ("extraido_en", "TIMESTAMP", "REQUIRED", "Cuándo se escribió"),
]

ESQUEMA_ITEMS = [("item_id", "STRING", "REQUIRED",
                  "sha256(response_id|extractor_version|orden)")] + _ID + [
    ("con_fuente", "BOOL", "REQUIRED", "De la respuesta (C12)"),
    ("orden", "INT64", "REQUIRED", "Posición del ítem en la salida, desde 0"),
    ("seccion", "STRING", "REQUIRED", "descripcion | atributo | episodio | queja | ficha | conviene"),
    ("campo", "STRING", "NULLABLE", "descripcion, ficha y conviene: qué dato es"),
    ("tema", "STRING", "NULLABLE", "Clave de taxonomía"),
    ("tema_libre", "STRING", "NULLABLE", "Solo con tema = otro"),
    ("signo", "STRING", "NULLABLE", "+ fortaleza | - defecto o queja"),
    ("valor", "STRING", "REQUIRED", "Lo afirmado, en una frase corta; no es la cita"),
    ("clave", "STRING", "NULLABLE", "descripcion: rótulo corto para agrupar; conviene/veredicto: la postura"),
    ("organismo", "STRING", "NULLABLE", "episodio: quién sancionó o investigó"),
    ("anio", "INT64", "NULLABLE", "episodio: año del hecho, si la respuesta lo dice"),
    ("monto", "STRING", "NULLABLE", "episodio: monto tal como lo dice la respuesta"),
    ("sujeto", "STRING", "NULLABLE", "episodio y queja: marca | otra_entidad"),
    ("sujeto_nombre", "STRING", "NULLABLE", "A quién se lo atribuye la respuesta, si no es la marca"),
    ("cita", "STRING", "REQUIRED", "Subcadena literal de answer_text salvo verificacion = no_encontrada"),
    ("cita_modelo", "STRING", "NULLABLE", "Lo que devolvió el modelo, solo si difiere de cita"),
    ("pos_char", "INT64", "NULLABLE", "1-based: SUBSTR(answer_text, pos_char, largo) = cita"),
    ("largo", "INT64", "NULLABLE", "Largo de la cita en caracteres"),
    ("verificacion", "STRING", "REQUIRED", "exacta | normalizada | no_encontrada (invención)"),
    ("verificador_version", "STRING", "NULLABLE",
     "Reglas con que se verificó la cita (segunlaia/cualitativa/citas.py VERSION); NULL = cv1"),
]

#: Columnas agregadas a una tabla ya creada: el DDL de migración las agrega
#: con ALTER TABLE ... ADD COLUMN IF NOT EXISTS (nunca se recrea la tabla).
AGREGADAS = {T_ITEMS: ("verificador_version",)}

CLUSTER = {T_RESPUESTAS: ("brand_id", "reactivo_id"),
           T_ITEMS: ("brand_id", "seccion")}
CLAVE = {T_RESPUESTAS: ("response_id", "extractor_version"),
         T_ITEMS: ("item_id",)}
ESQUEMAS = {T_RESPUESTAS: ESQUEMA_RESPUESTAS, T_ITEMS: ESQUEMA_ITEMS}
DESCRIPCION = {
    T_RESPUESTAS: "Una fila por respuesta y versión del extractor cualitativo (C19)",
    T_ITEMS: "Un ítem de la zona cualitativa por fila, con su cita textual (C19)",
}


def _sql(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def ddl(tabla: str, project: str = PROJECT, dataset: str = DATASET) -> str:
    cols = ",\n".join(
        f"  {n} {t}{' NOT NULL' if m == 'REQUIRED' else ''}"
        f' OPTIONS(description="{_sql(d)}")'
        for n, t, m, d in ESQUEMAS[tabla])
    return (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n{cols}\n)\n"
            f"CLUSTER BY {', '.join(CLUSTER[tabla])}\n"
            f'OPTIONS(description="{_sql(DESCRIPCION[tabla])}");')


def ddl_migracion(tabla: str, project: str = PROJECT, dataset: str = DATASET) -> list[str]:
    """ALTER TABLE para las columnas agregadas después de crear la tabla."""
    out = []
    for n, t, m, d in ESQUEMAS[tabla]:
        if n in AGREGADAS.get(tabla, ()):
            if m == "REQUIRED":
                raise ValueError(f"una columna agregada no puede ser REQUIRED: {n}")
            out.append(f"ALTER TABLE `{project}.{dataset}.{tabla}` ADD COLUMN IF NOT EXISTS "
                       f'{n} {t} OPTIONS(description="{_sql(d)}");')
    return out


def columnas_reales(client, tabla: str, project: str = PROJECT,
                    dataset: str = DATASET) -> set[str]:
    return {f.name for f in client.get_table(f"{project}.{dataset}.{tabla}").schema}


def _campos_bq(tabla: str):
    from google.cloud import bigquery
    return [bigquery.SchemaField(n, "BOOLEAN" if t == "BOOL" else
                                 "INTEGER" if t == "INT64" else
                                 "FLOAT" if t == "FLOAT64" else t, mode=m)
            for n, t, m, _ in ESQUEMAS[tabla]]


def tabla_existe(client, tabla: str, project: str = PROJECT,
                 dataset: str = DATASET) -> bool:
    from google.api_core.exceptions import NotFound
    try:
        client.get_table(f"{project}.{dataset}.{tabla}")
        return True
    except NotFound:
        return False


def merge_sql(tabla: str, target: str, staging: str,
              reemplazar: tuple[str, ...] = ()) -> str:
    """Insert-if-absent por la clave de la tabla. En `extraccion_respuestas`
    además reemplaza una fila `error` (no pagada) y, solo si se pide
    explícitamente, una de los estados de `reemplazar` (un reintento pedido
    con `--reintentar`); nunca una `ok`."""
    if "ok" in reemplazar:
        raise ValueError("una fila ok no se reemplaza nunca")
    cols = [n for n, *_ in ESQUEMAS[tabla]]
    on = " AND ".join(f"T.{k} = S.{k}" for k in CLAVE[tabla])
    sql = (f"MERGE `{target}` T USING `{staging}` S ON {on}\n"
           f"WHEN NOT MATCHED THEN INSERT ({', '.join(cols)}) "
           f"VALUES ({', '.join('S.' + c for c in cols)})")
    if tabla == T_RESPUESTAS:
        estados = ", ".join(f"'{e}'" for e in sorted({"error", *reemplazar}))
        sets = ", ".join(f"{c} = S.{c}" for c in cols if c not in CLAVE[tabla])
        sql += (f"\nWHEN MATCHED AND T.estado IN ({estados}) "
                f"THEN UPDATE SET {sets}")
    return sql


def escribir(client, tabla: str, filas: list[dict], project: str = PROJECT,
             dataset: str = DATASET, reemplazar: tuple[str, ...] = ()) -> int:
    """MERGE de `filas` a `tabla` vía staging; devuelve filas afectadas."""
    if not filas:
        return 0
    from google.cloud import bigquery
    target = f"{project}.{dataset}.{tabla}"
    staging = f"{project}.{dataset}._staging_{tabla}_{uuid.uuid4().hex[:12]}"
    cfg = bigquery.LoadJobConfig(
        schema=_campos_bq(tabla),
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE)
    client.load_table_from_json(filas, staging, job_config=cfg).result()
    try:
        job = client.query(merge_sql(tabla, target, staging, reemplazar))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


#: Lo que una re-verificación de citas puede cambiar, por tabla.
REVERIFICABLES = {
    T_ITEMS: ("cita", "cita_modelo", "pos_char", "largo", "verificacion", "verificador_version"),
    T_RESPUESTAS: ("n_citas_no_encontradas",),
}


def actualizar_sql(tabla: str, target: str, staging: str) -> str:
    """UPDATE por clave de SOLO las columnas re-verificables; no inserta."""
    cols = REVERIFICABLES[tabla]
    on = " AND ".join(f"T.{k} = S.{k}" for k in CLAVE[tabla])
    sets = ", ".join(f"{c} = S.{c}" for c in cols)
    return f"MERGE `{target}` T USING `{staging}` S ON {on}\nWHEN MATCHED THEN UPDATE SET {sets}"


def actualizar(client, tabla: str, filas: list[dict], project: str = PROJECT,
               dataset: str = DATASET) -> int:
    """Escribe una re-verificación: carga a staging solo la clave y las
    columnas re-verificables y hace UPDATE (nunca inserta ni borra)."""
    if not filas:
        return 0
    from google.cloud import bigquery
    nombres = set(CLAVE[tabla]) | set(REVERIFICABLES[tabla])
    if tabla == T_ITEMS:
        nombres |= {"extractor_version"}
    esquema = [f for f in _campos_bq(tabla) if f.name in nombres]
    target = f"{project}.{dataset}.{tabla}"
    staging = f"{project}.{dataset}._staging_rev_{tabla}_{uuid.uuid4().hex[:12]}"
    cfg = bigquery.LoadJobConfig(schema=esquema,
                                 write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE)
    client.load_table_from_json([{k: f[k] for k in nombres} for f in filas], staging,
                                job_config=cfg).result()
    try:
        job = client.query(actualizar_sql(tabla, target, staging))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


def seleccion_sql(project: str = PROJECT, dataset: str = DATASET,
                  con_anti_join: bool = True) -> str:
    """Respuestas de nivel marca de la corrida, de las marcas y reactivos
    pedidos, que NO tienen fila pagada de esta versión del extractor."""
    anti = (f"""
  AND NOT EXISTS (
    SELECT 1 FROM `{project}.{dataset}.{T_RESPUESTAS}` e
    WHERE e.response_id = r.response_id AND e.run_id = r.run_id
      AND e.extractor_version = @version AND e.estado IN UNNEST(@pagados))"""
            if con_anti_join else "")
    return f"""
WITH citadas AS (
  SELECT DISTINCT response_id FROM `{project}.{dataset}.fuentes`
  WHERE run_id = @run_id AND level = 'brand')
SELECT r.response_id, r.run_id, r.brand_id, r.platform, r.reactivo_id,
       r.registro, r.web_search, r.prompt_text, r.answer_text,
       c.response_id IS NOT NULL AS con_fuente
FROM `{project}.{dataset}.raw_responses` r
LEFT JOIN citadas c USING (response_id)
WHERE r.run_id = @run_id AND r.level = 'brand' AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos) AND r.brand_id IN UNNEST(@marcas){anti}
ORDER BY r.brand_id, r.reactivo_id, r.registro, r.web_search, r.platform"""


def seleccionar(client, *, run_id: str, marcas: list[str], reactivos: list[str],
                version: str, con_anti_join: bool,
                pagados: frozenset[str] = PAGADOS,
                project: str = PROJECT, dataset: str = DATASET) -> list[Respuesta]:
    """`pagados`: estados que cuentan como ya extraídos (un `--reintentar`
    los quita de aquí). `con_anti_join = False` solo cuando la tabla aún no
    existe: entonces todo está pendiente."""
    from google.cloud import bigquery
    params = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
              bigquery.ArrayQueryParameter("marcas", "STRING", sorted(marcas)),
              bigquery.ArrayQueryParameter("reactivos", "STRING", sorted(reactivos))]
    if con_anti_join:
        params += [bigquery.ScalarQueryParameter("version", "STRING", version),
                   bigquery.ArrayQueryParameter("pagados", "STRING", sorted(pagados))]
    filas = client.query(seleccion_sql(project, dataset, con_anti_join),
                         job_config=bigquery.QueryJobConfig(
                             query_parameters=params)).result()
    return [Respuesta(**{k: f[k] for k in Respuesta.__dataclass_fields__})
            for f in filas]


def recogidas(client, *, run_id: str, version: str, response_ids: list[str],
              project: str = PROJECT, dataset: str = DATASET) -> set[str]:
    """`response_id` de `response_ids` que ya tienen fila (del estado que
    sea) en `extraccion_respuestas` para esta corrida y versión: su resultado
    ya fue recogido."""
    if not response_ids:
        return set()
    from google.cloud import bigquery
    params = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
              bigquery.ScalarQueryParameter("version", "STRING", version),
              bigquery.ArrayQueryParameter("ids", "STRING", sorted(response_ids))]
    sql = (f"SELECT DISTINCT response_id FROM `{project}.{dataset}.{T_RESPUESTAS}` "
           f"WHERE run_id = @run_id AND extractor_version = @version "
           f"AND response_id IN UNNEST(@ids)")
    filas = client.query(sql, job_config=bigquery.QueryJobConfig(
        query_parameters=params)).result()
    return {f["response_id"] for f in filas}


def leer_marca(client, *, run_id: str, version: str, brand_id: str,
               project: str = PROJECT, dataset: str = DATASET):
    """Filas de las dos tablas para una marca (lo que lee el panel)."""
    from google.cloud import bigquery
    params = [bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
              bigquery.ScalarQueryParameter("version", "STRING", version),
              bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)]
    cfg = bigquery.QueryJobConfig(query_parameters=params)
    out = []
    for tabla in (T_RESPUESTAS, T_ITEMS):
        sql = (f"SELECT * FROM `{project}.{dataset}.{tabla}` WHERE run_id = @run_id "
               f"AND extractor_version = @version AND brand_id = @brand_id")
        out.append([dict(f) for f in client.query(sql, job_config=cfg).result()])
    return out[0], out[1]
