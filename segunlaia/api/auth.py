"""Identidad de las apps de Según la IA: ID token verificado en CADA endpoint, con la regla de dominio @ejemplo.org.

El verificador es inyectable (factory `make_require_user`) para que los tests
no toquen la red; el default (`google_token_verifier`) valida firma y vigencia
del ID token contra los certificados públicos de Google.

**La regla por defecto es SOLO el dominio, y eso no es un detalle.** Esta
factory la usa el panel:

    segunlaia/api/panel/app.py       -> el panel de producto

`segunlaia-api` está en Cloud Run con `allUsers` en `roles/run.invoker` y
expone `POST /runs`, que dispara el harvester: una corrida completa pagada.
Ensanchar la regla ACÁ ADENTRO —hacerla «dominio o alta» para
todos— abriría ese servicio junto con el panel. Por eso la admisión de
cuentas de fuera del dominio no es parte de la regla: es un argumento
opcional (`admite_externo`) que el llamador tiene que pasar explícitamente,
y sin él el comportamiento es solo dominio. Lo pasan el panel y el
back-office; `segunlaia-api` no, y hay tests que lo
exigen.
"""
from __future__ import annotations

import os
from typing import Callable

from fastapi import Header

from segunlaia.api.errors import ApiError

# ── Configuración de acceso: viene del entorno, no del código ────────────
#
# Ni el dominio con que se entra ni el administrador de arranque ni el
# correo de contacto tienen valor por omisión. Un servicio al que le falte
# alguno NO arranca y dice cuál falta: un valor por omisión escrito en el
# código (de cualquier dominio, también uno de ejemplo) deja el acceso
# abierto a esa cuenta sin que nadie lo haya decidido.
VAR_DOMINIO = "DOMINIO_PERMITIDO"
VAR_ADMIN = "ADMIN_DE_ARRANQUE"
VAR_CONTACTO = "CORREO_DE_CONTACTO"
VAR_PRIVACIDAD = "CORREO_DE_PRIVACIDAD"

# Solo para el modo local de los entrypoints (loopback, sin credenciales
# reales, nunca en un runtime administrado): valores neutros por rol.
DOMINIO_LOCAL = "ejemplo.org"
LOCAL_POR_OMISION = {
    VAR_DOMINIO: DOMINIO_LOCAL,
    VAR_ADMIN: f"admin@{DOMINIO_LOCAL}",
    VAR_CONTACTO: f"contacto@{DOMINIO_LOCAL}",
    VAR_PRIVACIDAD: f"privacidad@{DOMINIO_LOCAL}",
}


class ConfiguracionFaltante(RuntimeError):
    """Falta una variable de entorno obligatoria. El servicio no arranca."""


def exigir_variable(nombre: str, env=None) -> str:
    """El valor de una variable obligatoria, o `ConfiguracionFaltante` que
    nombra cuál falta (vacía o solo espacios cuenta como faltante)."""
    valor = (os.environ if env is None else env).get(nombre)
    if not isinstance(valor, str) or not valor.strip():
        raise ConfiguracionFaltante(
            f"Falta la variable de entorno obligatoria {nombre}. El servicio "
            "no arranca sin ella (no hay valor por omisión; ver .env.example).")
    return valor.strip()


def dominio_permitido(env=None) -> str:
    """El dominio de correo con que se entra (`DOMINIO_PERMITIDO`), sin `@`
    inicial y en minúsculas."""
    return exigir_variable(VAR_DOMINIO, env).lstrip("@").lower()


def correo_de_contacto(env=None) -> str:
    """El correo de contacto de la portada (`CORREO_DE_CONTACTO`)."""
    return exigir_variable(VAR_CONTACTO, env)


def correo_de_privacidad(env=None) -> str:
    """El correo de la política de privacidad (`CORREO_DE_PRIVACIDAD`)."""
    return exigir_variable(VAR_PRIVACIDAD, env)


def valores_del_modo_local(env) -> None:
    """Pone los valores neutros del modo local donde falte la variable.
    Solo lo llaman los entrypoints en modo local; nunca el camino real."""
    for nombre, valor in LOCAL_POR_OMISION.items():
        if not (env.get(nombre) or "").strip():
            env[nombre] = valor


def correo_local(env=None) -> str:
    """La identidad inventada del modo local: `local@` + el dominio vigente
    (o `ejemplo.org` si no hay)."""
    try:
        dominio = dominio_permitido(env)
    except ConfiguracionFaltante:
        dominio = DOMINIO_LOCAL
    return f"local@{dominio}"


def __getattr__(nombre: str):
    """`ALLOWED_DOMAIN` ya no es una constante: se lee de `DOMINIO_PERMITIDO`
    al pedirla (`from segunlaia.api.auth import ALLOWED_DOMAIN` sigue
    funcionando y falla con un mensaje claro si falta)."""
    if nombre == "ALLOWED_DOMAIN":
        return dominio_permitido()
    raise AttributeError(f"module {__name__!r} has no attribute {nombre!r}")

TokenVerifier = Callable[[str], dict]

# El 403 de una cuenta de fuera del dominio que no fue admitida. **No dice
# que exista un registro de altas, ni quién está en él.** Es el mismo texto
# para «nunca estuvo», «ya no está», «no tiene el rol» y «no se pudo
# consultar», porque un mensaje que distinguiera esos casos convertiría la
# puerta en un oráculo de membresía para cualquiera con una cuenta de
# Google.
ACCESO_RESTRINGIDO = "Acceso restringido: esta cuenta no tiene acceso."


def normalizar_correo(correo: object) -> str:
    """Un correo comparable: espacios recortados y minúsculas.

    Se aplica a LOS DOS lados de la comparación —al correo que viene en el
    token y al id del documento de `segunlaia_roles`, que se escribe ya
    normalizado— y por eso vive acá y no en cada consumidor: dos
    normalizaciones distintas son una normalización rota.

    El modo de falla que evita es feo de diagnosticar: una mayúscula en el
    alta («Nombre@ejemplo.cl») no entra, y la persona reporta «no me deja
    entrar», que es el mismo síntoma que una credencial vencida, que un
    dominio equivocado y que un deploy viejo.

    Lo que NO hace: tocar la parte local más allá de los espacios y la caja.
    Nada de quitar puntos ni sufijos `+algo`: eso es política de un proveedor
    de correo concreto, y aplicarla acá haría entrar a direcciones que nadie
    dio de alta.
    """
    return correo.strip().lower() if isinstance(correo, str) else ""


def google_token_verifier(token: str) -> dict:
    """Verifica un Google ID token (firma + expiración) y devuelve sus
    claims. Lanza ValueError si es inválido."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token

    return google_id_token.verify_oauth2_token(token, google_requests.Request())


def es_del_dominio(email: object) -> bool:
    """¿El correo es del dominio permitido? Compara el dominio completo, sin
    sufijos: `a@xejemplo.org` y `a@ejemplo.org.otro.com` no lo son."""
    return (isinstance(email, str)
            and email.rsplit("@", 1)[-1].lower() == dominio_permitido())


def make_require_user(
    verifier: TokenVerifier,
    admite_externo: Callable[[str], bool] | None = None,
    rol_para_todos: bool = False,
):
    """Dependency de FastAPI: exige `Authorization: Bearer <id_token>` de una
    cuenta verificada. 401 = sin credencial o credencial inválida; 403 =
    credencial válida pero sin acceso.

    Una cuenta @ejemplo.org verificada entra siempre. Una de fuera del dominio
    entra **solo** si el llamador pasó `admite_externo` y ese predicado
    contesta `True` para su correo normalizado. Con el valor por defecto
    (`None`) la regla es solo dominio — ver el docstring del archivo.

    Con `rol_para_todos=True` (y `admite_externo`), el dominio deja de ser
    suficiente: **también las cuentas @ejemplo.org** tienen que pasar el
    predicado. Es la regla del panel mientras no se lanza al público. El
    valor por defecto (`False`) deja el comportamiento de siempre; sin
    `admite_externo` el argumento no tiene efecto.

    **Falla cerrado.** Si el predicado lanza, la cuenta no entra: una falla
    al consultar quién está dado de alta es un 403, nunca un 200. El 403
    tiene el mismo texto (`ACCESO_RESTRINGIDO`) para todos los motivos.

    El orden de los chequeos importa: `email_verified` se exige ANTES de
    mirar el dominio o el predicado, así que estar dado de alta no salta la
    verificación del correo. Un correo sin verificar es un correo que
    cualquiera pudo declarar, y las altas se escriben con correos, no con
    identidades.
    """

    dominio_permitido()  # sin la variable no se construye la dependencia

    def require_user(authorization: str | None = Header(default=None)) -> dict:
        if not authorization or not authorization.startswith("Bearer "):
            raise ApiError("unauthorized", "Falta el header Authorization: Bearer <id_token>")
        token = authorization.removeprefix("Bearer ").strip()
        try:
            claims = verifier(token)
        except Exception:
            raise ApiError("unauthorized", "ID token inválido o expirado")
        email = claims.get("email")
        if not email or not claims.get("email_verified"):
            raise ApiError("forbidden", "La cuenta no tiene email verificado")
        if es_del_dominio(email) and not (rol_para_todos and admite_externo):
            return claims
        if admite_externo is None:
            raise ApiError("forbidden", f"Acceso restringido a cuentas @{dominio_permitido()}")
        correo = normalizar_correo(email)
        try:
            admitido = bool(correo) and admite_externo(correo) is True
        except Exception:
            admitido = False
        if admitido:
            return claims
        raise ApiError("forbidden", ACCESO_RESTRINGIDO)

    return require_user
