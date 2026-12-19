"""Reparación de mojibake en lo que devuelve el extractor (C19).

El modelo emite a veces UTF-8 leído como cp1250 («operaciĂłn»), latin-2 o
cp1256 («cayأ³»): ~0,4 % de los ítems de la corrida beta-v1-20261119. El texto
de origen (`answer_text`) nunca viene roto; el daño nace en la salida del
modelo. Esta función revierte la secuencia SOLO si todo decodifica como UTF-8
válido y no queda residuo; si falta un byte (la «í» sin su U+00AD) no adivina.

Es la misma función que usó `reparar_mojibake.py` sobre las tablas.
"""
from __future__ import annotations

import itertools
import re

#: Columnas de texto de un ítem que pueden venir rotas.
CAMPOS = ("valor", "cita", "tema_libre", "clave", "sujeto_nombre", "monto",
          "organismo", "campo")

# Bytes líder UTF-8 que en cp1250 se ven como Â Ă Ä Ĺ (2 bytes) y â (3 bytes: "â€™").
LIDERES = set("ÂĂÄĹâأآ")  # أ آ: C3/C2 leídos como cp1256
DETECTA = re.compile(r"[ĂĹأآ]|Â[^\sa-zA-Z]|Ä[^\sa-zA-Z]|â€")


# Codificaciones con que el texto se pudo leer mal, en orden de prueba. Dentro de un
# mismo texto conviven (cp1250 + latin-2 + cp1252), así que se prueba por carácter.
CODIFICACIONES = ("cp1250", "iso-8859-2", "cp1252", "cp1256")
# Rumano con coma (U+0218..021B): no está en ninguna de las tres; ocupa el byte de la
# cedilla (Ş ş Ţ ţ) en cp1250/latin-2, así que corresponde al mismo byte.
EXTRA = {"\u0218": 0xAA, "\u0219": 0xBA, "\u021A": 0xDE, "\u021B": 0xFE}


ESPANOL = set("áéíóúüñÁÉÍÓÚÜÑ¿¡«»ºª°·–—…‘’“”€•")


def _bytes(c):
    """Bytes posibles de `c` en las codificaciones de prueba, sin repetir y en ese orden
    (un mismo carácter puede ser bytes distintos: Ą es A5 en cp1250 y A1 en latin-2)."""
    out = [EXTRA[c]] if c in EXTRA else []
    for enc in CODIFICACIONES:
        try:
            x = c.encode(enc)[0]
        except UnicodeEncodeError:
            continue
        if x not in out:
            out.append(x)
    return out


def _decodificar(b, cont):
    """Combinación de bytes que decodifica como UTF-8; entre varias válidas, la que da
    un carácter del español. None si no hay."""
    validas = []
    for combo in itertools.product(*cont):
        if not all(0x80 <= x <= 0xBF for x in combo):
            continue
        try:
            validas.append(bytes([b, *combo]).decode("utf-8"))
        except UnicodeDecodeError:
            pass
    esp = [v for v in validas if all(ch in ESPANOL for ch in v)]
    if esp:
        return esp[0]
    return validas[0] if len(set(validas)) == 1 else None


def reparar(s):
    """(texto reparado, ok). ok=False si quedó una secuencia dañada sin recuperar."""
    out, i, ok = [], 0, True
    while i < len(s):
        c = s[i]
        bl = _bytes(c) if c in LIDERES else []
        bl = [x for x in bl if 0xC2 <= x <= 0xF4]
        if bl:
            b = bl[0]
            n = 1 if b < 0xE0 else 2 if b < 0xF0 else 3
            cont = [_bytes(x) for x in s[i + 1:i + 1 + n]]
            if len(cont) == n and all(cont):
                dec = _decodificar(b, cont)
                if dec is not None:
                    out.append(dec)
                    i += 1 + n
                    continue
            if c in "ĂĹ":
                ok = False
        out.append(c)
        i += 1
    res = "".join(out)
    return res, ok and not DETECTA.search(res)


def reparar_item(it: dict) -> tuple[dict, str | None]:
    """`(ítem reparado, motivo)`. `motivo` es None si no había daño o se
    recuperó todo; si algún campo no se recupera, el motivo lo nombra y el
    llamador descarta el ítem (no se escribe texto roto)."""
    out = dict(it)
    for c in CAMPOS:
        v = it.get(c)
        if isinstance(v, str) and DETECTA.search(v):
            r, ok = reparar(v)
            if not ok:
                return it, f"mojibake irrecuperable en {c}"
            out[c] = r
    return out, None
