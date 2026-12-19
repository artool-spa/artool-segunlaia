-- NO EJECUTADO. D3: tabla de veredictos, tabla de
-- decisiones humanas y vista de consenso. La vista cuenta los votos de los
-- tres jueces de base en todas las superficies, decide por mayoria (con dos
-- votos, unanimidad) y, sin mayoria, aplica la decision humana vigente.
-- `recomendacion_veredictos` ya existe y `CREATE TABLE IF NOT EXISTS` no la
-- toca; `recomendacion_decision` es nueva y va ANTES de la vista, que la lee.
-- No hacen falta votos nuevos: con la tabla de decisiones vacia, `etiqueta`
-- es la misma que da la vista de hoy; se agregan `etiqueta_juez` y
-- `decidida_por`. Lo aplica el operador con autorización:
--   PYTHONPATH=. python -m scripts.recomendacion_ddl --ejecutar
--
-- Generado por `scripts/recomendacion_ddl.py --escribir-sql` desde
-- `segunlaia.scoring.recomendacion_bq`. No escribe filas.
--
-- Verificacion despues:
--   SELECT column_name FROM `mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMNS`
--   WHERE table_name IN ('recomendacion_veredictos', 'recomendacion_decision', 'recomendacion_consenso_vigente')
--   ORDER BY table_name;
--   SELECT decidida_por, COUNT(*) FROM `mi-proyecto.segunlaia.recomendacion_consenso_vigente`
--   WHERE run_id = 'alpha-v1-20260919' GROUP BY 1;  -- todo 'consenso'

CREATE TABLE IF NOT EXISTS `mi-proyecto.segunlaia.recomendacion_veredictos` (
  veredicto_id STRING NOT NULL OPTIONS(description="""sha256(ancla_id|juez_version): identidad de la fila. Dos jueces o dos versiones del prompt conviven."""),
  ancla_id STRING NOT NULL OPTIONS(description="""sha256(run_id|response_id|brand_id|pos_char), la misma ancla de polaridad_menciones y polaridad_revision. Sobrevive a un repoblado del matcher."""),
  run_id STRING NOT NULL OPTIONS(description="""Corrida. Predicado obligatorio."""),
  response_id STRING NOT NULL OPTIONS(description="""FK a raw_responses.response_id."""),
  brand_id STRING NOT NULL OPTIONS(description="""Marca de la aparicion."""),
  pos_char INT64 NOT NULL OPTIONS(description="""Offset 1-based de la aparicion sobre answer_text."""),
  mencion STRING NOT NULL OPTIONS(description="""Forma literal de la aparicion que vio el juez."""),
  matcher_version STRING NOT NULL OPTIONS(description="""Generacion de menciones con la que se armo el pedido. Informativa: la etiqueta cuelga del ancla."""),
  reactivo_id STRING NOT NULL OPTIONS(description="""'1.2' o '1.4'. Decide el dominio de etiqueta."""),
  platform STRING NOT NULL OPTIONS(description="""Superficie que genero la respuesta."""),
  categoria STRING NOT NULL OPTIONS(description="""category_id de la respuesta (la de la pregunta)."""),
  etiqueta STRING NOT NULL OPTIONS(description="""Lo que dijo ESTE juez. En 1.2: 'recomendada' | 'neutra' | 'desaconsejada'. En 1.4: 'considerar' | 'neutra' | 'evitar'. Nunca 'pendiente': eso lo pone el consenso."""),
  juez_version STRING NOT NULL OPTIONS(description="""'rec-<modelo>@<razonamiento>-v1+p-<sha16 de los prompts>'. Predicado de toda agregacion."""),
  modelo STRING NOT NULL OPTIONS(description="""Model ID pedido."""),
  modelo_efectivo STRING OPTIONS(description="""Model ID que el proveedor dice haber corrido."""),
  prompt_sha STRING NOT NULL OPTIONS(description="""sha256 (16 hex) de los dos prompts de D3 y sus schemas."""),
  batch_id STRING OPTIONS(description="""Id del lote del proveedor."""),
  lote STRING NOT NULL OPTIONS(description="""Nombre logico del despacho (p. ej. 'd3-20261018')."""),
  creado_en TIMESTAMP NOT NULL OPTIONS(description="""Momento de la escritura.""")
)
CLUSTER BY run_id, reactivo_id, categoria, brand_id;

CREATE TABLE IF NOT EXISTS `mi-proyecto.segunlaia.recomendacion_decision` (
  ancla_id STRING NOT NULL OPTIONS(description="""sha256(run_id|response_id|brand_id|pos_char), la misma ancla de recomendacion_veredictos. Sobrevive a un repoblado del matcher."""),
  run_id STRING NOT NULL OPTIONS(description="""Corrida. Predicado obligatorio."""),
  etiqueta STRING NOT NULL OPTIONS(description="""Lo que decidio la persona, del dominio del reactivo del ancla. En 1.2: 'recomendada' | 'neutra' | 'desaconsejada'. En 1.4: 'considerar' | 'neutra' | 'evitar'. Nunca 'pendiente': quien no se decide no escribe fila. La vista descarta una fila fuera del dominio. Obligatoria tambien en una retirada: dice que se retiro."""),
  estado STRING NOT NULL OPTIONS(description="""'decidida' = la etiqueta de esta fila manda. 'retirada' = la persona se desdijo y el ancla vuelve al consenso de los jueces. Una retirada es una fila mas y gana por ser la mas reciente."""),
  revisor STRING NOT NULL OPTIONS(description="""Correo de quien decidio, tomado de su sesion."""),
  motivo STRING OPTIONS(description="""Texto libre de la persona; NULL si no escribio nada."""),
  decidido_en TIMESTAMP NOT NULL OPTIONS(description="""Momento de la decision. Desempate de ultima-gana por ancla_id: el escritor no repite un timestamp del mismo ancla.""")
)
CLUSTER BY run_id, ancla_id;

CREATE OR REPLACE VIEW `mi-proyecto.segunlaia.recomendacion_consenso_vigente` (
  ancla_id OPTIONS(description="""sha256(run_id|response_id|brand_id|pos_char), la misma ancla de polaridad_menciones y polaridad_revision. Sobrevive a un repoblado del matcher."""),
  run_id OPTIONS(description="""Corrida. Predicado obligatorio."""),
  response_id OPTIONS(description="""FK a raw_responses.response_id."""),
  brand_id OPTIONS(description="""Marca de la aparicion."""),
  pos_char OPTIONS(description="""Offset 1-based de la aparicion sobre answer_text."""),
  mencion OPTIONS(description="""Forma literal de la aparicion."""),
  reactivo_id OPTIONS(description="""'1.2' o '1.4'. Predicado de toda tasa."""),
  platform OPTIONS(description="""Superficie que genero la respuesta."""),
  categoria OPTIONS(description="""category_id de la respuesta."""),
  n_jueces OPTIONS(description="""Jueces de produccion que votaron. Con 3, mayoria; con 2, unanimidad; con 1 o 0, 'pendiente'."""),
  jueces OPTIONS(description="""juez_version de los que votaron, ordenados."""),
  veredictos OPTIONS(description="""'juez_version=etiqueta' de cada juez. Para auditar, no para agregar."""),
  etiqueta OPTIONS(description="""Etiqueta EFECTIVA: la decision vigente de una persona en recomendacion_decision si existe; si no, el consenso de los jueces (etiqueta_juez). Es la que usa la formula de D3."""),
  etiqueta_juez OPTIONS(description="""Consenso de los jueces: la etiqueta con mayoria, o 'pendiente' sin mayoria. No cambia cuando una persona decide: el par (etiqueta_juez, etiqueta) con decidida_por='humano' mide al juez."""),
  decidida_por OPTIONS(description="""'humano' si hay decision vigente en recomendacion_decision; 'consenso' si no. Una retirada devuelve el ancla a 'consenso'."""),
  signo OPTIONS(description="""Signo de la etiqueta efectiva: +1 (recomendada, considerar), 0 (neutra), -1 (desaconsejada, evitar); NULL con 'pendiente', que queda fuera del promedio de la marca."""),
  motivo_pendiente OPTIONS(description="""'sin_mayoria' (tres votos distintos), 'desacuerdo' (dos votos distintos), 'un_solo_juez'. NULL con consenso o con decision de una persona."""),
  unanime OPTIONS(description="""TRUE si todos los jueces coincidieron; FALSE con mayoria 2 contra 1 o sin mayoria. Habla de los jueces, no de la etiqueta efectiva."""),
  mencion_eliminada OPTIONS(description="""TRUE si la ultima decision vigente de polaridad_revision sobre el ancla es 'confirmado' (no es la marca). La formula de D3 lee el corpus de las apariciones que cuentan y se detiene si una del corpus figura aqui como eliminada.""")
) AS
WITH votos AS (
  SELECT *
  FROM `mi-proyecto.segunlaia.recomendacion_veredictos`
  WHERE juez_version IN ('rec-claude-opus-5-5@default-v1+p-6d5f5ef723032c08', 'rec-gemini-3.8-flash@low-v1+p-6d5f5ef723032c08', 'rec-gpt-6-luna@default-v1+p-6d5f5ef723032c08')
    AND ((reactivo_id = '1.2' AND etiqueta IN ('recomendada', 'neutra', 'desaconsejada')) OR (reactivo_id = '1.4' AND etiqueta IN ('considerar', 'neutra', 'evitar')))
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
  FROM `mi-proyecto.segunlaia.recomendacion_decision` h
  JOIN consenso c USING (ancla_id)
  WHERE h.estado IN ('decidida', 'retirada')
    AND ((c.reactivo_id = '1.2' AND h.etiqueta IN ('recomendada', 'neutra', 'desaconsejada')) OR (c.reactivo_id = '1.4' AND h.etiqueta IN ('considerar', 'neutra', 'evitar')))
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
       CASE c.etiqueta_efectiva WHEN 'considerar' THEN 1 WHEN 'desaconsejada' THEN -1 WHEN 'evitar' THEN -1 WHEN 'neutra' THEN 0 WHEN 'recomendada' THEN 1 END AS signo,
       IF(c.decidida_por = 'humano', NULL, c.motivo_pendiente)
         AS motivo_pendiente,
       c.unanime,
       (IFNULL(r.estado, '') = 'confirmado') AS mencion_eliminada
FROM efectiva c
LEFT JOIN (
  SELECT ancla_id, IF(estado = 'retirada', NULL, estado) AS estado
  FROM `mi-proyecto.segunlaia.polaridad_revision`
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
) r USING (ancla_id);
