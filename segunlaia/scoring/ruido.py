"""Detector de ruido de las respuestas de Copilot (`copilot-ruido-v1`).

Variante E de la limpieza de Copilot. La función es
**pura** y **no modifica** `answer_text`: devuelve *intervalos* `(ini, fin, tipo)`
sobre el texto crudo. Quien los consume (el matcher en `alias-v5`, el renderer)
los enmascara con espacios, uno por carácter, igual que ya se hace con las URL;
así `pos_char` sigue siendo un offset válido sobre el crudo.

Qué es ruido, en dos familias:

1. **Tarjetas de cita.** Copilot pega, a continuación del texto citado, una
   tarjeta `ETIQUETA[+N]ETIQUETA. TÍTULO` (la etiqueta es el dominio o el
   nombre del sitio, repetida; `+N` cuenta citas extra). El `TÍTULO` es
   literalmente un `sources[].title` de la misma fila: por eso no hay que
   adivinar con heurísticas de texto. Tipo `tarjeta`.
2. **Widget de mapa.** (a) Líneas exactas de plantilla (`Use Ctrl + scroll…`,
   `© AAAA TomTom…`, `[Directions](https://www.bing.com/maps/directions…`):
   tipo `widget_plantilla`. (b) El «hueco» que el widget deja en medio de una
   fila de tabla (la fila queda incompleta y, tras líneas con `TomTom`, sigue
   otra fila): tipo `widget_hueco`.

Lo que esta función NO hace, a propósito (propuesta § 1, «lo que no se limpia
con seguridad»): no toca títulos ausentes o truncados en `sources[]`; no toca
nombres de lugar en prosa que preceden a un título sin `. `; no reconstruye las
filas de tabla (eso es reescribir texto, no enmascarar). Los residuos se
señalan en `ResultadoRuido.tarjetas_sin_resolver`.

No está conectada al matcher: eso es `alias-v5` (pieza E2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Versión de la regla. Cambiarla (aunque sea un carácter del patrón) obliga a
#: subir el rótulo; el consumidor la incorpora a su `matcher_version`.
VERSION = "copilot-ruido-v1"

TIPO_TARJETA = "tarjeta"
TIPO_WIDGET_PLANTILLA = "widget_plantilla"
TIPO_WIDGET_HUECO = "widget_hueco"

#: Un título más corto que esto no se busca en el texto: demasiado ambiguo.
TITULO_MIN = 8
#: Largo máximo de la etiqueta duplicada (`X+NX`).
ETIQUETA_MAX = 80
#: Largo mínimo de la etiqueta duplicada.
ETIQUETA_MIN = 3
#: Ventana hacia atrás para buscar la etiqueta duplicada.
_VENTANA = 160
#: Separación máxima, en caracteres, entre dos tarjetas encadenadas.
ENCADENADA_MAX = 40
#: Máximo de líneas que puede medir un hueco de widget dentro de una tabla.
HUECO_MAX_LINEAS = 80

Intervalo = tuple[int, int, str]

_PLANTILLA = re.compile(
    r"^[ \t]*(?:Use Ctrl \+ scroll to zoom the map"
    r"|Use two fingers to move the map"
    r"|© \d{4} TomTom.*"
    r"|\[Directions\]\(https://www\.bing\.com/maps/directions.*)[ \t]*$"
)
_SEPARADOR_TABLA = re.compile(r"^\s*\|[\s|:\-]+\|?\s*$")
_CELDA = re.compile(r"(?<!\\)\|")
_PIPE_FINAL = re.compile(r"\|[ \t]*$")
_CIERRE_CELDA = re.compile(r"[ \t]*(?:\||\n|$)")


@dataclass(frozen=True)
class ResultadoRuido:
    """Intervalos de ruido y residuos señalados.

    `tarjetas_sin_resolver`: apariciones de un título de `sources[]` precedido
    por `. ` para las que no se encontró etiqueta duplicada ni tarjeta previa
    con la que encadenar. No se enmascaran (no hay dónde abrir el borrado); se
    reportan para medir la cobertura de la regla.
    """

    version: str
    intervalos: list[Intervalo]
    tarjetas_sin_resolver: list[tuple[int, int]]


# --------------------------------------------------------------------------
# Tarjetas de cita
# --------------------------------------------------------------------------

def _titulos(sources: list[dict] | None) -> list[str]:
    vistos: set[str] = set()
    for s in sources or []:
        t = s.get("title") if isinstance(s, dict) else None
        if isinstance(t, str) and len(t) >= TITULO_MIN:
            vistos.add(t)
    # Más largos primero: ante dos títulos que comparten comienzo, el largo
    # gana el desempate de abajo.
    return sorted(vistos, key=len, reverse=True)


def _apariciones(texto: str, titulos: list[str]) -> list[tuple[int, int]]:
    """Apariciones de los títulos, sin solapes. Ante solape gana la que
    empieza antes; con igual comienzo, la más larga."""
    spans: list[tuple[int, int]] = []
    for ti in titulos:
        i = texto.find(ti)
        while i >= 0:
            spans.append((i, i + len(ti)))
            i = texto.find(ti, i + 1)
    spans.sort(key=lambda s: (s[0], -s[1]))
    limpias: list[tuple[int, int]] = []
    ultimo = -1
    for a, b in spans:
        if a >= ultimo:
            limpias.append((a, b))
            ultimo = b
    return limpias


def _etiqueta_duplicada(texto: str, fin: int) -> int | None:
    """Inicio de la etiqueta duplicada `X(+N)?X` que termina justo en `fin`
    (la más larga, `ETIQUETA_MIN <= len(X) <= ETIQUETA_MAX`), o None."""
    seg = texto[max(0, fin - _VENTANA):fin]
    for largo in range(min(ETIQUETA_MAX, len(seg)), ETIQUETA_MIN - 1, -1):
        x = seg[-largo:]
        previo = seg[:-largo]
        m = re.search(re.escape(x) + r"(?:\+\d+)?$", previo)
        if m:
            return fin - largo - (len(previo) - m.start())
    return None


def _tarjetas(texto: str, titulos: list[str]):
    """(spans de tarjeta, residuos). Cada span va de la etiqueta al fin del título."""
    tarjetas: list[tuple[int, int]] = []
    sin_resolver: list[tuple[int, int]] = []
    previo_fin: int | None = None
    for a, b in _apariciones(texto, titulos):
        if texto[a - 2:a] != ". ":
            continue  # nombre de lugar en prosa: no es tarjeta
        fin_etiqueta = a - 2
        inicio = _etiqueta_duplicada(texto, fin_etiqueta)
        if inicio is not None and (previo_fin is None or inicio >= previo_fin):
            span = (inicio, b)
        elif (previo_fin is not None and previo_fin < fin_etiqueta
              and fin_etiqueta - previo_fin <= ENCADENADA_MAX
              and not re.search(r"[|\n]", texto[previo_fin:fin_etiqueta])):
            span = (previo_fin, b)
        else:
            sin_resolver.append((a, b))
            span = None
        previo_fin = b
        if span:
            tarjetas.append(span)
    return tarjetas, sin_resolver


def _con_pipe_de_apertura(texto: str, a: int, b: int) -> int:
    """Si la tarjeta ocupaba una celda entera (`| tarjeta |`), el inicio se
    corre al `|` de apertura."""
    ventana_ini = max(0, a - 4)
    m = _PIPE_FINAL.search(texto[ventana_ini:a])
    if m and _CIERRE_CELDA.match(texto, b):
        ini = ventana_ini + m.start()
        if a - ini <= 3:
            return ini
    return a


# --------------------------------------------------------------------------
# Widget de mapa
# --------------------------------------------------------------------------

def _ncols(linea: str) -> int:
    s = linea.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return len(_CELDA.split(s))


def _widget(texto: str) -> list[Intervalo]:
    lineas = texto.split("\n")
    offs: list[int] = []
    pos = 0
    for ln in lineas:
        offs.append(pos)
        pos += len(ln) + 1

    def es_fila(k: int) -> bool:
        return lineas[k].lstrip().startswith("|")

    out: list[Intervalo] = []
    h: int | None = None
    i = 0
    while i < len(lineas):
        ln = lineas[i]
        if es_fila(i):
            if h is None:
                h = _ncols(ln)
            cols = _ncols(ln)
            if cols < h and not _SEPARADOR_TABLA.match(ln):
                # Fila incompleta: ¿la continúa otra fila tras un hueco con TomTom?
                while cols < h:
                    j = i + 1
                    while j < len(lineas) and not es_fila(j) and j - i < HUECO_MAX_LINEAS:
                        j += 1
                    hueco = lineas[i + 1:j]
                    if j < len(lineas) and es_fila(j) and "TomTom" in "\n".join(hueco):
                        out.append((offs[i + 1], offs[j - 1] + len(lineas[j - 1]),
                                    TIPO_WIDGET_HUECO))
                        cols += _ncols(lineas[j])
                        i = j
                    else:
                        break
            i += 1
            continue
        if ln.strip() == "" and not (i + 1 < len(lineas) and es_fila(i + 1)):
            h = None
        if _PLANTILLA.match(ln):
            out.append((offs[i], offs[i] + len(ln), TIPO_WIDGET_PLANTILLA))
        i += 1
    return out


# --------------------------------------------------------------------------
# API pública
# --------------------------------------------------------------------------

def _normalizar(intervalos: list[Intervalo]) -> list[Intervalo]:
    """Ordena y funde los que se tocan o solapan; el tipo es el del primero."""
    out: list[Intervalo] = []
    for a, b, t in sorted(i for i in intervalos if i[1] > i[0]):
        if out and a <= out[-1][1]:
            pa, pb, pt = out[-1]
            out[-1] = (pa, max(pb, b), pt)
        else:
            out.append((a, b, t))
    return out


def analizar_ruido(answer_text: str | None,
                   sources: list[dict] | None) -> ResultadoRuido:
    """Intervalos de ruido y residuos de una respuesta de Copilot."""
    texto = answer_text or ""
    tarjetas, sin_resolver = _tarjetas(texto, _titulos(sources))
    intervalos: list[Intervalo] = []
    for a, b in tarjetas:
        intervalos.append((_con_pipe_de_apertura(texto, a, b), b, TIPO_TARJETA))
    intervalos.extend(_widget(texto))
    return ResultadoRuido(VERSION, _normalizar(intervalos), sin_resolver)


def ruido_copilot(answer_text: str | None,
                  sources: list[dict] | None) -> list[Intervalo]:
    """Intervalos `(ini, fin, tipo)` de ruido sobre `answer_text` crudo,
    ordenados y sin solapes. `fin` es exclusivo. `sources` es la lista C1
    (cada elemento con `title`)."""
    return analizar_ruido(answer_text, sources).intervalos


def enmascarar_ruido(texto: str, intervalos: list[Intervalo]) -> str:
    """Reemplaza los intervalos por espacios, **uno por carácter** (los saltos
    de línea se conservan). Preserva el largo, igual que `enmascarar_urls`."""
    chars = list(texto)
    for a, b, _ in intervalos:
        for k in range(a, b):
            if chars[k] != "\n":
                chars[k] = " "
    return "".join(chars)
