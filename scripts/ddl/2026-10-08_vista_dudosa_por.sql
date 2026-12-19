-- NO EJECUTADO. Doble nombramiento: la vista de consenso expone
-- `dudosa_por`/`dudosa_tipo` y una aparicion con duda entra como 'sospecha' (Atribucion) aunque
-- los jueces no la hayan sospechado; mientras nadie decida NO cuenta como
-- recomendacion para la marca corta. Lo aplica una persona autorizada, en la sesion
-- que lo ejecuta.
--
-- Generado por `scripts/ddl/generar_vista_dudosa_por.py` desde
-- `segunlaia.scoring.polaridad_bq`; `tests/scoring/test_doble_nombramiento.py`
-- falla si este archivo y el generador se desvian. Regenerar con:
--   PYTHONPATH=. python -m scripts.ddl.generar_vista_dudosa_por
--
-- ORDEN: 1) scripts/ddl/2026-10-08_menciones_dudosa_por.sql y
-- scripts/ddl/2026-10-09_menciones_dudosa_tipo.sql (las dos columnas);
-- 2) este archivo; 3) en el PR que lo registre, subir
-- `LA_VISTA_TRAE_DUDOSA_POR` en la cola de revisión. Antes
-- de 1) la vista no se puede crear; antes de 2) la bandera tiene que seguir
-- en False o la cola de Atribucion nombra una columna que no existe.
--
-- OJO: la definicion del repo ya incluye el Deshacer de Atribucion
-- Aplicar esto deja a las dos vistas leyendo
-- `estado = 'retirada'`; la bandera `LA_VISTA_HONRA_LA_RETIRADA_DE_ATRIBUCION`
-- sigue impidiendo escribir una retirada.
--
-- Cambia, respecto de la vista de hoy: (a) tres columnas al final,
-- `dudosa_por`, `dudosa_tipo` (nombre_largo | alias_compartido) y
-- `ancla_hermana_id` (la fila de la otra marca de un alias compartido);
-- (b) `estado_revision` suma `OR dudosa_por IS NOT NULL`; (c)
-- `cuenta_como_recomendacion` exige, con `dudosa_por`, que la persona haya
-- dicho 'rechazado' (si es la marca); (d) las descripciones de esas tres.
CREATE OR REPLACE VIEW `mi-proyecto.segunlaia.polaridad_consenso` (
  ancla_id OPTIONS(description="""sha256(run_id|response_id|brand_id|pos_char). LA CLAVE ESTABLE: sobrevive a un repoblado de alias. Es la que une esta vista con polaridad_revision y con cualquier decision humana. NO usar mencion_id para colgar nada: lleva matcher_version adentro y se regenera entero con cada version de alias."""),
  run_id OPTIONS(description="""PREDICADO OBLIGATORIO en toda agregacion."""),
  response_id OPTIONS(description="""FK a raw_responses.response_id."""),
  brand_id OPTIONS(description="""Marca del universo Alpha que el matcher asigno a la aparicion."""),
  pos_char OPTIONS(description="""Offset 1-based de la aparicion sobre answer_text."""),
  mencion OPTIONS(description="""Forma literal que el matcher encontro en el texto."""),
  reactivo_id OPTIONS(description="""OBLIGATORIO PARA UNA TASA POR REACTIVO, no para toda consulta: partir un CONTEO DE ENTIDADES (anclas, pares marca-forma) los cuenta una vez por reactivo y MUESTRA EL EFECTO MAS CHICO DE LO QUE ES: 157 pares de sospecha globales contra 295 sumados por reactivo; quien suprima mirando 79 apariciones toca 308. Para una RAZON, particiona; para un CONTEO DE ENTIDADES, cuenta distinct y no sumes. 1.1 ESTA JUZGADO AL 1,2 %: 96 de 7.816 menciones; los otros tres al 100 %. Un agregado sin filtro de reactivo mezcla tres poblaciones completas con una tajada del 1,2 %, y LA VISTA NO LO DELATA: solo viven las juzgadas, (96 + 5.041 + 4.480 + 6.500 = 16.117) cuadra exacto y ninguna columna trae el universo. Toda cifra va con su alcance: '16.117 anclas' sin decir si incluye 1.1 ya costo dos discrepancias: 16.117 contra 16.021, y 2.792 contra 2.755. RECONSTRUIRLO: menciones JOIN raw_responses por response_id —alla vive el reactivo_id— filtrando run_id y matcher_version. MEDIDO 2026-10-06 sobre run_id='alpha-v1-20260919'."""),
  platform OPTIONS(description="""Superficie que genero la respuesta."""),
  categoria OPTIONS(description="""category_id de la respuesta. OJO: es la categoria de la PREGUNTA, no la categoria propia de la marca. La diferencia importa para no_es_la_marca: solo las sospechas en la categoria PROPIA mueven un puntaje: 137 de 2.189 sospechas (MEDIDO 2026-10-06 sobre la vista con run_id='alpha-v1-20260919', 16.117 anclas). El '3 de 60' que decia antes era del piloto."""),
  regla_corte OPTIONS(description="""Lo que dijo la REGLA DETERMINISTA sobre esta aparicion: 'afirma_positivo' | 'afirma_negativo' | 'abstiene'. Es VERIFICACION INDEPENDIENTE del juez, NO la etiqueta y NO un oro: se abstiene a proposito donde no esta segura, y tiene errores conocidos (un encabezado como 'Lider en MENOS reclamos' lo lee como negativo). Sirve para estratificar y para contrastar, no para puntuar."""),
  n_jueces OPTIONS(description="""Cuantos jueces de base votaron esta aparicion. Con 3 el consenso es por MAYORIA; con 2 exige unanimidad porque no hay mayoria posible; con 1 o 0 sale 'pendiente'. Describe a LOS JUECES, aunque la etiqueta efectiva en `polaridad` venga de una persona: no es la evidencia detras de lo publicado."""),
  jueces OPTIONS(description="""La LENTE: lista ordenada de los juez_version que votaron. Un ancla acumula veredictos de varios experimentos, asi que esta columna dice con QUE conjunto se calculo la fila. La vista polaridad_consenso_vigente ya viene filtrada a los jueces de produccion: consumir esa, no esta, salvo para inspeccionar. Describe a LOS JUECES, aunque la etiqueta efectiva en `polaridad` venga de una persona: no es la evidencia detras de lo publicado."""),
  veredictos OPTIONS(description="""Que dijo cada juez, para auditar una fila sin volver a la tabla. No agregar sobre este campo. Describe a LOS JUECES, aunque la etiqueta efectiva en `polaridad` venga de una persona: no es la evidencia detras de lo publicado."""),
  familias OPTIONS(description="""'juez_version=familia' por cada juez, en el MISMO orden que `jueces` y `veredictos`. Existe para que un 2-2 no se muestre como un '2-2' plano: con familia_superficie al lado se lee 'los dos de la casa contra los dos de afuera', que es el unico desacuerdo que de verdad necesita una persona. Es la FAMILIA, no el modelo: dos modelos del mismo proveedor son la misma familia. No agregar sobre este campo."""),
  nem_si OPTIONS(description="""Cuantos de los n_jueces respondieron no_es_la_marca=true. Es un CONTEO DE VOTOS, no una decision: la decision es estado_revision. Describe a LOS JUECES, aunque la etiqueta efectiva en `polaridad` venga de una persona: no es la evidencia detras de lo publicado."""),
  familia_superficie OPTIONS(description="""Familia del modelo que PRODUJO la respuesta, derivada de platform (copilot es 'openai'; google_ai_mode es 'google'). Viaja en la vista para que el consumidor no tenga que importar ni —peor— copiar el mapa FAMILIA_SUPERFICIE: si manana entra una superficie nueva, cambia la vista y nadie se entera. Un juez cuya familia coincide con esta esta juzgando A SU PROPIA CASA. OJO: la regla de familia SE CAYO y esta columna NO filtra nada — se midio que cada sonda es MAS severa con su casa, no mas indulgente, que es lo contrario del sesgo que la regla prevenia. Sirve para LEER un desacuerdo, no para descartar un voto. NULL si la superficie no esta en el mapa, que es una superficie nueva sin clasificar."""),
  sospecha_no_es_la_marca OPTIONS(description="""La MAYORIA de los jueces dice que esta aparicion no nombra a la marca de brand_id sino otra cosa que comparte el nombre ('Banco Ripley' por Ripley, 'Santa Maria' por la UTFSM). ES UNA SOSPECHA, NO UNA RESOLUCION: no elimina nada por si sola. Ver estado_revision. HABLA DE LOS JUECES, NO DEL ESTADO DEL CASO: una sospecha que una persona ya RECHAZO —dijo que si es la marca— sigue en TRUE, porque es un hecho de los jueces y no cambia. Lo que cambia es estado_revision. Por eso `WHERE sospecha_no_es_la_marca` a secas devuelve PARA SIEMPRE las ya descartadas: para una COLA, el filtro es `sospecha_no_es_la_marca AND estado_revision = 'sospecha'`, que es lo que queda sin resolver."""),
  estado_revision OPTIONS(description="""'sospecha' = marcada por los jueces, esperando a una persona. 'confirmado' = la persona dice que NO es la marca. 'rechazado' = la persona dice que si lo es. NULL = nadie la marco. Sale de polaridad_revision, que es donde vive la decision humana. NUNCA dice 'retirada': si la ultima fila de polaridad_revision del ancla es una retirada (la persona se desdijo), aca vuelve 'sospecha' —o NULL si los jueces nunca la marcaron—, igual que si nadie la hubiera decidido. Una aparicion con dudosa_por entra como 'sospecha' aunque los jueces no la hayan sospechado."""),
  mencion_eliminada OPTIONS(description="""TRUE solo cuando una PERSONA confirmo que no es la marca. Lee polaridad_revision, NO los votos de los jueces. Una mencion eliminada no cuenta en NINGUNA formula —ni como positiva, ni como negativa, ni como PRESENCIA— porque no es una mencion. Filtrar por esta columna en cualquier calculo de presencia o de ranking. SOBRE LA COMBINACION ELIMINADA + POLARIDAD HUMANA: separar polaridad_decision de polaridad_revision hace que la contradiccion no se pueda construir DENTRO de una fila, pero entre las dos tablas SI: alguien puede confirmar que no es la marca y ademas etiquetarla. La vista lo resuelve sin inventar: la etiqueta se VE en polaridad —es trabajo de una persona y no se tira— y NO SUMA, porque cuenta_como_recomendacion exige que no este confirmada. Verificado contra la vista, no deducido."""),
  polaridad OPTIONS(description="""LA EFECTIVA, y es la que se publica: la decision HUMANA si existe, el consenso de los jueces si no. 'positivo' | 'neutral' | 'negativo' | 'mixto' | 'pendiente'. NUNCA NULL: 'pendiente' es un VALOR del dominio, no la ausencia de uno. Mientras diga 'pendiente' la aparicion NO cuenta en ninguna direccion: no es positiva ni negativa, es desconocida. Para saber CUAL de las dos es, mirar decidida_por; lo que dijeron los jueces sigue entero en polaridad_juez y esta columna NO lo pisa. Si la ultima fila de polaridad_decision esta RETIRADA, aca vuelve el consenso: una persona puede deshacer, no solo cambiar."""),
  polaridad_juez OPTIONS(description="""Lo que dijeron LOS JUECES, SIEMPRE — aunque una persona haya decidido otra cosa. Mismo dominio que polaridad, incluido 'pendiente'. **No es historia, es la medicion**: con el set de evaluacion bloqueado, el par (polaridad_juez, polaridad) sobre las filas con decidida_por='humano' es la UNICA medida de exactitud del juez que tenemos. Si la decision humana pisara sin dejar rastro, perderiamos exactamente el par que mide. Para una tasa de acierto: COUNTIF(polaridad = polaridad_juez) sobre decidida_por='humano' — sesgada hacia abajo a proposito, porque las revisadas son las dificiles."""),
  decidida_por OPTIONS(description="""'humano' = hay fila en polaridad_decision para este ancla y mandan ella. 'consenso' = la etiqueta sale de los votos. NUNCA NULL. Es la columna que separa las dos poblaciones, y van separadas en cualquier cifra publicada: mezclarlas hace que el trabajo de revisar MEJORE el numero del juez, que es medirse con la respuesta adelante. Mismo criterio que mencion_eliminada, que lee la tabla de revision y no los votos. VUELVE A 'consenso' si la ultima fila de polaridad_decision tiene estado='retirada': la persona se desdijo. Por eso 'consenso' NO significa 'nadie la miro' — para eso hay que preguntarle a polaridad_decision, que conserva las retiradas."""),
  motivo_pendiente OPTIONS(description="""Por que quedo pendiente LA EFECTIVA. NULL cuando hubo consenso Y cuando decidio una persona —una decision humana resuelve el caso, asi que deja de estar pendiente por definicion—. Para ver por que los jueces no llegaron en una fila ya resuelta, mirar polaridad_juez. Los motivos NO son intercambiables: 'sin_mayoria' (tres jueces, tres respuestas distintas) es un caso genuinamente ambiguo y necesita una persona; 'desacuerdo' (dos jueces que difieren) puede ser un juez ruidoso; 'un_solo_juez' es falta de cobertura, no ambiguedad; 'sin_veredicto' es que todavia no se juzgo. Dimensionan colas distintas. NULL cuando hubo consenso."""),
  unanime OPTIONS(description="""HABLA DE LOS JUECES, NO DE LA ETIQUETA PUBLICADA: con decidida_por='humano' describe a los votos que la persona corrigio, no a su decision. Filtrar por `unanime` para ser conservador deja AFUERA justamente las revisadas a mano, que son las mas confiables que hay: para eso, el filtro es `unanime OR decidida_por = 'humano'`. TRUE = los jueces coincidieron todos. FALSE = hubo MAYORIA pero no unanimidad (2 contra 1). Son 2.792 de las 16.061 anclas CON MAYORIA, 17,4 % (MEDIDO 2026-10-06 sobre la vista con run_id='alpha-v1-20260919', que trae 16.117 anclas; las 56 sin mayoria no entran en el denominador). Un consumidor que ignore esta columna publica una de cada seis etiquetas decidida por un voto de diferencia. Si una cifra publicada tiene que ser conservadora, el filtro es `unanime OR decidida_por = 'humano'` y NO `polaridad` — el mismo de arriba, repetido aca a proposito porque el final de la descripcion es donde se busca un filtro, y una descripcion que da dos distintos deja elegir el malo."""),
  cuenta_como_recomendacion OPTIONS(description="""LA UNICA forma correcta de preguntar si esta aparicion suma a Recomendacion espontanea. Viene calculada a proposito: escribirlo a mano como `polaridad != 'negativo'` haria sumar a 'pendiente' y a 'mixto', que es justo lo que no se sabe. Ya descuenta las menciones eliminadas por revision humana, y ya usa la polaridad EFECTIVA: una corregida a 'positivo' por una persona SI suma. Con dudosa_por, FALSE mientras nadie decida y hasta que la persona diga que si es la marca ('rechazado')."""),
  dudosa_por OPTIONS(description="""DOBLE NOMBRAMIENTO. brand_id de la marca de nombre mas largo que contiene a esta aparicion en la misma respuesta ('Clinica Bupa' para la marca Bupa), cuando esta marca ADEMAS aparece suelta; NULL en toda otra fila. Sale de menciones.dudosa_por (C10 regla 9). Es un hecho del MATCHER, no de los jueces: una aparicion con duda entra a estado_revision como 'sospecha' aunque ningun juez la haya sospechado, y MIENTRAS NADIE DECIDA NO CUENTA para esta marca (cuenta para la larga, que tiene su propia aparicion): cuenta_como_recomendacion es FALSE. Si la persona dice que si es la marca ('rechazado') pasa a contar; si dice que no ('confirmado') queda fuera, como estaba."""),
  dudosa_tipo OPTIONS(description="""CLASE DE DUDA de dudosa_por, de menciones.dudosa_tipo. 'nombre_largo' = doble nombramiento: dudosa_por es la marca larga (la pregunta es si esta aparicion suelta nombra a la corta o a la larga). 'alias_compartido' = un alias de varias marcas ('Penta') que la categoria de la respuesta no decide: dudosa_por es la otra marca (la pregunta es a cual de las dos se refiere). NULL con dudosa_por NULL; y NULL con dudosa_por no NULL solo en filas escritas antes de la columna: leer como tipo desconocido, no como ninguno de los dos."""),
  ancla_hermana_id OPTIONS(description="""Solo para dudosa_tipo = 'alias_compartido': ancla_id de la fila HERMANA, la de la otra marca del alias en la misma respuesta y la misma aparicion. Elegir una de las dos marcas = esta fila 'si es la marca' ('rechazado') y la hermana 'no es la marca' ('confirmado'), en un solo paso. NULL si no hay hermana inequivoca: no es alias compartido, hay tres o mas marcas en el mismo tramo, el pos_char difiere o la otra fila no es reciproca. Con NULL no ofrecer la decision en un paso. La hermana puede no estar en esta vista si los jueces aun no la juzgaron.""")
) AS
WITH votos AS (
  SELECT ancla_id, juez_version, polaridad,
         ANY_VALUE(run_id) OVER (PARTITION BY ancla_id) AS run_id
  FROM `mi-proyecto.segunlaia.polaridad_menciones`
  WHERE rol = 'base'

),
conteo AS (
  SELECT ancla_id, polaridad, COUNT(*) AS votos,
         ROW_NUMBER() OVER (PARTITION BY ancla_id
                            ORDER BY COUNT(*) DESC, polaridad) AS rn,
         COUNT(*) OVER (PARTITION BY ancla_id) AS polaridades_distintas
  FROM votos GROUP BY ancla_id, polaridad
),
tope AS (
  SELECT ancla_id, polaridad AS ganadora, votos AS votos_ganadora,
         polaridades_distintas
  FROM conteo WHERE rn = 1
),
empate AS (
  SELECT c.ancla_id, COUNT(*) AS empatadas
  FROM conteo c JOIN tope t USING (ancla_id)
  WHERE c.votos = t.votos_ganadora
  GROUP BY c.ancla_id
),
base AS (
  SELECT v.ancla_id,
         ANY_VALUE(m.run_id) run_id, ANY_VALUE(m.response_id) response_id,
         ANY_VALUE(m.brand_id) brand_id, ANY_VALUE(m.pos_char) pos_char,
         ANY_VALUE(m.mencion) mencion, ANY_VALUE(m.reactivo_id) reactivo_id,
         ANY_VALUE(m.platform) platform, ANY_VALUE(m.categoria) categoria,
         ANY_VALUE(m.regla_corte) regla_corte,
         COUNT(*) AS n_jueces,
         STRING_AGG(m.juez_version, ' | ' ORDER BY m.juez_version) AS jueces,
         STRING_AGG(CONCAT(m.juez_version, '=', m.polaridad), ' | '
                    ORDER BY m.juez_version) AS veredictos,
         STRING_AGG(CONCAT(m.juez_version, '=', m.familia_juez), ' | '
                    ORDER BY m.juez_version) AS familias,
         COUNTIF(m.no_es_la_marca) AS nem_si
  FROM votos v
  JOIN `mi-proyecto.segunlaia.polaridad_menciones` m
    ON m.ancla_id = v.ancla_id AND m.juez_version = v.juez_version
   AND m.rol = 'base'
  GROUP BY v.ancla_id
),
juez_pol AS (
  -- Lo que dijeron LOS JUECES, aparte, porque se expone tal cual y ademas
  -- es el piso de la efectiva. En CTE y no repetido dos veces en el SELECT:
  -- BigQuery no deja referenciar un alias del propio SELECT, y copiar la
  -- expresion es como se desincronizan dos verdades.
  SELECT b.ancla_id,
         CASE WHEN b.n_jueces >= 2 AND e.empatadas = 1 THEN t.ganadora
              ELSE 'pendiente' END AS polaridad_juez
  FROM base b
  JOIN tope t USING (ancla_id)
  JOIN empate e USING (ancla_id)
),
dudosas AS (
  -- Las anclas con duda de doble nombramiento. Se junta por las cuatro
  -- coordenadas del ancla y NO por `matcher_version`: la duda es un hecho de
  -- la aparicion, y las versiones sin supresion de solapes no la marcan.
  SELECT run_id, response_id, brand_id, pos_char,
         ANY_VALUE(dudosa_por) AS dudosa_por,
         ANY_VALUE(dudosa_tipo) AS dudosa_tipo,
         ANY_VALUE(ancla_hermana_id) AS ancla_hermana_id
  FROM (
    -- La hermana: otra marca de un alias compartido, misma
    -- respuesta, misma corrida de matcher y misma aparicion, reciproca y
    -- UNICA en el tramo (n = 2). Con tres o mas marcas no hay hermana.
    SELECT m.run_id, m.response_id, m.brand_id, m.pos_char,
           m.dudosa_por, m.dudosa_tipo,
           IF(h.brand_id IS NULL, NULL, TO_HEX(SHA256(CONCAT(
             h.run_id, '|', h.response_id, '|', h.brand_id, '|',
             CAST(h.pos_char AS STRING))))) AS ancla_hermana_id
    FROM (
      SELECT *, COUNTIF(dudosa_tipo = 'alias_compartido') OVER (
               PARTITION BY run_id, response_id, matcher_version, pos_char)
               AS n_en_el_tramo
      FROM `mi-proyecto.segunlaia.menciones`
      WHERE dudosa_por IS NOT NULL
    ) m
    LEFT JOIN `mi-proyecto.segunlaia.menciones` h
      ON m.dudosa_tipo = 'alias_compartido' AND m.n_en_el_tramo = 2
     AND h.run_id = m.run_id AND h.response_id = m.response_id
     AND h.matcher_version = m.matcher_version AND h.pos_char = m.pos_char
     AND h.brand_id = m.dudosa_por AND h.dudosa_por = m.brand_id
     AND h.dudosa_tipo = 'alias_compartido'
  )
  GROUP BY run_id, response_id, brand_id, pos_char
)
SELECT b.*,
  CASE b.platform
    WHEN 'chatgpt' THEN 'openai'
    WHEN 'claude' THEN 'anthropic'
    WHEN 'copilot' THEN 'openai'
    WHEN 'gemini' THEN 'google'
    WHEN 'google_ai_mode' THEN 'google'
    WHEN 'perplexity' THEN 'perplexity'
    ELSE NULL END AS familia_superficie,
  -- Sospecha de falso positivo: la mayoria de los jueces dijo que la
  -- aparicion no es la marca. Se ROUTEA, no se aplica.
  (b.nem_si * 2 > b.n_jueces) AS sospecha_no_es_la_marca,
  IFNULL(r.estado, IF(b.nem_si * 2 > b.n_jueces OR du.dudosa_por IS NOT NULL, 'sospecha', NULL))
    AS estado_revision,
  (IFNULL(r.estado, '') = 'confirmado') AS mencion_eliminada,
  -- **La humana gana y NO pisa.** `polaridad` es la efectiva; lo que dijeron
  -- los jueces sigue entero al lado. Con el set de evaluacion bloqueado, el
  -- par de las dos columnas sobre decidida_por='humano' es la unica medida
  -- de exactitud del juez que tenemos: si una pisara a la otra perderiamos
  -- exactamente el par que mide.
  IFNULL(d.polaridad, j.polaridad_juez) AS polaridad,
  j.polaridad_juez,
  IF(d.polaridad IS NULL, 'consenso', 'humano') AS decidida_por,
  -- Una decision humana RESUELVE el caso: deja de estar pendiente.
  CASE WHEN d.polaridad IS NOT NULL THEN NULL
       WHEN b.n_jueces >= 2 AND e.empatadas = 1 THEN NULL
       WHEN b.n_jueces = 0 THEN 'sin_veredicto'
       WHEN b.n_jueces = 1 THEN 'un_solo_juez'
       WHEN b.n_jueces = 2 THEN 'desacuerdo'
       ELSE 'sin_mayoria' END AS motivo_pendiente,
  -- `unanime` sigue hablando de LOS JUECES y no de la etiqueta publicada:
  -- con decidida_por='humano' describe a los votos que la persona corrigio.
  (b.n_jueces >= 2 AND e.empatadas = 1
   AND t.votos_ganadora = b.n_jueces) AS unanime,
  -- **Una mencion eliminada no cuenta como recomendacion aunque sea
  -- positiva**: no es una mencion. Y se mira la EFECTIVA, para que una
  -- corregida a mano cuente.
  (IFNULL(d.polaridad, j.polaridad_juez) = 'positivo'
   AND IFNULL(r.estado, '') != 'confirmado'
   AND (du.dudosa_por IS NULL OR IFNULL(r.estado, '') = 'rechazado'))
    AS cuenta_como_recomendacion,
  du.dudosa_por AS dudosa_por,
  du.dudosa_tipo AS dudosa_tipo,
  du.ancla_hermana_id AS ancla_hermana_id
FROM base b
JOIN tope t USING (ancla_id)
JOIN empate e USING (ancla_id)
JOIN juez_pol j USING (ancla_id)
LEFT JOIN dudosas du
  ON du.run_id = b.run_id AND du.response_id = b.response_id
 AND du.brand_id = b.brand_id AND du.pos_char = b.pos_char
LEFT JOIN (
  -- **El DESHACER de Atribucion entra por `estado`, igual que en la
  -- decision.** Una fila 'retirada' gana por ser la mas reciente (por eso NO
  -- se filtra antes del ROW_NUMBER: descartarla dejaria vigente la decision
  -- que se queria retirar) y se proyecta como NULL: de ahi en adelante el
  -- ancla es como si nadie la hubiera decidido. `estado_revision` vuelve a
  -- 'sospecha' por el IFNULL de arriba y `mencion_eliminada` a FALSE. La
  -- vista NUNCA publica 'retirada': eso es historia y se lee en la tabla.
  SELECT ancla_id, IF(estado = 'retirada', NULL, estado) AS estado
  FROM `mi-proyecto.segunlaia.polaridad_revision`
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
) r USING (ancla_id)
LEFT JOIN (
  -- **Ultima-gana por ancla_id**, igual que revision: corregir agrega fila.
  -- El filtro por dominio va ANTES del ROW_NUMBER a proposito: una fila con
  -- un valor mal escrito no debe ganarle a una decision anterior valida.
  -- Una fila descartada asi se ve como decidida_por='consenso' TENIENDO
  -- fila; para encontrarlas, anti-join de la tabla contra la vista.
  --
  -- **El DESHACER entra por `estado`, no por la polaridad.** Una fila
  -- 'retirada' ES del dominio —por eso no la descarta el filtro de arriba—
  -- y gana por ser la mas reciente; lo que hace es anular la etiqueta, y de
  -- ahi en adelante todo lo demas cae solo: `polaridad` vuelve al consenso
  -- por el IFNULL, `decidida_por` vuelve a 'consenso' y `motivo_pendiente`
  -- vuelve a describir a los jueces. No hay una segunda regla que mantener
  -- sincronizada. La polaridad de la fila retirada NO se publica —dice que
  -- se retiro, y eso se consulta en la tabla, no en la vista.
  SELECT ancla_id,
         IF(estado = 'retirada', NULL, polaridad) AS polaridad
  FROM `mi-proyecto.segunlaia.polaridad_decision`
  WHERE polaridad IN ('positivo', 'neutral', 'negativo', 'mixto') AND estado IN ('decidida', 'retirada')
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
) d USING (ancla_id);

-- La vista vigente (`polaridad_consenso_vigente`) es el MISMO SQL con el
-- filtro `juez_version IN (...)` de los jueces de produccion. Esa lista no
-- esta en el repo: se lee del `view_query` vivo y la recrea
-- `polaridad_bq.migrar_vista_dudosa(client, project, dataset, escribir=True)`
-- (seca por defecto; comprueba antes que exista la columna de `menciones`).
-- Aplicar las dos juntas: con una sola migrada las dos vistas leen distinto.
