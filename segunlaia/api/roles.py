"""Qué puede hacer un correo: roles del panel
(contrato C14).

Este módulo contesta **una** pregunta: *¿qué roles tiene este correo?*. No
sabe qué rol exige cada ruta, no conoce FastAPI y **no importa nada de
ninguna app** — solo `auth.normalizar_correo` y un cliente de Firestore
inyectado. Lo usa el panel de producto (`segunlaia/api/panel/`). Hay un test que exige esa regla de imports (contrato C14).

`auth.py` contesta *quién eres* y este archivo *qué puedes*. Son dos preguntas
y conviene que sigan en dos archivos.

**Decisiones que están aquí y no se deducen del código de alrededor:**

1. **Firestore, no custom claims** (§1). Un rol revocado deja de valer en
   `TTL_CACHE_SEGUNDOS`, no en la hora que tarda un ID token en renovarse.
   Este back-office firma decisiones a nombre de personas; una hora de
   ventana es una hora en que alguien que ya no debería sigue firmando.

2. **Si Firestore no responde: DENEGAR** (§6.2). Es una decisión, no una
   consecuencia de dónde quedó el `try`: está escrita en la constante
   `ROLES_SI_FIRESTORE_NO_RESPONDE`. Fallar abierto convierte una caída de
   infraestructura en un bypass de autorización, y lo hace justo cuando
   nadie mira los logs por ese motivo. **Una excepción, la de §4:** el
   admin de arranque conserva `admin` aunque Firestore falle (cuenta de
   recuperación), y pierde solo lo que Firestore le habría sumado.

   **Y grita.** El `except` ancho se tragaba también los errores de
   programación propios, convirtiéndolos en «sin rol» — indistinguible de
   «esta persona no tiene permiso», así que quien lo depure busca en
   Firestore un documento que sí existe. Las dos causas ahora se registran
   distinto (`CAUSA_FIRESTORE_NO_CONTESTA` / `CAUSA_BUG_EN_LOS_ROLES`) sin
   que cambie nada de lo que se responde: las dos ramas deniegan, y el
   registro va envuelto en su propio `try` para que un logger roto no
   pueda abrir la puerta.

   **Lo que NO se registra es el mensaje de la excepción.** El valor
   sensible no es nuestro —viene dentro de una excepción de
   `google-cloud-*` o `google-auth`, con el formato que decida la
   librería— y no se tapa con patrones, porque tapar lo que hoy parece
   un secreto no dice nada del formato de la próxima versión. Se saca:
   quedan el tipo y la causa clasificada, que contestan *dónde buscar*,
   que era el valor del renglón. El texto exacto sigue en el stack, en
   local. Ver `_tipo_de_falla`.

3. **Una caché de 30 s acota las dos ventanas con el mismo número** (§6.2).
   Dentro del TTL una respuesta cacheada vale aunque Firestore no conteste,
   así que un corte corto no se nota; pasado el TTL se deniega. Y la
   revocación nunca tarda más que ese TTL. Por eso el número tiene que ser
   chico: es el mismo para la obsolescencia y para la tolerancia a fallos.

4. **Acceso siempre por doc-id directo, nunca `.where()`** (regla C4): sin
   índices compuestos.

5. **`admin` NO implica los demás** (§2). No hay herencia entre perfiles:
   `tiene_alguno` es una intersección y no una expansión, y lo que puede
   cada perfil está escrito fila por fila en `MATRIZ_DE_PERMISOS`, sin
   derivarse de otra fila. **Cambio de política:**
   Administración ahora clasifica, pero porque su fila de la matriz dice
   `clasificar`, no porque herede de `clasificador`. Quitar `clasificador`
   de la fila de otra persona no le quita nada a un admin, y al revés.

7. **Permisos, no nombres de rol** (contrato K2). Las guardas del servidor
   y la pantalla preguntan por un permiso (`marcas.ver`, `clasificar`…), y
   los dos salen de la MISMA tabla, `MATRIZ_DE_PERMISOS`. Toda cuenta
   @ejemplo.org verificada tiene el perfil base (`panel.ver`) sin necesitar
   fila; una cuenta de fuera del dominio no tiene ningún permiso, tenga la
   fila que tenga (`permisos_de`).

6. **Quedarse sin roles deja dicho POR QUÉ.** La respuesta no cambia —las
   seis formas devuelven el mismo conjunto vacío y hay un test que lo
   exige—, pero la pregunta de soporte que este módulo va a recibir,
   *«¿por qué no puede entrar fulano?»*, tenía seis respuestas posibles y
   cero señal para elegir entre ellas. Son trabajos muy distintos: *nunca
   se le dio rol* es administración; *está revocada* es correcto y
   esperado; *la fila está mal escrita* es un bug de quien la escribió, y
   hasta hoy se veía idéntico a «no tiene permiso». Los motivos están en
   las constantes `MOTIVO_*` y el registro lo hace `_sin_roles`.

   **Y se registra el CAMBIO de motivo, no la petición.** En modo sombra y
   durante la migración, «no tiene fila» va a ser el estado normal de casi
   todo el mundo: un renglón por petición convierte el log en ruido, que
   es exactamente la forma de perder la señal que esto viene a agregar. El
   argumento completo —y lo que se paga— está en `_sin_roles`.
"""
from __future__ import annotations

import os
import sys
import time
from typing import Callable, Iterable, Mapping

from segunlaia.api.auth import (VAR_ADMIN, es_del_dominio, exigir_variable,
                                normalizar_correo)

COLECCION_ROLES = "segunlaia_roles"

# K1 · Los cuatro perfiles de trabajo del back-office (2026-12-02).
ROL_CLASIFICADOR = "clasificador"
ROL_REVISOR = "revisor"
ROL_EDITOR_CATALOGO = "editor_catalogo"
ROL_ADMIN = "admin"

# K1 · Roles retirados. Siguen como constantes porque hay filas viejas que
# los traen; ninguno
# abre nada por su nombre.
#: Se lee como `editor_catalogo` mientras dure la transición (lo traduce
#: `_leer`, y la migración reescribe la fila).
ROL_EDITOR_FICHAS = "editor_fichas"
#: Retirado: quien solo debía ver tiene hoy el perfil base, que no necesita
#: fila. Una fila que solo trae `lector` no otorga ningún perfil.
ROL_LECTOR = "lector"

#: Lo que un rol retirado pasa a ser al leerlo. Lo que no está aquí ni en
#: `TODOS_LOS_ROLES` no otorga nada.
TRADUCCION_DE_ROLES_RETIRADOS: Mapping[str, str] = {
    ROL_EDITOR_FICHAS: ROL_EDITOR_CATALOGO,
}
ROLES_RETIRADOS = frozenset({ROL_EDITOR_FICHAS, ROL_LECTOR})

# §2 · Los cuatro perfiles de trabajo. Un nombre que no esté aquí no se
# puede otorgar desde Usuarios ni tiene fila en la matriz.
ROLES_CONOCIDOS = frozenset(
    {ROL_CLASIFICADOR, ROL_REVISOR, ROL_EDITOR_CATALOGO, ROL_ADMIN})

# §2 · El rol del panel de producto. Deja entrar al panel a una cuenta de
# FUERA de @ejemplo.org en los hosts del panel que piden login (lo lee
# `panel/app.py`); a las de @ejemplo.org no les cambia nada. **No es un
# perfil del back-office**: no está en la matriz, así que aquí no da ningún
# permiso. Y una cuenta de fuera no entra al back-office con ningún rol
# (`permisos_de`).
ROL_PANEL = "panel"

# Todos los roles que una fila de `segunlaia_roles` puede otorgar (ya
# traducidos). Una cadena cualquiera escrita a mano en el array `roles` de un
# documento, que no esté aquí ni en la traducción, no otorga nada.
TODOS_LOS_ROLES = ROLES_CONOCIDOS | {ROL_PANEL}

# --------------------------------------------------------------- K2
# Los permisos. Cada guarda del servidor y cada botón de la pantalla
# pregunta por UNO de estos nombres, nunca por un rol.
P_PANEL_VER = "panel.ver"
P_AVANCE_VER = "avance.ver"
P_MARCAS_VER = "marcas.ver"
P_FAMILIAS_VER = "familias.ver"
P_CLASIFICAR = "clasificar"
P_DISPARIDADES_VER = "disparidades.ver"
P_DISPARIDADES_DECIDIR = "disparidades.decidir"
P_CATALOGO_EDITAR = "catalogo.editar"
P_CATALOGO_PROPONER = "catalogo.proponer"
P_SOLICITUDES_SOLICITAR = "solicitudes.solicitar"
P_SOLICITUDES_CERRAR = "solicitudes.cerrar"
P_CUALITATIVA_OCULTAR = "cualitativa.ocultar"
P_USUARIOS_EDITAR = "usuarios.editar"
P_BUZON_RESPONDER = "buzon.responder"
#: Marcar como aplicado un cambio de familia (madre, grupo o alias). La
#: matriz de la maqueta lo da solo a Administración. No estaba en la lista
#: de K2: se agrega para no colgarlo de un permiso que no lo nombra.
P_FAMILIAS_APLICAR = "familias.aplicar"

PERMISOS = frozenset({
    P_PANEL_VER, P_AVANCE_VER, P_MARCAS_VER, P_FAMILIAS_VER, P_CLASIFICAR,
    P_DISPARIDADES_VER, P_DISPARIDADES_DECIDIR, P_CATALOGO_EDITAR,
    P_CATALOGO_PROPONER, P_SOLICITUDES_SOLICITAR, P_SOLICITUDES_CERRAR,
    P_CUALITATIVA_OCULTAR, P_USUARIOS_EDITAR, P_BUZON_RESPONDER,
    P_FAMILIAS_APLICAR,
})

#: El perfil que tiene toda cuenta @ejemplo.org verificada, sin fila. No es un
#: rol: no se guarda en `segunlaia_roles` ni se otorga desde Usuarios.
PERFIL_BASE = "base"

#: Lo que suma CUALQUIER perfil de trabajo (menú, opción b del equipo).
_VER_DE_TRABAJO = (P_AVANCE_VER, P_MARCAS_VER, P_FAMILIAS_VER)

# **La matriz.** Una fila por perfil, escrita entera y sin derivarse de otra
# (§2: no hay herencia; la fila de admin nombra `clasificar` en vez de
# heredarlo). De aquí salen las guardas del servidor (`permisos_de`) y la
# lista `permisos` de `/yo`, que es lo único que mira la pantalla. Fuente:
# «Menú y perfiles» de la maqueta del 2026-12-02.
MATRIZ_DE_PERMISOS: Mapping[str, frozenset[str]] = {
    PERFIL_BASE: frozenset({P_PANEL_VER}),
    ROL_CLASIFICADOR: frozenset({
        P_PANEL_VER, *_VER_DE_TRABAJO,
        P_CLASIFICAR, P_DISPARIDADES_VER, P_CATALOGO_PROPONER,
        P_SOLICITUDES_SOLICITAR,
    }),
    ROL_REVISOR: frozenset({
        P_PANEL_VER, *_VER_DE_TRABAJO,
        P_DISPARIDADES_VER, P_DISPARIDADES_DECIDIR, P_CUALITATIVA_OCULTAR,
        P_BUZON_RESPONDER,
    }),
    ROL_EDITOR_CATALOGO: frozenset({
        P_PANEL_VER, *_VER_DE_TRABAJO,
        P_CATALOGO_EDITAR, P_SOLICITUDES_CERRAR, P_DISPARIDADES_VER,
    }),
    ROL_ADMIN: frozenset({
        P_PANEL_VER, *_VER_DE_TRABAJO,
        P_USUARIOS_EDITAR, P_CLASIFICAR, P_DISPARIDADES_VER,
        P_DISPARIDADES_DECIDIR, P_CUALITATIVA_OCULTAR, P_BUZON_RESPONDER,
        P_CATALOGO_EDITAR, P_SOLICITUDES_SOLICITAR, P_SOLICITUDES_CERRAR,
        P_FAMILIAS_APLICAR,
    }),
}


def permisos_de(roles: Iterable[str], *, del_dominio: bool) -> frozenset[str]:
    """Los permisos de una cuenta: el perfil base si es del dominio, más los
    de cada perfil de trabajo que tenga.

    **Una cuenta de fuera del dominio no tiene ninguno**, tenga la fila que
    tenga (DECISIONES 2026-12-02: solo entran cuentas @ejemplo.org). Es la
    segunda capa; la primera es `make_require_user` sin `admite_externo`.
    Un rol que no tiene fila en la matriz (`panel`, uno inventado) no suma
    nada: el resolutor ya dejó dicho por qué.
    """
    if not del_dominio:
        return frozenset()
    out = set(MATRIZ_DE_PERMISOS[PERFIL_BASE])
    for rol in roles or ():
        if rol in ROLES_CONOCIDOS:
            out |= MATRIZ_DE_PERMISOS[rol]
    return frozenset(out)


def permisos_del_correo(resolutor, correo: object) -> frozenset[str]:
    """`permisos_de` para un correo, con su dominio y sus roles. Es lo que
    preguntan las guardas y las comprobaciones dentro de cada escritura."""
    return permisos_de(resolutor.roles_de(correo),
                       del_dominio=es_del_dominio(normalizar_correo(correo)))


def roles_que_dan(permiso: str) -> frozenset[str]:
    """Qué perfiles (incluido `PERFIL_BASE`) dan `permiso`: la matriz
    traspuesta, para los tests y para leer el inventario."""
    if permiso not in PERMISOS:
        raise ValueError(f"Permiso que no existe: {permiso!r}")
    return frozenset(p for p, ps in MATRIZ_DE_PERMISOS.items() if permiso in ps)

# §4 · El primer admin. Una sola cuenta, no una lista: una lista de
# emergencia se convierte en la lista de verdad. No es una puerta trasera
# oculta —está en el manifiesto de despliegue, se cambia por PR y git
# registra quién lo cambió— y es la **recuperación**: si alguien vacía `segunlaia_roles` por
# error, o Firestore no contesta, esta cuenta sigue entrando con `admin` y
# puede reconstruirla. Sin esto, un `delete` mal hecho deja el back-office
# inaccesible para siempre.
#
# **Además de `admin`, esta cuenta suma lo que tenga en Firestore**.
# Antes se cortaba antes de leer
# y devolvía solo `admin`, que no implica los demás roles (§2): su dueño no
# podía ver la cola ni escribiéndose una fila. Firestore AGREGA roles a esta
# cuenta; nunca le quita `admin` (ni una fila revocada, ni vacía, ni una
# falla de lectura).
#
# **El correo no está en el código: viene de `ADMIN_DE_ARRANQUE`** (variable
# obligatoria; sin ella `ResolutorDeRoles` no se construye y el servicio no
# arranca). Se cambia en el manifiesto de despliegue.
def correo_admin_de_arranque(env=None) -> str:
    """El correo del admin de arranque (`ADMIN_DE_ARRANQUE`)."""
    return exigir_variable(VAR_ADMIN, env)


def __getattr__(nombre: str):
    """`ADMIN_DE_ARRANQUE` se lee del entorno al pedirla."""
    if nombre == "ADMIN_DE_ARRANQUE":
        return correo_admin_de_arranque()
    raise AttributeError(f"module {__name__!r} has no attribute {nombre!r}")


# Lo que no se le puede quitar al admin de arranque, tenga o no fila.
ROLES_BASE_DEL_ADMIN_DE_ARRANQUE: frozenset[str] = frozenset({"admin"})

# §6.2 · El mismo número acota la ventana de revocación y la de tolerancia a
# un corte de Firestore. Subirlo alarga las dos.
TTL_CACHE_SEGUNDOS = 30.0

# §6.2 · **La decisión**, escrita como dato para que se lea como decisión y
# no como un efecto de dónde quedó el `try`: cuando Firestore no contesta,
# el correo no tiene ningún rol. Entre "nadie puede entrar un rato" y
# "cualquiera firma decisiones un rato", no hay duda.
ROLES_SI_FIRESTORE_NO_RESPONDE: frozenset[str] = frozenset()

# El `except` de §6.2 es ancho a propósito: cualquier falla deniega. El
# costo de esa amplitud es que **también se traga los errores de
# programación propios** y los convierte en «sin rol», que es
# indistinguible de «esta persona no tiene permiso». Quien lo depure va a
# buscar en `segunlaia_roles` un documento que sí existe.
#
# La amplitud se conserva —sigue denegando siempre— y lo que se agrega es
# **observabilidad**: las dos causas se registran distinto. Esto no es
# control de flujo; las dos ramas devuelven exactamente lo mismo.
CAUSA_FIRESTORE_NO_CONTESTA = "firestore_no_contesta"
CAUSA_BUG_EN_LOS_ROLES = "bug_en_los_roles"

# Excepciones que casi nunca vienen de la red y casi siempre vienen de
# nuestro propio código. No pretende ser una taxonomía exacta —por eso la
# rama de respaldo sigue siendo `except Exception`— sino separar el caso
# esperado del que no lo es. Un falso positivo aquí cambia un mensaje de
# log, nunca una respuesta.
FALLAS_DE_PROGRAMACION = (
    AttributeError, TypeError, NameError, KeyError, IndexError,
    AssertionError, ImportError, ValueError,
)

_TEXTO_DE_CAUSA = {
    CAUSA_FIRESTORE_NO_CONTESTA: (
        "Firestore no contestó. Es operación NORMAL y esperada: se deniega "
        "por §6.2 —entre que nadie entre un rato y que cualquiera firme un "
        "rato, no hay duda— y se reintenta en la próxima petición."),
    CAUSA_BUG_EN_LOS_ROLES: (
        "Falló el CÓDIGO DE ROLES, no Firestore. Esto NO es un permiso que "
        "falte: el documento puede existir y estar perfecto. Se deniega "
        "igual, pero el arreglo está aquí, no en `segunlaia_roles`."),
}


# §6.2 (la otra mitad) · **Por qué este correo se quedó sin roles.**
#
# `CAUSA_*` cubre las dos formas de FALLAR. Esto cubre las seis formas de
# terminar sin roles **sin que nada falle**, que son las que contestan la
# pregunta frecuente de soporte. Las seis devuelven `SIN_NINGUN_ROL` y se
# registran distinto: es observabilidad, no control de flujo.
MOTIVO_SIN_CORREO = "sin_correo_utilizable"
MOTIVO_SIN_FILA = "sin_fila_en_la_coleccion"
MOTIVO_SIN_CAMPO_ACTIVO = "fila_sin_campo_activo"
MOTIVO_FILA_REVOCADA = "fila_revocada"
MOTIVO_ROLES_MAL_FORMADOS = "roles_mal_formados"
MOTIVO_NINGUN_ROL_CONOCIDO = "ningun_rol_conocido"

# La respuesta de los seis caminos, escrita UNA vez. Que sea una sola
# constante —y un solo `return`, el de `_sin_roles`— es lo que impide que
# «agregar un motivo» se convierta por descuido en «cambiar una respuesta».
SIN_NINGUN_ROL: frozenset[str] = frozenset()

# Qué hacer con cada motivo, que es lo que el renglón del log tiene que
# contestar. «Sin roles» a secas es el texto que produce el diagnóstico
# equivocado: manda a buscar un permiso que falta incluso cuando el
# problema es una fila mal escrita o una revocación correcta.
_TEXTO_DE_MOTIVO = {
    MOTIVO_SIN_CORREO: (
        "El claim no trae un correo utilizable (ausente, vacío o no-texto). "
        "NO se tocó Firestore: un correo vacío no puede convertirse en un "
        "doc-id. Lo arregla quien emite el token, no un administrador."),
    MOTIVO_SIN_FILA: (
        "No hay fila en `segunlaia_roles` para este correo: NUNCA se le dio "
        "un rol. Es trabajo de ADMINISTRACIÓN, no un bug — y es el caso "
        "normal en modo sombra y durante la migración."),
    MOTIVO_SIN_CAMPO_ACTIVO: (
        "La fila existe y NO trae el campo `activo`. Se niega igual que una "
        "revocación, pero NO es una revocación: es una fila MAL ESCRITA. Lo "
        "arregla quien la escribió, no quien administra permisos."),
    MOTIVO_FILA_REVOCADA: (
        "La fila existe con `activo` falso: el acceso está REVOCADO a "
        "propósito. Esto es correcto y esperado; no hay nada que arreglar."),
    MOTIVO_ROLES_MAL_FORMADOS: (
        "La fila está activa pero su campo `roles` no es una lista (falta, "
        "o es un string, o es otra cosa). Es un BUG de quien escribió la "
        "fila, no un permiso que falte."),
    MOTIVO_NINGUN_ROL_CONOCIDO: (
        "La fila está activa y su campo `roles` es una lista, pero no quedó "
        "ninguno de los roles de §2: la lista está vacía o trae nombres "
        "que no son roles. Casi siempre un nombre mal tipeado — quien la "
        "escribió CREE haber otorgado algo y no otorgó nada. Una fila que "
        "solo trae `lector` cae aquí a propósito: el rol se retiró el "
        "2026-12-02 y una cuenta @ejemplo.org sin perfil tiene el perfil base."),
}


# §6.2 (la tercera mitad) · **El mensaje de la excepción NO se registra.**
#
# El valor sensible no es nuestro: viaja dentro de una excepción de
# `google-cloud-*` o `google-auth`, cuyo formato decide la librería y cambia
# entre versiones. Puede traer la URL de la petición con sus parámetros,
# encabezados, o material de credencial en un fallo de refresco.
#
# **Por eso no se redacta con patrones** —tapar lo que parezca `Bearer`, lo
# que parezca base64—: eso da un cierre falso, porque no hay forma de saber
# qué formato va a tener el mensaje de la próxima versión. La redacción por
# patrones de `segunlaia/models.py::sanear_error_message` es para la columna
# `error_message`, donde el texto ajeno es el único diagnóstico que hay y
# borrarlo entero cambia un problema de seguridad por uno de depuración.
# Aquí no es el caso: el diagnóstico ya está en otra parte.
#
# **Se saca**, y lo que queda contesta la misma pregunta que el detalle
# contestaba —*dónde buscar*—, que era su valor: la causa clasificada
# (`CAUSA_*`), su explicación, y el tipo de la excepción. Quien necesite el
# texto exacto lo tiene en el stack, en local, que es donde se depura.
#
# Misma regla y misma razón que `por_que_fallo` en
# `segunlaia/api/panel/feedback.py`: éste es el único camino de una
# excepción ajena a un registro, así que si alguien vuelve a meter
# `str(falla)` lo mete aquí, y aquí es donde miran los tests.

#: Lo que se registra cuando el nombre de la clase no tiene forma de nombre
#: de clase. Ver `_tipo_de_falla`.
TIPO_IRRECONOCIBLE = "?"


def _tipo_de_falla(falla: BaseException) -> str:
    """El nombre de la clase, y **solo si parece un nombre de clase**.

    Copiado de `_tipo_de` en `segunlaia/api/panel/feedback.py`, con su
    misma razón: el tipo sale del código de la librería y no de la
    respuesta del servidor, así que no es «texto ajeno» en el sentido de
    la regla de arriba. La comprobación igual se hace —cuesta una línea—
    para que la propiedad *aquí no entra nada que no sea una frase nuestra
    o un identificador* se pueda sostener leyendo este módulo, en vez de
    confiando en que nadie fabrique una clase con un nombre cualquiera.
    `google.api_core` fabrica clases de excepción en tiempo de ejecución.
    """
    n = type(falla).__name__
    return n if n.isascii() and n.isidentifier() and len(n) <= 60 \
        else TIPO_IRRECONOCIBLE


def clasificar_falla(falla: BaseException) -> str:
    """Cuál de las dos causas es. Solo decide qué se registra."""
    return (CAUSA_BUG_EN_LOS_ROLES
            if isinstance(falla, FALLAS_DE_PROGRAMACION)
            else CAUSA_FIRESTORE_NO_CONTESTA)


def _gritar_por_defecto(evento: dict) -> None:
    """A stderr, que no se bufferea: un aviso que llega tarde al log es un
    aviso que se lee después de haber buscado en el lugar equivocado."""
    print(f"[roles] {evento}", file=sys.stderr, flush=True)


def tiene_alguno(roles_del_correo: Iterable[str], requeridos: Iterable[str]) -> bool:
    """¿Alguno de los roles del correo está entre los requeridos?

    Es una **intersección**, no una expansión: `admin` no implica
    `clasificador`, `revisor` ni `editor_catalogo` (§2). Lo que Administración
    puede hacer está escrito en su fila de `MATRIZ_DE_PERMISOS` (incluido
    `clasificar`, desde el 2026-12-02), no heredado de otro perfil. Si alguna
    vez hiciera falta jerarquía, se agrega aquí y con un test — no por
    descuido en el llamador.
    """
    return bool(frozenset(roles_del_correo) & frozenset(requeridos))


def proyecto_de_roles(env: Mapping[str, str] | None = None) -> str:
    """El proyecto de GCP contra el que se leen los roles.

    **Sin default a propósito** (§6.3). `segunlaia/api/firebase.py` puede
    permitirse un proyecto por defecto porque apuntar al proyecto equivocado
    ahí deja a todos afuera (falla cerrado). Aquí un default silencioso haría
    que un despliegue mal configurado leyera una colección vacía de otro
    proyecto y negara todo con cara de problema de permisos: el error se
    trasladaría del despliegue al usuario. Mejor no arrancar.

    Vacío no cuenta: una variable declarada sin valor no es configuración.
    """
    env = os.environ if env is None else env
    for clave in ("ROLES_GCP_PROJECT", "GCP_PROJECT", "GOOGLE_CLOUD_PROJECT"):
        valor = (env.get(clave) or "").strip()
        if valor:
            return valor
    return ""


class _Entrada:
    """Una respuesta cacheada con el instante en que se guardó."""

    __slots__ = ("roles", "guardado_en")

    def __init__(self, roles: frozenset[str], guardado_en: float):
        self.roles = roles
        self.guardado_en = guardado_en


class ResolutorDeRoles:
    """Resuelve los roles de un correo contra `segunlaia_roles`.

    El cliente de Firestore se **inyecta**: los tests usan un fake y nadie toca
    la red. El reloj también se inyecta, porque un test del TTL que duerme
    30 segundos es un test que nadie va a correr.

    La caché es **por proceso** y en memoria. No se comparte entre réplicas
    de Cloud Run, y está bien: cada réplica tiene su propia ventana de
    TTL_CACHE_SEGUNDOS, no una ventana mayor.
    """

    def __init__(
        self,
        client,
        *,
        coleccion: str = COLECCION_ROLES,
        ttl_segundos: float = TTL_CACHE_SEGUNDOS,
        reloj: Callable[[], float] = time.monotonic,
        admin_de_arranque: str | None = None,
        avisar: Callable[[dict], None] | None = None,
    ):
        if client is None:
            # §6.3 · Sin cliente no hay resolutor. Se levanta al construir,
            # no en la primera petición.
            raise ValueError(
                "ResolutorDeRoles necesita un cliente de Firestore. Sin él no "
                "hay forma de saber qué puede hacer nadie, y un resolutor que "
                "se construye igual fallaría recién en la primera petición, "
                "pareciendo un problema de permisos del usuario.")
        self._client = client
        self._coleccion = coleccion
        self._ttl = ttl_segundos
        self._reloj = reloj
        self._admin_de_arranque = normalizar_correo(
            admin_de_arranque if admin_de_arranque is not None
            else correo_admin_de_arranque())
        self._avisar = avisar or _gritar_por_defecto
        self._cache: dict[str, _Entrada] = {}
        # El último motivo ya registrado para cada correo. Es la regla de
        # volumen de `_sin_roles`: se registra el cambio, no la petición.
        # Crece con la cantidad de correos DISTINTOS vistos, igual que
        # `self._cache` — no con el tráfico.
        self._ultimo_motivo: dict[str, str] = {}

    # --- Lo que necesita quien ESCRIBE `segunlaia_roles` (`usuarios.py`).
    # El cliente y la colección son los mismos que usa la lectura: una sola
    # puerta a Firestore, de modo que lo que se escribe es lo que se lee.
    @property
    def client(self):
        return self._client

    @property
    def coleccion(self) -> str:
        return self._coleccion

    @property
    def admin_de_arranque(self) -> str:
        return self._admin_de_arranque

    def invalidar(self, correo: object) -> None:
        """Olvida lo cacheado de `correo`: tras una escritura, ESTA réplica
        lo ve al instante. Las demás réplicas siguen con su propio TTL (hasta
        `TTL_CACHE_SEGUNDOS`), y por eso la pantalla avisa del plazo."""
        self._cache.pop(normalizar_correo(correo), None)

    def roles_de(self, correo: object) -> frozenset[str]:
        """Los roles de `correo`, o un conjunto vacío si no tiene ninguno.

        Un conjunto vacío es la respuesta de "no tiene rol", de "no está en
        la colección", de "está revocado" y de "Firestore no contestó". Son
        el mismo resultado a propósito: la puerta no es un oráculo de
        membresía (misma razón que `ACCESO_RESTRINGIDO` en `auth.py`).
        """
        normalizado = normalizar_correo(correo)
        if not normalizado:
            # (1 de 6) · El claim no trae un correo utilizable. No se toca
            # Firestore a propósito: un correo vacío no puede convertirse
            # en un doc-id. Se registra la FORMA de lo que llegó, no el
            # valor — basta para saber si es un `None`, un `int` o un
            # string en blanco, y no mete datos del token en el log.
            return self._sin_roles(
                "", MOTIVO_SIN_CORREO, llego=type(correo).__name__)

        # §4 · El admin de arranque tiene `admin` **pase lo que pase en
        # Firestore** —colección vacía, fila revocada o lectura caída— y
        # suma lo que la fila le dé. Todos los demás parten de cero.
        base = (ROLES_BASE_DEL_ADMIN_DE_ARRANQUE
                if normalizado == self._admin_de_arranque
                else SIN_NINGUN_ROL)

        ahora = self._reloj()
        entrada = self._cache.get(normalizado)
        if entrada is not None and (ahora - entrada.guardado_en) < self._ttl:
            # Dentro del TTL vale aunque Firestore esté caído: la respuesta
            # cacheada es la misma que habríamos dado hace un segundo.
            return entrada.roles

        # Dos ramas y **una sola respuesta**: las dos deniegan. Están
        # separadas para que el log distinga lo esperado de lo que no lo
        # es, no para hacer cosas distintas. La segunda sigue siendo
        # `except Exception`, y esa amplitud es la propiedad de §6.2: lo
        # que no supimos clasificar también deniega.
        try:
            roles = base | self._leer(normalizado)
        except FALLAS_DE_PROGRAMACION as falla:
            return self._denegar(normalizado, falla, base)
        except Exception as falla:
            return self._denegar(normalizado, falla, base)

        self._cache[normalizado] = _Entrada(roles, ahora)
        if roles:
            # Volvió a tener roles: si más adelante los pierde, ese motivo
            # vuelve a ser noticia. Sin esto, un correo que se revoca
            # DESPUÉS de haber estado activo podría no dejar renglón.
            # (Cuando `roles` está vacío, `_leer` ya pasó por `_sin_roles`
            # y acaba de anotar su motivo: pisarlo aquí lo borraría.)
            self._ultimo_motivo.pop(normalizado, None)
        return roles

    def _sin_roles(self, clave: str, motivo: str, **detalle) -> frozenset[str]:
        """Deja dicho POR QUÉ, y devuelve la respuesta de siempre.

        **Un solo `return`, el mismo para los seis motivos.** Esto es
        observabilidad y tiene que leerse así: agregar un motivo no puede
        cambiar una respuesta sin que se vea en esta línea.

        **El volumen.** Se registra el CAMBIO de motivo para un correo, no
        la petición. En modo sombra y durante la migración «no tiene fila»
        es el estado normal de casi todo el mundo, y un renglón por
        petición vuelve el log ilegible — que es la forma de perder la
        señal que esto viene a agregar. Con esta regla, un correo sin fila
        deja UN renglón mientras siga sin fila; si le crean la fila y
        después se la revocan, deja otro, que es justo el instante que
        alguien querría ver. El techo no es el tráfico sino la cantidad de
        correos distintos, igual que `self._cache`.

        **Lo que se paga:** el renglón de fulano puede ser viejo, y si el
        log rotó puede no estar. Para «¿por qué no puede entrar fulano?»
        alcanza —el motivo sigue siendo el mismo mientras no aparezca otro
        renglón— y es el precio de que el log se siga leyendo. Las dos
        alternativas que se descartaron: un contador agregado resuelve el
        volumen pero no contesta la pregunta (no se le puede preguntar por
        fulano), y un muestreo por tiempo deja la respuesta a suerte de
        cuándo preguntó.

        **El registro no puede cambiar la respuesta**, misma razón que en
        `_denegar`: va en su propio `try` para que un logger roto no pueda
        abrir la puerta ni convertir un 403 en un 500.
        """
        if self._ultimo_motivo.get(clave) != motivo:
            try:
                self._avisar({
                    "evento": "sin_roles",
                    "motivo": motivo,
                    "que_significa": _TEXTO_DE_MOTIVO[motivo],
                    "correo": clave,
                    **detalle,
                })
            except Exception:
                # A propósito **sin anotar**: un logger que falló esta vez
                # no puede dejar este motivo silenciado para siempre.
                pass
            else:
                self._ultimo_motivo[clave] = motivo
        return SIN_NINGUN_ROL

    def _denegar(self, doc_id: str, falla: BaseException,
                 base: frozenset[str] = ROLES_SI_FIRESTORE_NO_RESPONDE,
                 ) -> frozenset[str]:
        """§6.2 · DENEGAR, y gritar por qué.

        «Denegar» es devolver `base`: vacío para todos, y `{admin}` para el
        admin de arranque, que es la cuenta de recuperación (§4) y no puede
        quedar afuera justo cuando Firestore falla. No gana nada que no
        tuviera ya: lo que Firestore le sumaba (`clasificador`…) se pierde,
        igual que a cualquier otra cuenta, y la entrada de caché se descarta.

        La entrada vencida NO se resucita: pasado el TTL, un corte de
        Firestore es una indisponibilidad —ruidosa y se arregla— y no un
        bypass, que es silencioso.

        **El registro no puede cambiar la respuesta.** Va envuelto en su
        propio `try`, porque un logger que explota no puede abrir la
        puerta: sería convertir la observabilidad que acabamos de agregar
        en una forma nueva de fallar abierto, que es exactamente lo que
        §6.2 viene a evitar.

        **Y el mensaje de la excepción no entra.** Es texto de una librería
        ajena y puede traer credenciales; lo que se registra es el tipo y
        nuestra causa clasificada, que contestan lo mismo que el detalle
        contestaba. El argumento completo está arriba, en `_tipo_de_falla`.
        """
        self._cache.pop(doc_id, None)
        causa = clasificar_falla(falla)
        try:
            self._avisar({
                "evento": "roles_denegado_por_falla",
                "causa": causa,
                "que_significa": _TEXTO_DE_CAUSA[causa],
                "correo": doc_id,
                # El TIPO, comprobado. **Y nada del mensaje**: ver el
                # bloque de `_tipo_de_falla`. Lo que hay aquí ya contesta
                # dónde buscar, que era el valor del renglón.
                "excepcion": _tipo_de_falla(falla),
                "roles_que_conserva": sorted(base),
            })
        except Exception:
            # A propósito sin re-lanzar y sin log de respaldo: la única
            # garantía que importa aquí es la de abajo.
            pass
        return base

    def _leer(self, doc_id: str) -> frozenset[str]:
        """Un `get` por doc-id directo. Nunca `.where()` (regla C4).

        Las cinco salidas sin roles de aquí abajo **devuelven todas lo
        mismo** —`SIN_NINGUN_ROL`, por el único `return` de `_sin_roles`—
        y se registran distinto. Ninguna de las ramas que se agregaron
        cambia qué documento entra y cuál no.
        """
        snap = self._client.collection(self._coleccion).document(doc_id).get()
        if not snap.exists:
            # (2 de 6) · Nunca se le dio un rol: administración, no un
            # bug. Es el caso NORMAL en modo sombra, y por eso `_sin_roles`
            # registra el cambio de motivo y no la petición.
            return self._sin_roles(doc_id, MOTIVO_SIN_FILA)
        datos = snap.to_dict() or {}
        # `activo` ausente cuenta como inactivo: negar por defecto vale
        # también para los datos. Un documento al que le falta el campo
        # deja a alguien afuera, que es ruidoso y se arregla; el default
        # contrario haría que revocar borrando el campo otorgue en silencio.
        #
        # **Pero «ausente» y «falso» son dos cosas distintas**, y el
        # `datos.get("activo")` que había las unía: un `.get()` que
        # devuelve `None` comparado contra algo da `False`, así que el
        # rechazo salía igual —por casualidad, no por diseño—. Un mutante
        # que vuelva a poner el `.get()` en línea rechaza exactamente los
        # mismos documentos; lo único que se pierde es que la ausencia sea
        # una decisión con su propio renglón. Y era justo la que el
        # comentario de arriba llamaba «ruidosa y se arregla» mientras era
        # silenciosa e indistinguible de una revocación correcta. Dos
        # ramas que responden lo mismo y dicen cosas distintas.
        if "activo" not in datos:
            # (3 de 6) · Fila MAL ESCRITA. Lo arregla quien la escribió.
            return self._sin_roles(doc_id, MOTIVO_SIN_CAMPO_ACTIVO)
        if not datos["activo"]:
            # (4 de 6) · Revocación deliberada: correcta y esperada.
            return self._sin_roles(doc_id, MOTIVO_FILA_REVOCADA)
        declarados = datos.get("roles")
        if not isinstance(declarados, (list, tuple, set, frozenset)):
            # (5 de 6) · Bug de quien escribió la fila, no un permiso que
            # falte. Se registra el TIPO y no el valor.
            return self._sin_roles(
                doc_id, MOTIVO_ROLES_MAL_FORMADOS,
                tipo_de_roles=type(declarados).__name__)
        # K1 · `editor_fichas` se lee como `editor_catalogo` mientras haya
        # filas sin migrar; `lector` no se traduce a nada.
        conocidos = frozenset(
            TRADUCCION_DE_ROLES_RETIRADOS.get(r, r) for r in declarados
            if isinstance(r, str)
            and TRADUCCION_DE_ROLES_RETIRADOS.get(r, r) in TODOS_LOS_ROLES)
        if not conocidos:
            # (6 de 6) · La fila está activa y declara roles, pero ninguno
            # es un rol de §2. Sin este renglón se ve igual que «no
            # tiene fila», y no lo es: aquí alguien CREE haber otorgado
            # algo. Los nombres declarados sí van al log —son lo que
            # alguien escribió a mano, y verlos es el diagnóstico— con un
            # tope para que una lista enorme no se lleve el renglón.
            return self._sin_roles(
                doc_id, MOTIVO_NINGUN_ROL_CONOCIDO,
                declarados=sorted(str(r) for r in declarados)[:10])
        return conocidos


def firestore_de_roles(proyecto_id: str):
    """EL cliente de Firestore de los roles: siempre la base `(default)`,
    aunque `FIRESTORE_DATABASE` apunte los datos a otra."""
    from google.cloud import firestore

    return firestore.Client(project=proyecto_id)


def make_resolutor_de_roles(
    client=None,
    *,
    proyecto_id: str | None = None,
    env: Mapping[str, str] | None = None,
    coleccion: str = COLECCION_ROLES,
    ttl_segundos: float = TTL_CACHE_SEGUNDOS,
    reloj: Callable[[], float] = time.monotonic,
    avisar: Callable[[dict], None] | None = None,
) -> ResolutorDeRoles:
    """Construye el resolutor, o **se niega a construirse** (§6.3).

    Misma forma que `make_firebase_token_verifier` en
    `segunlaia/api/firebase.py`, y por la misma razón: un módulo de
    autorización que arranca mal configurado y recién falla cuando alguien
    pide algo traslada el error del despliegue al usuario, y lo hace
    parecer un problema de permisos.

    Sin `client` se construye el real, y ahí fallan las dos mitades de "no
    hay configuración": el proyecto, con el `ValueError` de aquí abajo, y las
    credenciales, con el `DefaultCredentialsError` que lanza el constructor
    de `firestore.Client`. Las dos al construir la app.

    `or` no sirve para el proyecto, igual que en `firebase.py`: un argumento
    **dado y vacío** es un error —alguien cree estar apuntando a algún
    lado—; omitirlo es pedir que se lea del entorno.
    """
    if client is None:
        pid = proyecto_de_roles(env) if proyecto_id is None else proyecto_id
        if not pid:
            raise ValueError(
                "No hay proyecto de GCP para los roles: define "
                "ROLES_GCP_PROJECT (o GCP_PROJECT / GOOGLE_CLOUD_PROJECT). "
                "Sin proyecto no se puede leer `segunlaia_roles`, y un "
                "servicio que arranca igual negaría todo con cara de "
                "problema de permisos del usuario en vez de cara de "
                "despliegue mal configurado.")
        client = firestore_de_roles(pid)
    return ResolutorDeRoles(
        client,
        coleccion=coleccion,
        ttl_segundos=ttl_segundos,
        reloj=reloj,
        avisar=avisar,
    )
