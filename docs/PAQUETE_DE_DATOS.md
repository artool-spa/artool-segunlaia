# Paquete de datos publicados

Esquema versión **1.0**.

El paquete trae los datos de una medición, listos para levantar el panel sin
conexión a ninguna base de datos y para analizarlos en una planilla, R o
pandas. Trae los puntajes de las tres dimensiones, su apertura por superficie,
las fuentes citadas ya clasificadas (agregadas para el panel y, para
análisis, una por una con su URL), las preguntas y la zona cualitativa de cada
marca con
las citas que el panel muestra.

Trae lo mismo que muestra el panel publicado, con sus mismas reglas: los
rubros publicados, sin las marcas que el sitio no muestra, y las fuentes
clasificadas como las clasifica el sitio. **Trae los valores tal como los
muestra el sitio y no depende del código de quien lo carga**: los puestos, el
total de marcas de cada rubro, los grupos de marcas y los resúmenes de la
lista de rubros van ya calculados.

**Trae las respuestas de las IA en fragmentos citados**: los fragmentos
textuales que el panel muestra en la zona cualitativa, y las fuentes que cada
IA citó (su URL y su clasificación). En una respuesta corta, esos fragmentos
pueden cubrir casi todo su texto; cuánto, lo mide y lo declara la guardia de
cobertura (ver «guardia_cobertura»). Un panel levantado con un paquete
funciona con la bandera `con_respuestas` en falso: no ofrece la lectura de
cada respuesta como texto corrido (ver «La bandera `con_respuestas`»).

El validador está en `segunlaia/paquete_de_datos/esquema.py`:

```sh
python -m segunlaia.paquete_de_datos.esquema <carpeta-del-paquete>
```

El exportador escribe un paquete a partir de una medición propia en
BigQuery (solo lectura; credenciales por omisión de Google Cloud):

```sh
python -m segunlaia.paquete_de_datos.exportar \
  --proyecto <proyecto> --dataset <dataset> \
  --run-id <corrida> --matcher <matcher_version> --escenario <escenario> \
  --supresiones <supresiones_version> \
  --sin-ocultas-adicionales \
  --destino <carpeta-vacía>
```

`--sin-ocultas-adicionales` dice que el sitio no oculta marcas fuera de las
que ya oculta el código; si oculta otras, se nombra cada una con
`--ocultar <rubro>:<marca>` en su lugar. Una de las dos es obligatoria.
Con `--seco` solo estima los bytes de cada consulta, sin leer datos; con
`--sin-firestore` no lee la lista de rubros publicados, los sitios oficiales
ni las decisiones de moderación (el manifiesto lo declara en `moderacion`).

El paquete se publica fuera del repositorio, como archivo de una versión o en
un bucket. Dentro del repositorio solo está el paquete de muestra,
`tests/fixtures/paquete_muestra/`: un rubro y dos marcas ficticias con datos
inventados.

### Dónde se descarga el paquete de noviembre de 2026

El paquete de la medición de noviembre de 2026 (20 rubros) es el adjunto
`segunlaia-paquete-2026-11.zip` de la versión de datos `datos-2026-11` del
repositorio en GitHub. Se descarga con la CLI de GitHub (`gh`), desde la raíz
del repositorio:

```sh
gh release download datos-2026-11 --repo artool-spa/artool-segunlaia \
  --pattern segunlaia-paquete-2026-11.zip --dir .
unzip segunlaia-paquete-2026-11.zip          # crea paquete-datos-2026-11/
python -m segunlaia.paquete_de_datos.esquema paquete-datos-2026-11
```

El adjunto también se puede descargar desde la sección Releases del
repositorio en GitHub
(<https://github.com/artool-spa/artool-segunlaia/releases/tag/datos-2026-11>). Es un ejemplo para probar el panel, no una medición
actualizada; como todo paquete, trae las respuestas en fragmentos citados. Los logos no vienen en el paquete: se
restauran con `scripts/logos/descargar_catalogo.py` (ver
`scripts/logos/README.md`).

## Estructura

```
<paquete>/
  LEAME.md
  LICENCIA.md
  manifiesto.json
  medicion.json
  visibilidad.json
  confiabilidad.json
  recomendacion.json
  comunes/fuentes.json
  comunes/oficiales.json
  comunes/preguntas_conviene.json
  comunes/preguntas.json
  comunes/grupos.json
  comunes/redirecciones.json
  cualitativa/<brand_id>.json      (una por marca con zona cualitativa)
  csv/puntajes.csv
  csv/superficies.csv
  csv/apertura.csv
  csv/sin_menciones.csv
  csv/conteos.csv
  csv/fuentes.csv
  csv/oficiales.csv
  csv/preguntas_conviene.csv
  csv/fuentes_detalle.csv
  csv/preguntas.csv
  csv/temas.csv
  csv/citas.csv
  csv/ficha.csv
```

- **JSON es el formato canónico.** Los CSV son su espejo: se derivan de los
  JSON con una sola función (`tablas_csv`) y el validador exige que coincidan
  byte a byte.
- **Una excepción: `csv/fuentes_detalle.csv`** no tiene JSON. Es la forma
  canónica de esa tabla (ver «El detalle de fuentes»). Con los datos de una
  medición completa pesa unos 28 MB; en JSON pesaría unos 68 MB.
- `comunes/grupos.json` y `comunes/redirecciones.json` no tienen espejo CSV
  (tampoco `manifiesto.json` ni `medicion.json`).
- `visibilidad.json` es obligatorio. `confiabilidad.json` y
  `recomendacion.json` están si `manifiesto.json` los declara en
  `dimensiones`.
- Una marca sin zona cualitativa no tiene archivo en `cualitativa/`; el panel
  responde `null` para ella.
- `LEAME.md` dice qué es el paquete, su licencia, la atribución sugerida y
  dónde está este formato; `LICENCIA.md` trae la licencia de los datos. Son
  textos fijos (`TEXTOS_DEL_PAQUETE` en `esquema.py`), declarados en el
  manifiesto como los demás archivos. Un paquete anterior que no los trae
  sigue siendo válido.
- No puede haber otros archivos: un archivo que no figura en
  `manifiesto.json` invalida el paquete.
- `python -m segunlaia.paquete_de_datos.reescribir <paquete> <carpeta-vacía>`
  rehace un paquete existente con el formato vigente, sin leer BigQuery: los
  mismos datos, con los textos y el percentil con dos decimales.

## Convenciones

- **Tipos.** `texto`, `entero`, `número` (entero o decimal), `booleano`,
  `lista`, `objeto`. «Nulable» significa que el valor puede ser `null`. Una
  clave marcada como obligatoria siempre está, aunque su valor sea `null`.
- **Identificadores.** `brand_id` y `category_id` son minúsculas, dígitos y
  guiones (`^[a-z0-9]+(?:[-_][a-z0-9]+)*$`).
- **Plataformas** (las seis superficies): `chatgpt`, `claude`, `gemini`,
  `google_ai_mode`, `perplexity`, `copilot`.
- **Porcentajes** de 0 a 100. **Puntajes** de −100 a 100. **Fracciones** (la
  cobertura) de 0 a 1.
- **Fechas** en ISO 8601 (`2026-01-15` o `2026-01-15T12:00:00+00:00`).
- **Clave compuesta** `"<brand_id>|<category_id>"`: los datos de una marca en
  un rubro. Una marca puede estar en más de un rubro.
- **Escritura de JSON:** UTF-8 sin escapar acentos, claves ordenadas,
  sangría 1 y salto de línea final (`json_canonico`). Dos exportaciones de
  los mismos datos dan los mismos bytes.
- **Lista blanca estricta.** Cualquier clave o columna que no esté en este
  documento invalida el paquete.

## Licencia de los datos

Los datos de los paquetes publicados (los adjuntos de las versiones de datos,
como `segunlaia-paquete-2026-11.zip`) están bajo la licencia
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/deed.es):
se pueden usar, redistribuir y adaptar con fines no comerciales, con
atribución. El código del repositorio, la documentación, `data/` y el paquete
ficticio de los tests siguen bajo MIT (`LICENSE`). La atribución sugerida y
qué cubre cada licencia están en [`LICENSE-DATOS.md`](../LICENSE-DATOS.md).

## manifiesto.json

| Clave | Tipo | Qué es |
|---|---|---|
| `esquema_version` | texto | `"1.0"` |
| `generado_at` | fecha | Cuándo se generó el paquete |
| `pin` | objeto | La medición exacta: `run_id`, `matcher_version`, `escenario_pesos`, `supresiones_version`, `confianza_umbral`, `extractor_version` (todos texto) |
| `rubros` | lista de objetos | Los rubros que el sitio publica: `{category_id, nombre, puntaje_medio, puntaje_max, marcas_en_cero}` (ver «Resumen de cada rubro»). Son exactamente los rubros de `visibilidad.json`; un rubro que el sitio no muestra no va en el paquete |
| `universo` | objeto | `{marcas, rubros}` (enteros): las marcas con al menos un rubro preguntable en la configuración de la medición y los rubros preguntables distintos entre ellas. Es la línea «Medimos N marcas en M rubros» del sitio, y cuenta la medición completa, no solo lo publicado. El panel abierto con un paquete no la usa: su portada cuenta las marcas y los rubros que el paquete trae |
| `moderacion` | objeto | `{decisiones, oficiales}` (booleanos): si al exportar se leyeron las decisiones del administrador sobre la zona cualitativa y los sitios y cuentas oficiales. En falso, la zona cualitativa va sin decisiones aplicadas, o `oficiales.json` va vacío y las fuentes sin `corp_propia` por oficial |
| `dimensiones` | lista de texto | Los archivos de dimensión presentes: `visibilidad` y, si están, `confiabilidad` y `recomendacion` |
| `con_respuestas` | booleano | Siempre `false` |
| `archivos` | objeto | Por cada archivo del paquete salvo el manifiesto, su ruta relativa → `{sha256, bytes}`. `sha256` en hexadecimal (64 caracteres) sobre los bytes del archivo |
| `guardia_cobertura` | objeto | El resultado de la guardia de cobertura (ver abajo) |

### Resumen de cada rubro

`puntaje_medio` (número), `puntaje_max` (número) y `marcas_en_cero` (entero)
resumen la Visibilidad de cada rubro: el promedio del puntaje redondeado a un
decimal, el máximo y cuántas marcas tienen puntaje 0. Se calculan sobre las
marcas **con** menciones del rubro en la medición, también las ocultas por
decisión. Las marcas sin menciones no cuentan: su puntaje va vacío, no en 0.

### guardia_cobertura

La guardia mide cuánto de cada respuesta se puede reconstruir con las citas
del paquete. Para cada respuesta que aporta al menos una cita: la unión de los
tramos que ocupan sus citas publicadas dentro del texto de la respuesta,
dividida por el largo de la respuesta.

| Clave | Tipo | Qué es |
|---|---|---|
| `umbral_bloqueo` | fracción | Por omisión `1.0`: la guardia solo informa. Configurable al exportar |
| `respuestas_medidas` | entero | Respuestas con al menos una cita publicada |
| `promedio` | fracción | Cobertura media |
| `p95` | fracción | Percentil 95 |
| `maximo` | fracción | La respuesta más cubierta |
| `respuestas_sobre_umbral` | entero | Siempre `0` en un paquete válido |
| `respuestas_sobre_75` | entero | Cuántas respuestas superan el 75 % de cobertura. Es solo una cifra: no bloquea ni identifica respuestas |
| `resultado` | texto | `"ok"` |

- Con el umbral por omisión (1) la guardia **solo informa** la distribución
  (`promedio`, `p95`, `maximo` y `respuestas_sobre_75`): no bloquea nada.
- Bloquea solo si quien exporta fija un umbral menor que 1. Entonces, si
  alguna respuesta lo supera, el exportador **no escribe el paquete** y lista
  las respuestas que lo superan. No recorta citas por su cuenta.
- El validador rechaza un manifiesto con `maximo` sobre `umbral_bloqueo`. Si
  se le pasa un umbral más estricto (`validar_paquete(..., umbral_cobertura=)`)
  usa el menor de los dos.

Cuando el paquete es válido, el validador termina con una línea como esta:

```
paquete válido: esquema 1.0, 20 rubros, 228 archivos; cobertura máxima de las citas sobre una respuesta: 99.3% (dato informativo)
```

La cifra es `maximo`: la mayor parte del texto de una misma respuesta que
cubren sus citas publicadas. Con el umbral por omisión (100 %) es un dato
informativo y ninguna cobertura invalida el paquete; si quien exporta fijó un
umbral menor, la línea lo muestra en su lugar («umbral de bloqueo: …»). Una
cobertura máxima alta suele ser una respuesta corta de la que se publican
pocas citas.

En el paquete de noviembre de 2026 (`manifiesto.json` del adjunto de la
versión `datos-2026-11`): 7.091 respuestas medidas, cobertura media 16,5 %,
p95 39,1 %, máximo 99,3 % y 22 respuestas sobre el 75 %, con
`umbral_bloqueo` 1.

## medicion.json

| Clave | Tipo | Qué es |
|---|---|---|
| `formula_version` | objeto | Valor de `dimension` → versión de su fórmula (texto) |
| `calculado_at` | fecha, nulable | Cuándo se calcularon los puntajes |
| `captura_desde`, `captura_hasta` | fecha | Primera y última captura de respuestas |
| `plataformas` | lista de objetos | `{plataforma, nombre, modelo}`; `modelo` es nulable (no todas las superficies informan su modelo) |

## Archivos de dimensión

`visibilidad.json`, `confiabilidad.json` y `recomendacion.json`. Cada uno es
un objeto con la forma que lee el almacén estático del panel. La columna
`dimension` de sus filas vale, según el archivo:

| Archivo | `dimension` |
|---|---|
| `visibilidad.json` | `visibilidad` |
| `confiabilidad.json` | `confiabilidad` |
| `recomendacion.json` | `recomendacion_espontanea` |

| Clave | Tipo | En | Qué es |
|---|---|---|---|
| `puntajes` | lista de filas de puntaje | todos | Una fila por marca y rubro |
| `superficies` | objeto `"<brand_id>\|<category_id>"` → lista de filas de superficie | todos | La apertura por superficie |
| `sin_menciones` | lista de pares `[category_id, brand_id]` | todos | Marcas que ninguna respuesta de la dimensión nombró. Puede ser `[]` |
| `apertura` | objeto `"<brand_id>\|<category_id>"` → lista de filas de apertura | solo visibilidad | Apariciones por superficie y pregunta |
| `conteo_confiabilidad` | objeto `"<brand_id>\|<category_id>"` → conteo | solo confiabilidad | Menciones a favor, neutras, mixtas, en contra y pendientes |
| `conteo_recomendacion` | ídem | solo recomendación | ídem |

Toda clave compuesta de `superficies`, `apertura` y los conteos tiene su fila
en `puntajes` del mismo archivo.

**Fila de puntaje**

| Clave | Tipo |
|---|---|
| `dimension` | texto (ver tabla) |
| `brand_id`, `category_id` | identificador |
| `nombre` | texto |
| `categoria_marcas` | entero ≥ 1: marcas del rubro **como lo publica el sitio**: descontadas las marcas ocultas por decisión (que no vienen en el paquete). Las marcas sin menciones sí cuentan: vienen con sus filas, y quien carga el paquete no resta nada |
| `dimensiones_del_indice` | entero |
| `puntaje` | número de −100 a 100, nulable: **vacío significa «sin menciones»** (ver abajo) |
| `posicion_categoria` | entero ≥ 1, nulable: el puesto **publicado** |
| `empatada_con` | lista de `brand_id`: con quiénes comparte el puesto publicado |
| `percentil_en_categoria` | porcentaje con dos decimales, nulable: el percentil publicado |
| `respuestas` | entero |
| `presencia` | porcentaje, nulable |
| `prominencia` | número, nulable (ver abajo) |
| `calculado_at` | fecha, nulable |

**Puntaje vacío: sin menciones.** Una marca que ninguna respuesta de la
dimensión nombró (está en `sin_menciones`) lleva el `puntaje` en `null` en el
JSON y la celda vacía en el CSV, y lo mismo el `puntaje` de cada una de sus
filas de superficie. No lleva 0 porque en la escala el 0 significa balance o
tono neutro: una marca nombrada con menciones neutras o equilibradas tiene
puntaje 0, y su fila sí va con puntaje y puesto. Al promediar una columna de
puntajes, las celdas vacías se excluyen; el panel muestra esas marcas como
«ND» o «Sin menciones», al final de la lista. El validador exige que el
puntaje vaya vacío exactamente en las marcas de `sin_menciones`.

**Puesto, empate y percentil publicados.** Se calculan entre las marcas
**con** menciones del rubro en esa dimensión, con la regla del sitio
(`puestos_publicados`): puesto estricto sobre el puntaje redondeado a 4
decimales (solo los idénticos comparten puesto y el siguiente salta: 1, 1, 3)
y percentil de Hazen con el rango medio de los idénticos. Una marca de
`sin_menciones` va con `posicion_categoria` y `percentil_en_categoria` en
`null` y `empatada_con` vacía. El validador lo comprueba fila por fila. No
son los que guarda la tabla de la medición, que cuentan a todas las marcas.

**Presencia.** Porcentaje de las respuestas en que la marca aparece en un
tramo que cuenta como visto. En la tabla de tramos vigente, una mención que
queda más allá de los primeros 1.000 caracteres (lo que cabe en la pantalla
de un teléfono) y fuera de los tres primeros puestos suma puntos, pero no
presencia; la tabla y su razón están en `docs/FUNDAMENTOS.md` §4.

**Prominencia.** Es `puntaje / presencia × 100`: hereda el signo del puntaje
(negativa en Confiabilidad o Recomendación con puntaje negativo), no tiene
cota superior y **no es un porcentaje**: puede pasar de 100 y aun de 1.000,
porque las menciones sin presencia suman al puntaje y no al denominador. Con la medición de noviembre de 2026,
a modo de ejemplo: de 43,8 a 1.425,7 en Visibilidad, de −1.186,4 a 1.087,1 en
Confiabilidad y de −100 a 1.055,7 en Recomendación; por superficie, de −120 a
140.

**Fila de superficie:** `plataforma`; `peso` (número ≥ 0); `peso_es_juicio`
(booleano); `puntaje` (número, nulable: vacío en las marcas sin menciones y en
una plataforma sin dato); `respuestas` (entero); `presencia`
(porcentaje, nulable) y `prominencia` (número, nulable, como en la fila de
puntaje).

**Fila de apertura:** `plataforma`; `reactivo_id` (texto, la pregunta);
`respuestas` y `apariciones` (entero).

**Conteo:** `a_favor`, `neutras`, `mixtas`, `en_contra`, `pendientes`
(entero).

## comunes/

**`fuentes.json`**: objeto `brand_id` → lista de filas. Son las citas a
fuentes de las respuestas sobre la marca, **ya clasificadas**, de las seis
superficies. Es lo que usa el panel. No trae URL ni título de página: la
clasificación se hizo al exportar. Es exactamente la agregación de
`csv/fuentes_detalle.csv` (ver abajo).

| Clave | Tipo | Qué es |
|---|---|---|
| `plataforma` | plataforma | |
| `dominio` | texto, nulable | Dominio citado. `null` si la cita no lo tiene; cuenta para el reparto por tipo y no para la lista de dominios |
| `categoria` | texto | `corp_propia`, `corp_terceros`, `main`, `esp`, `gob`, `acad`, `wiki`, `dir`, `ugc` u `otro`: la misma clasificación que muestra el panel publicado |
| `oficial_marca` | `brand_id`, nulable | Solo con `corp_propia`: la marca (la misma o una de su grupo) dueña del sitio o la cuenta oficial |
| `oficial_tipo` | texto, nulable | `sitio` o `red` |
| `oficial_clave` | texto, nulable | El sitio (`marca.cl`) o la cuenta (`red:cuenta`) |
| `citas` | entero ≥ 1 | Citas con esa combinación |

Una fila por combinación distinta de (plataforma, dominio, categoría,
oficial). Las tres claves `oficial_*` son `null` a la vez o tienen valor a la
vez, y solo tienen valor con `corp_propia`.

### El detalle de fuentes: `csv/fuentes_detalle.csv`

Una fila por cada fuente citada en cada respuesta de la medición, de las seis
superficies, en las preguntas sobre una marca (`nivel: marca`) y en las
preguntas sobre un rubro (`nivel: categoria`). Existe **solo como CSV**: no
hay `comunes/fuentes_detalle.json`, y el manifiesto lista el CSV con su
sha256 como a cualquier otro archivo.

**Es para análisis. El panel no lo lee:** funciona con `comunes/fuentes.json`,
y el cargador del panel no debe abrir este archivo.

| Columna | Tipo | Qué es |
|---|---|---|
| `respuesta_ref` | texto | Identificador de la respuesta dentro del paquete: `r` y 16 caracteres hexadecimales. Agrupa las fuentes de una misma respuesta |
| `nivel` | texto | `marca` o `categoria` |
| `brand_id` | identificador, nulable | La marca de la pregunta; `null` en nivel `categoria` |
| `category_id` | identificador, nulable | El rubro de la pregunta; `null` en nivel `marca` (una pregunta sobre una marca no es de un rubro) |
| `plataforma` | plataforma | |
| `reactivo_id` | texto | La pregunta de la batería (`2.1`, `4.1`, …) |
| `registro` | texto | `base`, `financiero` o `laboral` |
| `pregunta_id` | texto | La fila de `preguntas.json` |
| `repeticion` | entero ≥ 1 | Número de repetición de la misma pregunta en la misma superficie |
| `orden` | entero, nulable | Posición de la fuente dentro de la respuesta, tal como la entregó la superficie |
| `url` | texto, nulable | La URL final del sitio citado. Cuando la superficie entrega un enlace de redirección (Gemini, AI Mode), es la URL resuelta, nunca el redirector |
| `estado_url` | texto | `no_requeria` (la URL ya era la del sitio), `resuelta` (venía envuelta y se resolvió) o `pendiente` (venía envuelta y no se resolvió). `url` es `null` si y solo si es `pendiente` |
| `dominio` | texto, nulable | Dominio del sitio citado, sin `www.`. Con `url` pendiente puede venir del ícono de la fuente |
| `categoria`, `oficial_marca`, `oficial_tipo`, `oficial_clave` | | Como en `fuentes.json`. En nivel `categoria` no hay marca propia: `oficial_*` es siempre `null` |

- `respuesta_ref` es estable dentro de un paquete y no se puede derivar del
  identificador interno de la respuesta: es un HMAC-SHA256 con una sal
  secreta, nueva en cada paquete (`respuesta_ref`). No sirve para cruzar dos
  paquetes.
- Una `respuesta_ref` tiene una sola pregunta, plataforma y repetición.
- Las citas de la zona cualitativa **no** llevan `respuesta_ref`. Solo el
  detalle de fuentes agrupa por respuesta, con este identificador opaco; el
  paquete no vincula ningún texto de una respuesta con la respuesta de donde
  sale.

**Tipos en el CSV** (`leer_csv_canonico`, la inversa de `celda`):

- un campo vacío es `null`. Ninguna columna de texto admite texto vacío, así
  que el vacío no es ambiguo;
- `repeticion` y `orden` son enteros, escritos en dígitos decimales sin signo
  ni separador de miles;
- las demás columnas son texto;
- el archivo debe estar escrito exactamente como lo escribe `texto_csv`
  (`escribir_paquete` lo usa); el validador lo relee, lo reescribe y compara
  byte a byte.

**Cómo se reconstruye `fuentes.json` desde el detalle** (`reconstruir_fuentes`):
tomar las filas de nivel `marca`, agrupar por `brand_id` y por (`plataforma`,
`dominio`, `categoria`, `oficial_marca`, `oficial_tipo`, `oficial_clave`), y
contar filas en `citas`. Dentro de cada marca, ordenar por `citas`
descendente y luego por esas seis claves, con los nulos primero. El
validador exige que `fuentes.json` sea exactamente ese resultado.

**`preguntas.json`**: lista de las preguntas de la medición sobre las marcas
y rubros del paquete, con su texto exacto.

| Clave | Tipo | Qué es |
|---|---|---|
| `pregunta_id` | texto | `<nivel>:<brand_id o category_id>:<reactivo_id>-<registro>` (`id_de_pregunta`) |
| `nivel` | texto | `marca` o `categoria` |
| `brand_id`, `category_id` | identificador, nulable | Como en el detalle |
| `reactivo_id`, `registro` | texto | |
| `texto` | texto | La pregunta tal como se envió, con el nombre de la marca o del rubro |

Cada `pregunta_id` tiene un solo texto. La plantilla de cada pregunta, con
sus variantes, está en `data/reactivos.alpha.yaml`.

**`oficiales.json`**: lista de `{brand_id, tipo, clave}`: los sitios (`tipo:
sitio`) y cuentas (`tipo: red`, clave `red:cuenta`) oficiales registrados de
cada marca del paquete y de cada miembro de su grupo (ver `grupos.json`),
también si ese miembro no está en el paquete: el sitio los muestra en las
fuentes de la marca.

**`grupos.json`**: la pertenencia a grupos tal como la usa el sitio en las
fuentes de una marca. Quien carga el paquete la usa en vez de su propia
configuración de marcas.

| Clave | Tipo | Qué es |
|---|---|---|
| `del_grupo` | objeto `brand_id` → lista de `brand_id` | Para cada marca del paquete con grupo, las demás marcas de su grupo: su madre directa, sus hermanas y sus hijas directas |
| `nombres` | objeto `brand_id` → texto | El nombre en pantalla, como lo muestran las fuentes del sitio, de cada marca del paquete y de cada miembro de un grupo |
| `sin_oficiales` | lista de `brand_id` | Los miembros sin ningún sitio ni cuenta oficial |

De un miembro que no está en el paquete solo se publica su nombre y sus
oficiales. Todo miembro tiene oficiales en `oficiales.json` o figura en
`sin_oficiales`.

**`redirecciones.json`**: objeto `brand_id` → `category_id`. Las marcas
ocultas por decisión que no tienen ninguna fila visible, con el rubro del paquete
al que el sitio lleva su enlace directo. De esas marcas no va ningún otro
dato, salvo que sea miembro del grupo de una marca del paquete: entonces va,
como de cualquier miembro, su nombre y sus oficiales, porque el sitio los
muestra en las fuentes de esa marca.

**`preguntas_conviene.json`**: objeto `brand_id` → objeto `registro` →
lista de textos: la pregunta exacta de «¿Conviene?» que se envió a las IA.
`registro` es `base`, `financiero` o `laboral`.

## cualitativa/<brand_id>.json

La zona cualitativa de la ficha de una marca, **lista para la pantalla**: la
salida pública del panel con las decisiones de moderación ya aplicadas, pasada
por `depurar_cualitativa`. El panel la sirve tal cual.

Se obtiene así:

1. `ficha_para_pantalla(respuestas, ítems, grupo, es_de_la_organizacion=False,
   decisiones=<las vigentes>, mirada=..., preguntas=...)`;
2. `depurar_cualitativa(salida)`, que:
   - deja solo `brand_id`, `publica`, `nombres_de_superficie` y
     `nombres_de_perfil`;
   - borra en todo nivel `response_id`, `response_ids`, `pos_char` y
     `largo`;
   - quita de cada canal de la ficha según las IA las listas `telefonos` y
     `correos`, y de `otros` los valores que parecen un teléfono o un correo.

**Raíz:** `brand_id` (igual al nombre del archivo); `publica`;
`nombres_de_superficie` (plataforma → nombre en pantalla);
`nombres_de_perfil` (registro → nombre en pantalla).

**Cita** (la de un grupo o la de un punto de atributos): `texto`, `platform`,
`superficie` (nombre en pantalla), `reactivo` (la pregunta), `con_fuente`
(booleano). Es literal de la respuesta y no lleva ninguna referencia a ella.

**Conteos de un grupo:** `n`, `m`, `n_ia`, `m_ia` (entero); `superficies`
(lista de plataformas); `publicable`, `atenuado` (booleano).

**`publica`**

| Clave | Forma |
|---|---|
| `como_te_describen` | objeto registro → bloque, nulable. Bloque: `superficies` (lista de `{platform, superficie, primera_oracion, con_fuente}`, la primera oración de cada IA) y `que_es`, `de_quien_es`, `que_ofrece` (listas de filas de descripción) |
| `conviene` | nulable. `{texto, lentes}`; cada lente: `id` (registro), `lente`, `pregunta` (nulable), `nombre`, `definicion`, `m_ia`, `veredictos`, `posturas`, `columnas` |
| `atributos_y_defectos_bajada` | texto |
| `atributos_y_defectos` | lista de filas de atributo (solo las que pasan el umbral de pantalla) |
| `atributos_y_defectos_vacios` | `{fortalezas, defectos}`, cada uno texto nulable |
| `ficha_segun_ias` | ver abajo |

- **Fila de descripción:** `fila_id`, `valor`, `clave`, los conteos y `cita`
  (nulable).
- **Veredicto** (de una lente): `platform`, `superficie`, `postura`
  (`favorable`, `depende` o `desfavorable`), `postura_nombre`, `valor`,
  `cita` (texto literal) y `con_fuente`.
- **Postura:** `{postura, nombre, n}`.
- **Columna:** `clave` (`a_favor`, `en_contra` o `saber_antes`), `nombre` y
  `filas`.
- **Fila de «¿Conviene?»:** `fila_id`, `tema`, `tema_libre` (nulable),
  `tema_nombre`, `valor`, los conteos, `una_ia_sin_fuente` y `cita`
  (nulable).
- **Fila de atributo:** `fila_id`, `tema`, `tema_libre` (nulable),
  `tema_nombre`, `signo` (`+` o `-`), los conteos, `con_fuente`,
  `una_ia_sin_fuente`, `n_mas`, `n_menos`, `cita` (nulable) y `respuestas`:
  un punto por respuesta que sostiene el tema, `{signo, platform, superficie,
  cita}`.
- `tema_libre` solo existe en las filas que se muestran.

**`ficha_segun_ias`**

| Clave | Forma |
|---|---|
| `campos` | lista de campos: `fundacion`, `controlador`, `gerente_general`, `productos`, `tamano`, `sitio_web` |
| `matriz` | campo → plataforma → `{valor}` |
| `consenso` | campo → texto, nulable |
| `consenso_n` | campo → `[n, de]` |
| `canales` | plataforma → `{sitio, otros}`: `sitio` texto nulable, `otros` lista de textos |
| `ficha_oficial_verificada` | booleano |
| `nombres_de_campo` | campo → nombre en pantalla |

Los nombres de ejecutivos, controladores y dueños (`gerente_general`,
`controlador`) **sí** van. Los teléfonos y correos **no**: en la extracción
son los ítems de la sección `ficha` con `campo` igual a `telefono` o
`correo`, y en la salida consolidada son las listas `canales.<plataforma>.telefonos`
y `canales.<plataforma>.correos`. El validador rechaza esas claves, cualquier
correo en `ficha_segun_ias` y cualquier teléfono en `canales`.

## Espejo CSV

UTF-8 sin BOM, separador coma, comillas solo cuando hacen falta, fin de línea
`\n`, encabezado en la primera fila. Un valor nulo es un campo vacío; un
booleano, `true` o `false`; una lista, sus elementos unidos con `;`.

| Archivo | Una fila por |
|---|---|
| `puntajes.csv` | fila de puntaje de las dimensiones presentes |
| `superficies.csv` | superficie de una marca en un rubro y una dimensión |
| `apertura.csv` | superficie y pregunta de una marca en un rubro (visibilidad) |
| `sin_menciones.csv` | marca sin menciones en una dimensión |
| `conteos.csv` | conteo de una marca en un rubro (confiabilidad y recomendación) |
| `fuentes.csv` | fila de `comunes/fuentes.json` |
| `oficiales.csv` | sitio o cuenta oficial |
| `preguntas_conviene.csv` | texto de pregunta de «¿Conviene?» |
| `preguntas.csv` | pregunta de `comunes/preguntas.json` |
| `fuentes_detalle.csv` | fuente citada en una respuesta |
| `temas.csv` | fila mostrada de la zona cualitativa: descripción, «¿Conviene?» o atributo |
| `citas.csv` | cita mostrada en la zona cualitativa |
| `ficha.csv` | celda de la matriz o canal de la ficha según las IA |

Columnas, en este orden exacto:

- `puntajes.csv` — columnas: dimension,brand_id,nombre,category_id,categoria_marcas,dimensiones_del_indice,puntaje,posicion_categoria,empatada_con,percentil_en_categoria,respuestas,presencia,prominencia,calculado_at
- `superficies.csv` — columnas: dimension,brand_id,category_id,plataforma,peso,peso_es_juicio,puntaje,respuestas,presencia,prominencia
- `apertura.csv` — columnas: brand_id,category_id,plataforma,reactivo_id,respuestas,apariciones
- `sin_menciones.csv` — columnas: dimension,category_id,brand_id
- `conteos.csv` — columnas: dimension,brand_id,category_id,a_favor,neutras,mixtas,en_contra,pendientes
- `fuentes.csv` — columnas: brand_id,plataforma,dominio,categoria,oficial_marca,oficial_tipo,oficial_clave,citas
- `oficiales.csv` — columnas: brand_id,tipo,clave
- `preguntas_conviene.csv` — columnas: brand_id,registro,texto
- `preguntas.csv` — columnas: pregunta_id,nivel,brand_id,category_id,reactivo_id,registro,texto
- `fuentes_detalle.csv` — columnas: respuesta_ref,nivel,brand_id,category_id,plataforma,reactivo_id,registro,pregunta_id,repeticion,orden,url,estado_url,dominio,categoria,oficial_marca,oficial_tipo,oficial_clave
- `temas.csv` — columnas: brand_id,seccion,registro,campo,fila_id,tema,tema_libre,tema_nombre,signo,valor,n,m,n_ia,m_ia,superficies,publicable,atenuado,una_ia_sin_fuente,n_mas,n_menos
- `citas.csv` — columnas: cita_id,brand_id,seccion,registro,campo,fila_id,signo,postura,plataforma,superficie,reactivo,con_fuente,texto
- `ficha.csv` — columnas: brand_id,origen,campo,plataforma,valor

Valores de las columnas propias del CSV:

- `temas.csv`, `seccion`: `descripcion`, `conviene` o `atributo`. `campo` es
  `que_es`, `de_quien_es` o `que_ofrece` (descripción) o la columna de
  «¿Conviene?»; vacío en atributos.
- `citas.csv`, `seccion`: `primera_oracion`, `descripcion`, `veredicto`,
  `conviene`, `atributo` (la cita de ejemplo del tema) o
  `atributo_respuesta` (un punto del tema). `fila_id` une la cita con su
  fila de `temas.csv`.
- `citas.csv`, `cita_id`: `<brand_id>:<n>`, un correlativo dentro de la
  marca. Identifica la fila y nada más: no agrupa las citas por respuesta.
- `ficha.csv`, `origen`: `matriz` (un campo de la matriz) o `canal`;
  en un canal, `campo` es `sitio_web` u `otro_canal`.

## Claves que nunca van

Ningún archivo JSON puede tener estas claves en ningún nivel, ni ningún CSV
como columna:

`response_id`, `response_ids`, `pos_char`, `largo`, `answer_text`,
`raw_item`, `respuestas_crudas`, `respuesta_por_id`, `extraccion`,
`respuesta_ref`, `url_final`, `url`, `url_original`, `title`,
`sujeto_nombre`, `organismo`,
`monto`, `place_id`, `data_cid`, `privada`, `episodios`, `quejas`,
`ocultos`, `predicado`, `telefonos`, `correos`.

Así quedan fuera del paquete:

- las respuestas completas y su forma cruda;
- la tabla de ítems sin consolidar;
- cualquier referencia de una cita a su respuesta;
- los títulos de las páginas citadas y las URL tal como las entregó cada
  superficie;
- las secciones privadas: episodios y quejas;
- los datos de contacto.

Las únicas excepciones son `url` y `respuesta_ref`: van en
`csv/fuentes_detalle.csv` y en ningún otro archivo.

## La bandera `con_respuestas`

Dice si el panel puede mostrar respuestas completas. Con un paquete es
siempre `false`. El nombre es exactamente `con_respuestas` en los tres
lugares:

- `manifiesto.json`: `"con_respuestas": false`;
- el argumento `con_respuestas` (booleano, verdadero por omisión) de la
  función que crea la aplicación del panel;
- la respuesta de `GET /auth/config`, como `"con_respuestas": false`,
  que es lo que lee el front al arrancar.

Con la bandera en falso:

- la API no registra las rutas de respuestas (la celda de una superficie,
  el catálogo y la lista de respuestas, la respuesta por id, la foto de un
  lugar y la validación), que responden 404;
- el front oculta la entrada «Las respuestas de la IA» y el botón «Ver las
  N respuestas de …» de cada superficie;
- una dirección directa a esas pantallas lleva a la ficha de la marca;
- los textos que invitan a abrir una respuesta completa no se muestran.

Las citas ya se muestran sin botón cuando no traen referencia a su
respuesta.

## Validación

`validar_paquete(carpeta)` comprueba, en este orden, y junta todos los
errores antes de fallar:

1. El manifiesto: forma, `esquema_version`, `con_respuestas: false` y la
   guardia de cobertura.
2. La integridad: cada archivo presente tiene `sha256` y `bytes` en el
   manifiesto y calzan; cada archivo declarado existe.
3. Cada JSON contra su esquema: lista blanca de claves, tipos, valores
   permitidos y claves prohibidas en cualquier nivel.
4. Que estén los archivos obligatorios y solo los de esta estructura.
5. La coherencia entre archivos: rubros del manifiesto con su resumen,
   puesto, empate y percentil publicados, grupos, oficiales y redirecciones,
   claves compuestas con
   su fila en `puntajes`, `fuentes.json` igual a la agregación del detalle,
   cada fuente del detalle con su pregunta, y marcas de `cualitativa/` y de
   `comunes/` con fila en `visibilidad.json`.
6. Cada CSV: columnas exactas y contenido idéntico al espejo de los JSON.
   El detalle de fuentes se lee antes (paso 3) con sus tipos y se valida
   fila por fila: lista blanca, formato de `respuesta_ref`, nivel, URL y
   fuente oficial.

`validar_documento(ruta, objeto)` valida un solo archivo JSON antes de
escribirlo. `escribir_paquete(...)` escribe un paquete completo desde los
objetos, calcula el manifiesto y lo valida.
