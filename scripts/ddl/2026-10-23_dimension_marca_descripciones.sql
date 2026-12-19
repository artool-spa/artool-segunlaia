-- NO EJECUTADO. `dimension_marca`: descripciones de las columnas del
-- margen de ruido (puesto estricto: vis-f4; conf-f4 y siguientes; rec-f2 y
-- siguientes). Lo aplica el operador con autorización.
--
-- Generado por `scripts/ddl/generar_descripciones_puesto_estricto.py` desde
-- `segunlaia.scoring.indice_bq`. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_descripciones_puesto_estricto
--
-- Solo metadatos: no reescribe ni borra filas. Es UNA sentencia: BigQuery
-- limita las actualizaciones seguidas de una tabla. Se puede repetir.
--
-- Despues:
--   SELECT column_name, description
--   FROM `mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS`
--   WHERE table_name = 'dimension_marca'
--     AND column_name IN ('confianza_umbral', 'posicion_categoria', 'empatada_con', 'umbral_empate_categoria', 'sensibilidad_alta', 'factor_sensibilidad');

ALTER TABLE `mi-proyecto.segunlaia.dimension_marca`
ALTER COLUMN confianza_umbral
  SET OPTIONS (description = r'''PREDICADO OBLIGATORIO en cualquier agregación. Nivel de confianza ('68'|'90'|'95') con el que se midió el piso de ruido que separa empates. ESTÁ ADENTRO DEL dimension_id porque determina umbral_empate_categoria y, por ahí, posicion_categoria, empatada_con y percentil_en_categoria. Sin él, poblar al 90 % y después al 95 % daría filas con el MISMO id y ranking distinto: el MERGE las pisaría y nadie podría decir qué vara se usó. Dos niveles conviven en la tabla sin pisarse, igual que dos fórmulas. 'sin_margen' en las fórmulas de puesto estricto (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes): no hay piso de ruido.'''),
ALTER COLUMN posicion_categoria
  SET OPTIONS (description = r'''Posición 1-based dentro de la categoría, estilo deportivo (1,1,3…). El empate YA ESTÁ RESUELTO acá. NO SIRVE PARA COMPARAR DOS MEDICIONES: una marca puede cambiar de puesto moviéndose menos que el piso de ruido de su categoría, porque cruza la frontera de un grupo de empate en vez de moverse. Para seguir un cambio hay que comparar puntaje contra umbral_empate_categoria, que vive en la tabla de detalle de la dimensión. Con puesto estricto (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes) el puesto sigue el puntaje y solo comparten puesto los puntajes idénticos (1, 1, 3).'''),
ALTER COLUMN empatada_con
  SET OPTIONS (description = r'''brand_ids que comparten posicion_categoria con esta fila, en ESTA categoría. Simétrico. Viaja resuelto para que nadie tenga que reaplicar el umbral aguas abajo. Con puesto estricto (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes) son solo las marcas con el MISMO puntaje publicado: no hay empate por ruido.'''),
ALTER COLUMN umbral_empate_categoria
  SET OPTIONS (description = r'''Piso de ruido de ESTA categoría al nivel confianza_umbral, medido sobre la misma matcher_version y la MISMA fórmula que el puntaje, y con el mismo cálculo. Dos marcas separadas por menos que esto son indistinguibles. ES LA VARA PARA COMPARAR DOS MEDICIONES, y lo que hace interpretable a posicion_categoria. NO ES EL MISMO ENTRE DIMENSIONES: cada una lo mide sobre su propio corpus, y el de Confiabilidad (1.3) es más ancho que el de Visibilidad (1.1). NULL con puesto estricto (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes): no hay margen.'''),
ALTER COLUMN sensibilidad_alta
  SET OPTIONS (description = r'''sensibilidad_pesos > factor_sensibilidad × umbral_empate_categoria. ES UNA COMODIDAD PARA FILTRAR, no un dato nuevo: los tres términos viajan en esta misma fila, así que quien quiera otro corte lo recalcula sin repoblar. La señal continua es sensibilidad_pesos. NULL sin umbral (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes).'''),
ALTER COLUMN factor_sensibilidad
  SET OPTIONS (description = r'''Cuántas veces el umbral de su categoría tiene que moverse una marca entre los cuatro escenarios para marcarla como sensible. El criterio es RELATIVO A LA CATEGORÍA a propósito: 10 puntos pesan distinto donde el piso es 3,6 que donde es 9,5 — los extremos medidos del umbral al 90 % (3,56 a 9,54, MEDIDO 2026-10-06 sobre visibilidad_marca con matcher_version='alias-v2'). Viaja como columna y NO entra en dimension_id, a diferencia de confianza_umbral: cambiarlo no cambia ninguna medición, solo el corte de una bandera derivada que esta misma fila permite recomputar. NULL sin umbral (vis-f4; conf-f4 y siguientes; rec-f2 y siguientes).''');
