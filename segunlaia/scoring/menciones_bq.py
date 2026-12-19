"""Persistencia de `segunlaia.menciones` (C10) — schema, MERGE y resumibilidad.

Separado de `menciones.py` a propósito: ahí vive el matcher puro, que los
tests corren sin tocar la red; acá vive todo lo que habla con BigQuery.

Todo el SQL es idempotente. La corrida `alpha-v1-20260919` **sigue
creciendo** (el brazo con búsqueda de Gemini gotea contra su cuota de 1.500
solicitudes/día), así que correr el matcher sobre una corrida a medio llenar
y volver a correrlo después es el caso normal, no la excepción.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from segunlaia.scoring.menciones import Mencion, asignar_orden

TABLA = "menciones"

#: Schema C10, en formato api_repr para `SchemaField.from_api_repr`.
MENCIONES_SCHEMA: list[dict] = [
    {"name": "mencion_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "response_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "matcher_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "brand_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "mencion", "type": "STRING", "mode": "REQUIRED"},
    {"name": "orden", "type": "INT64", "mode": "REQUIRED"},
    {"name": "pos_char", "type": "INT64", "mode": "REQUIRED"},
    {"name": "veces", "type": "INT64", "mode": "REQUIRED"},
    {"name": "metodo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "confianza", "type": "STRING", "mode": "NULLABLE"},
]

#: Columnas que solo escribe `alias-v6` (y un `exp:` con solapes): C10 regla 9.
#: Aparte de `MENCIONES_SCHEMA` a propósito: ese es el schema de la tabla viva
#: mientras el DDL de `dudosa_por` no esté aplicado, y es lo que escriben
#: `alias-v4` y `alias-v5` y lo que sincroniza `sincronizar_descripciones`.
COLUMNAS_V6: list[dict] = [
    {"name": "dudosa_por", "type": "STRING", "mode": "NULLABLE"},
    {"name": "dudosa_tipo", "type": "STRING", "mode": "NULLABLE"},
]

#: Cada columna de `COLUMNAS_V6` y el DDL versionado que la agrega. Lo lee
#: `exigir_columnas` para decir cuál aplicar.
DDL_DE_COLUMNA: dict[str, str] = {
    "dudosa_por": "scripts/ddl/2026-10-08_menciones_dudosa_por.sql",
    "dudosa_tipo": "scripts/ddl/2026-10-09_menciones_dudosa_tipo.sql",
}

#: Sin partición a propósito: ~90.000 filas. Particionar una tabla de este
#: tamaño agrega metadata y no ahorra escaneo.
DESCRIPCIONES: dict[str, str] = {
    "mencion_id":
        "Identidad de la fila: sha256(response_id|brand_id|mencion|"
        "matcher_version). Único en la tabla. matcher_version esta ADENTRO "
        "del hash, asi que cambiar un rotulo no es un UPDATE: es reescribir "
        "todos los ids. Por eso las versiones conviven en vez de pisarse.",
    "response_id":
        "FK a raw_responses.response_id. La respuesta donde apareció la "
        "mención.",
    "run_id":
        "PREDICADO OBLIGATORIO en cualquier agregación, junto con "
        "matcher_version. La tabla cubre 9 corridas (conteo al 2026-10-06; "
        "es un inventario que crece) y no "
        "todas admiten métricas: hay 3 corridas técnicas (ensayo-gemini-2, "
        "lente-smoke-20260912-1903, sonda-scraped-20260922) que son pruebas "
        "de infraestructura. Ver segunlaia/scoring/corridas.py.",
    "matcher_version":
        "PREDICADO OBLIGATORIO en cualquier agregación. Varias versiones del "
        "matcher conviven en la tabla A PROPÓSITO, para poder compararlas. "
        "Quien no filtre cuenta cada mención tantas veces como versiones "
        "haya. Formato COMPUESTO '<config>+<universo>', por ejemplo "
        "'alias-v4+u-0123456789ab': la primera mitad dice que CODIGO corrio "
        "(alias-v4 = R1 refinada, un tramo se rechaza solo si tiene letras y "
        "ninguna es mayuscula) y la segunda es la huella del inventario de "
        "alias que produjo la fila. Un rotulo SIN sufijo '+u-' es anterior a "
        "la huella y corresponde al universo pre-D33 (427 marcas, 592 "
        "alias): no es un bug ni se reetiqueto, porque matcher_version esta "
        "dentro de mencion_id. alias-v1, alias-v2 y alias-v3 se conservan "
        "para medir el delta. Un rotulo que empieza con 'exp:' es una "
        "corrida de ablacion con reglas apagadas y NO entra en ninguna "
        "metrica.",
    "brand_id":
        "Marca del universo Alpha. NULL cuando la entidad no está en el "
        "universo, lo que implica metodo='descubrimiento'. La inversa NO "
        "vale: un extractor puede devolver una entidad que sí está, y esa "
        "fila lleva su brand_id.",
    "mencion":
        "La forma exacta que hizo match, tal cual aparece en answer_text: "
        "caja original Y marcas de formato adentro. Desde alias-v3 puede "
        "traer el escape o el énfasis que partía el nombre (Coca\\-Cola, "
        "AFP **Uno), y por eso es MÁS LARGA que el nombre de la marca. NO "
        "usar este campo como nombre: para eso está brand_id. "
        "SUBSTR(answer_text, pos_char, LENGTH(mencion)) devuelve exactamente "
        "este valor — eso vale en todas las versiones.",
    "orden":
        "Rank 1-based por pos_char sobre TODAS las entidades detectadas en la "
        "respuesta. OJO: el indicador de Visibilidad NO usa este campo — "
        "re-rankea restringido a las marcas de la categoría. Usar `orden` "
        "para una métrica intra-categoría castiga a las marcas del fondo por "
        "menciones de marcas que no compiten.",
    "pos_char":
        "Offset 1-based del primer carácter de la primera ocurrencia, válido "
        "sobre answer_text. El orden sale de este offset, NO de que la IA "
        "haya numerado su lista.",
    "veces":
        "Ocurrencias no solapadas de esa entidad en esa respuesta. DATO "
        "DESCRIPTIVO: ninguna métrica vigente lo usa. Se persiste porque es "
        "gratis de calcular y caro de reconstruir.",
    "metodo":
        "'alias' = matcher determinista sobre el universo de 427 marcas. "
        "'descubrimiento' = extractor LLM sobre respuestas de nivel "
        "categoría. En descubrimiento el modelo devuelve NOMBRES y las "
        "posiciones se calculan acá, nunca se le creen al modelo.",
    "confianza":
        "Hereda riesgo_matching del YAML del universo: 'alto' | 'medio' | "
        "'bajo'. NULL en metodo='descubrimiento'. 'alto' marca nombres que "
        "son palabras corrientes del español (Líder, Red, Claro, Metro) y "
        "cuyas menciones hay que mirar con reserva fuera de su categoría.",
}


#: Con cualquier config que no sea `alias-v6` el job NO toca `COLUMNAS_V6`: ni
#: en el staging, ni en el MERGE, ni en las filas. Así un `poblar_menciones` de
#: `alias-v4` o `alias-v5` es el de siempre aunque el DDL de `dudosa_por` no se
#: haya aplicado.


class ColumnaAusente(RuntimeError):
    """La tabla de destino no tiene una columna que esta config necesita."""


#: Descripciones de `COLUMNAS_V6`, aparte de `DESCRIPCIONES` (que describe
#: solo las columnas de hoy: una guarda exige que cada una tenga su campo).
DESCRIPCIONES_V6: dict[str, str] = {
    "dudosa_por":
        "DOBLE NOMBRAMIENTO. brand_id de la marca de nombre MAS "
        "LARGO que contiene a esta en la misma respuesta ('Clinica Bupa' "
        "para la marca Bupa), cuando esta marca ADEMAS aparece suelta. NULL "
        "en toda otra fila: en alias-v4 y alias-v5 siempre, y en alias-v6 "
        "salvo ese caso. ES UNA DUDA, NO UNA RESOLUCION: la fila existe y "
        "cuenta hasta que el ciclo de revision decida si la aparicion suelta "
        "nombra a esta marca o a la larga. NO entra en mencion_id. Con "
        "varias contenedoras gana la de tramo mas largo, y a igual largo la "
        "de brand_id menor. "
        "ALIAS COMPARTIDO (alias-v6): cuando un alias nombra a "
        "varias marcas ('Penta', 'Consorcio') y la categoria de la respuesta "
        "no decide (ninguna de esas marcas es de esa categoria, o lo son "
        "varias), cada una de las filas queda dudosa con dudosa_por = la otra "
        "marca del alias (la de brand_id menor si son mas de dos).",
    "dudosa_tipo":
        "CLASE DE DUDA de dudosa_por. 'nombre_largo' = doble "
        "nombramiento: dudosa_por es la marca larga que contiene a "
        "esta en la respuesta. 'alias_compartido' = un alias que nombra a "
        "varias marcas ('Penta') y la categoria de la respuesta no decide"
        ": dudosa_por es la otra marca del alias. NULL si y solo si "
        "dudosa_por es NULL; tambien en toda fila escrita antes de esta "
        "columna (alias-v4, alias-v5 y las v6 previas), que hay que leer "
        "como 'tipo desconocido'. Si una fila cae en las dos, gana "
        "'nombre_largo'. FILA HERMANA de un 'alias_compartido': la fila de "
        "la misma respuesta (run_id, response_id, matcher_version) con "
        "brand_id = esta dudosa_por, dudosa_tipo = 'alias_compartido', el "
        "mismo pos_char y dudosa_por = esta brand_id; solo es inequivoca "
        "cuando exactamente dos marcas comparten el tramo. NO entra en "
        "mencion_id.",
}


def schema_api(con_dudosa: bool = False) -> list[dict]:
    """El schema con las descripciones incorporadas.

    Las descripciones viven acá y no solo en la documentación porque **la gente
    lee el schema**. Una advertencia que existe únicamente en la prosa no
    existe para quien hace un `DESCRIBE` o mira la consola — que es la mitad
    de los lectores.

    `con_dudosa=False` (por defecto) es el schema de hoy; `True` agrega
    `COLUMNAS_V6`.
    """
    campos = MENCIONES_SCHEMA + (COLUMNAS_V6 if con_dudosa else [])
    return [{**f, "description": {**DESCRIPCIONES, **DESCRIPCIONES_V6}[f["name"]]}
            for f in campos]


CLUSTERING = ["run_id", "brand_id"]


def create_table_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    """DDL de C10. `IF NOT EXISTS`: correrlo dos veces no rompe nada."""
    columnas = []
    for f in MENCIONES_SCHEMA:
        nulo = "NOT NULL" if f["mode"] == "REQUIRED" else ""
        columnas.append(f"  {f['name']} {f['type']} {nulo}".rstrip())
    cols = ",\n".join(columnas)
    cluster = ", ".join(CLUSTERING)
    return (
        f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n{cols}\n)\n"
        f"CLUSTER BY {cluster}"
    )


_MERGE_SQL = """
MERGE `{target}` T
USING `{staging}` S
ON T.mencion_id = S.mencion_id
WHEN NOT MATCHED THEN INSERT (
  mencion_id, response_id, run_id, matcher_version, brand_id,
  mencion, orden, pos_char, veces, metodo, confianza
) VALUES (
  S.mencion_id, S.response_id, S.run_id, S.matcher_version, S.brand_id,
  S.mencion, S.orden, S.pos_char, S.veces, S.metodo, S.confianza
)
"""

#: Idéntico a `_MERGE_SQL` más `dudosa_por` y `dudosa_tipo`. Solo lo usa `alias-v6`.
_MERGE_SQL_V6 = """
MERGE `{target}` T
USING `{staging}` S
ON T.mencion_id = S.mencion_id
WHEN NOT MATCHED THEN INSERT (
  mencion_id, response_id, run_id, matcher_version, brand_id,
  mencion, orden, pos_char, veces, metodo, confianza, dudosa_por, dudosa_tipo
) VALUES (
  S.mencion_id, S.response_id, S.run_id, S.matcher_version, S.brand_id,
  S.mencion, S.orden, S.pos_char, S.veces, S.metodo, S.confianza,
  S.dudosa_por, S.dudosa_tipo
)
"""


def merge_sql(target: str, staging: str, con_dudosa: bool = False) -> str:
    """Insert-if-absent por `mencion_id`.

    **Nunca `UPDATE` ni `TRUNCATE`.** Si el matcher cambia, cambia
    `matcher_version`, cambia el `mencion_id` y las dos versiones conviven —
    que es justo para lo que el operador puso `matcher_version` en el hash (C10).
    Sobreescribir en el lugar borraría la versión con la que se comparaba.

    Desde que el rótulo lleva la huella del universo, «si el matcher cambia»
    incluye **si cambia el YAML de alias**: un inventario nuevo da un rótulo
    nuevo, ids nuevos, y el MERGE inserta en vez de rebotar. Esa es también
    la razón por la que las filas viejas no se reetiquetaron — reetiquetar
    no es tocar una columna, es recalcular 139.417 identidades.
    """
    if con_dudosa:
        return _MERGE_SQL_V6.format(target=target, staging=staging)
    return _MERGE_SQL.format(target=target, staging=staging)


def fila(m: Mencion, orden: int, con_dudosa: bool = False) -> dict:
    """Una fila de C10 lista para cargar. `dudosa_por` y `dudosa_tipo` solo con `con_dudosa`."""
    f = {
        "mencion_id": m.mencion_id,
        "response_id": m.response_id,
        "run_id": m.run_id,
        "matcher_version": m.matcher_version,
        "brand_id": m.brand_id,
        "mencion": m.mencion,
        "orden": orden,
        "pos_char": m.pos_char,
        "veces": m.veces,
        "metodo": m.metodo,
        "confianza": m.confianza,
    }
    if con_dudosa:
        f["dudosa_por"] = m.dudosa_por
        f["dudosa_tipo"] = m.dudosa_tipo
    return f


def argumentos_de_ruido(config, fila) -> dict:
    """Argumentos opcionales de `MatcherAlias.menciones` a partir de una fila
    leída con `respuestas_sql(..., con_ruido=...)`. Vacío si la config no
    enmascara ruido (así el camino de `alias-v4` no cambia). `sources` se
    convierte a `list[dict]`: el cliente de BigQuery entrega cada STRUCT como
    dict, y un doble de test puede entregar filas.

    Con `ai_mode_fuentes` (`alias-v10`) agrega `raw_item`, que la fila trae
    solo en `google_ai_mode` (`respuestas_sql(..., con_crudo=True)`); en las
    demás plataformas llega NULL y el matcher no lo lee."""
    if not (config.enmascarar_ruido or config.ai_mode_fuentes):
        return {}
    out = {
        "plataforma": fila.platform,
        "sources": [dict(s) for s in (fila.sources or [])],
    }
    if config.ai_mode_fuentes:
        out["raw_item"] = fila.raw_item
    return out


def argumentos_de_categoria(matcher, fila) -> dict:
    """`categoria_id` de `MatcherAlias.menciones` a partir de una fila leída
    con `respuestas_sql(..., con_categoria=True)`. Vacío si la config
    no aplica el alias por categoría (el camino de `alias-v4`/`v5` no cambia).
    La categoría puede ser `None` (no determinable) y eso se pasa explícito:
    es distinto de no pasarla."""
    if not matcher.config.alias_por_categoria:
        return {}
    return {"categoria_id": matcher.categoria_de(
        fila.level, fila.category_id, fila.brand_id)}


def filas_de_respuesta(menciones: list[Mencion],
                       con_dudosa: bool = False) -> list[dict]:
    """Menciones de UNA respuesta → filas C10, con `orden` ya asignado."""
    return [fila(m, orden, con_dudosa) for m, orden in asignar_orden(menciones)]


def exigir_columnas(client, target: str) -> None:
    """Levanta `ColumnaAusente` si la tabla no tiene `COLUMNAS_V6`.

    Se llama ANTES de cargar nada: una config que escribe `dudosa_por` contra
    una tabla sin la columna falla fuerte y sin dejar staging ni filas.
    """
    existentes = {f.name for f in client.get_table(target).schema}
    faltan = [f["name"] for f in COLUMNAS_V6 if f["name"] not in existentes]
    if faltan:
        raise ColumnaAusente(
            f"`{target}` no tiene la columna {', '.join(faltan)}, que escribe "
            f"alias-v6. No se escribió nada. Aplicar antes "
            f"el DDL versionado {' y '.join(DDL_DE_COLUMNA[c] for c in faltan)}"
            f" (lo autoriza el equipo), o usar alias-v4/alias-v5, que no la escriben.")


def escribir(client, project: str, dataset: str, filas: list[dict],
             tabla: str = TABLA, con_dudosa: bool = False) -> int:
    """Carga a staging y mergea. Devuelve filas insertadas.

    `client` es un `google.cloud.bigquery.Client` o un doble de test con la
    misma superficie (`load_table_from_json`, `query`, `delete_table`).
    """
    from google.cloud import bigquery  # lazy: los tests usan un doble

    if not filas:
        return 0
    target = f"{project}.{dataset}.{tabla}"
    if con_dudosa:
        exigir_columnas(client, target)
    staging = f"{project}.{dataset}._staging_{tabla}_{uuid.uuid4().hex[:12]}"
    # `schema_api()` y no el schema pelado por consistencia, aunque acá da
    # igual: esta tabla es de staging, se borra al final, y el MERGE escribe
    # FILAS y no schema — las descripciones del destino no se tocan. El
    # mutante que cambia esta línea sobrevive por eso, y es equivalente.
    schema = [bigquery.SchemaField.from_api_repr(f) for f in schema_api(con_dudosa)]
    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    client.load_table_from_json(filas, staging, job_config=job_config).result()
    try:
        job = client.query(merge_sql(target, staging, con_dudosa))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)


# --------------------------------------------------------------------------
# Resumibilidad
# --------------------------------------------------------------------------

def respuestas_sql(project: str, dataset: str, run_id: str,
                   nivel: str | None, limite: int | None,
                   tabla: str = TABLA, *, con_ruido: bool = False,
                   con_categoria: bool = False, con_crudo: bool = False) -> str:
    """Respuestas que **todavía no tienen menciones** para esta versión.

    Anti-join contra `menciones`, no marca de agua. La primera versión de este
    job retomaba desde `MAX(response_id)` y **estaba mal**: `response_id` es
    un SHA-256, así que una fila nueva cae en una posición uniformemente
    aleatoria del orden. Medido sobre `alpha-v1-20260919`, que sigue
    creciendo mientras Gemini gotea: de las 354 respuestas pendientes,
    **las 354 estaban por debajo de la marca de agua** y ninguna por encima.
    El job las saltaba todas y reportaba "0 respuestas", que es exactamente
    como se ve un job terminado.

    Una marca de agua solo es correcta sobre una corrida cerrada. El
    anti-join es correcto siempre.

    **`@matcher_version` es el rótulo COMPUESTO**, el mismo que se escribe
    (`alias-v4+u-…`), y el job lo toma de `matcher.matcher_version` y nunca
    del flag pedido. Con el rótulo de config pelado el anti-join habría dado
    por hechas las respuestas de un inventario viejo: cambiar el YAML y
    relanzar habría saltado las 46.626 ya escritas, puesto las ~250 sin
    menciones con los alias nuevos bajo la misma etiqueta, y reportado
    "250 procesadas" como si estuviera bien.

    Costo del anti-join: reprocesa cada vez las respuestas que **no tienen
    ninguna mención** (250 de 36.945 en Alpha, 0,7 %), porque no dejan rastro
    en la tabla. Es un precio ridículo al lado de saltear filas en silencio.

    Solo `status='ok'`: las filas en error tienen `answer_text=''` (regla C1)
    y no producen menciones. Las 543 filas `status='induction'` del
    Experimento sí traen texto, y quedan fuera por decisión de scoring —
    correrlas requiere pedirlo a propósito.

    `con_ruido=True` (config `alias-v5`) agrega `r.platform` y `r.sources`
    (C1: `ARRAY<STRUCT<title, url, domain, position>>`), que la regla de ruido
    de Copilot necesita. Con `False` el SQL es **idéntico** al de `alias-v4`.

    `con_categoria=True` (config `alias-v6`) agrega `r.level`,
    `r.category_id` y `r.brand_id`: con ellos `MatcherAlias.categoria_de` decide
    la categoría de la respuesta (la suya, o la principal de la marca
    preguntada). Con `False` el SQL no cambia.

    `con_crudo=True` (config `alias-v10`, regla 11) agrega `raw_item` solo en
    las filas de `google_ai_mode` (NULL en las demás, para no traer el crudo
    de todas): las tarjetas de lugar se atribuyen con él. Implica
    `con_ruido` (la regla necesita `platform`).
    """
    where = ["r.run_id = @run_id", "r.status = 'ok'", "m.response_id IS NULL"]
    if nivel:
        where.append("r.level = @nivel")
    extra = ", r.platform, r.sources" if (con_ruido or con_crudo) else ""
    if con_crudo:
        extra += (", IF(r.platform = 'google_ai_mode', r.raw_item, NULL)"
                  " AS raw_item")
    if con_categoria:
        extra += ", r.level, r.category_id, r.brand_id"
    sql = (
        f"SELECT r.response_id, r.run_id, r.answer_text{extra}\n"
        f"FROM `{project}.{dataset}.raw_responses` r\n"
        f"LEFT JOIN (\n"
        f"  SELECT DISTINCT response_id\n"
        f"  FROM `{project}.{dataset}.{tabla}`\n"
        f"  WHERE run_id = @run_id AND matcher_version = @matcher_version\n"
        f") m USING (response_id)\n"
        f"WHERE {' AND '.join(where)}\n"
        f"ORDER BY r.response_id"
    )
    if limite:
        sql += f"\nLIMIT {int(limite)}"
    return sql


@dataclass
class Progreso:
    respuestas: int = 0
    menciones: int = 0
    insertadas: int = 0
