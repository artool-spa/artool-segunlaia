"""URLs de fuente que NO son la fuente: envoltorios de redirección.

Algunas superficies no citan la URL del sitio sino un REDIRECTOR propio. La
fuente real está detrás de un `Location`, y el envoltorio caduca. Esto tiene
tres consecuencias, y este módulo cubre las tres en un solo lugar porque
comparten el mismo hecho de base — el registro de prefijos de `REDIRECTORES`:

1. **El dominio derivado miente.** `domain` (C1) se deducía del netloc de la
   URL; para una URL envuelta eso da el host del redirector, no el sitio
   citado. `dominio_de_fuente()` es la regla corregida y `models.
   normalize_sources` la usa. Ver "LA CONDICIÓN ES EL ENVOLTORIO" abajo.
2. **La fuente real se pierde si no se rescata a tiempo.** `resolver()`
   pide la `Location` y la guarda en la tabla lateral `urls_resueltas`.
3. **El defecto es invisible a un chequeo de presencia.** `domain` venía
   POBLADO (con el host de Google), así que pasaba cualquier validación de
   "no está vacío" y se leía como un hallazgo —un dominio con 37.046
   citas— en vez de como un defecto. `auditar_fuentes()` es la guarda.

LA CONDICIÓN ES EL ENVOLTORIO, NO LA PLATAFORMA (medido, 2026-09-22).
Es tentador escribir "si platform == 'gemini', el dominio sale del title".
Sobre `raw_responses` eso es falso, y el 2×2 no deja lugar a duda:

    method    envoltorio  title con forma de dominio      n   dominios
    api       sí          sí                         37.046          1
    scraped   no          no                          1.382        306

`platform='gemini'` son DOS superficies. El brazo `api` entrega el
envoltorio y pone el dominio en `title` (37.046 de 37.046, sin nulos ni
espacios). El brazo `scraped` —el actor de Apify— entrega la URL real y
completa, y su `title` es el título del artículo ("Mejores bancos de Chile
en 2026: ranking y comparativa | Rankia"). Atar la regla a la plataforma
arreglaría las 37.046 y ROMPERÍA las 1.382, cambiando 306 dominios
correctos por títulos de artículo en minúsculas. La condición correcta es
la forma de la URL, y así el registro de prefijos gobierna a la vez de
dónde sale el dominio y a qué URL se le pide la Location: una sola lista,
imposible de dejar a medias.

NUNCA SE TOCA EL SITIO DE DESTINO. `resolver()` hace un `HEAD` al
redirector y lee el `Location`. No sigue la redirección y no descarga
contenido: no somos un crawler y no queremos parecerlo. Esa propiedad está
fijada por test (`TestResolver::test_no_pide_el_destino_final`).
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class Redirector:
    """Una familia de URLs que envuelve a la fuente real.

    `dominio_en` declara de dónde sale el dominio real cuando la URL está
    envuelta: `'title'` si la superficie lo pone ahí (el caso de Gemini),
    `'icono'` si sale del ícono de la fuente (`faviconV2?url=<sitio>`, el
    caso de Google AI Mode), o `None` si no lo entrega en ninguna parte.
    Con `None`, `domain` queda vacío a propósito: un dominio vacío es
    honesto, mientras que el host del redirector es una respuesta falsa que
    además pasa por buena.

    `metodo` es el verbo con que `resolver` le pide la `Location`: hay
    redirectores que a `HEAD` responden 200 sin redirigir.
    `resolver_por_defecto=False` deja el envoltorio fuera de la jornada de
    resolución salvo que se pida explícitamente (`incluir_opcionales`).
    """
    prefijo: str
    superficie: str
    dominio_en: str | None
    por_que: str
    metodo: str = "HEAD"
    resolver_por_defecto: bool = True


# EL REGISTRO. Agregar una superficie que envuelva sus URLs es agregar una
# entrada acá y nada más: `dominio_de_fuente`, `resolver` y `auditar_fuentes`
# leen todas de esta tupla.
#
# Gemini es exacta: barrido el prefijo contra las seis superficies de
# `raw_responses` (2026-09-22), aparece 37.046 veces y todas son
# `gemini/api`. Las "sospechosas" que da un grep por la palabra "redirect"
# son rutas legítimas de sitios reales, no envoltorios.
#
# `google.com/goto` apareció en noviembre de 2026: SerpApi empezó a entregar
# `references[].link` de Google AI Mode envuelto. Antes, 0 de 30.349 fuentes
# guardadas de google_ai_mode (todas las corridas, medido el 2026-11-17).
#
# `google.com/searchviewer/` NO es un envoltorio y no va acá: es la ficha de
# un lugar en Google, responde 200 a HEAD y a GET (medido el 2026-11-17), y
# su ícono dice google.com. Las 146 de `alpha-v1-20260919` tienen
# `domain='google.com'`, y así siguen.
REDIRECTORES: tuple[Redirector, ...] = (
    Redirector(
        prefijo="https://vertexaisearch.cloud.google.com/grounding-api-redirect/",
        superficie="gemini/api",
        dominio_en="title",
        por_que=(
            "groundingMetadata.grounding_chunks[].web.uri es un redirector "
            "EFÍMERO de Vertex AI Search, no el sitio citado. `web.domain` "
            "—que existe en el SDK— viene null siempre, y el dominio real "
            "aparece en `web.title`."
        ),
    ),
    Redirector(
        prefijo="https://www.google.com/goto?",
        superficie="google_ai_mode/api",
        dominio_en="icono",
        por_que=(
            "Desde noviembre de 2026 SerpApi entrega references[].link de "
            "Google AI Mode (y los links «Sitio web» de las tarjetas) como "
            "google.com/goto?url=<token cifrado>. El token no contiene la "
            "URL; el sitio citado viene en source_icon "
            "(faviconV2?url=<sitio>), sin la ruta. GET responde 302 a la "
            "página exacta; HEAD responde 200 sin Location."
        ),
        metodo="GET",
        # Seguir el 302 es opcional (decisión del equipo): el dominio ya sale del
        # ícono, y la página exacta solo se pide si alguien lo activa.
        resolver_por_defecto=False,
    ),
)

@dataclass(frozen=True)
class Proxy:
    """Un servicio que muestra el sitio citado a través de su propio host,
    sin ser un redirector: el link sigue abriendo (no caduca), así que es la
    URL final, pero su host no es el sitio. Si la superficie entrega el
    ícono del sitio, el dominio sale de ahí; si no, queda el host del proxy.
    """
    prefijo: str
    por_que: str


# translate.google.com: 230 fuentes guardadas (201 de google_ai_mode/api,
# con ícono; 29 de claude/api, sin ícono). En las 201 el ícono coincide con
# el host del parámetro `u=` (medido el 2026-11-17), y el link sigue
# respondiendo 302 hacia `<sitio>.translate.goog` dos meses después.
PROXIES: tuple[Proxy, ...] = (
    Proxy(
        prefijo="https://translate.google.com/translate?",
        por_que=(
            "Google AI Mode cita páginas en inglés traducidas por "
            "translate.google.com; el sitio citado está en `u=` y en el "
            "ícono de la fuente."
        ),
    ),
)


def proxy_de(url: str | None) -> Proxy | None:
    u = url or ""
    return next((p for p in PROXIES if u.startswith(p.prefijo)), None)


# El destino del proxy de translate: la página traducida se sirve desde
# `<sitio codificado>.translate.goog`, con el sitio escrito en la primera
# etiqueta del host («.» pasa a «-» y un «-» original pasa a «--»):
# `www-reuters-com.translate.goog` es `www.reuters.com`. Ningún link así
# llegó todavía en `raw_responses` (0 en `alpha-v1-20260919` y 0 en
# `beta-v1-20261119`, medido el 2026-11-19), pero es adonde redirige
# translate.google.com y su host esconde el sitio igual que el proxy.
SUFIJO_TRANSLATE_GOOG = ".translate.goog"


def es_host_de_traductor(host: str | None) -> bool:
    """translate.google.<tld> o `*.translate.goog`: hosts que nunca son el
    sitio citado."""
    h = (host or "").lower().removeprefix("www.")
    return h.startswith("translate.google.") or h.endswith(SUFIJO_TRANSLATE_GOOG)


def dominio_de_translate_goog(url: str | None) -> str:
    """El sitio que esconde un host `*.translate.goog`, sin `www.`, o `''` si
    el host no tiene esa forma o lo decodificado no parece un dominio."""
    host = _host_de(url or "")
    if not host.endswith(SUFIJO_TRANSLATE_GOOG):
        return ""
    codificado = host[: -len(SUFIJO_TRANSLATE_GOOG)]
    if "." in codificado:
        return ""
    sitio = (codificado.replace("--", "\0").replace("-", ".")
             .replace("\0", "-").removeprefix("www."))
    return sitio if tiene_forma_de_dominio(sitio) else ""


# Un dominio: etiquetas alfanuméricas separadas por puntos, y la ÚLTIMA
# —el TLD— alfabética de 2 o más letras. Deliberadamente estricto: sin
# espacios, sin '/', sin ':'. Lo que no pasa este filtro es un título de
# artículo o un fragmento de IP, y ahí preferimos un dominio vacío antes que
# basura que se lea como dato.
#
# EL TLD ALFABÉTICO NO ES DECORACIÓN (caso real, aportado por el operador el
# 2026-09-22). Tres fuentes de `gemini/api` traen `title='163.247.80'`, un
# fragmento de IP. Sin esta restricción pasaban como dominio y producían un
# `domain` inválido EN SILENCIO — poblado, plausible, y contaminando el
# agregado: exactamente la clase de defecto que este módulo existe para
# cerrar. Con ella, `domain` queda vacío y `auditar_fuentes` lo marca.
#
# Solo se restringe la ÚLTIMA etiqueta. Las demás pueden ser numéricas y en
# la tabla lo son a menudo: `13.cl`, `1ta.cl`, `10-ranking.org`,
# `20minutos.es`, `247wallst.com`. Medido sobre las 37.046 fuentes envueltas
# de `gemini/api`: la restricción rechaza esas 3 y NINGUNA otra — los otros
# 37.043 titles (2.944 dominios distintos) pasan igual.
_FORMA_DE_DOMINIO = re.compile(
    r"^[a-z0-9]([a-z0-9\-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]*[a-z0-9])?)*\.[a-z]{2,}$"
)


def redirector_de(url: str | None) -> Redirector | None:
    """El `Redirector` que envuelve esta URL, o None si es una URL directa."""
    u = url or ""
    for r in REDIRECTORES:
        if u.startswith(r.prefijo):
            return r
    return None


def es_envoltorio(url: str | None) -> bool:
    return redirector_de(url) is not None


def tiene_forma_de_dominio(texto: str | None) -> bool:
    """Si `texto` PARECE un dominio. No resuelve DNS ni valida el TLD: el
    punto es distinguir 'latercera.com' de 'Mejores bancos de Chile | Rankia'."""
    return bool(_FORMA_DE_DOMINIO.match((texto or "").strip().lower()))


def dominio_de_url(url: str | None) -> str:
    """Dominio normalizado de una URL directa (netloc sin `www.`)."""
    return urlparse(url or "").netloc.removeprefix("www.")


def _host_de(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _parametro_url(url: str | None, nombre: str = "url") -> str:
    """El valor de `<nombre>=` en la query (ya decodificado), o `''`."""
    try:
        return (parse_qs(urlparse(url or "").query).get(nombre) or [""])[0]
    except ValueError:
        return ""


def _sitio_valido(dominio: str) -> bool:
    """Un dominio que puede ser el sitio citado detrás de un proxy."""
    return tiene_forma_de_dominio(dominio) and not es_host_de_traductor(dominio)


def dominio_de_icono(icono: str | None) -> str:
    """Dominio del sitio en un ícono `faviconV2?url=<sitio>` de Google, o
    `''` si el ícono no tiene esa forma (p. ej. una imagen en línea de
    serpapi.com). Medido sobre las 30.349 fuentes de google_ai_mode
    guardadas antes de noviembre: el host del ícono coincide con el de la
    URL en todas salvo 201, que son proxies de translate.google.com donde
    el ícono trae el sitio real."""
    if "/faviconV2" not in urlparse(icono or "").path:
        return ""
    sitio = _parametro_url(icono)
    return _host_de(sitio) if sitio.startswith(("http://", "https://")) else ""


def dominio_de_fuente(title: str | None, url: str | None,
                      icono: str | None = None) -> str:
    """El dominio real de una fuente — la regla C1 corregida.

    URL directa  → netloc sin `www.` (regla C1 de siempre; el ícono no se
                   mira), salvo un traductor de Google, cuyo host no es el
                   sitio citado: en un proxy declarado (`PROXIES`,
                   translate.google.com) el sitio del ícono, o si no el del
                   parámetro `u=` (Claude cita sin ícono), o como último
                   recurso el host del proxy; en `*.translate.goog`, el
                   sitio codificado en el host.
    URL envuelta → el dominio que la superficie puso en `title` (Gemini), o
                   en el ícono (Google AI Mode; si no hay ícono utilizable,
                   el `url=` del redirector cuando trae una URL legible).
                   Nunca el host del redirector.

    Si la URL está envuelta y el `title` NO tiene forma de dominio, el
    resultado es `''`. Es deliberado: devolver el host del redirector sería
    volver a plantar el defecto que esta función existe para arreglar, con
    el agravante de que un `domain` poblado pasa cualquier chequeo de
    presencia. Un vacío se ve. Hoy son 3 de 37.046 (`title='163.247.80'`, un
    fragmento de IP), y `auditar_fuentes` los cuenta como
    `envoltorio_sin_dominio` para que no sean un vacío silencioso. La URL se
    conserva intacta, así que esas fuentes se rescatan igual por
    `urls_resueltas`: se pierde el dominio, no la fuente.
    """
    r = redirector_de(url)
    if r is None:
        p = proxy_de(url)
        if p is not None:
            en_u = _parametro_url(url, "u")
            for c in (dominio_de_icono(icono),
                      _host_de(en_u) if en_u.startswith(("http://", "https://")) else ""):
                if _sitio_valido(c):
                    return c
        return dominio_de_translate_goog(url) or dominio_de_url(url)
    if r.dominio_en == "title" and tiene_forma_de_dominio(title):
        return (title or "").strip().lower().removeprefix("www.")
    if r.dominio_en == "icono":
        en_url = _parametro_url(url)
        candidatos = (dominio_de_icono(icono),
                      _host_de(en_url) if en_url.startswith(("http://", "https://")) else "")
        host_envoltorio = dominio_de_url(r.prefijo)
        for c in candidatos:
            if tiene_forma_de_dominio(c) and c != host_envoltorio:
                return c
    return ""


# ---------------------------------------------------------------------------
# Resolución de los envoltorios a su destino real
# ---------------------------------------------------------------------------

TABLA_RESUELTAS = "urls_resueltas"

#: Estados que NO se vuelven a pedir: la pregunta ya tiene respuesta.
ESTADOS_TERMINALES = frozenset({"ok", "sin_redireccion", "redireccion_sin_destino"})


def es_terminal(estado: str) -> bool:
    """Un estado es terminal si reintentarlo no puede cambiar la respuesta.

    `ok` y `sin_redireccion` son respuestas del redirector. Los 4xx también
    (un 404 no se cura esperando), salvo el 429 (demasiadas peticiones). Lo transitorio —timeout, error de red,
    5xx— NO es terminal y se vuelve a pedir en la próxima jornada: perder
    una fuente por un blip de red sería exactamente el descarte silencioso
    que este módulo existe para evitar. Ojo con el orden: el redirector
    caduca, así que un reintento tardío puede llegar a un 404 legítimo; eso
    queda registrado como tal, no como un vacío.
    """
    if estado == "http_429":   # demasiadas peticiones: se reintenta
        return False
    return estado in ESTADOS_TERMINALES or bool(re.fullmatch(r"http_4\d\d", estado))


@dataclass(frozen=True)
class Resolucion:
    """El resultado de preguntarle a UN redirector por su destino."""
    url_redirectora: str
    url_final: str | None
    estado: str


def _head_sin_seguir(url: str, timeout: float) -> tuple[int, str | None]:
    """Un `HEAD` al redirector que NO sigue la redirección.

    Devuelve `(codigo, location)`. Que no siga la redirección no es un
    detalle de eficiencia: seguirla significaría pedirle la página al sitio
    citado, que es precisamente lo que no hacemos.
    """
    class _NoSeguir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None  # urllib deja de seguir y devuelve la respuesta 3xx

    opener = urllib.request.build_opener(_NoSeguir)
    try:
        resp = opener.open(urllib.request.Request(url, method="HEAD"), timeout=timeout)
    except urllib.error.HTTPError as e:  # 4xx/5xx llegan como excepción
        return e.code, e.headers.get("Location")
    with resp:
        return resp.status, resp.headers.get("Location")


def _get_sin_seguir(url: str, timeout: float) -> tuple[int, str | None]:
    """Como `_head_sin_seguir`, con GET: para redirectores que a HEAD
    responden 200 sin redirigir (google.com/goto). Tampoco sigue la
    redirección ni lee el cuerpo: solo el código y la `Location`."""
    class _NoSeguir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoSeguir)
    try:
        resp = opener.open(urllib.request.Request(url, method="GET"), timeout=timeout)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers.get("Location")
    with resp:
        return resp.status, resp.headers.get("Location")


def transporte_para(url: str | None):
    """El transporte que corresponde al redirector de `url` (HEAD por omisión)."""
    r = redirector_de(url)
    return _get_sin_seguir if r is not None and r.metodo == "GET" else _head_sin_seguir


def resolver(url: str, abrir=None, timeout: float = 25.0) -> Resolucion:
    """Pide el destino de UN envoltorio. Nunca lanza: declara el estado.

    `abrir` es el transporte, inyectable: los tests pasan uno falso y la
    suite corre sin red. Su contrato es `(url, timeout) -> (codigo, location)`.
    Sin él, se usa el que declara el redirector (`transporte_para`).
    """
    if abrir is None:
        abrir = transporte_para(url)
    try:
        codigo, location = abrir(url, timeout)
    except TimeoutError:
        return Resolucion(url, None, "timeout")
    except Exception as e:  # noqa: BLE001 — la gracia es no perder ninguna
        nombre = type(e).__name__
        estado = "timeout" if "timeout" in nombre.lower() else f"error_{nombre}"
        return Resolucion(url, None, estado)
    if 300 <= codigo < 400:
        if location:
            return Resolucion(url, location, "ok")
        return Resolucion(url, None, "redireccion_sin_destino")
    if 200 <= codigo < 300:
        return Resolucion(url, None, "sin_redireccion")
    return Resolucion(url, None, f"http_{codigo}")


def resolver_muchas(urls, abrir=None, timeout: float = 25.0,
                    hilos: int = 12) -> list[Resolucion]:
    """Resuelve en paralelo, conservando el orden de entrada.

    Materializa TODO en memoria: sirve para un puñado de URLs y para los
    tests. Para una jornada real usa `resolver_en_lotes`, que va
    entregando de a poco — ver por qué en `LIMITE_PAYLOAD_BQ`."""
    return [r for lote in resolver_en_lotes(
        urls, abrir=abrir, timeout=timeout, hilos=hilos,
        tamano_lote=len(list(urls)) or 1, limite_bytes=None) for r in lote]


# `insertAll` de BigQuery rechaza cualquier petición sobre 10 MB, y el
# rechazo es de la petición ENTERA: no se guarda ni una fila.
#
# Acumular todas las resoluciones en memoria y mandarlas en UNA sola llamada
# falla con el rezago de una jornada (decenas de miles de URLs):
#
#   400 Request payload size exceeds the limit: 10485760 bytes
#
# Las URLs se resuelven —las peticiones se hacen, la red se usa— y no se
# guarda ninguna; un proceso recurrente repite el fallo en cada pasada sin
# que nada avise. Y como los redirectores caducan, lo no guardado a tiempo
# puede quedar irrecuperable.
#
# POR QUÉ NO ALCANZA CON CONTAR FILAS. Una fila pesa ~350 bytes, así que el
# techo cae cerca de las 30.000 y un lote de 2.000 parece seguro. Pero eso
# es una proporción medida, no una garantía: `url_final` no tiene largo
# acotado y basta un puñado de destinos largos para mover el promedio. El
# corte es por filas Y por bytes, y el de bytes es el que hace que la
# promesa sea estructural en vez de estadística.
LIMITE_PAYLOAD_BQ = 10 * 1024 * 1024
#: Margen bajo el límite duro: el peso real de la petición lleva encima el
#: envoltorio JSON del cliente, que no medimos acá.
LIMITE_BYTES_LOTE = int(LIMITE_PAYLOAD_BQ * 0.8)
TAMANO_LOTE = 2000


def _peso(resolucion: Resolucion) -> int:
    """Bytes aproximados que ocupa esta fila en el payload."""
    return len(json.dumps(
        {"url_redirectora": resolucion.url_redirectora,
         "url_final": resolucion.url_final, "estado": resolucion.estado,
         "resuelto_en": "2026-09-23 00:00:00"}, ensure_ascii=False,
    ).encode()) + 2  # la coma y el espacio que los separa en el array


def resolver_en_lotes(urls, abrir=None, timeout: float = 25.0,
                      hilos: int = 12, tamano_lote: int = TAMANO_LOTE,
                      limite_bytes: int | None = LIMITE_BYTES_LOTE):
    """Genera lotes de `Resolucion` A MEDIDA QUE SE RESUELVEN.

    Que sea un generador es el punto: quien lo consume escribe cada lote
    antes de pedir el siguiente, así que un fallo a mitad de camino
    conserva lo ya escrito en vez de perderlo entero. Combinado con el
    anti-join de `sql_pendientes`, la corrida siguiente retoma justo donde
    quedó: lo escrito no se vuelve a pedir.

    Corta por `tamano_lote` filas o por `limite_bytes`, lo que llegue
    primero. `limite_bytes=None` desactiva el corte por peso (solo para
    tests y para `resolver_muchas`).

    LAS DOS COMPUERTAS NO HACEN LO MISMO, y la redundancia es deliberada.
    Verificado por mutación (2026-09-23): agrandar `tamano_lote` a diez
    millones SOBREVIVE sola —el corte por bytes la tapa— pero tumbar las
    DOS juntas pone 6 tests en rojo con el 400 exacto de producción. O sea:

    · `limite_bytes` es la que sostiene la promesa contra `insertAll`. Es
      la única que no depende de cuánto pese una fila.
    · `tamano_lote` acota otras dos cosas que los bytes no: la memoria que
      se retiene entre escrituras, y **cuánto trabajo se rehace si el
      proceso muere** — el lote en curso se resolvió pero no se alcanzó a
      escribir, así que se vuelve a pedir en la corrida siguiente.

    El orden de entrada se conserva: `pool.map` entrega en orden.
    """
    urls = list(urls)
    if not urls:
        return
    with ThreadPoolExecutor(max_workers=min(hilos, len(urls))) as pool:
        lote: list[Resolucion] = []
        peso = 0
        for r in pool.map(lambda u: resolver(u, abrir, timeout), urls):
            p = _peso(r)
            # `lote and` no es defensivo de más: sin él, una fila que por sí
            # sola supere el límite haría un yield vacío en cada vuelta y el
            # generador no avanzaría nunca. Así esa fila sale sola y es
            # BigQuery quien la rechaza, con su mensaje, en vez de un cuelgue.
            if lote and (len(lote) >= tamano_lote
                         or (limite_bytes is not None and peso + p > limite_bytes)):
                yield lote
                lote, peso = [], 0
            lote.append(r)
            peso += p
        if lote:
            yield lote


# --- BigQuery: la tabla lateral -------------------------------------------
#
# La resolución va a una tabla LATERAL, no a una columna de `raw_responses`.
# Tres razones: las fuentes viven en un campo anidado y modificarlo obliga a
# reescribir la tabla entera; la resolución no es parte de la respuesta del
# proveedor sino un artefacto posterior con su propia procedencia y su
# propio reloj; y una tabla lateral se rehace sin tocar el dato original.
#
# Es un LOG DE INTENTOS, append-only: un mismo envoltorio puede tener varias
# filas si el primer intento fue transitorio (ver `es_terminal`). Para
# consumirla, `sql_destino_por_url` se queda con el intento más reciente.

def sql_crear_tabla(project: str, dataset: str, tabla: str = TABLA_RESUELTAS) -> str:
    return f"""
CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (
  url_redirectora STRING NOT NULL,
  url_final       STRING,
  estado          STRING NOT NULL,
  resuelto_en     TIMESTAMP NOT NULL
) OPTIONS(description="Destino real de las URLs de fuente envueltas en un redirector. Los envoltorios son EFÍMEROS: esta tabla los rescata antes de que caduquen. Log de intentos (append-only): un envoltorio puede tener varias filas si el intento fue transitorio; usar el resuelto_en más reciente. Se une a raw_responses por url_redirectora.")
""".strip()


def _literal(valor: str) -> str:
    """Literal de cadena de BigQuery, escapado."""
    return "'" + str(valor).replace("\\", "\\\\").replace("'", "\\'") + "'"


def sql_pendientes(project: str, dataset: str, tabla: str = TABLA_RESUELTAS,
                   fuente: str = "raw_responses", limite: int | None = None,
                   incluir_opcionales: bool = False,
                   run_id: str | None = None,
                   plataformas: tuple[str, ...] | list[str] | None = None) -> str:
    """Los envoltorios que todavía no tienen respuesta.

    Idempotencia: el anti-join excluye los que ya tienen un estado TERMINAL.
    Correrlo dos veces seguidas devuelve vacío la segunda; correrlo tras un
    timeout vuelve a pedir esa URL y solo esa.

    Los redirectores con `resolver_por_defecto=False` (google.com/goto)
    quedan fuera salvo `incluir_opcionales=True`.

    `run_id` y `plataformas` acotan los pendientes a una corrida y a las
    plataformas que capturó (el cierre de cada captura). Sin ellos, todo el
    dataset. `plataformas=()` no deja pasar nada.
    """
    condiciones = " OR ".join(
        f"STARTS_WITH(s.url, '{r.prefijo}')" for r in REDIRECTORES
        if r.resolver_por_defecto or incluir_opcionales
    ) or "FALSE"
    terminales = ", ".join(f"'{e}'" for e in sorted(ESTADOS_TERMINALES))
    tope = f"\nLIMIT {limite}" if limite else ""
    acota = ""
    if run_id is not None:
        acota += f" AND run_id = {_literal(run_id)}"
    if plataformas is not None:
        lista = ", ".join(_literal(p) for p in plataformas) or "NULL"
        acota += f" AND platform IN ({lista})"
    return f"""
SELECT DISTINCT s.url AS url
FROM `{project}.{dataset}.{fuente}`, UNNEST(sources) s
LEFT JOIN (
  SELECT DISTINCT url_redirectora
  FROM `{project}.{dataset}.{tabla}`
  WHERE estado IN ({terminales})
     OR (REGEXP_CONTAINS(estado, r'^http_4\\d\\d$') AND estado != 'http_429')
) r ON r.url_redirectora = s.url
WHERE ({condiciones}) AND r.url_redirectora IS NULL{acota}{tope}
""".strip()


def sql_destino_por_url(project: str, dataset: str,
                        tabla: str = TABLA_RESUELTAS) -> str:
    """Un destino por envoltorio: el intento más reciente gana."""
    return f"""
SELECT url_redirectora, url_final, estado, resuelto_en
FROM (
  SELECT *, ROW_NUMBER() OVER (
    PARTITION BY url_redirectora ORDER BY resuelto_en DESC) AS _n
  FROM `{project}.{dataset}.{tabla}`
)
WHERE _n = 1
""".strip()


def filas_para_bq(resoluciones, ahora: str | None = None) -> list[dict]:
    ts = ahora or time.strftime("%Y-%m-%d %H:%M:%S")
    return [{"url_redirectora": r.url_redirectora, "url_final": r.url_final,
             "estado": r.estado, "resuelto_en": ts} for r in resoluciones]


def resolver_jornada(client, project: str, dataset: str, *, limite: int | None = None,
                     abrir=None, hilos: int = 12,
                     tabla: str = TABLA_RESUELTAS,
                     tamano_lote: int = TAMANO_LOTE,
                     incluir_opcionales: bool = False,
                     run_id: str | None = None,
                     plataformas: tuple[str, ...] | list[str] | None = None,
                     hasta: float | None = None,
                     al_lote=None) -> dict[str, int]:
    """Una pasada completa: crear tabla si falta, pedir lo pendiente,
    resolverlo y escribirlo. Se corre después de cada jornada del goteo.

    Devuelve el conteo por estado. Idempotente: sin pendientes no pide nada
    a la red ni escribe nada.

    ESCRIBE POR LOTES, A MEDIDA QUE AVANZA, y no al final. Ver por qué
    en `LIMITE_PAYLOAD_BQ`: una sola llamada con el rezago entero supera el
    límite de `insertAll` y BigQuery rechaza la petición COMPLETA, así que
    se resuelven decenas de miles de URLs —gastando red y quemando
    redirectores efímeros— y no se guarda ninguna. Escribiendo por lotes, un
    fallo a mitad de camino conserva todo lo anterior, y el anti-join de
    `sql_pendientes` hace que la corrida siguiente pida solo el resto.

    `hasta` (reloj `time.monotonic`) corta ENTRE lotes: lo que no alcanzó
    queda pendiente. `al_lote()` se llama tras cada lote escrito (latidos).
    """
    client.query(sql_crear_tabla(project, dataset, tabla)).result()
    urls = [fila["url"] for fila in client.query(
        sql_pendientes(project, dataset, tabla, limite=limite,
                       incluir_opcionales=incluir_opcionales,
                       run_id=run_id, plataformas=plataformas)).result()]
    if not urls:
        return {}
    destino = f"{project}.{dataset}.{tabla}"
    conteo: Counter = Counter()
    escritas = 0
    # Rebanadas de `tamano_lote`: cerrar el generador de `resolver_en_lotes`
    # espera a todo su pool, así que el corte por `hasta` solo es real si
    # nunca se encolan más URLs que un lote.
    for i in range(0, len(urls), tamano_lote):
        if hasta is not None and time.monotonic() >= hasta:
            break
        for lote in resolver_en_lotes(urls[i:i + tamano_lote], abrir=abrir,
                                      hilos=hilos, tamano_lote=tamano_lote):
            errores = client.insert_rows_json(destino, filas_para_bq(lote))
            if errores:
                # Cuántas quedaron guardadas NO es adorno: dice que el trabajo
                # anterior está a salvo y que reintentar pide solo el resto.
                raise RuntimeError(
                    f"BigQuery rechazó filas de {tabla} tras escribir {escritas} "
                    f"con éxito: {errores[:3]}")
            escritas += len(lote)
            conteo.update(r.estado for r in lote)
            if al_lote is not None:
                al_lote()
    return dict(conteo)


#: Tope de tiempo de la resolución de cierre, en segundos. Lo que no alcance
#: queda pendiente y lo resuelve la siguiente ejecución del mismo RUN_ID.
PRESUPUESTO_CIERRE_S = 1200.0


def resolver_al_cierre(client, project: str, dataset: str, run_id: str,
                       plataformas, env, *, latir=None, abrir=None,
                       reloj=time.monotonic, log=None) -> dict | None:
    """La resolución que corre al final de cada ejecución de la captura.

    Resuelve los envoltorios pendientes de `run_id` en `plataformas` (las
    que esta ejecución capturó). NUNCA lanza: un fallo se registra y la
    captura sigue siendo lo que era. Devuelve el conteo por estado, o None
    si estaba apagada, no había plataformas o falló.

    `RESOLVER_CITAS=off` la apaga; `RESOLVER_CITAS_MAX_S` acota su duración.
    """
    import logging
    log = log or logging.getLogger("segunlaia.redirectores")
    if (env.get("RESOLVER_CITAS") or "on").strip().lower() == "off":
        log.info("resolución de citas al cierre DESACTIVADA (RESOLVER_CITAS=off)")
        return None
    plataformas = sorted(set(plataformas))
    if not plataformas:
        return None
    try:
        maximo = float(env.get("RESOLVER_CITAS_MAX_S") or PRESUPUESTO_CIERRE_S)
        log.info("resolviendo citas pendientes de %s en %s (máx. %.0f s)",
                 run_id, plataformas, maximo)
        conteo = resolver_jornada(
            client, project, dataset, run_id=run_id, plataformas=plataformas,
            abrir=abrir, hasta=reloj() + maximo, al_lote=latir)
        log.info("citas resueltas al cierre: %s", conteo or "sin pendientes")
        return conteo
    except Exception:
        log.exception(
            "la resolución de citas FALLÓ; lo capturado está a salvo y las "
            "URLs quedan pendientes (la siguiente ejecución del mismo RUN_ID "
            "o scripts/resolver_urls.py las resuelve)")
        return None


# ---------------------------------------------------------------------------
# La guarda
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Hallazgo:
    tipo: str
    superficie: str
    detalle: str
    n: int

    def __str__(self) -> str:
        return f"[{self.tipo}] {self.superficie}: {self.detalle} (n={self.n})"


def auditar_fuentes(filas, umbral: float = 0.5, minimo: int = 50) -> list[Hallazgo]:
    """Busca el defecto que este módulo arregla, por si vuelve en silencio.

    El defecto original vivió desde el primer día y no lo encontró un test
    sino una persona mirando un agregado, porque `domain` venía POBLADO: un
    chequeo de presencia lo daba por bueno y el resultado se leía como un
    hallazgo espectacular ("un dominio con 37.046 citas") en vez de como lo
    que era. Esta función chequea CONTENIDO, no presencia.

    Dos señales, sobre filas C1 (`platform`, `method`, `sources`):

    · `dominio_concentrado` — una superficie cuyas fuentes se amontonan en
      un único dominio por sobre `umbral`. Es el síntoma de un envoltorio no
      declarado, y no necesita saber nada del envoltorio para verlo: una
      superficie sana reparte miles de dominios (perplexity: 8.911; claude:
      5.471). Habría disparado el día uno con gemini/api al 100%.
    · `envoltorio_sin_resolver` — una fuente cuya URL SÍ es un envoltorio
      declarado pero cuyo `domain` quedó igual al host del envoltorio. Eso
      significa que `dominio_de_fuente` no se aplicó: regresión del arreglo.
    · `envoltorio_sin_dominio` — una fuente envuelta cuyo `title` no era un
      dominio, así que `domain` quedó vacío a propósito. No es un error: es
      el caso declarado (hoy 3 de 37.046, `title='163.247.80'`). Se marca
      para que sea VISIBLE en vez de un vacío que nadie cuenta, y para que
      un salto en ese número avise de que la superficie cambió de forma.

    `minimo` evita que una muestra chica dispare por azar: con 3 fuentes,
    que las 3 compartan dominio no dice nada.
    """
    hallazgos: list[Hallazgo] = []
    por_superficie: dict[str, Counter] = {}
    sin_resolver: Counter = Counter()
    sin_dominio: Counter = Counter()
    for fila in filas:
        superficie = f"{fila.get('platform')}/{fila.get('method')}"
        cuenta = por_superficie.setdefault(superficie, Counter())
        for s in fila.get("sources") or []:
            dominio = s.get("domain") or ""
            cuenta[dominio] += 1
            r = redirector_de(s.get("url"))
            if r is None:
                continue
            if dominio == dominio_de_url(r.prefijo):
                sin_resolver[superficie] += 1
            elif not dominio:
                sin_dominio[superficie] += 1
    # Un hallazgo POR SUPERFICIE con su conteo, no uno por fuente: en el
    # caso malo esto son decenas de miles de filas, y una lista así no la
    # lee nadie — se vuelve ruido y se apaga.
    for superficie, n in sorted(sin_resolver.items()):
        hallazgos.append(Hallazgo(
            "envoltorio_sin_resolver", superficie,
            f"{n} fuentes con `domain` igual al host del envoltorio en vez "
            f"del sitio citado — dominio_de_fuente no se aplicó", n))
    for superficie, n in sorted(sin_dominio.items()):
        hallazgos.append(Hallazgo(
            "envoltorio_sin_dominio", superficie,
            f"{n} fuentes envueltas cuyo `title` no es un dominio: se "
            f"rescatan por `urls_resueltas`, no por `domain`", n))
    for superficie, cuenta in sorted(por_superficie.items()):
        total = sum(cuenta.values())
        if total < minimo:
            continue
        dominio, n = cuenta.most_common(1)[0]
        if n / total >= umbral:
            hallazgos.append(Hallazgo(
                "dominio_concentrado", superficie,
                f"{n / total:.1%} de las fuentes caen en un solo dominio "
                f"({dominio!r}) — señal de un envoltorio no declarado en "
                f"REDIRECTORES", n))
    return hallazgos
