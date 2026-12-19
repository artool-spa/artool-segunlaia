"""El encabezado de cada tarjeta de lugar de Google AI Mode.

Google AI Mode responde a veces con tarjetas de lugar (foto, nombre,
botones). El proveedor no entrega el nombre: en `answer_text` la tarjeta es
`Llamar[Cómo llegar](…)[Sitio web](…)` más la descripción, y el link «Sitio
web» es un redirector de Google. El link real solo está en `raw_item`.

`markdown.py` dibuja esas líneas como tarjetas; este módulo dice qué
**encabezado** lleva cada una, en este orden:

1. la marca del panel que el matcher atribuye al link «Sitio web»;
2. si no es de ninguna marca medida, el nombre del lugar en Google Maps
   (`segunlaia/lugares_ai_mode.py`, por el `data_id` del link «Cómo
   llegar»), que es solo para mostrar;
3. el dominio del link «Sitio web»;
4. `ROTULO_SIN_NOMBRE`.

Un lugar de Maps fuera de Chile lleva además una nota al pie, gane o no su
nombre. Y con el mismo pin, el bloque de fuentes del final no se muestra
(`corte`).

El resaltado no depende de esto: sale de la fila del matcher (`pos_char`).

Para la marca usa la regla del matcher tal cual, no una copia: `ai_mode.tarjetas` alinea las tarjetas del texto con las del crudo y
`ai_mode.CatalogoDominios` atribuye el link a una marca, con el catálogo
recortado a las marcas del panel (lo mismo que hace `MatcherAlias` con su
universo).

**Solo con un pin que lee tarjetas** (`ConfigMatcher.ai_mode_fuentes`, desde
`alias-v10`). Con uno que no las lee, ninguna tarjeta lleva nombre, tampoco
el de Maps. No es un
detalle de costo sino de coherencia: con `alias-v9` la tarjeta de una marca
no es una mención suya, y la misma pantalla diría «Esta respuesta no nombra a
Clínica Universidad de los Andes» encima de una tarjeta titulada así (la
respuesta `5e19099f…`, pregunta 1.1 de clínicas, es exactamente ese caso).

**Por qué lee el crudo y no la tabla de menciones.** `menciones` guarda UNA
fila por marca y respuesta, la de su primera aparición. Medido sobre las 32
respuestas de AI Mode con tarjetas de la corrida Alpha: de 95 tarjetas que el
catálogo atribuye, 26 no son la primera aparición de su marca (cinco tarjetas
de Mallplaza en una respuesta, o la marca nombrada antes en el texto) y
quedarían sin nombre.

**Costo.** `raw_item` no se proyecta en ninguna consulta por pantalla. Se lee
UNA vez por proceso, solo con el pin que lee tarjetas y solo cuando una
respuesta de AI Mode trae alguna (`BigQueryPanelStore.crudos_de_tarjetas`):
≈ 270 MB procesados, 32 filas, ~2 s (medido en la corrida Alpha). Lo que se guarda es el link de cada tarjeta, no el crudo.
Si la lectura falla, las tarjetas salen sin nombre y la siguiente respuesta
vuelve a intentar: un error no se guarda.
"""
from __future__ import annotations

import logging
import re
import threading

from segunlaia.api.panel import vocabulario
from segunlaia.api.panel.markdown import ROTULO_SIN_NOMBRE  # noqa: F401
from segunlaia.api.panel.markdown import Encabezado
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring import menciones as MEN

log = logging.getLogger(__name__)

#: El link «Cómo llegar» al comienzo de la línea de la tarjeta (tras el
#: «Llamar» opcional), con el que se busca el lugar en Google Maps.
_COMO_LLEGAR = re.compile(r"(?:Llamar)?\[Cómo llegar\]\(([^)\s]*)\)")

try:
    # El contrato del frente de datos: los nombres de Google Maps de las
    # tarjetas, solo para mostrarlos. Si el módulo no está, ninguna tarjeta
    # lleva nombre de Maps y las demás fuentes siguen.
    from segunlaia import lugares_ai_mode as _LUGARES
except ImportError:  # pragma: no cover - depende de otro PR
    _LUGARES = None


#: El país de la medición: un lugar de Maps en otro país lleva nota.
PAIS_DE_LA_MEDICION = "Chile"
#: La nota de un lugar de Maps fuera de Chile. Cuenta lo que pasó en la
#: respuesta sin decir de dónde sale el dato.
NOTA_DE_OTRO_PAIS = ("Así lo respondió {plataforma}: confundió un "
                     "establecimiento de {pais} con uno de nombre parecido "
                     "en " + PAIS_DE_LA_MEDICION + ".")


def lugar_en_maps(texto: str, a: int, b: int) -> tuple[str | None, str | None]:
    """`(nombre en Google Maps, nota)` del lugar de la tarjeta `texto[a:b]`.
    La nota existe si el lugar está fuera de Chile (`pais_de_lugar`, opcional
    en el módulo). `(None, None)` sin el módulo, sin el archivo, sin
    `data_id` o sin nombre."""
    if _LUGARES is None:
        return None, None
    m = _COMO_LLEGAR.match(texto, a, b)
    if m is None:
        return None, None
    try:
        data_id = _LUGARES.data_id_de_enlace(m.group(1))
        nombre = (_LUGARES.nombre_de_lugar(data_id) if data_id else None) or None
        pais_de = getattr(_LUGARES, "pais_de_lugar", None)
        pais = pais_de(data_id) if (nombre and pais_de) else None
    except (OSError, ValueError, LookupError):
        log.warning("no se pudo leer el nombre de Maps de una tarjeta",
                    exc_info=True)
        return None, None
    nota = None
    if nombre and pais and pais != PAIS_DE_LA_MEDICION:
        nota = NOTA_DE_OTRO_PAIS.format(
            plataforma=vocabulario.nombre_de_plataforma(AM.PLATAFORMA),
            pais=pais)
    return nombre, nota


def lee_tarjetas(matcher_version: str | None) -> bool:
    """¿El pin del matcher atribuye las tarjetas de lugar?"""
    if not matcher_version:
        return False
    try:
        return MEN.config_de_version(matcher_version).ai_mode_fuentes
    except ValueError:
        return False


class TarjetasDeLugar:
    """Los encabezados de las tarjetas de una respuesta, para `markdown.py`."""

    def __init__(self, store, jer) -> None:
        self._store = store
        self._jer = jer
        self.activo = lee_tarjetas(getattr(store, "matcher_version", None))
        self._candado = threading.Lock()
        #: `{response_id: {offset de «Sitio web»: link real}}`, o `None`
        #: mientras no se leyó.
        self._enlaces: dict[str, dict[int, str]] | None = None
        self._catalogo: AM.CatalogoDominios | None = None

    def corte(self, plataforma: str | None, texto: str | None) -> int | None:
        """Dónde termina lo que se muestra: el comienzo del bloque de fuentes
        de Google AI Mode (`ai_mode.corte_referencias`, el mismo corte del
        matcher), o `None` si se muestra entero.

        Solo con el pin que lee tarjetas: ese matcher no cuenta el bloque.
        Con uno anterior el bloque sí cuenta, y ocultarlo dejaría menciones
        sin texto donde resaltarlas. Las fuentes ya están en la lista de
        fuentes citadas."""
        if plataforma != AM.PLATAFORMA or not self.activo:
            return None
        return AM.corte_referencias(texto)

    def encabezados(self, plataforma: str | None, response_id: str | None,
                    texto: str) -> dict[int, str | Encabezado] | None:
        """`None` si la plataforma no tiene tarjetas (no se dibujan); si no,
        `{offset 0-based del comienzo de la línea de la tarjeta: encabezado}`
        de las tarjetas con nombre. Las que no están salen con
        `ROTULO_SIN_NOMBRE`.

        El encabezado, en este orden: el nombre de la marca del panel que el
        matcher atribuye al link «Sitio web»; si no es de ninguna marca
        medida, el nombre del lugar en Google Maps (por el `data_id` del link
        «Cómo llegar»); si tampoco, el dominio del link (`clinicaalemana.cl`),
        que es lo que se sabe del lugar sin inventar nada. La nota de un
        lugar fuera de Chile depende del país, no de qué nombre gana."""
        if plataforma != AM.PLATAFORMA:
            return None
        texto = texto or ""
        lineas = AM.lineas_de_tarjeta(texto)
        if not self.activo or not lineas:
            return {}
        marcas, dominios = self._por_marca(response_id, texto, lineas)
        out: dict[int, str | Encabezado] = {}
        for a, b in lineas:
            maps, nota = lugar_en_maps(texto, a, b)
            nombre = marcas.get(a) or maps or dominios.get(a)
            if nombre and nota:
                out[a] = Encabezado(nombre, nota)
            elif nombre:
                out[a] = nombre
        return out

    def _por_marca(self, response_id, texto, lineas
                   ) -> tuple[dict[int, str], dict[int, str]]:
        """`(marca, dominio)` del link «Sitio web» real, por línea."""
        enlaces = self._cargar().get(response_id or "", {})
        largo = len(AM.TEXTO_SITIO_WEB)
        marcas: dict[int, str] = {}
        dominios: dict[int, str] = {}
        for ini, enlace in enlaces.items():
            # El offset se calculó sobre el texto leído junto con el crudo;
            # si este no coincide ahí, no es el mismo texto y no se nombra.
            if texto[ini:ini + largo] != AM.TEXTO_SITIO_WEB:
                return {}, {}
            linea = next((a for a, b in lineas if a <= ini < b), None)
            if linea is None:
                continue
            marca = self._catalogo.marca_de(enlace)
            nombre = self._jer.nombre(marca) if marca else None
            if nombre:
                marcas[linea] = nombre
            if AM.host_de(enlace):
                dominios[linea] = AM.host_de(enlace)
        return marcas, dominios

    def _cargar(self) -> dict[str, dict[int, str]]:
        with self._candado:
            if self._enlaces is not None:
                return self._enlaces
            try:
                filas = self._store.crudos_de_tarjetas()
            except Exception:  # noqa: BLE001 - sin nombre, no sin respuesta
                log.exception("no se pudieron leer las tarjetas de lugar")
                return {}
            self._catalogo = AM.CatalogoDominios(
                {b: d for b, d in AM.cargar_dominios().items()
                 if self._jer.nombre(b)})
            self._enlaces = {
                f["response_id"]: {
                    t.ini: t.enlace
                    for t in AM.tarjetas(f.get("answer_text"), f.get("raw_item"))}
                for f in filas}
            return self._enlaces
