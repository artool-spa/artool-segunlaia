"""Restaura los logos de un paquete de datos desde las fuentes públicas del catálogo.

Uso, desde la raíz del repositorio y con las dependencias de
`scripts/logos/requirements.txt` (más `rsvg-convert` para las fuentes SVG):

    python scripts/logos/descargar_catalogo.py --paquete <carpeta-del-paquete> \
        [--buscar-faltantes] [--hilos N] [--reporte logos-descarga.json] \
        [--candidatos logos-candidatos]

Qué hace, por cada `brand_id` del paquete (los de `visibilidad.json`,
`confiabilidad.json` y `recomendacion.json`):

1. Si el archivo de la fila de `data/brand_logos.yaml` ya está en
   `assets/logos/`, lo conserva. Si supera `PIXELES_MAXIMOS`, lo pasa por
   `normalizar.py` (512×256) para que el panel lo pueda medir y servir.
2. Si no está, descarga la URL HTTP(S) del campo `fuente` de la fila, la
   valida con Pillow, la normaliza con `normalizar.py` y la guarda en
   `assets/logos/`. Una referencia `gs://` no se intenta nunca: es un bucket
   interno, no una fuente pública.
3. Las filas con `pendiente` (sin fuente pública verificada) y las que fallan
   quedan pendientes en el reporte, con su motivo. Las filas con
   `confianza: ninguna` no tienen logo a propósito: el panel dibuja el
   monograma.
4. Con `--buscar-faltantes`, para cada pendiente busca candidatos en los
   sitios de la marca: los que nombra la fila del catálogo, los de `seeds.py`
   y los sitios oficiales que declara el paquete (`comunes/oficiales.json`).
   Busca el `logo` del JSON-LD, imágenes identificadas como logo, SVG del
   encabezado y, como último recurso, los íconos que declara el sitio. Los
   candidatos se guardan **fuera de `assets/logos/`** (en `--candidatos`) y
   el reporte los marca con revisión visual requerida: venir del sitio de la
   marca no garantiza que sea su logo.

Las URL rechazadas tras mirar la imagen viven en
`decisiones/rechazados_reincorporacion.json` y no se descargan ni se proponen
otra vez. No usa buckets internos, credenciales ni servicios pagados.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as _dt
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
CATALOGO = RAIZ / "data" / "brand_logos.yaml"
DESTINO = RAIZ / "assets" / "logos"
RECHAZOS = AQUI / "decisiones" / "rechazados_reincorporacion.json"

#: El tope de píxeles con que el panel lee un PNG (`tinta_de_logo.PIXELES_MAXIMOS`).
PIXELES_MAXIMOS = 1_500_000
HILOS_POR_OMISION = 6
HILOS_MAXIMOS = 12
TIEMPO_DE_ESPERA = 20
#: Lo más que se lee de una respuesta: un logo no pesa más.
BYTES_MAXIMOS = 15 * 1024 * 1024
SITIOS_POR_MARCA = 4
CANDIDATOS_POR_MARCA = 3
#: Segundos de espera antes de cada reintento de un HTTP 429 (demasiadas solicitudes).
ESPERAS_429 = (5, 15, 30)
_dormir = time.sleep

#: Wikimedia exige un agente identificado; los sitios de las marcas suelen
#: rechazar uno que no parezca un navegador.
AGENTE_WIKIMEDIA = "SegunLaIA-logos/1.0 (descarga de logos de marcas; python-urllib)"
AGENTE_NAVEGADOR = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

FIRMA_PNG = b"\x89PNG\r\n\x1a\n"
_URL = re.compile(r"https?://[^\s'\"<>)]+")
_DOMINIO = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:cl|com|org|net|co|io|mx|es|ar|pe|uy|br|aero))\b")
#: Hosts que aparecen en las fuentes pero no son el sitio de la marca.
_NO_SON_SITIO = ("wikimedia.org", "wikipedia.org", "wikidata.org", "googleapis.com",
                 "cloudfront.net", "duckduckgo.com", "google.com", "gstatic.com",
                 "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
                 "youtube.com", "wp.com", "cdn")


# ── Catálogo, paquete y rechazos ─────────────────────────────────────────


def cargar_catalogo(ruta: Path = CATALOGO) -> dict[str, dict]:
    import yaml

    crudo = yaml.safe_load(Path(ruta).read_text(encoding="utf-8")) or {}
    filas = crudo.get("logos") if isinstance(crudo, dict) else crudo
    return {f["brand_id"]: f for f in filas or [] if isinstance(f, dict) and f.get("brand_id")}


def marcas_del_paquete(carpeta: Path) -> list[str]:
    """Los `brand_id` únicos de los puntajes del paquete."""
    carpeta = Path(carpeta)
    if not (carpeta / "visibilidad.json").is_file():
        raise FileNotFoundError(f"{carpeta}: no tiene visibilidad.json; ¿es la carpeta del paquete?")
    ids: set[str] = set()
    for nombre in ("visibilidad.json", "confiabilidad.json", "recomendacion.json"):
        ruta = carpeta / nombre
        if ruta.is_file():
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            ids.update(f["brand_id"] for f in datos.get("puntajes", []) if f.get("brand_id"))
    return sorted(ids)


def sitios_oficiales_del_paquete(carpeta: Path) -> dict[str, list[str]]:
    """`{brand_id: [dominio, ...]}` de `comunes/oficiales.json` (solo `tipo: sitio`)."""
    ruta = Path(carpeta) / "comunes" / "oficiales.json"
    if not ruta.is_file():
        return {}
    salida: dict[str, list[str]] = {}
    for d in json.loads(ruta.read_text(encoding="utf-8")):
        clave = (d.get("clave") or "").strip().lower()
        if d.get("tipo") == "sitio" and clave and "/" not in clave:
            salida.setdefault(d.get("brand_id"), []).append(clave)
    return salida


def cargar_rechazos(ruta: Path = RECHAZOS) -> dict[str, dict[str, str]]:
    """`{brand_id: {url: motivo}}`. El archivo guarda, por marca, una lista de
    `{url, motivo}`."""
    try:
        crudo = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    marcas = crudo.get("marcas", {}) if isinstance(crudo, dict) else {}
    return {bid: {r["url"]: r.get("motivo", "") for r in lista if r.get("url")}
            for bid, lista in marcas.items()}


def url_publica(fuente: str | None) -> str | None:
    """La primera URL HTTP(S) del campo `fuente`, o None. Nunca una `gs://`."""
    m = _URL.search(fuente or "")
    return m.group(0).rstrip(".,;") if m else None


def sitios_de_la_fila(fila: dict) -> list[str]:
    """Los dominios de la marca que nombra la fila del catálogo (`... en marca.cl: ...`)."""
    texto = (fila.get("fuente") or "").lower()
    texto = _URL.sub(lambda m: urllib.parse.urlsplit(m.group(0)).hostname or "", texto)
    salida = []
    for dom in _DOMINIO.findall(texto):
        dom = dom.removeprefix("www.")
        if not any(x in dom for x in _NO_SON_SITIO) and dom not in salida:
            salida.append(dom)
    return salida


# ── Bytes → PNG normalizado ──────────────────────────────────────────────


def corregir_declaracion_svg(datos: bytes) -> bytes:
    """Un SVG que declara UTF-16 pero viene en UTF-8 (sin BOM UTF-16): se
    corrige SOLO la declaración. `rsvg-convert` lo rechaza tal cual.

    Un UTF-16 de verdad no se toca: su BOM (`FF FE` o `FE FF`) no es UTF-8
    válido, así que no pasa la decodificación de abajo."""
    try:
        datos.decode("utf-8")
    except UnicodeDecodeError:
        return datos
    return re.sub(rb"""(<\?xml[^>]*?encoding\s*=\s*["'])utf-16(["'])""",
                  rb"\1utf-8\2", datos, count=1, flags=re.I)


def es_svg(datos: bytes) -> bool:
    cabeza = datos[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return cabeza.startswith(b"<svg") or (cabeza.startswith(b"<?xml") and b"<svg" in cabeza) \
        or (cabeza.startswith(b"<!--") and b"<svg" in cabeza) \
        or (cabeza.startswith(b"<!doctype svg"))


def pixeles_png(datos: bytes) -> int | None:
    if datos[:8] != FIRMA_PNG or datos[12:16] != b"IHDR":
        return None
    ancho, alto = struct.unpack(">II", datos[16:24])
    return ancho * alto


def _normalizador():
    if str(AQUI) not in sys.path:
        sys.path.insert(0, str(AQUI))
    import normalizar  # noqa: PLC0415 - requiere Pillow; solo cuando se convierte

    return normalizar


def a_png_normalizado(datos: bytes) -> bytes:
    """Valida la imagen y la deja como el formato de `assets/logos/` (PNG RGBA
    512×256, transparente). Lanza ValueError si no es una imagen utilizable."""
    import io

    from PIL import Image, UnidentifiedImageError

    nz = _normalizador()
    if es_svg(datos):
        datos = corregir_declaracion_svg(datos)
        with tempfile.TemporaryDirectory() as tmp:
            origen = Path(tmp) / "origen.svg"
            origen.write_bytes(datos)
            try:
                im = nz.abrir(str(origen))
            except FileNotFoundError as e:
                raise ValueError("falta rsvg-convert para convertir el SVG") from e
            except subprocess.CalledProcessError as e:
                raise ValueError("rsvg-convert no pudo convertir el SVG") from e
    else:
        try:
            im = Image.open(io.BytesIO(datos))
            im.verify()
            im = Image.open(io.BytesIO(datos))
            im.load()
        except (UnidentifiedImageError, OSError, SyntaxError) as e:
            raise ValueError(f"no es una imagen válida ({e.__class__.__name__})") from e
        if im.width * im.height > 40_000_000:
            raise ValueError(f"imagen de {im.width}×{im.height}: demasiado grande")
        if getattr(im, "n_frames", 1) > 1:
            im.seek(0)
        im = im.convert("RGBA")
    if im.width < 16 or im.height < 16:
        raise ValueError(f"imagen de {im.width}×{im.height}: demasiado chica")
    salida = io.BytesIO()
    nz.normalizar(im).save(salida, "PNG", optimize=True)
    return salida.getvalue()


def escribir_atomico(ruta: Path, datos: bytes) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_bytes(datos)
    os.replace(tmp, ruta)


# ── Red ──────────────────────────────────────────────────────────────────


def descargar(url: str, tiempo: float = TIEMPO_DE_ESPERA) -> tuple[bytes, str]:
    """`(bytes, url final)`. Solo HTTP(S): cualquier otro esquema se rechaza."""
    esquema = urllib.parse.urlsplit(url).scheme.lower()
    if esquema not in ("http", "https"):
        raise ValueError(f"esquema no permitido: {esquema or 'ninguno'}")
    host = urllib.parse.urlsplit(url).hostname or ""
    agente = AGENTE_WIKIMEDIA if host.endswith(("wikimedia.org", "wikipedia.org")) else AGENTE_NAVEGADOR
    pedido = urllib.request.Request(url, headers={
        "User-Agent": agente, "Accept": "*/*", "Accept-Language": "es-CL,es;q=0.9,en;q=0.8"})
    for espera in (*ESPERAS_429, None):
        try:
            with urllib.request.urlopen(pedido, timeout=tiempo) as r:  # noqa: S310 - esquema validado
                datos = r.read(BYTES_MAXIMOS + 1)
                if len(datos) > BYTES_MAXIMOS:
                    raise ValueError("la respuesta supera el tamaño máximo de un logo")
                return datos, r.geturl()
        except urllib.error.HTTPError as e:
            # Wikimedia y algunos sitios limitan las ráfagas con 429: se espera y se reintenta.
            if e.code != 429 or espera is None:
                raise
            _dormir(espera)
    raise AssertionError("inalcanzable")


def describir_error(e: BaseException) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"sin conexión: {e.reason}"
    if isinstance(e, TimeoutError):
        return "tiempo de espera agotado"
    return str(e) or e.__class__.__name__


# ── Candidatos en el sitio de la marca ───────────────────────────────────


@dataclass
class Candidato:
    url: str
    origen: str
    prioridad: int
    svg_en_linea: bytes | None = field(default=None, repr=False)


class _Lector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.jsonld: list[str] = []
        self.imagenes: list[tuple[str, bool, bool]] = []  # (src, es_logo, en_encabezado)
        self.iconos: list[tuple[str, int]] = []
        self._en_jsonld = False
        self._buffer: list[str] = []
        self._encabezado = 0

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._en_jsonld, self._buffer = True, []
        elif tag == "header":
            self._encabezado += 1
        elif tag == "img":
            src = a.get("src") or a.get("data-src") or a.get("data-lazy-src") or ""
            if not src and a.get("srcset"):
                src = a["srcset"].split(",")[0].strip().split(" ")[0]
            pista = " ".join((a.get("class", ""), a.get("id", ""), a.get("alt", ""), src)).lower()
            if src and not src.startswith("data:"):
                self.imagenes.append((src, "logo" in pista, self._encabezado > 0))
        elif tag == "link":
            rel = a.get("rel", "").lower()
            if "icon" in rel and a.get("href") and not a["href"].startswith("data:"):
                tam = re.findall(r"(\d+)x\d+", a.get("sizes", ""))
                lado = max((int(t) for t in tam), default=180 if "apple" in rel else 32)
                self.iconos.append((a["href"], lado))

    def handle_endtag(self, tag):
        if tag == "script" and self._en_jsonld:
            self.jsonld.append("".join(self._buffer))
            self._en_jsonld = False
        elif tag == "header" and self._encabezado:
            self._encabezado -= 1

    def handle_data(self, data):
        if self._en_jsonld:
            self._buffer.append(data)


def _logos_jsonld(nodo) -> list[str]:
    salida: list[str] = []
    if isinstance(nodo, list):
        for x in nodo:
            salida += _logos_jsonld(x)
    elif isinstance(nodo, dict):
        logo = nodo.get("logo")
        if isinstance(logo, str):
            salida.append(logo)
        elif isinstance(logo, dict):
            u = logo.get("url") or logo.get("contentUrl")
            if isinstance(u, str):
                salida.append(u)
        for k, v in nodo.items():
            if k != "logo" and isinstance(v, (list, dict)):
                salida += _logos_jsonld(v)
    return salida


_SVG_EN_LINEA = re.compile(rb"<svg\b[^>]*>.*?</svg>", re.S | re.I)


def candidatos_de_html(html: bytes, base: str) -> list[Candidato]:
    """Los candidatos a logo de una página, del más declarativo al menos."""
    texto = html.decode("utf-8", errors="replace")
    lector = _Lector()
    try:
        lector.feed(texto)
    except Exception:  # noqa: BLE001 - HTML roto: se usa lo leído hasta ahí
        pass
    salida: list[Candidato] = []
    for bloque in lector.jsonld:
        try:
            datos = json.loads(bloque)
        except ValueError:
            continue
        for u in _logos_jsonld(datos):
            salida.append(Candidato(urllib.parse.urljoin(base, u), "logo del JSON-LD", 1))
    for src, es_logo, en_encabezado in lector.imagenes:
        if not es_logo:
            continue
        url = urllib.parse.urljoin(base, src)
        if en_encabezado:
            salida.append(Candidato(url, "imagen de logo del encabezado", 2))
        else:
            salida.append(Candidato(url, "imagen identificada como logo", 3))
    for n, m in enumerate(_SVG_EN_LINEA.finditer(html)):
        apertura = m.group(0)[:300].lower()
        previo = html[max(0, m.start() - 300):m.start()].lower()
        if b"logo" in apertura or b"logo" in previo[-200:]:
            salida.append(Candidato(f"{base}#svg-{n}", "SVG en línea del sitio", 4,
                                    svg_en_linea=m.group(0)))
    for href, lado in sorted(lector.iconos, key=lambda x: -x[1]):
        salida.append(Candidato(urllib.parse.urljoin(base, href), f"ícono declarado ({lado} px)", 5))
    vistos: set[str] = set()
    unicos = []
    for c in sorted(salida, key=lambda c: c.prioridad):
        if c.url not in vistos:
            vistos.add(c.url)
            unicos.append(c)
    return unicos


# ── El trabajo por marca ─────────────────────────────────────────────────


@dataclass
class Opciones:
    destino: Path = DESTINO
    candidatos: Path | None = None
    buscar_faltantes: bool = False
    rechazos: dict = field(default_factory=dict)
    sitios_del_paquete: dict = field(default_factory=dict)
    semillas: dict = field(default_factory=dict)
    bajar: object = descargar


def _portada(sitio: str, op: Opciones, errores: list[str]) -> tuple[bytes, str] | None:
    """La portada del sitio, con y sin `www.`: hay dominios que solo responden con uno."""
    for host in (sitio, f"www.{sitio}"):
        try:
            return op.bajar(f"https://{host}/")
        except Exception as e:  # noqa: BLE001
            errores.append(f"{host}: {describir_error(e)}")
    return None


def _buscar(bid: str, fila: dict, op: Opciones) -> tuple[list[dict], list[str]]:
    """Candidatos para una marca sin logo. Devuelve (candidatos, errores)."""
    rechazadas = op.rechazos.get(bid, {})
    sitios: list[str] = []
    for s in sitios_de_la_fila(fila) + list(op.semillas.get(bid, [])) \
            + list(op.sitios_del_paquete.get(bid, [])):
        s = s.lower().removeprefix("www.")
        if s not in sitios:
            sitios.append(s)
    encontrados: list[dict] = []
    errores: list[str] = []
    for sitio in sitios[:SITIOS_POR_MARCA]:
        if len(encontrados) >= CANDIDATOS_POR_MARCA:
            break
        pagina = _portada(sitio, op, errores)
        if pagina is None:
            continue
        html, final = pagina
        for c in candidatos_de_html(html, final):
            if len(encontrados) >= CANDIDATOS_POR_MARCA:
                break
            if c.url in rechazadas or any(e["url"] == c.url for e in encontrados):
                continue
            try:
                crudo = c.svg_en_linea if c.svg_en_linea is not None else op.bajar(c.url)[0]
                png = a_png_normalizado(crudo)
            except Exception as e:  # noqa: BLE001
                errores.append(f"{c.url}: {describir_error(e)}")
                continue
            archivo = None
            if op.candidatos is not None:
                ruta = Path(op.candidatos) / f"{bid}.{len(encontrados) + 1}.png"
                escribir_atomico(ruta, png)
                archivo = str(ruta)
            encontrados.append({"url": c.url, "origen": f"{c.origen} en {sitio}",
                                "archivo": archivo, "revision_visual": "requerida"})
    return encontrados, errores


def procesar_marca(bid: str, fila: dict | None, op: Opciones) -> dict:
    """La entrada del reporte para una marca. No lanza."""
    entrada: dict = {"brand_id": bid}
    if fila is None:
        entrada.update(estado="pendiente", motivo="la marca no tiene fila en el catálogo")
        return entrada
    if fila.get("confianza") == "ninguna" or not fila.get("archivo"):
        entrada.update(estado="sin_logo", motivo=fila.get("nota") or fila.get("fuente"))
        return entrada
    nombre = Path(fila["archivo"]).name
    ruta = Path(op.destino) / nombre
    entrada["archivo"] = f"assets/logos/{nombre}"
    url = url_publica(fila.get("fuente"))
    if url:
        entrada["url"] = url
    if ruta.is_file():
        datos = ruta.read_bytes()
        px = pixeles_png(datos)
        if px is not None and px > PIXELES_MAXIMOS:
            try:
                escribir_atomico(ruta, a_png_normalizado(datos))
                entrada.update(estado="normalizado",
                               motivo=f"el archivo tenía {px} píxeles; se normalizó a 512×256")
            except Exception as e:  # noqa: BLE001
                entrada.update(estado="error", error=describir_error(e))
            return entrada
        entrada["estado"] = "existente"
        return entrada
    motivo = None
    if fila.get("pendiente"):
        motivo = str(fila["pendiente"])
    elif url is None:
        motivo = "el catálogo no registra una URL pública para este logo"
    elif url in op.rechazos.get(bid, {}):
        motivo = f"la URL del catálogo está rechazada: {op.rechazos[bid][url]}"
    else:
        try:
            datos, _ = op.bajar(url)
            escribir_atomico(ruta, a_png_normalizado(datos))
            entrada.update(estado="descargado", procedencia=fila.get("fuente"),
                           revision_visual="hecha al registrar la fuente en el catálogo")
            return entrada
        except Exception as e:  # noqa: BLE001
            motivo = f"la descarga falló: {describir_error(e)}"
    entrada.update(estado="pendiente", motivo=motivo)
    if op.buscar_faltantes:
        candidatos, errores = _buscar(bid, fila, op)
        entrada["candidatos"] = candidatos
        if errores:
            entrada["errores_de_busqueda"] = errores
        entrada["revision_visual"] = "requerida" if candidatos else None
    return entrada


def combinar_con_anterior(nuevas: list[dict], anterior: dict | None) -> list[dict]:
    """Una repetición conserva la procedencia de lo que se descargó antes: un
    archivo `existente` hereda `procedencia` y `descargado_el` de la corrida
    que lo bajó."""
    previas = {m.get("brand_id"): m for m in (anterior or {}).get("marcas", [])
               if isinstance(m, dict)}
    for m in nuevas:
        p = previas.get(m["brand_id"])
        if not p or m.get("estado") != "existente":
            continue
        for clave in ("procedencia", "descargado_el", "revision_visual"):
            if p.get(clave) and clave not in m:
                m[clave] = p[clave]
        if p.get("estado") == "descargado" and "descargado_el" not in m:
            m["descargado_el"] = (anterior or {}).get("generado")
    return nuevas


def resumir(marcas: list[dict]) -> dict:
    resumen: dict[str, int] = {}
    for m in marcas:
        resumen[m["estado"]] = resumen.get(m["estado"], 0) + 1
    return dict(sorted(resumen.items()))


def correr(paquete: Path, op: Opciones, hilos: int = HILOS_POR_OMISION,
           catalogo: dict | None = None, anterior: dict | None = None) -> dict:
    catalogo = cargar_catalogo() if catalogo is None else catalogo
    ids = marcas_del_paquete(paquete)
    with concurrent.futures.ThreadPoolExecutor(max_workers=hilos) as ex:
        marcas = list(ex.map(lambda b: procesar_marca(b, catalogo.get(b), op), ids))
    marcas = combinar_con_anterior(marcas, anterior)
    ahora = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    for m in marcas:
        if m["estado"] == "descargado":
            m["descargado_el"] = ahora
    return {"generado": ahora, "paquete": str(paquete), "marcas_del_paquete": len(ids),
            "resumen": resumir(marcas), "marcas": marcas}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="descargar_catalogo.py",
        description="Restaura los logos de un paquete desde las fuentes públicas del catálogo.")
    ap.add_argument("--paquete", required=True, type=Path, help="carpeta del paquete de datos")
    ap.add_argument("--buscar-faltantes", action="store_true",
                    help="buscar candidatos en los sitios de las marcas pendientes")
    ap.add_argument("--hilos", type=int, default=HILOS_POR_OMISION,
                    help=f"descargas en paralelo (por omisión {HILOS_POR_OMISION}, máximo {HILOS_MAXIMOS})")
    ap.add_argument("--reporte", type=Path, default=Path("logos-descarga.json"),
                    help="dónde escribir el reporte JSON (por omisión logos-descarga.json)")
    ap.add_argument("--candidatos", type=Path, default=Path("logos-candidatos"),
                    help="carpeta para los candidatos por revisar (por omisión logos-candidatos/)")
    a = ap.parse_args(argv)
    if not 1 <= a.hilos <= HILOS_MAXIMOS:
        ap.error(f"--hilos debe estar entre 1 y {HILOS_MAXIMOS}")
    try:
        from seeds import SEEDS  # noqa: PLC0415
    except ImportError:
        sys.path.insert(0, str(AQUI))
        from seeds import SEEDS  # noqa: PLC0415
    op = Opciones(candidatos=a.candidatos if a.buscar_faltantes else None,
                  buscar_faltantes=a.buscar_faltantes, rechazos=cargar_rechazos(),
                  sitios_del_paquete=sitios_oficiales_del_paquete(a.paquete), semillas=SEEDS)
    try:
        anterior = json.loads(a.reporte.read_text(encoding="utf-8")) if a.reporte.is_file() else None
    except ValueError:
        anterior = None
    try:
        reporte = correr(a.paquete, op, hilos=a.hilos, anterior=anterior)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 2
    a.reporte.write_text(json.dumps(reporte, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{reporte['marcas_del_paquete']} marcas del paquete: "
          + ", ".join(f"{n} {e}" for e, n in reporte["resumen"].items()))
    pendientes = [m for m in reporte["marcas"] if m["estado"] in ("pendiente", "error")]
    for m in pendientes:
        extra = f" ({len(m['candidatos'])} candidatos por revisar)" if m.get("candidatos") else ""
        print(f"  pendiente  {m['brand_id']}: {m.get('motivo') or m.get('error')}{extra}")
    print(f"Reporte: {a.reporte}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
