"""La foto de cada ficha de lugar de Google AI Mode, pedida a Google en el momento.

**Qué se muestra.** La primera foto que Google Places (API nueva) tiene del
lugar, con el nombre de su autor (y su perfil) debajo y el enlace a la foto en
Google Maps, como piden los términos. La foto nunca pasa por este servidor: se
le pide a Places la URL de la imagen (`skipHttpRedirect=true`) y el navegador
la carga directo desde Google.

**Qué se guarda y qué no.** Se guarda el `place_id` de cada lugar (tabla
`lugares_place_id`, la llena `scripts/place_id_lugares.py`): es el único dato
de Places que los términos permiten guardar sin plazo. NO se guarda la imagen,
ni el nombre de la foto, ni su URL: la documentación dice «You cannot cache a
photo name», así que cada vez que se muestra una ficha se pide de nuevo.

    Políticas: https://developers.google.com/maps/documentation/places/web-service/policies
    Place Photos: https://developers.google.com/maps/documentation/places/web-service/place-photos

**Cuánto cuesta cada foto** (lista de precios vigente, tramo 0–100.000):

* Place Details con `X-Goog-FieldMask: photos` cae en el SKU
  «Place Details Essentials (IDs Only)», sin costo y sin tope
  (https://developers.google.com/maps/documentation/places/web-service/data-fields).
* La foto (`places/{id}/photos/{ref}/media`) cae en «Place Details Photos»:
  US$ 7 por 1.000 (`PRECIO_FOTO_USD`)
  (https://developers.google.com/maps/billing-and-pricing/pricing). Se cobra
  la petición exitosa, con o sin redirección
  (https://developers.google.com/maps/billing-and-pricing/sku-details/places).

**El tope de gasto del mes** (`TOPE_FOTOS_USD_MES`, US$ 14 por omisión). Antes
de cada foto se reserva su precio en un contador compartido por todas las
instancias (Firestore, base propia: ver `ContadorFirestore`). Si lo gastado
más esta foto pasa el tope, no se llama y la ficha sale sin foto. La cuota
gratis del SKU (1.000 fotos al mes) NO se descuenta: es por cuenta de
facturación y la comparten otros proyectos de esa cuenta, así que no está
garantizada para este. El tope cuenta como si no existiera: con US$ 14 caben
2.000 fotos al mes, y la factura real de este servicio no puede pasar de 14.

**El mes es el de la facturación de Google**, que corta en hora del Pacífico.
Se usa UTC−8 fijo (sin base de zonas horarias en la imagen): en horario de
verano el mes nuevo empieza aquí una hora después que en Google, y esa hora
se cuenta en el mes viejo, que es el lado prudente.
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping, Protocol

log = logging.getLogger(__name__)

#: «Place Details Photos», US$ por foto (US$ 7 por 1.000, tramo 0–100.000).
PRECIO_FOTO_USD = 0.007
#: El tope del mes por omisión, en US$.
TOPE_POR_OMISION_USD = 14.0
VARIABLE_TOPE = "TOPE_FOTOS_USD_MES"
#: La llave de Places API (New). Llega desde Secret Manager por el entorno.
VARIABLE_LLAVE = "PLACES_API_KEY"
#: La base de Firestore del contador. Propia, para que la cuenta del panel
#: pueda escribir AHÍ sin poder escribir en la base de roles.
VARIABLE_BASE = "FOTOS_FIRESTORE_DB"
BASE_POR_OMISION = "fotos-lugares"
COLECCION = "gasto_fotos_lugares"
#: La tabla del mapeo `data_cid → place_id`, en el dataset de la corrida.
TABLA = "lugares_place_id"

#: El tope GLOBAL de un día (UTC−8) es el del mes dividido por esto. Con
#: el panel abierto sin cuenta, un visitante no tiene identidad que acotar:
#: lo que frena a un abuso es este tope, y con 15 un día malo gasta a lo más
#: lo de unos dos días normales. Al llegar, las fichas salen sin foto.
DIVISOR_DEL_TOPE_DIARIO = 15
VARIABLE_TOPE_DIA = "TOPE_FOTOS_USD_DIA"

#: Cuántas fotos puede pedir una misma cuenta en un día (UTC−8). Sin esto,
#: una sola cuenta con acceso agotaba el tope del MES en ~2.000 llamadas a
#: `/api/foto-lugar/{cid}` y dejaba a todos sin fotos hasta el mes siguiente.
#: 100 al día cubre de sobra a quien navega (una respuesta de AI Mode trae
#: unas pocas fichas de lugar) y le pone a una cuenta un techo de US$ 0,70
#: diarios. Se cuenta en el mismo contador compartido que el tope del mes.
FOTOS_POR_USUARIO_DIA = 100
VARIABLE_FOTOS_USUARIO = "FOTOS_POR_USUARIO_DIA"
#: Cuánto se recuerda que un lugar no tiene foto: Places Details no cuesta,
#: pero cada pedido repetido es una llamada a Google y una espera.
SEGUNDOS_DE_NEGATIVO = 3600.0
#: Cuánto se recuerda que Google no respondió bien: poco, porque puede ser
#: un corte de un minuto.
SEGUNDOS_DE_NEGATIVO_POR_FALLA = 60.0
#: Cuántos lugares sin foto se recuerdan como máximo.
NEGATIVOS_MAXIMOS = 4096

#: El lado pedido a Google: la ficha muestra 120×120 y en pantallas de
#: densidad 2 hacen falta 240. El precio no cambia con el tamaño.
LADO_PX = 240

API = "https://places.googleapis.com/v1"
#: El identificador de Maps que trae `local_result.data_cid`: «0x…:0x…».
_DATA_CID = re.compile(r"0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16}")
_PLACE_ID = re.compile(r"[A-Za-z0-9_-]{10,300}")
_NOMBRE_DE_FOTO = re.compile(r"places/[A-Za-z0-9_-]+/photos/[A-Za-z0-9_-]+")

_MICRO = 1_000_000
_PACIFICO = timezone(timedelta(hours=-8))


def micro(usd: float) -> int:
    """US$ en millonésimas, para sumar sin error de coma flotante."""
    return round(usd * _MICRO)


def mes_de_facturacion(ahora: float) -> str:
    """`AAAA-MM` del mes de facturación (UTC−8) del instante `ahora`."""
    return datetime.fromtimestamp(ahora, _PACIFICO).strftime("%Y-%m")


def dia_de_facturacion(ahora: float) -> str:
    """`AAAA-MM-DD` del día (UTC−8) del instante `ahora`."""
    return datetime.fromtimestamp(ahora, _PACIFICO).strftime("%Y-%m-%d")


def clave_del_dia(ahora: float) -> str:
    """La clave del contador global de un día."""
    return f"dia-{dia_de_facturacion(ahora)}"


def tope_diario_del_entorno(env: Mapping[str, str], tope_mes_usd: float) -> float:
    """`TOPE_FOTOS_USD_DIA`, o el del mes ÷ `DIVISOR_DEL_TOPE_DIARIO`. Un
    valor que no es un número ≥ 0 cae al valor por omisión y se avisa."""
    por_omision = tope_mes_usd / DIVISOR_DEL_TOPE_DIARIO
    crudo = (env.get(VARIABLE_TOPE_DIA) or "").strip()
    if not crudo:
        return por_omision
    try:
        v = float(crudo)
    except ValueError:
        v = -1.0
    if not v >= 0:  # también NaN
        log.warning("%s=%r no es un monto: se usa %.2f", VARIABLE_TOPE_DIA,
                    crudo, por_omision)
        return por_omision
    return v


def clave_de_usuario(usuario: str, ahora: float) -> str:
    """La clave del contador de una cuenta en un día. Lleva un hash del
    correo y no el correo: el contador no tiene por qué guardar quién es."""
    h = hashlib.sha256(usuario.strip().lower().encode("utf-8")).hexdigest()[:24]
    return f"usuario-{dia_de_facturacion(ahora)}-{h}"


def fotos_por_usuario_del_entorno(env: Mapping[str, str]) -> int:
    """`FOTOS_POR_USUARIO_DIA`, o 100. Un valor que no es un entero ≥ 0 cae
    al valor por omisión y se avisa."""
    crudo = (env.get(VARIABLE_FOTOS_USUARIO) or "").strip()
    if not crudo:
        return FOTOS_POR_USUARIO_DIA
    if not crudo.isdigit():
        log.warning("%s=%r no es un entero: se usa %d",
                    VARIABLE_FOTOS_USUARIO, crudo, FOTOS_POR_USUARIO_DIA)
        return FOTOS_POR_USUARIO_DIA
    return int(crudo)


def data_cid_valido(cid: str | None) -> bool:
    return bool(cid) and _DATA_CID.fullmatch(cid) is not None


def tope_del_entorno(env: Mapping[str, str]) -> float:
    """`TOPE_FOTOS_USD_MES`, o 14. Un valor que no es un número ≥ 0 no abre
    nada: cae a 0 (sin fotos) y se avisa."""
    crudo = env.get(VARIABLE_TOPE)
    if crudo is None or crudo.strip() == "":
        return TOPE_POR_OMISION_USD
    try:
        v = float(crudo)
    except ValueError:
        v = -1.0
    if not v >= 0:  # también NaN
        log.warning("%s=%r no es un monto: sin fotos de lugares", VARIABLE_TOPE, crudo)
        return 0.0
    return v


# ── El contador del mes ───────────────────────────────────────────────────

class Contador(Protocol):
    def reservar(self, mes: str, monto: int, tope: int) -> bool:
        """Suma `monto` (micro-US$) a lo gastado en `mes` si no pasa `tope`,
        en un solo paso atómico. `False` si no cabe o si no se pudo mirar."""

    def devolver(self, mes: str, monto: int) -> None:
        """Resta una reserva que Google no cobró (respondió con error)."""

    def gastado(self, mes: str) -> int | None:
        """Micro-US$ reservados en `mes`, o `None` si no se pudo leer."""


def cabe(gastado: int, monto: int, tope: int) -> bool:
    return gastado + monto <= tope


class ContadorEnMemoria:
    """Para los tests y el modo local: no se comparte entre instancias."""

    def __init__(self) -> None:
        self.por_mes: dict[str, int] = {}
        self.llamadas: dict[str, int] = {}
        self._lock = threading.Lock()

    def reservar(self, mes: str, monto: int, tope: int) -> bool:
        with self._lock:
            actual = self.por_mes.get(mes, 0)
            if not cabe(actual, monto, tope):
                return False
            self.por_mes[mes] = actual + monto
            self.llamadas[mes] = self.llamadas.get(mes, 0) + 1
            return True

    def devolver(self, mes: str, monto: int) -> None:
        with self._lock:
            self.por_mes[mes] = self.por_mes.get(mes, 0) - monto
            self.llamadas[mes] = self.llamadas.get(mes, 0) - 1

    def gastado(self, mes: str) -> int | None:
        return self.por_mes.get(mes, 0)


class ContadorFirestore:
    """Un documento por mes (`gasto_fotos_lugares/AAAA-MM`) con `micro_usd`
    y `llamadas`, en la base `fotos-lugares` del proyecto.

    **Por qué Firestore y no BigQuery.** La reserva tiene que ser leer y
    sumar en un solo paso, compartido por todas las instancias, antes de
    cada foto: una transacción de Firestore lo hace en milisegundos. En
    BigQuery sería un DML de uno a tres segundos por foto, en cola (pocos
    DML concurrentes por tabla), y un `INSERT` condicional no se serializa.

    **Por qué una base propia.** La cuenta del panel solo LEE Firestore
    (`roles/datastore.viewer`): ahí viven los roles. Para escribir el
    contador necesita `roles/datastore.user`, y ese rol no se puede acotar a
    una colección; sí a una base, con una condición de IAM. Con la base de
    los roles, un panel comprometido podría darse acceso a sí mismo.

    Cualquier error de Firestore se lee como «no cabe»: sin contador no se
    gasta.
    """

    def __init__(self, cliente, coleccion: str = COLECCION) -> None:
        self.cli = cliente
        self.coleccion = coleccion

    def _ref(self, mes: str):
        return self.cli.collection(self.coleccion).document(mes)

    def reservar(self, mes: str, monto: int, tope: int) -> bool:
        from google.cloud import firestore

        ref = self._ref(mes)

        @firestore.transactional
        def _en_transaccion(tx) -> bool:
            snap = ref.get(transaction=tx)
            datos = (snap.to_dict() or {}) if snap.exists else {}
            actual = int(datos.get("micro_usd") or 0)
            if not cabe(actual, monto, tope):
                return False
            tx.set(ref, {"micro_usd": actual + monto,
                         "llamadas": int(datos.get("llamadas") or 0) + 1,
                         "actualizado": firestore.SERVER_TIMESTAMP}, merge=True)
            return True

        try:
            return _en_transaccion(self.cli.transaction())
        except Exception:  # noqa: BLE001 - sin contador no se gasta
            log.exception("contador de fotos: no se pudo reservar")
            return False

    def devolver(self, mes: str, monto: int) -> None:
        from google.cloud import firestore

        try:
            self._ref(mes).set({"micro_usd": firestore.Increment(-monto),
                                "llamadas": firestore.Increment(-1),
                                "devueltas": firestore.Increment(1)}, merge=True)
        except Exception:  # noqa: BLE001 - queda contada: el lado prudente
            log.exception("contador de fotos: no se pudo devolver")

    def gastado(self, mes: str) -> int | None:
        try:
            snap = self._ref(mes).get()
        except Exception:  # noqa: BLE001
            log.exception("contador de fotos: no se pudo leer")
            return None
        return int(((snap.to_dict() or {}) if snap.exists else {}).get("micro_usd") or 0)


# ── El mapeo data_cid → place_id ──────────────────────────────────────────

class MapaDePlaceId:
    """`data_cid → place_id`, leído de BigQuery y guardado en memoria.

    Una lectura que falla se recuerda poco (`ttl_fallo`): un corte de un
    minuto no deja sin fotos una hora."""

    def __init__(self, cargar: Callable[[], dict[str, str]], ttl: float = 3600,
                 ttl_fallo: float = 60, reloj: Callable[[], float] = time.time) -> None:
        self._cargar = cargar
        self.ttl, self.ttl_fallo, self.reloj = ttl, ttl_fallo, reloj
        self._datos: dict[str, str] = {}
        self._vence = 0.0
        self._lock = threading.Lock()

    def place_id(self, cid: str) -> str | None:
        with self._lock:
            if self.reloj() >= self._vence:
                try:
                    self._datos = dict(self._cargar())
                    self._vence = self.reloj() + self.ttl
                except Exception:  # noqa: BLE001
                    log.exception("no se pudo leer %s", TABLA)
                    self._vence = self.reloj() + self.ttl_fallo
            return self._datos.get(cid)


def cargar_de_bigquery(cliente, proyecto: str, dataset: str) -> Callable[[], dict[str, str]]:
    sql = (f"SELECT data_cid, place_id FROM `{proyecto}.{dataset}.{TABLA}` "
           "WHERE place_id IS NOT NULL")

    def cargar() -> dict[str, str]:
        # Con el tope de bytes y de tiempo de toda consulta del panel. El
        # import va acá: `store` es pesado y este módulo se importa al armar
        # la app aunque no haya fotos.
        from segunlaia.api.panel.store import configuracion_de_consulta, ejecutar

        filas = ejecutar(cliente, sql, configuracion_de_consulta([]))
        return {r["data_cid"]: r["place_id"] for r in filas
                if data_cid_valido(r["data_cid"]) and _PLACE_ID.fullmatch(r["place_id"] or "")}
    return cargar


# ── La foto ───────────────────────────────────────────────────────────────

def _https(url) -> str | None:
    return url if isinstance(url, str) and url.startswith("https://") else None


class FotosDeLugares:
    """Pide la foto de un lugar a Places, dentro del tope del mes.

    `http` es un `httpx.Client` (en los tests, con un transporte falso: los
    tests no llaman a Google)."""

    def __init__(self, llave: str, mapa: MapaDePlaceId, contador: Contador,
                 tope_usd: float, http, precio_usd: float = PRECIO_FOTO_USD,
                 reloj: Callable[[], float] = time.time,
                 ttl_gastado: float = 60,
                 fotos_por_usuario_dia: int = FOTOS_POR_USUARIO_DIA,
                 tope_dia_usd: float | None = None,
                 ttl_negativo: float = SEGUNDOS_DE_NEGATIVO,
                 ttl_negativo_por_falla: float = SEGUNDOS_DE_NEGATIVO_POR_FALLA) -> None:
        if not llave:
            raise ValueError("falta la llave de Places")
        self._llave = llave
        self.mapa, self.contador, self.http, self.reloj = mapa, contador, http, reloj
        self.tope = micro(tope_usd)
        self.precio = micro(precio_usd)
        self.ttl_gastado = ttl_gastado
        self.tope_usuario = self.precio * max(0, int(fotos_por_usuario_dia))
        self.tope_dia = micro(tope_usd / DIVISOR_DEL_TOPE_DIARIO
                              if tope_dia_usd is None else tope_dia_usd)
        self.ttl_negativo = ttl_negativo
        self.ttl_negativo_por_falla = ttl_negativo_por_falla
        #: El día (clave del contador) cuyo tope global ya se alcanzó: hasta
        #: que cambie el día no se le pregunta nada a Google, ni siquiera el
        #: Place Details sin costo.
        self._dia_agotado: str | None = None
        #: `data_cid → hasta cuándo` de los lugares sin foto (o sin respuesta).
        self._negativos: dict[str, float] = {}
        #: Lo último leído del contador: (mes, gastado o None, hasta).
        self._leido: tuple[str, int | None, float] | None = None
        self._lock = threading.Lock()

    def _cabeceras(self, mascara: str | None = None) -> dict:
        c = {"X-Goog-Api-Key": self._llave}
        if mascara:
            c["X-Goog-FieldMask"] = mascara
        return c

    def _marcar_agotado(self, mes: str) -> None:
        with self._lock:
            self._leido = (mes, self.tope, self.reloj() + self.ttl_gastado)

    def _agotado_en(self, mes: str) -> bool:
        """¿El mes ya no admite una foto más? Lee el contador como mucho
        una vez por `ttl_gastado` (la reserva, que es la que decide, lo lee
        siempre); sin poder leerlo, no hay fotos."""
        with self._lock:
            leido = self._leido
        if leido is None or leido[0] != mes or self.reloj() >= leido[2]:
            g = self.contador.gastado(mes)
            leido = (mes, g, self.reloj() + self.ttl_gastado)
            with self._lock:
                self._leido = leido
        g = leido[1]
        return g is None or not cabe(g, self.precio, self.tope)

    def _es_negativo(self, cid: str) -> bool:
        with self._lock:
            hasta = self._negativos.get(cid)
            if hasta is None:
                return False
            if self.reloj() < hasta:
                return True
            del self._negativos[cid]
            return False

    def _recordar_negativo(self, cid: str, segundos: float) -> None:
        with self._lock:
            if len(self._negativos) >= NEGATIVOS_MAXIMOS:
                ahora = self.reloj()
                self._negativos = {k: v for k, v in self._negativos.items()
                                   if v > ahora}
                if len(self._negativos) >= NEGATIVOS_MAXIMOS:
                    self._negativos.clear()
            self._negativos[cid] = self.reloj() + segundos

    def mostrable(self, cid: str | None) -> bool:
        """¿Vale la pena reservar el hueco de la foto en la ficha? Hay
        `place_id` y el mes no está agotado. Sin esto la ficha sale como
        siempre, sin hueco que después se cierre."""
        if not data_cid_valido(cid) or self.tope < self.precio:
            return False
        if self.mapa.place_id(cid) is None:
            return False
        if self._dia_esta_agotado():
            return False
        return not self._agotado_en(mes_de_facturacion(self.reloj()))

    def _dia_esta_agotado(self) -> bool:
        with self._lock:
            return self._dia_agotado == clave_del_dia(self.reloj())

    def foto(self, cid: str, usuario: str | None = None) -> dict | None:
        """`{"url", "autores": [{"nombre", "uri"}], "maps_uri"}` o `None`
        (sin lugar, sin foto, tope del mes, del día o de la cuenta
        alcanzado, o Google no respondió).

        Toda foto cuenta contra el tope del día (global) y el del mes.
        `usuario`, si viene, es el correo de quien pide: esa cuenta tiene
        además `fotos_por_usuario_dia` fotos al día. Sin cuenta (panel
        abierto) rigen solo los globales. Un lugar sin foto se recuerda
        `ttl_negativo` segundos y no se le vuelve a preguntar a Google."""
        if not data_cid_valido(cid):
            return None
        pid = self.mapa.place_id(cid)
        if pid is None:
            return None
        if self._es_negativo(cid):
            return None
        # Con el tope del día alcanzado se corta ANTES de Place Details.
        if self._dia_esta_agotado():
            return None
        mes = mes_de_facturacion(self.reloj())
        # 1. El nombre de la foto vigente (SKU sin costo).
        try:
            r = self.http.get(f"{API}/places/{pid}", headers=self._cabeceras("photos"),
                              timeout=10)
        except Exception as e:  # noqa: BLE001
            log.warning("Places Details %s: %s", cid, type(e).__name__)
            self._recordar_negativo(cid, self.ttl_negativo_por_falla)
            return None
        if r.status_code != 200:
            log.warning("Places Details %s: HTTP %s", cid, r.status_code)
            self._recordar_negativo(cid, self.ttl_negativo_por_falla)
            return None
        try:
            cuerpo = r.json()
        except ValueError:
            self._recordar_negativo(cid, self.ttl_negativo_por_falla)
            return None
        fotos = [f for f in (cuerpo.get("photos") or []) if isinstance(f, dict)
                 and _NOMBRE_DE_FOTO.fullmatch(f.get("name") or "")]
        if not fotos:
            self._recordar_negativo(cid, self.ttl_negativo)
            return None
        f = fotos[0]
        # 2. Las reservas, antes de la llamada que se cobra: la de la cuenta
        # si hay una (con el panel abierto no la hay), la del día (global) y
        # la del mes. La primera que no alcanza deshace las anteriores, y la
        # ficha sale sin foto.
        hechas: list[str] = []

        def deshacer() -> None:
            for clave in hechas:
                self.contador.devolver(clave, self.precio)

        topes = []
        if usuario:
            topes.append((clave_de_usuario(usuario, self.reloj()), self.tope_usuario))
        topes += [(clave_del_dia(self.reloj()), self.tope_dia), (mes, self.tope)]
        for clave, tope in topes:
            if not self.contador.reservar(clave, self.precio, tope):
                deshacer()
                if clave == mes:
                    self._marcar_agotado(mes)
                elif clave.startswith("dia-"):
                    with self._lock:
                        self._dia_agotado = clave
                return None
            hechas.append(clave)
        try:
            m = self.http.get(f"{API}/{f['name']}/media", headers=self._cabeceras(),
                              params={"maxWidthPx": LADO_PX, "maxHeightPx": LADO_PX,
                                      "skipHttpRedirect": "true"}, timeout=10)
        except Exception as e:  # noqa: BLE001 - pudo cobrarse: queda contada
            log.warning("Place Photos %s: %s", cid, type(e).__name__)
            return None
        if m.status_code != 200:
            # Google cobra la petición exitosa; un error no se cobra.
            deshacer()
            log.warning("Place Photos %s: HTTP %s", cid, m.status_code)
            return None
        try:
            url = _https(m.json().get("photoUri"))
        except ValueError:
            url = None
        if url is None:
            return None
        autores = []
        for a in f.get("authorAttributions") or []:
            if isinstance(a, dict) and a.get("displayName"):
                autores.append({"nombre": a["displayName"], "uri": _https(a.get("uri"))})
        return {"url": url, "autores": autores, "maps_uri": _https(f.get("googleMapsUri"))}


def del_entorno(env: Mapping[str, str], bq_cliente, proyecto: str, dataset: str,
                firestore_desde: Callable[[str], object] | None = None) -> FotosDeLugares | None:
    """Las fotos del servicio, o `None` (sin fotos, la ficha como siempre)
    si falta la llave o el contador."""
    llave = (env.get(VARIABLE_LLAVE) or "").strip()
    if not llave:
        return None
    try:
        import httpx

        if firestore_desde is None:
            from google.cloud import firestore

            def firestore_desde(base):
                return firestore.Client(project=proyecto, database=base)
        contador = ContadorFirestore(firestore_desde(env.get(VARIABLE_BASE) or BASE_POR_OMISION))
        mapa = MapaDePlaceId(cargar_de_bigquery(bq_cliente, proyecto, dataset))
        return FotosDeLugares(llave, mapa, contador, tope_del_entorno(env),
                              http=httpx.Client(follow_redirects=False),
                              fotos_por_usuario_dia=fotos_por_usuario_del_entorno(env),
                              tope_dia_usd=tope_diario_del_entorno(env, tope_del_entorno(env)))
    except Exception:  # noqa: BLE001 - sin fotos, el panel sigue
        log.exception("fotos de lugares: apagadas")
        return None
