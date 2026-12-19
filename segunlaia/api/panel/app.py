"""El panel de producto (FastAPI). Grilla de categorías, fichas y drill-down.

`/health` es público; todo lo demás cuelga de un router protegido con la
auth de `segunlaia/api/auth.py`, sobre **ID tokens de Firebase Auth** del
proyecto `mi-proyecto` — el mismo login que el resto del stack.

**Quién entra acá: cuenta `@ejemplo.org` verificada, O una cuenta de fuera
del dominio dada de alta en `segunlaia_roles` con el rol `panel`.** En la
aplicación de los hosts con login (`solo_hosts_internos`, ver
`por_host.py`) las cuentas @ejemplo.org entran por dominio, con fila o sin
ella; en la del sitio público, las rutas que no son lecturas abiertas le
exigen el rol `panel` a toda cuenta, también a @ejemplo.org. Una de fuera
necesita su fila activa con `panel`: un rol del back-office no alcanza, y
sin fila, sin el rol, con la fila revocada o con Firestore sin contestar,
recibe 403. La regla es de ESTE panel: quien llame a la factory sin
`admite_externo` exige el dominio, y nada más. Ver el docstring
de `make_require_user` y `segunlaia/api/roles.py`.

**La zona privada sigue siendo solo de la organización** (`es_de_la_organizacion`): una cuenta
de fuera con el rol `panel` ve la zona pública.

**Por qué Firebase y no Google Identity Services.** El verificador anterior
era `verify_oauth2_token(token, request)` **sin `audience`**: aceptaba un ID
token de Google emitido para cualquier otra aplicación. `segunlaia/api/
firebase.py` lo cierra por construcción —el `audience` es un argumento
obligatorio de `verify_firebase_token`, no un chequeo que haya que recordar—
y de paso quita la dependencia de un client ID de OAuth que nunca se creó.

**Acá no hay ningún modo sin auth.** Esta función no lee ni una variable de
entorno para apagarla: la única puerta es inyectar un `token_verifier`, que
es lo que hacen los tests. Un interruptor de «dev sin auth» suelto en la app
es exactamente la clase de cosa que sobrevive a un deploy y deja el panel
abierto.

Quien decide usar esa puerta es `panel/__main__.verificador_y_host`, y lo
hace con dos barreras independientes —aborta en un runtime administrado, y
el modo local ata a loopback— para que la bandera no pueda llegar encendida
a un despliegue. Acá solo se REPORTA el resultado, en `auth_desactivada` de
`/auth/config`, porque el front necesita saber si montar el login.

**Gotcha del stack:** FastAPI no aplana los routers incluidos en
`app.routes` — contar rutas ahí da un falso «0 endpoints montados». El
contrato real de rutas se lee de `app.openapi()["paths"]`, y hay un test que
lo exige.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
import dataclasses
import functools
import hashlib
import logging
import mimetypes
from pathlib import Path

import re
import threading
import time

from fastapi import APIRouter, Depends, FastAPI, Header, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response, StreamingResponse)

from starlette.exceptions import HTTPException as StarletteHTTPException

from segunlaia.api.auth import (ACCESO_RESTRINGIDO, TokenVerifier,
                                dominio_permitido,
                                make_require_user)
from segunlaia.api.errors import ApiError
from segunlaia.api.firebase import (
    dominios_de_login, make_firebase_token_verifier, proyecto, web_config)
from segunlaia.api.proxy_de_login import PREFIJO as PREFIJO_LOGIN
from segunlaia.api.proxy_de_login import montar_proxy_de_login
from segunlaia.api.panel import cartera as cartera_mod
from segunlaia.api.panel import clase_de_mencion
from segunlaia.api.panel import cualitativa as cualitativa_mod
from segunlaia.api.panel import decisiones_cualitativa as decisiones_mod
from segunlaia.api.panel import fotos_lugares as fotos_mod
from segunlaia.api.panel import identidad as identidad_mod
from segunlaia.api.panel import jerarquia as jerarquia_mod
from segunlaia.api.panel import nombre as nombre_mod
from segunlaia.api.panel import og_rubro as og_rubro_mod
from segunlaia.api.panel import origenes as origenes_mod
from segunlaia.api.panel import portada as portada_mod
from segunlaia.api.panel import respuestas as respuestas_mod
from segunlaia.api.panel import sin_menciones as SM
from segunlaia.api.panel import tarjetas as tarjetas_mod
from segunlaia.api.panel import vista_ai_mode
from segunlaia.api.panel import vistas
from segunlaia.api.panel import vocabulario
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.markdown import (Resaltado, render_con_diagnostico,
                                           texto_plano)
from segunlaia.api.panel import store as store_mod
from segunlaia.api.panel.store import PanelStore, SeleccionVacia
from segunlaia.api.roles import ROL_PANEL
from segunlaia.scoring import dimensiones as dimensiones_mod
from segunlaia.scoring.grupos import ErrorGrupos

ESTATICOS = Path(__file__).resolve().parent / "static"
#: Las rutas de LECTURA de la API que, en un host público
#: (`PORTADA_PUBLICA_HOSTS`), se sirven SIN sesión. Lista cerrada, por
#: método y plantilla de ruta: una ruta nueva nace con login, y para abrirla
#: hay que escribirla acá (hay un test que recorre `app.routes`). Quien
#: entra sin sesión es un anónimo con claims vacíos: para `es_de_la_organizacion` es
#: una cuenta de fuera, así que no ve nada de la zona privada.
#: `POST /api/feedback` NO está: enviar una opinión exige login en todo host.
RUTAS_ABIERTAS: frozenset[tuple[str, str]] = frozenset(("GET", "/api" + r) for r in (
    "/grilla", "/categorias", "/categorias/orden", "/categoria/{category_id}",
    "/marca/{brand_id}", "/marca/{brand_id}/fuentes", "/marca/{brand_id}/cartera",
    "/marca/{brand_id}/cartera/fuentes", "/marca/{brand_id}/cualitativa",
    "/marca/{brand_id}/superficie/{plataforma}",
    "/marca/{brand_id}/respuestas/opciones", "/marca/{brand_id}/respuestas",
    "/respuesta/{response_id}", "/foto-lugar/{data_cid}",
))
#: Las rutas que sirven respuestas completas o lo que sale de ellas (la foto
#: de un lugar de AI Mode, la validación del resaltado). Con
#: `con_respuestas=False` no se registran (`create_panel_app`).
RUTAS_DE_RESPUESTAS: frozenset[tuple[str, str]] = frozenset(("GET", "/api" + r) for r in (
    "/marca/{brand_id}/superficie/{plataforma}",
    "/marca/{brand_id}/respuestas/opciones", "/marca/{brand_id}/respuestas",
    "/respuesta/{response_id}", "/foto-lugar/{data_cid}", "/validacion",
))
# `/api/validacion` NO: su único consumidor es el chip de la cabecera, que
# solo se dibuja para una cuenta de la organización (el anónimo recibiría `veredicto`
# nulo) y en frío cuesta las invariantes completas (~90 MB). El front
# público no la pide.

def es_lectura_abierta(request: Request, host_publico: bool) -> bool:
    """¿Esta petición es una lectura de `RUTAS_ABIERTAS` en un host público?
    La ruta sale de la que FastAPI ya resolvió (`scope["route"]`); sin ella,
    no: falla cerrado, con login."""
    if not host_publico or request.method != "GET":
        return False
    plantilla = getattr(request.scope.get("route"), "path", None)
    return ("GET", plantilla) in RUTAS_ABIERTAS


#: Lo que recibe una lectura abierta en caché compartida. Las cifras de un
#: pin no cambian; cinco minutos es el default de la caché del servidor
#: (`cache.SEGUNDOS_DE_CACHE`; producción la sube a una hora). Se deja
#: corto a propósito: un navegador o un intermediario no se entera de un
#: despliegue.
CACHE_DE_LECTURA_ABIERTA = "public, max-age=300"
log = logging.getLogger(__name__)

#: Cuánto vale lo que el panel sabe de la medición (marcas, categorías, ids
#: de respuesta), con lo que se validan los identificadores de la URL antes
#: de consultar. Las cifras de un pin no cambian. Recargarlo no consulta
#: BigQuery mientras la caché del store siga vigente (`PANEL_CACHE_SEGUNDOS`).
SEGUNDOS_DEL_UNIVERSO = 300.0
#: El índice de marcas y categorías vence antes: una marca o categoría nueva
#: que ya se ve en la grilla no puede dar 404 al abrirla por más de esto.
SEGUNDOS_DEL_INDICE = 60.0
#: Si una recarga falla, cuánto se sigue con lo anterior antes de reintentar.
SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO = 30.0

#: Cuántas consultas de fichas corren a la vez en el proceso. Una ficha lanza
#: hasta 15 de una vez (`_consultas_de_la_ficha`) y la página de rubros, 3; el tope es del proceso y
#: no de la petición para que un pico de fichas en frío no abra cientos de
#: consultas simultáneas contra BigQuery (cuota de consultas interactivas a
#: la vez por proyecto). Sus tareas solo consultan: ninguna espera a otra
#: tarea de este mismo grupo, así que no se pueden bloquear entre ellas.
HILOS_DE_LA_FICHA = 32
_HILOS_DE_LA_FICHA = ThreadPoolExecutor(
    max_workers=HILOS_DE_LA_FICHA, thread_name_prefix="ficha")
#: Las marcas ocultas se leen de las tres dimensiones a la vez.
HILOS_DE_LAS_OCULTAS = 3

# ── El panel interno: detrás del back-office, bajo un prefijo ─────────────
#
# El mismo código sirve el sitio público y el panel interno de cada medición.
# El interno vive en `backoffice.segunlaia.mi-dominio.example/m/<medición>/`: el
# balanceador quita el prefijo antes de llegar acá, así que el servidor
# sigue contestando `/panel`, `/api/*` y `/static/*`; lo que cambia es lo
# que el NAVEGADOR tiene que pedir. `PREFIJO_BASE` se lo dice.
#
# `MODO_INTERNO=1` además: (a) carga la cabecera común del back-office
# (`/comun/cabecera.js` y `/comun/base.css`, del mismo origen y fuera del
# prefijo, a propósito); (b) apaga el acceso propio del panel —la puerta,
# la cookie de la portada, la portada y sus páginas— porque la sesión es la
# del back-office (Firebase, mismo origen); (c) solo entran cuentas del
# dominio, verificadas: ninguna cuenta de fuera, tenga el rol que tenga.
#
# Sin las dos variables el panel es exactamente el de siempre: hay un test
# que compara el HTML servido con el que salía antes de esto.

#: Un prefijo: segmentos `/algo` en minúsculas, sin barra final.
_PREFIJO_VALIDO = re.compile(r"^(/[a-z0-9][a-z0-9._-]*)+$")

#: Las rutas que el modo interno NO monta: el acceso propio del panel.
RUTAS_FUERA_DEL_MODO_INTERNO = frozenset({"/", "/auth/puerta"})

#: Lo que el modo interno pide FUERA del prefijo: la cabecera común y la
#: identidad del back-office. Nada más (hay un arnés que lo exige).
CABECERA_COMUN_JS = "/comun/cabecera.js"
CABECERA_COMUN_CSS = "/comun/base.css"


def validar_prefijo(prefijo: str | None) -> str:
    """El prefijo normalizado ("" = sin prefijo). Uno mal escrito no deja
    arrancar: un prefijo con barra final o con mayúsculas daría un panel que
    pide sus archivos a una dirección que el balanceador no enruta."""
    p = (prefijo or "").strip()
    if p and not _PREFIJO_VALIDO.match(p):
        raise ValueError(
            f"PREFIJO_BASE inválido: {p!r}. Va con barra inicial, sin barra "
            "final y en minúsculas, p. ej. /m/2026-11.")
    return p


def interno_del_entorno(env) -> dict:
    """`PREFIJO_BASE` y `MODO_INTERNO` del entorno, listos para
    `create_panel_app`. `MODO_INTERNO` acepta "1" (encendido) o ""/"0"; otro
    valor no deja arrancar."""
    modo = (env.get("MODO_INTERNO") or "").strip()
    if modo not in ("", "0", "1"):
        raise ValueError(f"MODO_INTERNO inválido: {modo!r}. Va 1 o nada.")
    return {"prefijo_base": validar_prefijo(env.get("PREFIJO_BASE")),
            "modo_interno": modo == "1"}


class _Recargable:
    """Un valor que se recarga al vencer, **sin frenar a los lectores**.

    * La consulta corre FUERA del candado; el candado solo se toma para leer
      y para reemplazar el valor.
    * Una sola recarga a la vez (single-flight): mientras un hilo recarga,
      los demás leen el valor anterior al instante.
    * Si la recarga falla y hay un valor anterior, se sigue con él (WARNING
      en el log) y se reintenta en `SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO`. Sin
      valor anterior —la primera carga—, el error se propaga y los que
      esperaban la primera carga lo reciben.
    """

    def __init__(self, cargar, *, nombre: str, segundos: float, reloj) -> None:
        self._cargar = cargar
        self._nombre = nombre
        self._segundos = segundos
        self._reloj = reloj
        self._candado = threading.Condition()
        self._valor = None
        self._vence = float("-inf")
        self._cargando = False

    def vencer(self) -> None:
        """La próxima lectura recarga (lo anterior sigue sirviendo mientras)."""
        with self._candado:
            self._vence = float("-inf")

    def valor(self):
        with self._candado:
            while True:
                if self._valor is not None and self._reloj() < self._vence:
                    return self._valor
                if not self._cargando:
                    self._cargando = True
                    break
                if self._valor is not None:
                    return self._valor          # otro hilo recarga: lo anterior
                self._candado.wait(SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO)
        try:
            nuevo = self._cargar()
        except Exception as exc:
            with self._candado:
                if self._valor is None:
                    raise
                log.warning("%s: la recarga falló (%s: %s); se sigue con el "
                            "conjunto anterior y se reintenta en %.0f s",
                            self._nombre, type(exc).__name__, exc,
                            SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO)
                self._vence = self._reloj() + SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO
                return self._valor
        else:
            with self._candado:
                self._valor = nuevo
                self._vence = self._reloj() + self._segundos
                return nuevo
        finally:
            # Pase lo que pase —también una BaseException—, la recarga
            # termina: si la bandera quedara arriba nadie recargaría nunca.
            with self._candado:
                self._cargando = False
                self._candado.notify_all()


def _publicacion_de(store) -> tuple:
    """Qué se publica hoy, para saber si algo cargado con otra lista quedó
    viejo: la versión de la lista editable y la lista misma."""
    return (getattr(store, "publicacion_version", 0),
            getattr(store, "categorias_listadas", None))


class UniversoDelPanel:
    """Las marcas y las categorías que el panel sirve, sacadas de
    `store.ranking()` (la consulta de la grilla, que la caché ya guarda), y
    los ids de respuesta de la corrida (`store.ids_de_respuestas()`).

    **Para qué.** Cada ruta que recibe una marca, una categoría o un id de
    respuesta en la URL consultaba BigQuery con él, y la caché del store
    guarda por argumento: con identificadores inventados cada petición era
    una consulta nueva (`citas_de_marca`, ~41 MB; `respuesta_por_id`, ~10 MB).
    Con esto, un identificador que no está en la medición es un 404 sin
    consulta.

    Es el mismo universo que el de `store.marca()`: las dos leen la vista con
    el predicado del pin y sin las categorías ocultas. Se recarga sin frenar
    a los lectores y, si falla, sigue con lo anterior (`_Recargable`).
    """

    def __init__(self, store: PanelStore, *,
                 segundos: float = SEGUNDOS_DEL_UNIVERSO,
                 reloj=time.monotonic) -> None:
        self._store = store

        def marcas_y_categorias():
            # La publicación con que se cargó: si cambia (se publicó o
            # despublicó un rubro), el universo se recarga en la siguiente
            # lectura, sin esperar su plazo (`_al_dia`).
            publicacion = _publicacion_de(store)
            filas = store.ranking()
            return (frozenset(f["brand_id"] for f in filas),
                    frozenset(f["category_id"] for f in filas),
                    publicacion)

        self._indice = _Recargable(marcas_y_categorias, nombre="universo del panel",
                                   segundos=min(segundos, SEGUNDOS_DEL_INDICE),
                                   reloj=reloj)
        # NO va por la caché del store (`METODOS_EN_CACHE`): `_con_cache`
        # haría una copia de los ~44.000 ids en cada lectura.
        lector = getattr(store, "ids_de_respuestas", None)
        self._respuestas = (None if lector is None else _Recargable(
            lambda: frozenset(lector()), nombre="ids de respuesta",
            segundos=segundos, reloj=reloj))

    def _al_dia(self):
        valor = self._indice.valor()
        if valor[2] != _publicacion_de(self._store):
            self._indice.vencer()
            valor = self._indice.valor()
        return valor

    def tiene_marca(self, brand_id: str) -> bool:
        return brand_id in self._al_dia()[0]

    def tiene_categoria(self, category_id: str) -> bool:
        return category_id in self._al_dia()[1]

    def tiene_respuesta(self, response_id: str) -> bool:
        """¿Existe la respuesta en la corrida? Un store que no sabe dar el
        conjunto (los de los tests) no filtra."""
        if self._respuestas is None:
            return True
        return response_id in self._respuestas.valor()


#: Las cabeceras de seguridad de toda respuesta del panel, salvo las del
#: proxy de login (`es_del_proxy_de_login`).
#:
#: **La CSP es mínima a propósito: no lleva `script-src`.** El panel tiene
#: scripts en línea (el tema, la configuración del login) y carga Firebase
#: desde gstatic y GA4 desde googletagmanager; una lista de orígenes de
#: scripts habría que mantenerla al día con cada uno, y un olvido es un
#: panel en blanco. Lo que sí cierra no rompe nada de eso: ningún plugin
#: (`object-src`), ningún `<base>` que mueva las rutas relativas
#: (`base-uri`), nadie que encuadre el panel (`frame-ancestors`, y
#: `X-Frame-Options` para los navegadores que no leen CSP) y ningún
#: formulario que envíe a otro sitio (`form-action`).
CABECERAS_DE_SEGURIDAD = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        "form-action 'self'"),
}


def es_del_proxy_de_login(ruta: str) -> bool:
    """¿La ruta es del proxy del handler de Firebase (`/__/auth/*`)? Esas
    respuestas llevan las cabeceras del handler y no las del panel."""
    return ruta.startswith(PREFIJO_LOGIN) or ruta == PREFIJO_LOGIN.rstrip("/")


#: Tipos que la tabla interna de `mimetypes` no trae y que el panel y el landing
#: sirven. Sin `/etc/mime.types` (la imagen `python:3.12-slim` no lo tiene)
#: `FileResponse` los daría como `application/octet-stream`.
TIPOS_DE_CONTENIDO = {".webp": "image/webp", ".woff2": "font/woff2"}


def _registrar_tipos_de_contenido() -> None:
    for extension, tipo in TIPOS_DE_CONTENIDO.items():
        mimetypes.add_type(tipo, extension)


class LecturasDelPanel:
    """Lo que devuelve `lecturas_del_panel`: la lógica de las rutas de
    lectura, sin FastAPI. Cada atributo es una función de la fábrica."""

    def __init__(self, **funciones) -> None:
        self.__dict__.update(funciones)


def lecturas_del_panel(
    store: PanelStore,
    *,
    store_confiabilidad: PanelStore | None = None,
    store_recomendacion: PanelStore | None = None,
    jerarquia: jerarquia_mod.Jerarquia | None = None,
    logos: CatalogoLogos | None = None,
    oficiales: origenes_mod.OficialesEnCache | None = None,
    tarjetas: tarjetas_mod.TarjetasDeLugar | None = None,
    fotos: fotos_mod.FotosDeLugares | None = None,
) -> LecturasDelPanel:
    """La lógica de las rutas de lectura del panel (ranking de un rubro,
    ficha, fuentes y respuestas), fuera de los handlers.

    `create_panel_app` sirve con esto sus rutas, y cualquier otro consumidor
    (el conector MCP) obtiene las mismas cifras llamando a las mismas
    funciones: la paridad con el panel sale por construcción. Las funciones
    validan lo que reciben y levantan `ApiError` como las rutas (404 para lo
    que no está o no se publica).

    `tarjetas` solo lo usan las respuestas; sin él, esas funciones no se
    pueden llamar. Los hilos (`_HILOS_DE_LA_FICHA`, `HILOS_DE_LAS_OCULTAS`)
    se leen del módulo en cada llamada, como antes.
    """
    jer = jerarquia or jerarquia_mod.Jerarquia()
    cat_logos = logos or CatalogoLogos()

    # ── Lo que viene en la URL se valida ANTES de consultar ───────────────
    universo = UniversoDelPanel(store)

    # ── Solo se publica lo listado (`store.CATEGORIAS_LISTADAS`) ─────────
    # Las filas de lo demás no llegan (el store las recorta); acá se cierra lo
    # que la config de marcas sabría servir sin filas: las marcas y los
    # grupos sin ninguna categoría publicada. `None`: se publica todo.
    # Como `_orden_de_lista`, se lee en cada uso: la lista cambia sin
    # desplegar. La jerarquía recortada se arma una vez por lista.
    def _publicadas() -> frozenset | None:
        crudas = getattr(store, "categorias_publicadas", None)
        return None if crudas is None else frozenset(crudas)

    @functools.lru_cache(maxsize=4)
    def _jer_recortada(publicadas: frozenset) -> jerarquia_mod.Jerarquia:
        return dataclasses.replace(jer, preguntables={
            b: tuple(c for c in cs if c in publicadas)
            for b, cs in jer.preguntables.items()})

    def _jer_publicada() -> jerarquia_mod.Jerarquia:
        """La jerarquía con solo las categorías publicadas (chips, «en varias»)."""
        publicadas = _publicadas()
        return jer if publicadas is None else _jer_recortada(publicadas)

    # Con lista tampoco se publican los grupos: ni la ficha
    # de una madre ni el bloque `grupo`, la madre o las hijas en la ficha de
    # una marca, que se muestra sola. Sin lista, como siempre.
    def _grupos() -> bool:
        return _publicadas() is None

    def _no_publicada(brand_id: str) -> bool:
        """¿La marca no se publica? Con lista, se publica la que tiene una
        fila publicada; sin fila, la que no es grupo y tiene una categoría
        publicada en la config. Sin lista, todas."""
        if _publicadas() is None or universo.tiene_marca(brand_id):
            return False
        if jer.es_grupo(brand_id):
            return True
        return not _jer_publicada().preguntables.get(brand_id)

    def _respuesta_publicada(r: dict) -> bool:
        """Una respuesta de rubro se publica si su categoría se publica; una
        de marca, si la marca se publica."""
        publicadas = _publicadas()
        if publicadas is None:
            return True
        if r.get("level") == "brand":
            return not _no_publicada(r.get("brand_id"))
        return r.get("category_id") in publicadas

    def _marcas_ocultas() -> frozenset:
        """Los pares `(categoría, marca)` que ninguna respuesta nombró en NINGUNA
        de las tres dimensiones: no se muestran. Si falta una dimensión (sin
        store o sin filas) no se oculta nada: «sin menciones en las tres» no
        se puede afirmar."""
        stores = (store, store_confiabilidad, store_recomendacion)
        # Las que oculta el código; un almacén puede declarar las suyas (el de
        # un paquete de datos, ninguna: ya vienen fuera y descontadas).
        decididas = frozenset(getattr(store, "ocultas_por_decision",
                                      SM.OCULTAS_POR_DECISION))
        if any(st is None for st in stores):
            return decididas
        # Las tres a la vez, en hilos PROPIOS y no en `_HILOS_DE_LA_FICHA`:
        # esto también se carga desde una tarea de ese grupo (`_ranking_de`
        # → `_visibles`), y una tarea que espera a otras del mismo grupo
        # puede quedarse sin hilo que la atienda.
        with ThreadPoolExecutor(max_workers=HILOS_DE_LAS_OCULTAS,
                                thread_name_prefix="ocultas") as ex:
            lecturas = [ex.submit(st.ranking) for st in stores]
        conjuntos = []
        for lectura in lecturas:
            try:
                filas = lectura.result()
            except SeleccionVacia:
                return decididas
            conjuntos.append(frozenset(
                (f["category_id"], f["brand_id"]) for f in filas
                if f.get("sin_menciones")))
        return frozenset.intersection(*conjuntos) | decididas

    _ocultas = _Recargable(_marcas_ocultas, nombre="marcas sin menciones",
                           segundos=min(SEGUNDOS_DEL_UNIVERSO, SEGUNDOS_DEL_INDICE),
                           reloj=time.monotonic)

    def _visibles(filas: list[dict]) -> list[dict]:
        """Las filas sin las marcas ocultas (ver `_marcas_ocultas`)."""
        ocultas = _ocultas.valor()
        if not ocultas:
            return filas
        return [f for f in filas
                if (f.get("category_id"), f.get("brand_id")) not in ocultas]
    _PLATAFORMAS = frozenset(p["id"] for p in vocabulario.plataformas_en_orden())

    def _exigir_marca(brand_id: str, categoria: str | None = None, *,
                      permitir_oculta: bool = False) -> None:
        """404 sin consulta si la marca no está en la medición ni en la
        configuración de marcas (`jer`, que se lee al arrancar). Las dos son
        listas cerradas: un identificador inventado no pasa por ninguna, y
        una madre pura (solo grupo, sin fila propia) pasa por la segunda.

        Una marca que no se muestra (ver `_marcas_ocultas`) tampoco entrega
        datos: 404, para todos. Con `categoria`, vale para ese rubro; sin ella,
        cuando está oculta en todos los suyos. La ficha (`permitir_oculta`)
        responde con el desvío a la lista del rubro en vez de un 404."""
        if not (universo.tiene_marca(brand_id)
                or jer.nombre(brand_id) is not None
                or jer.es_grupo(brand_id)) or _no_publicada(brand_id):
            raise ApiError("not_found", f"No hay marca {brand_id!r}")
        if permitir_oculta:
            return
        ocultas = _ocultas.valor()
        if not any(b == brand_id for _c, b in ocultas):
            return
        if categoria is not None:
            oculta = (categoria, brand_id) in ocultas
        else:
            propias = [c["category_id"]
                       for c in store.categorias_de_marca(brand_id)]
            oculta = bool(propias) and all(
                (c, brand_id) in ocultas for c in propias)
        if oculta:
            raise ApiError("not_found", f"No hay marca {brand_id!r}")

    def _exigir_categoria(categoria: str | None) -> None:
        """404 sin consulta si se pidió una categoría que no está."""
        if categoria is not None and not universo.tiene_categoria(categoria):
            raise ApiError("not_found", f"No hay categoría {categoria!r}")

    def _exigir_plataforma(plataforma: str) -> None:
        if plataforma not in _PLATAFORMAS:
            raise ApiError("not_found", "No existe esa plataforma")

    def _marcar_varias(m: dict, vistas_en_varias: set) -> None:
        """`en_varias_categorias` solo viaja cuando es cierto (aditivo): el
        front pide la ficha con su categoría únicamente entonces. Cuenta lo
        que dicen las filas o la config de marcas."""
        if (m["brand_id"] in vistas_en_varias
                or len(_jer_publicada().preguntables.get(m["brand_id"], ())) > 1):
            m["en_varias_categorias"] = True

    def _en_varias_por_filas() -> set[str]:
        """Las marcas con filas visibles en más de un rubro (las de la
        grilla)."""
        return {b for b, n in Counter(
            f["brand_id"] for f in _visibles(store.ranking())).items() if n > 1}

    def categoria(category_id: str) -> dict:
        _exigir_categoria(category_id)
        filas = _visibles(store.ranking(category_id))
        if not filas:
            raise ApiError("not_found", f"No hay categoría {category_id!r}")
        bandas = vistas.bandas_de_empate(filas)
        # Un almacén sin configuración de marcas detrás (el de un paquete de
        # datos) marca también por las filas visibles, como la grilla.
        en_varias = (_en_varias_por_filas()
                     if getattr(store, "en_varias_por_filas", False) else set())
        for b in bandas:
            for m in b["marcas"]:
                m["logo"] = cat_logos.para(m["brand_id"], m["nombre"])
                _marcar_varias(m, en_varias)
        return {
            "rotulo": vistas.rotulo(filas),
            "category_id": category_id,
            "categoria": vistas.categoria_nombrada(category_id),
            "marcas": len(filas),
            # La bajada la escribe el servidor: lleva dos cifras del dato.
            "cabecera": vistas.cabecera_de_categoria(filas),
            "bandas": bandas,
        }

    def _filas_de_confiabilidad(category_id: str | None = None) -> list[dict]:
        """Las filas de Confiabilidad del pin, marcadas con su dimensión.
        Sin store de Confiabilidad, o con la dimensión todavía sin filas,
        es una lista vacía: la pantalla lo dice en neutro, no se rompe."""
        if store_confiabilidad is None:
            return []
        try:
            filas = store_confiabilidad.ranking(category_id)
        except SeleccionVacia:
            return []
        return [{**f, "dimension": vistas.DIMENSION_CONFIABILIDAD}
                for f in filas]

    def _filas_para_grupo() -> list[dict]:
        """Todas las filas de Visibilidad con las que se promedia un grupo."""
        return store.ranking()

    def _bloque_de_grupo(brand_id: str, filas: list[dict]) -> dict:
        """El puntaje del grupo, calculado al vuelo sobre las filas que el
        store ya fijó. Visibilidad siempre; Confiabilidad si hay store de
        Confiabilidad (aunque aún no tenga filas)."""
        dim = getattr(store, "dimension", "visibilidad")
        dims = [dim]
        if store_confiabilidad is not None:
            dims.append(vistas.DIMENSION_CONFIABILIDAD)
            filas = [*({**f, "dimension": dim} for f in filas),
                     *_filas_de_confiabilidad()]
        try:
            res = jerarquia_mod.puntaje_de_grupo(
                jer, brand_id, filas, tuple(dims), dim)
        except ErrorGrupos as e:
            # Un puntaje de grupo de filas repetidas sería un número que
            # nadie declaró: falla fuerte, como la selección vacía.
            raise ApiError(
                "internal", f"No se pudo calcular el grupo: {e}") from e
        return vistas.grupo(
            res, lambda b: jer.nombre(b) or b, cat_logos.para)

    def _promedio_de(otro: PanelStore | None, cid: str) -> dict | None:
        """El promedio de la categoría de otra dimensión, o `None` si esa
        dimensión no está servida o todavía no tiene filas."""
        if otro is None:
            return None
        try:
            return vistas.promedio_de_dimension(otro.promedio_de_categoria(cid))
        except SeleccionVacia:
            return None

    def _ranking_de(otro: PanelStore, cid: str) -> list[dict]:
        try:
            return _visibles(otro.ranking(cid))
        except SeleccionVacia:
            return []

    def _consultas_de_la_ficha(brand_id: str, cid: str) -> dict[str, Future]:
        """Las consultas de la ficha que dependen solo de (marca, categoría),
        lanzadas todas a la vez en `_HILOS_DE_LA_FICHA`. Cada una pasa por el
        store de siempre (con su caché, su tope de bytes y su límite de
        tiempo); solo cambia que no esperan a la anterior.

        Las de Recomendación se lanzan aunque la marca no tenga fila en esa
        dimensión (no se sabe hasta que vuelve la primera): son de la caché
        y no se usan.
        """
        def ya(fn, *a) -> Future:
            return _HILOS_DE_LA_FICHA.submit(fn, *a)

        c = {
            "apertura": ya(store.apertura_por_reactivo, brand_id, cid),
            "superficies": ya(store.superficies, brand_id, cid),
            "ranking": ya(store.ranking, cid),
            "categorias_de_marca": ya(store.categorias_de_marca, brand_id),
            "promedio": ya(store.promedio_de_categoria, cid),
            "conf_promedio": ya(_promedio_de, store_confiabilidad, cid),
            "rec_promedio": ya(_promedio_de, store_recomendacion, cid),
        }
        if store_confiabilidad is not None:
            c["conf_marca"] = ya(store_confiabilidad.marca, brand_id, cid)
            c["conf_superficies"] = ya(
                store_confiabilidad.superficies, brand_id, cid)
            c["conf_ranking"] = ya(_ranking_de, store_confiabilidad, cid)
            c["conf_conteo"] = ya(
                store_confiabilidad.conteo_de_confiabilidad, brand_id, cid)
        if store_recomendacion is not None:
            c["rec_marca"] = ya(store_recomendacion.marca, brand_id, cid)
            c["rec_superficies"] = ya(
                store_recomendacion.superficies, brand_id, cid)
            c["rec_ranking"] = ya(_ranking_de, store_recomendacion, cid)
            c["rec_conteo"] = ya(
                store_recomendacion.conteo_de_recomendacion, brand_id, cid)
        return c

    def _recomendacion_de(c: dict[str, Future]) -> dict | None:
        """El bloque de Recomendación con las consultas ya lanzadas
        (`_consultas_de_la_ficha`). `None` sin store, sin filas
        (`SeleccionVacia`) o sin fila para la marca."""
        if "rec_marca" not in c:
            return None
        try:
            fila = c["rec_marca"].result()
            if fila is None:
                return None
            bloque = vistas.recomendacion_de_marca(
                fila, c["rec_superficies"].result(), c["rec_ranking"].result())
            if bloque is not None:
                bloque["conteo"] = c["rec_conteo"].result()
            return bloque
        except SeleccionVacia:
            return None

    def _dimensiones_a_la_vista(recomendacion: dict | None = None) -> list[str]:
        """Las otras dimensiones que la ficha muestra: Confiabilidad siempre
        que se sirva, y Recomendación cuando la marca tiene bloque."""
        return ([vistas.DIMENSION_CONFIABILIDAD]
                if store_confiabilidad is not None else []) + (
            [store_mod.DIMENSION_RECOMENDACION] if recomendacion else [])

    def _jerarquia_de(brand_id: str) -> dict:
        """La madre directa y las hijas directas, con su nombre. Sin grupos
        publicados, la marca va sola."""
        if not _grupos():
            return {"madre": None, "hijas": []}
        madre = jer.madre_de(brand_id)
        ref = lambda b: {"brand_id": b, "nombre": jer.nombre(b) or b}  # noqa: E731
        return {"madre": ref(madre) if madre else None,
                "hijas": [ref(h) for h in jer.hijas_de(brand_id)]}

    def _a_la_lista_del_rubro(brand_id: str, category_id: str) -> dict:
        """La respuesta de una ficha que no se abre: a dónde lleva el enlace."""
        return {"brand_id": brand_id,
                "redirigir_a": {"categoria": category_id,
                                "nombre": vocabulario.nombre_de_categoria(
                                    category_id)}}

    def marca(brand_id: str, categoria: str | None = None) -> dict:
        """La ficha, con la araña por superficie y su serie de contraste.

        **`arana` es el delta de payload de esta tanda**, y es aditivo: el
        resto de la ficha no cambió. Existe porque la segunda serie no se
        puede armar en el cliente — `/api/categoria/{id}` NO trae
        `superficies` por marca, así que el front no tiene de dónde sacar
        el puntaje por plataforma de ninguna marca que no sea esta.

        La serie principal sigue saliendo de `superficies[]`, que ya
        viajaba: acá no se duplica.

        **Cuesta un ranking de la categoría.** Es exactamente la consulta
        que ya paga `/api/categoria/{id}`, filtrada por `category_id`, y es
        el precio de saber contra quién se compara. No
        hay ruta nueva: quien lo necesita es esta vista, y colgarlo de un
        endpoint propio sería un segundo round-trip y una ruta más que
        podría quedar fuera del auth-gate.

        **Una marca puede estar en varias categorías.** `categoria` elige
        cuál; sin ella, la de mayor puntaje (empate: primera por
        identificador). Todo lo demás de la ficha —superficies, apertura,
        araña, comparación— se pide con la categoría de ESA fila, así que
        nunca mezcla dos.

        **Una madre pura** (solo es grupo, sin categoría propia) no tiene
        fila: su ficha es la del grupo, sin posición, percentil ni araña.
        Una madre con categoría propia trae su ficha de siempre y, además,
        el bloque `grupo`.
        """
        _exigir_categoria(categoria)
        # Una marca que el sitio oculta y que no viene en el almacén (el de un
        # paquete de datos trae a dónde lleva su ficha): la lista de su rubro,
        # como abajo.
        destino = getattr(store, "redireccion_de", lambda _b: None)(brand_id)
        if destino is not None and categoria in (None, destino):
            return _a_la_lista_del_rubro(brand_id, destino)
        _exigir_marca(brand_id, permitir_oculta=True)
        ocultas = _ocultas.valor()
        if any(b == brand_id for _c, b in ocultas):
            # Una marca que ninguna respuesta nombró no tiene ficha: el enlace
            # directo lleva a la lista del rubro.
            if categoria is not None:
                if (categoria, brand_id) in ocultas:
                    return _a_la_lista_del_rubro(brand_id, categoria)
            else:
                propias = [c["category_id"]
                           for c in store.categorias_de_marca(brand_id)]
                visibles = [c for c in propias if (c, brand_id) not in ocultas]
                if propias and not visibles:
                    return _a_la_lista_del_rubro(brand_id, propias[0])
                if visibles:
                    categoria = visibles[0]
        f = store.marca(brand_id, categoria)
        if not f:
            if categoria is None and jer.es_grupo(brand_id):
                filas = store.ranking()
                return {
                    "rotulo": vistas.rotulo(filas, _dimensiones_a_la_vista()),
                    "brand_id": brand_id,
                    "nombre": jer.nombre(brand_id),
                    "logo": cat_logos.para(brand_id, jer.nombre(brand_id)),
                    "solo_grupo": True,
                    "grupo": _bloque_de_grupo(brand_id, _filas_para_grupo()),
                    "jerarquia": _jerarquia_de(brand_id),
                    "nombres_de_dimension": _NOMBRES_DE_DIMENSION(),
                }
            if categoria is not None and store.marca(brand_id) is not None:
                raise ApiError(
                    "not_found",
                    f"La marca {brand_id!r} no está en la categoría "
                    f"{categoria!r}")
            raise ApiError("not_found", f"No hay marca {brand_id!r}")
        cid = f["category_id"]
        # Todo lo que sigue depende solo de (marca, categoría) y se pide A LA
        # VEZ (`_consultas_de_la_ficha`): en serie eran 16 consultas de
        # ~0,5 s (8 s en frío). La ficha espera ahora la cadena más larga:
        # el ranking y, con él, las superficies de la marca comparada.
        c = _consultas_de_la_ficha(brand_id, cid)
        apertura = c["apertura"].result()
        sup = [vistas.superficie(s, apertura)
               for s in c["superficies"].result()]
        filas_cat = c["ranking"].result()
        comp = vistas.marca_de_comparacion(brand_id, filas_cat)
        # Que la marca de la ficha ENCABECE su categoría se mide acá, sobre
        # el mismo orden del que sale la comparación, y no se deduce del
        # puesto: con la cabeza empatada hay varias filas en el puesto 1 y
        # «¿es la líder?» deja de tener una respuesta única.
        encabeza = bool(filas_cat) and filas_cat[0].get("brand_id") == brand_id
        ficha = {
            "rotulo": vistas.rotulo([f]),
            **vistas.fila_de_ranking(f),
            "logo": cat_logos.para(f["brand_id"], f["nombre"]),
            "superficies": sup,
            # Sobre cuántas respuestas se calculó y cómo se descompone ese
            # número. Va DERIVADO y entero desde el servidor: la frase era
            # mitad dato y mitad texto fijo («2 reactivos»), y con el corpus
            # de un reactivo la multiplicación habría quedado rota en
            # pantalla. Ver `vistas.corpus`.
            "corpus": vistas.corpus(f, sup, apertura),
            # La franja de la categoría: todas sus marcas, de mayor a menor.
            "ranking": vistas.ranking_de_categoria(filas_cat, f),
            "arana": vistas.arana(
                f, sup, comp,
                store.superficies(comp["brand_id"], cid) if comp else [],
                encabeza,
            ),
        }
        # Aditivo y solo cuando aplica: la ficha de una marca de una sola
        # categoría que no es madre sale con las mismas claves de siempre.
        otras = vistas.categorias_de_marca(
            [x for x in c["categorias_de_marca"].result()
             if (x["category_id"], brand_id) not in ocultas], cid)
        if otras:
            ficha["categorias_de_la_marca"] = otras
        # Confiabilidad de ESTA marca en ESTA categoría, aparte de la araña
        # (que es solo de Visibilidad: no lleva negativos).
        if store_confiabilidad is not None:
            ficha["confiabilidad"] = vistas.confiabilidad_de_marca(
                c["conf_marca"].result(), c["conf_superficies"].result(),
                c["conf_ranking"].result())
            ficha["confiabilidad"]["conteo"] = c["conf_conteo"].result()
        # La recomendación, con la forma de la Confiabilidad. Sin
        # store (la fórmula aún no está fijada), sin filas o sin filas para
        # esta marca es `null`: la dimensión puede no estar publicada.
        ficha["recomendacion"] = _recomendacion_de(c)
        # El promedio simple de cada dimensión sobre las marcas de la
        # categoría, la propia incluida (contrato C22).
        ficha["promedio_categoria"] = {
            "visibilidad": vistas.promedio_de_dimension(
                c["promedio"].result()),
            "confiabilidad": c["conf_promedio"].result(),
            "recomendacion": c["rec_promedio"].result(),
        }
        ficha["rotulo"] = vistas.rotulo(
            [f], _dimensiones_a_la_vista(ficha["recomendacion"]))
        ficha["nombres_de_dimension"] = _NOMBRES_DE_DIMENSION()
        ficha["jerarquia"] = _jerarquia_de(brand_id)
        if _grupos() and jer.es_grupo(brand_id):
            ficha["grupo"] = _bloque_de_grupo(brand_id, _filas_para_grupo())
        return ficha

    def fuentes_de_la_marca(brand_id: str) -> dict:
        """De dónde vienen las citas de la marca (C17).

        Ruta aparte de la ficha a propósito: cuesta una consulta a la vista de
        fuentes (~71 MB) y una lectura de los sitios y cuentas oficiales (C16),
        y la ficha no tiene que esperarlas ni caerse si fallan. No lleva
        `?categoria=`: las citas de las preguntas sobre la marca no dependen de
        la categoría.
        """
        _exigir_marca(brand_id)
        return origenes_mod.origenes_o_error(brand_id, store, oficiales, jer)

    def _ficha_para_respuestas(brand_id: str, categoria: str | None) -> dict:
        _exigir_categoria(categoria)
        _exigir_marca(brand_id, categoria)
        f = store.marca(brand_id, categoria)
        if not f:
            raise ApiError("not_found", f"No hay marca {brand_id!r}")
        return f

    def _identidad_de_respuestas(brand_id: str, f: dict) -> dict:
        return {
            "rotulo": vistas.rotulo([f]),
            "brand_id": brand_id,
            "nombre": f["nombre"],
            "category_id": f["category_id"],
        }

    def respuestas_de_la_ia(brand_id: str, plataforma: str, pregunta: str,
                            perfil: str | None,
                            categoria: str | None,
                            user: dict) -> dict:
        """Las respuestas de una plataforma a una pregunta, tal cual (C29).

        El texto sale renderizado del servidor (`markdown.py`: escapa y marca
        la mención de la marca). El nivel de la pregunta decide el filtro:
        las de rubro se leen por la categoría de la ficha; las de marca, por
        la marca. Pregunta privada y llamante de fuera de la organización: 404, igual que
        una pregunta desconocida.
        """
        # Todo lo que no necesita consultar se valida primero.
        reactivo = respuestas_mod.reactivos().get(pregunta)
        if reactivo is None:
            raise ApiError("not_found", "No existe esa pregunta")
        if _es_privada(pregunta) and not es_de_la_organizacion(user):
            # 404 y no 403: no revela que la pregunta existe, y no se
            # confunde con el 403 del panel («la cuenta perdió el acceso»).
            raise ApiError("not_found", "No existe esa pregunta")
        _exigir_plataforma(plataforma)
        registro = respuestas_mod.perfil_valido(reactivo, perfil)
        if registro is None:
            raise ApiError("invalid_request",
                           "Esa pregunta no tiene ese perfil")
        f = _ficha_para_respuestas(brand_id, categoria)
        crudas = [
            r for r in store.respuestas_de_marca(
                brand_id, f["category_id"], plataforma, pregunta,
                reactivo.level, registro)
            # Las variantes sin búsqueda web no se exponen. La consulta ya
            # las deja fuera; esto es la segunda llave, por si un store
            # nuevo se olvida.
            if r.get("web_search") is not False
        ]
        crudas.sort(key=lambda r: (r.get("run_index") or 0))
        if crudas:
            texto = crudas[0].get("prompt_text") or ""
        else:
            # Plataforma sin respuestas (la que no mide las de marca): el texto de
            # la pregunta sale igual, del catálogo.
            texto = next(
                (c.get("prompt_text") or ""
                 for c in store.catalogo_de_respuestas(brand_id, f["category_id"])
                 if c["reactivo_id"] == pregunta
                 and (c.get("registro") or "base") == registro), "")
        perfiles = respuestas_mod.perfiles_de(reactivo)
        total = len(crudas)
        # El color de la mención: en las preguntas con polaridad, la clase
        # con que la respuesta entró al ranking (una por respuesta y marca).
        valores = (store.clases_de_mencion(brand_id, plataforma, pregunta)
                   if clase_de_mencion.tiene_polaridad(pregunta) and crudas
                   else {})
        respuestas = []
        for i, r in enumerate(crudas, start=1):
            # Sin clase, la mención no se resalta (`clase_de_mencion.resalta`).
            clase = clase_de_mencion.clase(
                pregunta, valores.get(r.get("response_id")))
            if plataforma == vista_ai_mode.AM.PLATAFORMA:
                r = _como_la_ve_google(
                    r, fotos.mostrable if fotos is not None else None, clase)
            d = _respuesta(r, tarjetas.encabezados(
                plataforma, r.get("response_id"), r.get("answer_text")),
                tarjetas.corte(plataforma, r.get("answer_text")), clase)
            if r.get("html_ai_mode") is not None:
                d["html"] = r["html_ai_mode"]
            respuestas.append({
                "response_id": d["response_id"],
                "corrida": i,
                "total_corridas": total,
                "web_search": d["web_search"],
                "captured_at": d["captured_at"],
                "prompt_html": d["prompt"],
                "html": d["html"],
                "aparece": d["aparece"],
                "clase_mencion": (clase_de_mencion.descriptor(clase)
                                  if d["aparece"] and clase_de_mencion.resalta(clase)
                                  else None),
                "menciones": [
                    {k: m[k] for k in ("mencion", "pos_char", "orden", "veces")}
                    for m in d["menciones"]],
            })
        return {
            **_identidad_de_respuestas(brand_id, f),
            "categoria": vistas.categoria_nombrada(f["category_id"]),
            "plataforma": plataforma,
            "plataforma_nombre": vocabulario.nombre_de_plataforma(plataforma),
            "pregunta": {
                "id": pregunta,
                "numero": reactivo.numero,
                "nivel": respuestas_mod.NIVEL_DE_CONTRATO[reactivo.level],
                "nombre": reactivo.nombre,
                "texto": texto_plano(texto),
                "perfil": ({"id": registro,
                            "nombre": respuestas_mod.NOMBRES_DE_PERFIL[registro]}
                           if perfiles else None),
                "leyenda": clase_de_mencion.leyenda(pregunta),
            },
            "respuestas": respuestas,
        }

    return LecturasDelPanel(
        universo=universo,
        publicadas=_publicadas,
        jer_publicada=_jer_publicada,
        grupos=_grupos,
        no_publicada=_no_publicada,
        respuesta_publicada=_respuesta_publicada,
        ocultas=_ocultas,
        visibles=_visibles,
        plataformas=_PLATAFORMAS,
        exigir_marca=_exigir_marca,
        exigir_categoria=_exigir_categoria,
        exigir_plataforma=_exigir_plataforma,
        marcar_varias=_marcar_varias,
        categoria=categoria,
        filas_de_confiabilidad=_filas_de_confiabilidad,
        filas_para_grupo=_filas_para_grupo,
        bloque_de_grupo=_bloque_de_grupo,
        promedio_de=_promedio_de,
        ranking_de=_ranking_de,
        consultas_de_la_ficha=_consultas_de_la_ficha,
        recomendacion_de=_recomendacion_de,
        dimensiones_a_la_vista=_dimensiones_a_la_vista,
        jerarquia_de=_jerarquia_de,
        a_la_lista_del_rubro=_a_la_lista_del_rubro,
        marca=marca,
        fuentes_de_la_marca=fuentes_de_la_marca,
        ficha_para_respuestas=_ficha_para_respuestas,
        identidad_de_respuestas=_identidad_de_respuestas,
        respuestas_de_la_ia=respuestas_de_la_ia,
    )


class _ConNombresDeCategoria:
    """Middleware ASGI que fija `vocabulario.NOMBRES_DECLARADOS` durante la
    petición. Puro ASGI, sin `BaseHTTPMiddleware`: la ruta corre en el mismo
    contexto y ve el valor; al salir, se restaura."""

    def __init__(self, app, nombres: dict[str, str]) -> None:
        self.app = app
        self.nombres = nombres

    async def __call__(self, scope, receive, send) -> None:
        token = vocabulario.NOMBRES_DECLARADOS.set(self.nombres)
        try:
            await self.app(scope, receive, send)
        finally:
            vocabulario.NOMBRES_DECLARADOS.reset(token)


def create_panel_app(
    store: PanelStore,
    logos: CatalogoLogos | None = None,
    logos_dir: str | Path | None = None,
    token_verifier: TokenVerifier | None = None,
    cors_origins: list[str] | None = None,
    servir_front: bool = True,
    resolutor=None,
    jerarquia: jerarquia_mod.Jerarquia | None = None,
    store_confiabilidad: PanelStore | None = None,
    oficiales: origenes_mod.OficialesEnCache | None = None,
    store_recomendacion: PanelStore | None = None,
    decisiones_cualitativa: decisiones_mod.DecisionesEnCache | None = None,
    transporte_de_login=None,
    portada_publica: bool | None = None,
    hosts_portada_publica: Iterable[str] | None = None,
    fotos: fotos_mod.FotosDeLugares | None = None,
    solo_hosts_internos: bool = False,
    prefijo_base: str = "",
    modo_interno: bool = False,
    candidatos=None,
    con_respuestas: bool = True,
    nombres_de_categoria: dict[str, str] | None = None,
) -> FastAPI:
    """La aplicación del panel.

    `con_respuestas` dice si el panel puede mostrar respuestas completas
    (`docs/PAQUETE_DE_DATOS.md`, «La bandera `con_respuestas`»). En falso
    —el panel levantado desde un paquete de datos, que no las trae— no se
    registran las rutas de `RUTAS_DE_RESPUESTAS`, que responden el 404 de
    una ruta que no existe, y `/auth/config` lo reporta para que el front
    oculte sus entradas.

    `nombres_de_categoria` (`category_id` → nombre en pantalla) gana sobre
    el YAML del repositorio en cada petición de esta aplicación: con ellos,
    el panel de un paquete nombra sus rubros como el manifiesto. Un rubro
    sin nombre ahí se nombra como siempre.
    """
    _registrar_tipos_de_contenido()
    prefijo_base = validar_prefijo(prefijo_base)
    # Sin estas dos variables el panel no arranca (ver `auth.py`).
    dominio_permitido()
    # Una lista de dominios de login mal escrita se ve aquí, al construir.
    dominios_de_login()
    cat_logos = logos or CatalogoLogos()
    # Sin jerarquía no hay grupos: el panel sirve exactamente lo de antes.
    jer = jerarquia or jerarquia_mod.Jerarquia()
    # Los encabezados de las tarjetas de lugar (ver `tarjetas.py`).
    tarjetas = tarjetas_mod.TarjetasDeLugar(store, jer)
    dir_logos = Path(logos_dir).resolve() if logos_dir else None
    # Qué categorías lista el panel: las que el store declara (producción: la
    # lista editable, `publicados.py`, que cambia sin desplegar). Se lee en
    # CADA uso, nunca al construir la app. Un store que no declara ninguna
    # las lista todas.
    def _orden_de_lista() -> tuple[str, ...] | None:
        return getattr(store, "categorias_listadas", None)

    def _listada(category_id: str) -> bool:
        orden = _orden_de_lista()
        return orden is None or category_id in orden

    # ── ¿La portada es pública para ESTA petición? Por host ──────────────
    # `PORTADA_PUBLICA_HOSTS` (ver `panel/portada.py`): la portada se abre
    # solo en los hosts de la lista; el resto queda con el guardia y sin
    # indexar. `portada_publica` (booleano) es para los tests: abre o cierra
    # todos los hosts a la vez. Se lee al construir: una lista mal escrita
    # no deja arrancar.
    if portada_publica is not None:
        _hosts_publicos = None
    elif hosts_portada_publica is not None:
        _hosts_publicos = frozenset(
            h.strip().lower() for h in hosts_portada_publica if h.strip())
    else:
        _hosts_publicos = portada_mod.hosts_publicos()

    def _es_publica(request: Request) -> bool:
        if _hosts_publicos is None:
            return bool(portada_publica)
        return portada_mod.es_host_publico(
            request.headers.get("host"), _hosts_publicos)

    def _es_lectura_abierta(request: Request) -> bool:
        return es_lectura_abierta(request, _es_publica(request))

    app = FastAPI(
        title="segunlaia-panel", version="1.0.0", docs_url=None, redoc_url=None,
        openapi_url=None,
    )
    if nombres_de_categoria:
        app.add_middleware(_ConNombresDeCategoria,
                           nombres=dict(nombres_de_categoria))

    @app.middleware("http")
    async def _noindex(request: Request, call_next):
        """El panel y su API no se indexan; el landing sí, pero solo en un
        host con la portada pública: un host cerrado (la vista previa, el
        de producción antes del lanzamiento) no se indexa en nada.

        Y toda respuesta lleva las cabeceras de seguridad
        (`CABECERAS_DE_SEGURIDAD`), **menos `/__/auth/*`**: ese proxy
        reenvía las del handler de Firebase (`proxy_de_login.py`), que
        tiene que poder abrirse como iframe oculto desde este mismo origen
        para el login por popup. Ponerle `frame-ancestors 'none'` o
        `X-Frame-Options: DENY` rompería el login. Una cabecera que la
        ruta ya puso no se pisa.

        Con `solo_hosts_internos` (la aplicación que sirve todas las
        categorías, ver `por_host.py`), una petición del host público no se
        atiende: 421, sin llegar a ninguna ruta."""
        if solo_hosts_internos and _es_publica(request):
            return Response("Host equivocado.", status_code=421,
                            media_type="text/plain",
                            headers={"Cache-Control": "no-store"})
        resp = await call_next(request)
        ruta = request.url.path
        if ruta == "/panel" or ruta.startswith(
                ("/panel/", "/rubro/", "/api/", "/auth/", PREFIJO_LOGIN)):
            resp.headers["X-Robots-Tag"] = "noindex"
        elif not _es_publica(request):
            resp.headers["X-Robots-Tag"] = "noindex"
        # Una lectura abierta es la misma para todos (el anónimo no tiene
        # identidad y el Authorization se ignora): puede guardarse en una
        # caché compartida. Lo que ya trae su política (las fotos,
        # `no-store`) la conserva.
        if (resp.status_code == 200 and "cache-control" not in resp.headers
                and _es_lectura_abierta(request)):
            resp.headers["Cache-Control"] = CACHE_DE_LECTURA_ABIERTA
        elif ruta.startswith("/api/") and "cache-control" not in resp.headers:
            # Lo demás de la API depende de la sesión (y, en los hosts con
            # login, trae categorías que el sitio público no muestra): ninguna
            # caché compartida lo guarda.
            resp.headers["Cache-Control"] = "private"
        if not es_del_proxy_de_login(ruta):
            for nombre, valor in CABECERAS_DE_SEGURIDAD.items():
                if nombre not in resp.headers:
                    resp.headers[nombre] = valor
        return resp

    # La grilla manda TODAS las categorías con todas sus marcas en una sola
    # respuesta, porque las dos caras de cada tarjeta salen de la misma
    # consulta y no pueden discrepar. Es el payload más grande del panel y
    # es JSON repetitivo: comprimido queda en un orden de magnitud menos
    # —medido sobre la corrida de hoy, no escrito acá como cifra—.
    # `GZipMiddleware` viene con
    # Starlette, que ya es dependencia de FastAPI: acá no entra nada nuevo.
    #
    # El corte deja afuera lo chico, donde comprimir cuesta más de lo que
    # ahorra, y alcanza igual a `/api/categoria/{id}` y a las respuestas
    # crudas del drill-down, que también son texto.
    from starlette.middleware.gzip import GZipMiddleware

    app.add_middleware(GZipMiddleware, minimum_size=1024)

    if cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            # `POST` entra por `/api/feedback`, el botón de opinar (C13), y,
            # solo en el panel interno, por las dos de los rubros candidatos
            # (`candidatos.py`). Era `["GET"]` porque el panel no tenía
            # ni una ruta de escritura, y el método se abre acá en vez de
            # con un `["*"]` para que el día que alguien agregue un `DELETE`
            # tenga que venir a escribirlo —y a explicarlo— en esta línea.
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    # Un `token_verifier` inyectado es la ÚNICA forma de no usar el de
    # Firebase, y por eso es también la única señal fiable de que la auth no
    # es la real. El front lo necesita: sin esto se queda esperando para
    # siempre una credencial que en modo local nadie va a darle.
    _es_firebase = token_verifier is None
    # Quién entra depende de la aplicación (ver `por_host.py`):
    #
    # * **La interna** (`solo_hosts_internos`: v1, v2, la vista previa,
    #   `*.run.app`): toda cuenta del dominio con el correo verificado entra
    #   con el perfil `panel`, tenga fila o no; una de fuera, solo con el rol
    #   `panel` en `segunlaia_roles`. El dominio se compara completo
    #   (`es_del_dominio`): ni `xmi-dominio.example` ni un subdominio.
    # * **Cualquier otra** (la pública, y la que arman los tests sin la
    #   bandera): el rol `panel` se le exige a todos, también a @ejemplo.org
    #   (`rol_para_todos`). En el sitio público eso solo pesa en las rutas
    #   que no son lecturas abiertas, y no cambia con la regla de arriba.
    #
    # Un correo sin verificar no entra en ningún caso. El rol se consulta en
    # cada petición a través del
    # resolutor, que tiene una caché de `TTL_CACHE_SEGUNDOS` (30 s): un alta
    # o una revocación se ven en ese plazo, sin deploy. Entrar por dominio no
    # escribe nada en `segunlaia_roles`: quien tiene fila la conserva.
    #
    # **Sin resolutor no entra nadie.** Es lo que pasa en los
    # tests que no lo inyectan y en el modo local; en un despliegue,
    # `__main__.construir` lo construye siempre y, si no puede, el proceso
    # no arranca.
    #
    # **Esto es lo que distingue a este panel de `segunlaia-api`**, que
    # llama a `make_require_user` sin `admite_externo` y es dominio puro. Hay tests que lo
    # exigen.
    def tiene_rol_panel(correo: str) -> bool:
        return resolutor is not None and ROL_PANEL in resolutor.roles_de(correo)

    # Solo la aplicación interna deja entrar al dominio sin alta.
    rol_para_todos = not solo_hosts_internos
    verificador = token_verifier or make_firebase_token_verifier()
    # El modo interno es solo dominio (cuenta del dominio, verificada): sin
    # predicado de externos, `make_require_user` no deja entrar a nadie de
    # fuera, tenga fila o no.
    require_user = make_require_user(
        verificador, admite_externo=None if modo_interno else tiene_rol_panel,
        rol_para_todos=rol_para_todos)

    def lector(request: Request,
               authorization: str | None = Header(default=None)) -> dict:
        """La puerta de `/api/*`. En un host público y en una ruta de
        `RUTAS_ABIERTAS`, un anónimo (claims vacíos) **sin mirar el
        Authorization**: ni una credencial basura se verifica, ni una buena
        convierte la lectura pública en la de una cuenta. En todo lo demás,
        `require_user`, como siempre."""
        if _es_lectura_abierta(request):
            return {}
        return require_user(authorization=authorization)

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> Response:
        if exc.status_code >= 500:
            # La respuesta lleva un mensaje en llano; el detalle (la tabla,
            # el pin) va acá, que es donde lo busca quien lo arregla.
            log.error("%s %s → %s: %s", request.method, request.url.path,
                      exc.status_code, exc)
        return JSONResponse(status_code=exc.status_code, content=exc.envelope())

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Response:
        return await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def _validacion(_r: Request, exc: RequestValidationError) -> JSONResponse:
        err = ApiError("invalid_request", f"Parámetros inválidos: {exc.errors()[:3]}")
        return JSONResponse(status_code=err.status_code, content=err.envelope())

    @app.get("/health")
    def health() -> dict:
        # Público y fuera del contrato. OJO: /healthz está RESERVADA por
        # Google Frontend en *.run.app y nunca llega al contenedor.
        return {"status": "ok"}

    @app.get("/auth/config", include_in_schema=False)
    def auth_config(request: Request) -> dict:
        """Lo mínimo que el navegador necesita para PEDIR una credencial.

        Público por necesidad —sin login no hay token y sin token no se
        puede pedir la configuración del login— y **sin un dato de cliente**:
        la configuración web de Firebase es pública por diseño (viaja en el
        bundle de cualquier app web de Firebase), y la `apiKey` identifica al
        proyecto, no autoriza nada.

        `hosted_domain` es una PISTA para el selector de cuentas, no la
        barrera: se puede saltar desde el cliente. Quien decide es
        `make_require_user`, que contesta 403 a la credencial que no tiene
        acceso.

        **Lo que este payload NO dice es si hay cuentas de fuera con
        acceso.** Es público: cualquiera con la URL lo lee. Un campo acá
        —aunque fuera solo un `externos_habilitados: true`— contestaría «sí,
        hay gente de afuera con acceso a este panel» a quien ni siquiera
        tiene cuenta. El
        front no lo necesita: pregunta por una credencial concreta en
        `/auth/puerta`, y la respuesta vale solo para esa credencial. Hay un
        test que fija el conjunto exacto de claves de esta respuesta.

        `authDomain` es el host por el que se entró, si está en
        `FIREBASE_AUTH_DOMINIOS` (el de producción si no): ahí el proxy de
        `/__/auth/*` sirve el handler y el popup muestra ese dominio.
        """
        return {
            "firebase": web_config(host=request.headers.get("host")),
            "hosted_domain": dominio_permitido(),
            # El front necesita saber si tiene que montar el login o si está
            # en el modo local sin auth. No es un secreto ni un interruptor:
            # acá se REPORTA lo que ya decidió el servidor. En un despliegue
            # no puede ser true (ver `panel/__main__.verificador_y_host`).
            "auth_desactivada": not _es_firebase,
            # En un host público el panel se lee sin sesión: el front no
            # monta el login. Lo REPORTA el servidor, que es quien decide
            # (`lector`); un front que lo ignore igual recibe 200 sin token.
            "publico": _es_publica(request),
            # Si hay respuestas completas que mostrar. En falso (el panel de
            # un paquete de datos) sus rutas no existen y el front no ofrece
            # abrirlas. Lo decide quien construye la aplicación.
            "con_respuestas": con_respuestas,
            "nota_dominio": (
                "El acceso se valida en el servidor: una credencial sin "
                "acceso recibe 403. La restricción del selector de cuentas "
                "es solo una comodidad."
            ),
        }

    @app.get("/auth/puerta", include_in_schema=False)
    def auth_puerta(_user: dict = Depends(require_user)) -> dict:
        """¿Esta credencial abre el panel? 200 si sí, 403 si no.

        **Para qué existe.** El front tiene que poder DECIR «esa cuenta no
        entra» en el gate, y para eso necesita saberlo antes de pedir un
        dato. Mirar el dominio del correo en el navegador no alcanza —al
        panel también entran cuentas de fuera de @ejemplo.org dadas de alta— y
        no puede alcanzar: quién está dado de alta no viaja al navegador y
        no va a viajar. Entonces la pregunta se le hace al único que sabe.

        Sin esto, la persona entra bien en Google, el servidor le contesta
        403 en la primera petición de datos y queda mirando un error sin
        gate y sin forma de volver a intentar con otra cuenta — que es el
        mismo callejón que la comprobación del navegador vino a evitar.

        **Qué devuelve: nada.** No hay datos del panel acá, ni el correo que
        se verificó, ni nada que no fuera ya sabido por quien manda el
        token. Es la pareja de `/auth/config`: aquella dice cómo pedir una
        credencial, esta dice si la credencial sirve.

        **Qué NO es: un oráculo de membresía.** Solo contesta sobre la
        credencial presentada, o sea sobre una cuenta de la que quien
        pregunta ya tiene un ID token de Firebase. No se puede preguntar por
        el correo de otro, y el 403 es el mismo texto para todos.

        Va detrás de `require_user` como todo lo demás que no es `/health`
        ni `/auth/config`. Fuera del esquema público porque es plomería del
        login y no parte del contrato de datos — igual que `/auth/config`—,
        y por eso mismo hay tests que exigen que siga pidiendo credencial:
        una ruta que no sale en `openapi()` es justo la que puede quedarse
        fuera del auth-gate sin que nadie lo note.
        """
        return {"abre": True}

    api = APIRouter(prefix="/api", dependencies=[Depends(lector)])

    # ── La lógica de las rutas de lectura: `lecturas_del_panel` ─────────
    # Las rutas de abajo la usan con los nombres de siempre; el conector
    # MCP llama a las mismas funciones.
    lec = lecturas_del_panel(
        store, store_confiabilidad=store_confiabilidad,
        store_recomendacion=store_recomendacion, jerarquia=jer,
        logos=cat_logos, oficiales=oficiales, tarjetas=tarjetas, fotos=fotos)
    universo = lec.universo
    _respuesta_publicada = lec.respuesta_publicada
    _ocultas = lec.ocultas
    _visibles = lec.visibles
    _exigir_marca = lec.exigir_marca
    _exigir_categoria = lec.exigir_categoria
    _exigir_plataforma = lec.exigir_plataforma
    _marcar_varias = lec.marcar_varias
    _ranking_de = lec.ranking_de
    _ficha_para_respuestas = lec.ficha_para_respuestas
    _identidad_de_respuestas = lec.identidad_de_respuestas

    @api.get("/grilla")
    def grilla() -> dict:
        """La pantalla inicial: una tarjeta por categoría, en UNA consulta.

        **Por qué un endpoint y no 55 llamadas.** La grilla toca las 55
        categorías a la vez. Pedirlas una por una sería 55 round-trips y 55
        jobs de BigQuery para pintar la primera pantalla; acá es la misma
        consulta —y el mismo escaneo— que pagaba el ranking unificado que
        esta pantalla reemplaza, agrupada en el servidor.

        **Las dos caras viajan juntas.** El podio y el gráfico de barras del
        dorso salen de las mismas filas, así que dar vuelta una tarjeta no
        cuesta una segunda ida al servidor y, sobre todo, las dos caras no
        pueden discrepar: el podio nombra `brand_id` y la lista es la única
        que los describe.

        El reemplazo es literal: `/api/ranking` **ya no existe**. Era el
        endpoint de la pantalla que invitaba a comparar puntajes crudos
        entre categorías de tamaños distintos, y dejarlo servido sería dejar
        en pie justo lo que esta tanda vino a sacar.
        """
        filas = _visibles(store.ranking())
        # La lista muestra solo las categorías prioritarias; las demás siguen
        # existiendo (por enlace y por los chips de sus marcas).
        tarjetas = vistas.grilla(
            [f for f in filas if _listada(f["category_id"])])
        # Las marcas con más de una fila en la selección —de TODAS las
        # categorías, listadas o no—: desde su tarjeta hay que abrir SU ficha
        # en ESA categoría.
        en_varias = {b for b, n in Counter(
            f["brand_id"] for f in filas).items() if n > 1}
        for t in tarjetas:
            for m in t["lista"]:
                m["logo"] = cat_logos.para(m["brand_id"], m["nombre"])
                _marcar_varias(m, en_varias)
        return {
            "rotulo": vistas.rotulo(filas),
            "categorias": tarjetas,
        }

    if modo_interno:
        @api.get("/universo")
        def universo_de_la_medicion() -> dict:
            """Qué rubros y qué marcas tiene ESTA medición (el pin del
            proceso), para que el back-office decida adónde llevar a quien
            cambia de medición: `{rubros: [ids], marcas: {brand_id: [rubro_ids]}}`.

            Las mismas filas que la grilla (`store.ranking()`, sin las marcas
            ocultas y solo con los rubros listados). Se compara por id exacto.

            Cada marca lleva TODOS los rubros en que se midió, ordenados por
            id: una marca puede estar en la otra medición en otro rubro."""
            filas = [f for f in _visibles(store.ranking())
                     if _listada(f["category_id"])]
            rubros = sorted({f["category_id"] for f in filas})
            por_marca: dict[str, set[str]] = {}
            for f in filas:
                por_marca.setdefault(f["brand_id"], set()).add(f["category_id"])
            marcas = {b: sorted(cs) for b, cs in sorted(por_marca.items())}
            return {"rubros": rubros, "marcas": marcas}

    @api.get("/categorias")
    def categorias() -> dict:
        """El selector de categorías, y la procedencia de las cifras.

        Las dos cosas viajan juntas porque el front YA pedía esto al
        arrancar: colgar el encabezado de procedencia de una llamada propia
        habría puesto un segundo round-trip bloqueante delante de la
        primera pantalla, y la fecha solo asomaba por `/api/validacion`,
        que corre las invariantes completas.

        `calculado_at` llega por categoría —la consulta ya está agrupada— y
        acá se reduce a UNA y se saca de las filas. La procedencia es de la
        corrida; publicarla por categoría sería una invitación a mostrar la
        de la categoría que toque.
        """
        cats = store.categorias()
        # El `pop` corre sobre TODAS antes de reducir —si no, una categoría
        # se quedaría con el campo— y los nulos se filtran antes del `max`:
        # con `key=str`, "None" le gana a cualquier fecha y una sola
        # categoría sin calcular habría borrado la fecha de las demás.
        fechas = [c.pop("calculado_at", None) for c in cats]
        cuando = max((f for f in fechas if f is not None), default=None, key=str)
        # Solo se listan las categorías prioritarias, en el orden de la
        # grilla; la procedencia de arriba es de toda la corrida.
        cats = [c for c in cats if _listada(c.get("category_id"))]
        # El número de marcas del rubro es el de las que se muestran.
        ocultas_por_rubro = Counter(c for c, _b in _ocultas.valor())
        for c in cats:
            n = ocultas_por_rubro.get(c.get("category_id"), 0)
            if n:
                c["marcas"] = c["marcas"] - n
                if "categoria_marcas" in c:
                    c["categoria_marcas"] = c["categoria_marcas"] - n
        orden = _orden_de_lista()
        if orden is not None:
            cats.sort(key=lambda c: tuple(orden).index(c["category_id"]))
        return {
            # El nombre legible viaja CON el identificador, no en vez de él:
            # el `category_id` es lo que la URL nombra y lo que hay que
            # escribir para pedir esta categoría. Quien lo pone es
            # `vistas.categoria_nombrada`, que a su vez le pregunta a
            # `vocabulario`: el panel no traduce nada en dos sitios.
            "categorias": [
                dict(c, nombre=vocabulario.nombre_de_categoria(
                    c.get("category_id")))
                for c in cats
            ],
            "corrida": vistas.corrida(getattr(store, "run_id", None), cuando),
            # las tres variables que fijan QUÉ se está midiendo
            # —`RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS`— van fijadas
            # en la configuración de despliegue versionada (`service.panel.
            # yaml`) **y** visibles en pantalla. Fijar impide que un
            # despliegue salga apuntando a una medición distinta de la que
            # alguien cree; mostrar permite DETECTAR que igual pasó —un
            # `--set-env-vars` a mano, un rollback a una revisión vieja, una
            # variable cambiada en la consola—. Una sola de las dos deja un
            # hueco.
            #
            # `run_id` ya va arriba, en `corrida`. Las otras tres salen acá.
            #
            # **Se leen del STORE, con `getattr`, y no de las constantes de
            # `store.py`.** Esa es toda la propiedad: el store es quien
            # tiene los valores con que de verdad se consultó. Reimportar la
            # constante acá mostraría siempre lo que el código cree y nunca
            # lo que el servicio hace — un rótulo verde justo en el único
            # caso en que hay algo que detectar. El `getattr` con default
            # `None` es para el store estático del modo demo, que no tiene
            # con qué declararlas: ahí se callan en vez de inventar.
            #
            # **`supresiones_version` usa `vistas.AUSENTE` y no `None`, y la
            # diferencia no es cosmética.** Para esa columna `None` es un
            # valor —la versión de las filas calculadas antes de que
            # existiera la revisión humana, que es la de HOY— y se dibuja
            # «sin revisar». Con `None` de default, el store del modo demo
            # —que no consultó nada— afirmaría «sin revisar» sobre una tabla
            # que no miró.
            "medicion": vistas.medicion(
                getattr(store, "matcher_version", None),
                getattr(store, "escenario_pesos", None),
                getattr(store, "supresiones_version", vistas.AUSENTE),
            ),
        }

    def _para_ordenar(categoria: str | None) -> dict:
        """`vistas.categorias_para_ordenar` sobre las filas visibles: lo que
        pinta la página de rubros."""
        def pasa(cid: str) -> bool:
            return (cid == categoria) if categoria is not None else _listada(cid)

        def de(otro: PanelStore | None) -> list[dict]:
            if otro is None:
                return []
            try:
                return [f for f in otro.ranking() if pasa(f["category_id"])]
            except SeleccionVacia:
                return []

        # Las tres dimensiones a la vez; mientras, este hilo carga las marcas
        # ocultas (`_visibles`), que también son tres consultas.
        propia = _HILOS_DE_LA_FICHA.submit(store.ranking)
        conf = _HILOS_DE_LA_FICHA.submit(de, store_confiabilidad)
        rec = _HILOS_DE_LA_FICHA.submit(de, store_recomendacion)
        _ocultas.valor()
        return vistas.categorias_para_ordenar(
            [f for f in _visibles(propia.result()) if pasa(f["category_id"])],
            conf.result(), rec.result())

    @api.get("/categorias/orden")
    def categorias_para_ordenar(categoria: str | None = None) -> dict:
        """Las categorías listadas con todas sus marcas y los tres puntajes
        de cada una, para la página de rubros ordenable (C27).

        Con `?categoria=X` trae solo ese rubro, con la misma forma que los de
        la lista; un rubro que no se publica (no listado) es 404."""
        _exigir_categoria(categoria)
        orden = _para_ordenar(categoria)
        # Solo en el panel interno: qué rubros se publican y cuáles son
        # candidatos (`store.publicacion_de`). El sitio público no lo recibe.
        if modo_interno:
            # Los candidatos los edita Administración (`candidatos.py`); sin
            # almacén, la constante.
            vigentes = candidatos.vigentes() if candidatos is not None else None
            publicados = candidatos.publicados() if candidatos is not None else None
            for c in orden["categorias"]:
                marca = store_mod.publicacion_de(c["category_id"], vigentes, publicados)
                if marca is not None:
                    c["publicacion"] = marca
        return {
            **orden,
            # El universo medido: el que el almacén declara (el de un
            # paquete de datos lo trae calculado) o el de la jerarquía.
            "universo": (getattr(store, "universo", None)
                         or vistas.universo_de_marcas(jer.preguntables)),
            "nombres_de_dimension": _NOMBRES_DE_DIMENSION(),
            # El panel de un paquete de datos: la portada describe lo que
            # trae y no promete rubros que vendrán.
            **({"paquete": True} if getattr(store, "es_paquete", False) else {}),
        }

    @api.get("/categoria/{category_id}")
    def categoria(category_id: str) -> dict:
        return lec.categoria(category_id)

    @api.get("/marca/{brand_id}")
    def marca(brand_id: str, categoria: str | None = None) -> dict:
        return lec.marca(brand_id, categoria)

    @api.get("/marca/{brand_id}/fuentes")
    def fuentes_de_la_marca(brand_id: str) -> dict:
        return lec.fuentes_de_la_marca(brand_id)

    def _cartera_de(brand_id: str, categoria: str | None,
                    marcas: str | None) -> tuple[str, list[dict], list[str], list[str]]:
        """La categoría de la ficha, sus filas, las marcas de la cartera y las
        pedidas que no entran. Mismo 404 que la ficha."""
        _exigir_categoria(categoria)
        _exigir_marca(brand_id, categoria)
        f = store.marca(brand_id, categoria)
        if not f:
            raise ApiError("not_found", f"No hay marca {brand_id!r}"
                           + (f" en la categoría {categoria!r}" if categoria else ""))
        cid = f["category_id"]
        filas = _visibles(store.ranking(cid))
        miembros, ignoradas = cartera_mod.elegir_miembros(
            brand_id, cartera_mod.marcas_pedidas(marcas),
            [x["brand_id"] for x in filas])
        return cid, filas, miembros, ignoradas

    @api.get("/marca/{brand_id}/cartera")
    def cartera(brand_id: str, categoria: str | None = None,
                marcas: str | None = None) -> dict:
        """La cartera de la ficha (C22 §8): la marca y las de `marcas` (lista
        separada por comas) de su misma categoría, con el puntaje de cada una
        y el promedio simple de solo esas marcas en cada dimensión.

        Solo índice: ni zona cualitativa ni nada privado de ninguna marca. Las
        pedidas que no son de la categoría, no existen o pasan del tope se
        ignoran y vuelven en `ignoradas`."""
        cid, filas, miembros, ignoradas = _cartera_de(brand_id, categoria, marcas)
        nombre = {x["brand_id"]: x["nombre"] for x in filas}
        clave = tuple(sorted(miembros))
        nombres = _NOMBRES_DE_DIMENSION()
        dimensiones = []
        for dim, st, con_signo in (("visibilidad", store, False),
                                   ("confiabilidad", store_confiabilidad, True),
                                   ("recomendacion", store_recomendacion, True)):
            if st is None:
                continue
            try:
                prom = vistas.promedio_de_dimension(st.promedio_de_marcas(cid, clave))
            except SeleccionVacia:
                prom = None
            dimensiones.append(cartera_mod.dimension_de_cartera(
                dim, nombres[dim], con_signo, _ranking_de(st, cid), miembros, prom))
        return {
            "brand_id": brand_id,
            "category_id": cid,
            "tope": cartera_mod.TOPE_DE_CARTERA,
            "marcas": [{"brand_id": b, "nombre": nombre.get(b, b),
                        "logo": cat_logos.para(b, nombre.get(b, b)),
                        "propia": b == brand_id} for b in miembros],
            "ignoradas": ignoradas,
            "dimensiones": dimensiones,
        }

    @api.get("/marca/{brand_id}/cartera/fuentes")
    def cartera_fuentes(brand_id: str, categoria: str | None = None,
                        marcas: str | None = None) -> dict:
        """El reparto de las citas por tipo de fuente de cada marca de la
        cartera y su promedio simple (C22 §8). Aparte de `/cartera` por lo
        mismo que las fuentes van aparte de la ficha: cuesta una consulta por
        marca, que se hacen a la vez."""
        _cid, filas, miembros, ignoradas = _cartera_de(brand_id, categoria, marcas)
        nombre = {x["brand_id"]: x["nombre"] for x in filas}

        def de(b: str) -> dict | None:
            try:
                return origenes_mod.origenes_o_error(b, store, oficiales, jer)
            except ApiError:
                return None

        with ThreadPoolExecutor(max_workers=min(4, len(miembros))) as ex:
            leidas = list(ex.map(de, miembros))
        return {"brand_id": brand_id, "ignoradas": ignoradas,
                **cartera_mod.fuentes_de_cartera(
                    [(b, nombre.get(b, b), o) for b, o in zip(miembros, leidas)])}

    @api.get("/marca/{brand_id}/cualitativa")
    def cualitativa(brand_id: str, categoria: str | None = None,
                    user: dict = Depends(lector)) -> dict | None:
        """La zona cualitativa de la marca (C22, C19): lo que las IA dicen de
        ella, consolidado entre superficies. `null` si no hay extracción.

        No depende de la categoría (las preguntas de marca no la llevan):
        `?categoria=` se acepta y no cambia nada. Episodios y quejas
        solo los recibe una cuenta de la organización; la ficha según las IA, todas.
        """
        _exigir_categoria(categoria)
        _exigir_marca(brand_id)
        # Un almacén que la trae calculada (el de un paquete de datos) la
        # sirve tal cual: las decisiones de moderación se aplicaron al
        # calcularla y no trae zona privada para nadie.
        precalculada = getattr(store, "cualitativa_precalculada", None)
        if precalculada is not None:
            return precalculada(brand_id)
        # Las preguntas de «conviene» se piden a la vez que la extracción
        # (solo se usan si hay extracción): eran tres consultas en serie.
        conviene = _HILOS_DE_LA_FICHA.submit(store.preguntas_de_conviene, brand_id)
        respuestas, items = store.extraccion_de_marca(brand_id)
        decisiones = None
        if respuestas and decisiones_cualitativa is not None:
            # Las del mismo pin que las filas (C23). Sin poder leerlas no se
            # sirve la zona: un ítem oculto no puede aparecer por una falla.
            try:
                decisiones = decisiones_cualitativa.de(
                    respuestas[0]["run_id"], respuestas[0]["extractor_version"],
                    brand_id)
            except decisiones_mod.LecturaDeDecisionesFallida:
                raise ApiError("internal", TEXTO_CUALITATIVA_NO_DISPONIBLE) from None
        return cualitativa_mod.ficha_para_pantalla(
            respuestas, items, jer.nombres_del_grupo(brand_id),
            es_de_la_organizacion(user), decisiones, jer.mirada_de_conviene(brand_id),
            conviene.result() if respuestas else None)

    # ── Las respuestas completas: solo con `con_respuestas` ──────────────
    # Sin ellas (el panel de un paquete de datos) estas rutas no se
    # registran: una dirección directa recibe el 404 de una ruta que no
    # existe, no una lista vacía que diga que la IA «no respondió».
    # `RUTAS_DE_RESPUESTAS` las nombra y un test exige que sean estas.
    if con_respuestas:
        @api.get("/marca/{brand_id}/superficie/{plataforma}")
        def celda(brand_id: str, plataforma: str,
                  categoria: str | None = None) -> dict:
            _exigir_plataforma(plataforma)
            _exigir_categoria(categoria)
            _exigir_marca(brand_id, categoria)
            f = store.marca(brand_id, categoria)
            if not f:
                raise ApiError("not_found", f"No hay marca {brand_id!r}")
            crudas = store.respuestas_de_celda(
                brand_id, plataforma, f["category_id"])
            if not crudas:
                raise ApiError(
                    "not_found", f"No hay respuestas de {brand_id!r} en {plataforma!r}"
                )
            return {
                "rotulo": vistas.rotulo([f]),
                "brand_id": brand_id,
                "nombre": f["nombre"],
                # La categoría viaja con el resto de la identidad de la marca,
                # igual que en `/api/marca/{brand_id}`. La miga de pan del
                # drill-down la necesita para tener camino de vuelta, y
                # `verCelda` recibe la marca como tercer argumento OPCIONAL:
                # colgar de ahí el único camino de salida de la pantalla más
                # profunda lo dejaría a merced de que quien llama se acuerde.
                "category_id": f["category_id"],
                "categoria": vistas.categoria_nombrada(f["category_id"]),
                "plataforma": plataforma,
                # El nombre de producto de la superficie, por el mismo camino
                # que el de la ficha de marca: `gemini` es el identificador de
                # la URL, «Gemini» es lo que se muestra.
                "plataforma_nombre": vocabulario.nombre_de_plataforma(plataforma),
                "respuestas": [
                    _respuesta(r, tarjetas.encabezados(
                        plataforma, r.get("response_id"), r.get("answer_text")),
                        tarjetas.corte(plataforma, r.get("answer_text")),
                        plataforma=plataforma)
                    for r in crudas],
            }

        @api.get("/marca/{brand_id}/respuestas/opciones")
        def respuestas_opciones(brand_id: str, categoria: str | None = None,
                                user: dict = Depends(lector)) -> dict:
            """El catálogo para los selectores de «Las respuestas de la IA» (C29).

            Las preguntas de las zonas privadas salen SOLO para una cuenta de
            la organización; para las demás no existen en la lista. Es regla del
            servidor: el front no decide nada.
            """
            f = _ficha_para_respuestas(brand_id, categoria)
            filas = store.catalogo_de_respuestas(brand_id, f["category_id"])
            return {
                **_identidad_de_respuestas(brand_id, f),
                "categoria": vistas.categoria_nombrada(f["category_id"]),
                "plataformas": vocabulario.plataformas_en_orden(),
                "preguntas": respuestas_mod.catalogo(
                    filas, ve_privadas=es_de_la_organizacion(user), es_privada=_es_privada),
            }

        @api.get("/marca/{brand_id}/respuestas")
        def respuestas_de_la_ia(brand_id: str, plataforma: str, pregunta: str,
                                perfil: str | None = None,
                                categoria: str | None = None,
                                user: dict = Depends(lector)) -> dict:
            return lec.respuestas_de_la_ia(brand_id, plataforma, pregunta,
                                           perfil, categoria, user)

        @api.get("/respuesta/{response_id}")
        def respuesta_completa(response_id: str, marca: str | None = None,
                               user: dict = Depends(lector)) -> dict:
            """La respuesta completa de una cita, para el modal (contrato C22).

            De nivel marca o de nivel categoría. Resalta las menciones de `marca`
            (en el nivel marca, la de la propia respuesta si no se pide otra).
            Lo que sale de las preguntas de las zonas privadas solo lo ve un
            usuario de la organización; para los demás es 403, sin decir qué había.
            """
            if not _ID_DE_RESPUESTA.match(response_id):
                raise ApiError("not_found", "No existe esa respuesta")
            # Un id que no está en la corrida es un 404 SIN consultar: antes cada
            # id inventado costaba una consulta (~10 MB facturados).
            if not universo.tiene_respuesta(response_id):
                raise ApiError("not_found", "No existe esa respuesta")
            if marca is not None:
                _exigir_marca(marca)
            r = store.respuesta_por_id(response_id, marca)
            if r is None or not _respuesta_publicada(r):
                raise ApiError("not_found", "No existe esa respuesta")
            if _es_privada(r.get("reactivo_id")) and not es_de_la_organizacion(user):
                raise ApiError("forbidden", "No tienes acceso a esta respuesta")
            return _respuesta_completa(r, marca, jer, tarjetas.encabezados(
                r.get("plataforma"), r.get("response_id"), r.get("answer_text")),
                tarjetas.corte(r.get("plataforma"), r.get("answer_text")))

        @api.get("/foto-lugar/{data_cid}")
        def foto_lugar(data_cid: str,
                       user: dict = Depends(lector)) -> JSONResponse:
            """La foto de una ficha de lugar de AI Mode (`fotos_lugares.py`).

            `{"foto": {"url", "autores", "maps_uri"}}` o `{"foto": null}` (sin
            lugar, sin foto, tope del mes alcanzado o Google no respondió): la
            ficha sale sin foto, nunca con un error. `url` es la de Google: la
            imagen no pasa por aquí. `no-store`: los términos no permiten
            guardar la URL ni el nombre de la foto, tampoco en una caché.
            """
            # Con el correo de quien pide, si hay sesión: esa cuenta tiene un
            # tope de fotos al día. Los topes del día y del mes son globales y
            # rigen siempre (`fotos_lugares.FotosDeLugares.foto`).
            foto = (fotos.foto(data_cid, usuario=str(user.get("email") or ""))
                    if fotos is not None else None)
            return JSONResponse({"foto": foto},
                                headers={"Cache-Control": "no-store"})

        @api.get("/validacion")
        def validacion(user: dict = Depends(lector)) -> dict:
            """Las invariantes de C11 verificadas **por escenario**, en vivo.

            No hay ninguna cifra esperada escrita acá: la tabla se actualiza en
            su lugar y la corrida sigue creciendo. Se lee lo que dice hoy.
            """
            # La invariante que sostiene el resaltado del drill-down, medida
            # sobre el dato de HOY. Va acá y no solo en un test porque
            # `menciones` se repuebla cuando el matcher cambia: el panel
            # desplegado tiene que poder decir si la propiedad sigue valiendo
            # sin que nadie corra la suite.
            invariante = store.validar_invariante_de_menciones()
            return {
                "escenario": store.validar_escenario(),
                "invariante_de_menciones": {
                    **invariante,
                    # El RÓTULO del chip, derivado en el servidor del mismo
                    # veredicto que viaja al lado. Acá y no en el front por lo
                    # mismo que el chip de resaltado omitido: dos sitios
                    # componiendo la misma frase es cómo el rótulo termina
                    # afirmando algo distinto de lo que se midió.
                    #
                    # **Es un aviso para el equipo, no para quien mira el
                    # panel**: nombra una columna interna. Solo lo recibe una
                    # cuenta de la organización; para las demás no hay chip.
                    "veredicto": (vistas.veredicto_del_offset(invariante)
                                  if es_de_la_organizacion(user) else None),
                },
            }

    # El botón de opinar del piloto (C13). Es la ÚNICA ruta de escritura del
    # panel y cuelga del mismo router protegido que los datos, así que entra
    # por la misma puerta y con la misma credencial.
    #
    # El endpoint vive en su propio módulo y no acá porque lo que hace no es
    # servir una vista: deriva el autor y la corrida del lado del servidor,
    # valida la marca contra el dato, escribe una imagen en un bucket y una
    # fila en BigQuery. `require_user` se le pasa para que el handler pueda
    # tener los claims en la mano — de ahí sale `autor_email`, que es el
    # campo que el cliente no puede declarar.
    #
    # El import va acá y no arriba por la misma razón que el de
    # `GZipMiddleware`: el bloque de imports de este archivo es territorio
    # de otro frente en esta tanda, y una línea de más ahí es un conflicto
    # de merge en el archivo más disputado del panel. Nada depende de que
    # este import sea de módulo — se resuelve una vez por app construida.
    from segunlaia.api.panel import feedback


    feedback.montar(api, store, require_user)

    # Candidatos a publicar y solicitud de publicación: solo en el panel
    # interno, y las escrituras solo para Administración (`candidatos.py`).
    if modo_interno:
        from segunlaia.api.panel import candidatos as candidatos_mod

        candidatos_mod.montar(
            api, candidatos=candidatos, resolutor=resolutor,
            require_user=require_user, es_del_dominio=es_de_la_organizacion,
            tiene_categoria=universo.tiene_categoria,
            publicados=(candidatos.publicados if candidatos is not None
                        else lambda: store_mod.CATEGORIAS_LISTADAS),
            semilla=lambda: store_mod.CATEGORIAS_CANDIDATAS)

    app.include_router(api)

    if servir_front:
        # El handler del popup de Google, servido desde este host
        # (`proxy_de_login.py`). Público: es parte de obtener la credencial.
        montar_proxy_de_login(app, proyecto_id=proyecto(),
                              transport=transporte_de_login)

        # ── La raíz lleva al panel ──────────────────────────────────────
        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        def raiz() -> RedirectResponse:
            return RedirectResponse(f"{prefijo_base}/panel", status_code=302,
                                    headers={"Cache-Control": "no-store"})

        @app.get("/panel", include_in_schema=False)
        def index(request: Request) -> HTMLResponse:
            # Sin caché larga: es lo que dice qué versión de `app.js` y de
            # `styles.css` pedir, y un despliegue nuevo debe verse al recargar.
            return HTMLResponse(
                identidad_mod.con_origen(
                    index_renderizado(prefijo_base, modo_interno), request),
                headers={"Cache-Control": "no-cache"})

        @app.get("/panel/", include_in_schema=False)
        def panel_con_barra() -> RedirectResponse:
            # El ruteo del front es por fragmento (`#/...`): no hay subrutas.
            # Con prefijo, la dirección es la que ve el navegador.
            return RedirectResponse(f"{prefijo_base}/panel", status_code=308)

        if not modo_interno:
            @app.api_route("/rubro/{category_id}", methods=["GET", "HEAD"],
                           include_in_schema=False)
            def rubro(category_id: str, request: Request) -> HTMLResponse:
                """El panel abierto en un rubro, con su vista previa al
                compartirse (`og_rubro.py`). Solo en el sitio público y solo
                para un rubro publicado: cualquier otro id responde lo mismo
                que una ruta desconocida, sin decir si el rubro existe."""
                orden = _orden_de_lista()
                if (not _es_publica(request) or orden is None
                        or category_id not in orden):
                    raise StarletteHTTPException(status_code=404)
                nombre_rubro = vocabulario.nombre_de_categoria(category_id)
                pagina = og_rubro_mod.con_etiquetas(
                    index_renderizado(prefijo_base, modo_interno),
                    titulo_og=og_rubro_mod.titulo(
                        nombre_rubro, nombre_mod.NOMBRE_DEL_PANEL),
                    descripcion_og=og_rubro_mod.descripcion(
                        og_rubro_mod.en_frase(category_id, nombre_rubro),
                        nombre_mod.NOMBRE_DEL_PANEL),
                    url_og=og_rubro_mod.url(
                        identidad_mod.origen_publico(request), category_id))
                return HTMLResponse(identidad_mod.con_origen(pagina, request),
                                    headers={"Cache-Control": "no-cache"})

        @app.get("/static/logos/{nombre}", include_in_schema=False)
        def logo(nombre: str, v: str | None = None) -> Response:
            """Sirve el logo por su basename.

            El directorio lo decide el servidor, así que la ruta en disco
            —hoy `assets/logos/`— puede cambiar sin tocar el front. Se
            comprueba que el resultado caiga DENTRO del directorio: el
            nombre viene de la URL y un `..` no puede sacar al lector de ahí.
            """
            # Primero el bucket del back-office (la verdad), por el propio
            # panel y con caché de navegador; si no hay objeto o Storage no
            # responde, el repositorio de siempre.
            del_bucket = cat_logos.del_bucket(nombre)
            if del_bucket is not None:
                datos, generacion = del_bucket
                inmutable = v == generacion
                return Response(
                    datos, media_type="image/png",
                    headers={"Cache-Control": (
                        "public, max-age=31536000, immutable" if inmutable
                        else "public, max-age=300")})
            if dir_logos is None:
                raise ApiError("not_found", "No hay logos configurados")
            try:
                ruta = (dir_logos / nombre).resolve()
                existe = dir_logos in ruta.parents and ruta.is_file()
            except (ValueError, OSError):    # un nombre con un nulo, por ejemplo
                existe = False
            if not existe:
                raise ApiError("not_found", "No existe ese logo")
            return FileResponse(ruta)

        @app.get("/static/{archivo}", include_in_schema=False)
        def estatico(archivo: str, v: str | None = None) -> FileResponse:
            ruta = (ESTATICOS / archivo).resolve()
            if not ruta.is_file() or ESTATICOS not in ruta.parents:
                raise ApiError("not_found", "No existe ese archivo")
            # Con la versión vigente en la dirección (`?v=`, la que pone
            # `index_renderizado`), el navegador lo guarda un año: si el
            # contenido cambia, cambia la dirección. Sin versión o con otra,
            # se revalida con el ETag en cada carga.
            vigente = v is not None and v == version_de_estatico(archivo)
            return FileResponse(ruta, headers={"Cache-Control": (
                "public, max-age=31536000, immutable" if vigente
                else "no-cache")})

    if modo_interno:
        # Sin acceso propio ni portada: esas rutas no existen (404), y la
        # raíz de la medición lleva al panel.
        app.router.routes[:] = [
            r for r in app.router.routes
            if getattr(r, "path", None) not in RUTAS_FUERA_DEL_MODO_INTERNO]

        @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        def raiz_interna() -> RedirectResponse:
            return RedirectResponse(f"{prefijo_base}/panel", status_code=302,
                                    headers={"Cache-Control": "no-store"})

    return app


def index_renderizado(prefijo_base: str = "", modo_interno: bool = False) -> str:
    """El `index.html` servido, con el nombre del panel puesto POR EL SERVIDOR.

    El nombre está en prueba (ver `panel/nombre.py`) y aparece en tres sitios
    de la plantilla: el `<title>`, el encabezado y el gate de login. Dejarlo
    escrito en el HTML sería dejarlo en tres sitios, y la próxima vez se
    cambian dos.

    Se rellena acá y no desde el JS a propósito: el `<title>` y el gate se
    pintan antes de que el front consiga nada del servidor, así que
    inyectarlo por JS mostraría el hueco —o el nombre viejo— durante un
    parpadeo, y el `<title>` necesitaría su propia línea de JS igual.

    Se lee del disco en cada petición, como hacía el `FileResponse` que había
    antes: el archivo pesa unos kilobytes y así editarlo en local sigue sin
    pedir un reinicio.
    """
    crudo = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    pagina = crudo.replace(
        nombre_mod.HUECO_EN_LA_PLANTILLA, nombre_mod.NOMBRE_DEL_PANEL)
    # Cada estático lleva en su dirección la huella de su contenido: un
    # despliegue con otro `app.js` pide otra dirección y nadie sirve el viejo.
    for archivo in ARCHIVOS_VERSIONADOS:
        pagina = pagina.replace(
            f'"/static/{archivo}"', f'"/static/{archivo}?v={version_de_estatico(archivo)}"')
    if modo_interno:
        pagina = _a_modo_interno(pagina)
    prefijo_base = validar_prefijo(prefijo_base)
    if prefijo_base:
        # Toda dirección de la raíz (`href="/…"`, `src="/…"`) pasa a ser del
        # prefijo. Lo de otro sitio (`https://…`, `//…`) no se toca.
        pagina = _DIRECCION_DE_RAIZ.sub(
            lambda m: f'{m.group(1)}="{prefijo_base}/', pagina)
    if prefijo_base or modo_interno:
        # Después del prefijo: la cabecera común es del back-office, en la
        # raíz del mismo origen. Va temprano en el <head>: `base.css` antes
        # de las hojas del panel, que mandan si chocan.
        pagina = _reemplazar_una_vez(
            pagina, _ANCLA_DE_CABEZA,
            _ANCLA_DE_CABEZA + _cabeza_interna(prefijo_base, modo_interno))
    return pagina


_DIRECCION_DE_RAIZ = re.compile(r'\b(href|src)="/(?!/)')
_ANCLA_DE_CABEZA = '<meta charset="utf-8">\n'
#: El pie del panel interno: sin política de privacidad ni preferencias de
#: cookies (no hay aviso de cookies ni analítica en lo interno).
PIE_INTERNO = ('<footer class="pie-legal pie-interno">\n'
               '  <p class="pie-beta">Herramienta interna.</p>\n'
               '</footer>')


def _reemplazar_una_vez(texto: str, viejo: str | re.Pattern, nuevo: str) -> str:
    """Reemplaza `viejo` exactamente una vez; si no está (o está más de una),
    falla a la vista en vez de servir una página a medio transformar."""
    patron = viejo if isinstance(viejo, re.Pattern) else re.compile(re.escape(viejo))
    hallados = len(patron.findall(texto))
    if hallados != 1:
        raise RuntimeError(
            f"index.html cambió: se esperaba una vez {patron.pattern!r} y hay "
            f"{hallados}. Ajustar el modo interno del panel.")
    return patron.sub(lambda _m: nuevo, texto, count=1)


def _a_modo_interno(pagina: str) -> str:
    """La página del panel interno: marcada (`data-modo="interno"`, que es lo
    que leen las hojas de estilo), sin el aviso de cookies y con el pie
    interno."""
    pagina = _reemplazar_una_vez(
        pagina, '<html lang="es-CL">', '<html lang="es-CL" data-modo="interno">')
    return _reemplazar_una_vez(
        pagina, re.compile(r'<footer class="pie-legal">.*?</footer>', re.S),
        PIE_INTERNO)


def _cabeza_interna(prefijo_base: str, modo_interno: bool) -> str:
    """Lo que el panel bajo prefijo o interno agrega al <head>: el prefijo y
    el modo para el front, y en el modo interno la cabecera común."""
    import json

    datos = []
    if prefijo_base:
        datos.append(f"window.PANEL_BASE = {json.dumps(prefijo_base)};")
    if modo_interno:
        datos.append("window.PANEL_INTERNO = true;")
    bloque = f"<script>{' '.join(datos)}</script>\n"
    if modo_interno:
        bloque += (f'<link rel="stylesheet" href="{CABECERA_COMUN_CSS}">\n'
                   f'<script src="{CABECERA_COMUN_JS}" defer></script>\n')
    return bloque


#: Los estáticos que `index.html` pide con la huella de su contenido.
ARCHIVOS_VERSIONADOS = ("app.js", "styles.css", "rubros.js", "rubros.css", "tutorial.js", "precarga.js",
                        "respuestas.js", "citas.js")

_VERSIONES: dict[str, tuple[tuple[int, int], str]] = {}


def version_de_estatico(archivo: str) -> str | None:
    """La huella (12 hex del sha256) del contenido de un estático, o `None` si
    no existe. Se recalcula solo si el archivo cambió (mtime y tamaño)."""
    ruta = ESTATICOS / archivo
    try:
        st = ruta.stat()
        marca = (st.st_mtime_ns, st.st_size)
        hay = _VERSIONES.get(archivo)
        if hay and hay[0] == marca:
            return hay[1]
        huella = hashlib.sha256(ruta.read_bytes()).hexdigest()[:12]
    except OSError:
        return None
    _VERSIONES[archivo] = (marca, huella)
    return huella


def _NOMBRES_DE_DIMENSION() -> dict[str, str]:  # noqa: N802
    """El nombre de cada dimensión que la ficha muestra, sacado del mapa del
    índice (`scoring/dimensiones.py`): ningún nombre se escribe aquí. Las
    claves son las de los bloques de la ficha."""
    return {
        "visibilidad": dimensiones_mod.por_clave("visibilidad").nombre,
        "confiabilidad": dimensiones_mod.por_clave("confiabilidad").nombre,
        "recomendacion": dimensiones_mod.por_clave(
            store_mod.DIMENSION_RECOMENDACION).nombre,
    }


_ID_DE_RESPUESTA = re.compile(r"^[0-9a-f]{64}$")

#: Cómo se llama cada perfil de pregunta en pantalla.
PERFILES = cualitativa_mod.NOMBRES_DE_PERFIL

#: Lo que recibe la pantalla si no se pudo saber qué ítems ocultó el
#: administrador: la zona no se sirve.
TEXTO_CUALITATIVA_NO_DISPONIBLE = (
    "No se pudo cargar lo que dicen las IA sobre esta marca. Intenta de nuevo "
    "en unos minutos.")


def es_de_la_organizacion(claims: dict) -> bool:
    """¿Es una cuenta de la organización (dominio verificado) y no una de fuera?

    `require_user` deja pasar a las dos; la diferencia es el dominio del
    correo. La zona privada de la ficha (episodios y quejas) la ve solo quien cumple esto.
    """
    email = str(claims.get("email") or "")
    return (bool(claims.get("email_verified"))
            and email.rsplit("@", 1)[-1].lower() == dominio_permitido())


def _es_privada(reactivo_id: str | None) -> bool:
    """¿La pregunta alimenta una dimensión de zona privada? Una pregunta que
    el mapa no conoce se trata como privada: ante la duda, se cierra."""
    try:
        return dimensiones_mod.de_reactivo(str(reactivo_id)).zona is not (
            dimensiones_mod.PUBLICA)
    except dimensiones_mod.ErrorDimensiones:
        return True


def _respuesta_completa(r: dict, marca: str | None, jer,
                        tarjetas: dict | None = None,
                        corte: int | None = None) -> dict:
    """La respuesta del modal: lo del drill-down más el contexto que el modal
    necesita (quién, dónde, qué perfil, qué repetición)."""
    base = _respuesta(r, tarjetas, corte)
    brand = marca or r.get("brand_id")
    nivel_marca = r.get("level") == "brand"
    registro = r.get("registro")
    return {
        "response_id": base["response_id"],
        "nivel": "marca" if nivel_marca else "categoria",
        "marca": ({"id": brand, "nombre": jer.nombre(brand) or brand}
                  if brand else None),
        "categoria": (None if nivel_marca or not r.get("category_id")
                      else vistas.categoria_nombrada(r["category_id"])),
        "plataforma": r.get("plataforma"),
        "plataforma_nombre": vocabulario.nombre_de_plataforma(r.get("plataforma")),
        "reactivo_id": base["reactivo_id"],
        "reactivo_numero": respuestas_mod.numero_de(base["reactivo_id"]),
        "perfil": ({"id": registro, "nombre": PERFILES.get(registro, registro)}
                   if registro else None),
        "repeticion": base["run_index"],
        "con_busqueda": base["web_search"],
        "capturada": base["captured_at"],
        "pregunta": base["prompt"],
        "html": base["html"],
        "aparece": base["aparece"],
        "menciones": base["menciones"],
        "fuentes": base["fuentes"],
        "total_fuentes": len(base["fuentes"]),
        "resaltado_omitido": base["resaltado_omitido"],
    }


def _resaltado_fiel(fuente: str, menciones: list[dict],
                    tarjetas: dict | None = None, corte: int | None = None,
                    clase: str | None = None) -> tuple[str, list[dict]]:
    """El HTML con SOLO los resaltados que de verdad son la mención.

    **Cuando el tramo marcado no coincide con la mención, no se marca.** El
    argumento y las dos mitades de la comprobación están en
    `vistas.MOTIVOS_DE_OMISION`, que es donde se redacta lo que el lector ve.
    Acá está la mecánica:

    1. **Desalineada** — el texto guardado en `mencion` no es el que hay en
       `pos_char`. Se mira antes de renderizar, porque el renderer no puede:
       recibe un `inicio` y un `largo`, nunca el texto de la mención.
    2. **Partida, recortada o perdida** — lo dice el `Diagnostico` de
       `markdown.py`: un resaltado fiel es exactamente **un** `<mark>` que
       cubre el tramo entero.

    **Dos pasadas, y la segunda solo cuando hace falta.** Qué resaltados
    salieron mal recién se sabe al terminar de renderizar, así que se
    renderiza, se descartan los infieles y se vuelve a renderizar con los
    que quedan. La segunda pasada es determinista y no mueve a los demás:
    el parser de `markdown.py` no consulta los resaltados en ninguna
    decisión — `_texto` es el único que los mira, y solo para envolver lo
    que ya decidió emitir. Son 16 de 7.816 menciones medidas, así que el
    camino normal paga una sola pasada.

    **No resaltar no es ocultar.** El HTML que sale trae la respuesta
    entera; lo único que falta es el `<mark>`.
    """
    # Sin etiqueta: el campo `confianza` de C10 lleva `riesgo_matching`, así
    # que estamparlo en un `data-` del HTML publicaría la inversión de
    # nombre en la pantalla. El riesgo viaja traducido, más abajo.
    candidatas = ([m for m in menciones if m.get("pos_char")]
                  if clase is None or clase_de_mencion.resalta(clase) else [])
    desalineadas = {
        i for i, m in enumerate(candidatas)
        if fuente[m["pos_char"] - 1:m["pos_char"] - 1 + len(m["mencion"])]
        != m["mencion"]
    }
    resaltados = [Resaltado(m["pos_char"], len(m["mencion"]),
                            **_tono_de(clase)) for m in candidatas]
    html, diag = render_con_diagnostico(
        fuente, [r for i, r in enumerate(resaltados) if i not in desalineadas],
        tarjetas, corte,
    )
    # Los índices del diagnóstico son los de la lista que se le pasó, no los
    # de `candidatas`: hay que traducirlos de vuelta antes de usarlos.
    pasados = [i for i in range(len(resaltados)) if i not in desalineadas]
    rotos = {
        pasados[j]
        for j in set(diag.partidos) | set(diag.incompletos)
        | set(diag.no_emitidos) | set(diag.fuera_de_rango)
    }
    omitidas = [
        {"mencion": m["mencion"], "pos_char": m["pos_char"],
         "motivo": "desalineado" if i in desalineadas else "partido"}
        for i, m in enumerate(candidatas)
        if i in desalineadas or i in rotos
    ]
    if omitidas:
        html = render_con_diagnostico(
            fuente,
            [r for i, r in enumerate(resaltados)
             if i not in desalineadas and i not in rotos],
            tarjetas, corte,
        )[0]
    return html, omitidas


def _como_la_ve_google(r: dict, con_foto=None, clase: str | None = None) -> dict:
    """Una respuesta de AI Mode (`google_ai_mode`) lista para «Las respuestas de la IA».

    Con crudo que sirve, lleva `html_ai_mode`: la respuesta dibujada desde
    `raw_item` como la ve el usuario en Google (`vista_ai_mode`), con los
    mismos resaltados fieles que `_resaltado_fiel` (los desalineados no se
    pasan). Sin crudo, el texto va limpio de marcadores de cita y de enlaces
    crudos de Google (`vista_ai_mode.limpiar_texto`, que no mueve
    `pos_char`) y sigue por el render de siempre.
    """
    fuente = r.get("answer_text") or ""
    resaltados = [
        Resaltado(m["pos_char"], len(m["mencion"]), **_tono_de(clase))
        for m in r.get("menciones") or []
        if (clase is None or clase_de_mencion.resalta(clase))
        and m.get("pos_char")
        and fuente[m["pos_char"] - 1:m["pos_char"] - 1 + len(m["mencion"])]
        == m["mencion"]]
    fuentes = [{**vistas.fuente(s), "position": s.get("position")}
               for s in vista_ai_mode.leer_fuentes(r.get("fuentes"))]
    vista = vista_ai_mode.render(fuente, r.get("raw_item"), resaltados, fuentes,
                                 con_foto=con_foto)
    if vista is None:
        return {**r, "answer_text": vista_ai_mode.limpiar_texto(fuente)}
    return {**r, "html_ai_mode": vista.html}


def _tono_de(clase: str | None) -> dict:
    """Los campos de `Resaltado` para una clase de `clase_de_mencion`; vacío
    sin clase (el resaltado de siempre: celda, modal)."""
    if clase is None:
        return {}
    return {"tono": clase, "rotulo": clase_de_mencion.ROTULO[clase]}


def _respuesta(r: dict, tarjetas: dict | None = None,
               corte: int | None = None, clase: str | None = None,
               plataforma: str | None = None) -> dict:
    """Una respuesta del drill-down, ya renderizada y con la mención marcada.

    El render pasa por `markdown.py`, así que **nunca sale markdown crudo**:
    ni en el texto, ni en el prompt, ni en el título de una fuente.

    **La mención se marca solo cuando el tramo marcado ES la mención.**
    Cuando no, no se marca y se declara por qué: ver `_resaltado_fiel` y
    `vistas.resaltado_omitido`. Lo que viaja en el payload ya no es un
    diagnóstico del render sino el hecho que el lector necesita — qué
    menciones quedaron sin resaltar —, porque el HTML que sale de acá no
    lleva ningún resaltado dudoso que haya que declarar.
    """
    menciones = r.get("menciones") or []
    fuente = r.get("answer_text") or ""
    # AI Mode por el render de siempre (el modal, la superficie): sin los
    # marcadores de cita ni las URLs crudas de Google, que `markdown.py`
    # dibujaba como «0] 2] 3]». `limpiar_texto` no mueve `pos_char`.
    if (plataforma or r.get("plataforma")) == vista_ai_mode.AM.PLATAFORMA:
        fuente = vista_ai_mode.limpiar_texto(fuente)
    html, omitidas = _resaltado_fiel(fuente, menciones, tarjetas, corte, clase)
    return {
        "response_id": r.get("response_id"),
        "reactivo_id": r.get("reactivo_id"),
        "reactivo_numero": respuestas_mod.numero_de(r.get("reactivo_id")),
        "run_index": r.get("run_index"),
        "web_search": r.get("web_search"),
        "captured_at": r.get("captured_at"),
        "prompt": render_con_diagnostico(r.get("prompt_text") or "")[0],
        "html": html,
        "aparece": bool(menciones),
        "menciones": [
            {
                "mencion": m["mencion"],
                "pos_char": m["pos_char"],
                "orden": m.get("orden"),
                "veces": m.get("veces"),
                # Traducido en la frontera: el campo se llama `confianza`
                # pero lleva `riesgo_matching`, así que `alto` es riesgo
                # alto y NO confianza alta. Ver `vistas.RIESGO_DE_COINCIDENCIA`.
                "riesgo_de_coincidencia": vistas.riesgo_de_coincidencia(
                    m.get("confianza")
                ),
            }
            for m in menciones
        ],
        # Las fuentes pasan por `vistas.fuente`, que traduce los tres
        # estados de C12 a lo que la pantalla puede dibujar. La resolución
        # ya viene hecha de la vista; acá no se arma ningún enlace a mano.
        "fuentes": [vistas.fuente(s) for s in (r.get("fuentes") or [])],
        # `None` cuando se resaltaron todas, que es el caso normal: una
        # frase que afirma algo del dato o es correcta o desaparece.
        "resaltado_omitido": vistas.resaltado_omitido(omitidas),
    }
