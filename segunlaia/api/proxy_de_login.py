"""Proxy inverso de `/__/auth/*` hacia el handler de Firebase Auth.

**Para qué.** El popup de login de Google abre `https://<authDomain>/__/auth/handler`.
Si `authDomain` es `<proyecto>.firebaseapp.com`, la persona ve ese dominio en
la barra del popup y Google le dice «continuar a <proyecto>.firebaseapp.com».
Con este proxy el `authDomain` es el propio host del servicio
(`firebase.web_config`), el handler se sirve desde ahí y el popup muestra
nuestro dominio. Es la opción «Proxy auth requests to firebaseapp.com» de
«Best practices for using signInWithRedirect on browsers that block
third-party storage access» (Firebase): GET y POST bajo `/__/auth/` reenviados
de forma transparente, sin 302.

**Qué no es: un proxy abierto.** El destino es UN host, fijado al montar
(`<proyecto>.firebaseapp.com`) y nunca leído de la petición; el prefijo es
uno (`/__/auth/`); cada segmento del resto de la ruta es un nombre de archivo
simple (sin `..`, sin `%2F`, sin esquema ni host). No se siguen redirecciones,
y una redirección de vuelta que apunte a otro host se corta con 502.

**Qué viaja.** De ida, solo las cabeceras que el handler necesita para
servir y negociar contenido; nunca `Cookie` ni `Authorization`: lo que el
navegador tenga para nuestro dominio no tiene por qué llegarle a otro. De
vuelta, el estado tal cual y una lista corta de cabeceras de contenido, caché
y seguridad; nunca `Set-Cookie`. El handler guarda su estado en el storage
del navegador, no en cookies.

**Sin auth propia.** Es parte de cómo se obtiene la credencial: no puede
pedirla.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response

PREFIJO = "/__/auth/"
RUTA = PREFIJO + "{resto:path}"
METODOS = ("GET", "POST")

#: Un nombre de archivo del handler (`handler`, `handler.js`, `iframe`…).
_SEGMENTO = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")
#: Un id de proyecto de GCP. El destino se arma con esto y nada más.
_PROYECTO = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")

CABECERAS_DE_IDA = (
    "accept",
    "accept-language",
    "content-type",
    "user-agent",
    "if-none-match",
    "if-modified-since",
)
CABECERAS_DE_VUELTA = (
    "content-type",
    "cache-control",
    "etag",
    "last-modified",
    "expires",
    "content-security-policy",
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
)

#: El handler responde en milisegundos; si no, la persona ve el popup en
#: blanco. Mejor un 504 visible que un worker colgado.
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
#: El POST del handler trae un formulario corto (respuesta del proveedor).
CUERPO_MAXIMO = 64 * 1024


def destino_de(proyecto_id: str) -> str:
    """El único host al que este proxy reenvía."""
    if not _PROYECTO.fullmatch(proyecto_id or ""):
        raise ValueError(f"Id de proyecto inválido para el proxy: {proyecto_id!r}")
    return f"{proyecto_id}.firebaseapp.com"


def resto_valido(resto: str) -> bool:
    """¿Es `resto` una ruta de archivos simples bajo `/__/auth/`?"""
    if not resto:
        return False
    return all(_SEGMENTO.fullmatch(s) for s in resto.split("/"))


def _location_de_vuelta(valor: str, destino: str) -> str | None:
    """Traduce el `Location` de una redirección del destino.

    Ruta absoluta del mismo host (`/algo`): se deja. Absoluto hacia el
    destino: se vuelve ruta, para que el navegador siga en nuestro host.
    Cualquier otra cosa —otro host, `//host`, `/\\host` (que el navegador lee
    como `//host`), una ruta relativa—: `None`, y la petición se corta.
    """
    partes = urlsplit(valor)
    if not partes.scheme and not partes.netloc:
        if valor.startswith("/") and valor[1:2] not in ("/", "\\"):
            return valor
        return None
    if partes.scheme == "https" and partes.netloc.lower() == destino:
        return partes.path + (f"?{partes.query}" if partes.query else "")
    return None


def montar_proxy_de_login(
    app: FastAPI,
    *,
    proyecto_id: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Monta `GET|POST /__/auth/{resto}` en `app`. Devuelve el destino.

    `transport` es para los tests (`httpx.MockTransport`); en producción va
    `None` y httpx usa la red.
    """
    destino = destino_de(proyecto_id)

    async def proxy(resto: str, request: Request) -> Response:
        if not resto_valido(resto):
            return PlainTextResponse("No encontrado", status_code=404)
        cuerpo = b""
        if request.method == "POST":
            largo = request.headers.get("content-length")
            if largo is not None and (not largo.isdigit() or int(largo) > CUERPO_MAXIMO):
                return PlainTextResponse("Cuerpo demasiado grande", status_code=413)
            cuerpo = await request.body()
            if len(cuerpo) > CUERPO_MAXIMO:
                return PlainTextResponse("Cuerpo demasiado grande", status_code=413)
        url = httpx.URL(scheme="https", host=destino, path=PREFIJO + resto)
        if request.url.query:
            url = url.copy_with(query=request.url.query.encode("ascii", "ignore"))
        ida = {k: request.headers[k] for k in CABECERAS_DE_IDA if k in request.headers}
        try:
            async with httpx.AsyncClient(
                    transport=transport, timeout=TIMEOUT,
                    follow_redirects=False, trust_env=False) as cliente:
                r = await cliente.request(
                    request.method, url, headers=ida, content=cuerpo or None)
        except httpx.TimeoutException:
            return PlainTextResponse("El servicio de acceso no respondió",
                                     status_code=504)
        except httpx.HTTPError:
            return PlainTextResponse("El servicio de acceso no está disponible",
                                     status_code=502)
        vuelta = {k: r.headers[k] for k in CABECERAS_DE_VUELTA if k in r.headers}
        if "location" in r.headers:
            location = _location_de_vuelta(r.headers["location"], destino)
            if location is None:
                return PlainTextResponse("Redirección no permitida",
                                         status_code=502)
            vuelta["location"] = location
        # `r.content` ya viene descomprimido: no se reenvía `content-encoding`
        # ni `content-length`, los pone la respuesta nueva.
        return Response(content=r.content, status_code=r.status_code,
                        headers=vuelta)

    app.add_api_route(RUTA, proxy, methods=list(METODOS),
                      include_in_schema=False)
    return destino
