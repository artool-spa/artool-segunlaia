"""Persistencia de `segunlaia.juez_menciones` (C12) — schema, MERGE y
resumibilidad del juez de desambiguación.

Separado de `juez_desambiguacion.py` por la misma razón que `menciones_bq`
de `menciones`: allá vive la lógica pura que los tests corren sin red, acá
todo lo que habla con BigQuery.

**Por qué esto existe y no un JSON en el scratchpad.** Las etiquetas del
juez se pagan. `/private/tmp` se borra solo. Una etiqueta pagada que se
pierde se paga dos veces, y el job tiene que poder retomarse sin volver a
pagar lo ya hecho — de ahí el `MERGE ... WHEN NOT MATCHED` y el anti-join
de `casos_pendientes_sql`.
"""
from __future__ import annotations

import uuid

TABLA = "juez_menciones"

JUEZ_SCHEMA: list[dict] = [
    {"name": "veredicto_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "mencion_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "response_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "matcher_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "brand_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "categoria_respuesta", "type": "STRING", "mode": "NULLABLE"},
    {"name": "platform", "type": "STRING", "mode": "NULLABLE"},
    {"name": "mencion", "type": "STRING", "mode": "REQUIRED"},
    {"name": "pos_char", "type": "INT64", "mode": "REQUIRED"},
    {"name": "es_la_marca", "type": "BOOL", "mode": "REQUIRED"},
    {"name": "confianza", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "juez_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo_efectivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "prompt_sha", "type": "STRING", "mode": "REQUIRED"},
    {"name": "batch_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "etiqueta", "type": "STRING", "mode": "NULLABLE"},
    {"name": "creado_en", "type": "TIMESTAMP", "mode": "NULLABLE"},
]

DESCRIPCIONES: dict[str, str] = {
    "veredicto_id":
        "Identidad de la fila: sha256(mencion_id|juez_version). "
        "juez_version esta ADENTRO del hash, asi que dos versiones del juez "
        "conviven en vez de pisarse — misma convencion que C10.",
    "mencion_id":
        "FK a menciones.mencion_id. La mencion exacta que se juzgo, con su "
        "matcher_version adentro: un veredicto no se puede trasladar a otra "
        "version del matcher.",
    "response_id": "FK a raw_responses.response_id.",
    "run_id": "PREDICADO OBLIGATORIO en cualquier agregacion, junto con "
              "matcher_version y juez_version.",
    "matcher_version":
        "PREDICADO OBLIGATORIO. Denormalizado desde menciones para poder "
        "agregar sin el join.",
    "brand_id": "Marca del universo Alpha que el matcher asigno a la mencion.",
    "categoria_respuesta":
        "category_id de la respuesta (raw_responses). Denormalizado para el "
        "analisis. OJO: el juez NO lo ve — se le oculta a proposito para que "
        "no acierte por atajo en vez de por el texto.",
    "platform":
        "Superficie que genero la respuesta. Esta aca para el chequeo de "
        "sesgo por superficie: gpt-6-luna es de la misma familia que chatgpt "
        "y copilot, y la tasa de aceptacion hay que leerla abierta por este "
        "campo.",
    "mencion": "La forma literal juzgada, tal cual en answer_text.",
    "pos_char": "Offset 1-based de la aparicion juzgada sobre answer_text. "
                "Junto con `mencion` define el span exacto que vio el juez.",
    "es_la_marca":
        "Pregunta (a): la aparicion se refiere a la marca de brand_id. "
        "Leer SIEMPRE junto con `confianza`: un false con confianza 'baja' "
        "no es lo mismo que uno con 'alta'.",
    "confianza": "'baja' | 'media' | 'alta', declarada por el juez.",
    "modo":
        "Pregunta (b): 'afirmacion' = el texto habla DE la entidad; 'cita' = "
        "la invoca como fuente de un dato sobre otra cosa. Reemplaza al "
        "tramo «En las referencias» del scoring previsto, que NO existe en "
        "el corpus: 0 de 1.842 respuestas traen encabezado de Fuentes "
        "(medido el 2026-10-01 sobre el corpus de C12; el corpus crece, así "
        "que la cifra envejece).",
    "juez_version":
        "PREDICADO OBLIGATORIO. Formato compuesto '<juez>+p-<sha>': la "
        "segunda mitad es la huella del prompt exacto que produjo la fila.",
    "modelo": "Alias del modelo que se pidio.",
    "modelo_efectivo":
        "Modelo que el proveedor dice haber corrido. Puede diferir del alias "
        "pedido: un proveedor reapunta un alias sin avisar (hallazgo C1).",
    "prompt_sha": "sha256 del prompt de sistema, 16 hex.",
    "batch_id": "Id del batch del proveedor que produjo la fila. NULL si la "
                "fila vino de una llamada sincronica (humo).",
    "etiqueta": "Lote logico: 'smoke', 'piloto-<fecha>', etc.",
    "creado_en": "Momento de la escritura.",
}


def schema_api() -> list[dict]:
    """El schema con las descripciones incorporadas: la gente lee el schema,
    no solo la documentación."""
    return [{**f, "description": DESCRIPCIONES[f["name"]]}
            for f in JUEZ_SCHEMA]


CLUSTERING = ["run_id", "brand_id"]


def create_table_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    columnas = []
    for f in JUEZ_SCHEMA:
        nulo = "NOT NULL" if f["mode"] == "REQUIRED" else ""
        columnas.append(f"  {f['name']} {f['type']} {nulo}".rstrip())
    cols = ",\n".join(columnas)
    cluster = ", ".join(CLUSTERING)
    return (
        f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n{cols}\n)\n"
        f"CLUSTER BY {cluster}"
    )


_CAMPOS = [f["name"] for f in JUEZ_SCHEMA]

_MERGE_SQL = """
MERGE `{target}` T
USING `{staging}` S
ON T.veredicto_id = S.veredicto_id
WHEN NOT MATCHED THEN INSERT ({cols}) VALUES ({vals})
"""


def merge_sql(target: str, staging: str) -> str:
    """Insert-if-absent por `veredicto_id`.

    **Nunca `UPDATE` ni `TRUNCATE`.** Reprocesar es idempotente y no
    duplica; retomar un job cortado no vuelve a pagar lo ya escrito. Si el
    prompt cambia, cambia `juez_version` (lleva el sha del prompt adentro),
    cambian los ids, y las dos versiones conviven para compararse.
    """
    return _MERGE_SQL.format(
        target=target, staging=staging,
        cols=", ".join(_CAMPOS),
        vals=", ".join(f"S.{c}" for c in _CAMPOS))


def sellar(filas: list[dict], ahora=None) -> list[dict]:
    """Pone `creado_en` en las filas que no lo traigan.

    Va acá y no en `juez_desambiguacion.fila()` porque la fecha que importa
    es **la de la escritura**, no la de armar el dict: un batch se recoge
    horas después de despacharse, y un job que se corta y se retoma escribe
    sus filas en dos momentos distintos. Poner la fecha en el módulo puro
    además lo haría no determinista y los tests tendrían que congelar el
    reloj para nada.

    (La primera versión no sellaba nada y las 416 filas del piloto entraron
    con `creado_en` NULL. Se detectó consultando la tabla, no corriendo los
    tests: el schema la declara NULLABLE, así que no hubo error.)
    """
    import datetime
    sello = (ahora or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    return [f if f.get("creado_en") else {**f, "creado_en": sello}
            for f in filas]


def escribir(client, project: str, dataset: str, filas: list[dict],
             tabla: str = TABLA) -> int:
    """Carga a staging y mergea. Devuelve filas insertadas."""
    from google.cloud import bigquery  # lazy: los tests usan un doble

    if not filas:
        return 0
    filas = sellar(filas)
    target = f"{project}.{dataset}.{tabla}"
    staging = f"{project}.{dataset}._staging_{tabla}_{uuid.uuid4().hex[:12]}"
    schema = [bigquery.SchemaField.from_api_repr(f) for f in schema_api()]
    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    client.load_table_from_json(filas, staging, job_config=job_config).result()
    try:
        job = client.query(merge_sql(target, staging))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


# --------------------------------------------------------------------------
# Resumibilidad
# --------------------------------------------------------------------------

def casos_pendientes_sql(project: str, dataset: str, pares_valores: str,
                         tabla: str = TABLA) -> str:
    """Las menciones del set de evaluación que **todavía no tienen veredicto**
    de esta `juez_version`.

    Anti-join contra la tabla de veredictos, **no** marca de agua: igual que
    en `menciones_bq.respuestas_sql`, `mencion_id` es un SHA-256 y una fila
    nueva cae en una posición uniformemente aleatoria del orden, así que una
    marca de agua saltaría filas en silencio y reportaría "0 pendientes",
    que es exactamente como se ve un job terminado.

    El muestreo por par usa `ROW_NUMBER() OVER (PARTITION BY ... ORDER BY
    FARM_FINGERPRINT(mencion_id))`: determinista y estable, así que el
    conjunto de casos del piloto es el mismo en cada corrida y el anti-join
    tiene sentido. Un `RAND()` acá haría que retomar el job eligiera casos
    distintos y pagara de nuevo.
    """
    return f"""
WITH universo AS (
  SELECT m.mencion_id, m.response_id, m.run_id, m.matcher_version,
         m.brand_id, m.mencion, m.pos_char,
         r.category_id AS categoria_respuesta, r.platform, r.answer_text,
         ROW_NUMBER() OVER (
           PARTITION BY m.brand_id, r.category_id
           ORDER BY FARM_FINGERPRINT(m.mencion_id)
         ) AS rn
  FROM `{project}.{dataset}.menciones` m
  JOIN `{project}.{dataset}.raw_responses` r USING (response_id)
  WHERE m.matcher_version = @matcher_version
    AND m.run_id = @run_id
    AND r.level = 'category'
    AND r.status = 'ok'
    AND (m.brand_id, r.category_id) IN ({pares_valores})
)
SELECT u.* EXCEPT (rn)
FROM universo u
LEFT JOIN (
  SELECT mencion_id FROM `{project}.{dataset}.{tabla}`
  WHERE juez_version = @juez_version
) v USING (mencion_id)
WHERE u.rn <= @por_par AND v.mencion_id IS NULL
ORDER BY u.mencion_id
"""


def casos_del_set_sql(project: str, dataset: str, pares_valores: str,
                      tabla: str = TABLA) -> str:
    """El set de evaluación COMPLETO (sin el anti-join), para medir.

    Separado del de despacho a propósito: medir sobre "lo que falta" en vez
    de "lo que es el set" daría una exactitud sobre el resto, no sobre el
    set, y el número se vería igual de razonable.
    """
    return f"""
WITH universo AS (
  SELECT m.mencion_id, m.brand_id, r.category_id AS categoria_respuesta,
         r.platform, m.mencion,
         ROW_NUMBER() OVER (
           PARTITION BY m.brand_id, r.category_id
           ORDER BY FARM_FINGERPRINT(m.mencion_id)
         ) AS rn
  FROM `{project}.{dataset}.menciones` m
  JOIN `{project}.{dataset}.raw_responses` r USING (response_id)
  WHERE m.matcher_version = @matcher_version
    AND m.run_id = @run_id
    AND r.level = 'category'
    AND r.status = 'ok'
    AND (m.brand_id, r.category_id) IN ({pares_valores})
)
SELECT u.mencion_id, u.brand_id, u.categoria_respuesta, u.platform, u.mencion,
       v.es_la_marca, v.confianza, v.modo
FROM universo u
LEFT JOIN (
  SELECT mencion_id, es_la_marca, confianza, modo
  FROM `{project}.{dataset}.{tabla}`
  WHERE juez_version = @juez_version
) v USING (mencion_id)
WHERE u.rn <= @por_par
"""
