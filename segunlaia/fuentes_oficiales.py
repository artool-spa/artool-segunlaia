"""Sitios y cuentas oficiales de cada marca: la parte pura de C16.

Sin Firestore ni FastAPI. Normaliza lo que se escribe (`analizar_sitio`,
`analizar_cuenta`) y responde «¿esta URL es oficial de esta marca?»
(`es_oficial`, `fuente_oficial_de`, `marcas_que_declaran`). La leen la
clasificación de fuentes y el panel.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Callable, Iterable
from urllib.parse import parse_qs, quote, unquote, urlsplit

COLECCION = "segunlaia_fuentes_oficiales"

TIPO_SITIO = "sitio"
TIPO_RED = "red"
TIPOS = (TIPO_SITIO, TIPO_RED)
PLATAFORMA_WEB = "web"
LARGO_MAXIMO_DE_URL = 2048

# Los mensajes llegan tal cual a la pantalla: lenguaje llano, sin códigos ni
# nombres internos.
MSG_SIN_URL = "Escribe la dirección."
MSG_URL_INVALIDA = (
    "Esa dirección no se entiende. Cópiala completa desde el navegador, por "
    "ejemplo https://www.ejemplo.cl.")
MSG_SITIO_ES_RED = (
    "Esa dirección es de una red social. Agrégala en «Cuentas en redes "
    "sociales».")
MSG_NO_ES_RED = (
    "Esa dirección no es de una de las redes que se usan aquí: Instagram, "
    "LinkedIn, X, Facebook, TikTok o YouTube. Si es un sitio web, agrégalo en "
    "«Sitios web».")
MSG_PUBLICACION = (
    "Ese enlace no dice de qué cuenta es (puede ser una publicación o una "
    "página general). Pega el enlace del perfil de la cuenta.")
MSG_PERSONA = (
    "Ese enlace es de una persona. Solo se aceptan páginas de empresa de "
    "LinkedIn.")
MSG_TIPO = "Elige si es un sitio web o una cuenta en una red social."
MSG_ALOJAMIENTO_ENTERO = (
    "Esa dirección es de un servicio de alojamiento de archivos que usan muchas "
    "empresas. Pega la dirección de la carpeta de la marca, por ejemplo "
    "https://marca.cdn.servicio.com o https://storage.googleapis.com/carpeta-de-la-marca.")


class ErrorDeFuente(ValueError):
    """Lo escrito no sirve como sitio o cuenta. `args[0]` ya está en llano."""


# ===================================================================== pura
#: id -> (nombre visible, dominios). El orden es el de presentación.
PLATAFORMAS: dict[str, tuple[str, tuple[str, ...]]] = {
    "instagram": ("Instagram", ("instagram.com",)),
    "linkedin": ("LinkedIn", ("linkedin.com",)),
    "x": ("X", ("x.com", "twitter.com")),
    "facebook": ("Facebook", ("facebook.com", "fb.com")),
    "tiktok": ("TikTok", ("tiktok.com",)),
    "youtube": ("YouTube", ("youtube.com", "youtu.be")),
}

#: Alojamientos compartidos (CDN y almacenamiento) donde cada cliente vive en el
#: PRIMER TRAMO DEL CAMINO, no en el host: el depósito de Google Cloud Storage o de
#: S3 con camino, el espacio de Contentful, el inquilino de Agility. Un sitio
#: declarado ahí se guarda con ese tramo (`storage.googleapis.com/bucket`) y solo
#: cubre lo que cuelga de él; el host solo no se puede declarar.
_ALOJAMIENTO_POR_CAMINO = re.compile(
    r"^(?:storage\.googleapis\.com|s3\.amazonaws\.com|s3[.-][a-z0-9-]+\.amazonaws\.com"
    r"|(?:assets|downloads|images|videos)\.ctfassets\.net|cdn\.aglty\.io)$")
_CARPETA = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")

#: Hosts de plataformas de alojamiento y CDN que comparten muchas empresas: no se
#: declaran enteros como sitio de una marca. Sí vale un subdominio con el nombre
#: del cliente (`bice.modyocdn.com`, `marca.s3.amazonaws.com`, una distribución
#: `dxxxx.cloudfront.net`), que cubre solo lo suyo.
ALOJAMIENTOS_COMPARTIDOS = frozenset({
    "amazonaws.com", "cloudfront.net", "googleapis.com", "googleusercontent.com",
    "modyocdn.com", "modyo.com", "cdn.modyo.com", "certification.modyo.com",
    "ctfassets.net", "aglty.io", "windows.net", "core.windows.net",
    "blob.core.windows.net", "azurewebsites.net", "azureedge.net",
    "akamaized.net", "akamaihd.net", "b-cdn.net", "website-files.com",
    "cdn.prod.website-files.com", "assets-global.website-files.com",
    "digitaloceanspaces.com", "cloudinary.com", "res.cloudinary.com",
    "hubspotusercontent-na1.net", "hubspot.net", "cdn2.hubspot.net",
    "heyzine.com", "cdnc.heyzine.com", "prezly.com", "buttercms.com",
    "cdn.buttercms.com", "vercel.app", "netlify.app", "herokuapp.com",
    "f-cdn.com", "issuu.com", "calameo.com", "yumpu.com",
})

_HOST = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")


@dataclass(frozen=True)
class Analisis:
    """Lo que queda de una dirección ya normalizada."""

    tipo: str
    plataforma: str          # `web` para un sitio
    identificador: str       # el host (sitio) o la cuenta dentro de la plataforma
    url_normalizada: str

    @property
    def clave(self) -> str:
        """Lo que se compara: el host de un sitio; `plataforma:cuenta` de una red."""
        if self.tipo == TIPO_SITIO:
            return self.identificador
        return f"{self.plataforma}:{self.identificador}"


def nombre_de_plataforma(plataforma: str) -> str:
    if plataforma == PLATAFORMA_WEB:
        return "Sitio web"
    return PLATAFORMAS.get(plataforma, (plataforma,))[0]


def _partir(texto: object) -> tuple[str, list[str], dict[str, list[str]]]:
    """`(host, segmentos del camino ya decodificados, consulta)`.

    Acepta la dirección sin esquema (`empresa.cl/algo`). El host sale en
    minúsculas, sin `www.` y sin punto final.
    """
    if not isinstance(texto, str) or not texto.strip():
        raise ErrorDeFuente(MSG_SIN_URL)
    t = texto.strip()
    if len(t) > LARGO_MAXIMO_DE_URL or re.search(r"\s", t):
        raise ErrorDeFuente(MSG_URL_INVALIDA)
    if "://" not in t:
        # `javascript:…` y similares no son una dirección escrita a medias;
        # `empresa.cl:8443/x` sí.
        if re.match(r"^[a-z][a-z0-9+.-]*:(?!\d+(?:/|$))", t, re.I):
            raise ErrorDeFuente(MSG_URL_INVALIDA)
        t = "https://" + t
    try:
        p = urlsplit(t)
        host = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        raise ErrorDeFuente(MSG_URL_INVALIDA) from None
    if p.scheme.lower() not in ("http", "https") or not host:
        raise ErrorDeFuente(MSG_URL_INVALIDA)
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise ErrorDeFuente(MSG_URL_INVALIDA) from None
    if host.startswith("www."):
        host = host[4:]
    if len(host) > 253 or not _HOST.match(host):
        raise ErrorDeFuente(MSG_URL_INVALIDA)
    segmentos = [unquote(s) for s in p.path.split("/") if s]
    return host, segmentos, parse_qs(p.query)


def _plataforma_de_host(host: str) -> str | None:
    for plataforma, (_nombre, dominios) in PLATAFORMAS.items():
        if any(host == d or host.endswith("." + d) for d in dominios):
            return plataforma
    return None


def _es_alojamiento_por_camino(host: str) -> bool:
    return _ALOJAMIENTO_POR_CAMINO.match(host) is not None


def analizar_sitio(texto: object) -> Analisis:
    """Un sitio web oficial: se guarda el dominio (sin `www.`, sin camino). En un
    alojamiento por camino se guarda el host con su primer tramo (la carpeta del
    cliente); el host de un alojamiento compartido no se acepta entero."""
    host, segs, _q = _partir(texto)
    if _plataforma_de_host(host) is not None:
        raise ErrorDeFuente(MSG_SITIO_ES_RED)
    if _es_alojamiento_por_camino(host):
        carpeta = segs[0].lower() if segs else ""
        if not _CARPETA.match(carpeta):
            raise ErrorDeFuente(MSG_ALOJAMIENTO_ENTERO)
        ident = f"{host}/{carpeta}"
        return Analisis(TIPO_SITIO, PLATAFORMA_WEB, ident, f"https://{ident}")
    if host in ALOJAMIENTOS_COMPARTIDOS:
        raise ErrorDeFuente(MSG_ALOJAMIENTO_ENTERO)
    return Analisis(TIPO_SITIO, PLATAFORMA_WEB, host, f"https://{host}")


_RESERVADOS_INSTAGRAM = frozenset({
    "p", "reel", "reels", "explore", "stories", "tv", "accounts", "direct",
    "about", "legal", "developer", "web", "s", "locations", "directory"})
_RESERVADOS_X = frozenset({
    "i", "home", "search", "explore", "intent", "share", "hashtag", "settings",
    "messages", "notifications", "login", "signup", "compose", "tos",
    "privacy", "about"})
_RESERVADOS_FACEBOOK = frozenset({
    "watch", "groups", "sharer", "sharer.php", "share", "share.php", "photo",
    "photo.php", "permalink.php", "story.php", "events", "marketplace",
    "login", "dialog", "plugins", "reel", "reels", "video.php", "hashtag",
    "gaming", "stories", "l.php", "policies", "help", "public", "tr", "login.php"})


def _necesita(cond: bool, mensaje: str = MSG_URL_INVALIDA) -> None:
    if not cond:
        raise ErrorDeFuente(mensaje)


def _instagram(segs, _q):
    _necesita(bool(segs) and segs[0].lower() not in _RESERVADOS_INSTAGRAM,
              MSG_PUBLICACION)
    h = segs[0].lower()
    _necesita(re.fullmatch(r"[a-z0-9._]{1,30}", h) is not None)
    return h, f"https://www.instagram.com/{h}/"


def _x(segs, _q):
    _necesita(bool(segs) and segs[0].lower() not in _RESERVADOS_X, MSG_PUBLICACION)
    h = segs[0].lower()
    _necesita(re.fullmatch(r"[a-z0-9_]{1,15}", h) is not None)
    return h, f"https://x.com/{h}"


def _facebook(segs, q):
    _necesita(bool(segs), MSG_PUBLICACION)
    primero = segs[0].lower()
    if primero == "profile.php":
        ids = q.get("id") or []
        _necesita(len(ids) == 1 and ids[0].isdigit(), MSG_PUBLICACION)
        return f"id/{ids[0]}", f"https://www.facebook.com/profile.php?id={ids[0]}"
    if primero in ("pages", "people"):
        _necesita(len(segs) >= 3 and segs[2].isdigit(), MSG_PUBLICACION)
        return f"id/{segs[2]}", f"https://www.facebook.com/profile.php?id={segs[2]}"
    if primero == "p":
        # Dirección nueva de una página: /p/<Nombre>-<id>/. La cuenta es el id
        # (como en people/); sin él no hay cuenta, y «p» no es el nombre de nadie.
        num = re.fullmatch(r"(?:.+-)?(\d+)", segs[1]) if len(segs) >= 2 else None
        _necesita(num is not None, MSG_PUBLICACION)
        return f"id/{num[1]}", f"https://www.facebook.com/profile.php?id={num[1]}"
    _necesita(primero not in _RESERVADOS_FACEBOOK, MSG_PUBLICACION)
    _necesita(re.fullmatch(r"[a-z0-9.\-]{1,80}", primero) is not None)
    return primero, f"https://www.facebook.com/{primero}"


def _linkedin(segs, _q):
    _necesita(bool(segs), MSG_PUBLICACION)
    tipo = segs[0].lower()
    if tipo == "in":
        raise ErrorDeFuente(MSG_PERSONA)
    _necesita(tipo in ("company", "school", "showcase") and len(segs) >= 2,
              MSG_PUBLICACION)
    slug = segs[1].lower()
    _necesita(re.fullmatch(r"[^\s/?#]{1,100}", slug) is not None)
    return f"{tipo}/{slug}", f"https://www.linkedin.com/{tipo}/{quote(slug)}/"


def _tiktok(segs, _q):
    _necesita(bool(segs) and segs[0].startswith("@"), MSG_PUBLICACION)
    h = segs[0][1:].lower()
    _necesita(re.fullmatch(r"[a-z0-9._]{1,24}", h) is not None)
    return h, f"https://www.tiktok.com/@{h}"


# Primer tramo de youtube.com que es una página del sitio y no un canal.
_YOUTUBE_RESERVADAS = frozenset({
    "watch", "results", "playlist", "feed", "embed", "shorts", "live",
    "hashtag", "post", "premium", "account", "gaming", "music", "kids", "tv",
    "about", "t", "s", "redirect", "oembed", "attribution_link", "podcasts",
    "learning", "trending", "reporthistory", "signin", "logout", "upload",
    "view_play_list", "get_video_info", "creators", "ads", "intl", "new",
    "playables", "movies", "source", "storefront", "audiolibrary",
    "select_site", "supported_browsers", "howyoutubeworks", "youtubeonthetv",
    "yt", "api", "static", "iframe_api", "channel_switcher", "paid_memberships",
    "gp", "profile", "channels", "user_videos", "v", "e", "vi",
})


def _youtube(segs, _q):
    _necesita(bool(segs), MSG_PUBLICACION)
    primero = segs[0]
    if primero.startswith("@"):
        h = primero.lower()
        _necesita(re.fullmatch(r"@[^\s/?#@]{1,60}", h) is not None)
        return h, f"https://www.youtube.com/{quote(h, safe='@')}"
    tipo = primero.lower()
    if tipo in _YOUTUBE_RESERVADAS:
        raise ErrorDeFuente(MSG_PUBLICACION)
    if tipo not in ("channel", "c", "user"):
        # URL legada de un solo segmento (`youtube.com/pepsico`), la que
        # enlazan los sitios de las empresas.
        _necesita(re.fullmatch(r"[a-z0-9_\-.]{3,100}", tipo) is not None)
        return f"legacy/{tipo}", f"https://www.youtube.com/{tipo}"
    _necesita(len(segs) >= 2, MSG_PUBLICACION)
    valor = segs[1] if tipo == "channel" else segs[1].lower()
    _necesita(re.fullmatch(r"[A-Za-z0-9_\-.]{3,100}", valor) is not None)
    return f"{tipo}/{valor}", f"https://www.youtube.com/{tipo}/{valor}"


_EXTRACTORES: dict[str, Callable] = {
    "instagram": _instagram, "x": _x, "facebook": _facebook,
    "linkedin": _linkedin, "tiktok": _tiktok, "youtube": _youtube,
}


def analizar_cuenta(texto: object) -> Analisis:
    """Una cuenta en una de las seis redes. Vale el enlace del perfil o el de
    una publicación que trae el nombre de la cuenta; se guarda el perfil."""
    host, segs, consulta = _partir(texto)
    plataforma = _plataforma_de_host(host)
    if plataforma is None:
        raise ErrorDeFuente(MSG_NO_ES_RED)
    if host == "youtu.be":
        raise ErrorDeFuente(MSG_PUBLICACION)
    ident, canonica = _EXTRACTORES[plataforma](segs, consulta)
    return Analisis(TIPO_RED, plataforma, ident, canonica)


def analizar(tipo: object, texto: object) -> Analisis:
    if tipo == TIPO_SITIO:
        return analizar_sitio(texto)
    if tipo == TIPO_RED:
        return analizar_cuenta(texto)
    raise ErrorDeFuente(MSG_TIPO)


def id_de(brand_id: str, tipo: str, clave: str) -> str:
    """Id del documento: determinista, así lo repetido cae en el mismo."""
    h = hashlib.sha1(f"{tipo}|{clave}".encode("utf-8")).hexdigest()[:16]
    return f"{brand_id}__{h}"


# ---- la pregunta del consumidor -------------------------------------------
def _de_la_cita(url: object, host: object = None) -> tuple[str | None, str | None]:
    """`(tipo, clave)` de una URL citada, o `(None, None)` si no se puede
    atribuir a nadie (publicación sin cuenta, dirección que no se entiende).

    Sin URL (una cita cuyo redirector aún no se resolvió trae solo el dominio
    que informó la superficie) se pregunta por `host`: un host basta para un
    sitio (y sus subdominios), nunca para una cuenta en una red, que necesita
    el camino de la URL."""
    if url is None or (isinstance(url, str) and not url.strip()):
        url = host
    try:
        host, segs, _q = _partir(url)
    except ErrorDeFuente:
        return None, None
    if _plataforma_de_host(host) is None:
        # En un alojamiento por camino la carpeta es parte de la clave; sin camino
        # (o sin URL) queda el host solo, que ningún sitio declarado cubre.
        if segs and _es_alojamiento_por_camino(host):
            return TIPO_SITIO, f"{host}/{segs[0].lower()}"
        return TIPO_SITIO, host
    try:
        return TIPO_RED, analizar_cuenta(url).clave
    except ErrorDeFuente:
        return None, None


def clave_de_la_cita(url: object) -> tuple[str | None, str | None]:
    """`(tipo, clave)` de una URL citada (la pregunta de `marcas_que_declaran`):
    dos citas con la misma clave reciben la misma respuesta de la regla de
    oficiales. `(None, None)` si no se puede atribuir a nadie."""
    return _de_la_cita(url)


def _cubre(fuente: dict, tipo: str, clave: str) -> bool:
    propia = fuente.get("clave")
    if fuente.get("tipo") != tipo or not isinstance(propia, str) or not propia:
        return False
    if tipo == TIPO_RED:
        return propia == clave
    if "/" in clave or "/" in propia:
        # Carpeta de un alojamiento por camino: solo la misma carpeta. (Sin esto
        # `storage.googleapis.com/x.bice.cl` «terminaría» en `.bice.cl`.)
        return clave == propia
    return clave == propia or clave.endswith("." + propia)


def fuente_oficial_de(url: object, marca: str | None,
                      fuentes: Iterable[dict], host: object = None) -> dict | None:
    """La fuente oficial de `marca` que cubre `url`, o None.

    Un sitio cubre su dominio y sus subdominios. Una cuenta cubre su perfil y
    sus publicaciones, y solo si la URL trae el nombre de la cuenta. Ninguna
    de las dos oficializa su plataforma entera. Sin `url`, vale `host`.
    """
    if not marca or not isinstance(marca, str):
        return None
    tipo, clave = _de_la_cita(url, host)
    if tipo is None or clave is None:
        return None
    for f in fuentes:
        if f.get("brand_id") == marca and _cubre(f, tipo, clave):
            return f
    return None


def es_oficial(url: object, marca: str | None, fuentes: Iterable[dict],
               host: object = None) -> bool:
    return fuente_oficial_de(url, marca, fuentes, host) is not None


def fuentes_que_cubren(url: object, fuentes: Iterable[dict],
                       host: object = None) -> list[dict]:
    """Los documentos (de cualquier marca) que cubren `url`. Sin `url`, se
    pregunta por `host` (ver `_de_la_cita`)."""
    tipo, clave = _de_la_cita(url, host)
    if tipo is None or clave is None:
        return []
    return [f for f in fuentes
            if isinstance(f.get("brand_id"), str) and _cubre(f, tipo, clave)]


def marcas_que_declaran(url: object, fuentes: Iterable[dict],
                        host: object = None) -> set[str]:
    """Todas las marcas que declaran `url` como suya (puede ser más de una).
    Sin `url`, se pregunta por `host` (ver `_de_la_cita`)."""
    return {f["brand_id"] for f in fuentes_que_cubren(url, fuentes, host)}
