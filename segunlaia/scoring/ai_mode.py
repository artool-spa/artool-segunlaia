"""Fuentes y tarjetas de lugar de Google AI Mode (`ai-mode-v1`).

Google AI Mode llega por SerpApi. Hasta la captura `alpha-v1-20260919`,
`answer_text` es `reconstructed_markdown` tal cual, y eso trae dos defectos
de signo contrario:

1. **El bloque de fuentes.** El markdown termina en `\\n### References\\n`
   seguido de `[i] [título](link) — snippet` de cada fuente. Las fuentes ya
   viajan aparte en `sources`; el bloque es una lista de lecturas, no la
   respuesta. `bloque_referencias` lo devuelve como intervalo para
   enmascararlo con espacios, uno por carácter, igual que el ruido de
   Copilot (`ruido.enmascarar_ruido`): `pos_char` de lo anterior no se mueve.
2. **Las tarjetas de lugar sin título.** Cuando la respuesta recomienda
   lugares, cada tarjeta llega como `Llamar[Cómo llegar](…)[Sitio web](…)`
   más la descripción, sin el nombre del lugar. El único rastro de la marca
   es el link «Sitio web», y el real solo está en el crudo
   (`raw_item.text_blocks[].snippet_links`); en `answer_text` es un
   redirector `google.com/goto`. `tarjetas` alinea la k-ésima tarjeta del
   texto con la k-ésima del crudo, y `CatalogoDominios` atribuye el link a
   una marca por su dominio.

**Posición de la mención de una tarjeta.** La aparición es el texto del
link, `Sitio web`, dentro de la línea de la tarjeta: `mencion = 'Sitio web'`
y `pos_char` es su «S». Así se cumple la invariante de C10
(`SUBSTR(answer_text, pos_char, LENGTH(mencion)) = mencion`) y el orden entre
marcas es el de las tarjetas: entre el comienzo de la línea y el link solo hay
`Llamar` y el link «Cómo llegar», que el matcher enmascara como URL, así que
ninguna otra marca puede quedar en medio. El offset queda después del comienzo
de la tarjeta (donde Google dibuja el título) por el largo de ese prefijo.

Lo que esta regla NO hace: no adivina la marca de una tarjeta sin link «Sitio
web», no atribuye un dominio que no está en el catálogo y no recupera los
títulos cortados de las fuentes (el corte viene de Google).

**`ai-mode-v2` (desde noviembre de 2026): tarjetas con título.** SerpApi
entrega cada tarjeta como `text_blocks[i].list[j].local_result` (`title`,
`rating`, `reviews`, `type`, `address`, `open_state`) y `reconstructed_markdown`
la escribe como una línea de lista:

    - Clínica Alemana de Santiago — 3.8★ \\(1000 reviews\\) — Centro médico — Av. Manquehue Nte. 1410 — Abierto

a veces seguida de ` — <descripción>` y de los links entre `\\(…\\)`. El
título es texto de la respuesta y cuenta como cualquier otro; los campos que
siguen (calificación, reseñas, tipo, dirección, estado) son ficha de Google
Maps y no cuentan: `colas_de_tarjetas` los devuelve como intervalos para
enmascararlos. Se ubican con los valores del crudo y no con un patrón de la
línea porque los campos son opcionales (una tarjeta puede llegar sin
`open_state`) y la descripción que a veces sigue sí es respuesta: un patrón
no sabe dónde termina la dirección. Sin crudo, o si la línea no calza con su
`local_result`, esa tarjeta no se enmascara.

`ai-mode-v2` también exige que un bloque de tarjeta del formato anterior
traiga el link «Cómo llegar» (`es_bloque_de_tarjeta`): un párrafo de prosa
que empieza con «Cómo llegar» no es una tarjeta.

En este formato el link «Sitio web» del crudo es el mismo redirector
`google.com/goto` que el del texto, así que no hay dominio que atribuir ni
link real que poner en `respuesta_de_captura`; la marca sale del título.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

#: Versión de la regla. Cambiarla obliga a un rótulo de matcher nuevo.
VERSION = "ai-mode-v1"
#: `ai-mode-v1` + cola de las tarjetas con título enmascarada + bloque de
#: tarjeta estricto (ver el docstring del módulo).
VERSION_V2 = "ai-mode-v2"

#: `raw_responses.platform` donde aplica la regla.
PLATAFORMA = "google_ai_mode"

#: Encabezado con que SerpApi abre el bloque de fuentes.
ENCABEZADO_REFERENCIAS = "\n### References\n"
TIPO_REFERENCIAS = "referencias"

#: Texto del link que identifica a la tarjeta.
TEXTO_SITIO_WEB = "Sitio web"

#: Un bloque del crudo es tarjeta si su snippet empieza así: los botones
#: «Llamar» (opcional) y «Cómo llegar» pegados, sin el título.
_BLOQUE_TARJETA = re.compile(r"^(?:Llamar)?Cómo llegar")
#: La misma tarjeta en el markdown: una línea que empieza con los botones.
_LINEA_TARJETA = re.compile(r"(?m)^(?:Llamar)?\[Cómo llegar\]\(")
_LINK_SITIO_WEB = re.compile(r"\[Sitio web\]\(([^)\s]*)\)")
#: Texto del link que tiene toda tarjeta del formato anterior.
TEXTO_COMO_LLEGAR = "Cómo llegar"
TIPO_COLA_TARJETA = "cola_tarjeta"

Intervalo = tuple[int, int, str]


# --------------------------------------------------------------------------
# Bloque de fuentes
# --------------------------------------------------------------------------

def corte_referencias(texto: str | None) -> int | None:
    """Offset (0-based) del encabezado del bloque de fuentes, o None. Es la
    ÚLTIMA aparición: el bloque va al final."""
    i = (texto or "").rfind(ENCABEZADO_REFERENCIAS)
    return None if i < 0 else i


def bloque_referencias(texto: str | None) -> list[Intervalo]:
    """El bloque de fuentes como intervalo `(ini, fin, tipo)`, desde el
    encabezado hasta el final del texto; `[]` si no hay encabezado."""
    i = corte_referencias(texto)
    return [] if i is None else [(i, len(texto), TIPO_REFERENCIAS)]


# --------------------------------------------------------------------------
# Tarjetas de lugar
# --------------------------------------------------------------------------

def _como_dict(raw_item) -> dict:
    """`raw_item` llega como texto JSON (C1, STRING) o ya parseado."""
    if raw_item is None:
        return {}
    if isinstance(raw_item, (str, bytes)):
        raw_item = json.loads(raw_item)
        if isinstance(raw_item, str):           # doble codificación
            raw_item = json.loads(raw_item)
    return raw_item if isinstance(raw_item, dict) else {}


def _bloques(bloques) -> list[dict]:
    """Bloques de `text_blocks` en orden de lectura, con los `list`
    anidados aplanados (mismo recorrido que el proveedor)."""
    out: list[dict] = []
    for b in bloques or []:
        if not isinstance(b, dict):
            continue
        out.append(b)
        out.extend(_bloques(b.get("list")))
    return out


def es_bloque_de_tarjeta(bloque: dict, estricta: bool = False) -> bool:
    """¿El bloque del crudo es una tarjeta del formato anterior? Su snippet
    empieza con los botones. `estricta` (`ai-mode-v2`) exige además el link
    «Cómo llegar»: sin él es prosa que empieza con esas palabras."""
    if not _BLOQUE_TARJETA.match(bloque.get("snippet") or ""):
        return False
    return not estricta or any(
        isinstance(l, dict) and l.get("text") == TEXTO_COMO_LLEGAR
        for l in bloque.get("snippet_links") or [])


def enlaces_de_tarjetas(raw_item, estricta: bool = False) -> list[str | None]:
    """Link «Sitio web» de cada tarjeta de lugar del crudo, en orden; `None`
    para una tarjeta sin ese link. `estricta`: `es_bloque_de_tarjeta`."""
    out: list[str | None] = []
    for b in _bloques(_como_dict(raw_item).get("text_blocks")):
        if not es_bloque_de_tarjeta(b, estricta):
            continue
        enlace = next((l.get("link") for l in b.get("snippet_links") or []
                       if isinstance(l, dict)
                       and l.get("text") == TEXTO_SITIO_WEB and l.get("link")),
                      None)
        out.append(enlace)
    return out


@dataclass(frozen=True)
class Tarjeta:
    """Una tarjeta con link «Sitio web»: `[ini, fin)` es el texto
    `Sitio web` en `answer_text` y `enlace`, el link real del crudo."""
    ini: int
    fin: int
    enlace: str


def lineas_de_tarjeta(texto: str) -> list[tuple[int, int]]:
    """`(ini, fin)` de cada línea de tarjeta antes del bloque de fuentes.
    Pública porque el panel dibuja estas mismas líneas como tarjetas
    (`segunlaia/api/panel/markdown.py`): una sola definición de qué es una
    tarjeta, para el matcher y para la pantalla."""
    corte = corte_referencias(texto)
    cuerpo = texto if corte is None else texto[:corte]
    out = []
    for m in _LINEA_TARJETA.finditer(cuerpo):
        fin = cuerpo.find("\n", m.start())
        out.append((m.start(), len(cuerpo) if fin < 0 else fin))
    return out


def tarjetas(texto: str | None, raw_item,
             estricta: bool = False) -> list[Tarjeta]:
    """Tarjetas de `texto` con su link real, alineadas por orden con las del
    crudo. Si el número de tarjetas, o cuáles traen «Sitio web», no coincide
    entre el texto y el crudo, no se devuelve ninguna: sin alineación cierta
    no se atribuye nada. `estricta`: `es_bloque_de_tarjeta`."""
    texto = texto or ""
    lineas = lineas_de_tarjeta(texto)
    enlaces = enlaces_de_tarjetas(raw_item, estricta)
    if not lineas or len(lineas) != len(enlaces):
        return []
    out: list[Tarjeta] = []
    for (a, b), enlace in zip(lineas, enlaces):
        m = _LINK_SITIO_WEB.search(texto, a, b)
        if (m is None) != (enlace is None):
            return []
        if m is None:
            continue
        ini = m.start() + 1                     # tras el «[»
        out.append(Tarjeta(ini, ini + len(TEXTO_SITIO_WEB), enlace))
    return out


# --------------------------------------------------------------------------
# Tarjetas con título (`ai-mode-v2`)
# --------------------------------------------------------------------------

#: Lo que el markdown de SerpApi escapa con barra invertida.
_ESCAPABLES_MD = frozenset("\\`*_{}[]()#+-.!~>|\"'")
#: Separador entre los campos de la línea de una tarjeta.
_SEP_CAMPO = r"[ \t]+—[ \t]+"
#: Calificación y, opcional, reseñas: `3.8★ \\(1000 reviews\\)`. Se calza
#: por forma y no por valor: el número cambia de formato y no es una marca.
_CALIFICACION = r"[\d.,]+★(?:[ \t]+\\?\([^()\n]*?\\?\))?"
#: Campos de texto de `local_result` que siguen a la calificación, en orden.
CAMPOS_DE_COLA = ("type", "address", "open_state")


def _literal_md(texto: str) -> str:
    """Patrón de `texto` tal como lo escribe el markdown: cada carácter
    escapable puede llevar la barra delante."""
    return "".join((r"\\?" + re.escape(c)) if c in _ESCAPABLES_MD
                   else re.escape(c) for c in texto)


def lugares_de_crudo(raw_item) -> list[dict]:
    """Los `local_result` del crudo, en orden de lectura."""
    return [b["local_result"]
            for b in _bloques(_como_dict(raw_item).get("text_blocks"))
            if isinstance(b.get("local_result"), dict)]


def _patron_de_tarjeta(lugar: dict) -> re.Pattern[str] | None:
    """Línea de la tarjeta: viñeta, título y, en el grupo 1, los campos que
    trae el crudo, cada uno tras ` — `. `None` sin título o sin campos."""
    titulo = (lugar.get("title") or "").strip()
    campos = []
    if lugar.get("rating") is not None:
        campos.append(_CALIFICACION)
    for k in CAMPOS_DE_COLA:
        v = lugar.get(k)
        if isinstance(v, str) and v.strip():
            campos.append(_literal_md(v.strip()))
    if not titulo or not campos:
        return None
    return re.compile(r"(?m)^[ \t]*[-*][ \t]+" + _literal_md(titulo)
                      + "(" + "".join(_SEP_CAMPO + c for c in campos) + ")")


def colas_de_tarjetas(texto: str | None, raw_item) -> list[Intervalo]:
    """Por cada `local_result` del crudo, en orden, el tramo de su línea que
    va del final del título al final del último campo de Maps (calificación,
    reseñas, tipo, dirección, estado), como intervalo `(ini, fin, tipo)`.
    Solo antes del bloque de fuentes. Una tarjeta cuya línea no se encuentra
    tal cual no da intervalo, y la búsqueda de la siguiente sigue desde la
    última encontrada."""
    texto = texto or ""
    corte = corte_referencias(texto)
    cuerpo = texto if corte is None else texto[:corte]
    out: list[Intervalo] = []
    desde = 0
    for lugar in lugares_de_crudo(raw_item):
        patron = _patron_de_tarjeta(lugar)
        m = patron.search(cuerpo, desde) if patron else None
        if m is None:
            continue
        out.append((m.start(1), m.end(1), TIPO_COLA_TARJETA))
        desde = m.end()
    return out


# --------------------------------------------------------------------------
# Catálogo de dominios oficiales
# --------------------------------------------------------------------------

#: Segundo nivel genérico bajo un código de país (`empresa.com.br`): con él
#: el dominio registrable tiene tres etiquetas en vez de dos.
SEGUNDO_NIVEL_GENERICO = frozenset({"com", "net", "org", "gob", "edu", "co",
                                    "gov"})

REGLA_EXACTA = "exacta"
REGLA_OTRO_SUFIJO = "otro_sufijo"
REGLA_SUBDOMINIO = "subdominio"
REGLA_AMBIGUA = "ambigua"
REGLA_SIN_CATALOGO = "sin_catalogo"


def host_de(url: str | None) -> str:
    """Host en minúscula y sin `www.`; `''` si no hay."""
    try:
        h = urlparse(url or "").hostname or ""
    except ValueError:
        return ""
    return h.lower().removeprefix("www.")


def dominio_registrable(host: str) -> str:
    """Las dos últimas etiquetas, o tres si la penúltima es un segundo nivel
    genérico bajo un código de país de dos letras."""
    p = host.split(".")
    if len(p) >= 3 and p[-2] in SEGUNDO_NIVEL_GENERICO and len(p[-1]) == 2:
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def nombre_de_dominio(host: str) -> str:
    """La etiqueta que da nombre al dominio: `mallplaza` de `mallplaza.cl`."""
    return dominio_registrable(host).split(".")[0]


def subetiquetas(host: str) -> list[str]:
    """Las etiquetas a la izquierda del dominio registrable:
    `['monticello']` de `monticello.dreams.cl`."""
    reg = dominio_registrable(host)
    resto = host[: -len(reg)].rstrip(".") if host != reg else ""
    return [e for e in resto.split(".") if e]


class CatalogoDominios:
    """Atribuye un link a una marca por su dominio. Tres reglas, en orden;
    la primera que encuentra candidatas decide, y si encuentra más de una
    marca no atribuye (`ambigua`) ni pasa a la siguiente:

    1. `exacta`: el host es el dominio de la marca o un subdominio suyo
       (`www.enjoy.cl/santiago` → `enjoy.cl`). Entre varios dominios que
       calzan gana el más largo.
    2. `otro_sufijo`: el host tiene el mismo nombre de dominio que el de la
       marca con otro sufijo (`mallplaza.com` → `mallplaza.cl`).
    3. `subdominio`: una etiqueta a la izquierda del dominio registrable es
       el nombre de dominio de la marca (`monticello.dreams.cl` →
       `monticello.cl`).
    """

    def __init__(self, dominios: dict[str, str]):
        self.dominios = {b: d.lower().removeprefix("www.")
                         for b, d in dominios.items() if d}
        self._por_nombre: dict[str, set[str]] = {}
        for b, d in self.dominios.items():
            self._por_nombre.setdefault(nombre_de_dominio(d), set()).add(b)

    def regla(self, url: str | None) -> tuple[str | None, str]:
        """`(brand_id o None, regla que decidió)`."""
        host = host_de(url)
        if not host:
            return None, REGLA_SIN_CATALOGO
        exactas = [(len(d), b) for b, d in self.dominios.items()
                   if host == d or host.endswith("." + d)]
        if exactas:
            largo = max(n for n, _ in exactas)
            mejores = sorted(b for n, b in exactas if n == largo)
            return ((mejores[0], REGLA_EXACTA) if len(mejores) == 1
                    else (None, REGLA_AMBIGUA))
        for regla, nombres in (
                (REGLA_OTRO_SUFIJO, [nombre_de_dominio(host)]),
                (REGLA_SUBDOMINIO, subetiquetas(host))):
            cands = set().union(*(self._por_nombre.get(n, set())
                                  for n in nombres))
            if len(cands) == 1:
                return next(iter(cands)), regla
            if cands:
                return None, REGLA_AMBIGUA
        return None, REGLA_SIN_CATALOGO

    def marca_de(self, url: str | None) -> str | None:
        return self.regla(url)[0]


#: Copia congelada del catálogo de dominios (`brand_id: dominio`) que usa la
#: regla. Es un insumo del rótulo del matcher: cambiarla exige rótulo nuevo,
#: y por eso no se lee de `data/brand_logos.yaml`, que se edita por su cuenta.
ARCHIVO_DOMINIOS = (Path(__file__).resolve().parents[2] / "data"
                    / "dominios_oficiales.alpha.yaml")


def cargar_dominios(ruta: Path = ARCHIVO_DOMINIOS) -> dict[str, str]:
    import yaml
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    return {str(b): str(d) for b, d in (datos.get("dominios") or {}).items()}


def huella_dominios(dominios: dict[str, str]) -> str:
    """`dom-<12 hex>` del contenido (pares ordenados), no del archivo."""
    cadena = "\n".join(f"{b}\t{d}" for b, d in sorted(dominios.items()))
    return "dom-" + hashlib.sha256(cadena.encode("utf-8")).hexdigest()[:12]


# --------------------------------------------------------------------------
# Captura: lo que el proveedor guarda como `answer_text`
# --------------------------------------------------------------------------

def respuesta_de_captura(markdown: str, raw_item) -> str:
    """`answer_text` de una captura nueva: el markdown sin el bloque de
    fuentes, y con el link «Sitio web» de cada tarjeta reemplazado por el
    real del crudo (en vez del redirector de Google), así el dominio de la
    tarjeta queda en el texto. Si las tarjetas del texto y del crudo no se
    alinean, los links quedan como vinieron. Las tarjetas con título
    (`ai-mode-v2`) no tienen línea de botones: su «Sitio web» queda como
    vino, el redirector, que es también lo que trae el crudo."""
    corte = corte_referencias(markdown)
    texto = (markdown if corte is None else markdown[:corte]).rstrip()
    ts = tarjetas(texto, raw_item)
    for t in reversed(ts):
        m = _LINK_SITIO_WEB.match(texto, t.ini - 1)
        enlace = (t.enlace.replace(" ", "%20").replace("(", "%28")
                  .replace(")", "%29"))
        texto = texto[:m.start(1)] + enlace + texto[m.end(1):]
    return texto
