# Arquitectura — Según la IA

_Cómo encajan las piezas de este repositorio. Las razones empíricas de cada
regla están en [`FUNDAMENTOS.md`](FUNDAMENTOS.md); cómo instalarlo, en
[`INSTALACION.md`](INSTALACION.md); cómo producir una medición propia, en
[`MEDICION.md`](MEDICION.md)._

## 1. Qué contiene el repositorio

Según la IA mide cómo las plataformas de IA generativa (ChatGPT, Gemini,
Claude, Perplexity, Google AI Mode y Copilot) describen marcas chilenas. El
repositorio trae todo lo necesario para repetir la medición y verla:

| pieza | dónde | qué hace |
| :- | :- | :- |
| Captura | `segunlaia/alpha_job.py`, `segunlaia/providers/` | hace la batería de preguntas a cada plataforma y guarda cada respuesta con sus fuentes citadas |
| Puntaje | `segunlaia/scoring/`, `scripts/` | encuentra las marcas en el texto, pide el juicio de polaridad a tres modelos y calcula el índice |
| Zona cualitativa | `segunlaia/cualitativa/` | extrae de cada respuesta lo que las IA dicen de la marca, como citas textuales |
| Panel | `segunlaia/api/panel/` | aplicación FastAPI con una pantalla estática que muestra rankings, fichas de marca y fuentes citadas |
| Paquete de datos | `segunlaia/paquete_de_datos/` | empaqueta una medición en archivos para abrir el panel sin Google Cloud |
| Infraestructura | `infra/`, `despliegue/` | tablas de BigQuery; en `despliegue/`, las imágenes (`Dockerfile.*`), sus builds (`cloudbuild.*.yaml`), el manifiesto del servicio y la configuración de Firestore |
| Universo | `data/` | marcas, categorías y preguntas |

Universo: 726 marcas (677 preguntables y 49 madres que solo agrupan), 59 categorías preguntables más la especial «Grupos o Holdings», 13 reactivos, 3 registros (`base`, `financiero`, `laboral`).

Las preguntas de categoría («¿cuáles son los bancos en Chile?») se hacen tres
veces por plataforma; las de marca, una vez por marca y registro. Esa
repetición es lo que permite medir el ruido del propio índice.

## 2. El flujo: captura → puntaje → panel

```mermaid
flowchart LR
    BAT["data/<br/>marcas, categorías, reactivos"]
    CAP["Captura<br/>segunlaia.alpha_job"]
    RAW["raw_responses<br/>una fila por respuesta"]
    MEN["menciones<br/>scripts/poblar_menciones.py"]
    JUE["jueces de polaridad<br/>scripts/rejuicio_p6.py …"]
    FUE["vista fuentes<br/>scripts/crear_vistas_iniciales.py"]
    IND["índice · dimension_marca<br/>scripts/poblar_indice.py"]
    CUA["zona cualitativa<br/>segunlaia.cualitativa"]
    PAN["panel<br/>segunlaia.api.panel"]
    PAQ["paquete de datos<br/>segunlaia.paquete_de_datos"]

    BAT --> CAP --> RAW
    RAW --> MEN --> JUE --> IND
    RAW --> FUE
    RAW --> CUA
    IND --> PAN
    FUE --> PAN
    CUA --> PAN
    IND --> PAQ
    FUE --> PAQ
    CUA --> PAQ
    PAQ --> PAN
```

1. **Captura.** `segunlaia/alpha_job.py` expande la batería en tareas y las
   ejecuta con reintentos; cada plataforma tiene su vía en
   `segunlaia/providers/`. Cada respuesta se escribe en `raw_responses` con
   un `response_id` determinista, así que relanzar una corrida no duplica ni
   vuelve a pagar. Una **corrida** (`run_id`) es una medición completa en una
   fecha; ninguna consulta se hace sin su `run_id`.
2. **Menciones.** El matcher (`segunlaia/scoring/menciones.py`) recorre el
   texto de cada respuesta buscando el nombre y los alias de cada marca. Una
   fila de `menciones` es un hecho textual: qué alias, en qué respuesta y en
   qué posición. `matcher_version` cambia cuando cambian las reglas o los
   alias, y solo entonces.
3. **Jueces.** Cada mención de una marca en una respuesta de categoría recibe
   un juicio de polaridad de tres modelos distintos, por mayoría. Los juicios
   se guardan contra `(response_id, brand_id, pos_char)`: una mención que
   conserva su posición conserva su juicio.
4. **Índice.** Las dimensiones con puntaje (Visibilidad, Confiabilidad y
   Recomendación espontánea) se calculan por categoría con funciones puras (`segunlaia/scoring/`):
   posición de la marca entre las de su categoría en cada respuesta, puntos
   por tramo, promedio por plataforma y después entre plataformas con los
   pesos por plataforma. `scripts/poblar_indice.py` escribe el resultado en
   `dimension_marca`, que el panel lee.
   El índice completo de las 59 categorías se calcula en segundos.

   **Siete dimensiones en el modelo, tres con puntaje.** El modelo del índice
   declara siete dimensiones (`data/reactivos.alpha.yaml`, sección
   `dimensiones`), y cada reactivo alimenta una. Por eso las filas del índice,
   el paquete de datos y la API llevan `dimensiones_del_indice` = 7: es el
   total del modelo, con el que el panel dice de cuántas dimensiones es la que
   se muestra. Tres tienen puntaje y se publican: Visibilidad, Confiabilidad y
   Recomendación espontánea, que salen de las preguntas de categoría. Las
   otras cuatro (recomendación dirigida, claridad de la oferta, consistencia
   de la ficha y riesgo reputacional) salen de las preguntas de marca y no
   tienen puntaje: lo que esas respuestas dicen de la marca llega a la zona
   cualitativa de la ficha.
5. **Fuentes citadas.** La vista `fuentes` entrega una fila por cita, con la
   URL del sitio real en lugar del redirector de algunas plataformas. El
   panel clasifica cada cita (sitio propio de la marca, de otra marca,
   medios, gobierno, Wikipedia, académico, redes y foros…) al leer.
6. **Zona cualitativa** (opcional). Un extractor lee cada respuesta de nivel
   marca una vez y guarda ítems estructurados con su cita textual. El panel
   los consolida entre plataformas: un tema se publica cuando lo dicen al
   menos dos respuestas de dos plataformas distintas.
7. **Panel.** Lee una medición ya calculada, fijada por un **pin**
   (`RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`, `SUPRESIONES_VERSION`,
   `EXTRACTOR_VERSION`): de BigQuery, con credenciales de Google Cloud, o de
   un paquete de datos en archivos, sin credenciales.

Los pasos que gastan dinero (captura, jueces, extracción) son **secos por
omisión**: muestran qué harían y cuánto costaría, y solo gastan con una
opción explícita.

## 3. Principios

- **Los hechos no dependen de la organización.** Una fila de `menciones` no
  sabe a qué categoría pertenece la marca ni quién es su madre. Cambiar la
  organización del universo no toca los hechos.
- **El índice es una función pura** de los hechos, la organización, la
  fórmula y los pesos. Si se materializa, es una caché regenerable.
- **Las decisiones se anclan al texto.** Atribución y polaridad se guardan
  contra la posición de la mención en la respuesta.
- **Cada cifra viaja con su predicado**: corrida, `matcher_version`, nivel y
  unidad.

## 4. Los datos de `data/`

| archivo | qué es |
| :- | :- |
| `brands.alpha.yaml`, `categories.alpha.yaml`, `reactivos.alpha.yaml` | el universo de la medición: marcas con sus alias y su madre, categorías y la batería de preguntas. Es lo que leen la captura, el matcher y el panel |
| `dominios_oficiales.alpha.yaml`, `lugares_ai_mode.alpha.yaml` | insumos del matcher para las tarjetas de lugar de Google AI Mode |
| `brand_logos.yaml` | de dónde sale el logo de cada marca (los archivos no vienen en el repositorio) |
| `humo/` | una marca y una categoría para una ejecución de prueba de la captura |

Los archivos `*.alpha.yaml` y `segunlaia/alpha_job.py` son lo vigente: el
prefijo `alpha` es histórico, el nombre que tomó la batería cuando reemplazó a
la de la primera prueba. De esa primera prueba quedan `segunlaia/job.py` y
`segunlaia/runner.py`, porque la captura usa de ellos los proveedores por API,
el cliente de BigQuery y el despacho incremental; su universo y su batería no
se publican.

## 5. Lo que no se publica

El repositorio no trae dos piezas de la operación original:

- **El back-office de revisión humana.** Ahí se resolvían los desacuerdos
  entre jueces y las atribuciones dudosas, se editaban alias, categorías y
  madres, se declaraban los sitios y cuentas oficiales de cada marca y se
  moderaba la zona cualitativa. Sin él:
  - la organización del universo sale de los YAML de `data/`, que se editan
    a mano;
  - una mención sin mayoría entre los jueces queda pendiente, y una
    atribución dudosa no cuenta para la marca dudosa. Sin la cola de
    revisión, la decisión humana solo se puede escribir directamente en las
    tablas de decisión (`infra/esquemas/polaridad_decision.json`);
  - las fuentes citadas se muestran sin marcar sitios oficiales si la base
    de Firestore no los tiene, y la zona cualitativa se muestra sin ocultar
    ningún ítem. El panel lo avisa al arrancar.
- **Las operaciones de despliegue**: los disparadores de Cloud Build, la
  promoción de revisiones y la configuración de dominios. El repositorio
  trae lo necesario para construir la imagen del panel y desplegarla en un
  proyecto propio ([`INSTALACION.md`](INSTALACION.md), secciones 8 y 9);
  cómo se automatiza queda a cargo de quien lo instale.

## 6. Verificación

- **Respuestas de ejemplo.** La suite no llama a ningún servicio pago. Las
  respuestas que leen los tests son ejemplos cortos escritos a mano
  (`*.ejemplo.json`), con la forma exacta del payload de cada proveedor; los
  errores y las respuestas vacías son casos armados a mano
  (`*.synthetic.json`). Ninguno es una respuesta de una IA
  (`tests/fixtures/README.md`).
- **Oráculo del índice.** Dos procesos con los mismos hechos, la misma
  organización y la misma fórmula producen el mismo índice, fila por fila.
  Un cambio de fórmula cambia `formula_version`; si el número cambia y el
  rótulo no, es un defecto.
- **Guardias de lenguaje.** Los tests del panel prohíben jerga,
  identificadores de código y cifras escritas en el JavaScript.

## 7. Piezas que no se explican solas

| pieza | qué es y por qué está |
| :- | :- |
| `segunlaia/job.py`, `segunlaia/runner.py` | el punto de entrada y la orquestación de la captura de la primera prueba. La captura vigente (`alpha_job.py`) importa de ellos la construcción de los proveedores por API y el despacho incremental con reintentos; por eso siguen en el repositorio |
| `segunlaia/api/maqueta/` | el universo declarado de la medición: las seis superficies (`universe.py`), cuántas repeticiones se pidieron por nivel (`n_runs.yaml`), qué parte del universo se le pidió a cada superficie (`alcance_superficies.yaml`) y las fechas de corte de entrenamiento de cada modelo. No es un servicio: lo leen el panel y los tests para distinguir un dato omitido a propósito de uno faltante |
| `scripts/ddl/` | los cambios de esquema de BigQuery posteriores a la creación de las tablas. Los `.sql` con fecha son la sentencia de cada cambio; los `generar_*.py` producen esas sentencias desde el código, para que el SQL y el Python no se desvíen. Ninguno ejecuta nada por omisión |
| `entregables/polaridad-tasas.json` | los tokens de entrada y salida por respuesta medidos para cada modelo juez. `scripts/polaridad_piloto.py` y `scripts/recomendacion_jueces.py` lo leen para estimar el costo de un juicio antes de gastar |
| `tests/**/mutacion_*.py` | arneses de mutación: cada uno introduce a propósito un defecto conocido en el código (un mutante), corre los tests que deberían detectarlo y restaura el archivo. Sirven para comprobar que los tests miran lo que dicen mirar. Se corren a mano (por ejemplo, `python tests/scoring/mutacion_holding_madre.py`); la suite solo comprueba que respetan su modo de solo lectura |

## 8. Glosario

Los nombres y comentarios del código conservan siglas del equipo que
construyó el sistema. No se renombraron; esta tabla las hace legibles.

| término | qué es |
| :- | :- |
| `D` y un número | casi siempre, una decisión de diseño numerada. El registro de esas decisiones no se publica; el comentario que la cita explica lo que decide. Junto al nombre de una dimensión, el número es el de la dimensión en el modelo del índice (1 a 7) |
| `C` y un número | un contrato interno entre módulos: qué escribe una pieza y qué lee la siguiente (columnas, esquemas, el formato de los errores de la API). Los documentos de contratos no se publican; el código y `infra/esquemas/` son su versión vigente |
| `T1` a `T4` | los frentes de trabajo del equipo que construyó el sistema, cada uno dueño de una parte del código. En los comentarios aparecen `T1` (captura), `T2` (puntaje y API) y `T3` (la pantalla): «del lado de T1» indica qué frente escribió o mantiene una pieza |
| etiqueta de un mutante | en los arneses `mutacion_*.py`, cada mutante lleva una etiqueta corta (`T3`, `F1`, `A1`…) que solo lo identifica dentro de su arnés |
| `P1` a `P7` | las siete preguntas de la batería de la primera prueba (`P1` y `P2` de categoría, `P3` a `P7` de marca). La batería vigente usa reactivos numerados |
| jueces `P6` | otra cosa que `P6` de la primera prueba: la versión de las instrucciones de los jueces de 1.2, 1.3 y 1.4 que se adoptó, la sexta de las que se probaron contra etiquetas de analistas. Es la que usan las fórmulas publicadas (`juez_version_p6`, `scripts/rejuicio_p6.py`) |
| `A0` a `A3`, `A2b` | las variantes de pregunta de un experimento anterior sobre la audiencia. Quedan como columna `arm` de `raw_responses`, nula fuera de ese experimento |
| `R1`, `R2` | las reglas con que el matcher acepta o rechaza una aparición de un alias (`scoring/menciones.py`) |
| escenario `A` a `E` | un juego de pesos por plataforma (`scoring/pesos.py`). El vigente es `E` |
| operador | la persona que corre los pasos que gastan dinero o escriben en BigQuery. Los scripts son secos por omisión y solo ejecutan cuando el operador lo pide con una opción explícita |
| `alpha`, `beta` | `alpha` es el prefijo histórico de la batería y del universo vigentes (`*.alpha.yaml`). En un `run_id`, `alpha-v1-…` y `beta-v1-…` son las corridas de septiembre y de noviembre de 2026 |
| superficie | una plataforma junto con la vía por la que se le pregunta: el par (`platform`, `method`). Cinco van por API; Copilot, por un servicio que lo consulta como lo haría una persona (`scraped`) |
| reactivo | una pregunta de la batería, numerada por bloque (1.1 a 5.2) y declarada en `data/reactivos.alpha.yaml` |
| registro | la variante de vocabulario con que se hace una pregunta de marca: `base`, `financiero` o `laboral` |
| pin | los rótulos que fijan qué medición sirve el panel (`RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`, `SUPRESIONES_VERSION`, `EXTRACTOR_VERSION`) |
