"""Persistencia de los veredictos de D3 (Recomendación espontánea).

`segunlaia.recomendacion_veredictos`: una fila por (ancla, juez). Append por
`MERGE` insert-si-falta sobre `veredicto_id`; nunca `UPDATE`. Es reanudable:
el despacho lee lo escrito (`anclas_escritas_sql`) y no vuelve a pedir lo que
ya está.

`segunlaia.recomendacion_decision`: la etiqueta que decide una persona cuando
los jueces no llegan a mayoría (cola «Recomendación» del back-office). Solo
agrega filas; gana la última por ancla. Hermana de `polaridad_decision`, con
la misma forma y otro dominio.

`segunlaia.recomendacion_consenso_vigente`: una fila por ancla con la
etiqueta efectiva (la de la persona si existe; si no, el consenso de los
jueces de producción). El consenso no se guarda: se deriva de las filas.

Tabla aparte de `polaridad_menciones` a propósito: las anclas son las mismas,
y la vista de polaridad agrupa por `ancla_id`, así que mezclar etiquetas de
D3 con polaridades en una tabla haría votar a una etiqueta de D3 en el
consenso de polaridad.
"""
from __future__ import annotations

import uuid

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_juez as RJ

TABLA = "recomendacion_veredictos"
VISTA = "recomendacion_consenso_vigente"
#: La vista de consenso de los jueces P6 (`rec-f7`), aparte de la vigente.
VISTA_P6 = "recomendacion_consenso_p6"
TABLA_REVISION = "polaridad_revision"
TABLA_DECISION = "recomendacion_decision"

SCHEMA: list[dict] = [
    {"name": "veredicto_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "ancla_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "response_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "brand_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "pos_char", "type": "INT64", "mode": "REQUIRED"},
    {"name": "mencion", "type": "STRING", "mode": "REQUIRED"},
    {"name": "matcher_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "reactivo_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "platform", "type": "STRING", "mode": "REQUIRED"},
    {"name": "categoria", "type": "STRING", "mode": "REQUIRED"},
    {"name": "etiqueta", "type": "STRING", "mode": "REQUIRED"},
    {"name": "juez_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo_efectivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "prompt_sha", "type": "STRING", "mode": "REQUIRED"},
    {"name": "batch_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "lote", "type": "STRING", "mode": "REQUIRED"},
    {"name": "creado_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
]

DESCRIPCIONES: dict[str, str] = {
    "veredicto_id": "sha256(ancla_id|juez_version): identidad de la fila. "
                    "Dos jueces o dos versiones del prompt conviven.",
    "ancla_id": "sha256(run_id|response_id|brand_id|pos_char), la misma "
                "ancla de polaridad_menciones y polaridad_revision. Sobrevive "
                "a un repoblado del matcher.",
    "run_id": "Corrida. Predicado obligatorio.",
    "response_id": "FK a raw_responses.response_id.",
    "brand_id": "Marca de la aparicion.",
    "pos_char": "Offset 1-based de la aparicion sobre answer_text.",
    "mencion": "Forma literal de la aparicion que vio el juez.",
    "matcher_version": "Generacion de menciones con la que se armo el "
                       "pedido. Informativa: la etiqueta cuelga del ancla.",
    "reactivo_id": "'1.2' o '1.4'. Decide el dominio de etiqueta.",
    "platform": "Superficie que genero la respuesta.",
    "categoria": "category_id de la respuesta (la de la pregunta).",
    "etiqueta": "Lo que dijo ESTE juez. En 1.2: 'recomendada' | 'neutra' | "
                "'desaconsejada'. En 1.4: 'considerar' | 'neutra' | 'evitar'. "
                "Nunca 'pendiente': eso lo pone el consenso.",
    "juez_version": "'rec-<modelo>@<razonamiento>-v1+p-<sha16 de los "
                    "prompts>'. Predicado de toda agregacion.",
    "modelo": "Model ID pedido.",
    "modelo_efectivo": "Model ID que el proveedor dice haber corrido.",
    "prompt_sha": "sha256 (16 hex) de los dos prompts de D3 y sus schemas.",
    "batch_id": "Id del lote del proveedor.",
    "lote": "Nombre logico del despacho (p. ej. 'd3-20261018').",
    "creado_en": "Momento de la escritura.",
}

CLUSTERING = ["run_id", "reactivo_id", "categoria", "brand_id"]

#: Columnas de la vista, en el orden del SELECT.
VISTA_COLUMNAS: tuple[str, ...] = (
    "ancla_id", "run_id", "response_id", "brand_id", "pos_char", "mencion",
    "reactivo_id", "platform", "categoria", "n_jueces", "jueces",
    "veredictos", "etiqueta", "etiqueta_juez", "decidida_por", "signo",
    "motivo_pendiente", "unanime", "mencion_eliminada",
)

VISTA_DESCRIPCIONES: dict[str, str] = {
    "ancla_id": DESCRIPCIONES["ancla_id"],
    "run_id": "Corrida. Predicado obligatorio.",
    "response_id": "FK a raw_responses.response_id.",
    "brand_id": "Marca de la aparicion.",
    "pos_char": "Offset 1-based de la aparicion sobre answer_text.",
    "mencion": "Forma literal de la aparicion.",
    "reactivo_id": "'1.2' o '1.4'. Predicado de toda tasa.",
    "platform": "Superficie que genero la respuesta.",
    "categoria": "category_id de la respuesta.",
    "n_jueces": "Jueces de produccion que votaron. Con 3, mayoria; con 2, "
                "unanimidad; con 1 o 0, 'pendiente'.",
    "jueces": "juez_version de los que votaron, ordenados.",
    "veredictos": "'juez_version=etiqueta' de cada juez. Para auditar, no "
                  "para agregar.",
    "etiqueta": "Etiqueta EFECTIVA: la decision vigente de una persona en "
                "recomendacion_decision si existe; si no, el consenso de los "
                "jueces (etiqueta_juez). Es la que usa la formula de D3.",
    "etiqueta_juez": "Consenso de los jueces: la etiqueta con mayoria, o "
                     "'pendiente' sin mayoria. No cambia cuando una persona "
                     "decide: el par (etiqueta_juez, etiqueta) con "
                     "decidida_por='humano' mide al juez.",
    "decidida_por": "'humano' si hay decision vigente en "
                    "recomendacion_decision; 'consenso' si no. Una retirada "
                    "devuelve el ancla a 'consenso'.",
    "signo": "Signo de la etiqueta efectiva: +1 (recomendada, considerar), 0 "
             "(neutra), -1 (desaconsejada, evitar); NULL con 'pendiente', "
             "que queda fuera del promedio de la marca.",
    "motivo_pendiente": "'sin_mayoria' (tres votos distintos), 'desacuerdo' "
                        "(dos votos distintos), 'un_solo_juez'. NULL con "
                        "consenso o con decision de una persona.",
    "unanime": "TRUE si todos los jueces coincidieron; FALSE con mayoria 2 "
               "contra 1 o sin mayoria. Habla de los jueces, no de la "
               "etiqueta efectiva.",
    "mencion_eliminada": "TRUE si la ultima decision vigente de "
                         "polaridad_revision sobre el ancla es 'confirmado' "
                         "(no es la marca). La formula de D3 lee el corpus "
                         "de las apariciones que cuentan y se detiene si una "
                         "del corpus figura aqui como eliminada.",
}


def schema_api() -> list[dict]:
    return [{**f, "description": DESCRIPCIONES[f["name"]]} for f in SCHEMA]


def _lit(texto: str) -> str:
    if '"""' in texto:
        raise ValueError("descripcion con comillas triples")
    return f'"""{texto}"""'


def create_table_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        + f" OPTIONS(description={_lit(DESCRIPCIONES[f['name']])})"
        for f in SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n"
            f"{cols}\n)\nCLUSTER BY {', '.join(CLUSTERING)}")


#: Lo que decide una persona: la etiqueta de un ancla de D3 sin mayoría.
#: Misma forma que `polaridad_bq.DECISION_SCHEMA`, con `etiqueta` en lugar de
#: `polaridad`. Sin `reactivo_id`: el dominio de la etiqueta se valida en la
#: vista contra el reactivo del ancla.
DECISION_SCHEMA: list[dict] = [
    {"name": "ancla_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "etiqueta", "type": "STRING", "mode": "REQUIRED"},
    {"name": "estado", "type": "STRING", "mode": "REQUIRED"},
    {"name": "revisor", "type": "STRING", "mode": "REQUIRED"},
    {"name": "motivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "decidido_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
]

#: `decidida`: la etiqueta de la fila manda. `retirada`: la persona se desdijo
#: y el ancla vuelve al consenso de los jueces. Columna aparte y no un valor
#: de `etiqueta`, igual que en `polaridad_decision`.
ESTADOS_DECISION: tuple[str, ...] = ("decidida", "retirada")

DECISION_CLUSTERING = ["run_id", "ancla_id"]

DECISION_DESCRIPCIONES: dict[str, str] = {
    "ancla_id": "sha256(run_id|response_id|brand_id|pos_char), la misma "
                "ancla de recomendacion_veredictos. Sobrevive a un repoblado "
                "del matcher.",
    "run_id": "Corrida. Predicado obligatorio.",
    "etiqueta": "Lo que decidio la persona, del dominio del reactivo del "
                "ancla. En 1.2: 'recomendada' | 'neutra' | 'desaconsejada'. "
                "En 1.4: 'considerar' | 'neutra' | 'evitar'. Nunca "
                "'pendiente': quien no se decide no escribe fila. La vista "
                "descarta una fila fuera del dominio. Obligatoria tambien en "
                "una retirada: dice que se retiro.",
    "estado": "'decidida' = la etiqueta de esta fila manda. 'retirada' = la "
              "persona se desdijo y el ancla vuelve al consenso de los "
              "jueces. Una retirada es una fila mas y gana por ser la mas "
              "reciente.",
    "revisor": "Correo de quien decidio, tomado de su sesion.",
    "motivo": "Texto libre de la persona; NULL si no escribio nada.",
    "decidido_en": "Momento de la decision. Desempate de ultima-gana por "
                   "ancla_id: el escritor no repite un timestamp del mismo "
                   "ancla.",
}


def create_decision_sql(project: str, dataset: str,
                        tabla: str = TABLA_DECISION) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        + f" OPTIONS(description={_lit(DECISION_DESCRIPCIONES[f['name']])})"
        for f in DECISION_SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n"
            f"{cols}\n)\nCLUSTER BY {', '.join(DECISION_CLUSTERING)}")


def decision_schema_api() -> list[dict]:
    return [{**f, "description": DECISION_DESCRIPCIONES[f["name"]]}
            for f in DECISION_SCHEMA]


def _dominio_sql(reactivo: str, etiqueta: str,
                 etiquetas: dict[str, tuple[str, ...]] | None = None) -> str:
    """`(reactivo = '1.2' AND etiqueta IN (…)) OR …`: el dominio por reactivo
    (`etiquetas`, por omisión `recomendacion_juez.ETIQUETAS`)."""
    etiquetas = etiquetas or RJ.ETIQUETAS
    return " OR ".join(
        f"({reactivo} = '{r}' AND {etiqueta} IN ("
        + ", ".join(f"'{e}'" for e in etiquetas[r]) + "))"
        for r in RJ.REACTIVOS)


def jueces_de_produccion() -> list:
    """El filtro de votos de la vista (`recomendacion_juez.lente`): los
    `juez_version` de los jueces de base, o los pares `(platform,
    juez_version)` si la regla de familia está prendida."""
    return RJ.lente()


def create_view_sql(project: str, dataset: str, *,
                    jueces: list | None = None,
                    tabla: str = TABLA, vista: str = VISTA,
                    revision: str = TABLA_REVISION,
                    decision: str = TABLA_DECISION,
                    decisiones_desde: str | None = None,
                    etiquetas: dict[str, tuple[str, ...]] | None = None,
                    signos: dict[str, int] | None = None) -> str:
    """Etiqueta efectiva por ancla: la de una persona si existe; si no, el
    consenso de los jueces de producción.

    La decisión humana (`decision`) gana y no pisa: `etiqueta_juez` sigue
    entera al lado. Última fila por ancla, con el filtro de dominio (contra el
    reactivo del ancla) y de `estado` ANTES del `ROW_NUMBER`; una `retirada`
    anula la etiqueta y el ancla vuelve al consenso.

    `jueces`: por omisión `jueces_de_produccion()`. Una lista de
    `juez_version` los admite en todas las superficies; una de pares
    `(platform, juez_version)` (regla de familia prendida), cada juez solo en
    su superficie, con la familia explícita. El filtro va antes de agregar.
    Una fila con una etiqueta fuera del dominio de su reactivo no vota.

    `decisiones_desde` (ISO 8601 con zona): solo cuentan las decisiones
    humanas desde ese instante. Obligatorio con una lente de
    `respuesta-completa`, que es la de producción: las anteriores juzgaron
    la primera aparición (`polaridad.exige_corte_de_decisiones`).

    `etiquetas` y `signos`: dominio por reactivo y signo de cada etiqueta
    (por omisión los de `recomendacion_juez`; los jueces P6 pasan
    `ETIQUETAS_P6` y `SIGNO_P6`, con `mixta`).
    """
    jueces = jueces if jueces is not None else jueces_de_produccion()
    signos = signos or RJ.SIGNO
    if P.exige_corte_de_decisiones(jueces) and decisiones_desde is None:
        raise ValueError(
            "una lente de respuesta-completa exige decisiones_desde: sin "
            "corte, las decisiones humanas de la primera aparicion pisarian "
            "el consenso nuevo")
    corte = ("" if decisiones_desde is None else
             f"\n    AND h.decidido_en >= {P.corte_sql(decisiones_desde)}")
    if not jueces:
        raise ValueError("la vista necesita al menos un juez")
    pares = [j for j in jueces if isinstance(j, tuple)]
    if pares and len(pares) != len(jueces):
        raise ValueError("jueces: o todos juez_version o todos pares")
    for j in (sum((list(x) for x in pares), []) if pares else jueces):
        if not j or "'" in j or "\\" in j or "|" in j:
            raise ValueError(f"juez_version inválida: {j!r}")
    if pares:
        fam_sup = ("CASE platform " + " ".join(
            f"WHEN '{k}' THEN '{v}'"
            for k, v in sorted(P.FAMILIA_SUPERFICIE.items())) + " END")
        modelos = {j.modelo: j.familia for j in P.JUECES_PILOTO}
        fam_juez = ("CASE modelo " + " ".join(
            f"WHEN '{m}' THEN '{f}'" for m, f in sorted(modelos.items()))
            + " END")
        filtro_jueces = (
            "\n    -- Regla de familia: cada juez solo en las superficies de otro\n"
            "    -- proveedor (recomendacion_juez.pares_elegibles).\n"
            "    CONCAT(platform, '|', juez_version) IN (\n      "
            + ",\n      ".join(f"'{a}|{b}'" for a, b in sorted(pares))
            + ")\n"
            f"    AND {fam_juez} != {fam_sup}")
    else:
        filtro_jueces = ("juez_version IN ("
                         + ", ".join(f"'{j}'" for j in sorted(jueces)) + ")")
    dominio = _dominio_sql("reactivo_id", "etiqueta", etiquetas)
    dominio_humano = _dominio_sql("c.reactivo_id", "h.etiqueta", etiquetas)
    estados = ", ".join(f"'{e}'" for e in ESTADOS_DECISION)
    signo = "CASE etiqueta " + " ".join(
        f"WHEN '{e}' THEN {s}" for e, s in sorted(signos.items())) + " END"
    columnas = ",\n  ".join(
        f"{c} OPTIONS(description={_lit(VISTA_DESCRIPCIONES[c])})"
        for c in VISTA_COLUMNAS)
    return f"""
CREATE OR REPLACE VIEW `{project}.{dataset}.{vista}` (
  {columnas}
) AS
WITH votos AS (
  SELECT *
  FROM `{project}.{dataset}.{tabla}`
  WHERE {filtro_jueces}
    AND ({dominio})
),
conteo AS (
  SELECT ancla_id, etiqueta, COUNT(*) AS votos,
         MAX(COUNT(*)) OVER (PARTITION BY ancla_id) AS maximo
  FROM votos GROUP BY ancla_id, etiqueta
),
tope AS (
  SELECT ancla_id, MAX(maximo) AS votos_ganadora,
         COUNTIF(votos = maximo) AS empatadas,
         MIN(IF(votos = maximo, etiqueta, NULL)) AS ganadora
  FROM conteo GROUP BY ancla_id
),
base AS (
  SELECT ancla_id,
         ANY_VALUE(run_id) AS run_id, ANY_VALUE(response_id) AS response_id,
         ANY_VALUE(brand_id) AS brand_id, ANY_VALUE(pos_char) AS pos_char,
         ANY_VALUE(mencion) AS mencion, ANY_VALUE(reactivo_id) AS reactivo_id,
         ANY_VALUE(platform) AS platform, ANY_VALUE(categoria) AS categoria,
         COUNT(*) AS n_jueces,
         STRING_AGG(juez_version, ' | ' ORDER BY juez_version) AS jueces,
         STRING_AGG(CONCAT(juez_version, '=', etiqueta), ' | '
                    ORDER BY juez_version) AS veredictos
  FROM votos GROUP BY ancla_id
),
consenso AS (
  SELECT b.*,
         IF(b.n_jueces >= 2 AND t.empatadas = 1, t.ganadora, 'pendiente')
           AS etiqueta,
         CASE WHEN b.n_jueces >= 2 AND t.empatadas = 1 THEN NULL
              WHEN b.n_jueces = 1 THEN 'un_solo_juez'
              WHEN b.n_jueces = 2 THEN 'desacuerdo'
              ELSE 'sin_mayoria' END AS motivo_pendiente,
         (b.n_jueces >= 2 AND t.empatadas = 1 AND t.votos_ganadora = b.n_jueces)
           AS unanime
  FROM base b JOIN tope t USING (ancla_id)
),
humana AS (
  -- La decision vigente de una persona. Dominio y estado ANTES del
  -- ROW_NUMBER: una fila mal escrita no le gana a una decision valida
  -- anterior. Una 'retirada' gana por ser la mas reciente y anula.
  SELECT h.ancla_id,
         IF(h.estado = 'retirada', NULL, h.etiqueta) AS etiqueta
  FROM `{project}.{dataset}.{decision}` h
  JOIN consenso c USING (ancla_id)
  WHERE h.estado IN ({estados})
    AND ({dominio_humano}){corte}
  QUALIFY ROW_NUMBER() OVER (PARTITION BY h.ancla_id
                             ORDER BY h.decidido_en DESC) = 1
),
efectiva AS (
  SELECT c.*, c.etiqueta AS etiqueta_juez,
         IFNULL(hu.etiqueta, c.etiqueta) AS etiqueta_efectiva,
         IF(hu.etiqueta IS NULL, 'consenso', 'humano') AS decidida_por
  FROM consenso c
  LEFT JOIN humana hu USING (ancla_id)
)
SELECT c.ancla_id, c.run_id, c.response_id, c.brand_id, c.pos_char,
       c.mencion, c.reactivo_id, c.platform, c.categoria, c.n_jueces,
       c.jueces, c.veredictos, c.etiqueta_efectiva AS etiqueta,
       c.etiqueta_juez, c.decidida_por,
       {signo.replace("etiqueta", "c.etiqueta_efectiva")} AS signo,
       IF(c.decidida_por = 'humano', NULL, c.motivo_pendiente)
         AS motivo_pendiente,
       c.unanime,
       (IFNULL(r.estado, '') = 'confirmado') AS mencion_eliminada
FROM efectiva c
LEFT JOIN (
  SELECT ancla_id, IF(estado = 'retirada', NULL, estado) AS estado
  FROM `{project}.{dataset}.{revision}`
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
) r USING (ancla_id)
"""


_CAMPOS = [f["name"] for f in SCHEMA]


def merge_sql(target: str, staging: str) -> str:
    """Insert-si-falta por `veredicto_id`. Nunca `UPDATE`."""
    return (f"MERGE `{target}` T USING `{staging}` S "
            f"ON T.veredicto_id = S.veredicto_id "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join(_CAMPOS)}) "
            f"VALUES ({', '.join('S.' + c for c in _CAMPOS)})")


def anclas_escritas_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    """Qué (ancla, juez) ya está pagado en la corrida (`@run`). Anti-join."""
    return (f"SELECT ancla_id, juez_version FROM `{project}.{dataset}.{tabla}` "
            f"WHERE run_id = @run")


def fila(caso: P.RespuestaCaso, m: P.MencionCaso, etiqueta: str,
         juez: P.JuezPol, modelo_efectivo: str | None, batch_id: str | None,
         lote: str, creado_en: str) -> dict:
    """Una fila de `recomendacion_veredictos`. Valida el dominio."""
    if etiqueta not in RJ.dominio(caso.reactivo_id):
        raise ValueError(f"etiqueta {etiqueta!r} fuera del dominio de "
                         f"{caso.reactivo_id}")
    a = P.ancla_id(caso.run_id, caso.response_id, m.brand_id, m.pos_char)
    jv = RJ.juez_version(juez)
    return {
        "veredicto_id": P.veredicto_id(a, jv), "ancla_id": a,
        "run_id": caso.run_id, "response_id": caso.response_id,
        "brand_id": m.brand_id, "pos_char": m.pos_char, "mencion": m.mencion,
        "matcher_version": caso.matcher_version,
        "reactivo_id": caso.reactivo_id, "platform": caso.platform,
        "categoria": caso.categoria, "etiqueta": etiqueta,
        "juez_version": jv, "modelo": juez.modelo,
        "modelo_efectivo": modelo_efectivo, "prompt_sha": RJ.PROMPT_SHA,
        "batch_id": batch_id, "lote": lote, "creado_en": creado_en,
    }


def fila_p6(caso: P.RespuestaCaso, m: P.MencionCaso, etiqueta: str,
            juez: P.JuezPol, modelo_efectivo: str | None,
            batch_id: str | None, lote: str, creado_en: str) -> dict:
    """`fila` de un juez P6: dominio con `mixta`, `juez_version_p6` y
    `polaridad.PROMPT_SHA_P6`."""
    if etiqueta not in RJ.dominio_p6(caso.reactivo_id):
        raise ValueError(f"etiqueta {etiqueta!r} fuera del dominio P6 de "
                         f"{caso.reactivo_id}")
    a = P.ancla_id(caso.run_id, caso.response_id, m.brand_id, m.pos_char)
    jv = RJ.juez_version_p6(juez)
    return {
        "veredicto_id": P.veredicto_id(a, jv), "ancla_id": a,
        "run_id": caso.run_id, "response_id": caso.response_id,
        "brand_id": m.brand_id, "pos_char": m.pos_char, "mencion": m.mencion,
        "matcher_version": caso.matcher_version,
        "reactivo_id": caso.reactivo_id, "platform": caso.platform,
        "categoria": caso.categoria, "etiqueta": etiqueta,
        "juez_version": jv, "modelo": juez.modelo,
        "modelo_efectivo": modelo_efectivo, "prompt_sha": P.PROMPT_SHA_P6,
        "batch_id": batch_id, "lote": lote, "creado_en": creado_en,
    }


def escribir(client, project: str, dataset: str, filas: list[dict],
             tabla: str = TABLA) -> int:
    """Carga a una tabla temporal y MERGE insert-si-falta. Devuelve filas
    insertadas."""
    from google.cloud import bigquery
    if not filas:
        return 0
    target = f"{project}.{dataset}.{tabla}"
    staging = f"{project}.{dataset}._stg_{tabla}_{uuid.uuid4().hex[:12]}"
    cfg = bigquery.LoadJobConfig(
        schema=[bigquery.SchemaField.from_api_repr(f) for f in schema_api()],
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE)
    client.load_table_from_json(filas, staging, job_config=cfg).result()
    try:
        job = client.query(merge_sql(target, staging))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)
