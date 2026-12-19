-- NO EJECUTADO. Clase de duda: `menciones` gana la columna
-- `dudosa_tipo` ('nombre_largo' | 'alias_compartido'; NULL sin duda). Lo aplica
-- una persona autorizada, en la sesion que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_menciones_dudosa_tipo.py` desde
-- `segunlaia.scoring.menciones_bq`; `tests/scoring/test_dudosa_tipo.py` falla
-- si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_tipo
--
-- ORDEN: DESPUES de 2026-10-08_menciones_dudosa_por.sql (o junto con el, en la
-- misma sesion) y ANTES de poblar con `alias-v6`, que escribe las dos
-- columnas y falla antes de cargar nada si falta alguna. `alias-v4` y
-- `alias-v5` no nombran ninguna: NO lo necesitan. La vista
-- 2026-10-08_vista_dudosa_por.sql lee esta columna: aplicar la columna antes.
--
-- Columna NULLABLE nueva: no reescribe ni toca ninguna fila. Las existentes
-- quedan en NULL, que se lee como 'tipo desconocido' si dudosa_por no es NULL.
ALTER TABLE `mi-proyecto.segunlaia.menciones`
  ADD COLUMN IF NOT EXISTS dudosa_tipo STRING
  OPTIONS (description = """CLASE DE DUDA de dudosa_por. 'nombre_largo' = doble nombramiento: dudosa_por es la marca larga que contiene a esta en la respuesta. 'alias_compartido' = un alias que nombra a varias marcas ('Penta') y la categoria de la respuesta no decide: dudosa_por es la otra marca del alias. NULL si y solo si dudosa_por es NULL; tambien en toda fila escrita antes de esta columna (alias-v4, alias-v5 y las v6 previas), que hay que leer como 'tipo desconocido'. Si una fila cae en las dos, gana 'nombre_largo'. FILA HERMANA de un 'alias_compartido': la fila de la misma respuesta (run_id, response_id, matcher_version) con brand_id = esta dudosa_por, dudosa_tipo = 'alias_compartido', el mismo pos_char y dudosa_por = esta brand_id; solo es inequivoca cuando exactamente dos marcas comparten el tramo. NO entra en mencion_id.""");
