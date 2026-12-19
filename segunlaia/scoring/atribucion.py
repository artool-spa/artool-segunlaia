"""Apariciones atribuibles y decisiones humanas de atribución (C11 § 1 y § 2).

Una sola fuente responde «qué menciones hay y cuáles cuentan» para el índice,
el despacho de jueces y el back-office: `apariciones_sql`. Une las filas del
matcher (`menciones`, C10) con las menciones que una persona asignó a una
marca (`polaridad_revision`, una decisión vigente «es la marca» con `largo`),
y le pega a cada una su decisión vigente y la columna `cuenta`.

Frontera con el back-office (contrato, C11): `apariciones_sql`, `cuenta`,
`ESTADOS`, `estado` y `Decisiones`. El back-office no escribe SQL sobre
`menciones`: une a las apariciones la vista de polaridad y el texto.

Decisión vigente de un ancla = la última fila de `polaridad_revision` de la
corrida, sin filtrar antes por estado. `rechazado` es «es la marca»,
`confirmado` es «no es la marca»; una `retirada`, una `sospecha`, una fila de
otro alcance o ninguna fila son «sin decisión».
"""
from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass

#: Largo de la huella en hex, igual que `formula.LARGO_HUELLA`.
LARGO_HUELLA = 12

ORIGEN_MATCHER = "matcher"
ORIGEN_PERSONA = "persona"
ORIGENES: tuple[str, ...] = (ORIGEN_MATCHER, ORIGEN_PERSONA)

ES_LA_MARCA = "es_la_marca"
NO_ES_LA_MARCA = "no_es_la_marca"
DECISIONES: tuple[str, ...] = (ES_LA_MARCA, NO_ES_LA_MARCA)

#: Estado de `polaridad_revision` → decisión. Lo que no está aquí (retirada,
#: sospecha) es «sin decisión».
DECISION_SEGUN_ESTADO: dict[str, str] = {"rechazado": ES_LA_MARCA,
                                         "confirmado": NO_ES_LA_MARCA}

#: El único alcance que se lee como decisión sobre una aparición.
ALCANCE = "aparicion"

#: Estados de una aparición, en orden de precedencia (el primero que se
#: cumple). Ver `estado`.
ESTADOS: tuple[str, ...] = ("no_es_la_marca", "asignada", "es_la_marca",
                            "dudosa", "sospecha", "acordada", "sin_juicio")

#: Los que forman la cola «Por decidir» del back-office.
ESTADOS_POR_DECIDIR: tuple[str, ...] = ("dudosa", "sospecha")


class ErrorAtribucion(ValueError):
    """Un valor fuera de dominio o un conjunto de decisiones incoherente."""


class DecisionesCambiaron(RuntimeError):
    """El conjunto de decisiones cambió mientras se leía el corpus."""


def _dominio(valor, permitidos, nombre: str) -> None:
    if valor not in permitidos:
        raise ErrorAtribucion(f"{nombre} fuera de dominio: {valor!r}; "
                              f"permitidos {permitidos}")


def cuenta(origen: str, dudosa_por: str | None, decision: str | None) -> bool:
    """¿La aparición cuenta para su marca? Gemela de `CUENTA_SQL`.

    `no_es_la_marca` → no · `es_la_marca` → sí · sin decisión → solo si la
    encontró el matcher y no es dudosa.
    """
    _dominio(origen, ORIGENES, "origen")
    _dominio(decision, DECISIONES + (None,), "decision")
    if decision == NO_ES_LA_MARCA:
        return False
    if decision == ES_LA_MARCA:
        return True
    return origen == ORIGEN_MATCHER and dudosa_por is None


#: La misma regla que `cuenta`, en SQL, sobre las columnas `origen`,
#: `dudosa_por` y `decision` de la aparición. Un test compara las dos en toda
#: la tabla de verdad.
CUENTA_SQL = (f"CASE WHEN decision = '{NO_ES_LA_MARCA}' THEN FALSE "
              f"WHEN decision = '{ES_LA_MARCA}' THEN TRUE "
              f"ELSE (origen = '{ORIGEN_MATCHER}' AND dudosa_por IS NULL) END")


def estado(origen: str, dudosa_por: str | None, decision: str | None,
           sospecha: bool, juzgada: bool) -> str:
    """Estado de una aparición para el back-office (C11 § 1).

    `sospecha` y `juzgada` vienen de la vista de polaridad: la mayoría de los
    jueces dijo «no es la marca» (`sospecha_no_es_la_marca`) y el ancla está
    en la vista. Primera condición que se cumple, en el orden de `ESTADOS`.
    """
    _dominio(origen, ORIGENES, "origen")
    _dominio(decision, DECISIONES + (None,), "decision")
    if decision == NO_ES_LA_MARCA:
        return "no_es_la_marca"
    if origen == ORIGEN_PERSONA:
        return "asignada"
    if decision == ES_LA_MARCA:
        return "es_la_marca"
    if dudosa_por is not None:
        return "dudosa"
    if sospecha:
        return "sospecha"
    if juzgada:
        return "acordada"
    return "sin_juicio"


# --------------------------------------------------------------------------
# SQL
# --------------------------------------------------------------------------

def _ancla_sql(alias: str) -> str:
    """`polaridad.ancla_id` en SQL: sha256(run_id|response_id|brand_id|pos_char)."""
    return (f"TO_HEX(SHA256(CONCAT({alias}.run_id, '|', {alias}.response_id, "
            f"'|', {alias}.brand_id, '|', CAST({alias}.pos_char AS STRING))))")


def _decision_sql(alias: str) -> str:
    casos = " ".join(
        f"WHEN {alias}.alcance = '{ALCANCE}' AND {alias}.estado = '{e}' "
        f"THEN '{d}'" for e, d in sorted(DECISION_SEGUN_ESTADO.items()))
    return f"CASE {casos} ELSE NULL END"


def _vigente_sql(project: str, dataset: str, revision: str) -> str:
    """La última fila de cada ancla de la corrida, con su decisión."""
    return f"""SELECT u.*, {_decision_sql('u')} AS decision
    FROM (
      SELECT ancla_id, run_id, estado, alcance, revisor, motivo, decidido_en,
             response_id, brand_id, pos_char, largo, ancla_par
      FROM `{project}.{dataset}.{revision}`
      WHERE run_id = @run_id
      QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                                 ORDER BY decidido_en DESC) = 1
    ) u"""


def apariciones_sql(project: str, dataset: str, *,
                    menciones: str = "menciones",
                    revision: str = "polaridad_revision",
                    respuestas: str = "raw_responses") -> str:
    """Subconsulta entre paréntesis: una fila por aparición atribuible de la
    corrida `@run_id` y la versión `@matcher_version`, en respuestas de nivel
    categoría con `status = 'ok'`. Columnas en C11 § 1.

    Origen `persona`: una decisión vigente «es la marca» con `largo` no nulo,
    con coordenadas coherentes con su `ancla_id` y sin fila del matcher en
    esa ancla (si el matcher la tiene, la aparición es esa fila, decidida).
    """
    ancla_m = _ancla_sql("m")
    ancla_h = _ancla_sql("h")
    ancla_p = _ancla_sql("p")
    return f"""(
  WITH vigente AS (
    {_vigente_sql(project, dataset, revision)}
  ),
  del_matcher AS (
    SELECT m.*, {ancla_m} AS ancla_id,
           COUNTIF(m.dudosa_tipo = 'alias_compartido') OVER (
             PARTITION BY m.response_id, m.pos_char) AS n_en_el_tramo
    FROM `{project}.{dataset}.{menciones}` m
    WHERE m.run_id = @run_id AND m.matcher_version = @matcher_version
      AND m.brand_id IS NOT NULL
  ),
  unidas AS (
    SELECT m.ancla_id, m.run_id, m.response_id, m.brand_id, m.pos_char,
           LENGTH(m.mencion) AS largo, m.mencion, m.veces,
           '{ORIGEN_MATCHER}' AS origen, m.mencion_id,
           m.dudosa_por, m.dudosa_tipo,
           -- Fila hermana (C10): alias compartido, misma respuesta y
           -- aparicion, reciproca y unica en el tramo.
           IF(h.brand_id IS NULL, NULL, {ancla_h}) AS ancla_hermana_id
    FROM del_matcher m
    LEFT JOIN del_matcher h
      ON m.dudosa_tipo = 'alias_compartido' AND m.n_en_el_tramo = 2
     AND h.response_id = m.response_id AND h.pos_char = m.pos_char
     AND h.brand_id = m.dudosa_por AND h.dudosa_por = m.brand_id
     AND h.dudosa_tipo = 'alias_compartido'
    UNION ALL
    SELECT p.ancla_id, p.run_id, p.response_id, p.brand_id, p.pos_char,
           p.largo, CAST(NULL AS STRING) AS mencion, 1 AS veces,
           '{ORIGEN_PERSONA}' AS origen,
           CONCAT('{ORIGEN_PERSONA}:', p.ancla_id) AS mencion_id,
           CAST(NULL AS STRING) AS dudosa_por,
           CAST(NULL AS STRING) AS dudosa_tipo,
           CAST(NULL AS STRING) AS ancla_hermana_id
    FROM vigente p
    LEFT JOIN del_matcher ya ON ya.ancla_id = p.ancla_id
    WHERE p.decision = '{ES_LA_MARCA}'
      AND p.largo IS NOT NULL AND p.largo > 0
      AND p.ancla_id = {ancla_p}
      AND ya.ancla_id IS NULL
  ),
  con_decision AS (
    SELECT a.ancla_id, a.run_id, a.response_id,
           r.reactivo_id, r.category_id, r.platform,
           a.brand_id, a.pos_char, a.largo,
           IFNULL(a.mencion, SUBSTR(r.answer_text, a.pos_char, a.largo))
             AS mencion,
           a.veces, a.origen, a.mencion_id, a.dudosa_por, a.dudosa_tipo,
           a.ancla_hermana_id,
           v.decision,
           IF(v.decision IS NULL, NULL, v.revisor) AS decision_revisor,
           IF(v.decision IS NULL, NULL, v.decidido_en) AS decision_en,
           IF(v.decision IS NULL, NULL, v.motivo) AS decision_motivo,
           IF(v.decision IS NULL, NULL, v.ancla_par) AS ancla_par,
           IF(v.estado = 'retirada', v.revisor, NULL) AS retirada_por,
           IF(v.estado = 'retirada', v.decidido_en, NULL) AS retirada_en,
           IF(v.estado = 'retirada', v.motivo, NULL) AS retirada_motivo
    FROM unidas a
    JOIN `{project}.{dataset}.{respuestas}` r
      ON r.response_id = a.response_id AND r.run_id = @run_id
     AND r.level = 'category' AND r.status = 'ok'
    LEFT JOIN vigente v ON v.ancla_id = a.ancla_id
  )
  SELECT *, {CUENTA_SQL} AS cuenta
  FROM con_decision
)"""


def decisiones_sql(project: str, dataset: str,
                   revision: str = "polaridad_revision") -> str:
    """El conjunto vigente de decisiones de la corrida, ordenado por ancla.

    `largo` solo acompaña a «es la marca»: en una fila «no es la marca» no
    afirma nada y no entra a la huella.
    """
    return f"""
SELECT ancla_id, decision,
       IF(decision = '{ES_LA_MARCA}', largo, NULL) AS largo
FROM (
  {_vigente_sql(project, dataset, revision)}
)
WHERE decision IS NOT NULL
ORDER BY ancla_id
"""


# --------------------------------------------------------------------------
# El conjunto vigente, congelado
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Decisiones:
    """Las decisiones vigentes de una corrida, leídas una vez.

    `filas` = `((ancla_id, decision, largo), …)` ordenadas por `ancla_id`.
    El rótulo (`version`) sale de este mismo objeto, y quien calcula compara
    el conjunto leído antes y después del corpus
    (`visibilidad_alpha.cargar_corpus_con_decisiones`): el número y su rótulo
    describen el mismo conjunto.

    `version` viaja en `dimension_marca.supresiones_version`; `__len__` es lo
    que `indice_bq.Clave` mira para decidir si entra a `dimension_id`.
    """
    filas: tuple[tuple[str, str, int | None], ...]
    run_id: str
    leido_en: str

    def __post_init__(self) -> None:
        anclas = [a for a, _, _ in self.filas]
        if anclas != sorted(anclas):
            raise ErrorAtribucion(
                "las decisiones tienen que venir ordenadas por ancla: si no, "
                "el mismo conjunto da dos huellas")
        if len(set(anclas)) != len(anclas):
            raise ErrorAtribucion("ancla repetida en el conjunto de decisiones")
        for a, d, largo in self.filas:
            _dominio(d, DECISIONES, "decision")
            if largo is not None and (d != ES_LA_MARCA or largo < 1):
                raise ErrorAtribucion(
                    f"{a}: `largo` solo acompaña a «es la marca» y es ≥ 1; "
                    f"llegó {d!r} con largo {largo!r}")

    @property
    def huella(self) -> str:
        """sha256 del contenido (ancla, decisión, largo), no del tamaño."""
        crudo = "\n".join(f"{a}|{d}|{'' if l is None else l}"
                          for a, d, l in self.filas)
        return hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:LARGO_HUELLA]

    @property
    def version(self) -> str:
        return f"atr-{len(self.filas)}+{self.huella}"

    def decision(self, ancla_id: str) -> str | None:
        for a, d, _ in self.filas:
            if a == ancla_id:
                return d
        return None

    def __len__(self) -> int:
        return len(self.filas)


def _ahora() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def vacio(run_id: str) -> Decisiones:
    return Decisiones((), run_id, _ahora())


def cargar(client, project: str, dataset: str, run_id: str) -> Decisiones:
    """Lee el conjunto vigente de la corrida y lo congela."""
    from google.cloud import bigquery
    filas = client.query(
        decisiones_sql(project, dataset),
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run_id", "STRING", run_id)])
    ).result()
    return Decisiones(
        tuple((r["ancla_id"], r["decision"],
               None if r["largo"] is None else int(r["largo"]))
              for r in filas),
        run_id, _ahora())
