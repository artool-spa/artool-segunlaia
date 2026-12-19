-- NO EJECUTADO. Doble nombramiento: `menciones` gana la columna
-- `dudosa_por`. Lo aplica una persona autorizada, en la sesion que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_menciones_dudosa_por.py` desde
-- `segunlaia.scoring.menciones_bq`; `tests/scoring/test_doble_nombramiento.py`
-- falla si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_menciones_dudosa_por
--
-- ORDEN: aplicarlo ANTES de poblar con `alias-v6` (o un `exp:` con solapes).
-- `alias-v4` y `alias-v5` no escriben ni nombran la columna (su MERGE y su
-- staging son los de siempre), asi que NO lo necesitan. `alias-v6` comprueba
-- que la columna exista y, si falta, falla con un mensaje claro ANTES de
-- cargar nada.
--
-- Es una columna NULLABLE nueva: no reescribe ni toca ninguna fila (BigQuery
-- la agrega como metadato; las 742.815 existentes quedan en NULL, que es lo
-- correcto: solo `alias-v6` la puebla, y solo con una duda real).
ALTER TABLE `mi-proyecto.segunlaia.menciones`
  ADD COLUMN IF NOT EXISTS dudosa_por STRING
  OPTIONS (description = """DOBLE NOMBRAMIENTO. brand_id de la marca de nombre MAS LARGO que contiene a esta en la misma respuesta ('Clinica Bupa' para la marca Bupa), cuando esta marca ADEMAS aparece suelta. NULL en toda otra fila: en alias-v4 y alias-v5 siempre, y en alias-v6 salvo ese caso. ES UNA DUDA, NO UNA RESOLUCION: la fila existe y cuenta hasta que el ciclo de revision decida si la aparicion suelta nombra a esta marca o a la larga. NO entra en mencion_id. Con varias contenedoras gana la de tramo mas largo, y a igual largo la de brand_id menor. ALIAS COMPARTIDO (alias-v6): cuando un alias nombra a varias marcas ('Penta', 'Consorcio') y la categoria de la respuesta no decide (ninguna de esas marcas es de esa categoria, o lo son varias), cada una de las filas queda dudosa con dudosa_por = la otra marca del alias (la de brand_id menor si son mas de dos).""");
