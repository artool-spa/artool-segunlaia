# Instalación y uso

Esta guía parte de cero: clonar, instalar, correr la suite y, según lo que se
quiera hacer, usar los módulos de medición, levantar el panel, construir su
imagen o desplegarlo con un proyecto propio de Google Cloud.

## Qué se puede hacer sin credenciales

El panel lee una medición ya calculada, de una de dos fuentes: BigQuery, que
exige credenciales de Google Cloud (sin ellas el proceso termina con
`DefaultCredentialsError`, también en el modo local sin login), o un paquete
de datos en archivos, que no exige ninguna. El repositorio trae un paquete de
muestra con datos ficticios.

| alternativa | credenciales | sección |
| :- | :- | :- |
| Instalar y correr la suite | ninguna | [1](#1-requisitos) a [3](#3-correr-la-suite) |
| Usar los módulos de medición como biblioteca | ninguna | [4](#4-usar-los-módulos-de-medición-como-biblioteca) |
| Cambiar marcas, rubros y preguntas | ninguna | [5](#5-cambiar-marcas-rubros-y-preguntas) |
| Ver el panel en local | Google Cloud con una medición en BigQuery | [6](#6-ver-el-panel-en-local) |
| Ver el panel desde un paquete de datos | ninguna | [6](#desde-un-paquete-de-datos) y [`PAQUETE_DE_DATOS.md`](PAQUETE_DE_DATOS.md) |
| Producir una medición propia | Google Cloud y las claves de los proveedores de IA | [7](#7-producir-una-medición-propia) y [`MEDICION.md`](MEDICION.md) |
| Construir la imagen del panel | ninguna para construir; Google Cloud para correrla con datos | [8](#8-construir-la-imagen-del-panel) |
| Desplegar en Cloud Run | proyecto propio con BigQuery, Firestore y Firebase | [9](#9-desplegar-en-cloud-run) |

## 1. Requisitos

| requisito | versión | para qué |
| :- | :- | :- |
| Python | 3.12 (`requires-python = ">=3.12"`; probado con 3.12.14; la imagen del panel y el CI usan 3.12) | todo |
| git | cualquiera reciente | clonar |
| Node | probado con 26.7; el repositorio no fija versión | solo los tests de navegador (arneses `.mjs`) |
| Chrome sin interfaz | `chrome-headless-shell` de Playwright o Puppeteer, o un Chrome o Chromium instalado | solo los tests de navegador |
| Docker | el repositorio no fija versión | solo para construir la imagen del panel |
| Google Cloud SDK (`gcloud`) | cualquiera reciente | solo para credenciales locales y despliegue |

Las versiones de las dependencias de Python están en `pyproject.toml`. Los SDK
de los proveedores de IA van fijados a una versión exacta.

**Sistema operativo.** El CI corre en Ubuntu (`ubuntu-latest`) con Python 3.12.
Se usa también en macOS. Windows no está probado. Los comandos de las guías son
de un shell tipo bash o zsh.

### Instalar los requisitos

**macOS** (con [Homebrew](https://brew.sh)):

```sh
brew install python@3.12 git gh
brew install --cask gcloud-cli
```

`gcloud-cli` trae `gcloud` y `bq`. Si la fórmula no existe en la versión de
Homebrew que se tiene, el instalador oficial está en
<https://cloud.google.com/sdk/docs/install>.

**Linux** (Debian y Ubuntu; Ubuntu 24.04 trae Python 3.12 en sus
repositorios):

```sh
sudo apt-get update
sudo apt-get install -y python3.12 python3.12-venv git curl gh \
  apt-transport-https ca-certificates gnupg
curl https://packages.cloud.google.com/apt/doc/apt-key.gpg \
  | sudo gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg
echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
  | sudo tee /etc/apt/sources.list.d/google-cloud-sdk.list
sudo apt-get update
sudo apt-get install -y google-cloud-cli
```

El paquete `google-cloud-cli` trae `gcloud` y `bq`. En una distribución cuyos
repositorios no tengan Python 3.12, se instala desde el instalador de la
distribución o con una herramienta como `pyenv` o `uv`.

**Comprobación:**

```sh
python3.12 --version   # Python 3.12.x
gcloud --version       # lista Google Cloud SDK
bq version             # imprime la versión de bq
git --version
```

## 2. Clonar e instalar

```sh
git clone https://github.com/artool-spa/artool-segunlaia segunlaia
cd segunlaia
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

El extra `dev` agrega pytest, pytest-xdist, pytest-cov y jsonschema. La imagen
del panel instala solo las dependencias base.

Para solo ver el panel con un paquete de datos (sección 6) alcanza una
instalación mínima, sin las bibliotecas de Google Cloud ni las de los
proveedores de IA:

```sh
.venv/bin/pip install --no-deps -e .
.venv/bin/pip install 'fastapi>=0.115' 'uvicorn>=0.30' 'pyyaml>=6.0' 'httpx==0.28.1'
```

El segundo comando avisa que faltan dependencias del proyecto: es lo esperado,
porque el panel con un paquete no las usa. La instalación completa
(`pip install -e '.[dev]'`, arriba) es para medir y para correr la suite.

## 3. Correr la suite

```sh
.venv/bin/python -m pytest -n auto -q
```

- Se invoca desde la raíz del repositorio, como `python -m pytest` o con el
  ejecutable `.venv/bin/pytest` a secas: la configuración (`pythonpath` en
  `pyproject.toml`) pone la raíz en la ruta de importación, que
  `tests/conftest.py` necesita.
- No necesita credenciales ni red: los proveedores responden desde
  `tests/fixtures/`.
- Lo que lee servicios reales (BigQuery, Firestore, Storage, Cloud Run, APIs de
  los proveedores) lleva la marca `servicio_real` y queda fuera por omisión.
  Para incluirlo: `-m ""` (todo) o `-m servicio_real` (solo eso).
- Los tests de navegador buscan primero `chrome-headless-shell` en las cachés
  de Playwright y Puppeteer y después un Chrome o Chromium instalado.
  `SEGUNLAIA_CHROME=/ruta/al/binario` fuerza uno; una ruta que no existe los
  salta a todos:

  ```sh
  SEGUNLAIA_CHROME=/no/existe .venv/bin/python -m pytest -n auto -q
  ```

- Para correr solo el panel: `.venv/bin/python -m pytest -n auto -q tests/api/panel`.
- **Duración.** Sin navegador (el comando con `SEGUNLAIA_CHROME=/no/existe`
  de arriba) la suite tarda entre 2 y 8 minutos con `-n auto`, según el
  equipo, y es la suite rápida para el día a día. Salta los tests que abren
  un Chrome sin interfaz para mirar la pantalla (unos 900): miran cómo se ve
  el panel, no lo que calcula. La suite completa, con ellos, tarda unos
  minutos más.
  Los arneses de mutación (`tests/**/mutacion_*.py`) no corren con pytest: se
  lanzan a mano, uno por uno, y ninguna de las dos variantes los incluye.
- Al terminar, la suite comprueba que no quedó vivo ningún navegador de las
  pruebas, y para eso lista los procesos (`/proc` o `ps`). En un entorno que
  no deja listarlos (algunos sandbox), una corrida que no lanzó navegadores
  termina normalmente; una que sí los lanzó falla con
  `NO SE PUDO COMPROBAR QUE NO QUEDARAN NAVEGADORES`. Las pruebas de navegador
  se corren donde `ps` funcione, o se saltan con `SEGUNLAIA_CHROME=/no/existe`.

## 4. Usar los módulos de medición como biblioteca

El matcher, las fórmulas y los cargadores del universo son Python puro y no
necesitan credenciales. Por ejemplo, las menciones de marcas en un texto:

```python
from pathlib import Path

from segunlaia.config import load_alpha_categories, load_alpha_brands
from segunlaia.scoring.menciones import MatcherAlias

categorias = load_alpha_categories(Path("data/categories.alpha.yaml"))
marcas = load_alpha_brands(Path("data/brands.alpha.yaml"), categorias)
matcher = MatcherAlias(marcas)

texto = "En Chile destacan Banco de Chile, BancoEstado y Santander."
print(matcher.apariciones(texto, plataforma="chatgpt", sources=[],
                          categoria_id="banca"))
# {'bancoestado': [(34, 45)], 'santander-chile': [(48, 57)], 'banco-de-chile': [(18, 32)]}
```

Se corre desde la raíz del repositorio (las rutas de `data/` son relativas).
`plataforma` es obligatoria: el matcher enmascara de forma distinta según la
plataforma que dio la respuesta.

| módulo | qué hace |
| :- | :- |
| `segunlaia/config.py` | carga y valida marcas, categorías y reactivos |
| `segunlaia/scoring/menciones.py` | el matcher de alias (`MatcherAlias`) y su `matcher_version` |
| `segunlaia/scoring/formula.py`, `listas.py`, `grupos.py` | las fórmulas del índice, el empate por lista y el puntaje de los grupos |
| `segunlaia/scoring/piso_ruido.py` | el piso de ruido entre pares de marcas |
| `segunlaia/providers/` | un proveedor por plataforma, detrás de `HarvestProvider` |

Los modelos de cada proveedor tienen un valor por omisión en
`segunlaia/providers/api_providers.py` (`DEFAULT_MODELS`), que es el de la
primera prueba. La captura publicada no los usa: `segunlaia/alpha_job.py`
fija sus propios modelos en `MODELOS_CAPTURA_V2` y se los pasa a cada
proveedor. Quien use un proveedor suelto debe pasar el modelo que quiere.

`docs/ARQUITECTURA.md` describe cómo encajan y `docs/FUNDAMENTOS.md`, el
fundamento empírico de las fórmulas.

## 5. Cambiar marcas, rubros y preguntas

El universo vive en tres archivos que se editan a mano:

| archivo | qué define |
| :- | :- |
| `data/brands.alpha.yaml` | las marcas: `brand_id`, nombre, alias, categoría o categorías, marca madre, tipo de entidad |
| `data/categories.alpha.yaml` | los rubros: nombre, frases con que se pregunta, sujeto, regulador, reactivos omitidos |
| `data/reactivos.alpha.yaml` | las preguntas (reactivos), sus registros y sus variantes de texto |

Los logos de las marcas se declaran en `data/brand_logos.yaml`; los archivos
van en `assets/logos/` (la carpeta no viene en el repositorio). Sin logo, el
panel muestra un monograma.

Al cambiarlos:

- Los cargadores de `segunlaia/config.py` rechazan un YAML mal formado y la
  suite valida el universo: correrla después de cada cambio.
- Cambiar los alias cambia el `matcher_version` (lleva una huella de las
  marcas), así que las menciones se vuelven a calcular con el rótulo nuevo.
- `data/humo/` es un subconjunto de una marca y una categoría para una captura
  de prueba barata: `BRANDS_PATH=data/humo/brands.humo.yaml` y
  `CATEGORIES_PATH=data/humo/categories.humo.yaml` (sección 7).

## 6. Ver el panel en local

Necesita un proyecto de Google Cloud con un dataset de BigQuery que ya tenga
una medición calculada (sección 7) y credenciales locales:

```sh
gcloud auth application-default login
```

El modo local sin login (`PANEL_PRODUCTO_DEV_NO_AUTH=1`) evita Firebase y no
necesita una base de Firestore, pero sí BigQuery:

```sh
GCP_PROJECT=<su-proyecto> \
BQ_DATASET=<su-dataset> \
RUN_ID=<su-corrida> \
MATCHER_VERSION=<su-matcher-version> \
PANEL_PRODUCTO_DEV_NO_AUTH=1 \
PORT=8080 \
.venv/bin/python -m segunlaia.api.panel
```

Después se abre `http://localhost:8080/panel`.

- En modo local el servidor escucha solo en `127.0.0.1`, acepta cualquier
  token y usa valores neutros (`ejemplo.org`) para el dominio y el
  administrador. Las llamadas a la API siguen exigiendo el encabezado
  `Authorization: Bearer <cualquier valor>`; la pantalla lo manda sola. Si
  detecta que corre en Cloud Run, se niega a arrancar.
- Las fuentes citadas y la zona cualitativa salen de BigQuery. Lo que el
  panel desplegado lee de Firestore (qué sitios y cuentas son oficiales de
  cada marca y las decisiones de moderación de la zona cualitativa) queda
  vacío en modo local si el proyecto no tiene una base de Firestore: la
  sección de fuentes se muestra sin marcar sitios oficiales y la zona
  cualitativa, sin ocultar ningún ítem. Al arrancar o en la primera ficha se
  imprime un `AVISO` que lo dice. Desplegado, una lectura de Firestore que
  falla no se tolera: esas dos secciones responden error.
- La zona cualitativa aparece si la corrida tiene extracciones
  ([`MEDICION.md`, sección 6.1](MEDICION.md#61-zona-cualitativa-opcional)) y
  `EXTRACTOR_VERSION` es la versión con que se extrajeron.
- `RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`, `SUPRESIONES_VERSION` y
  `EXTRACTOR_VERSION` forman el **pin**: qué medición se sirve. Sus valores por
  omisión (en `segunlaia/api/panel/store.py`) nombran la medición original,
  que no existe en un proyecto propio: hay que declarar los de la medición
  propia (`scripts/pin_de_la_corrida.py` los imprime). Con un pin que no coincide con ninguna fila, el panel arranca pero
  no tiene qué mostrar.
- Sin `GCP_PROJECT` el arranque falla con `ConfiguracionFaltante`; sin
  credenciales, con `DefaultCredentialsError`.

### Desde un paquete de datos

Un paquete de datos ([`PAQUETE_DE_DATOS.md`](PAQUETE_DE_DATOS.md)) levanta el
panel sin Google Cloud ni credenciales, y con la instalación mínima de la
sección 2. El repositorio trae uno de muestra, con un rubro y dos marcas
ficticias:

```sh
.venv/bin/python -m segunlaia.paquete_de_datos.esquema tests/fixtures/paquete_muestra
.venv/bin/python -m segunlaia.api.panel.paquete tests/fixtures/paquete_muestra
```

Después se abre `http://localhost:8080/panel`. Para usar otro puerto se agrega
`--puerto` (por ejemplo, `--puerto 8090`); este modo no lee `PORT`. Cómo se arma el paquete de una
medición propia: [`MEDICION.md`, sección 3.13](MEDICION.md#313-empaquetar-la-corrida).

Las lecturas del panel y los logos llevan `Cache-Control` de cinco minutos.
Al reiniciar el panel con otra corrida, otro paquete o logos nuevos en el
mismo puerto, el navegador puede mostrar durante ese tiempo lo anterior; una
recarga forzada (o una ventana privada) muestra lo nuevo.

## 7. Producir una medición propia

La guía completa está en [`MEDICION.md`](MEDICION.md): claves de cada
plataforma, proyecto y BigQuery, un rubro primero (unos US$ 40) con su
estimación, la medición completa y cómo apuntar el panel a la corrida.

En corto, una medición es una corrida (`RUN_ID`) de la batería sobre las seis
plataformas, más los pasos que derivan de ella lo que el panel lee:

1. `infra/crear_bigquery.py --sin-permisos`: dataset y tablas.
2. `python -m segunlaia.alpha_job` con `infra/captura.env`: la captura
   (`SOLO_ESTIMAR=on` da el costo sin gastar; `SIN_ESCRIBIR_BQ=on` sí paga).
3. `CORRIDAS_PROPIAS`: un YAML que declara la corrida.
4. `scripts/poblar_menciones.py`: las menciones (sin costo).
5. `scripts/rejuicio_p6.py`, `jueces_p6_sincrono.py` y
   `escribir_rejuicio_p6.py`: los jueces.
6. `scripts/crear_vistas_iniciales.py`: las vistas.
7. `scripts/poblar_indice.py`: el índice.
8. `scripts/pin_de_la_corrida.py`: el pin del panel (sección 6).
9. `python -m segunlaia.paquete_de_datos.exportar`: el paquete de datos de la
   corrida ([`MEDICION.md`, sección 3.13](MEDICION.md#313-empaquetar-la-corrida)).

Los que gastan dinero son **secos por omisión**: muestran qué harían y
cuánto costaría, y solo gastan con una opción explícita.

## 8. Construir la imagen del panel

```sh
docker build -f despliegue/Dockerfile.panel -t segunlaia-panel .
```

- `despliegue/Dockerfile.panel` copia `assets/` y comprueba en el build que
  `assets/logos/` tenga al menos un archivo. El repositorio no trae esa
  carpeta: hay que crearla con los logos propios (los nombres de archivo que
  declara `data/brand_logos.yaml`) antes de construir.
- La imagen instala solo las dependencias base, escucha en el puerto 8080 y
  arranca con `python -m segunlaia.api.panel`.
- Para correrla con datos necesita las mismas variables que en la sección 6
  (sin el modo local, que solo escucha en `127.0.0.1` dentro del contenedor) y
  credenciales de Google Cloud dentro del contenedor.

## 9. Desplegar en Cloud Run

`despliegue/service.panel.yaml` es el manifiesto del servicio (Knative). Trae valores de
ejemplo (`mi-proyecto`, `ejemplo.org`) que hay que reemplazar por los propios,
y le faltan variables que el panel exige:

| qué | dónde |
| :- | :- |
| imagen | `image:` (Artifact Registry del proyecto propio); `despliegue/cloudbuild.panel.yaml` la construye con Cloud Build |
| cuenta de servicio | `serviceAccountName:`, con lectura en el dataset (`crear_bigquery.py --cuenta-panel <cuenta>`) y acceso a Firestore |
| proyecto | `GCP_PROJECT` (y `BQ_PROJECT`, `BQ_DATASET` si difieren); el manifiesto no las trae |
| pin | `RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`, `SUPRESIONES_VERSION` de la medición propia |
| login | `DOMINIO_PERMITIDO`, `ADMIN_DE_ARRANQUE` (obligatorias), `FIREBASE_API_KEY`, `FIREBASE_APP_ID`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_PROJECT_ID`, `FIREBASE_AUTH_DOMINIOS` |
| roles | `ROLES_GCP_PROJECT`: la colección de roles en Firestore (base `(default)`) |
| sitio sin login | `PORTADA_PUBLICA_HOSTS`: los hosts que sirven el panel sin sesión, solo con los rubros publicados |
| logos | `BUCKET_DE_LOGOS` (opcional): un bucket de Cloud Storage con logos |

- El login es Firebase Authentication con Google: hay que registrar una app web
  en el proyecto de Firebase y autorizar los dominios del servicio.
- `despliegue/firestore.rules` niega todo acceso desde el navegador; el servidor entra con
  su cuenta de servicio. `scripts/aplicar_reglas_firestore.sh` las despliega.
- `PANEL_PRODUCTO_DEV_NO_AUTH` no puede ir en un despliegue: el panel se niega
  a arrancar si la detecta en Cloud Run.

## Variables de entorno

`.env.example` trae, sin valores y con una línea de qué es cada una, las
variables que hacen falta, agrupadas por uso: ver el panel desde un paquete
(ninguna), medir y desplegar el panel propio. Las opcionales de la captura
están en el docstring de `segunlaia/alpha_job.py`. Las del panel:

| variable | obligatoria | qué es |
| :- | :- | :- |
| `GCP_PROJECT` | sí | proyecto de Google Cloud |
| `BQ_PROJECT` | no | proyecto de BigQuery, si difiere de `GCP_PROJECT` |
| `BQ_DATASET` | no | dataset; por omisión `segunlaia` |
| `DOMINIO_PERMITIDO` | sí, fuera del modo local | dominio de correo que entra sin rol dado de alta |
| `ADMIN_DE_ARRANQUE` | sí, fuera del modo local | correo con rol de administrador aunque no haya roles |
| `RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`, `SUPRESIONES_VERSION`, `EXTRACTOR_VERSION` | en la práctica, sí | el pin de la medición (sección 6) |
| `FIREBASE_API_KEY`, `FIREBASE_APP_ID`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_PROJECT_ID`, `FIREBASE_AUTH_DOMINIOS` | para el login real | configuración web de Firebase |
| `PORT` | no | puerto del servidor; por omisión 8080. El panel con un paquete no lo lee: usa `--puerto` |
| `PANEL_CACHE_SEGUNDOS` | no | cuánto guarda en memoria lo que lee de BigQuery |
| `BUCKET_DE_LOGOS`, `LOGOS_DIR`, `BRAND_LOGOS` | no | de dónde salen los logos |
| `PLACES_API_KEY` | no | fotos de las fichas de lugar de Google AI Mode (cada foto se cobra) |

También las lee el panel:

| variable | qué es |
| :- | :- |
| `PANEL_PRODUCTO_DEV_NO_AUTH` | `1` enciende el modo local sin login (solo `127.0.0.1`) |
| `PORTADA_PUBLICA_HOSTS` | hosts que sirven el panel sin sesión |
| `ROLES_GCP_PROJECT` | proyecto de la colección de roles en Firestore |
| `FIRESTORE_DATABASE` | base de Firestore de los datos; vacía es `(default)` |
| `BUCKET_DE_FEEDBACK` | bucket de las imágenes del botón de opinar |
