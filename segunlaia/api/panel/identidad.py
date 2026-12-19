"""El origen público con que las páginas se presentan al compartirse.

Las etiquetas Open Graph (`og:url`, `og:image`) exigen una URL absoluta. Las
plantillas HTML traen el hueco `__ORIGEN_PUBLICO__` y el servidor lo rellena
al servir la página.

El host sale de `FIREBASE_AUTH_DOMINIOS`, la misma lista que declara cada
servicio y que elige el `authDomain` (`firebase.auth_domain`): el `Host` de
la petición solo elige entre esos dominios, nunca se copia. Un `Host` ajeno
(la URL `*.run.app`, uno inventado) da el primero, que es el de producción.
Sin lista (hoy, el panel por túnel) el origen es SIEMPRE `https://` más el
`Host` de la petición, sin puerto y solo si es un host válido: Cloud Run y el
balanceador terminan TLS delante, así que el esquema que ve la aplicación
(`http`, el de la petición interna) no es el público. Solo el modo local
(`localhost`, `127.0.0.1`, `[::1]`) conserva `http://` con su puerto. Un `Host`
inválido o ausente da origen vacío (URLs relativas), nunca texto copiado.

Los íconos y las imágenes viven en `static/` y se sirven sin sesión.
"""
from __future__ import annotations

from starlette.requests import Request

from segunlaia.api.firebase import (_HOST, _sin_puerto, auth_domain,
                                    dominios_de_login)

HUECO_ORIGEN = "__ORIGEN_PUBLICO__"

_LOOPBACK = frozenset({"localhost", "127.0.0.1", "[::1]"})


def origen_publico(request: Request) -> str:
    """`https://<host público>` para esta petición, sin barra final."""
    dominios = dominios_de_login()
    if dominios:
        return "https://" + auth_domain(request.headers.get("host"), dominios, "")
    crudo = (request.headers.get("host") or "").strip().lower()
    host = crudo.split("]")[0] + "]" if crudo.startswith("[") else _sin_puerto(crudo)
    if host in _LOOPBACK:
        return "http://" + crudo
    if _HOST.fullmatch(host):
        return "https://" + host
    return ""


def con_origen(html: str, request: Request) -> str:
    """El HTML con el hueco del origen relleno."""
    if HUECO_ORIGEN not in html:
        return html
    return html.replace(HUECO_ORIGEN, origen_publico(request))
