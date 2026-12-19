# Según la IA

Mide cómo las plataformas de IA generativa (ChatGPT, Gemini, Claude,
Perplexity, Google AI Mode y Copilot) describen marcas chilenas: captura sus
respuestas a una batería fija de preguntas y calcula, por marca, visibilidad,
confiabilidad y recomendación, además de las fuentes que citan.

Es un proyecto de [Artool](https://www.artool.cl); la medición publicada se
puede ver en [el sitio de Según la IA](https://segunlaia.artool.cl).

Este repositorio trae la medición (captura, puntaje y jueces) y el panel que
la muestra. El panel se abre en `/panel`; la raíz (`/`) lleva a él.

![El panel abierto con el paquete de noviembre: los tres rankings del rubro Supermercados, con monogramas en lugar de logos](docs/img/panel-rubro.png)

## Inicio rápido

Para ver el panel con el paquete de muestra (datos ficticios), sin cuentas ni
claves:

```sh
git clone https://github.com/artool-spa/artool-segunlaia segunlaia && cd segunlaia
python3.12 -m venv .venv
.venv/bin/pip install --no-deps -e . && .venv/bin/pip install 'fastapi>=0.115' 'uvicorn>=0.30' 'pyyaml>=6.0' 'httpx==0.28.1'
.venv/bin/python -m segunlaia.api.panel.paquete tests/fixtures/paquete_muestra
```

y abrir `http://localhost:8080/panel` (con `--puerto 8090`, por ejemplo, escucha
en otro puerto). Es una instalación mínima, sin las
bibliotecas de Google Cloud ni las de los proveedores de IA: el segundo
`pip install` avisa que faltan dependencias del proyecto, y es lo esperado,
porque el panel con un paquete no las usa. Para ver los datos reales de
noviembre, seguir con [Datos de noviembre](#datos-de-noviembre-un-ejemplo-para-probar-el-panel);
para medir y correr la suite, con
[Instalación completa y tests](#instalación-completa-y-tests).

Las preguntas frecuentes sobre el método (cómo se pregunta, cómo se calcula,
quién clasifica las menciones y cómo repetir la medición) están en
[`docs/PREGUNTAS_FRECUENTES.md`](docs/PREGUNTAS_FRECUENTES.md).

Glosario: D-n, C-n, T1–T4, P1–P7 y las demás siglas y términos que aparecen
en el código y en los documentos (reactivo, superficie, registro, pin…)
están en [`docs/ARQUITECTURA.md`, sección 8](docs/ARQUITECTURA.md#8-glosario).

## Qué hay

| carpeta | qué es |
| :- | :- |
| `segunlaia/` | el paquete: captura (`alpha_job.py`, `providers/`), puntaje (`scoring/`), extracción cualitativa (`cualitativa/`) y el panel (`api/panel/`). El prefijo `alpha` (`alpha_job.py`, `data/*.alpha.yaml`) marca lo vigente; el nombre es histórico |
| `segunlaia/api/panel/` | el panel: una aplicación FastAPI que sirve una pantalla estática (`static/`) y su API de lectura |
| `scripts/` | los pasos del pipeline que se corren a mano (menciones, jueces, índice, vistas) |
| `infra/` | `crear_bigquery.py` y los esquemas de las tablas (`infra/esquemas/`) |
| `despliegue/` | lo que se usa para desplegar en Google Cloud: las imágenes (`Dockerfile.*`, que se construyen desde la raíz con `docker build -f despliegue/Dockerfile.panel .`), sus builds de Cloud Build, el manifiesto del servicio del panel y la configuración de Firestore |
| `data/` | el universo medido: marcas, rubros y preguntas |
| `tests/` | la suite, con respuestas de ejemplo escritas a mano en `tests/fixtures/` |
| `docs/` | instalación, medición propia, el formato del paquete de datos, arquitectura, fundamentos de la medición y preguntas frecuentes |

## Universo medido

El catálogo de `data/brands.alpha.yaml` tiene 726 marcas: 677 por las que se
pregunta y 49 que solo agrupan a otras, en «Grupos o Holdings». Las categorías
por las que se pregunta son 59, más la categoría especial «Grupos o Holdings»;
hay 13 reactivos y 3 registros (`base`, `financiero`, `laboral`). Con
BigQuery, la portada del panel cuenta las marcas por las que se pregunta y sus
rubros («677 marcas en 59 rubros»); con un paquete de datos, cuenta las marcas
y los rubros que el paquete trae (con el de noviembre, 203 marcas en 20
rubros). Los rubros publicados, en
[`docs/PREGUNTAS_FRECUENTES.md`](docs/PREGUNTAS_FRECUENTES.md).

## De dónde lee el panel

El panel lee una medición ya calculada: de BigQuery (respuestas, menciones,
índice, fuentes y extracciones), con credenciales de Google Cloud, o de un
**paquete de datos** en archivos, sin cuentas ni credenciales. El repositorio trae un paquete de
muestra con datos ficticios (`tests/fixtures/paquete_muestra/`); el formato
está en [`docs/PAQUETE_DE_DATOS.md`](docs/PAQUETE_DE_DATOS.md), y qué
significa cada columna de `puntajes.csv` (puntaje, puesto, presencia,
prominencia…), en su sección
[«Archivos de dimensión»](docs/PAQUETE_DE_DATOS.md#archivos-de-dimensión).

### Datos de noviembre: un ejemplo para probar el panel

El paquete `segunlaia-paquete-2026-11.zip`, adjunto a la versión de datos
`datos-2026-11` en GitHub, contiene datos del levantamiento de **noviembre de
2026**, con 20 rubros. Se proporciona como ejemplo para probar el panel;
no representa una medición actualizada ni contiene todos los datos originales.
Es distinto del pequeño paquete ficticio de los tests.

Con la instalación del [Inicio rápido](#inicio-rápido), desde la raíz del
repositorio:

```sh
# Descargar los datos de ejemplo; no se generan nuevas respuestas ni hay gasto de API.
gh release download datos-2026-11 --repo artool-spa/artool-segunlaia \
  --pattern segunlaia-paquete-2026-11.zip --dir .
# (sin la CLI de GitHub: curl -LO https://github.com/artool-spa/artool-segunlaia/releases/download/datos-2026-11/segunlaia-paquete-2026-11.zip)
unzip segunlaia-paquete-2026-11.zip
.venv/bin/python -m segunlaia.paquete_de_datos.esquema paquete-datos-2026-11
.venv/bin/python -m segunlaia.api.panel.paquete paquete-datos-2026-11
```

y abrir `http://localhost:8080/panel`. El código del repositorio no incluye el
paquete: se descarga de la versión de datos `datos-2026-11`, también desde la
sección Releases del repositorio en GitHub. Sin logos, el panel muestra un
monograma por marca; cómo descargarlos está en
[Logos (opcional)](#logos-opcional).

Incluye puntajes, las fuentes que cada IA citó y análisis cualitativo, con
las respuestas de las IA en fragmentos citados: los que el panel muestra en
la zona cualitativa. En una respuesta corta, esos fragmentos pueden
cubrir casi todo su texto; el manifiesto lo mide (`guardia_cobertura`,
explicada en
[`docs/PAQUETE_DE_DATOS.md`](docs/PAQUETE_DE_DATOS.md#guardia_cobertura)).
El panel abierto desde este paquete no ofrece la
lectura de cada respuesta como texto corrido. Al validarlo, el validador
termina con la línea «cobertura máxima de las citas sobre una respuesta: …
(dato informativo)»: la mayor parte del texto de una misma respuesta que
cubren sus fragmentos publicados.

Los datos del paquete están bajo la licencia
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/deed.es)
(atribución, sin uso comercial); el código sigue bajo MIT. Atribución
sugerida: «Según la IA, de Artool (https://segunlaia.artool.cl)». Qué cubre
cada licencia está en [`LICENSE-DATOS.md`](LICENSE-DATOS.md).

La invitación es a recoger datos propios. Para leer cada respuesta entera y
explorar un rubro con información nueva, hay que volver a ejecutar la
medición con un proyecto de Google Cloud y claves propias de los proveedores,
siguiendo [`docs/MEDICION.md`](docs/MEDICION.md). Se puede empezar por un solo
rubro, usando las marcas y las preguntas del repositorio; el panel conectado a
esa corrida en BigQuery muestra cada respuesta. Un paquete exportado de esa
corrida tiene el mismo formato que el de noviembre: fragmentos citados y
fuentes.

### Logos (opcional)

Los logos no vienen con el código ni con el paquete. Se descargan, en un
entorno aparte, después de descomprimir el paquete de noviembre:

```sh
python3.12 -m venv .venv-logos
.venv-logos/bin/pip install -r scripts/logos/requirements.txt
# Para fuentes SVG: brew install librsvg (macOS),
# o sudo apt-get install librsvg2-bin (Debian/Ubuntu).
.venv-logos/bin/python scripts/logos/descargar_catalogo.py \
  --paquete paquete-datos-2026-11 --buscar-faltantes \
  --reporte logos-descarga.json
# Elegir el papel claro u oscuro de cada logo descargado, conservando las
# medidas de los que no se descargaron.
.venv-logos/bin/python segunlaia/api/panel/tinta_de_logo.py assets/logos --conservar-ausentes \
  --tabla assets/fondo_de_logo.json
```

El catálogo
[`data/brand_logos.yaml`](data/brand_logos.yaml) registra la fuente de cada
uno; el comando descarga las imágenes a `assets/logos/` y conserva los
archivos que ya existen. No usa buckets internos ni servicios pagos. Todo lo
que escriben estos pasos (los logos, su tabla de papeles
`assets/fondo_de_logo.json`, que el panel lee antes que la del repositorio,
el paquete y los reportes) queda fuera del control de versiones: después de
seguirlos, `git status` no muestra cambios. Las
marcas sin una fuente pública verificada figuran en el catálogo con el campo
`pendiente`; esas y las descargas que fallen quedan como pendientes en
`logos-descarga.json`, con su motivo. Con `--buscar-faltantes`, el comando
busca candidatos en los sitios de esas marcas y los guarda en
`logos-candidatos/`, fuera de `assets/logos/`: hay que revisarlos
visualmente antes de darlos por buenos. Sin un archivo utilizable, el panel
muestra el monograma; después de una primera descarga, alrededor de una de
cada cinco marcas sigue así (sin fuente verificada, o porque su sitio bloquea
la descarga), y el reporte dice el motivo de cada una. El procedimiento de búsqueda y revisión está en
[`scripts/logos/README.md`](scripts/logos/README.md). Al añadir logos con el
panel ya abierto, reiniciarlo y recargar la página.

| qué se quiere hacer | qué se necesita |
| :- | :- |
| Instalar y correr los tests | Python 3.12 y git. Sin cuentas ni claves |
| Usar el matcher, las fórmulas o los cargadores del universo como biblioteca | Python 3.12. Sin cuentas ni claves |
| Cambiar marcas, rubros y preguntas | Python 3.12; los tests validan los YAML |
| Ver el panel desde un paquete de datos | Python 3.12. Sin cuentas ni claves: `python -m segunlaia.api.panel.paquete <carpeta>` |
| Ver el panel en local con BigQuery | lo anterior, más un proyecto de Google Cloud con BigQuery, credenciales locales (`gcloud auth application-default login`) y una medición cargada |
| Producir una medición propia | un proyecto de Google Cloud con BigQuery y las claves de cada proveedor de IA, a su costo (unos US$ 40 un rubro); guía en [`docs/MEDICION.md`](docs/MEDICION.md), que termina empaquetando la corrida ([sección 3.13](docs/MEDICION.md#313-empaquetar-la-corrida)) |
| Construir la imagen del panel | Docker y una carpeta `assets/logos/` con al menos un archivo |
| Desplegar en Cloud Run | un proyecto propio con BigQuery, Firestore, Firebase Authentication y Artifact Registry |

La guía paso a paso de cada alternativa está en
[`docs/INSTALACION.md`](docs/INSTALACION.md).

## Instalación completa y tests

La instalación completa trae lo necesario para medir y para correr la suite:

```sh
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -n auto -q
```

El CI prueba en Ubuntu con Python 3.12; cómo instalar Python 3.12 y el SDK de
Google Cloud en macOS y Linux está en [`docs/INSTALACION.md`](docs/INSTALACION.md#1-requisitos).

La suite se invoca desde la raíz del repositorio, con `python -m pytest` o con
`pytest` a secas. No llama a ningún servicio pago: usa respuestas de ejemplo escritas a mano (`tests/fixtures/`). Los
tests que leen servicios reales llevan la marca `servicio_real` y quedan fuera
por omisión. Los de navegador necesitan Node y un Chrome sin interfaz; sin
ellos se saltan.

Para una pasada rápida, sin navegador (entre 2 y 8 minutos con `-n auto`,
según el equipo):

```sh
SEGUNLAIA_CHROME=/no/existe .venv/bin/python -m pytest -n auto -q
```

Se saltan los tests que abren un Chrome sin interfaz para mirar la pantalla
(unos 900): miran cómo se ve el panel, no lo que calcula. La suite completa,
con ellos, tarda unos minutos más.

## Configuración

Las variables que lee el código están en `.env.example`, sin valores. No hay
proyecto por omisión: sin `GCP_PROJECT` (o `BQ_PROJECT`) el código falla con
un mensaje que dice qué definir. Cada quien usa su propio proyecto de Google
Cloud y sus propias claves de los proveedores, a su costo. La lista de las que
usa el panel, incluidas algunas que `.env.example` no trae, está en
[`docs/INSTALACION.md`](docs/INSTALACION.md#variables-de-entorno).

## Jueces y regla de familia

La polaridad de cada mención (positiva, negativa, mixta o neutra) la deciden
por mayoría tres modelos que actúan como jueces, uno por empresa:
`gpt-6-luna` (OpenAI), `gemini-3.8-flash` (Google) y `claude-opus-5-5`
(Anthropic). Están definidos en `segunlaia/scoring/polaridad.py`.

Los tres votan en las seis plataformas, también en la de su propia empresa
(la regla de familia, que lo impide, viene desactivada). Por qué, y cómo
activarla con un cuarto juez, está en
[`docs/FUNDAMENTOS.md`, «Regla de familia»](docs/FUNDAMENTOS.md#regla-de-familia).

## Licencia

- **El código y todo lo que está en este repositorio** (incluidos `data/`, la
  documentación y los fixtures de los tests, con el paquete ficticio): MIT.
  Ver `LICENSE`.
- **Los datos de las mediciones publicados como paquete** (los adjuntos de las
  versiones de datos, como `segunlaia-paquete-2026-11.zip`):
  [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/deed.es).
  Atribución sugerida: «Según la IA, de Artool (https://segunlaia.artool.cl)».
  Ver [`LICENSE-DATOS.md`](LICENSE-DATOS.md).
