"""Los logos que el back-office sube al bucket, leídos por el panel.

El back-office guarda cada logo como `logos/{brand_id}.png` en un bucket
privado (`BUCKET_DE_LOGOS`) y ahí está la verdad: si el objeto existe, la marca
tiene logo diga lo que diga `data/brand_logos.yaml`. El panel resuelve cada
logo en este orden: **objeto del bucket → archivo del repositorio →
monograma** (ver `logos.CatalogoLogos`).

**El bucket no se expone.** El navegador pide siempre `/static/logos/…` al
propio panel; el servidor lee el objeto con su cuenta de servicio (solo
lectura) y lo guarda en memoria. Ninguna URL de Storage sale de aquí.

**Un listado, una caché.** Un listado de la carpeta `logos/` da, por objeto, su
generación, su md5 y su tamaño; se renueva cada `SEGUNDOS_DE_CACHE` para que lo
que sube el back-office aparezca sin redesplegar. Si Storage falla, se sigue
sirviendo la copia anterior; sin copia, el índice queda vacío (el panel cae al
repositorio y al monograma) y no se vuelve a preguntar hasta pasados
`SEGUNDOS_DE_REINTENTO`, para no golpear un servicio caído una vez por marca.
Los bytes de cada objeto se guardan por (nombre, generación): son ≈ 10 MB en
total, caben.

**El papel del logo** (`fondo`): un objeto idéntico al del repositorio reutiliza
la medida guardada; uno distinto o nuevo se mide de sus bytes con
`tinta_de_logo`, una vez por generación y sin hacerlo en el arranque.

Todo fallo de Storage se vuelve ausencia (None) con un ERROR en el log: el logo
es decoración y nunca tumba una petición.
"""
from __future__ import annotations

import base64
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

LOG = logging.getLogger(__name__)

#: Cada cuánto se vuelve a listar el bucket.
SEGUNDOS_DE_CACHE = 120
#: Tras un fallo de Storage, cuánto se espera antes de volver a preguntar.
SEGUNDOS_DE_REINTENTO = 10
CARPETA = "logos/"
#: Cuántos logos se bajan a la vez al precalentar.
HILOS_DE_PRECALENTADO = 8

#: Los únicos nombres que se piden al bucket: un PNG sin rutas. El nombre llega
#: de la URL, y aunque el bucket se consulta por un diccionario (no por una
#: ruta), un nombre raro ni siquiera se busca.
NOMBRE_VALIDO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.png$")


@dataclass(frozen=True)
class ObjetoDeLogo:
    nombre: str          # «banco-de-chile.png»
    generacion: str      # la del objeto; va en la dirección (`?v=`)
    md5: str             # hexadecimal; para saber si es el mismo del repositorio
    tamano: int

    @property
    def marca(self) -> str:
        return self.nombre[:-len(".png")]


def _md5_hex(blob: Any) -> str:
    crudo = getattr(blob, "md5_hash", None)
    try:
        return base64.b64decode(crudo).hex() if crudo else ""
    except (ValueError, TypeError):
        return ""


class LogosDelBucket:
    def __init__(self, cliente: Any, bucket: str, *,
                 segundos: float = SEGUNDOS_DE_CACHE,
                 reintento: float = SEGUNDOS_DE_REINTENTO,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._cliente = cliente
        self._bucket = bucket
        self._segundos = segundos
        self._reintento = reintento
        self._reloj = reloj
        self._candado = threading.Lock()
        self._copia: dict[str, ObjetoDeLogo] | None = None
        self._desde = 0.0
        self._no_antes_de = 0.0
        self._bytes: dict[tuple[str, str], bytes] = {}
        self._medidas: dict[tuple[str, str], Any] = {}
        self._fallos: dict[tuple[str, str], float] = {}

    # ── el índice ─────────────────────────────────────────────────────────

    def _indice(self) -> dict[str, ObjetoDeLogo]:
        with self._candado:
            ahora = self._reloj()
            vigente = (self._copia is not None
                       and ahora - self._desde < self._segundos)
            if not vigente and ahora >= self._no_antes_de:
                try:
                    nuevo = {}
                    for b in self._cliente.list_blobs(self._bucket, prefix=CARPETA):
                        nombre = b.name[len(CARPETA):] if b.name.startswith(CARPETA) else ""
                        if NOMBRE_VALIDO.match(nombre):
                            nuevo[nombre] = ObjetoDeLogo(
                                nombre, str(getattr(b, "generation", "") or ""),
                                _md5_hex(b), int(getattr(b, "size", 0) or 0))
                    self._copia, self._desde = nuevo, ahora
                    self._no_antes_de = 0.0
                    self._limpiar(nuevo)
                except Exception as exc:  # permiso, red, bucket inexistente
                    self._no_antes_de = ahora + self._reintento
                    LOG.error(
                        "No se pudo listar el bucket de logos «%s»; el panel "
                        "usa %s. Causa: %s: %.200s. Revisa el permiso de "
                        "lectura de la cuenta del panel.", self._bucket,
                        "la copia anterior" if self._copia is not None
                        else "los logos del repositorio",
                        type(exc).__name__, str(exc))
            return self._copia or {}

    def _limpiar(self, vigente: dict[str, ObjetoDeLogo]) -> None:
        """Olvida lo guardado de generaciones que ya no son las vigentes."""
        claves = {(o.nombre, o.generacion) for o in vigente.values()}
        for d in (self._bytes, self._medidas, self._fallos):
            for k in [k for k in d if k not in claves]:
                del d[k]

    def objeto(self, nombre: str) -> ObjetoDeLogo | None:
        return self._indice().get(nombre)

    def cantidad(self) -> int:
        return len(self._indice())

    # ── los bytes ─────────────────────────────────────────────────────────

    def bytes(self, nombre: str) -> bytes | None:
        """Los bytes del objeto vigente, o None si no existe o no se pudo leer."""
        obj = self.objeto(nombre)
        if obj is None:
            return None
        clave = (nombre, obj.generacion)
        with self._candado:
            if clave in self._bytes:
                return self._bytes[clave]
            if self._reloj() < self._fallos.get(clave, 0.0):
                return None
        try:
            datos = self._cliente.bucket(self._bucket).blob(
                CARPETA + nombre).download_as_bytes()
        except Exception as exc:  # permiso, red: no tumba la petición
            with self._candado:
                self._fallos[clave] = self._reloj() + self._reintento
            LOG.error("No se pudo leer el logo «%s» del bucket «%s»: %s: %.200s",
                      nombre, self._bucket, type(exc).__name__, str(exc))
            return None
        with self._candado:
            self._bytes[clave] = datos
        return datos

    # ── el precalentado ───────────────────────────────────────────────────

    def precalentar(self, hilos: int = HILOS_DE_PRECALENTADO) -> int:
        """Baja a memoria los bytes de todos los logos del listado, de a
        `hilos`. Devuelve cuántos quedaron guardados. Nunca levanta: un fallo
        de Storage deja ese logo para cuando alguien lo pida."""
        from concurrent.futures import ThreadPoolExecutor

        try:
            nombres = list(self._indice())
            with ThreadPoolExecutor(max_workers=max(1, hilos)) as pool:
                guardados = sum(1 for r in pool.map(self.bytes, nombres)
                                if r is not None)
        except Exception as exc:  # noqa: BLE001 - es una optimización
            LOG.error("El precalentado de logos falló: %s: %.200s",
                      type(exc).__name__, str(exc))
            return 0
        LOG.info("Logos precalentados: %d de %d.", guardados, len(nombres))
        return guardados

    def precalentar_en_segundo_plano(self) -> threading.Thread:
        """Lo mismo, en un hilo aparte: el servicio queda listo sin esperarlo.
        Un logo pedido antes de que termine se baja por su cuenta, como siempre."""
        hilo = threading.Thread(
            target=self.precalentar, name="precalentado-de-logos", daemon=True)
        hilo.start()
        return hilo

    # ── el papel ──────────────────────────────────────────────────────────

    def _medir(self, obj: ObjetoDeLogo):
        """La `Medida` del objeto (una vez por generación), o None si no se puede
        leer o medir. Sirve a `fondo` y a `en_oscuro`: los bytes se miden una sola vez."""
        from segunlaia.api.panel import tinta_de_logo as T

        clave = (obj.nombre, obj.generacion)
        with self._candado:
            if clave in self._medidas:
                return self._medidas[clave]
        datos = self.bytes(obj.nombre)
        if datos is None:
            return None
        try:
            medida = T.medir_bytes(datos)
        except Exception as exc:  # PNG que el medidor no sabe leer
            LOG.error("No se pudo medir el logo «%s»: %s: %.200s",
                      obj.nombre, type(exc).__name__, str(exc))
            with self._candado:  # el fallo es de estos bytes: no se reintenta por petición
                self._medidas[clave] = None
            return None
        with self._candado:
            self._medidas[clave] = medida
        return medida

    def fondo(self, obj: ObjetoDeLogo) -> str:
        """El papel (claro u oscuro) de un objeto, medido de sus bytes una vez
        por generación. Si no se puede leer o medir, claro."""
        from segunlaia.api.panel import tinta_de_logo as T

        medida = self._medir(obj)
        return T.CLARO if medida is None else T.fondo_de(medida)

    def en_oscuro(self, obj: ObjetoDeLogo) -> str:
        """Sobre qué papel va el objeto en el tema oscuro (`tema` o `claro`).
        Si no se puede medir, `claro`."""
        from segunlaia.api.panel import tinta_de_logo as T

        medida = self._medir(obj)
        if medida is None:
            return T.CLARO
        return T.FondosDeLogo({obj.nombre: medida}).en_oscuro(obj.nombre)
