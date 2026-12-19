r"""Verificación de que una cita aparece en el texto de la respuesta (C19).

La hace el código, nunca el modelo: el modelo devuelve el texto que cita y
aquí se busca. Tres resultados:

* ``exacta``: la cita aparece tal cual.
* ``normalizada``: aparece al ignorar marcas de formato (``*``, ``_``, `` ` ``,
  ``#``), barras de escape del markdown (``\(``), espacios repetidos,
  comillas tipográficas y mayúsculas. Se guarda el tramo ORIGINAL del texto,
  con su formato, para que
  ``answer_text[pos_char-1 : pos_char-1+largo] == cita`` siga siendo cierto.
* ``no_encontrada``: no aparece. Cuenta como invención.

Antes de buscar, la cita del modelo se limpia de artefactos de su propia
salida que no son contenido: secuencias de escape escritas como texto
(``\u00f3`` por «ó», ``\n``), puntos suspensivos en los bordes y marcas
pegadas al final (``</cita>``, ``]}``).

`VERSION` nombra estas reglas y viaja en cada fila verificada
(`extraccion_items.verificador_version`): una verificación hecha con otras
reglas no se mezcla en silencio con esta. Las filas sin versión se
verificaron con las reglas `cv1` (sin escapes, sin mayúsculas, sin marcas
finales).

Solo biblioteca estándar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

VERSION = "cv2"

EXACTA = "exacta"
NORMALIZADA = "normalizada"
NO_ENCONTRADA = "no_encontrada"

_FORMATO = frozenset("*_`#")
_COMILLAS = {"“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
             "‘": "'", "’": "'", "‚": "'"}
_ELIPSIS = ("...", "…")
_ESCAPE_UNICODE = re.compile(r"\\u([0-9a-fA-F]{4})")
_ESCAPE_SIMPLE = {"\\n": " ", "\\t": " ", '\\"': '"', "\\/": "/"}
#: Etiqueta pegada al final de la cita (``</cita>``, ``</_>``, ``</br>``).
_ETIQUETA_FINAL = re.compile(r"</?[A-Za-z_][A-Za-z0-9_]*\s*/?>\s*$|</_>\s*$")


@dataclass(frozen=True)
class Verificacion:
    cita: str            # tramo literal del texto (o la del modelo si no se encontró)
    pos_char: int | None  # 1-based
    largo: int | None
    verificacion: str


def _normalizar(texto: str) -> tuple[str, list[int]]:
    """Texto normalizado y, para cada carácter suyo, el índice del original.

    Quita marcas de formato y barras de escape, colapsa espacios en uno,
    unifica comillas y pasa a minúsculas (carácter por carácter, para que el
    mapa al original siga siendo uno a uno).
    """
    out: list[str] = []
    idx: list[int] = []
    previo_espacio = True  # recorta espacios al inicio
    n = len(texto)
    for i, ch in enumerate(texto):
        if ch in _FORMATO:
            continue
        if ch == "\\" and i + 1 < n and texto[i + 1] in _ESCAPABLES:
            continue  # barra de escape del markdown: «\(» es «(»
        ch = _COMILLAS.get(ch, ch)
        bajo = ch.lower()
        if len(bajo) == 1:
            ch = bajo
        if ch.isspace():
            if previo_espacio:
                continue
            ch = " "
            previo_espacio = True
        else:
            previo_espacio = False
        out.append(ch)
        idx.append(i)
    while out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


_ESCAPABLES = frozenset("\\`*_{}[]()#+-.!|<>~$'\"")


def _desescapar(c: str) -> str:
    """Secuencias de escape que el modelo escribió como texto."""
    c = _ESCAPE_UNICODE.sub(lambda m: chr(int(m.group(1), 16)), c)
    for k, v in _ESCAPE_SIMPLE.items():
        c = c.replace(k, v)
    return c


def _sin_elipsis(c: str) -> str:
    c = c.strip()
    cambio = True
    while cambio:
        cambio = False
        for e in _ELIPSIS:
            if c.startswith(e):
                c, cambio = c[len(e):].strip(), True
            if c.endswith(e):
                c, cambio = c[: -len(e)].strip(), True
    return c


def _sin_cola(c: str) -> str:
    """Quita lo que el modelo dejó pegado al final y no es del texto:
    etiquetas, llaves, barras, comas y un corchete de cierre sin su apertura."""
    cambio = True
    while cambio and c:
        cambio = False
        m = _ETIQUETA_FINAL.search(c)
        if m:
            c, cambio = c[:m.start()].rstrip(), True
        elif c[-1] in "{}\\,":
            c, cambio = c[:-1].rstrip(), True
        elif c[-1] == "]" and c.count("]") > c.count("["):
            c, cambio = c[:-1].rstrip(), True
    return c


def _candidatas(cita_modelo: str) -> list[str]:
    """La cita tal cual (sin elipsis) y, si difiere, limpia de artefactos."""
    tal_cual = _sin_elipsis(cita_modelo or "")
    limpia = _sin_elipsis(_sin_cola(_desescapar(tal_cual)))
    return [c for c in dict.fromkeys((tal_cual, limpia)) if c]


def verificar(answer_text: str, cita_modelo: str) -> Verificacion:
    """Busca `cita_modelo` en `answer_text`; con dos apariciones, la primera.

    Orden: la cita tal cual, exacta; la cita limpia de artefactos, exacta;
    después cada una normalizada."""
    candidatas = _candidatas(cita_modelo)
    if not candidatas:
        return Verificacion(cita_modelo or "", None, None, NO_ENCONTRADA)
    for cita in candidatas:
        i = answer_text.find(cita)
        if i >= 0:
            return Verificacion(cita, i + 1, len(cita), EXACTA)
    norm_texto, mapa = _normalizar(answer_text)
    for cita in candidatas:
        norm_cita, _ = _normalizar(cita)
        if norm_cita:
            j = norm_texto.find(norm_cita)
            if j >= 0:
                ini = mapa[j]
                fin = mapa[j + len(norm_cita) - 1] + 1
                tramo = answer_text[ini:fin]
                return Verificacion(tramo, ini + 1, len(tramo), NORMALIZADA)
    return Verificacion(cita_modelo, None, None, NO_ENCONTRADA)
