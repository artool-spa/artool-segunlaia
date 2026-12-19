-- NO EJECUTADO. `polaridad_revision` gana cinco columnas NULLABLE: las
-- coordenadas legibles del ancla, el largo de una mencion asignada por una
-- persona y el ancla par de una accion de dos filas.
-- Lo aplica el operador con autorización.
--
-- Generado por `scripts/ddl/generar_revision_coordenadas.py` desde
-- `segunlaia.scoring.polaridad_bq`; `tests/scoring/test_atribucion.py` falla
-- si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_revision_coordenadas
--
-- `ADD COLUMN IF NOT EXISTS`: solo metadatos. No reescribe, no borra ni
-- actualiza filas; las existentes quedan con NULL en las cinco columnas.
-- Repetirlo no hace nada.
--
-- Conteo antes = despues (correr las dos veces y comparar):
--   SELECT COUNT(*) AS filas, COUNT(DISTINCT ancla_id) AS anclas
--   FROM `mi-proyecto.segunlaia.polaridad_revision`;
--
-- Despues, las cinco columnas con descripcion:
--   SELECT column_name, data_type, is_nullable
--   FROM `mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMNS`
--   WHERE table_name = 'polaridad_revision'
--     AND column_name IN ('response_id', 'brand_id', 'pos_char', 'largo', 'ancla_par');
--
-- Las vistas `polaridad_consenso*` no cambian: no nombran estas columnas.
ALTER TABLE `mi-proyecto.segunlaia.polaridad_revision`
  ADD COLUMN IF NOT EXISTS response_id STRING
    OPTIONS (description = """Coordenada legible del ancla: la respuesta (FK a raw_responses.response_id). Toda fila que escribe el back-office la lleva; NULL en filas anteriores a la columna, que valen igual como decision sobre una fila del matcher pero no pueden afirmar un tramo."""),
  ADD COLUMN IF NOT EXISTS brand_id STRING
    OPTIONS (description = """Coordenada legible del ancla: la marca sobre la que se decide. NULL en filas anteriores a la columna."""),
  ADD COLUMN IF NOT EXISTS pos_char INT64
    OPTIONS (description = """Coordenada legible del ancla: offset 1-based de la aparicion sobre answer_text. NULL en filas anteriores a la columna."""),
  ADD COLUMN IF NOT EXISTS largo INT64
    OPTIONS (description = """No nulo SOLO en una fila 'rechazado' que AFIRMA el tramo para brand_id ('Es otra marca'): la mencion existe aunque el matcher no tenga fila en esa ancla, con texto SUBSTR(answer_text, pos_char, largo). Es la unica forma de crear una mencion. Una retirada vigente la deshace. En cualquier otra fila va NULL y no se lee."""),
  ADD COLUMN IF NOT EXISTS ancla_par STRING
    OPTIONS (description = """La otra ancla que escribio la MISMA accion: la hermana en una eleccion entre dos marcas, o el otro lado de 'Es otra marca'. NULL en una decision de una sola fila y en filas anteriores a la columna. Deshacer lee el par de aqui.""");
