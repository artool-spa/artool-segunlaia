"""Caché en memoria de lo que el panel lee de BigQuery.

Cada visita a la portada o a una ficha repetía las mismas consultas, y el
tiempo no estaba en BigQuery sino en el cliente y en el armado de las filas
(≈ 1 s por consulta). La medición publicada no cambia entre visitas, así que
repetirlas no aporta nada.

`PanelStoreEnCache` envuelve un store y devuelve lo mismo que él; solo cambia
CUÁNDO se consulta:

* **Vigencia.** Cada respuesta vale `SEGUNDOS_DE_CACHE` (300 s por defecto,
  `PANEL_CACHE_SEGUNDOS`; `0` apaga la caché; producción la fija en 3600 en
  su manifiesto). El store envuelto recibe la misma
  vigencia para lo que guarda adentro (`fijar_vigencia`), así que un cambio
  en las tablas tarda como máximo dos vigencias en verse (una respuesta
  armada justo antes de que venza lo de adentro vale una vigencia más);
  reiniciar el servicio lo muestra ya.
  El tope de memoria lo ponen `ENTRADAS_MAXIMAS` y `ENTRADAS_POR_URL`, no la
  vigencia: una entrada vencida sigue ocupando su lugar hasta que se vuelve
  a pedir o la desaloja el LRU.
* **La clave nombra la medición.** Lleva la huella entera del store (corrida,
  versión del identificador de marcas, escenario de pesos, dimensión, fórmula,
  umbral de confianza, supresiones) y el extractor:
  todo lo que cambia una cifra. Dos stores con pines distintos nunca
  comparten una entrada. También lleva la lista de rubros publicados y su
  versión (`publicados.py`): publicar o despublicar renueva todo lo guardado
  sin vaciar nada.
* **Una sola consulta en vuelo por clave.** Si llegan 20 visitas a la vez con
  la caché vacía, una consulta y 19 esperas.
* **Un error no se guarda.** Quien esperaba recibe el mismo error; la
  siguiente petición vuelve a consultar.
* **La espera tiene límite.** Quien espera la consulta de otro lo hace como
  máximo `SEGUNDOS_DE_ESPERA`; después recibe un error en llano y su hilo
  queda libre. La consulta de quien la lanzó sigue (y tiene su propio
  límite en `store.SEGUNDOS_POR_CONSULTA`).
* **Tope.** Como máximo `ENTRADAS_MAXIMAS`; al llenarse sale la menos usada.
* **Copia.** Se entrega una copia: nadie puede alterar lo guardado.

Desde que el panel se lee sin sesión se guardan también la celda, las
respuestas de una pregunta y el detalle de una respuesta, en una bolsa
APARTE con su propio tope (ver `METODOS_POR_URL`): con tráfico abierto sí se
repiten, y lo que se pide con ids inventados no desaloja la grilla.
"""
from __future__ import annotations

import copy
import logging
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

from segunlaia.api.errors import ApiError

log = logging.getLogger(__name__)

#: Si BigQuery no responde al refrescar una entrada vencida de la bolsa
#: principal, se sirve la vencida (el pin no cambió: las cifras son las
#: mismas) y se vuelve a intentar pasado este plazo, no en cada petición.
SEGUNDOS_DE_REINTENTO = 30.0

#: Cuánto vale una respuesta guardada.
SEGUNDOS_DE_CACHE = 300.0
#: Cuántas respuestas guarda como máximo.
ENTRADAS_MAXIMAS = 8192
# Era 512, y una ficha ocupa ~12 entradas: con 443 filas por pin, un
# rastreador que recorre las fichas desalojaba la grilla. Medido el
# 2026-11-24 contra la corrida beta: una entrada del índice pesa entre 0,1 y
# 6 KB (la grilla, 123 KB, es una sola), y 4096 entradas con la mezcla de
# una ficha suman ~19 MB de RSS (8192, ~40 MB: 12 × 443 con margen).
# `extraccion_de_marca` hoy viene vacía en
# el pin; con extracción completa una marca pesaría más, y son a lo sumo
# 443.
#: Cuánto espera una petición la consulta que lanzó otra. Un método del
#: store hace hasta dos consultas seguidas (`extraccion_de_marca`), cada una
#: con su límite de 30 s (`store.SEGUNDOS_POR_CONSULTA`); esto es eso más un
#: margen para armar las filas.
SEGUNDOS_DE_ESPERA = 75.0
#: Lo que recibe quien esperó sin resultado.
TEXTO_ESPERA_AGOTADA = (
    "Los datos tardaron demasiado en llegar. Intenta de nuevo en unos minutos.")

#: Los métodos del store que se guardan: lo que leen la portada y la ficha.
METODOS_EN_CACHE = (
    "ranking", "categorias", "marca", "categorias_de_marca", "superficies",
    "apertura_por_reactivo", "promedio_de_categoria",
    "conteo_de_recomendacion", "conteo_de_confiabilidad", "extraccion_de_marca",
    "validar_escenario", "validar_invariante_de_menciones",
)

#: Lo que se pide con argumentos abiertos de la URL (con el panel sin
#: sesión): «Las respuestas de la IA», la celda, el modal. Sin guardarlo,
#: cada visita a una respuesta era una consulta de ~100 MB.
#:
#: **Va en un LRU APARTE, con su propio tope** (`ENTRADAS_POR_URL`): un
#: anónimo que pide cientos de ids inventados solo desaloja a otros de esta
#: misma bolsa, nunca la grilla, las fichas ni el ranking (auditoría del
#: #491). Medido el 2026-11-24: lo más pesado (AI Mode con su crudo) son
#: ~60 KB por entrada; 512 de esas suman ~70 MB de RSS, así que 256 quedan
#: en unos 35 MB.
METODOS_POR_URL = (
    "catalogo_de_respuestas", "respuestas_de_marca", "respuestas_de_celda",
    "clases_de_mencion",
    "preguntas_de_conviene", "respuesta_por_id",
    # La clave sale de `?marcas=` de /cartera: combinaciones abiertas.
    "promedio_de_marcas",
)
#: Cuántas entradas guarda la bolsa de `METODOS_POR_URL`.
ENTRADAS_POR_URL = 256
#: Los que NO guardan un resultado vacío: `respuesta_por_id` con un id que
#: no existe devuelve `None`, y guardarlo llenaría la bolsa con basura.
NO_GUARDAN_VACIO = frozenset({"respuesta_por_id"})

#: Atributos del store que, además de la huella, cambian lo que devuelve.
_ATRIBUTOS_DEL_PIN = (
    "extractor_version", "categorias_listadas",
    "categorias_publicadas", "publicacion_version")


def segundos_del_entorno(env) -> float:
    """`PANEL_CACHE_SEGUNDOS` o el valor por defecto; un valor ilegible o
    negativo cae al defecto (la caché es una optimización, no puede tumbar el
    arranque)."""
    crudo = (env.get("PANEL_CACHE_SEGUNDOS") or "").strip()
    if not crudo:
        return SEGUNDOS_DE_CACHE
    try:
        valor = float(crudo)
    except ValueError:
        return SEGUNDOS_DE_CACHE
    return valor if valor >= 0 else SEGUNDOS_DE_CACHE


class _EnVuelo:
    __slots__ = ("listo", "valor", "error")

    def __init__(self) -> None:
        self.listo = threading.Event()
        self.valor: Any = None
        self.error: BaseException | None = None


class PanelStoreEnCache:
    def __init__(self, store: Any, *, segundos: float = SEGUNDOS_DE_CACHE,
                 entradas_maximas: int = ENTRADAS_MAXIMAS,
                 reloj: Callable[[], float] = time.monotonic,
                 segundos_de_espera: float = SEGUNDOS_DE_ESPERA,
                 entradas_por_url: int = ENTRADAS_POR_URL) -> None:
        self._store = store
        self._espera = segundos_de_espera
        self._segundos = segundos
        self._maximo = entradas_maximas
        self._maximo_url = entradas_por_url
        self._reloj = reloj
        self._candado = threading.Lock()
        self._guardado: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._guardado_url: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._en_vuelo: dict[Any, _EnVuelo] = {}
        # Lo que el store guarda adentro vence con la misma vigencia y el
        # mismo reloj que esta caché.
        fijar = getattr(store, "fijar_vigencia", None)
        if callable(fijar):
            fijar(segundos, reloj)

    # Todo lo que no se guarda (huella, categorias_listadas, respuesta_por_id…)
    # es del store de adentro.
    def __getattr__(self, nombre: str) -> Any:
        if nombre.startswith("__") or nombre in {
                "_store", "_segundos", "_maximo", "_reloj", "_candado",
                "_guardado", "_en_vuelo", "_maximo_url", "_guardado_url",
                "_espera"}:
            raise AttributeError(nombre)
        destino = getattr(self._store, nombre)
        if (nombre in METODOS_EN_CACHE or nombre in METODOS_POR_URL) and self._segundos > 0:
            return lambda *a, **k: self._con_cache(nombre, destino, a, k)
        return destino

    @property
    def tamano(self) -> int:
        with self._candado:
            return len(self._guardado) + len(self._guardado_url)

    @property
    def tamano_por_url(self) -> int:
        with self._candado:
            return len(self._guardado_url)

    def _pin(self) -> tuple:
        huella = getattr(self._store, "huella", {}) or {}
        pin = tuple(sorted((k, repr(v)) for k, v in huella.items()))
        extra = tuple((n, repr(getattr(self._store, n, None)))
                      for n in _ATRIBUTOS_DEL_PIN)
        return pin + extra

    def _con_cache(self, nombre: str, destino: Callable, a: tuple,
                   k: dict) -> Any:
        clave = (self._pin(), nombre, a, tuple(sorted(k.items())))
        por_url = nombre in METODOS_POR_URL
        bolsa = self._guardado_url if por_url else self._guardado
        maximo = self._maximo_url if por_url else self._maximo
        with self._candado:
            ahora = self._reloj()
            hay = bolsa.get(clave)
            if hay is not None and ahora - hay[0] < self._segundos:
                bolsa.move_to_end(clave)
                return copy.deepcopy(hay[1])
            # La vencida se guarda como respaldo por si el refresco falla
            # (solo en la bolsa principal: ver `SEGUNDOS_DE_REINTENTO`).
            vencida = hay if (hay is not None and not por_url) else None
            if hay is not None:
                del bolsa[clave]
            vuelo = self._en_vuelo.get(clave)
            soy_quien_consulta = vuelo is None
            if soy_quien_consulta:
                vuelo = self._en_vuelo[clave] = _EnVuelo()
        if not soy_quien_consulta:
            if not vuelo.listo.wait(self._espera):
                raise ApiError("internal", TEXTO_ESPERA_AGOTADA)
            if vuelo.error is not None:
                raise vuelo.error
            return copy.deepcopy(vuelo.valor)
        try:
            valor = destino(*a, **k)
        except Exception as exc:
            if vencida is None:
                vuelo.error = exc
                with self._candado:
                    del self._en_vuelo[clave]
                vuelo.listo.set()
                raise
            log.warning("%s: el refresco falló (%s: %s); se sirve la entrada "
                        "vencida y se reintenta en %.0f s", nombre,
                        type(exc).__name__, exc, SEGUNDOS_DE_REINTENTO)
            vuelo.valor = vencida[1]
            with self._candado:
                # Vale como recién guardada hasta el reintento.
                bolsa[clave] = (self._reloj() - self._segundos
                                + SEGUNDOS_DE_REINTENTO, vencida[1])
                del self._en_vuelo[clave]
            vuelo.listo.set()
            return copy.deepcopy(vencida[1])
        except BaseException as exc:
            vuelo.error = exc
            with self._candado:
                del self._en_vuelo[clave]
            vuelo.listo.set()
            raise
        vuelo.valor = valor
        with self._candado:
            if not (nombre in NO_GUARDAN_VACIO and not valor):
                bolsa[clave] = (self._reloj(), valor)
                while len(bolsa) > maximo:
                    bolsa.popitem(last=False)
            del self._en_vuelo[clave]
        vuelo.listo.set()
        return copy.deepcopy(valor)
