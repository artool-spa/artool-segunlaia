"""Persistencia de `segunlaia.polaridad_menciones` (D56).

Tabla **propia del piloto**. No toca `dimension_marca`, `detalle_presencia`
ni `visibilidad_marca`.

Separado de `polaridad.py` por la misma razón que `juez_bq` de
`juez_desambiguacion`: allá la lógica pura que los tests corren sin red, acá
todo lo que habla con BigQuery.

**Una fila por (ancla, juez), no por mención.** El desacuerdo entre jueces es
el entregable principal del piloto, y para medirlo hay que poder ver los dos
veredictos por separado. Una tabla con una fila por mención y una columna por
juez obligaría a migrar el esquema cada vez que entra o sale un juez — y entró
uno a mitad de este piloto.

**El consenso NO se guarda: se calcula.** Es una función de las filas de los
jueces (`polaridad.consenso`) y guardarlo además crearía dos verdades que se
pueden desincronizar. La vista `polaridad_consenso` lo deriva.
"""
from __future__ import annotations

import uuid

TABLA = "polaridad_menciones"
VISTA = "polaridad_consenso"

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
    {"name": "categoria", "type": "STRING", "mode": "NULLABLE"},
    {"name": "polaridad", "type": "STRING", "mode": "REQUIRED"},
    {"name": "no_es_la_marca", "type": "BOOL", "mode": "NULLABLE"},
    {"name": "rol", "type": "STRING", "mode": "REQUIRED"},
    {"name": "regla_corte", "type": "STRING", "mode": "REQUIRED"},
    {"name": "juez_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "modelo_efectivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "familia_juez", "type": "STRING", "mode": "REQUIRED"},
    {"name": "politica_version", "type": "STRING", "mode": "NULLABLE"},
    {"name": "prompt_sha", "type": "STRING", "mode": "REQUIRED"},
    {"name": "corte_sha", "type": "STRING", "mode": "REQUIRED"},
    {"name": "batch_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "etiqueta", "type": "STRING", "mode": "NULLABLE"},
    {"name": "creado_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
]

DESCRIPCIONES: dict[str, str] = {
    "veredicto_id": "Identidad de la fila: sha256(ancla_id|juez_version). El "
                    "juez esta ADENTRO del hash, asi que dos jueces conviven "
                    "en vez de pisarse — sin eso el desacuerdo seria inmedible.",
    "ancla_id": "sha256(run_id|response_id|brand_id|pos_char). ES LA CLAVE "
                "ESTABLE: sobrevive a un repoblado de alias. NO usar "
                "mencion_id para colgar etiquetas — lleva matcher_version "
                "adentro y se regenera entero con cada version de alias.",
    "run_id": "PREDICADO OBLIGATORIO en toda agregacion, junto con "
              "politica_version y juez_version.",
    "response_id": "FK a raw_responses.response_id.",
    "brand_id": "Marca del universo Alpha.",
    "pos_char": "Offset 1-based de la aparicion sobre answer_text. Junto con "
                "response_id y brand_id forma el ancla.",
    "mencion": "Forma literal con que se etiquetó. Si en un repoblado cambia "
               "para el MISMO ancla, la etiqueta se conserva y la fila se "
               "REPORTA para revision: no se descarta ni se acepta callando.",
    "matcher_version": "Version de alias vigente cuando se etiquetó. "
                       "Informativa: la etiqueta NO depende de ella.",
    "reactivo_id": "PREDICADO OBLIGATORIO. El desacuerdo se lee POR REACTIVO.",
    "platform": "Superficie que genero la respuesta. Determina que jueces son "
                "elegibles (regla de familia) y es obligatoria para leer el "
                "sesgo de familia.",
    "categoria": "category_id de la respuesta. El juez SI la ve.",
    "polaridad": "'positivo' | 'neutral' | 'negativo' | 'mixto'. NUNCA NULL. "
                 "'pendiente' NO aparece aca: es un estado del CONSENSO, no "
                 "de un juez. Ver la vista polaridad_consenso.",
    "no_es_la_marca":
        "Pregunta APARTE de la polaridad, no un quinto valor suyo: el juez "
        "dice que esta aparicion no nombra a la marca de brand_id sino otra "
        "cosa que comparte el nombre ('Banco Ripley' por Ripley, 'Grupo "
        "Copesa' por La Tercera). Las dos preguntas se responden siempre y "
        "son independientes: una mencion puede ser falso positivo Y estar "
        "rodeada de texto negativo. NULL solo en filas anteriores al "
        "2026-10-03, escritas con el prompt que no preguntaba esto. "
        "ES UNA SOSPECHA, NO UNA RESOLUCION: no se aplica sola — ver la tabla "
        "polaridad_revision. Un no_es_la_marca CONFIRMADO elimina la mencion "
        "de toda formula, incluida la PRESENCIA, que esta publicada.",
    "rol": "'base' = juez de fuera de familia, entra al consenso. 'sonda' = "
           "cuarto juez, de la MISMA familia que la superficie, NO entra al "
           "consenso: existe solo para medir el sesgo de casa. Agregar sin "
           "filtrar por rol mezcla la medicion con su control.",
    "regla_corte": "Lo que dijo la regla determinista para esta mencion: "
                   "afirma_positivo | afirma_negativo | abstiene. Es "
                   "VERIFICACION INDEPENDIENTE, no la etiqueta.",
    "juez_version": "PREDICADO OBLIGATORIO. 'pol-<modelo>@<pensamiento>-v1+p-"
                    "<sha del prompt>'.",
    "modelo": "Model ID pedido.",
    "modelo_efectivo": "Model ID que el proveedor dice haber corrido. Puede "
                       "diferir del alias pedido (hallazgo C1).",
    "familia_juez": "Familia del juez. Es lo que la regla de familia mira — "
                    "NO el modelo: dos modelos del mismo proveedor son la "
                    "misma familia.",
    "politica_version": "INFORMATIVA, NO IDENTIDAD: la politica bajo la que "
                        "se pidio este veredicto por primera vez. NO es "
                        "predicado de agregacion y NO entra en veredicto_id. "
                        "Un veredicto es funcion de (ancla, juez, prompt) y "
                        "juez_version ya lleva las tres cosas adentro: con "
                        "quien mas se reporte no cambia lo que el juez dijo. "
                        "El conjunto de jueces es una LENTE DE LECTURA — ver "
                        "la columna `jueces` de polaridad_consenso.",
    "prompt_sha": "sha256 del prompt de sistema, 16 hex.",
    "corte_sha": "Huella del lexico y los patrones de la regla determinista.",
    "batch_id": "Id del batch del proveedor. NULL si la fila vino de una "
                "llamada sincronica (humo).",
    "etiqueta": "Lote logico: 'humo', 'piloto-<fecha>', 'corpus-<fecha>'.",
    "creado_en": "Momento de la escritura. REQUIRED a proposito: las 416 "
                 "filas del piloto de D52 entraron con este campo NULL porque "
                 "era NULLABLE y nada se quejo.",
}

CLUSTERING = ["run_id", "reactivo_id", "platform", "brand_id"]


def schema_api() -> list[dict]:
    return [{**f, "description": DESCRIPCIONES[f["name"]]} for f in SCHEMA]


def create_table_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        for f in SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n"
            f"{cols}\n)\nCLUSTER BY {', '.join(CLUSTERING)}")


VISTA_VIGENTE = "polaridad_consenso_vigente"
#: La vista de consenso de los jueces P6 (`conf-f8`). Nombre propio de esa
#: generación: crearla no reemplaza la vigente que lee producción.
VISTA_P6 = "polaridad_consenso_p6"

#: Las columnas de la vista, **en el orden exacto en que el SELECT las
#: produce**. BigQuery exige que la lista del DDL coincida en orden y cantidad,
#: así que esta tupla es parte del contrato y no una lista decorativa: si
#: alguien agrega una columna al SELECT y no la agrega acá, el `CREATE VIEW`
#: falla — que es lo que se quiere, porque la alternativa es una columna nueva
#: sin descripción.
VISTA_COLUMNAS: tuple[str, ...] = (
    "ancla_id", "run_id", "response_id", "brand_id", "pos_char", "mencion",
    "reactivo_id", "platform", "categoria", "regla_corte", "n_jueces",
    "jueces", "veredictos", "familias", "nem_si", "familia_superficie",
    "sospecha_no_es_la_marca", "estado_revision", "mencion_eliminada",
    "polaridad", "polaridad_juez", "decidida_por", "motivo_pendiente",
    "unanime", "cuenta_como_recomendacion",
)

#: **Las advertencias viajan en la descripción de columna** (C9/C11): es el
#: único canal que no depende de que alguien lea un `.md` ni de que una rama se
#: fusione. Y acá pesa más que en la tabla, porque esta vista es el contrato
#: con el panel y su semántica es justo la que se malinterpreta sola.
#:
#: Van en el DDL y no puestas a mano después: `CREATE OR REPLACE VIEW` se
#: recrea seguido, y una vista recreada sin la lista pierde las descripciones
#: en silencio.
#: **Clase menor, y conviene NO igualarla a la de `unanime`.** Estas columnas
#: no cambian de significado cuando una persona decide: siguen describiendo
#: bien a los jueces. El riesgo es otro y es mas chico —se leen como «la
#: evidencia detras de la etiqueta publicada» cuando una persona pudo haberla
#: reemplazado—, asi que alcanza una linea. Ponerles la advertencia fuerte la
#: diluiria, y una advertencia diluida se gasta.
AVISO_JUECES = (
    " Describe a LOS JUECES, aunque la etiqueta efectiva en `polaridad` venga "
    "de una persona: no es la evidencia detras de lo publicado.")

VISTA_DESCRIPCIONES: dict[str, str] = {
    "ancla_id":
        "sha256(run_id|response_id|brand_id|pos_char). LA CLAVE ESTABLE: "
        "sobrevive a un repoblado de alias. Es la que une esta vista con "
        "polaridad_revision y con cualquier decision humana. NO usar "
        "mencion_id para colgar nada: lleva matcher_version adentro y se "
        "regenera entero con cada version de alias.",
    "run_id": "PREDICADO OBLIGATORIO en toda agregacion.",
    "response_id": "FK a raw_responses.response_id.",
    "brand_id": "Marca del universo Alpha que el matcher asigno a la aparicion.",
    "pos_char": "Offset 1-based de la aparicion sobre answer_text.",
    "mencion": "Forma literal que el matcher encontro en el texto.",
    "reactivo_id":
        "OBLIGATORIO PARA UNA TASA POR REACTIVO, no para toda consulta: "
        "partir un CONTEO DE ENTIDADES (anclas, pares marca-forma) los "
        "cuenta una vez por reactivo y MUESTRA EL EFECTO MAS CHICO DE LO "
        "QUE ES: 157 pares de sospecha globales contra 295 sumados por "
        "reactivo; quien suprima mirando 79 apariciones toca 308. Para una "
        "RAZON, particiona; para un CONTEO DE ENTIDADES, cuenta distinct y "
        "no sumes. "
        "1.1 ESTA JUZGADO AL 1,2 %: 96 de 7.816 menciones; los otros tres "
        "al 100 %. Un agregado sin filtro de reactivo mezcla tres "
        "poblaciones completas con una tajada del 1,2 %, y LA VISTA NO LO "
        "DELATA: solo viven las juzgadas, (96 + 5.041 + 4.480 + 6.500 = "
        "16.117) cuadra exacto y ninguna columna trae el universo. Toda "
        "cifra va con su alcance: '16.117 anclas' sin decir si incluye 1.1 "
        "ya costo dos discrepancias: 16.117 contra 16.021, y 2.792 contra "
        "2.755. RECONSTRUIRLO: menciones JOIN raw_responses por response_id "
        "—alla vive el reactivo_id— filtrando run_id y matcher_version. "
        "MEDIDO 2026-10-06 sobre run_id='alpha-v1-20260919'.",
    "platform": "Superficie que genero la respuesta.",
    "categoria": "category_id de la respuesta. OJO: es la categoria de la "
                 "PREGUNTA, no la categoria propia de la marca. La diferencia "
                 "importa para no_es_la_marca: solo las sospechas en la "
                 "categoria PROPIA mueven un puntaje: 137 de 2.189 sospechas "
                 "(MEDIDO 2026-10-06 sobre la vista con "
                 "run_id='alpha-v1-20260919', 16.117 anclas). El '3 de 60' "
                 "que decia antes era del piloto.",
    "regla_corte":
        "Lo que dijo la REGLA DETERMINISTA sobre esta aparicion: "
        "'afirma_positivo' | 'afirma_negativo' | 'abstiene'. Es VERIFICACION "
        "INDEPENDIENTE del juez, NO la etiqueta y NO un oro: se abstiene a "
        "proposito donde no esta segura, y tiene errores conocidos (un "
        "encabezado como 'Lider en MENOS reclamos' lo lee como negativo). "
        "Sirve para estratificar y para contrastar, no para puntuar.",
    "n_jueces": "Cuantos jueces de base votaron esta aparicion. Con 3 el "
                "consenso es por MAYORIA; con 2 exige unanimidad porque no "
                "hay mayoria posible; con 1 o 0 sale 'pendiente'."
                + AVISO_JUECES,
    "jueces": "La LENTE: lista ordenada de los juez_version que votaron. Un "
              "ancla acumula veredictos de varios experimentos, asi que esta "
              "columna dice con QUE conjunto se calculo la fila. La vista "
              "polaridad_consenso_vigente ya viene filtrada a los jueces de "
              "produccion: consumir esa, no esta, salvo para inspeccionar."
              + AVISO_JUECES,
    "veredictos": "Que dijo cada juez, para auditar una fila sin volver a la "
                  "tabla. No agregar sobre este campo."
                  + AVISO_JUECES,
    "familias":
        "'juez_version=familia' por cada juez, en el MISMO orden que `jueces` "
        "y `veredictos`. Existe para que un 2-2 no se muestre como un '2-2' "
        "plano: con familia_superficie al lado se lee 'los dos de la casa "
        "contra los dos de afuera', que es el unico desacuerdo que de verdad "
        "necesita una persona. Es la FAMILIA, no el modelo: dos modelos del "
        "mismo proveedor son la misma familia. No agregar sobre este campo.",
    "nem_si": "Cuantos de los n_jueces respondieron no_es_la_marca=true. Es "
              "un CONTEO DE VOTOS, no una decision: la decision es "
              "estado_revision."
              + AVISO_JUECES,
    "sospecha_no_es_la_marca":
        "La MAYORIA de los jueces dice que esta aparicion no nombra a la "
        "marca de brand_id sino otra cosa que comparte el nombre ('Banco "
        "Ripley' por Ripley, 'Santa Maria' por la UTFSM). ES UNA SOSPECHA, NO "
        "UNA RESOLUCION: no elimina nada por si sola. Ver estado_revision. "
        "HABLA DE LOS JUECES, NO DEL ESTADO DEL CASO: una sospecha que una "
        "persona ya RECHAZO —dijo que si es la marca— sigue en TRUE, porque "
        "es un hecho de los jueces y no cambia. Lo que cambia es "
        "estado_revision. Por eso `WHERE sospecha_no_es_la_marca` a secas "
        "devuelve PARA SIEMPRE las ya descartadas: para una COLA, el filtro "
        "es `sospecha_no_es_la_marca AND estado_revision = 'sospecha'`, que "
        "es lo que queda sin resolver.",
    "familia_superficie":
        "Familia del modelo que PRODUJO la respuesta, derivada de platform "
        "(copilot es 'openai'; google_ai_mode es 'google'). Viaja en la vista "
        "para que el consumidor no tenga que importar ni —peor— copiar el "
        "mapa FAMILIA_SUPERFICIE: si manana entra una superficie nueva, "
        "cambia la vista y nadie se entera. Un juez cuya familia coincide con "
        "esta esta juzgando A SU PROPIA CASA. OJO: la regla de familia SE "
        "CAYO y esta columna NO filtra nada — se midio que "
        "cada sonda es MAS severa con su casa, no mas indulgente, que es lo "
        "contrario del sesgo que la regla prevenia. Sirve para LEER un "
        "desacuerdo, no para descartar un voto. NULL si la superficie no esta "
        "en el mapa, que es una superficie nueva sin clasificar.",
    "estado_revision":
        "'sospecha' = marcada por los jueces, esperando a una persona. "
        "'confirmado' = la persona dice que NO es la marca. 'rechazado' = la "
        "persona dice que si lo es. NULL = nadie la marco. Sale de "
        "polaridad_revision, que es donde vive la decision humana. NUNCA "
        "dice 'retirada': si la ultima fila de polaridad_revision del ancla "
        "es una retirada (la persona se desdijo), aca vuelve 'sospecha' "
        "—o NULL si los jueces nunca la marcaron—, igual que si nadie la "
        "hubiera decidido.",
    "mencion_eliminada":
        "TRUE solo cuando una PERSONA confirmo que no es la marca. Lee "
        "polaridad_revision, NO los votos de los jueces. Una mencion "
        "eliminada no cuenta en NINGUNA formula —ni como positiva, ni como "
        "negativa, ni como PRESENCIA— porque no es una mencion. Filtrar por "
        "esta columna en cualquier calculo de presencia o de ranking. "
        "SOBRE LA COMBINACION ELIMINADA + POLARIDAD HUMANA: separar "
        "polaridad_decision de polaridad_revision hace que la contradiccion "
        "no se pueda construir DENTRO de una fila, pero entre las dos tablas "
        "SI: alguien puede confirmar que no es la marca y ademas etiquetarla. "
        "La vista lo resuelve sin inventar: la etiqueta se VE en polaridad "
        "—es trabajo de una persona y no se tira— y NO SUMA, porque "
        "cuenta_como_recomendacion exige que no este confirmada. Verificado "
        "contra la vista, no deducido.",
    "polaridad":
        "LA EFECTIVA, y es la que se publica: la decision HUMANA si existe, "
        "el consenso de los jueces si no. 'positivo' | 'neutral' | "
        "'negativo' | 'mixto' | 'pendiente'. NUNCA NULL: 'pendiente' es un "
        "VALOR del dominio, no la ausencia de uno. Mientras diga 'pendiente' "
        "la aparicion NO cuenta en ninguna direccion: no es positiva ni "
        "negativa, es desconocida. Para saber CUAL de las dos es, mirar "
        "decidida_por; lo que dijeron los jueces sigue entero en "
        "polaridad_juez y esta columna NO lo pisa. Si la ultima fila de "
        "polaridad_decision esta RETIRADA, aca vuelve el consenso: una "
        "persona puede deshacer, no solo cambiar.",
    "polaridad_juez":
        "Lo que dijeron LOS JUECES, SIEMPRE — aunque una persona haya "
        "decidido otra cosa. Mismo dominio que polaridad, incluido "
        "'pendiente'. **No es historia, es la medicion**: con el set de "
        "evaluacion bloqueado, el par (polaridad_juez, polaridad) sobre las "
        "filas con decidida_por='humano' es la UNICA medida de exactitud del "
        "juez que tenemos. Si la decision humana pisara sin dejar rastro, "
        "perderiamos exactamente el par que mide. Para una tasa de acierto: "
        "COUNTIF(polaridad = polaridad_juez) sobre decidida_por='humano' — "
        "sesgada hacia abajo a proposito, porque las revisadas son las "
        "dificiles.",
    "decidida_por":
        "'humano' = hay fila en polaridad_decision para este ancla y mandan "
        "ella. 'consenso' = la etiqueta sale de los votos. NUNCA NULL. Es la "
        "columna que separa las dos poblaciones, y van separadas en cualquier "
        "cifra publicada: mezclarlas hace que el trabajo de revisar MEJORE el "
        "numero del juez, que es medirse con la respuesta adelante. Mismo "
        "criterio que mencion_eliminada, que lee la tabla de revision y no "
        "los votos. VUELVE A 'consenso' si la ultima fila de "
        "polaridad_decision tiene estado='retirada': la persona se desdijo. "
        "Por eso 'consenso' NO significa 'nadie la miro' — para eso hay que "
        "preguntarle a polaridad_decision, que conserva las retiradas.",
    "motivo_pendiente":
        "Por que quedo pendiente LA EFECTIVA. NULL cuando hubo consenso Y "
        "cuando decidio una persona —una decision humana resuelve el caso, "
        "asi que deja de estar pendiente por definicion—. Para ver por que "
        "los jueces no llegaron en una fila ya resuelta, mirar "
        "polaridad_juez. Los motivos NO son intercambiables: "
        "'sin_mayoria' (tres jueces, tres respuestas distintas) es un caso "
        "genuinamente ambiguo y necesita una persona; 'desacuerdo' (dos "
        "jueces que difieren) puede ser un juez ruidoso; 'un_solo_juez' es "
        "falta de cobertura, no ambiguedad; 'sin_veredicto' es que todavia no "
        "se juzgo. Dimensionan colas distintas. NULL cuando hubo consenso.",
    "unanime":
        "HABLA DE LOS JUECES, NO DE LA ETIQUETA PUBLICADA: con "
        "decidida_por='humano' describe a los votos que la persona corrigio, "
        "no a su decision. Filtrar por `unanime` para ser conservador deja "
        "AFUERA justamente las revisadas a mano, que son las mas confiables "
        "que hay: para eso, el filtro es "
        "`unanime OR decidida_por = 'humano'`. "
        "TRUE = los jueces coincidieron todos. FALSE = hubo MAYORIA pero no "
        "unanimidad (2 contra 1). Son 2.792 de las 16.061 anclas CON "
        "MAYORIA, 17,4 % (MEDIDO 2026-10-06 sobre la vista con "
        "run_id='alpha-v1-20260919', que trae 16.117 anclas; las 56 sin "
        "mayoria no entran en el denominador). Un "
        "consumidor que ignore esta columna publica una de cada seis "
        "etiquetas decidida por un voto de diferencia. Si una cifra publicada "
        "tiene que ser conservadora, el filtro es `unanime OR decidida_por = "
        "'humano'` y NO `polaridad` — el mismo de arriba, repetido aca a "
        "proposito porque el final de la descripcion es donde se busca un "
        "filtro, y una descripcion que da dos distintos deja elegir el malo.",
    "cuenta_como_recomendacion":
        "LA UNICA forma correcta de preguntar si esta aparicion suma a "
        "Recomendacion espontanea. Viene calculada a proposito: escribirlo a "
        "mano como `polaridad != 'negativo'` haria sumar a 'pendiente' y a "
        "'mixto', que es justo lo que no se sabe. Ya descuenta las menciones "
        "eliminadas por revision humana, y ya usa la polaridad EFECTIVA: una "
        "corregida a 'positivo' por una persona SI suma.",
}


#: Lo que cambia en la vista con `create_view_sql(con_dudosa=True)`:
#: una columna al final y dos descripciones. **No aplicado**; ver
#: `scripts/ddl/2026-10-08_vista_dudosa_por.sql`.
VISTA_COLUMNAS_DUDOSA: tuple[str, ...] = VISTA_COLUMNAS + (
    "dudosa_por", "dudosa_tipo", "ancla_hermana_id")

VISTA_DESCRIPCIONES_DUDOSA: dict[str, str] = {
    "dudosa_por":
        "DOBLE NOMBRAMIENTO. brand_id de la marca de nombre "
        "mas largo que contiene a esta aparicion en la misma respuesta "
        "('Clinica Bupa' para la marca Bupa), cuando esta marca ADEMAS "
        "aparece suelta; NULL en toda otra fila. Sale de menciones.dudosa_por "
        "(C10 regla 9). Es un hecho del MATCHER, no de los jueces: una "
        "aparicion con duda entra a estado_revision como 'sospecha' aunque "
        "ningun juez la haya sospechado, y MIENTRAS NADIE DECIDA NO CUENTA "
        "para esta marca (cuenta para la larga, que tiene su propia "
        "aparicion): cuenta_como_recomendacion es FALSE. Si la persona dice "
        "que si es la marca ('rechazado') pasa a contar; si dice que no "
        "('confirmado') queda fuera, como estaba.",
    "dudosa_tipo":
        "CLASE DE DUDA de dudosa_por, de menciones.dudosa_tipo. "
        "'nombre_largo' = doble nombramiento: dudosa_por es la marca larga "
        "(la pregunta es si esta aparicion suelta nombra a la corta o a la "
        "larga). 'alias_compartido' = un alias de varias marcas ('Penta') que "
        "la categoria de la respuesta no decide: dudosa_por es la otra marca "
        "(la pregunta es a cual de las dos se refiere). NULL con dudosa_por "
        "NULL; y NULL con dudosa_por no NULL solo en filas escritas antes de "
        "la columna: leer como tipo desconocido, no como ninguno de los dos.",
    "ancla_hermana_id":
        "Solo para dudosa_tipo = 'alias_compartido': ancla_id de la "
        "fila HERMANA, la de la otra marca del alias en la misma respuesta y "
        "la misma aparicion. Elegir una de las dos marcas = esta fila 'si es "
        "la marca' ('rechazado') y la hermana 'no es la marca' "
        "('confirmado'), en un solo paso. NULL si no hay hermana inequivoca: "
        "no es alias compartido, hay tres o mas marcas en el mismo tramo, el "
        "pos_char difiere o la otra fila no es reciproca. Con NULL no ofrecer "
        "la decision en un paso. La hermana puede no estar en esta vista si "
        "los jueces aun no la juzgaron.",
    "estado_revision":
        VISTA_DESCRIPCIONES["estado_revision"]
        + " Una aparicion con dudosa_por entra como 'sospecha' aunque los "
        "jueces no la hayan sospechado.",
    "cuenta_como_recomendacion":
        VISTA_DESCRIPCIONES["cuenta_como_recomendacion"]
        + " Con dudosa_por, FALSE mientras nadie decida y hasta que la "
        "persona diga que si es la marca ('rechazado').",
}


def _filtro_jueces(jueces, familia_superficie: dict[str, str]) -> str:
    """El filtro de votos de la vista, ANTES de agregar.

    `jueces` puede ser:
    - `None` o vacío: sin filtro (la vista cruda, todos los votos de base);
    - una lista de `juez_version`: esos jueces en todas las superficies;
    - una lista de pares `(platform, juez_version)` (`polaridad.pares_elegibles`):
      cada juez solo en las superficies donde es elegible. Es la **regla de
      familia** en la lectura, y además se escribe explícita
      (`familia_juez` distinta de la familia de la superficie) para que el
      DDL diga lo que hace y un par mal armado no la cuele.
    """
    if not jueces:
        return ""
    pares = [j for j in jueces if isinstance(j, tuple)]
    if pares and len(pares) != len(jueces):
        raise ValueError("jueces: o todos juez_version o todos pares")
    for x in (sum((list(p) for p in pares), []) if pares else jueces):
        if not x or "'" in x or "\\" in x or "|" in x:
            raise ValueError(f"rótulo de juez o superficie inválido: {x!r}")
    if not pares:
        return ("    AND juez_version IN ("
                + ", ".join(f"'{j}'" for j in sorted(jueces)) + ")")
    fam = ("CASE platform "
           + " ".join(f"WHEN '{k}' THEN '{v}'"
                      for k, v in sorted(familia_superficie.items()))
           + " END")
    return ("    -- Regla de familia: cada juez solo en las superficies de otro\n"
            "    -- proveedor (polaridad.pares_elegibles).\n"
            "    AND CONCAT(platform, '|', juez_version) IN (\n      "
            + ",\n      ".join(f"'{a}|{b}'" for a, b in sorted(pares))
            + ")\n"
            f"    AND familia_juez != {fam}")


def create_view_sql(project: str, dataset: str, tabla: str = TABLA,
                    vista: str = VISTA, revision: str = None,
                    jueces: list[str] | None = None,
                    decision: str = None,
                    con_dudosa: bool = False,
                    menciones: str = "menciones",
                    matcher_version: str | None = None,
                    decisiones_desde: str | None = None) -> str:
    """El consenso, derivado — nunca almacenado.

    `decisiones_desde` (ISO 8601 con zona): solo cuentan las filas de
    `polaridad_decision` con `decidido_en` desde ese instante. **Obligatorio
    con una lente de `respuesta-completa`** (`polaridad.
    exige_corte_de_decisiones`): las decisiones anteriores juzgaron la
    primera aparición y la tabla no dice qué pregunta contestaron. Se
    conservan en la tabla; la vista no las aplica.

    `matcher_version` (solo con `con_dudosa`): la generación de `menciones`
    de la que salen `dudosa_por`, `dudosa_tipo` y `ancla_hermana_id`. Sin
    ella la duda se toma de cualquier generación que tenga fila en el ancla
    (`ANY_VALUE`), y con varias generaciones en la tabla una duda que la
    vigente ya no marca sigue alimentando `estado_revision` y
    `cuenta_como_recomendacion`. Con ella, solo de esa generación.

    `con_dudosa` (**sin aplicar**): la vista expone `dudosa_por` (de
    `menciones`, C10 regla 9) y una aparición con duda entra como `'sospecha'`
    aunque los jueces no la hayan sospechado; mientras nadie decida no cuenta
    como recomendación. Con `False` el SQL es **idéntico** al de hoy y no
    nombra la columna, que es lo que lo hace seguro de aplicar antes que el
    DDL de `menciones.dudosa_por`.

    **El conjunto de jueces es una LENTE DE LECTURA, no un dato almacenado.**
    La vista agrupa por `ancla_id` y expone `jueces` (la lista ordenada de los
    que votaron): quien lea elige su lente filtrando esa columna. Agrupar por
    `politica_version` obligaba a almacenar dos veces el mismo veredicto cada
    vez que se probaba un juez distinto — y el MERGE, que identifica por
    `veredicto_id = sha256(ancla|juez_version)`, descartaba la copia en
    silencio: se pagaba y no se guardaba.

    **Consenso por MAYORÍA con tres votos, unanimidad con dos.** Con dos no
    hay mayoría posible y cualquier desempate sería una decisión de producto
    disfrazada. `unanime` separa el 3–0 del 2–1 para quien quiera ser más
    estricto sin cambiar la vista.

    `cuenta_como_recomendacion` sale calculado para que nadie lo reescriba
    como `polaridad != 'negativo'` en una fórmula: eso haría sumar a
    `pendiente`, que es justo lo que no se sabe.
    """
    revision = revision or TABLA_REVISION
    decision = decision or TABLA_DECISION
    # El mapa de familias de superficie se vuelca al SQL desde su UNICA
    # fuente: si mañana entra una superficie, cambia `FAMILIA_SUPERFICIE` y
    # la vista la trae sola. Copiarlo acá a mano sería el error de C10.
    from .polaridad import FAMILIA_SUPERFICIE
    fam_sup = ("CASE b.platform\n    "
               + "\n    ".join(f"WHEN '{k}' THEN '{v}'"
                               for k, v in sorted(FAMILIA_SUPERFICIE.items()))
               + "\n    ELSE NULL END")
    # **El filtro de jueces va ANTES de agregar, no después.** Un ancla
    # acumula veredictos de varios experimentos —el piloto, el ensayo de
    # Sonnet, el prompt nuevo— así que su lista de jueces casi nunca es
    # exactamente la de producción. Un lente por igualdad de string sobre la
    # lista agregada devuelve CERO filas y se ve igual que «todavía no hay
    # datos»: medido, devolvía 0 sobre 508 anclas que sí tenían a los tres.
    filtro = _filtro_jueces(jueces, FAMILIA_SUPERFICIE)
    from .polaridad import corte_sql, exige_corte_de_decisiones
    if exige_corte_de_decisiones(jueces) and decisiones_desde is None:
        raise ValueError(
            "una lente de respuesta-completa exige decisiones_desde: sin "
            "corte, las decisiones humanas de la primera aparicion pisarian "
            "el consenso nuevo")
    corte = ("" if decisiones_desde is None else
             f"\n    AND decidido_en >= {corte_sql(decisiones_desde)}")
    descripciones = dict(VISTA_DESCRIPCIONES)
    nombres = VISTA_COLUMNAS
    dudosa_cte = dudosa_join = dudosa_col = ""
    sospecha = "b.nem_si * 2 > b.n_jueces"
    cuenta_dudosa = ""
    generacion = ""
    if matcher_version is not None:
        if not con_dudosa:
            raise ValueError("matcher_version solo tiene sentido con con_dudosa")
        if not matcher_version or "'" in matcher_version or "\\" in matcher_version:
            raise ValueError(f"matcher_version inválida: {matcher_version!r}")
        generacion = f"\n        AND matcher_version = '{matcher_version}'"
    if con_dudosa:
        descripciones.update(VISTA_DESCRIPCIONES_DUDOSA)
        nombres = VISTA_COLUMNAS_DUDOSA
        dudosa_cte = f""",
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
      FROM `{project}.{dataset}.{menciones}`
      WHERE dudosa_por IS NOT NULL{generacion}
    ) m
    LEFT JOIN `{project}.{dataset}.{menciones}` h
      ON m.dudosa_tipo = 'alias_compartido' AND m.n_en_el_tramo = 2
     AND h.run_id = m.run_id AND h.response_id = m.response_id
     AND h.matcher_version = m.matcher_version AND h.pos_char = m.pos_char
     AND h.brand_id = m.dudosa_por AND h.dudosa_por = m.brand_id
     AND h.dudosa_tipo = 'alias_compartido'
  )
  GROUP BY run_id, response_id, brand_id, pos_char
)"""
        dudosa_join = """LEFT JOIN dudosas du
  ON du.run_id = b.run_id AND du.response_id = b.response_id
 AND du.brand_id = b.brand_id AND du.pos_char = b.pos_char"""
        dudosa_col = (",\n  du.dudosa_por AS dudosa_por"
                      ",\n  du.dudosa_tipo AS dudosa_tipo"
                      ",\n  du.ancla_hermana_id AS ancla_hermana_id")
        sospecha = "b.nem_si * 2 > b.n_jueces OR du.dudosa_por IS NOT NULL"
        cuenta_dudosa = ("\n   AND (du.dudosa_por IS NULL "
                         "OR IFNULL(r.estado, '') = 'rechazado')")
    columnas = ",\n  ".join(
        f"{c} OPTIONS(description=\"\"\"{descripciones[c]}\"\"\")"
        for c in nombres)
    dominio = ", ".join(f"'{x}'" for x in POLARIDADES_HUMANAS)
    estados = ", ".join(f"'{x}'" for x in ESTADOS_DECISION)
    return f"""
CREATE OR REPLACE VIEW `{project}.{dataset}.{vista}` (
  {columnas}
) AS
WITH votos AS (
  SELECT ancla_id, juez_version, polaridad,
         ANY_VALUE(run_id) OVER (PARTITION BY ancla_id) AS run_id
  FROM `{project}.{dataset}.{tabla}`
  WHERE rol = 'base'
{filtro}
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
  JOIN `{project}.{dataset}.{tabla}` m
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
){dudosa_cte}
SELECT b.*,
  {fam_sup} AS familia_superficie,
  -- Sospecha de falso positivo: la mayoria de los jueces dijo que la
  -- aparicion no es la marca. Se ROUTEA, no se aplica.
  (b.nem_si * 2 > b.n_jueces) AS sospecha_no_es_la_marca,
  IFNULL(r.estado, IF({sospecha}, 'sospecha', NULL))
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
   AND IFNULL(r.estado, '') != 'confirmado'{cuenta_dudosa})
    AS cuenta_como_recomendacion{dudosa_col}
FROM base b
JOIN tope t USING (ancla_id)
JOIN empate e USING (ancla_id)
JOIN juez_pol j USING (ancla_id){chr(10) + dudosa_join if dudosa_join else ""}
LEFT JOIN (
  -- **El DESHACER de Atribucion entra por `estado`, igual que en la
  -- decision.** Una fila 'retirada' gana por ser la mas reciente (por eso NO
  -- se filtra antes del ROW_NUMBER: descartarla dejaria vigente la decision
  -- que se queria retirar) y se proyecta como NULL: de ahi en adelante el
  -- ancla es como si nadie la hubiera decidido. `estado_revision` vuelve a
  -- 'sospecha' por el IFNULL de arriba y `mencion_eliminada` a FALSE. La
  -- vista NUNCA publica 'retirada': eso es historia y se lee en la tabla.
  SELECT ancla_id, IF(estado = 'retirada', NULL, estado) AS estado
  FROM `{project}.{dataset}.{revision}`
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
  FROM `{project}.{dataset}.{decision}`
  WHERE polaridad IN ({dominio}) AND estado IN ({estados}){corte}
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
) d USING (ancla_id)
"""


def create_view_vigente_sql(project: str, dataset: str,
                            jueces: list[str],
                            vista: str = VISTA_VIGENTE,
                            origen: str = None,
                            con_dudosa: bool = False,
                            matcher_version: str | None = None,
                            decisiones_desde: str | None = None) -> str:
    """La LENTE VIGENTE: el mismo consenso, restringido a los jueces de
    producción.

    Es **la misma SQL** que la vista cruda con el filtro puesto, no un
    `SELECT * FROM cruda WHERE …`: el conjunto de jueces tiene que aplicarse
    antes de agregar los votos, porque un ancla acumula veredictos de varios
    experimentos y filtrar después no deja nada.

    Existe para que el panel no tenga que saber cuáles son los jueces de
    producción: si mañana entra o sale uno, cambia esta vista y el consumidor
    no se entera. Sin ella el panel escribiría la lista a mano — y C10 ya
    mostró cómo termina eso.
    """
    return create_view_sql(project, dataset, vista=vista, jueces=jueces,
                           con_dudosa=con_dudosa,
                           matcher_version=matcher_version,
                           decisiones_desde=decisiones_desde)


TABLA_REVISION = "polaridad_revision"

#: La decisión HUMANA sobre una sospecha. Tabla aparte de los veredictos a
#: propósito: una decisión de persona no tiene el mismo ciclo de vida que una
#: etiqueta de modelo —sobrevive a un cambio de prompt, de juez y de política—
#: y mezclarlas haría que un repoblado de veredictos se llevara puesto el
#: trabajo de alguien.
#: El dominio de `estado` en ESTA tabla. Se escribe aparte para que la
#: disjuncion con `ESTADOS_DECISION` sea comprobable y no una costumbre: las
#: dos tablas tienen una columna llamada `estado` y **no significan lo
#: mismo** —aca si la mencion ES la marca, alla si la etiqueta cuenta—. El
#: dia que un valor viviera en los dos dominios, el nombre repetido pasaria
#: de ser una molestia a ser un estado imposible escribible.
ESTADOS_REVISION: tuple[str, ...] = ("sospecha", "confirmado", "rechazado")

#: El estado que ESCRIBE el Deshacer de Atribucion. **Es el unico
#: valor que `polaridad_decision.estado` y `polaridad_revision.estado`
#: comparten, y significa lo mismo en las dos**: la persona se desdijo y el
#: ancla vuelve a lo que decian los jueces. `ESTADOS_REVISION` queda con los
#: tres estados que la VISTA publica en `estado_revision`; la tabla acepta
#: estos tres mas este.
ESTADO_RETIRADA_REVISION = "retirada"
ESTADOS_REVISION_ESCRIBIBLES: tuple[str, ...] = (
    ESTADOS_REVISION + (ESTADO_RETIRADA_REVISION,))

REVISION_SCHEMA: list[dict] = [
    {"name": "ancla_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "estado", "type": "STRING", "mode": "REQUIRED"},
    {"name": "alcance", "type": "STRING", "mode": "REQUIRED"},
    {"name": "revisor", "type": "STRING", "mode": "REQUIRED"},
    {"name": "motivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "alias_corregido", "type": "STRING", "mode": "NULLABLE"},
    {"name": "decidido_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
    {"name": "response_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "brand_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "pos_char", "type": "INT64", "mode": "NULLABLE"},
    {"name": "largo", "type": "INT64", "mode": "NULLABLE"},
    {"name": "ancla_par", "type": "STRING", "mode": "NULLABLE"},
]

#: Las columnas que `polaridad_revision` gana para las coordenadas legibles
#: del ancla y la mención asignada por una persona (C11 § 2). NULLABLE: las
#: filas anteriores quedan con NULL y valen igual como decisión.
COLUMNAS_COORDENADAS_REVISION: tuple[str, ...] = (
    "response_id", "brand_id", "pos_char", "largo", "ancla_par")

REVISION_DESCRIPCIONES: dict[str, str] = {
    "ancla_id": "sha256(run_id|response_id|brand_id|pos_char). La MISMA clave "
                "que los veredictos, y sobrevive a un repoblado de alias: por "
                "eso una decision humana no se pierde cuando se regenera "
                "`menciones`.",
    "run_id":
        "PREDICADO OBLIGATORIO. La corrida a la que pertenece el ancla. "
        "Esta REDUNDANTE con lo que ya vive dentro del hash de ancla_id, pero "
        "un sha256 es de UNA SOLA VIA: el run_id esta adentro y no se puede "
        "leer. Guardarlo no duplica un dato legible, hace legible uno que no "
        "lo era. Sin esta columna, una supresion de otra corrida mueve la "
        "supresiones_version de esta SIN mover ninguno de sus numeros.",
    "estado": "'sospecha' = el juez la marco y espera revision. 'confirmado' "
              "= la persona dice que NO es la marca: la mencion deja de "
              "contar en TODA formula, incluida la presencia. 'rechazado' = "
              "la persona dice que si es la marca: vuelve al flujo normal de "
              "polaridad. Solo 'confirmado' elimina. 'retirada' = la persona "
              "se desdijo (Deshacer de Atribucion): el ancla vuelve a "
              "'sospecha' como si nadie la hubiera decidido; la fila "
              "conserva quien, cuando y el motivo si lo hay (opcional), y la "
              "vista no la publica. Una retirada es una fila mas y gana por "
              "ser la mas reciente, no por ser una retirada.",
    "alcance":
        "Hasta donde vale esta decision. 'aparicion' = solo esta aparicion. "
        "'par' = esta marca con esta forma en esta categoria. 'alias' = esta "
        "marca con esta forma SIEMPRE. "
        "SOLO 'aparicion' SE APLICA COMO FILTRO DE SCORING: las de 'alias' y "
        "'par' van al extractor como correccion de alias, y una correccion de "
        "alias cambia matcher_version, que YA esta en la identidad de la fila. "
        "Filtrar por estado='confirmado' sin mirar el alcance descuenta DOS "
        "VECES la misma correccion y el numero sale de menos sin que nada "
        "falle. MEDIDO 2026-10-06 sobre la vista con "
        "run_id='alpha-v1-20260919' (los CUATRO reactivos): los 8 pares mas "
        "grandes cubren 1.072 de 2.189 sospechas, 49 %. La cifra anterior "
        "—1.068 de 2.179— se habia medido sobre 1.2+1.3+1.4 solamente: el "
        "porcentaje aguanta, la base no. Asi que el alcance es lo que hace "
        "que el trabajo "
        "humano generalice en vez de empezar de cero en cada repoblado.",
    "revisor": "Quien decidio. 'juez' cuando la fila es la sospecha inicial.",
    "motivo": "Texto libre de la persona. OPCIONAL en una fila "
              "'retirada' (sin largo minimo): NULL si no escribio ninguno; "
              "en una retirada dice por que se desdijo.",
    "alias_corregido": "El alias que habria que arreglar en el extractor, si "
                       "la persona lo identifico. Es la salida util del "
                       "trabajo: cada confirmacion deberia reducir el "
                       "proximo lote.",
    "decidido_en": "Momento de la decision.",
    "response_id":
        "Coordenada legible del ancla: la respuesta (FK a "
        "raw_responses.response_id). Toda fila que escribe el back-office la "
        "lleva; NULL en filas anteriores a la columna, que valen igual como "
        "decision sobre una fila del matcher pero no pueden afirmar un tramo.",
    "brand_id":
        "Coordenada legible del ancla: la marca sobre la que se decide. NULL "
        "en filas anteriores a la columna.",
    "pos_char":
        "Coordenada legible del ancla: offset 1-based de la aparicion sobre "
        "answer_text. NULL en filas anteriores a la columna.",
    "largo":
        "No nulo SOLO en una fila 'rechazado' que AFIRMA el tramo para "
        "brand_id ('Es otra marca'): la mencion existe aunque el matcher no "
        "tenga fila en esa ancla, con texto SUBSTR(answer_text, pos_char, "
        "largo). Es la unica forma de crear una mencion. Una retirada vigente "
        "la deshace. En cualquier otra fila va NULL y no se lee.",
    "ancla_par":
        "La otra ancla que escribio la MISMA accion: la hermana en una "
        "eleccion entre dos marcas, o el otro lado de 'Es otra marca'. NULL "
        "en una decision de una sola fila y en filas anteriores a la "
        "columna. Deshacer lee el par de aqui.",
}


TABLA_DECISION = "polaridad_decision"

#: La POLARIDAD decidida por una persona. **Tabla hermana de
#: `polaridad_revision`, y aparte a proposito.**
#:
#: El argumento no es de estilo, es de estados imposibles: en una sola tabla
#: se podria escribir `estado='confirmado'` —la persona dice que NO es la
#: marca— y `polaridad='positivo'` en la MISMA fila. Eso no significa nada y
#: nada lo impediria. Separadas, **la contradiccion no se puede construir**:
#: una fila de decision no tiene donde alojar un estado, y una de revision no
#: tiene donde alojar una polaridad.
#:
#: Append-only, ultima-gana por `ancla_id`, igual que `polaridad_revision`:
#: corregir AGREGA FILA, no edita. Asi la cola conserva que alguien cambio de
#: opinion, que es informacion sobre el caso y no ruido.
#:
#: **Cada fila de aca es una etiqueta de oro gratis.** Con el set de
#: evaluacion bloqueado esperando la interfaz, las decisiones humanas sobre
#: desacuerdos son la unica medicion de exactitud del juez que vamos a tener
#: por un rato: el par (lo que dijeron los jueces, lo que dijo la persona) es
#: exactamente lo que mide. Por eso la vista expone las dos y la humana no
#: pisa a la de los jueces.
DECISION_SCHEMA: list[dict] = [
    {"name": "ancla_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "polaridad", "type": "STRING", "mode": "REQUIRED"},
    {"name": "estado", "type": "STRING", "mode": "REQUIRED"},
    {"name": "revisor", "type": "STRING", "mode": "REQUIRED"},
    {"name": "motivo", "type": "STRING", "mode": "NULLABLE"},
    {"name": "decidido_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
]

#: El dominio de `polaridad` en esta tabla: los CUATRO valores reales.
#: **'pendiente' NO esta**, y no es un olvido: 'pendiente' describe que los
#: jueces no llegaron a mayoria. Una persona que mira el caso y no se decide
#: no escribe una fila — la ausencia de fila ya es ese estado. Escribir
#: 'pendiente' aca seria indistinguible de no haber revisado.
POLARIDADES_HUMANAS: tuple[str, ...] = (
    "positivo", "neutral", "negativo", "mixto")

#: El dominio de `estado`. **Columna aparte y no un quinto valor de
#: `polaridad`**, por el mismo argumento que dejo a 'pendiente' afuera:
#: `polaridad` es una ETIQUETA, y meterle un no-valor conflaciona «que dijo
#: la persona» con «si lo que dijo cuenta». Separadas, una fila 'retirada'
#: sigue diciendo QUE se retiro, que es historia util.
#:
#: **Existe porque sin ella no habia deshacer.** `polaridad_revision` tiene
#: 'rechazado' —la persona dice que SI es la marca— y aca no habia
#: equivalente: se podia cambiar de opinion, no retirarla. Escribir
#: 'pendiente' para deshacer ni siquiera revertia: la vista descarta el valor
#: fuera de dominio ANTES del ROW_NUMBER —proteccion deliberada— asi que la
#: persona creeria haber deshecho algo que sigue publicado. Con `estado`, lo
#: que se escribe para deshacer ES del dominio y gana por ser el mas
#: reciente. Las dos tablas quedan simetricas.
ESTADOS_DECISION: tuple[str, ...] = ("decidida", "retirada")

DECISION_DESCRIPCIONES: dict[str, str] = {
    "ancla_id": "sha256(run_id|response_id|brand_id|pos_char). La MISMA clave "
                "que los veredictos y que polaridad_revision. Sobrevive a un "
                "repoblado de alias: por eso el trabajo de la persona no se "
                "pierde cuando se regenera `menciones`.",
    "run_id":
        "PREDICADO OBLIGATORIO. La corrida a la que pertenece el ancla. "
        "Esta REDUNDANTE con lo que ya vive dentro del hash de ancla_id, pero "
        "un sha256 es de UNA SOLA VIA: el run_id esta adentro y no se puede "
        "leer. Lo aprendimos en supresiones: sin esta columna, una decision "
        "de OTRA corrida entra en el conjunto de esta.",
    "polaridad":
        "'positivo' | 'neutral' | 'negativo' | 'mixto'. LOS CUATRO REALES: "
        "'pendiente' NO es un valor valido aca. 'pendiente' significa que los "
        "jueces no llegaron a mayoria, y una persona que no se decide "
        "simplemente no escribe la fila. La vista DESCARTA una fila con "
        "polaridad fuera de estos cuatro y cae al consenso, asi que un valor "
        "mal escrito se ve como decidida_por='consenso' teniendo fila: para "
        "encontrarlas, hacer anti-join de esta tabla contra la vista "
        "filtrando decidida_por='humano'. "
        "ES REQUIRED TAMBIEN EN UNA FILA RETIRADA: para deshacer NO se manda "
        "una polaridad vacia ni 'pendiente', se manda estado='retirada' con "
        "la etiqueta que se esta retirando. Ver `estado`.",
    "estado":
        "'decidida' = la etiqueta de esta fila MANDA. 'retirada' = la persona "
        "se desdijo y el ancla VUELVE AL CONSENSO de los jueces: en la vista "
        "sale decidida_por='consenso' y polaridad = polaridad_juez. "
        "POR QUE EXISTE: 'pendiente' no sirve para deshacer —es un hecho de "
        "LOS JUECES (no llegaron a mayoria), no una accion de una persona— y "
        "ademas no funcionaba: la vista descarta una polaridad fuera de "
        "dominio antes de elegir la mas reciente, asi que escribir "
        "'pendiente' dejaba la decision anterior publicada y la persona creia "
        "haberla deshecho. Esa proteccion se mantiene; lo que cambio es que "
        "ahora hay una forma VALIDA de retirar. "
        "UNA FILA RETIRADA CONSERVA SU POLARIDAD A PROPOSITO: dice QUE se "
        "retiro, que es historia del caso. Para leerla, filtrar por "
        "estado='retirada' en esta tabla — en la vista no se ve, porque la "
        "vista publica lo que cuenta. Mismo rol que `estado` en "
        "polaridad_revision, y por eso las dos tablas son simetricas.",
    "revisor": "Quien decidio. Es parte del dato: una etiqueta de oro sin "
               "autor no se puede auditar despues.",
    "motivo": "Texto libre de la persona. Donde se descubre la clase que "
              "falta: si varios motivos dicen lo mismo, el prompt del juez "
              "tiene un hueco, no la persona.",
    "decidido_en":
        "Momento de la decision. **Es el desempate de ultima-gana**: la vista "
        "toma la fila mas reciente por ancla_id. Si dos filas comparten "
        "timestamp al microsegundo el orden queda indefinido, asi que el "
        "escritor no debe reusar un timestamp entre dos decisiones del mismo "
        "ancla. Vale igual para una retirada: una retirada es una fila mas y "
        "gana por ser la mas reciente, no por ser una retirada.",
}


def create_decision_sql(project: str, dataset: str) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        for f in DECISION_SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS "
            f"`{project}.{dataset}.{TABLA_DECISION}` (\n{cols}\n)\n"
            f"CLUSTER BY run_id, ancla_id")


def decision_schema_api() -> list[dict]:
    return [{**f, "description": DECISION_DESCRIPCIONES[f["name"]]}
            for f in DECISION_SCHEMA]


TABLA_BITACORA = "supresiones_bitacora"

#: La rotacion del conjunto de supresiones, corrida a corrida.
#:
#: **Es una metrica de primera clase y no un subproducto**: dice cuando parar
#: de parchar a mano y arreglar el matcher. Si `supresiones_version` cambia
#: mucho entre corridas, estamos haciendo a mano lo que deberia hacer el
#: extractor.
BITACORA_SCHEMA: list[dict] = [
    {"name": "supresiones_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "n_anclas", "type": "INT64", "mode": "REQUIRED"},
    {"name": "entraron", "type": "INT64", "mode": "REQUIRED"},
    {"name": "salieron", "type": "INT64", "mode": "REQUIRED"},
    {"name": "estables", "type": "INT64", "mode": "REQUIRED"},
    {"name": "tasa_rotacion", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "version_anterior", "type": "STRING", "mode": "NULLABLE"},
    {"name": "leido_en", "type": "TIMESTAMP", "mode": "REQUIRED"},
]

BITACORA_DESCRIPCIONES: dict[str, str] = {
    "supresiones_version": "'sup-<n>+<sha12 del contenido>'. El sha es del "
        "CONTENIDO y no del tamano: dos conjuntos distintos del mismo tamano "
        "colisionarian. Este es el valor que viaja en la identidad de la fila "
        "del indice, junto a matcher_version y formula_version.",
    "run_id": "PREDICADO OBLIGATORIO.",
    "n_anclas": "Cuantas supresiones de alcance 'aparicion' habia vigentes.",
    "entraron": "Anclas que no estaban en la corrida anterior.",
    "salieron": "Anclas que estaban y ya no: una decision 'rechazado' "
                "posterior LEVANTA una supresion. Por eso la huella tiene que "
                "poder achicarse y no puede ser un contador que solo sube.",
    "estables": "Anclas que estaban antes y siguen.",
    "tasa_rotacion": "entraron / (entraron + estables). LA METRICA QUE DICE "
                     "CUANDO ARREGLAR DE RAIZ: si sube corrida a corrida, se "
                     "esta haciendo a mano lo que deberia hacer el matcher.",
    "version_anterior": "Contra que version se comparo. NULL en la primera.",
    "leido_en": "Cuando se leyo el conjunto. El conjunto se lee UNA vez y se "
                "congela: la huella y el filtro usan la misma lista.",
}


def create_bitacora_sql(project: str, dataset: str) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        for f in BITACORA_SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS "
            f"`{project}.{dataset}.{TABLA_BITACORA}` (\n{cols}\n)\n"
            f"CLUSTER BY run_id")


def bitacora_schema_api() -> list[dict]:
    return [{**f, "description": BITACORA_DESCRIPCIONES[f["name"]]}
            for f in BITACORA_SCHEMA]


def create_revision_sql(project: str, dataset: str) -> str:
    cols = ",\n".join(
        f"  {f['name']} {f['type']}"
        + (" NOT NULL" if f["mode"] == "REQUIRED" else "")
        for f in REVISION_SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS "
            f"`{project}.{dataset}.{TABLA_REVISION}` (\n{cols}\n)\n"
            f"CLUSTER BY estado, ancla_id")


def revision_schema_api() -> list[dict]:
    return [{**f, "description": REVISION_DESCRIPCIONES[f["name"]]}
            for f in REVISION_SCHEMA]


_CAMPOS = [f["name"] for f in SCHEMA]

_MERGE = """
MERGE `{target}` T
USING `{staging}` S
ON T.veredicto_id = S.veredicto_id
WHEN NOT MATCHED THEN INSERT ({cols}) VALUES ({vals})
"""


def merge_sql(target: str, staging: str) -> str:
    """Insert-if-absent por `veredicto_id`.

    **Nunca `UPDATE` ni `TRUNCATE`.** Retomar un job cortado no vuelve a pagar
    lo ya escrito, y reprocesar es idempotente. Si cambia el prompt o el juez,
    cambia `juez_version`, cambian los ids, y las versiones conviven.
    """
    return _MERGE.format(target=target, staging=staging,
                         cols=", ".join(_CAMPOS),
                         vals=", ".join(f"S.{c}" for c in _CAMPOS))


def migrar_decision_estado(client, project: str, dataset: str) -> str:
    """Agrega `estado` a una `polaridad_decision` que ya existe SIN la columna.

    **Hay que recrear, no se puede `ALTER`:** BigQuery no deja agregar una
    columna REQUIRED a una tabla existente, y `estado` tiene que ser REQUIRED
    —una fila sin estado no se sabe si cuenta—. `crear()` tampoco alcanza: su
    `CREATE TABLE IF NOT EXISTS` no toca la tabla que ya está y el
    `update_table` del schema falla por lo mismo.

    **Solo corre con la tabla VACÍA, y si no lo está se planta.** Hoy tiene 0
    filas y el endpoint que la escribe todavía no se despachó: ésa es toda la
    ventana. Si alguien ya escribió, esto no es la migración correcta —hay que
    copiar a una tabla nueva con `estado = 'decidida'` y renombrar— y es mejor
    enterarse por una excepción que por una tabla vaciada.

    **Recrear se lleva puestas las descripciones de columna**, y en silencio:
    un `CREATE TABLE` acepta columnas sin descripción sin chistar. Es el mismo
    modo de falla que en las vistas —«una vista recreada sin la lista pierde
    las descripciones en silencio»— pero ahí la protección es el propio
    BigQuery, que rompe el `CREATE` si falta una de la lista del DDL. **En una
    tabla no hay esa protección.** Por eso acá se vuelven a aplicar y se
    VERIFICA que quedaron, igual que se verifica el conteo de filas antes.
    """
    ref = f"{project}.{dataset}.{TABLA_DECISION}"
    try:
        tabla = client.get_table(ref)
    except Exception:
        client.query(create_decision_sql(project, dataset)).result()
        aplicar_descripciones(client, project, dataset, TABLA_DECISION,
                              decision_schema_api)
        return f"{ref}: no existía, creada con estado"
    if "estado" in {f.name for f in tabla.schema}:
        return f"{ref}: ya tiene estado, no se toca"
    filas = next(iter(client.query(
        f"SELECT COUNT(*) AS n FROM `{ref}`").result()))["n"]
    if filas:
        raise RuntimeError(
            f"{ref} tiene {filas} filas y le falta `estado`: recrearla las "
            f"perdería. Copiar a una tabla nueva con estado='decidida' y "
            f"renombrar — esta función solo cubre el caso vacío.")
    client.query(f"DROP TABLE `{ref}`").result()
    client.query(create_decision_sql(project, dataset)).result()
    # **Recrear se lleva puestas las descripciones, y en silencio.** Ya pasó:
    # la primera corrida de esta función dejó las 7 columnas sin contrato con
    # el `CREATE` en 0 y hubo que repararlas a mano.
    aplicar_descripciones(client, project, dataset, TABLA_DECISION,
                          decision_schema_api)
    return f"{ref}: recreada con estado y con sus descripciones (estaba vacía)"


_HONRA_LA_RETIRADA = "IF(estado = 'retirada', NULL, estado) AS estado"


def migrar_revision_retirada(client, project: str, dataset: str, *,
                             escribir: bool = False) -> list[str]:
    """El Deshacer de Atribucion: que las dos vistas lean
    `polaridad_revision` honrando `estado = 'retirada'`.

    **No hay cambio de schema**: `polaridad_revision.estado` es un STRING
    sin restriccion de dominio, asi que 'retirada' se puede escribir hoy
    mismo. Lo que HAY que mover son las dos vistas —sin eso, una fila
    retirada llega a `estado_revision` como 'retirada', que no es ni
    'sospecha' ni decidida, y la aparicion desaparece de las dos listas de
    Atribucion—, y la descripcion de `estado`. Por eso el store trae una
    bandera (`LA_VISTA_HONRA_LA_RETIRADA_DE_ATRIBUCION`) que impide
    escribir el retiro hasta que esto se aplique.

    **Seco por defecto**: sin `escribir=True` solo devuelve las sentencias
    que correria. La lista de jueces de la vista vigente NO esta en el repo
    (el readme dice «se recupera del `view_query` vivo»): se lee de ahi con
    `get_table` —una llamada de metadatos, sin costo— y no se escribe a
    mano. Si no se encuentra, se planta: adivinarla cambiaria en silencio
    que jueces cuentan. Idempotente: una vista que ya honra la retirada no
    se toca.
    """
    sentencias: list[str] = []
    cruda = client.get_table(f"{project}.{dataset}.{VISTA}").view_query
    vigente = client.get_table(f"{project}.{dataset}.{VISTA_VIGENTE}").view_query
    if _HONRA_LA_RETIRADA not in cruda:
        sentencias.append(create_view_sql(project, dataset))
    if _HONRA_LA_RETIRADA not in vigente:
        import re
        m = re.search(r"juez_version IN \(([^)]*)\)", vigente)
        if not m:
            raise RuntimeError(
                f"{VISTA_VIGENTE}: no encontre `juez_version IN (...)` en su "
                "`view_query`. Sin la lista de jueces de produccion no se "
                "puede recrear la vista sin cambiar que jueces cuentan.")
        jueces = re.findall(r"'([^']+)'", m.group(1))
        sentencias.append(create_view_vigente_sql(project, dataset, jueces))
    if escribir:
        for sql in sentencias:
            client.query(sql).result()
        aplicar_descripciones(client, project, dataset, TABLA_REVISION,
                              revision_schema_api)
    return sentencias


def migrar_vista_dudosa(client, project: str, dataset: str, *,
                        escribir: bool = False) -> list[str]:
    """que las dos vistas de consenso expongan `dudosa_por`.

    **Requisito, y se comprueba antes de todo**: la columna
    `menciones.dudosa_por` (DDL `scripts/ddl/2026-10-08_menciones_dudosa_por.
    sql`). Sin ella la vista no se puede crear; si falta, levanta sin escribir
    nada. **Seco por defecto**: sin `escribir=True` solo devuelve las
    sentencias. La lista de jueces de la vista vigente se lee del
    `view_query` vivo (no está en el repo) y, si no se encuentra, se planta.
    Idempotente: una vista que ya trae `ancla_hermana_id` (la
    última columna agregada) no se toca; una que solo trae `dudosa_por` se
    recrea.

    OJO: la definición del repo ya incluye el Deshacer de Atribución
    (`_HONRA_LA_RETIRADA`), así que aplicar esto también deja a las vistas
    leyendo `estado = 'retirada'`; la bandera
    `LA_VISTA_HONRA_LA_RETIRADA_DE_ATRIBUCION` del back-office sigue siendo
    quien impide escribir una retirada.
    """
    existentes = {f.name for f in client.get_table(
        f"{project}.{dataset}.menciones").schema}
    faltan = [c for c in ("dudosa_por", "dudosa_tipo") if c not in existentes]
    if faltan:
        raise RuntimeError(
            f"`{project}.{dataset}.menciones` no tiene la columna "
            f"{', '.join(faltan)}: aplicar antes "
            "scripts/ddl/2026-10-08_menciones_dudosa_por.sql y "
            "scripts/ddl/2026-10-09_menciones_dudosa_tipo.sql. "
            "No se escribió nada.")
    sentencias: list[str] = []
    cruda = client.get_table(f"{project}.{dataset}.{VISTA}").view_query
    vigente = client.get_table(f"{project}.{dataset}.{VISTA_VIGENTE}").view_query
    if "ancla_hermana_id" not in cruda:
        sentencias.append(create_view_sql(project, dataset, con_dudosa=True))
    if "ancla_hermana_id" not in vigente:
        import re
        m = re.search(r"juez_version IN \(([^)]*)\)", vigente)
        if not m:
            raise RuntimeError(
                f"{VISTA_VIGENTE}: no encontre `juez_version IN (...)` en su "
                "`view_query`. Sin la lista de jueces de produccion no se "
                "puede recrear la vista sin cambiar que jueces cuentan.")
        jueces = re.findall(r"'([^']+)'", m.group(1))
        sentencias.append(create_view_vigente_sql(project, dataset, jueces,
                                                  con_dudosa=True))
    if escribir:
        for sql in sentencias:
            client.query(sql).result()
    return sentencias


def jueces_de_view_query(view_query: str, vista: str = VISTA_VIGENTE) -> list:
    """La lente de una vista de consenso desplegada (polaridad o D3), leída
    de su `view_query`: lista de `juez_version`, o de pares `(platform,
    juez_version)` con la regla de familia. Levanta si no la encuentra."""
    import re
    pares = re.search(r"CONCAT\(platform, '\|', juez_version\) IN \(([^)]*)\)",
                      view_query)
    if pares:
        return [tuple(x.split("|", 1))
                for x in re.findall(r"'([^']+)'", pares.group(1))]
    m = re.search(r"juez_version IN \(([^)]*)\)", view_query)
    if not m:
        raise RuntimeError(
            f"{vista}: no encontre `juez_version IN (...)` en su "
            "`view_query`. Sin la lista de jueces de produccion no se "
            "puede recrear la vista sin cambiar que jueces cuentan.")
    return re.findall(r"'([^']+)'", m.group(1))


def _jueces_de_la_vigente(client, project: str, dataset: str) -> list:
    return jueces_de_view_query(
        client.get_table(f"{project}.{dataset}.{VISTA_VIGENTE}").view_query)


def corte_de_view_query(view_query: str, vista: str = VISTA_P6) -> str:
    """El corte de decisiones humanas (`decisiones_desde`) de una vista de
    consenso desplegada, leído de su `view_query`. Levanta si no lo trae."""
    import re
    m = re.search(r"decidido_en >= TIMESTAMP '([^']+)'", view_query)
    if not m:
        raise RuntimeError(
            f"{vista}: no encontre `decidido_en >= TIMESTAMP '...'` en su "
            "`view_query`. Sin el corte de decisiones no se puede recrear la "
            "vista sin cambiar que decisiones humanas cuentan.")
    return m.group(1)


def rotulo_de_view_query(view_query: str) -> str | None:
    """El `matcher_version` fijo de una vista de consenso (la generación de
    `menciones` de la que sale la duda), o `None` si la vista no lo fija."""
    import re
    m = re.search(r"AND matcher_version = '([^']+)'", view_query)
    return m.group(1) if m else None


def create_view_p6_sql(project: str, dataset: str, matcher_version: str,
                       decisiones_desde: str) -> str:
    """`polaridad_consenso_p6` con el rótulo `matcher_version`: la lente de
    los jueces P6 y el corte `decisiones_desde`. Es la sentencia que arma
    `scripts/ddl/generar_vista_respuesta_completa.py --jueces p6`."""
    from .polaridad import lente_p6
    return create_view_vigente_sql(
        project, dataset, lente_p6(), vista=VISTA_P6, con_dudosa=True,
        matcher_version=matcher_version,
        decisiones_desde=decisiones_desde).strip()


def _vista_viva(client, project: str, dataset: str, vista: str):
    """La tabla de la vista desplegada, o `None` si no existe."""
    from google.api_core.exceptions import NotFound
    try:
        return client.get_table(f"{project}.{dataset}.{vista}")
    except NotFound:
        return None


def migrar_vista_generacion(client, project: str, dataset: str,
                            matcher_version: str, *,
                            escribir: bool = False) -> list[str]:
    """Las vistas de consenso con la duda tomada SOLO de la generación
    `matcher_version` de `menciones` (`create_view_sql(matcher_version=…)`):
    la cruda, la vigente y, si existe, `polaridad_consenso_p6`.

    Se corre en cada cambio de pin. La `_p6` lleva el rótulo escrito en su
    SQL, así que si no se recrea con las otras dos queda con el pin anterior
    y sus columnas de duda (`estado_revision`, `cuenta_como_recomendacion`)
    dicen «sin duda» para anclas que sí la tienen. De la `_p6` viva se
    conservan la lente y el corte de decisiones (`decisiones_desde`); la
    sentencia incluye las descripciones de columna. `recomendacion_consenso_p6`
    no lleva rótulo de matcher y no se toca.

    Seco por defecto: sin `escribir=True` solo devuelve las sentencias
    (dos, o tres con la `_p6`). Antes de todo comprueba que esa generación
    tenga filas en `menciones` (un rótulo mal escrito dejaría la vista sin
    ninguna duda, sin error). La lista de jueces de la vigente se lee del
    `view_query` vivo.
    """
    from google.cloud import bigquery
    n = list(client.query(
        f"SELECT COUNT(*) AS n FROM `{project}.{dataset}.menciones` "
        f"WHERE matcher_version = @mv",
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("mv", "STRING", matcher_version)])
    ).result())[0]["n"]
    if not n:
        raise RuntimeError(
            f"`menciones` no tiene filas de {matcher_version!r}: la vista "
            "quedaria sin ninguna duda. No se escribio nada.")
    jueces = _jueces_de_la_vigente(client, project, dataset)
    sentencias = [
        create_view_sql(project, dataset, con_dudosa=True,
                        matcher_version=matcher_version),
        create_view_vigente_sql(project, dataset, jueces, con_dudosa=True,
                                matcher_version=matcher_version)]
    p6 = _vista_viva(client, project, dataset, VISTA_P6)
    if p6 is not None:
        sentencias.append(create_view_p6_sql(
            project, dataset, matcher_version,
            corte_de_view_query(p6.view_query)))
    if escribir:
        for sql in sentencias:
            client.query(sql).result()
    return sentencias


#: Las cuatro tablas de polaridad, cada una con su DDL y su schema descrito.
#: En un solo lugar para que `crear()`, la migracion y el sincronizador miren
#: la MISMA lista: una tabla que se agrega en uno y se olvida en otro es
#: exactamente como `polaridad_decision` quedo sin descripciones.
def tablas_descritas() -> list[tuple[str, callable, callable]]:
    return [
        (TABLA, create_table_sql, schema_api),
        (TABLA_REVISION, create_revision_sql, revision_schema_api),
        (TABLA_DECISION, create_decision_sql, decision_schema_api),
        (TABLA_BITACORA, create_bitacora_sql, bitacora_schema_api),
    ]


def aplicar_descripciones(client, project: str, dataset: str, tabla: str,
                          schema_api_fn) -> None:
    """Le pega las descripciones a una tabla que ya existe, Y VERIFICA.

    **Un `CREATE TABLE` acepta columnas sin descripcion sin chistar.** No es
    como la vista: ahi las descripciones van DENTRO del DDL y BigQuery rompe
    el `CREATE` si falta una, asi que la guarda es el propio motor. En una
    tabla no hay esa guarda, y el camino que las borra es justamente recrear.
    Paso de verdad: la migracion de `estado` recreo la tabla y se llevo
    puestas las siete descripciones, en silencio y con el `CREATE` en 0.

    Por eso esto **relee de BigQuery despues de escribir** en vez de confiar
    en que el `update_table` salio bien: una migracion que deja la tabla sin
    contrato no termino bien aunque ninguna llamada haya fallado.
    """
    from google.cloud import bigquery
    ref = f"{project}.{dataset}.{tabla}"
    viva = client.get_table(ref)
    viva.schema = [bigquery.SchemaField.from_api_repr(f)
                   for f in schema_api_fn()]
    client.update_table(viva, ["schema"])
    sin = [f.name for f in client.get_table(ref).schema
           if not (f.description or "").strip()]
    if sin:
        raise RuntimeError(
            f"{ref}: quedaron columnas SIN DESCRIPCION despues de "
            f"aplicarlas: {sin}. La descripcion es parte del contrato —la "
            f"gente lee el schema— y una tabla sin ella no esta migrada.")


def crear(client, project: str, dataset: str) -> None:
    for tabla, ddl, schema_fn in tablas_descritas():
        client.query(ddl(project, dataset)).result()
        aplicar_descripciones(client, project, dataset, tabla, schema_fn)
    client.query(create_view_sql(project, dataset)).result()


def escribir(client, project: str, dataset: str, filas: list[dict],
             tabla: str = TABLA) -> int:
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


def anclas_escritas_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    """Anti-join para retomar: qué (ancla, juez) ya está pagado.

    Anti-join y **no marca de agua**: `ancla_id` es un SHA-256 y una fila
    nueva cae en una posición uniformemente aleatoria del orden, así que una
    marca de agua saltaría filas en silencio y reportaría «0 pendientes» —
    que es exactamente como se ve un job terminado.

    **No filtra por `politica_version`.** Un veredicto es función de
    `(ancla, juez, prompt)` y `juez_version` ya lleva las tres adentro, así
    que un veredicto pagado sirve para cualquier conjunto de jueces que lo
    incluya. Cuando sí filtraba, probar un tercer juez distinto volvía a
    llamar a los otros dos —y el MERGE descartaba sus filas en silencio,
    porque `veredicto_id` no cubre la política: se pagaba y no se guardaba.
    """
    return f"""
SELECT ancla_id, juez_version
FROM `{project}.{dataset}.{tabla}`
WHERE run_id = @run
"""
