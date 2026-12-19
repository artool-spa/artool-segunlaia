# Medición propia

Esta guía produce una medición en un proyecto propio de Google Cloud, con
claves propias de cada proveedor, la muestra en el panel local y la guarda en
un paquete de datos que levanta el panel sin BigQuery. Está escrita
para seguirse al pie de la letra: cada paso trae el comando completo, la
salida esperada y cómo comprobar que funcionó.

La medición publicada consulta seis superficies: ChatGPT, Claude, Gemini (con
búsqueda en Google), Perplexity, Google AI Mode y Copilot. Se puede empezar
con un subconjunto (sección [4](#4-con-un-subconjunto-de-plataformas)).

El orden recomendado es medir **un solo rubro** (unos US$ 40 con las seis
superficies), comprobar el resultado en el panel y recién después pasar a la
medición completa.

| sección | qué | gasta |
| :- | :- | :- |
| [0](#0-para-agentes-de-ia) | orden de lectura y verificación, para agentes de IA | — |
| [1](#1-requisitos) | requisitos y versiones | — |
| [2](#2-claves-de-cada-plataforma) | claves de cada plataforma | — |
| [3](#3-un-rubro-paso-a-paso) | un rubro, paso a paso | ≈ US$ 40 |
| [4](#4-con-un-subconjunto-de-plataformas) | con un subconjunto de plataformas | desde US$ 1 |
| [5](#5-si-un-paso-falla) | si un paso falla | — |
| [6](#6-varios-rubros-o-la-medición-completa) | varios rubros o la medición completa, y la zona cualitativa | lo que estime el seco de los rubros pedidos |
| [7](#7-referencia-variables-y-archivos) | referencia: variables y archivos | — |

## 0. Para agentes de IA

**Orden de lectura** (todo lo necesario está en estos archivos):

1. `README.md`: qué es el repositorio.
2. `docs/INSTALACION.md`, secciones 1 a 3: instalar y correr la suite.
3. Este archivo, completo, antes de ejecutar nada que gaste.
4. `infra/captura.env`: la configuración de la captura.
5. `.env.example`: todas las variables que lee el código.
6. Si algo falla: el docstring del script que falló (`python -m <módulo> --help`
   o la cabecera del archivo) y la sección 5 de esta guía.

**Reglas para ejecutar:**

- Correr todo desde la raíz del repositorio, en una sola terminal con las
  variables de la sección 3.1 exportadas.
- Los pasos que gastan dinero son **secos por omisión**: sin `--ejecutar`,
  `--escribir` o equivalente, solo muestran qué harían. Correr siempre primero
  la versión seca y comparar con la salida esperada.
- `SIN_ESCRIBIR_BQ=on` corre la captura sin escribir en BigQuery, pero **hace
  las llamadas y las paga**. Para conocer el costo sin gastar está
  `SOLO_ESTIMAR=on`.
- No imprimir las claves. No pegarlas en archivos del repositorio.
- Cada paso termina con una comprobación. No avanzar si la comprobación no
  da lo esperado: ir a la sección 5.

**Comandos de verificación**, en orden (las variables son las de la sección
3.1):

```sh
# 1. el entorno instalado
.venv/bin/python -m pytest -q tests/test_alpha_solo_estimar.py tests/scripts/test_crear_vistas_iniciales.py
# 2. el costo, sin gastar
SOLO_ESTIMAR=on ETAPA=prioridad CATEGORIAS_PRIORIDAD=$RUBRO .venv/bin/python -m segunlaia.alpha_job | tail -1
# 3. lo capturado
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT platform, status, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.raw_responses\` WHERE run_id = '$RUN_ID' GROUP BY 1, 2 ORDER BY 1, 2"
# 4. el índice
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT dimension, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.dimension_marca\` WHERE run_id = '$RUN_ID' AND escenario_pesos = 'E' AND confianza_umbral = 'sin_margen' GROUP BY 1 ORDER BY 1"
# 5. el panel sirve la corrida
curl -s -H "Authorization: Bearer local" http://127.0.0.1:8080/api/categorias | .venv/bin/python -m json.tool | grep run_id
# 6. el paquete de datos (la carpeta $PAQUETE de la sección 3.1)
.venv/bin/python -m segunlaia.paquete_de_datos.esquema $PAQUETE
```

## 1. Requisitos

| requisito | versión | para qué |
| :- | :- | :- |
| Sistema operativo | Linux (Ubuntu) o macOS; el CI corre en Ubuntu | todo |
| Python | 3.12 (probado con 3.12.14) | todo |
| git | cualquiera reciente | clonar |
| Google Cloud SDK (`gcloud` y `bq`) | probado con 589.0.0 | crear el proyecto, credenciales y comprobaciones |
| `curl` | cualquiera | comprobar el panel |
| Un proyecto de Google Cloud **con facturación** | — | BigQuery |
| Una cuenta de facturación de Google Cloud | — | vincularla al proyecto |

Cómo instalar Python 3.12, git y el SDK de Google Cloud (que trae `gcloud` y
`bq`) en macOS y Linux está en la sección 1 de
[`INSTALACION.md`](INSTALACION.md#1-requisitos). Los comandos de esta guía son
de shell tipo bash o zsh.

El modo de prueba gratuito de BigQuery (sandbox) **no sirve**: no admite
inserciones por streaming ni sentencias DML, y el pipeline usa las dos.

Instalación (sección 2 de `INSTALACION.md`):

```sh
git clone https://github.com/artool-spa/artool-segunlaia segunlaia
cd segunlaia
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

**Comprobación:** `.venv/bin/python -c "import segunlaia; print('ok')"`
imprime `ok`.

## 2. Claves de cada plataforma

Cada superficie se consulta con una cuenta propia, a su costo. Las claves van
en variables de entorno con estos nombres exactos.

| superficie | variable | dónde se obtiene | qué usa la medición |
| :- | :- | :- | :- |
| ChatGPT | `OPENAI_API_KEY` | plataforma de API de OpenAI, sección de claves de API; la cuenta necesita saldo o facturación activa | `gpt-6.2-sol` con búsqueda web |
| Claude | `ANTHROPIC_API_KEY` | consola de Anthropic, sección de claves de API; la búsqueda web tiene que estar habilitada para la organización en la consola | `claude-sonnet-5-5` con búsqueda web |
| Gemini | `GOOGLE_AI_API_KEY` | Google AI Studio, «Get API key»; la búsqueda en Google se cobra por llamada y tiene cuota diaria | `gemini-3.8-flash` con búsqueda en Google |
| Perplexity | `PERPLEXITY_API_KEY` | configuración de la API en la cuenta de Perplexity | Agent API con `perplexity/sonar` |
| Google AI Mode | `SERPAPI_API_KEY` | panel de la cuenta de SerpApi; el plan tiene que cubrir las búsquedas (unas 140 por rubro) | motor `google_ai_mode` |
| Copilot | `APIFY_TOKEN` | consola de Apify, «Settings → API & Integrations» | actor `lofomachines/microsoft-copilot-responses-scraper`, build `1.2.7` |

**Jueces.** La polaridad y la recomendación las votan tres modelos, con las
claves de OpenAI, Anthropic y Google: `gpt-6-luna`, `claude-opus-5-5` y
`gemini-3.8-flash`. Las tres son necesarias para el consenso. Sin alguna de
ellas, la medición queda solo con Visibilidad (sección 4).

**Claves mínimas:**

| para | claves |
| :- | :- |
| Visibilidad en el panel | al menos una de las seis superficies |
| Visibilidad, Confiabilidad y Recomendación en el panel | `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` y `GOOGLE_AI_API_KEY` |
| la configuración publicada completa | las seis de la tabla |

Las claves se cargan en la terminal así (sin escribirlas en el repositorio):

```sh
read -rs OPENAI_API_KEY && export OPENAI_API_KEY
read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY
read -rs GOOGLE_AI_API_KEY && export GOOGLE_AI_API_KEY
read -rs PERPLEXITY_API_KEY && export PERPLEXITY_API_KEY
read -rs SERPAPI_API_KEY && export SERPAPI_API_KEY
read -rs APIFY_TOKEN && export APIFY_TOKEN
```

Cada `read` espera que se pegue la clave y se presione Enter; no muestra lo
pegado. Las que no se tengan se omiten.

**Comprobación** (dice cuáles están definidas, sin mostrarlas):

```sh
for v in OPENAI_API_KEY ANTHROPIC_API_KEY GOOGLE_AI_API_KEY PERPLEXITY_API_KEY SERPAPI_API_KEY APIFY_TOKEN; do
  if [ -n "$(printenv $v)" ]; then echo "$v definida"; else echo "$v FALTA"; fi
done
```

Los jueces buscan primero cada clave en Secret Manager del proyecto, con el
mismo nombre; si Secret Manager no la tiene o no está habilitado, usan la
variable de entorno. No hace falta crear secretos.

## 3. Un rubro, paso a paso

El ejemplo usa el rubro `farmacias` (10 marcas). Cualquier `category_id` de
`data/categories.alpha.yaml` sirve igual; la lista sale con:

```sh
grep -E '^  - category_id:' data/categories.alpha.yaml | awk '{print $3}'
```

### 3.1 Variables

```sh
export GCP_PROJECT=mi-medicion-ia          # el id del proyecto propio
export BQ_PROJECT=$GCP_PROJECT
export BQ_DATASET=segunlaia
export RUN_ID=medicion-farmacias-1         # un nombre nuevo por corrida (ver abajo)
export PAQUETE=paquete-$RUN_ID             # carpeta del paquete de datos (sección 3.13)
export RUBRO=farmacias
export CORRIDAS_PROPIAS=$PWD/corridas.yaml
set -a; . infra/captura.env; set +a
```

**Nombres de una medición nueva.** Todo lo que produce una medición lleva el
mismo `RUN_ID`, con esta forma:

```text
medicion-<alcance>-<n>
```

| parte | qué es | ejemplos |
| :- | :- | :- |
| `<alcance>` | el `category_id` del rubro medido, o `completa` para el universo entero | `farmacias`, `completa` |
| `<n>` | un número correlativo que parte en 1 y sube con cada medición nueva del mismo alcance | `1`, `2` |

Por ejemplo, `medicion-farmacias-1` y, para repetir ese rubro más adelante,
`medicion-farmacias-2`; la medición completa es `medicion-completa-1`.

- Un `RUN_ID` no se reutiliza: la captura no vuelve a pedir lo que el
  `RUN_ID` ya tiene, así que repetirlo con otros datos mezcla dos mediciones.
  Si la captura se corta, se relanza con el **mismo** `RUN_ID`; para medir de
  nuevo, se sube `<n>`.
- Ningún `RUN_ID` de las corridas que trae el código
  (`segunlaia/scoring/corridas.py`) empieza con `medicion-`, y
  `CORRIDAS_PROPIAS` rechaza uno que ya esté en ese registro, así que esta
  forma no pisa a ninguna.
- Las carpetas que crea la guía llevan el `RUN_ID` en el nombre:
  `jueces-$RUN_ID` (sección 3.8) y `paquete-$RUN_ID` (sección 3.13, variable
  `PAQUETE`). Dos mediciones no comparten carpeta.

`infra/captura.env` trae la configuración de la captura publicada: tres
repeticiones de cada pregunta de rubro y una de cada pregunta de marca, sin el
parámetro `temperature` (los modelos de la captura lo rechazan con error 400)
y el actor de Copilot que responde (el actor por omisión devuelve 0 ítems).
Sin ese archivo la captura corre con los valores por omisión del código, que
no son los de la medición publicada.

**Comprobación:** `echo $API_TEMPERATURE $N_RUNS_RUBRO $N_RUNS_MARCA`
imprime `omitir 3 1`.

### 3.2 Proyecto

```sh
gcloud auth login
gcloud projects create $GCP_PROJECT
gcloud billing accounts list
gcloud billing projects link $GCP_PROJECT --billing-account=<ID-DE-LA-CUENTA>
gcloud services enable bigquery.googleapis.com --project=$GCP_PROJECT
gcloud auth application-default login
gcloud auth application-default set-quota-project $GCP_PROJECT
```

`<ID-DE-LA-CUENTA>` es el `ACCOUNT_ID` que lista `gcloud billing accounts list`
(forma `XXXXXX-XXXXXX-XXXXXX`). Si el proyecto ya existe, se omite
`gcloud projects create`.

**Comprobación:**

```sh
gcloud billing projects describe $GCP_PROJECT --format='value(billingEnabled)'
```

imprime `True`. Todos los pasos siguientes corren con las credenciales
locales de quien administra el proyecto: no hacen falta cuentas de servicio,
Firestore ni Cloud Run.

### 3.3 Dataset y tablas

```sh
.venv/bin/python infra/crear_bigquery.py --proyecto $GCP_PROJECT --dataset $BQ_DATASET --sin-permisos
```

Salida esperada (seco): `dataset …: FALTA (se crea en southamerica-west1)`, una
línea `tabla <nombre>: FALTA (<n> columnas)` por cada una de las 17 tablas y,
al final, `18 cambio(s) pendiente(s) al empezar (seco: nada se escribió)`.

```sh
.venv/bin/python infra/crear_bigquery.py --proyecto $GCP_PROJECT --dataset $BQ_DATASET --sin-permisos --ejecutar
```

**Comprobación:** correr de nuevo el comando seco. Cada tabla dice
`existe, esquema igual` y la última línea es
`0 cambio(s) pendiente(s) al empezar (seco: nada se escribió)`.

- `--sin-permisos` omite los permisos a cuentas de servicio que en un
  proyecto nuevo no existen.
- La región por omisión es `southamerica-west1`; `--region <región>` la cambia.

### 3.4 Estimar el costo (no gasta)

```sh
SOLO_ESTIMAR=on ETAPA=prioridad CATEGORIAS_PRIORIDAD=$RUBRO \
  PLATFORMS=chatgpt,claude,gemini,google_ai_mode,perplexity METHODS=api \
  .venv/bin/python -m segunlaia.alpha_job | tail -1
SOLO_ESTIMAR=on ETAPA=prioridad CATEGORIAS_PRIORIDAD=$RUBRO \
  PLATFORMS=copilot METHODS=scraped \
  .venv/bin/python -m segunlaia.alpha_job | tail -1
```

Cada comando imprime una línea JSON con `"solo_estimar": true`, las tareas y
el costo por superficie, y `costo_estimado_usd`. Para `farmacias`:

| superficie | tareas | US$ por tarifa |
| :- | -: | -: |
| ChatGPT | 172 | 16,84 |
| Claude | 172 | 14,88 |
| Gemini | 172 | 4,83 |
| Google AI Mode | 142 | 1,42 |
| Perplexity | 142 | 0,74 |
| Copilot | 142 | 0,43 |
| **captura** | | **39,13** |

A eso se suman los jueces, del orden de US$ 1 a 1,5 para un rubro de este
tamaño (el paso 3.8 imprime su propia estimación antes de gastar). Total:
**unos US$ 40**.

De dónde sale la cifra: la tarifa por llamada de cada superficie está en
`segunlaia/alpha_checkpoint.py` (`COSTO_USD_POR_LLAMADA`) y viene del costo
real medido en capturas anteriores. El costo real depende del largo de cada
respuesta. Como contraste, en la medición publicada las preguntas de marca de
17 marcas en cinco superficies (sin Gemini) costaron US$ 46,50 reales, y
`SOLO_ESTIMAR` estima ese mismo trabajo en US$ 54,18: la tarifa tiende a
quedar por encima. ChatGPT y Claude son cerca del 80 % del gasto de captura.

### 3.5 Capturar (gasta)

```sh
export TOPE_GASTO_USD=50
ETAPA=prioridad CATEGORIAS_PRIORIDAD=$RUBRO \
  PLATFORMS=chatgpt,claude,gemini,google_ai_mode,perplexity METHODS=api \
  .venv/bin/python -m segunlaia.alpha_job 2>captura-api.log | tail -1
ETAPA=prioridad CATEGORIAS_PRIORIDAD=$RUBRO \
  PLATFORMS=copilot METHODS=scraped \
  .venv/bin/python -m segunlaia.alpha_job 2>captura-copilot.log | tail -1
```

- Copilot va en una ejecución aparte (`METHODS=scraped`); las dos comparten
  `RUN_ID`.
- `TOPE_GASTO_USD` corta por **costo real** acumulado del `RUN_ID` (por
  omisión US$ 2.500, demasiado para un rubro).
- Tiempo de referencia: una o dos horas en total. El progreso va a
  `captura-*.log`.
- Es reanudable: si se corta, relanzar el mismo comando no vuelve a pedir lo
  ya capturado.

Salida esperada: la última línea de cada ejecución es un JSON con
`gasto_usd_real` (el costo real) y `cobertura`. Con `ETAPA=prioridad`,
`"run_completo": false` es lo esperado: la corrida cubre un rubro, no el
universo entero.

**Comprobación:**

```sh
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT platform, status, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.raw_responses\` WHERE run_id = '$RUN_ID' GROUP BY 1, 2 ORDER BY 1, 2"
```

Para `farmacias`, con las seis superficies: `chatgpt`, `claude` y `gemini` con
172 filas cada una, y `copilot`, `google_ai_mode` y `perplexity` con 142, casi
todas `ok`. Unas pocas `empty` en Copilot son normales (el actor a veces no
responde y se reintenta). Muchas filas `error` en una superficie indican una
clave inválida o una cuota agotada: sección 5.

### 3.6 Declarar la corrida

El índice solo se calcula sobre corridas declaradas:

```sh
cat > $CORRIDAS_PROPIAS <<EOF
- run_id: $RUN_ID
  bateria: beta
  nota: Rubro $RUBRO.
EOF
```

`bateria: beta` es la batería de preguntas de `data/reactivos.alpha.yaml`, la
que usa la captura.

**Comprobación:**

```sh
.venv/bin/python -c "from segunlaia.scoring.corridas import corrida; print(corrida('$RUN_ID'))"
```

imprime `Corrida(run_id='medicion-farmacias-1', tipo='medicion', bateria='beta', …)`.

### 3.7 Menciones (no gasta)

El rótulo del matcher (`alias-v…+u-<huella>`) depende de
`data/brands.alpha.yaml` y lo piden los pasos siguientes:

```sh
export $(.venv/bin/python -m scripts.pin_de_la_corrida --matcher-del-arbol)
echo $MATCHER_VERSION
.venv/bin/python -m scripts.poblar_menciones --run-id $RUN_ID --matcher-version $MATCHER_VERSION
```

`echo` imprime algo como `alias-v10+u-fc4e80278f08`. `poblar_menciones` no
llama a ninguna API de pago y se puede relanzar; termina con
`<x> menciones por respuesta`.

**Comprobación:**

```sh
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.menciones\` WHERE run_id = '$RUN_ID' AND matcher_version = '$MATCHER_VERSION'"
```

da un número mayor que cero.

### 3.8 Jueces (gasta; necesita las claves de OpenAI, Anthropic y Google)

```sh
export J=jueces-$RUN_ID
.venv/bin/python -m scripts.rejuicio_p6 --run-id $RUN_ID --matcher-version $MATCHER_VERSION \
  --categorias $RUBRO --carpeta $J --preparar
```

Lee BigQuery, guarda los casos en la carpeta `$J` y estima el costo. Termina
con `guardado: …/casos.jsonl (<n> respuestas)`. No llama a ningún proveedor.

```sh
.venv/bin/python -m scripts.jueces_p6_sincrono --carpeta $J --matcher-version $MATCHER_VERSION --tope-usd 5
```

Seco: imprime los casos, lo pendiente por juez y `SECO: no se llamó a ningún
proveedor.`

```sh
.venv/bin/python -m scripts.jueces_p6_sincrono --carpeta $J --matcher-version $MATCHER_VERSION --tope-usd 5 --ejecutar
```

Termina con `LISTO · gastado síncrono real US$ <x> · resultados legibles <n> · con error <m>`.
Con `con error` mayor que cero, relanzar el mismo comando: reintenta solo lo
que falló.

```sh
.venv/bin/python -m scripts.escribir_rejuicio_p6 --run-id $RUN_ID --carpeta $J --matcher-version $MATCHER_VERSION
.venv/bin/python -m scripts.escribir_rejuicio_p6 --run-id $RUN_ID --carpeta $J --matcher-version $MATCHER_VERSION --escribir
```

El primero (seco) dice cuántas filas van a `polaridad_menciones` y a
`recomendacion_veredictos`; el segundo las escribe.

**Comprobación:**

```sh
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT 'polaridad' AS t, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.polaridad_menciones\` WHERE run_id = '$RUN_ID'
   UNION ALL SELECT 'recomendacion', COUNT(*) FROM \`$GCP_PROJECT.$BQ_DATASET.recomendacion_veredictos\` WHERE run_id = '$RUN_ID'"
```

da dos números mayores que cero.

### 3.9 Vistas (no gasta)

```sh
.venv/bin/python -m scripts.crear_vistas_iniciales --matcher-version $MATCHER_VERSION
.venv/bin/python -m scripts.crear_vistas_iniciales --matcher-version $MATCHER_VERSION --ejecutar
```

El primero lista `fuentes`, `polaridad_consenso_p6`,
`recomendacion_consenso_p6` y `dimension_marca_publica` como `FALTA`; el
segundo imprime `<vista>: creada` para cada una. Se corre una vez por dataset;
no reemplaza vistas existentes.

**Comprobación:** correr de nuevo el seco: las cuatro dicen
`existe; no se toca`.

### 3.10 Índice (no gasta)

```sh
.venv/bin/python -m scripts.poblar_indice --run-id $RUN_ID --matcher-version $MATCHER_VERSION \
  --dimension visibilidad --dimension confiabilidad --dimension recomendacion_espontanea \
  --confianza sin_margen --escenario E --rubros $RUBRO
```

Seco: imprime una cabecera por dimensión, `esperado por grano: 10 pares
(categoría, marca) de 10 marcas × 1 escenarios = 10 · generadas 10` y
`[dry-run] 10 filas -> dimension_marca (no se envía nada)`. Con eso
comprobado, el mismo comando con `--escribir` al final escribe:

```sh
.venv/bin/python -m scripts.poblar_indice --run-id $RUN_ID --matcher-version $MATCHER_VERSION \
  --dimension visibilidad --dimension confiabilidad --dimension recomendacion_espontanea \
  --confianza sin_margen --escenario E --rubros $RUBRO --escribir
```

y termina con `total: 30 comparables · 30 de detalle`.

- `--escenario E` son los pesos por superficie de la medición publicada
  (`segunlaia/scoring/pesos.py`).
- `--confianza sin_margen` es el puesto estricto que muestra el panel.

**Comprobación:** la consulta 4 de la sección 0 da `confiabilidad 10`,
`recomendacion_espontanea 10` y `visibilidad 10`.

### 3.11 El pin del panel

El panel sirve una sola corrida, la que indica el **pin**: `RUN_ID`,
`MATCHER_VERSION`, `ESCENARIO_PESOS` y `SUPRESIONES_VERSION`. Sus valores por
omisión (en `segunlaia/api/panel/store.py`) nombran la medición publicada,
que no existe en un proyecto propio. Este script lee los de la corrida:

```sh
.venv/bin/python -m scripts.pin_de_la_corrida --run-id $RUN_ID
```

Salida esperada:

```text
# 10 filas de visibilidad con la fórmula vis-f5+f-…
RUN_ID=medicion-farmacias-1
MATCHER_VERSION=alias-v10+u-…
ESCENARIO_PESOS=E
SUPRESIONES_VERSION=atr-0+…
```

`atr-0` quiere decir que no hubo supresiones de menciones (no hay revisión
humana en una medición propia).

### 3.12 Ver la corrida en el panel

```sh
export $(.venv/bin/python -m scripts.pin_de_la_corrida --run-id $RUN_ID | grep -v '^#')
PANEL_PRODUCTO_DEV_NO_AUTH=1 PORT=8080 .venv/bin/python -m segunlaia.api.panel > panel.log 2>&1 &
sleep 10
curl -s http://127.0.0.1:8080/health
```

`curl` imprime `{"status":"ok"}`. El modo local escucha solo en `127.0.0.1` y
acepta cualquier token.

**Comprobación de que el panel sirve la corrida propia:**

```sh
curl -s -H "Authorization: Bearer local" http://127.0.0.1:8080/api/categorias | .venv/bin/python -m json.tool | grep -E '"run_id"|"category_id"'
curl -s -H "Authorization: Bearer local" http://127.0.0.1:8080/api/categoria/$RUBRO | .venv/bin/python -m json.tool | grep '"marcas"'
```

La primera muestra `"run_id": "medicion-farmacias-1"` y
`"category_id": "farmacias"`; la segunda, `"marcas": 10`. En el navegador:
`http://localhost:8080/panel`. El panel local muestra todos los rubros con
filas en el pin; los que no se midieron no aparecen.

Para detenerlo: `pkill -f segunlaia.api.panel`.

### 3.13 Empaquetar la corrida

El paquete de datos guarda la corrida en archivos JSON y CSV: puntajes,
superficies, fuentes citadas, preguntas y la zona cualitativa con los
fragmentos citados de las respuestas. Con él, el panel se levanta sin BigQuery ni
credenciales, y los CSV se abren en una planilla, R o pandas. Su formato está
en [`PAQUETE_DE_DATOS.md`](PAQUETE_DE_DATOS.md).

El exportador solo lee BigQuery. Primero en seco, que estima los bytes de
cada consulta sin leer datos (usa las variables del pin de la sección 3.12):

```sh
.venv/bin/python -m segunlaia.paquete_de_datos.exportar \
  --proyecto $GCP_PROJECT --dataset $BQ_DATASET \
  --run-id $RUN_ID --matcher $MATCHER_VERSION --escenario $ESCENARIO_PESOS \
  --supresiones $SUPRESIONES_VERSION \
  --rubros $RUBRO --sin-ocultas-adicionales --sin-firestore \
  --seco
```

La última línea da el total (`total estimado … MB`); el exportador no lee nada si pasa `--tope-gb` (5 por omisión).

- `--rubros`: los rubros que entran al paquete; en la medición completa, los
  medidos, separados por comas.
- `--sin-ocultas-adicionales`: no hay marcas ocultas fuera de las del código.
  Si se quiere ocultar alguna, se nombra cada una con
  `--ocultar <rubro>:<marca>` en su lugar. Una de las dos es obligatoria.
- `--sin-firestore`: el proyecto de esta guía no usa Firestore. El paquete va
  sin sitios oficiales ni decisiones de moderación, y su manifiesto lo
  declara.
- Si se corrió el extractor cualitativo (sección 6.1), se agrega
  `--extractor <versión>` para que el paquete traiga la zona cualitativa; la
  versión es la que imprime el propio extractor (sección 6.1).

Después, el mismo comando sin `--seco` y con una carpeta vacía de destino:

```sh
.venv/bin/python -m segunlaia.paquete_de_datos.exportar \
  --proyecto $GCP_PROJECT --dataset $BQ_DATASET \
  --run-id $RUN_ID --matcher $MATCHER_VERSION --escenario $ESCENARIO_PESOS \
  --supresiones $SUPRESIONES_VERSION \
  --rubros $RUBRO --sin-ocultas-adicionales --sin-firestore \
  --destino $PAQUETE
```

Termina con una línea como `paquete escrito en paquete-<RUN_ID>: … archivos; … MB
facturados en BigQuery; cobertura: …`.

**Comprobación:**

```sh
.venv/bin/python -m segunlaia.paquete_de_datos.esquema $PAQUETE
```

imprime `paquete válido: esquema 1.0, 1 rubros, …`.

**El panel desde el paquete**, sin BigQuery ni credenciales:

```sh
.venv/bin/python -m segunlaia.api.panel.paquete $PAQUETE --puerto 8081 > panel-paquete.log 2>&1 &
sleep 10
curl -s http://127.0.0.1:8081/api/categorias | .venv/bin/python -m json.tool | grep '"category_id"'
```

muestra `"category_id": "farmacias"`. En el navegador:
`http://localhost:8081/panel`. Con un paquete, el panel no muestra la entrada
«Las respuestas de la IA»: no ofrece la lectura de cada respuesta como texto
corrido. Para detenerlo:
`pkill -f segunlaia.api.panel.paquete`.

## 4. Con un subconjunto de plataformas

Se puede medir con las claves que se tengan. La captura solo construye los
proveedores de `PLATFORMS` y solo exige las claves de esos.

| se tiene | `PLATFORMS` y `METHODS` | qué muestra el panel |
| :- | :- | :- |
| una o más claves de API (OpenAI, Anthropic, Google, Perplexity, SerpApi) | solo esas: por ejemplo `PLATFORMS=gemini,perplexity METHODS=api` | Visibilidad |
| `APIFY_TOKEN` | `PLATFORMS=copilot METHODS=scraped`, en su propia ejecución | Visibilidad |
| las de OpenAI, Anthropic y Google | `PLATFORMS=chatgpt,claude,gemini METHODS=api` | Visibilidad, Confiabilidad y Recomendación |

Nombres de plataforma: `chatgpt`, `claude`, `gemini`, `perplexity`,
`google_ai_mode` (con `METHODS=api`) y `copilot` (con `METHODS=scraped`).

Pasos con un subconjunto:

1. Secciones 3.1 a 3.4 igual, con `PLATFORMS` acotado en la estimación.
2. Captura (3.5) con el mismo `PLATFORMS`.
3. Declarar la corrida (3.6) y menciones (3.7) igual.
4. **Sin las tres claves de los jueces**: saltar 3.8 y, en 3.10, usar solo
   `--dimension visibilidad`. El paso 3.9 se corre igual.
5. Pin y panel (3.11 y 3.12) igual. Confiabilidad y Recomendación aparecen
   como «sin datos».

El puntaje de Visibilidad promedia las superficies con dato, cada una con su
peso del escenario E; una superficie sin respuestas queda fuera del promedio.
Por eso **un puntaje medido con otro conjunto de superficies no es comparable
con el publicado**.

Costo de `farmacias` por superficie: la tabla de la sección 3.4. Por ejemplo,
solo Perplexity cuesta US$ 0,74; solo Gemini, US$ 4,83; ChatGPT, Claude y
Gemini juntos, US$ 36,55 más los jueces.

## 5. Si un paso falla

| síntoma | causa probable | qué hacer |
| :- | :- | :- |
| `DefaultCredentialsError` o `Could not automatically determine credentials` | faltan las credenciales locales | `gcloud auth application-default login` |
| `ConfiguracionFaltante: Falta GCP_PROJECT` o `falta el proyecto de GCP` | variables sin exportar | volver a la sección 3.1 (en la misma terminal) |
| `Billing has not been enabled` o `… is not supported in the free tier` / `Streaming insert is not allowed in the free tier` | el proyecto no tiene facturación (sandbox) | vincular una cuenta de facturación (3.2) y comprobar `billingEnabled` |
| `403 Access Denied … does not have bigquery.datasets.create` (o `bigquery.tables.create`, `bigquery.jobs.create`) | la cuenta no tiene permisos en el proyecto | dar a la cuenta `roles/bigquery.admin` en el proyecto: `gcloud projects add-iam-policy-binding $GCP_PROJECT --member=user:<correo> --role=roles/bigquery.admin` |
| `BigQuery API has not been used in project … or it is disabled` | la API no está habilitada | `gcloud services enable bigquery.googleapis.com --project=$GCP_PROJECT` |
| `SchemaDriftError` al arrancar la captura | la tabla `raw_responses` tiene otro esquema | relanzar con `AUTO_MIGRATE_SCHEMA=on` (solo agrega columnas) |
| la captura aborta con `Falta <CLAVE> para <plataforma>/api` o `Falta APIFY_TOKEN para el método scraped` | se pidió esa plataforma sin su clave | definir la clave o quitar la plataforma de `PLATFORMS` (sección 4) |
| filas `status = 'error'` con `401`, `403`, `invalid_api_key` o `authentication` en `error_message` | clave inválida o sin saldo | corregir la clave y relanzar la captura con `BQ_REPLACE_ERROR_ROWS=on` (sin esa variable, las filas en error no se vuelven a pedir) |
| filas `status = 'error'` con `400` y `temperature` | falta `infra/captura.env` | cargarlo (3.1) y relanzar con `BQ_REPLACE_ERROR_ROWS=on` |
| la última línea de la captura trae `cuota_diaria` | se agotó la cuota diaria de un proveedor (Gemini con búsqueda: 1.500 llamadas por día en la medición publicada) | lo pendiente no se escribió; relanzar el mismo comando al día siguiente |
| `429` por minuto en el log | límite de velocidad | la captura reintenta sola; si persiste, bajar la concurrencia con `CONCURRENCIA_<PLATAFORMA>=2` |
| todas las filas de Copilot en `error` con `no exitoso: status=FAILED` en `error_message`, el log del run en Apify con `RESPONSE_UNAVAILABLE` y un `APIFY_TOKEN` válido | el build fijado del actor quedó desfasado respecto de Copilot | en la consola de Apify, revisar si el actor tiene un build más nuevo y probarlo con una sola pregunta; si el run termina `SUCCEEDED` con texto, fijarlo con `APIFY_BUILD_COPILOT=<build>` (en `infra/captura.env`) y relanzar con `BQ_REPLACE_ERROR_ROWS=on`. Lo que Apify cobró por los runs fallidos ya cuenta en el gasto y en el tope |
| Google AI Mode con muchas filas `error` | el plan de SerpApi no tiene búsquedas disponibles | ampliar el plan y relanzar con `BQ_REPLACE_ERROR_ROWS=on` |
| `TopeDeGastoAlcanzado` | el costo real llegó a `TOPE_GASTO_USD` | subir el tope a conciencia y relanzar (no se repite lo ya capturado) |
| `CorridaDesconocida` | la corrida no está declarada o `CORRIDAS_PROPIAS` no está exportada | sección 3.6 |
| `CorridasPropiasInvalidas` | el YAML de corridas tiene un error | el mensaje dice cuál; el formato está en 3.6 |
| `UniversoNoCalza` o `NO SE ESCRIBE NI SE SIMULA` | `MATCHER_VERSION` no corresponde a `data/brands.alpha.yaml` | volver a calcularlo (3.7); si se cambió el YAML de marcas después de las menciones, repetir 3.7 |
| `FaltanJuicios` en `poblar_indice` | menciones sin voto de los jueces | completar 3.8 (relanzar `jueces_p6_sincrono --ejecutar` y `escribir_rejuicio_p6 --escribir`), o poblar solo `--dimension visibilidad` |
| `categorías del universo sin respuestas` en `poblar_indice` | falta `--rubros` con lo capturado | agregar `--rubros $RUBRO` |
| `NotFound … polaridad_consenso_p6` (u otra vista) | faltan las vistas | sección 3.9 |
| el extractor cualitativo dice ``falta la vista `fuentes` `` | se corrió antes de crear las vistas | sección 3.9 y relanzar el mismo comando |
| `pin_de_la_corrida` dice `No hay filas` | el índice no se escribió | sección 3.10, con `--escribir` |
| el panel arranca pero `/api/categorias` no muestra la corrida | pin sin exportar o de otra corrida | repetir el `export` de 3.12 y reiniciar el panel |
| `curl: (7) Failed to connect` | el panel no arrancó todavía o falló | esperar unos segundos más y revisar `panel.log` |

Para ver los errores de una captura:

```sh
bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
  "SELECT platform, SUBSTR(error_message, 1, 120) AS error, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.raw_responses\` WHERE run_id = '$RUN_ID' AND status = 'error' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20"
```

## 6. Varios rubros o la medición completa

Es la misma secuencia de la sección 3 con más de un rubro, con un `RUN_ID`
nuevo:

1. Estimar con `SOLO_ESTIMAR=on`, con los rubros en `CATEGORIAS_PRIORIDAD`
   (separados por comas) y `ETAPA=prioridad`, o sin `ETAPA` ni
   `CATEGORIAS_PRIORIDAD` para el universo entero.
2. Fijar `TOPE_GASTO_USD` a partir de ese estimado (ver «Costo y tope» más
   abajo) y capturar las dos ejecuciones (cinco superficies por API y
   Copilot).
3. Agregar el `RUN_ID` al YAML de `CORRIDAS_PROPIAS`.
4. Menciones; jueces con `--categorias` igual a los rubros medidos (sin
   `--categorias` para el universo entero) y con un `--tope-usd` fijado a
   partir del seco; índice con `--rubros` (sin `--rubros` para el universo
   entero). Las vistas ya existen.
5. Fijar el pin con `pin_de_la_corrida` y reiniciar el panel.
6. Empaquetar como en la sección 3.13, con `--rubros` igual a la lista de
   rubros medidos.

El `RUN_ID` sigue la forma de la sección 3.1 (`medicion-completa-<n>` para el
universo entero) y la carpeta del paquete es `paquete-$RUN_ID`.

**Costo y tope.** El costo depende de los rubros y las superficies que se
pidan. Cada paso que gasta estima lo pedido antes de gastar: se corre el seco
con los rubros que se quieran, se mira el estimado y se fija el tope propio.

- Captura: `SOLO_ESTIMAR=on` con los mismos `ETAPA`, `CATEGORIAS_PRIORIDAD` y
  `PLATFORMS` de la captura imprime las tareas y el costo por tarifa de cada
  superficie y el total (sección 3.4). `TOPE_GASTO_USD` corta la captura por
  costo real acumulado del `RUN_ID` y se fija a conciencia antes de las dos
  ejecuciones, con un margen sobre ese estimado. Su valor por omisión
  (US$ 2.500) no corresponde a ninguna selección en particular: se declara
  siempre. El tope es del `RUN_ID`, no de cada ejecución, así que vale para
  las dos juntas. El plan de SerpApi tiene que cubrir las tareas de Google AI
  Mode que muestra el estimado.
- Jueces: `rejuicio_p6 --preparar` con `--categorias` estima el costo de los
  casos que guarda, y el seco de `jueces_p6_sincrono` imprime el estimado por
  juez y el total. `--tope-usd` corta el gasto síncrono real acumulado de la
  carpeta y comprueba, antes de cada tramo, que el gasto más la estimación del
  tramo quepan.
- Zona cualitativa: el seco del extractor con varios rubros en `--categorias`
  imprime el estimado y el techo de todos ellos (sección 6.1).

Los topes de los ejemplos de esta guía (`TOPE_GASTO_USD=50`, `--tope-usd 5`
en los jueces, `--tope-usd 20` en el extractor) son los de un rubro. Si un
tope se alcanza, el proceso se detiene sin perder lo ya hecho; se sube el tope
a conciencia y se relanza el mismo comando.

**Tiempo.** La captura de la medición publicada se hizo en tandas a lo largo
de dos semanas. La cuota diaria de Gemini con búsqueda obliga a repartir esa
superficie en varios días. `ETAPA=prioridad` con una lista de rubros en
`CATEGORIAS_PRIORIDAD` (separados por comas), y después `ETAPA=resto` con la
misma lista y el mismo `RUN_ID`, parten la captura en dos tandas que suman la
corrida completa sin duplicar. Con `--rubros`, `poblar_indice` calcula solo
los rubros ya completos.

### 6.1 Zona cualitativa (opcional)

`scripts/extractor_cualitativo.py` extrae lo que cada plataforma dice de cada
marca para la ficha del panel (descripción, atributos, episodios y cuándo
conviene). No entra en el puntaje. Es opcional: sin ella, el panel y el
paquete funcionan y la ficha de marca no muestra esa zona.

**Qué usa.** Un solo proveedor: Anthropic, con la misma `ANTHROPIC_API_KEY` de
la sección 2 (si la variable no está, el script la busca en Secret Manager del
proyecto, con el mismo nombre). El modelo está fijado en
`segunlaia/cualitativa/version.py` (`MODELO`, hoy `claude-sonnet-5-5`). Lee de
BigQuery las respuestas ya capturadas del `RUN_ID` y marca cuáles tienen
fuentes con la vista `fuentes`, así que va **después** de crear las vistas
(sección 3.9), que a su vez van después de la captura y los jueces. Sin esa
vista, el script sale con código 2 y un mensaje que nombra
`scripts/crear_vistas_iniciales.py`.

**De dónde sale la versión.** Se calcula, no se elige: es el rótulo
`extractor_version` que deriva de `segunlaia/cualitativa/version.py` (prompt,
esquema, taxonomías, modelo y parámetros). El script la imprime en la primera
línea de su salida (`extractor_version xc…-<huella>`). Ese mismo valor va en
`--extractor` al empaquetar (sección 3.13) y en `EXTRACTOR_VERSION` del panel
(sección 3.12). Si cambia cualquiera de esos insumos, cambia el rótulo, y las
filas de una versión no se mezclan con las de otra.

**Paso a paso**, para un rubro (el ejemplo es `farmacias`):

1. Antes, las secciones 3.1 a 3.9 de la corrida: las tablas
   `extraccion_respuestas` y `extraccion_items` las crea
   `infra/crear_bigquery.py` (sección 3.3) y la vista `fuentes`,
   `scripts/crear_vistas_iniciales.py` (sección 3.9). No hay nada más que
   preparar. `--help` muestra todas las opciones sin pedir variables.
2. En seco (no llama al modelo ni escribe; muestra las respuestas pendientes,
   los tokens y el costo estimado):

   ```sh
   PYTHONPATH=. .venv/bin/python scripts/extractor_cualitativo.py \
     --run-id $RUN_ID --categorias $RUBRO
   ```

   La salida empieza con `extractor_version <versión> · modelo <modelo>` y
   termina con `--seco: no se llamó al modelo ni se escribió nada`. Se anota
   la versión.
3. Ejecutar (gasta). Para un trabajo de menos de unos US$ 10, por la vía
   síncrona, que despacha y escribe en BigQuery en el mismo comando:

   ```sh
   PYTHONPATH=. .venv/bin/python scripts/extractor_cualitativo.py \
     --run-id $RUN_ID --categorias $RUBRO \
     --despachar --sincrono --tope-usd 20
   ```

   Para muchos rubros, por lotes (tarifa de lote, con espera de hasta 24
   horas), con los rubros en `--categorias` y un tope fijado a partir del
   techo que imprimió el seco:

   ```sh
   PYTHONPATH=. .venv/bin/python scripts/extractor_cualitativo.py \
     --run-id $RUN_ID --categorias <rubro> <rubro> … --despachar --tope-usd <tope>
   # cuando los lotes terminen, escribe lo que devolvieron:
   PYTHONPATH=. .venv/bin/python scripts/extractor_cualitativo.py \
     --run-id $RUN_ID --categorias <rubro> <rubro> … --recoger
   ```

   `--tope-usd` es obligatorio con `--despachar` y se compara con el **techo**
   que imprime el modo seco (el escenario más caro): si el techo lo supera, el
   script no despacha y sale con código 3. Es reanudable: no vuelve a pedir lo
   que ya está escrito para esa versión.
4. Comprobar:

   ```sh
   bq query --use_legacy_sql=false --project_id=$GCP_PROJECT \
     "SELECT estado, COUNT(*) AS n FROM \`$GCP_PROJECT.$BQ_DATASET.extraccion_respuestas\` WHERE run_id = '$RUN_ID' GROUP BY 1"
   ```

   da filas con `estado = 'ok'` (algunas respuestas pueden quedar en otro
   estado; relanzar el mismo comando reintenta las que fallaron).
5. Usar la versión: `--extractor <versión>` en el paquete (sección 3.13) y
   `EXTRACTOR_VERSION=<versión>` al levantar el panel contra BigQuery.

**Costo.** Para un rubro como `farmacias`, del orden de US$ 7. La vía
síncrona cobra el doble que la de lotes. Con varios rubros en
`--categorias`, el seco estima el total de lo pedido. El modo seco da la estimación de cada corrida antes de
gastar, con y sin caché del prompt, y un **techo**: el escenario más caro, que
es el que se compara con `--tope-usd`. Sin `--contar-tokens` y sin
extracciones previas de la misma versión, la estimación usa supuestos medidos
sobre respuestas reales: 2,33 caracteres por token y una salida de 800 tokens
por respuesta más entre 0,20 y 0,50 de los tokens de la respuesta. Con ellos
el techo queda por encima del costo real (en la prueba piloto, de 1.863
respuestas, 1,7 veces el costo real); el tope del ejemplo de un rubro por la
vía síncrona (`20`) deja pasar ese techo. Con `--contar-tokens N` (la API de conteo, que no cobra) la
entrada se mide sobre una muestra de N peticiones. Se paga con la cuenta de
Anthropic.

El script anota cada lote y cada corrida síncrona en un registro local
(`archivo/extractor-cualitativo/lotes.jsonl`, relativo a la carpeta desde la
que se corre).

## 7. Referencia: variables y archivos

| variable | ejemplo | qué es |
| :- | :- | :- |
| `GCP_PROJECT` | `mi-medicion-ia` | proyecto de Google Cloud |
| `BQ_PROJECT` | `mi-medicion-ia` | proyecto de BigQuery (el mismo) |
| `BQ_DATASET` | `segunlaia` | dataset |
| `RUN_ID` | `medicion-farmacias-1` | identificador de la corrida; uno nuevo por medición |
| `CORRIDAS_PROPIAS` | `/ruta/a/corridas.yaml` | YAML que declara las corridas propias |
| `PLATFORMS` | `chatgpt,claude,gemini,google_ai_mode,perplexity` | superficies de la ejecución |
| `METHODS` | `api` (o `scraped` para Copilot) | vía de captura |
| `ETAPA`, `CATEGORIAS_PRIORIDAD` | `prioridad`, `farmacias` | acotar a uno o más rubros |
| `TOPE_GASTO_USD` | `50` | tope de costo real de la corrida |
| `SOLO_ESTIMAR` | `on` | estimar sin gastar |
| `BQ_REPLACE_ERROR_ROWS` | `on` | volver a pedir las filas en error |
| `MATCHER_VERSION` | `alias-v10+u-fc4e80278f08` | rótulo del matcher (lo imprime `pin_de_la_corrida --matcher-del-arbol`) |
| `ESCENARIO_PESOS`, `SUPRESIONES_VERSION` | `E`, `atr-0+…` | resto del pin (lo imprime `pin_de_la_corrida --run-id`) |
| `PANEL_PRODUCTO_DEV_NO_AUTH` | `1` | panel local sin login |

| archivo | qué es |
| :- | :- |
| `infra/captura.env` | configuración de la captura publicada |
| `infra/crear_bigquery.py` | dataset y tablas |
| `segunlaia/alpha_job.py` | la captura; todas sus variables en el docstring |
| `scripts/poblar_menciones.py` | menciones |
| `scripts/rejuicio_p6.py`, `scripts/jueces_p6_sincrono.py`, `scripts/escribir_rejuicio_p6.py` | jueces |
| `scripts/crear_vistas_iniciales.py` | vistas |
| `scripts/poblar_indice.py` | índice |
| `scripts/pin_de_la_corrida.py` | pin del panel y rótulo del matcher |
| `segunlaia/paquete_de_datos/exportar.py` | el exportador del paquete de datos |
| `docs/PAQUETE_DE_DATOS.md` | el formato del paquete de datos |
| `data/categories.alpha.yaml`, `data/brands.alpha.yaml`, `data/reactivos.alpha.yaml` | rubros, marcas y preguntas |

Otras variables que leen algunos scripts tienen valores por omisión que
nombran la medición publicada (por ejemplo, el `--run-id` por omisión de
`poblar_menciones`). Esta guía los pasa siempre explícitos.
