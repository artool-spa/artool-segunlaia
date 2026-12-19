"""Los rubros candidatos a publicar, editables por Administración desde la
grilla del panel interno, y la solicitud de pasarlos a producción.

**Almacén.** Firestore del panel (el mismo cliente que las fuentes oficiales y
las decisiones de la zona cualitativa), por id de documento, sin consultas:

* `COLECCION` / `DOC_VIGENTES`: la lista vigente (`ids`), quién la cambió por
  última vez y cuándo, y un resumen de la última solicitud de publicación.
* `COLECCION_HISTORIAL`: un documento (id automático) por cada cambio: rubro,
  si quedó candidato o no, quién y cuándo. Se agrega en la misma transacción
  que el cambio; nada se borra.
* `COLECCION_SOLICITUDES`: un documento (id automático) por solicitud de
  publicación (o de despublicación): los rubros, quién, cuándo y su estado.
  El panel la crea en `seco_pedido` y nunca escribe en producción: la toma el
  promotor (un job de producción que no viene en este repositorio), que calcula qué
  se copiaría (el seco) y la deja en `seco_listo` con el plan y su huella.
  Administración la confirma con esa huella (`confirmada`) o la descarta;
  desde ahí la avanza el promotor. **Despublicar** no copia datos: la
  solicitud nace `confirmada` (quién y cuándo) y el promotor solo saca el
  rubro de la lista de producción.
* `DOC_PUBLICADOS` (en `COLECCION`): la copia de la lista de rubros publicados
  en producción, que escribe el promotor después de cada cambio. Es lo que la
  grilla marca como «publicado»; sin documento, `store.CATEGORIAS_LISTADAS`.

**Siembra.** Mientras el documento no existe, la lista vigente es
`store.CATEGORIAS_CANDIDATAS`, leída en cada llamada (no al importar). El
primer cambio escribe el documento partiendo de esa lista.

**Si Firestore no responde.** La lectura sirve la última copia que tenga
(aunque esté vencida) y, sin copia, la constante: la grilla solo marca
rubros, no decide qué se publica, así que degradar a la lista del código es
seguro. La escritura, en cambio, falla y lo dice (`AlmacenNoDisponible`): un
cambio que no se guardó no se muestra como guardado.

**Un rubro publicado nunca es candidato.** `cambiar` rechaza marcarlo
(`RubroPublicado`) y `vigentes` lo saca de la lista si llegó a estar (un rubro
que se publicó después de marcarse).

**Varias instancias.** La copia en memoria dura `SEGUNDOS_DE_CACHE`. Quien
hace el cambio lo ve al instante (se invalida en su instancia y la pantalla lo
pinta con la respuesta); otra instancia lo ve en ese plazo.
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from typing import Any, Callable, Iterable

from fastapi import Body, Depends

from segunlaia.api.auth import normalizar_correo
from segunlaia.api.errors import ApiError
from segunlaia.api.roles import ROL_ADMIN

log = logging.getLogger(__name__)

COLECCION = "segunlaia_rubros_candidatos"
DOC_VIGENTES = "vigentes"
COLECCION_HISTORIAL = "segunlaia_rubros_candidatos_historial"
COLECCION_SOLICITUDES = "segunlaia_solicitudes_publicacion"
DOC_PUBLICADOS = "publicados_en_produccion"
SEGUNDOS_DE_CACHE = 30.0

# Estados de la solicitud: el contrato con el promotor. El panel solo crea en `SECO_PEDIDO` y
# pasa de `SECO_LISTO` a `CONFIRMADA` o de `SECO_PEDIDO`/`SECO_LISTO` a
# `DESCARTADA`; lo demás lo mueve el promotor.
SECO_PEDIDO = "seco_pedido"
SECO_LISTO = "seco_listo"
CONFIRMADA = "confirmada"
DESCARTADA = "descartada"
VIVAS = (SECO_PEDIDO, "seco_en_curso", SECO_LISTO, CONFIRMADA, "en_curso")
PUBLICAR, DESPUBLICAR = "publicar", "despublicar"
# Lo que pueden dejar en `descartada` Administración (o la pantalla, al
# agotar su espera): lo que el promotor todavía no tomó. Tomarla es una
# transacción del promotor (`seco_en_curso` / `en_curso`): gana uno de los dos.
DESCARTABLES = (SECO_PEDIDO, SECO_LISTO, CONFIRMADA)

# El latido del promotor: cada
# pasada del job lo escribe. Sin uno reciente no se crean solicitudes, porque
# nadie las tomaría.
COLECCION_PUBLICACION = "segunlaia_publicacion"
DOC_LATIDO = "latido"
#: Dos pasadas y media del Scheduler (cada 5 min): tolera una pasada perdida.
MINUTOS_DE_LATIDO = 12
#: Cuánto espera la pantalla una solicitud que no avanza antes de decir que
#: el proceso no respondió (y descartarla si todavía se puede).
SEGUNDOS_DE_TOPE_EN_PANTALLA = 1200

# Textos que llegan a la pantalla: en llano, sin nombres internos.
MSG_SIN_PERMISO = "Solo Administración puede cambiar los rubros candidatos."
MSG_NO_EXISTE = "Ese rubro no existe."
MSG_PUBLICADO = "Ese rubro ya está publicado: no puede ser candidato."
MSG_CUERPO = "No se entendió lo que se envió. Intenta de nuevo."
MSG_SIN_CANDIDATOS = "No hay rubros candidatos para pasar a producción."
MSG_NO_SE_GUARDO = "No se pudo guardar el cambio. Intenta de nuevo en unos segundos."
MSG_SOLICITUD_REGISTRADA = "Revisando qué se copiaría a producción…"
MSG_EN_CURSO = ("Ya hay una publicación en curso. Espera a que termine antes de "
                "pedir otra.")
MSG_SOLICITUD_NO_EXISTE = "Esa solicitud no existe."
MSG_NO_SE_PUEDE_CONFIRMAR = ("Esta revisión ya no se puede confirmar. Vuelve a abrir "
                             "«Pasar a producción».")
MSG_CAMBIO = "La revisión cambió desde que la viste. Mírala de nuevo antes de confirmar."
MSG_NO_PUBLICADO = "Ese rubro no está publicado."
MSG_DESPUBLICACION_REGISTRADA = "Despublicando…"
MSG_NO_DISPONIBLE = "Pasar a producción no está disponible todavía."


class AlmacenNoDisponible(RuntimeError):
    """No se pudo escribir en Firestore."""


class RubroPublicado(ValueError):
    """Se pidió marcar como candidato un rubro que ya se publica."""


class SinCandidatos(ValueError):
    """Se pidió pasar a producción sin ningún rubro candidato."""


class NoPublicado(ValueError):
    """Se pidió quitar de producción un rubro que no está publicado."""


class PromotorInactivo(ValueError):
    """No hay latido reciente del promotor: nadie tomaría la solicitud."""


class HayUnaEnCurso(ValueError):
    """Ya hay una solicitud viva: no se crea otra."""


class NoSePuedeConfirmar(ValueError):
    """La solicitud no está lista para confirmar (o ya no existe)."""


class HuellaDistinta(ValueError):
    """Se confirmó un plan distinto del que tiene la solicitud."""


def ahora_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def transaccion_de_firestore(cliente: Any, fn: Callable[[Any], Any]) -> Any:
    """Corre `fn(transaccion)` en una transacción de Firestore (reintenta si
    otra escritura tocó lo leído)."""
    from google.cloud import firestore

    return firestore.transactional(fn)(cliente.transaction())


def _limpia(ids: Iterable[object], publicados: Iterable[str]) -> tuple[str, ...]:
    """Ids de texto, sin repetir, sin los publicados, en orden alfabético."""
    fuera = set(publicados)
    return tuple(sorted({i for i in ids if isinstance(i, str) and i and i not in fuera}))


class Candidatos:
    """La lista vigente de candidatos y sus dos escrituras.

    `semilla()` y `publicados()` se llaman en cada uso (no se copian al
    construir): son las constantes de `store.py`, que los tests cambian.
    """

    def __init__(self, cliente: Any, *, semilla: Callable[[], Iterable[str]],
                 publicados: Callable[[], Iterable[str]],
                 transaccion: Callable[[Any, Callable], Any] | None = None,
                 ahora: Callable[[], str] | None = None,
                 reloj: Callable[[], float] = time.monotonic,
                 segundos: float = SEGUNDOS_DE_CACHE,
                 reloj_utc: Callable[[], _dt.datetime] | None = None) -> None:
        self._reloj_utc = reloj_utc or (lambda: _dt.datetime.now(_dt.timezone.utc))
        self._cli = cliente
        self._semilla = semilla
        self._publicados = publicados
        self._transaccion = transaccion or transaccion_de_firestore
        self._ahora = ahora or ahora_utc
        self._reloj = reloj
        self._segundos = segundos
        self._candado = threading.Lock()
        self._copia: tuple[float, dict] | None = None

    # ── Firestore ──────────────────────────────────────────────────────
    def _ref(self):
        return self._cli.collection(COLECCION).document(DOC_VIGENTES)

    def _ids_de(self, datos: dict | None) -> tuple[str, ...]:
        base = self._semilla() if datos is None else (datos.get("ids") or [])
        return _limpia(base, self._publicados())

    def _leer(self) -> dict:
        snap = self._ref().get()
        datos = (snap.to_dict() or {}) if snap.exists else None
        return {"ids": self._ids_de(datos),
                "ultima_solicitud": (datos or {}).get("ultima_solicitud")}

    def _vigente(self) -> dict:
        with self._candado:
            copia = self._copia
            if copia is not None and self._reloj() - copia[0] < self._segundos:
                return copia[1]
            try:
                leido = self._leer()
            except Exception as e:  # noqa: BLE001 - se degrada (ver docstring)
                log.warning("candidatos: no se pudo leer Firestore (%s); se usa %s",
                            type(e).__name__,
                            "la copia anterior" if copia else "la lista del código")
                if copia is not None:
                    return copia[1]
                return {"ids": _limpia(self._semilla(), self._publicados()),
                        "ultima_solicitud": None}
            self._copia = (self._reloj(), leido)
            return leido

    def _guardar_copia(self, leido: dict) -> None:
        with self._candado:
            self._copia = (self._reloj(), leido)

    # ── Lecturas ───────────────────────────────────────────────────────
    def publicados(self) -> tuple[str, ...]:
        """Los rubros publicados en producción (los que se marcan «publicado»)."""
        return tuple(self._publicados())

    def vigentes(self) -> tuple[str, ...]:
        # Se vuelve a limpiar: un rubro publicado después de leer la copia
        # tampoco sale como candidato.
        return _limpia(self._vigente()["ids"], self._publicados())

    def ultima_solicitud(self) -> dict | None:
        return self._vigente().get("ultima_solicitud")

    # ── Escrituras ─────────────────────────────────────────────────────
    def cambiar(self, category_id: str, candidato: bool, por: str) -> tuple[str, ...]:
        """Marca (`candidato=True`) o quita un rubro. Devuelve la lista nueva.
        Un cambio que no cambia nada no escribe."""
        if candidato and category_id in set(self._publicados()):
            raise RubroPublicado(category_id)
        ref = self._ref()
        historial = self._cli.collection(COLECCION_HISTORIAL)
        cuando = self._ahora()

        def correr(tx) -> dict:
            snap = ref.get(transaction=tx)
            datos = (snap.to_dict() or {}) if snap.exists else None
            antes = self._ids_de(datos)
            ids = set(antes)
            if candidato:
                ids.add(category_id)
            else:
                ids.discard(category_id)
            nuevos = _limpia(ids, self._publicados())
            if nuevos != antes or datos is None:
                tx.set(ref, {**(datos or {}), "ids": list(nuevos),
                             "actualizado_por": por, "actualizado_en": cuando})
            if nuevos != antes:
                tx.set(historial.document(), {
                    "category_id": category_id, "candidato": bool(candidato),
                    "por": por, "en": cuando})
            return {"ids": nuevos,
                    "ultima_solicitud": (datos or {}).get("ultima_solicitud")}

        try:
            leido = self._transaccion(self._cli, correr)
        except Exception as e:  # noqa: BLE001
            log.warning("candidatos: no se pudo guardar el cambio (%s)", type(e).__name__)
            raise AlmacenNoDisponible(type(e).__name__) from e
        self._guardar_copia(leido)
        return leido["ids"]

    def promotor_activo(self) -> bool:
        """¿Hay un latido del promotor de hace menos de `MINUTOS_DE_LATIDO`?
        Sin poder leerlo, no."""
        try:
            snap = self._cli.collection(COLECCION_PUBLICACION).document(DOC_LATIDO).get()
            en = (snap.to_dict() or {}).get("en") if snap.exists else None
            if not en:
                return False
            edad = self._reloj_utc() - _dt.datetime.fromisoformat(en)
        except Exception:  # noqa: BLE001
            return False
        return _dt.timedelta(0) <= edad < _dt.timedelta(minutes=MINUTOS_DE_LATIDO)

    def viva(self) -> tuple[str, dict] | None:
        """La solicitud viva (seco pedido o en curso, lista para confirmar,
        confirmada o ejecutándose), si hay. Se lee siempre de Firestore."""
        col = self._cli.collection(COLECCION_SOLICITUDES)
        vivas = sorted(((s.id, s.to_dict() or {})
                        for s in col.where("estado", "in", list(VIVAS)).stream()),
                       key=lambda x: str(x[1].get("solicitado_en") or ""))
        vivas = [v for v in vivas if v[1].get("estado") in VIVAS]
        return vivas[0] if vivas else None

    def solicitud(self, sid: str) -> dict | None:
        snap = self._cli.collection(COLECCION_SOLICITUDES).document(sid).get()
        return (snap.to_dict() or {}) if snap.exists else None

    def solicitar(self, por: str) -> dict:
        """Registra una solicitud de publicación con los candidatos vigentes
        (leídos dentro de la transacción, no de la copia), en `seco_pedido`.
        Devuelve la solicitud con su id. Con otra viva, `HayUnaEnCurso`; sin
        promotor activo, `PromotorInactivo`."""
        if not self.promotor_activo():
            raise PromotorInactivo()
        try:
            if self.viva() is not None:
                raise HayUnaEnCurso()
        except HayUnaEnCurso:
            raise
        except Exception as e:  # noqa: BLE001
            raise AlmacenNoDisponible(type(e).__name__) from e
        ref = self._ref()
        solicitud_ref = self._cli.collection(COLECCION_SOLICITUDES).document()
        cuando = self._ahora()

        def correr(tx) -> dict:
            snap = ref.get(transaction=tx)
            datos = (snap.to_dict() or {}) if snap.exists else None
            ids = self._ids_de(datos)
            if not ids:
                raise SinCandidatos()
            solicitud = {"rubros": list(ids), "solicitado_por": por,
                         "solicitado_en": cuando, "estado": SECO_PEDIDO,
                         "accion": PUBLICAR,
                         "publicados_al_solicitar": sorted(self._publicados())}
            resumen = {"id": solicitud_ref.id, "rubros": list(ids),
                       "solicitado_por": por, "solicitado_en": cuando,
                       "estado": SECO_PEDIDO}
            tx.set(solicitud_ref, solicitud)
            tx.set(ref, {**(datos or {}), "ids": list(ids), "ultima_solicitud": resumen})
            return {"ids": ids, "ultima_solicitud": resumen}

        try:
            leido = self._transaccion(self._cli, correr)
        except SinCandidatos:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("candidatos: no se pudo registrar la solicitud (%s)",
                        type(e).__name__)
            raise AlmacenNoDisponible(type(e).__name__) from e
        self._guardar_copia(leido)
        return leido["ultima_solicitud"]

    def despublicar(self, category_id: str, por: str) -> dict:
        """Registra la despublicación de un rubro publicado, ya confirmada
        (la advertencia se mostró antes en la pantalla): no hay seco de
        datos, el promotor solo lo saca de la lista. Devuelve `{id, ...}`.
        Con otra solicitud viva, `HayUnaEnCurso`."""
        if not self.promotor_activo():
            raise PromotorInactivo()
        if category_id not in set(self._publicados()):
            raise NoPublicado(category_id)
        try:
            if self.viva() is not None:
                raise HayUnaEnCurso()
            ref = self._cli.collection(COLECCION_SOLICITUDES).document()
            cuando = self._ahora()
            datos = {"rubros": [category_id], "solicitado_por": por,
                     "solicitado_en": cuando, "estado": CONFIRMADA,
                     "accion": DESPUBLICAR, "confirmada_por": por, "confirmada_en": cuando,
                     "publicados_al_solicitar": sorted(self._publicados())}
            ref.set(datos)
        except HayUnaEnCurso:
            raise
        except Exception as e:  # noqa: BLE001
            raise AlmacenNoDisponible(type(e).__name__) from e
        return {"id": ref.id, **datos}

    def _mover(self, sid: str, cambiar: Callable[[dict], dict]) -> dict:
        ref = self._cli.collection(COLECCION_SOLICITUDES).document(sid)

        def correr(tx) -> dict:
            snap = ref.get(transaction=tx)
            if not snap.exists:
                raise NoSePuedeConfirmar()
            datos = snap.to_dict() or {}
            nuevo = cambiar(datos)
            tx.set(ref, nuevo)
            return nuevo

        try:
            return self._transaccion(self._cli, correr)
        except (NoSePuedeConfirmar, HuellaDistinta):
            raise
        except Exception as e:  # noqa: BLE001
            raise AlmacenNoDisponible(type(e).__name__) from e

    def confirmar(self, sid: str, huella: str, por: str) -> dict:
        """`seco_listo` → `confirmada`, solo si el plan está listo, la huella
        es la del plan que se mostró y los candidatos siguen siendo los de la
        solicitud (si alguien marcó o quitó uno, hay que preparar de nuevo)."""
        cuando = self._ahora()
        try:
            # De Firestore, no de la copia: otra instancia pudo cambiarlos.
            candidatos_hoy = sorted(_limpia(self._leer()["ids"], self._publicados()))
        except Exception as e:  # noqa: BLE001
            raise AlmacenNoDisponible(type(e).__name__) from e

        def cambiar(d: dict) -> dict:
            plan = d.get("plan") or {}
            if d.get("estado") != SECO_LISTO or plan.get("listo") is not True:
                raise NoSePuedeConfirmar()
            if not huella or huella != plan.get("huella"):
                raise HuellaDistinta()
            if (d.get("accion") or PUBLICAR) == PUBLICAR and sorted(d.get("rubros") or []) != candidatos_hoy:
                raise HuellaDistinta()
            return {**d, "estado": CONFIRMADA, "huella_confirmada": huella,
                    "confirmada_por": por, "confirmada_en": cuando, "estado_en": cuando}

        return self._mover(sid, cambiar)

    def descartar(self, sid: str, por: str) -> dict:
        """Lo que el promotor todavía no tomó (`DESCARTABLES`) → `descartada`,
        en una transacción: si el promotor la tomó antes, falla."""
        cuando = self._ahora()

        def cambiar(d: dict) -> dict:
            if d.get("estado") not in DESCARTABLES:
                raise NoSePuedeConfirmar()
            return {**d, "estado": DESCARTADA, "descartada_por": por,
                    "descartada_en": cuando, "estado_en": cuando}

        return self._mover(sid, cambiar)


class ListaDeProduccion:
    """La copia de la lista publicada en producción (`DOC_PUBLICADOS`), con
    una copia en memoria de `SEGUNDOS_DE_CACHE`. Sin documento, la semilla
    (la constante del código); si Firestore falla, la copia anterior o la
    semilla."""

    def __init__(self, cliente: Any, *, semilla: Callable[[], Iterable[str]],
                 reloj: Callable[[], float] = time.monotonic,
                 segundos: float = SEGUNDOS_DE_CACHE) -> None:
        self._cli = cliente
        self._semilla = semilla
        self._reloj = reloj
        self._segundos = segundos
        self._candado = threading.Lock()
        self._copia: tuple[float, tuple[str, ...]] | None = None

    def ids(self) -> tuple[str, ...]:
        with self._candado:
            if self._copia is not None and self._reloj() - self._copia[0] < self._segundos:
                return self._copia[1]
            try:
                snap = self._cli.collection(COLECCION).document(DOC_PUBLICADOS).get()
                datos = (snap.to_dict() or {}) if snap.exists else None
                ids = tuple(sorted(set(self._semilla() if datos is None
                                       else [i for i in (datos.get("ids") or [])
                                             if isinstance(i, str) and i])))
            except Exception as e:  # noqa: BLE001 - se degrada (ver docstring)
                log.warning("publicados en producción: no se pudo leer Firestore (%s)",
                            type(e).__name__)
                if self._copia is not None:
                    return self._copia[1]
                return tuple(sorted(set(self._semilla())))
            self._copia = (self._reloj(), ids)
            return ids


def vista_de_solicitud(sid: str, d: dict) -> dict:
    """Lo que la pantalla de Administración ve de una solicitud: estados,
    textos en llano y números. Ni tablas ni detalles técnicos de los pasos."""
    plan = d.get("plan") or None
    return {
        "id": sid, "estado": d.get("estado"), "accion": d.get("accion") or PUBLICAR,
        "rubros": list(d.get("rubros") or []),
        "solicitado_por": d.get("solicitado_por"), "solicitado_en": d.get("solicitado_en"),
        "confirmada_por": d.get("confirmada_por"), "motivo": d.get("motivo"),
        "plan": None if plan is None else {
            "listo": plan.get("listo") is True, "huella": plan.get("huella"),
            "resumen": dict(plan.get("resumen") or {}),
            "cortes": [c.get("texto") for c in (plan.get("cortes") or []) if c.get("texto")],
            "avisos": list(plan.get("avisos") or []),
        },
        "pasos": [{"paso": x.get("paso"), "estado": x.get("estado"), "en": x.get("en"),
                   "texto": (x.get("detalle") or {}).get("texto")
                   if isinstance(x.get("detalle"), dict) else None}
                  for x in (d.get("pasos") or [])],
    }


def es_admin(resolutor: Any, claims: dict, es_del_dominio: Callable[[dict], bool]) -> bool:
    """¿La cuenta es de Administración? Cuenta del dominio, verificada, con el
    rol `admin` en el resolutor de roles del panel (el mismo de siempre). Sin
    resolutor, nadie."""
    if resolutor is None or not es_del_dominio(claims):
        return False
    try:
        return ROL_ADMIN in resolutor.roles_de(claims.get("email"))
    except Exception:  # noqa: BLE001 - sin poder preguntar, se deniega
        return False


def montar(router: Any, *, candidatos: Candidatos | None, resolutor: Any,
           require_user: Callable, es_del_dominio: Callable[[dict], bool],
           tiene_categoria: Callable[[str], bool],
           publicados: Callable[[], Iterable[str]],
           semilla: Callable[[], Iterable[str]]) -> None:
    """Cuelga las rutas del router protegido (solo panel interno).

    * `GET  /api/rubros/publicacion`: candidatos, si la cuenta puede editar,
      la última solicitud y (Administración) la solicitud viva.
    * `POST /api/rubros/candidatos/{category_id}` `{"candidato": bool}`.
    * `POST /api/rubros/solicitudes-de-publicacion`: crea la solicitud en
      `seco_pedido` (el promotor calcula qué se copiaría).
    * `GET  /api/rubros/solicitudes/{sid}`: la solicitud, para seguirla.
    * `POST /api/rubros/solicitudes/{sid}/confirmar` `{"huella": str}`.
    * `POST /api/rubros/solicitudes/{sid}/descartar`.
    * `POST /api/rubros/despublicaciones/{category_id}`: pide quitar un rubro.

    Todo menos la primera exige Administración en el servidor: el botón
    oculto no es la barrera. Sin almacén (`candidatos` None: no hubo cliente de
    Firestore) se lee la constante y las escrituras responden que no se pudo
    guardar.
    """

    def admin_o_403(user: dict) -> str:
        if not es_admin(resolutor, user, es_del_dominio):
            raise ApiError("forbidden", MSG_SIN_PERMISO)
        return normalizar_correo(user.get("email"))

    def lista() -> list[str]:
        if candidatos is None:
            return list(_limpia(semilla(), publicados()))
        return list(candidatos.vigentes())

    def viva_o_none() -> dict | None:
        if candidatos is None:
            return None
        try:
            v = candidatos.viva()
        except Exception:  # noqa: BLE001 - sin poder leer, la grilla igual se pinta
            return None
        return None if v is None else vista_de_solicitud(*v)

    @router.get("/rubros/publicacion")
    def publicacion(user: dict = Depends(require_user)) -> dict:
        admin = es_admin(resolutor, user, es_del_dominio)
        return {
            "candidatos": lista(),
            "puede_editar": admin,
            "ultima_solicitud": (candidatos.ultima_solicitud()
                                 if candidatos is not None else None),
            # Solo Administración: la solicitud en curso, para retomarla al
            # recargar la página.
            "solicitud_viva": viva_o_none() if admin else None,
            # Sin un latido reciente del promotor, la pantalla no ofrece
            # «Pasar a producción» ni «Despublicar».
            "promotor_activo": bool(admin and candidatos is not None
                                    and candidatos.promotor_activo()),
            "tope_espera_segundos": SEGUNDOS_DE_TOPE_EN_PANTALLA,
        }

    @router.post("/rubros/candidatos/{category_id}")
    def cambiar(category_id: str, cuerpo: Any = Body(default=None),
                user: dict = Depends(require_user)) -> dict:
        por = admin_o_403(user)
        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("candidato"), bool):
            raise ApiError("invalid_request", MSG_CUERPO)
        if not tiene_categoria(category_id):
            raise ApiError("not_found", MSG_NO_EXISTE)
        quiere = cuerpo["candidato"]
        if quiere and category_id in set(publicados()):
            raise ApiError("invalid_request", MSG_PUBLICADO)
        if candidatos is None:
            raise ApiError("internal", MSG_NO_SE_GUARDO)
        try:
            ids = candidatos.cambiar(category_id, quiere, por)
        except RubroPublicado:
            raise ApiError("invalid_request", MSG_PUBLICADO) from None
        except AlmacenNoDisponible:
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        return {"category_id": category_id,
                "publicacion": "candidato" if category_id in ids else None,
                "candidatos": list(ids)}

    @router.post("/rubros/solicitudes-de-publicacion")
    def solicitar(user: dict = Depends(require_user)) -> dict:
        por = admin_o_403(user)
        if candidatos is None:
            raise ApiError("internal", MSG_NO_SE_GUARDO)
        try:
            solicitud = candidatos.solicitar(por)
        except SinCandidatos:
            raise ApiError("invalid_request", MSG_SIN_CANDIDATOS) from None
        except PromotorInactivo:
            raise ApiError("invalid_request", MSG_NO_DISPONIBLE) from None
        except HayUnaEnCurso:
            raise ApiError("invalid_request", MSG_EN_CURSO) from None
        except AlmacenNoDisponible:
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        return {"mensaje": MSG_SOLICITUD_REGISTRADA, "solicitud": solicitud}

    @router.get("/rubros/solicitudes/{sid}")
    def ver_solicitud(sid: str, user: dict = Depends(require_user)) -> dict:
        admin_o_403(user)
        if candidatos is None:
            raise ApiError("not_found", MSG_SOLICITUD_NO_EXISTE)
        try:
            d = candidatos.solicitud(sid)
        except Exception:  # noqa: BLE001
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        if d is None:
            raise ApiError("not_found", MSG_SOLICITUD_NO_EXISTE)
        return vista_de_solicitud(sid, d)

    @router.post("/rubros/solicitudes/{sid}/confirmar")
    def confirmar(sid: str, cuerpo: Any = Body(default=None),
                  user: dict = Depends(require_user)) -> dict:
        por = admin_o_403(user)
        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("huella"), str):
            raise ApiError("invalid_request", MSG_CUERPO)
        if candidatos is None:
            raise ApiError("internal", MSG_NO_SE_GUARDO)
        try:
            d = candidatos.confirmar(sid, cuerpo["huella"], por)
        except NoSePuedeConfirmar:
            raise ApiError("invalid_request", MSG_NO_SE_PUEDE_CONFIRMAR) from None
        except HuellaDistinta:
            raise ApiError("invalid_request", MSG_CAMBIO) from None
        except AlmacenNoDisponible:
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        return vista_de_solicitud(sid, d)

    @router.post("/rubros/solicitudes/{sid}/descartar")
    def descartar(sid: str, user: dict = Depends(require_user)) -> dict:
        por = admin_o_403(user)
        if candidatos is None:
            raise ApiError("internal", MSG_NO_SE_GUARDO)
        try:
            d = candidatos.descartar(sid, por)
        except NoSePuedeConfirmar:
            raise ApiError("invalid_request", MSG_NO_SE_PUEDE_CONFIRMAR) from None
        except AlmacenNoDisponible:
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        return vista_de_solicitud(sid, d)

    @router.post("/rubros/despublicaciones/{category_id}")
    def despublicar(category_id: str, user: dict = Depends(require_user)) -> dict:
        por = admin_o_403(user)
        if candidatos is None:
            raise ApiError("internal", MSG_NO_SE_GUARDO)
        try:
            d = candidatos.despublicar(category_id, por)
        except PromotorInactivo:
            raise ApiError("invalid_request", MSG_NO_DISPONIBLE) from None
        except NoPublicado:
            raise ApiError("invalid_request", MSG_NO_PUBLICADO) from None
        except HayUnaEnCurso:
            raise ApiError("invalid_request", MSG_EN_CURSO) from None
        except AlmacenNoDisponible:
            raise ApiError("internal", MSG_NO_SE_GUARDO) from None
        return {"mensaje": MSG_DESPUBLICACION_REGISTRADA,
                "solicitud": vista_de_solicitud(d["id"], d)}


def del_entorno(cliente: Any) -> Candidatos | None:
    """El almacén sobre el cliente de Firestore del panel, o `None` sin
    cliente (la grilla usa la constante y no se puede editar)."""
    if cliente is None:
        return None
    from segunlaia.api.panel import store as store_mod

    produccion = ListaDeProduccion(cliente, semilla=lambda: store_mod.CATEGORIAS_LISTADAS)
    return Candidatos(cliente,
                      semilla=lambda: store_mod.CATEGORIAS_CANDIDATAS,
                      publicados=produccion.ids)
