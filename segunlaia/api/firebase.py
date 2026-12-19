"""Firebase Auth del proyecto `mi-proyecto`: configuración web y
verificación de ID tokens.

**Por qué Firebase y no Google Identity Services.** Los dos paneles entraban
con GIS directo y validaban el ID token con `verify_oauth2_token`. Eso traía
dos problemas y el segundo es el grave:

1. Exigía un client ID de OAuth que nadie llegó a crear, así que hosteado
   **no dejaba entrar a nadie**.
2. `verify_oauth2_token(token, request)` sin `audience` **no comprueba para
   qué aplicación se emitió el token**. Un ID token de Google de cualquier
   otra app —propia o ajena— pasaba la verificación de firma y entraba.

`verify_firebase_token(token, request, audience=...)` cierra el (2) **por
construcción**: el `audience` es un argumento de la función, no un chequeo
que alguien tenga que acordarse de escribir después. Esa es la razón de
fondo del cambio, no un efecto lateral. Un `audience` que se olvida no
compila distinto, pero acá no hay forma de llamar a esto sin pasarlo: ver
`make_firebase_token_verifier`, que se niega a construir un verificador sin
proyecto.

**No agrega dependencias.** `verify_firebase_token` ya viene en el
`google-auth` instalado; no hace falta `firebase-admin`.

**El dominio NO se valida acá.** De eso se encarga `make_require_user`
(`segunlaia/api/auth.py`), que devuelve 403 a cualquier correo fuera de
`@ejemplo.org`. Acá se responde una sola pregunta: *¿este token es un ID token
legítimo de ESTE proyecto de Firebase?* Separarlas importa porque son dos
respuestas distintas para el usuario —401 «entrá de nuevo» contra 403 «tu
cuenta no entra»— y el front las trata distinto.

**Y se exige que se haya entrado con Google** (`firebase.sign_in_provider ==
"google.com"`). Hasta acá la puerta comparaba el SUFIJO del correo:
entraba quien presentara un token con `email_verified` y un correo
`@ejemplo.org`. Eso alcanzaba, pero por un motivo que no estaba comprobado en
ninguna parte: en el proyecto `mi-proyecto` el único proveedor habilitado
es `google.com` —sin email/password, sin teléfono, sin anónimo, sin blocking
functions— y entonces un `@ejemplo.org` verificado solo lo puede presentar quien
controle esa cuenta de Google. Pero eso es **configuración de consola**: se
desarma desde una pantalla, sin tocar el repo ni la suite, y sin que nada se
ponga rojo. Habilitar email/password en esa pantalla convertiría «tener la
cuenta de Google de la empresa» en «haber registrado una contraseña contra una
dirección `@ejemplo.org`», que no es la misma propiedad. El claim ya viaja en el
token que este archivo verifica hoy, así que comprobarlo no agrega
dependencias, ni una llamada de red, ni latencia: convierte en comprobación lo
que era una suposición sobre la consola.

Va **acá y no en `make_require_user`** porque `sign_in_provider` describe la
CREDENCIAL —cómo se acuñó este token— y no a la persona. Este archivo contesta
«¿es un ID token legítimo de este proyecto?», y «con qué proveedor se entró»
es parte de esa pregunta; `auth.py` contesta «¿esta persona entra?», que es
otra. La consecuencia es deliberada y es la correcta: la falla sale como
excepción del verificador y `make_require_user` la traduce a **401**, no a
403. El argumento está en `verificar`.

**Todos los valores de `web_config()` son públicos por diseño**: viajan en
el bundle de cualquier app web de Firebase y el navegador los manda en cada
petición de login. La `apiKey` de Firebase no es un secreto: identifica al
proyecto, no autoriza nada. Quien autoriza es la lista de dominios
permitidos del proyecto, más la verificación del token de este archivo.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import base64
import binascii
import json
import os
import re
import threading
import time
from typing import Any, Callable, Mapping

# El proyecto de Firebase. Es TAMBIÉN el `audience` de los ID tokens que
# emite, y por eso vive en una sola constante: si el que valida el servidor y
# el que usa el navegador se separaran, nadie podría entrar (falla cerrado,
# pero por el motivo equivocado y sin dejar rastro de por qué).
def __getattr__(nombre: str):
    """`PROYECTO_POR_DEFECTO` no es una constante: es `GCP_PROJECT`, y
    sin él se falla con un mensaje claro (ver `segunlaia.proyecto`)."""
    if nombre == "PROYECTO_POR_DEFECTO":
        return proyecto_gcp()
    raise AttributeError(nombre)

# Configuración de la app web registrada en ese proyecto. Pública por
# diseño: ver el docstring del módulo.
_API_KEY = ""  # FIREBASE_API_KEY
_MESSAGING_SENDER_ID = ""  # FIREBASE_MESSAGING_SENDER_ID
# La app web registrada en el proyecto. Su nombre en la consola es una
# etiqueta, no una URL — no se resuelve, y nada lo compara contra el host
# desde el que se entra. Si el panel cambia de dominio,
# lo que hay que mover para que el login siga funcionando NO es este nombre
# sino la lista de **dominios autorizados** del proyecto, que es configuración
# de consola y no vive en el repo. Sin el dominio nuevo en esa lista el popup
# muere con `auth/unauthorized-domain`, un error que no se parece a su causa.
#
# **No participa en la verificación del token**: `verify_firebase_token` valida
# contra el `projectId`, así que esto es puramente del lado del navegador.
_APP_ID = ""  # FIREBASE_APP_ID

# `iss` de un ID token de Firebase. Se comprueba además del `audience`
# porque los certificados de `securetoken@system` firman los tokens de
# TODOS los proyectos de Firebase: el emisor por sí solo no distingue
# proyectos. Hoy el `audience` ya alcanza para distinguirlos; esto es la
# segunda vuelta de llave, barata, para que la propiedad no dependa de un
# solo chequeo.
_EMISOR = "https://securetoken.google.com/{proyecto}"

# El único proveedor con el que se entra a los paneles. Es el valor
# que Firebase pone en `firebase.sign_in_provider` tras un login con Google;
# los otros que puede poner —`password`, `phone`, `anonymous`, `custom`, el id
# de un SAML/OIDC— no se aceptan. Ver el docstring del módulo y `verificar`.
PROVEEDOR_EXIGIDO = "google.com"


def proveedor_de_entrada(claims: Mapping) -> str | None:
    """El `firebase.sign_in_provider` del token, o `None` si no se sabe.

    Devuelve `None` en tres casos que para el llamador son el mismo —**no se
    sabe con qué proveedor se entró**—: el claim ausente, un `firebase` que no
    es un objeto, y un valor que no es un string no vacío.

    Está escrito como una función con nombre, y no como un
    `claims.get("firebase", {}).get("sign_in_provider")` en línea, porque el
    caso del claim AUSENTE tiene que rebotar por diseño y no por casualidad.
    Un `.get()` que devuelve `None` comparado contra un string da `False`, y
    eso se parece mucho a una comprobación; pero también la da un typo en el
    nombre del claim, y también la daría un día en que Firebase anidara el
    dato en otra parte. Un acceso directo (`claims["firebase"][...]`)
    levantaría `KeyError`/`TypeError`, que `make_require_user` traduce al
    mismo 401: el comportamiento coincidiría igual, y seguiría sin ser una
    decisión. Acá la ausencia es un caso nombrado, con su propio mensaje y su
    propio test.
    """
    bloque = claims.get("firebase")
    if not isinstance(bloque, Mapping):
        return None
    valor = bloque.get("sign_in_provider")
    return valor if isinstance(valor, str) and valor else None


def proyecto(env: Mapping[str, str] | None = None) -> str:
    """El proyecto de Firebase contra el que se entra.

    `FIREBASE_PROJECT_ID` permite apuntar a otro proyecto (un entorno de
    pruebas) sin tocar el código. Vacío no cuenta: una variable declarada sin
    valor no es una configuración.
    """
    env = os.environ if env is None else env
    return env.get("FIREBASE_PROJECT_ID") or proyecto_gcp(env)


#: Un nombre de host DNS en minúsculas, sin puerto. Lo que no calce no entra
#: en la lista de dominios de login.
_HOST = re.compile(
    r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


def dominios_de_login(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Los hosts que pueden ser `authDomain`, en orden; el primero es el de
    producción y el que se usa ante un `Host` desconocido.

    Salen de `FIREBASE_AUTH_DOMINIOS` (separados por coma), que cada servicio
    declara en su YAML. Cada uno tiene que servir `/__/auth/*` con el proxy
    (`proxy_de_login.py`). Una entrada mal escrita no se descarta en
    silencio: se lanza al construir, porque una lista recortada sin aviso es
    un login que falla solo en el host que se cayó.
    """
    env = os.environ if env is None else env
    crudo = env.get("FIREBASE_AUTH_DOMINIOS") or ""
    dominios = tuple(d.strip().lower() for d in crudo.split(",") if d.strip())
    malos = [d for d in dominios if not _HOST.fullmatch(d)]
    if malos:
        raise ValueError(f"FIREBASE_AUTH_DOMINIOS trae hosts inválidos: {malos!r}")
    return dominios


def _sin_puerto(host: str | None) -> str:
    h = (host or "").strip().lower()
    return h.rsplit(":", 1)[0] if ":" in h else h


def auth_domain(host: str | None, dominios: tuple[str, ...],
                proyecto_id: str) -> str:
    """El `authDomain` para una petición que llegó con este `Host`.

    El valor devuelto es SIEMPRE un elemento de `dominios` (o, sin lista, el
    `firebaseapp.com` del proyecto): el `Host` solo elige entre ellos, nunca
    se copia. Así un `Host` inventado no puede terminar como `authDomain`.

    Sin lista —modo local, tests— queda el `firebaseapp.com`, que
    funciona sin proxy desde cualquier origen autorizado.
    """
    if not dominios:
        return f"{proyecto_id}.firebaseapp.com"
    h = _sin_puerto(host)
    for d in dominios:
        if d == h:
            return d
    return dominios[0]


def web_config(env: Mapping[str, str] | None = None,
               host: str | None = None) -> dict:
    """Lo que el navegador necesita para PEDIR una credencial.

    `projectId` sale de `proyecto()`, el mismo valor que el servidor exige
    como `audience`. No son dos constantes que haya que mantener iguales:
    es una sola leída dos veces, justamente para que no puedan separarse.

    `authDomain` lo elige `auth_domain` según el `Host` de la petición entre
    los `dominios_de_login`: es el host que ve la persona en el popup de
    Google, y por eso es el nuestro y no `<proyecto>.firebaseapp.com`.

    No lleva `storageBucket`: ningún front usa Storage, y su valor nombraba
    el proyecto.
    """
    env = os.environ if env is None else env
    p = proyecto(env)
    return {
        "apiKey": env.get("FIREBASE_API_KEY") or _API_KEY,
        "authDomain": auth_domain(host, dominios_de_login(env), p),
        "projectId": p,
        "messagingSenderId": (
            env.get("FIREBASE_MESSAGING_SENDER_ID") or _MESSAGING_SENDER_ID),
        "appId": env.get("FIREBASE_APP_ID") or _APP_ID,
    }


# ── Antes de verificar: forma de JWT y certificados en caché ──────────────
#
# `verify_firebase_token` descarga los certificados de Google ANTES de mirar
# el token, y lo hacía con un `Request()` nuevo por llamada: cada Bearer,
# incluso basura, era una petición HTTP saliente. Ahora (1) lo que no tiene
# forma de ID token se rechaza sin red y (2) los certificados se guardan en
# memoria según su `Cache-Control` (como máximo una hora).

#: Un ID token de Firebase mide ~1 KB; con holgura, nada legítimo pasa de 8 KB.
LARGO_MAXIMO_DE_TOKEN = 8192
#: Tres segmentos base64url separados por puntos, sin relleno.
_FORMA_DE_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
#: Lo que más se guardan los certificados, aunque Google diga más.
SEGUNDOS_MAXIMOS_DE_CERTIFICADOS = 3600.0
#: Lo que espera la descarga de los certificados (el default de google-auth
#: es 120 s, que con la puerta bloqueada es una eternidad).
SEGUNDOS_DE_DESCARGA = 10.0


class TokenMalFormado(ValueError):
    """El Bearer no tiene forma de ID token: se rechaza sin ir a la red."""


def exigir_forma_de_jwt(token: Any) -> None:
    """Levanta `TokenMalFormado` si `token` no puede ser un ID token de
    Firebase: no es texto, es demasiado largo, no son tres segmentos
    base64url, o la cabecera no es un JSON con `alg: RS256` y `kid`. El
    mensaje no repite el valor recibido."""
    if not isinstance(token, str) or not token:
        raise TokenMalFormado("El token está vacío o no es texto")
    if len(token) > LARGO_MAXIMO_DE_TOKEN:
        raise TokenMalFormado("El token es demasiado largo")
    if not _FORMA_DE_JWT.fullmatch(token):
        raise TokenMalFormado("El token no tiene forma de JWT")
    cabecera = token.split(".", 1)[0]
    try:
        datos = json.loads(base64.urlsafe_b64decode(
            cabecera + "=" * (-len(cabecera) % 4)))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise TokenMalFormado("La cabecera del token no es JSON") from None
    if (not isinstance(datos, dict) or datos.get("alg") != "RS256"
            or not isinstance(datos.get("kid"), str)):
        raise TokenMalFormado("La cabecera del token no es la de un ID token")


def _max_age(cache_control: str | None) -> float | None:
    m = re.search(r"max-age=(\d+)", cache_control or "")
    return float(m.group(1)) if m else None


class TransporteConCache:
    """Un `google.auth.transport.Request` que guarda las respuestas 200 a
    los GET (los certificados) hasta su `max-age`, con tope de
    `SEGUNDOS_MAXIMOS_DE_CERTIFICADOS`. Una respuesta que no es 200 no se
    guarda. Usa UNA sesión HTTP para todo el proceso."""

    def __init__(self, transporte: Callable[..., Any] | None = None,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._transporte = transporte
        self._reloj = reloj
        self._candado = threading.Lock()
        self._guardado: dict[str, tuple[float, Any]] = {}

    def _real(self) -> Callable[..., Any]:
        if self._transporte is None:
            import requests
            from google.auth.transport import requests as google_requests

            self._transporte = google_requests.Request(session=requests.Session())
        return self._transporte

    def __call__(self, url: str, method: str = "GET", body=None, headers=None,
                 timeout=None, **kwargs):  # noqa: ANN001
        if method != "GET":
            return self._real()(url, method=method, body=body, headers=headers,
                                timeout=timeout, **kwargs)
        with self._candado:
            hay = self._guardado.get(url)
            if hay is not None and self._reloj() < hay[0]:
                return hay[1]
        r = self._real()(url, method=method, body=body, headers=headers,
                         timeout=timeout or SEGUNDOS_DE_DESCARGA, **kwargs)
        if getattr(r, "status", None) == 200:
            dice = _max_age((getattr(r, "headers", None) or {}).get("cache-control")
                            or (getattr(r, "headers", None) or {}).get("Cache-Control"))
            vida = min(dice if dice is not None else SEGUNDOS_MAXIMOS_DE_CERTIFICADOS,
                       SEGUNDOS_MAXIMOS_DE_CERTIFICADOS)
            if vida > 0:
                with self._candado:
                    self._guardado[url] = (self._reloj() + vida, r)
        return r


#: El transporte de TODO el proceso: una sesión y un juego de certificados,
#: compartidos por el panel y el back-office.
TRANSPORTE = TransporteConCache()


def make_firebase_token_verifier(proyecto_id: str | None = None):
    """Un verificador de ID tokens de Firebase atado a UN proyecto.

    Se construye con el proyecto —no se lee dentro de la función— para que
    el `audience` quede fijado en el arranque y no pueda cambiar bajo los
    pies de una petición. Sin proyecto no hay verificador: se levanta acá, al
    construir la app, en vez de dejar pasar todo en la primera petición.

    `audience=None` haría que `verify_firebase_token` **no valide el
    `audience`**, que es exactamente el agujero que este cambio viene a
    cerrar. Por eso el guardia es un `ValueError` y no un valor por defecto.
    """
    # `or` no sirve acá: `make_firebase_token_verifier(os.environ.get(...))`
    # con la variable vacía caería al proyecto por defecto en silencio, que
    # es justo el caso en que alguien CREE estar apuntando a otro lado. Un
    # argumento dado y vacío es un error; omitirlo es pedir el default.
    pid = proyecto() if proyecto_id is None else proyecto_id
    if not pid:
        raise ValueError(
            "No hay proyecto de Firebase: sin él `verify_firebase_token` no "
            "valida el `audience` y aceptaría tokens emitidos para cualquier "
            "otra aplicación.")
    emisor = _EMISOR.format(proyecto=pid)

    def verificar(token: str) -> dict:
        """Verifica firma, vigencia, `audience`, emisor Y proveedor de entrada.
        Lanza si algo no cuadra.

        **Por qué el proveedor se exige acá, y por qué eso es un 401.**
        `firebase.sign_in_provider` dice cómo se acuñó ESTE token, no quién es
        la persona. La misma cuenta, el mismo correo y la misma casilla
        `email_verified` pueden presentar un token con `google.com` un segundo
        después: lo que no sirve es la credencial, no el usuario. Decirle 403
        —«tu cuenta no entra»— sería decirle algo falso, y además lo mandaría
        a pedir un acceso que ya tiene en vez de a volver a entrar, que es el
        único arreglo. El 401 lo deja exactamente donde tiene que estar: el
        front limpia el token y muestra el gate, y el gate ofrece un solo
        login —`GoogleAuthProvider` + `signInWithPopup`, en
        `panel/static/app.js`—, así que el reintento que el 401 provoca es
        precisamente el que arregla el problema. No es un login que nunca va a
        funcionar: es el que funciona.

        **El mensaje no es un oráculo.** `make_require_user` no propaga el
        texto de esta excepción: traduce CUALQUIER falla del verificador al
        mismo «ID token inválido o expirado». O sea que la puerta contesta
        igual ante una firma mala, un `audience` ajeno, un emisor equivocado,
        un token vencido, un proveedor distinto y un claim ausente. Nadie
        puede usarla para averiguar qué proveedores tiene habilitados el
        proyecto, ni para distinguir «no viene el claim» de «viene otro». Esa
        indistinguibilidad es la misma disciplina del 403 de `ACCESO_RESTRINGIDO`
        en `auth.py`, que no revela que exista una lista ni quién está en ella.
        Los dos textos de abajo son para el que lee un stack trace, no para la
        persona que toca la puerta, y por eso pueden ser distintos entre sí sin
        decirle nada a nadie — y por eso ninguno repite el valor recibido.
        """
        from google.oauth2 import id_token as google_id_token

        # Lo que no puede ser un ID token se rechaza sin ir a la red.
        exigir_forma_de_jwt(token)
        claims = google_id_token.verify_firebase_token(
            token, TRANSPORTE, audience=pid)
        if not claims:
            raise ValueError("El ID token no trae claims")
        if claims.get("iss") != emisor:
            raise ValueError(
                f"El ID token lo emitió {claims.get('iss')!r} y no {emisor!r}")
        proveedor = proveedor_de_entrada(claims)
        if proveedor is None:
            raise ValueError(
                "El ID token no declara `firebase.sign_in_provider`: no se "
                "sabe con qué proveedor se entró, y no saberlo no es lo mismo "
                "que que sea el correcto")
        if proveedor != PROVEEDOR_EXIGIDO:
            raise ValueError(
                f"El ID token no se obtuvo entrando con {PROVEEDOR_EXIGIDO!r}")
        return claims

    return verificar
