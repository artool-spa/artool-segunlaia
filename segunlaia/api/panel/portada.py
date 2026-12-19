"""La portada (`/`, `/landing/*`, `/landing/medios/*`) mientras no se lanza.

**Qué ve cada quien en `/`.** Con acceso, la portada. Sin acceso (sin la
cookie, con una que no verifica o con una cuenta sin el rol), «Próximamente»:
una página propia (`proximamente.html`), con el prisma y el estilo del hero
pero sin nada de la portada, que responde 200 y `noindex`. El inicio de
sesión vive en `/acceso` (`acceso_portada.html`): 401 sin sesión, 403 sin el
rol, y con acceso lleva a `/`.

**Quién la ve: lo mismo que el panel.** Una cuenta con el rol `panel` en
`segunlaia_roles`, con el mismo verificador de Firebase y el mismo predicado
de rol que usa `/api/*` (caché de 30 s del resolutor). Quitar el rol corta
también la portada.

**Por qué una cookie.** El panel guarda la sesión de Firebase en el
navegador y manda `Authorization: Bearer` en cada `fetch`. Un GET de HTML,
de una imagen o de un tramo de video no lleva esa cabecera, así que no hay
forma de proteger la portada desde el JS: el contenido seguiría en el código
fuente y en `/landing/*`. Por eso `POST /auth/portada` (con el Bearer, detrás
del mismo `require_user` del panel) deja el **propio ID token** en una cookie
`HttpOnly`, `Secure` y `SameSite=Lax`, que vence con el token (1 h como
máximo), y el guardia del servidor lo verifica en cada petición.

Se usa el ID token y no una cookie de sesión de Firebase
(`create_session_cookie`) porque esa vía exige `firebase-admin` o un permiso
de administración de Firebase Auth para la cuenta de servicio; esta no agrega
dependencias, permisos ni secretos, y el verificador es el que ya está
probado (audience, emisor, proveedor).

**El interruptor de lanzamiento es por host.** El mismo servicio atiende
el host de producción (que se abre) y el de la vista previa (que sigue
cerrado). `PORTADA_PUBLICA_HOSTS` es la lista, separada por comas, de los
hosts donde la portada es pública: el guardia se apaga solo si el `Host` de
la petición, en minúsculas y sin puerto, está en ella. Cualquier otro host
queda **protegido** y sin indexar. El `Host` es el que conserva el
balanceador; `X-Forwarded-Host` no se mira (lo pone quien quiera).

La variable vieja, `PORTADA_PUBLICA=1`, abría todos los hosts a la vez. Ya no
abre nada: si está en `1` y no hay lista, el servicio **no arranca**
(`PortadaMalConfigurada`), para que un despliegue con la configuración vieja
falle a la vista en vez de dejar la portada cerrada sin que nadie lo note, o
de abrir un host que debía seguir cerrado. Una entrada de la lista que no es
un nombre de host tampoco arranca.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Mapping

log = logging.getLogger(__name__)

#: La lista de hosts donde la portada es pública, separados por comas.
VARIABLE_HOSTS = "PORTADA_PUBLICA_HOSTS"
#: La variable vieja (todo o nada). Ya no abre nada: ver el docstring.
VARIABLE_PUBLICA = "PORTADA_PUBLICA"

#: Nombre de la cookie. El prefijo `__Host-` obliga al navegador a exigir
#: `Secure`, `Path=/` y ningún `Domain`: no la puede plantar un subdominio.
NOMBRE_COOKIE = "__Host-portada"

#: Vida máxima de la cookie, aunque el token declare más (un ID token de
#: Firebase dura 1 h).
VIDA_MAXIMA_SEGUNDOS = 3600

#: Archivos de `landing/` que se sirven SIN sesión, aunque la portada esté
#: protegida. Nada más entra acá sin una decisión escrita:
#:
#: - `cookies.js`, el aviso de cookies: lo cargan la política de privacidad
#:   (que es pública) y el HTML del panel (que es la pantalla de login).
#: - `404-fondo.webp`, el fondo de la página 404, que la ve cualquier visita
#:   anónima (`404.html` en sí no entra: la sirve el manejador de 404, no la
#:   ruta).
#: - `prisma.js` y `grano.webp`, lo que pide «Próximamente», que ve todo el
#:   que no tiene acceso. `prisma.js` solo dibuja el prisma del hero (WebGL,
#:   sin textos ni rutas de la portada; un test lo exige) y `grano.webp` es la
#:   textura de ruido del hero. Ninguno dice nada de lo que trae la portada.
PUBLICOS_DEL_LANDING = frozenset(
    {"cookies.js", "404-fondo.webp", "prisma.js", "grano.webp"})

#: El inicio de sesión de la portada (`/acceso`). No lleva nada de la portada.
PAGINA_DE_ACCESO = Path(__file__).resolve().parent / "acceso_portada.html"

#: Lo que ve en `/` quien no tiene acceso. No lleva nada de la portada y solo
#: pide de `/landing/` lo que está en `PUBLICOS_DEL_LANDING`.
PAGINA_PROXIMAMENTE = Path(__file__).resolve().parent / "proximamente.html"

_HUECO_MENSAJE = "{{MENSAJE}}"
_HUECO_RESTRINGIDO = "{{ACCESO_RESTRINGIDO}}"
_HUECO_SIN_ROL = "{{SIN_ROL}}"


class PortadaMalConfigurada(ValueError):
    """La configuración de la portada pública no se puede leer sin adivinar:
    el servicio no arranca."""


def hosts_publicos(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """Los hosts de `PORTADA_PUBLICA_HOSTS`, en minúsculas. Vacío (sin la
    variable o vacía) es «ningún host público».

    Levanta `PortadaMalConfigurada` si una entrada no es un nombre de host
    (con puerto, con esquema, con ruta…) o si `PORTADA_PUBLICA=1` está
    puesta sin lista: esa configuración abría todos los hosts y hoy no se
    sabe cuál de ellos se quería abrir."""
    from segunlaia.api.firebase import _HOST

    env = os.environ if env is None else env
    crudo = env.get(VARIABLE_HOSTS) or ""
    hosts = [h.strip().lower() for h in crudo.split(",") if h.strip()]
    malos = [h for h in hosts if not _HOST.fullmatch(h)]
    if malos:
        raise PortadaMalConfigurada(
            f"{VARIABLE_HOSTS} trae entradas que no son un host: {malos!r}")
    vieja = env.get(VARIABLE_PUBLICA)
    if vieja == "1" and not hosts:
        raise PortadaMalConfigurada(
            f"{VARIABLE_PUBLICA}=1 ya no publica la portada: declara los hosts "
            f"públicos en {VARIABLE_HOSTS} (separados por comas) y quita "
            f"{VARIABLE_PUBLICA}.")
    if vieja is not None:
        log.warning("%s=%r no se usa: la portada pública se decide por host "
                    "con %s.", VARIABLE_PUBLICA, vieja, VARIABLE_HOSTS)
    return frozenset(hosts)


def host_de_la_peticion(host: str | None) -> str:
    """El `Host` en minúsculas y sin puerto."""
    from segunlaia.api.firebase import _sin_puerto

    return _sin_puerto(host)


def es_host_publico(host: str | None, hosts: frozenset[str]) -> bool:
    """¿La portada es pública para una petición con este `Host`?"""
    return bool(hosts) and host_de_la_peticion(host) in hosts


def vida_de_la_cookie(claims: Mapping, ahora: float | None = None) -> int:
    """Segundos hasta el `exp` del token, entre 0 y `VIDA_MAXIMA_SEGUNDOS`.

    Sin `exp` numérico (solo pasa con verificadores de prueba o del modo
    local; Firebase siempre lo trae y lo valida) se usa la vida máxima.
    """
    ahora = time.time() if ahora is None else ahora
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return VIDA_MAXIMA_SEGUNDOS
    return int(max(0, min(exp - ahora, VIDA_MAXIMA_SEGUNDOS)))


class VerificadorConCache:
    """Envuelve un verificador de tokens y recuerda los claims de un token ya
    verificado hasta su `exp`.

    Existe por el video: el navegador lo pide en decenas de tramos (`Range`)
    y cada tramo trae la misma cookie. Verificar la firma de nuevo en cada
    tramo no agrega nada: el resultado de verificar un token no cambia antes
    de su `exp`. **El rol NO se guarda acá**: lo sigue decidiendo el
    predicado de `make_require_user` en cada petición, así que una
    revocación se ve igual que en la API.

    Un token sin `exp` numérico no se guarda (se verifica cada vez). Un token
    que falla no se guarda nunca. La clave es el sha256 del token: el token
    en sí no queda en la memoria del proceso más de lo necesario.
    """

    def __init__(self, verificador: Callable[[str], dict],
                 reloj: Callable[[], float] = time.time, maximo: int = 512):
        self._verificador = verificador
        self._reloj = reloj
        self._maximo = maximo
        self._guardados: dict[str, tuple[dict, float]] = {}
        self._candado = threading.Lock()

    def __call__(self, token: str) -> dict:
        clave = hashlib.sha256(token.encode("utf-8")).hexdigest()
        ahora = self._reloj()
        with self._candado:
            guardado = self._guardados.get(clave)
            if guardado is not None:
                if ahora < guardado[1]:
                    return dict(guardado[0])
                del self._guardados[clave]
        claims = self._verificador(token)
        exp = claims.get("exp") if isinstance(claims, Mapping) else None
        if (isinstance(exp, (int, float)) and not isinstance(exp, bool)
                and exp > ahora):
            with self._candado:
                if len(self._guardados) >= self._maximo:
                    self._guardados = {
                        k: v for k, v in self._guardados.items() if v[1] > ahora}
                    if len(self._guardados) >= self._maximo:
                        self._guardados.clear()
                self._guardados[clave] = (dict(claims), float(exp))
        return claims


def pagina_proximamente() -> str:
    """El HTML de «Próximamente»."""
    return PAGINA_PROXIMAMENTE.read_text(encoding="utf-8")


def pagina_de_acceso(sin_rol: bool, acceso_restringido: str) -> str:
    """El HTML de la página de acceso. Sin rol trae el texto único de
    acceso restringido; sin sesión, ningún mensaje."""
    from html import escape

    crudo = PAGINA_DE_ACCESO.read_text(encoding="utf-8")
    return (crudo
            .replace(_HUECO_MENSAJE, escape(acceso_restringido) if sin_rol else "")
            .replace(_HUECO_RESTRINGIDO, escape(acceso_restringido, quote=True))
            .replace(_HUECO_SIN_ROL, "1" if sin_rol else ""))
