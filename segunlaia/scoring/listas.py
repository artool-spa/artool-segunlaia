"""Enumeraciones coordinadas en el texto de una respuesta — D50.

**Por qué este módulo existe aparte de `visibilidad.py`.** Visibilidad lee de
`segunlaia.menciones` (C10) y *nunca* del texto crudo, porque recalcular el
matching ahí sería tener dos verdades. D50 obliga a mirar el texto, pero
**no para encontrar marcas**: las marcas ya están materializadas y acá se
reciben como spans. Lo único que se deriva del texto es la **estructura** que
rodea a esos spans. Ninguna mención nace en este módulo; `visibilidad.py`
sigue siendo puro y recibe los grupos ya armados.

Qué es una lista, exactamente
-----------------------------
El criterio es **textual**: una enumeración coordinada
—ítems separados por comas y un «y» (o «e») final— **dentro de la misma
oración**, **sin marcador numérico entre medio**. El proxy de 150 caracteres
con el que se midió la frecuencia no es la definición; esta sí.

Operacionalmente, un tramo de texto es una enumeración si:

1. Está dentro de **una sola oración**. El corte es `.`, `;`, `:`, `!`, `?`,
   salto de línea, viñeta o barra de tabla. Un ítem de lista numerada o con
   viñetas **no** está en la misma oración que el siguiente, que es
   exactamente lo que «dentro de la misma oración» quiere decir.
2. Tiene al menos **3 ítems** (`MIN_ITEMS`): «comas **y** una y final» exige
   por lo menos una coma además de la conjunción. Un par coordinado sin coma
   («Adidas y Nike») NO entra. Es la lectura literal del criterio; el costo
   está medido y reportado, no supuesto.
3. Los separadores entre ítems son **comas**, salvo el último, que es
   **«y»** o **«e»**. Cualquier otro conector rompe la enumeración.
4. **Ningún ítem a partir del segundo** trae dígitos, un marcador ordinal
   (`1.`, `2)`, `a)`, `iii.`) ni una palabra de **orden explícito**
   (`lideró`, `seguido de`, `luego`, `encabeza`, …).

El punto 4 se aplica **del segundo ítem en adelante y no al primero**, porque
el primero arrastra el preámbulo de la oración y ahí un marcador de orden
ordena respecto de lo que vino ANTES, no entre los ítems: «Después vienen
Movistar, Claro y WOM» enumera tres marcas sin ordenarlas entre sí.

El punto 4 es el que hace el trabajo fino, y **no es decorativo**: sin él
entran tramos como «LarrainVial lideró con un 23,8 %, seguida por BTG Pactual
con 17,4 % y Banchile con 15 %», que es una enumeración coordinada perfecta
**en la que el modelo sí ordenó**. Empatarlas sería borrar información, que es
el error inverso del que D50 vino a arreglar. La regla se aplica «donde el
modelo no ordenó», y una lista con «lideró / seguida por» no es ese caso.

El **primer ítem está exento del tope de largo** porque arrastra el preámbulo
de la oración («Las principales compañías que dominan el mercado de bebidas en
Chile son CCU, Embonor, Andina, Watt's y Concha y Toro»). El tramo que se
devuelve arranca igual en la primera mención, no en el preámbulo.

Las menciones se **enmascaran antes de parsear**. Sin eso, «Concha y Toro»
aporta una conjunción y «Canal 13» un dígito, y el nombre de la marca decide
si su propia lista existe.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: Mínimo de ítems de una enumeración. 3 = al menos una coma más la
#: conjunción final, que es la lectura literal del criterio del equipo.
MIN_ITEMS = 3

#: Tope de largo de un ítem, del segundo en adelante. Guarda contra que una
#: cláusula de prosa entera se lea como ítem. El primero está exento.
MAX_ITEM = 80

#: Caracteres que cierran una oración. La barra `|` entra porque una fila de
#: tabla markdown no es una oración, y la viñeta porque un ítem de lista
#: tampoco.
_CORTE = re.compile(r"[.;:!?\n•–—|]")

#: Separador de ítems: coma, o la conjunción `y`/`e`.
_SEP = re.compile(r"\s*(,|\by\b|\be\b)\s*", re.IGNORECASE)

#: Marcador ordinal al principio de un ítem (`1.`, `2)`, `a)`, `iii.`).
_MARCADOR = re.compile(
    r"^\s*(?:\d{1,2}|[ivxlcIVXLC]{1,5}|[a-zA-Z])\s*[.)\]–-]\s")

#: Palabras que declaran un orden ENTRE LOS ÍTEMS. Si aparecen, el modelo
#: ordenó y la lista no es plana.
#:
#: **Solo formas VERBALES de liderar.** `lider\w*` también atrapaba «líderes»,
#: que es un sustantivo y no ordena nada: «las empresas líderes son A, B y C»
#: es una lista plana de manual y quedaba afuera. La distinción importa
#: porque «líder/líderes» es de las palabras más frecuentes en estas
#: respuestas.
_ORDEN = re.compile(
    r"\b(?:lidera|lideran|lider[oó]|lideraba|lideraron|liderad[oa]s?|"
    r"encabez\w*|segui[dr]\w*|sigue[n]?|luego|despu[eé]s|detr[aá]s|"
    r"primer\w*|segund\w*|tercer\w*|cuart\w*|quint\w*|[uú]ltim\w*|"
    r"respectivamente)\b", re.IGNORECASE)

#: Ruido de formato que no cambia la estructura: énfasis markdown, escapes y
#: espacios raros. Se neutraliza a espacio para que `**Entel**, **Claro** y
#: **WOM**` se lea igual que `Entel, Claro y WOM`.
_RUIDO = str.maketrans({c: " " for c in "*_`\\#   "})

#: Marcador de mención enmascarada: un carácter que no es separador, ni corte,
#: ni dígito, ni letra.
_MASCARA = "\x01"


#: **El léxico de D50 entra en la huella de la fórmula.** `ReglaLista` sólo
#: llevaba `min_items` y `max_item`, y los seis objetos de abajo mueven el
#: número tanto como ellos: el 2026-10-02 se editó `_ORDEN` para que
#: «líderes» dejara de confundirse con «lideró», y eso cambió qué respuestas
#: tienen lista — con el `formula_version` saliendo idéntico.
#:
#: Se deriva de los objetos compilados, no se escribe a mano, por la misma
#: razón que `Formula.huella`: una constante que hay que acordarse de subir
#: es el defecto que `formula.py` existe para impedir.
_PATRONES_D50 = ("_CORTE", "_SEP", "_MARCADOR", "_ORDEN", "_RUIDO", "_MASCARA")


def lexico_canonico() -> str:
    """Serialización estable de TODO lo que el detector usa para decidir.

    Incluye los flags de cada regex: `re.IGNORECASE` prendido o apagado en
    `_ORDEN` cambia qué listas existen, y el patrón se ve igual.
    """
    import json
    partes = {}
    for nombre in _PATRONES_D50:
        v = globals()[nombre]
        if isinstance(v, re.Pattern):
            partes[nombre] = [v.pattern, v.flags]
        elif isinstance(v, dict):
            # `str.maketrans` da {ord: destino}; se ordena para que no dependa
            # del orden de inserción.
            partes[nombre] = sorted((k, w) for k, w in v.items())
        else:
            partes[nombre] = v
    return json.dumps(partes, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)


def huella_lexico(largo: int = 12) -> str:
    import hashlib
    return hashlib.sha256(
        lexico_canonico().encode("utf-8")).hexdigest()[:largo]


class ErrorListas(ValueError):
    """Entrada imposible para el detector."""


@dataclass(frozen=True)
class Span:
    """Tramo `[inicio, fin)` 0-based sobre `answer_text`."""
    inicio: int
    fin: int

    def __post_init__(self) -> None:
        if self.inicio < 0 or self.fin < self.inicio:
            raise ErrorListas(f"span imposible: [{self.inicio}, {self.fin})")


def _oraciones(texto: str) -> list[tuple[int, int]]:
    tramos, ini = [], 0
    for m in _CORTE.finditer(texto):
        if m.start() > ini:
            tramos.append((ini, m.start()))
        ini = m.end()
    if ini < len(texto):
        tramos.append((ini, len(texto)))
    return tramos


def _enmascarar(texto: str, spans: list[Span]) -> str:
    buf = list(texto.translate(_RUIDO))
    n = len(buf)
    for s in spans:
        for i in range(max(s.inicio, 0), min(s.fin, n)):
            buf[i] = _MASCARA
    return "".join(buf)


def _item_valido(t: str, *, primero: bool, max_item: int) -> bool:
    limpio = t.strip()
    if not limpio:
        return False
    if primero:
        # Arrastra el preámbulo de la oración, así que **el léxico de orden
        # NO se le aplica**: ordena respecto de lo que vino ANTES, no entre
        # los ítems. «Después vienen Movistar, Claro y WOM» enumera tres
        # marcas sin ordenarlas entre sí, y «las empresas líderes son A, B y
        # C» tampoco. Lo que sí se le exige es no ser un marcador de lista
        # numerada, que sí partiría la oración.
        return not _MARCADOR.match(t)
    return (len(limpio) <= max_item
            and not _MARCADOR.match(t)
            and not any(c.isdigit() for c in limpio)
            and not _ORDEN.search(limpio))


def enumeraciones(texto: str, spans: list[Span], *,
                  min_items: int = MIN_ITEMS,
                  max_item: int = MAX_ITEM) -> list[Span]:
    """Tramos del texto que son una enumeración coordinada.

    `spans` son las menciones ya materializadas (C10), que se enmascaran. El
    tramo devuelto arranca en el **primer carácter del primer ítem que
    contiene una mención** y termina al final del último ítem.
    """
    if min_items < 2:
        raise ErrorListas(f"una enumeración necesita ≥2 ítems, pidieron {min_items}")
    if max_item < 1:
        raise ErrorListas(f"tope de ítem imposible: {max_item}")
    plano = _enmascarar(texto, spans)
    salida: list[Span] = []
    for ini, fin in _oraciones(plano):
        tramo = plano[ini:fin]
        items: list[tuple[int, int]] = []
        seps: list[str] = []
        pos = 0
        for m in _SEP.finditer(tramo):
            items.append((pos, m.start()))
            seps.append(m.group(1).lower())
            pos = m.end()
        items.append((pos, len(tramo)))
        if len(items) < min_items:
            continue
        # La enumeración termina en la conjunción: se recorta la cola que
        # vino por comas (lo que sigue al «y» ya no es parte de la lista).
        # La enumeración termina en la conjunción: se recorta la cola que
        # vino por comas (lo que sigue al «y» ya no es parte de la lista).
        # Al salir del lazo, `seps[n-2]` es «y»/«e» o `n` bajó de `min_items`:
        # por eso NO hace falta volver a chequear que el último separador sea
        # la conjunción. Lo había, y un mutante que lo borraba sobrevivía —
        # era una rama inalcanzable, no una guarda.
        n = len(items)
        while n > min_items - 1 and seps[n - 2] == ",":
            n -= 1
        if n < min_items:
            continue
        if any(s != "," for s in seps[:n - 2]):
            continue
        if not all(_item_valido(tramo[a:b], primero=(k == 0), max_item=max_item)
                   for k, (a, b) in enumerate(items[:n])):
            continue
        a0, b0 = items[0]
        arranque = a0
        if _MASCARA not in tramo[a0:b0] and n > 1:
            arranque = items[1][0]
        else:
            rel = tramo[a0:b0].find(_MASCARA)
            if rel >= 0:
                arranque = a0 + rel
        salida.append(Span(ini + arranque, ini + items[n - 1][1]))
    return salida


def grupos_de_lista(texto: str, menciones: dict[str, tuple[int, int]], *,
                    min_items: int = MIN_ITEMS, max_item: int = MAX_ITEM,
                    ) -> tuple[frozenset[str], ...]:
    """Grupos de marcas que el texto enumera juntas, sin ordenarlas.

    `menciones` es `{brand_id: (pos_char_1based, largo)}` — tal cual viajan en
    C10, donde `pos_char` es 1-based. Devuelve solo los grupos de **2 o más**
    marcas: un grupo de una no empata con nadie y no es información.

    Una marca aparece en **a lo sumo un grupo**: si cayera en dos
    enumeraciones, gana la primera, para que el resultado no dependa del orden
    de iteración.

    > Esa última guarda **no la puede matar un mutante**, y es a propósito:
    > `_oraciones` devuelve tramos disjuntos y se arma a lo sumo una
    > enumeración por oración, así que hoy dos grupos no pueden solaparse. Se
    > conserva porque el día que `enumeraciones` devuelva más de una por
    > oración, el invariante pasa a hacer falta y nadie se va a acordar.
    """
    # La validación va ANTES de construir los spans: si no, un pos_char de 0
    # explota como «span imposible: [-1, 4)», que manda a buscar el bug al
    # lugar equivocado.
    malos = sorted(b for b, (p, _) in menciones.items() if p < 1)
    if malos:
        raise ErrorListas(
            f"pos_char es 1-based y llegó un valor < 1 en {malos}: en C10 el "
            f"offset arranca en 1, así que un 0 es un dato que no existe")
    spans = [Span(p - 1, p - 1 + largo) for p, largo in menciones.values()]
    salida: list[frozenset[str]] = []
    usadas: set[str] = set()
    for tramo in enumeraciones(texto, spans, min_items=min_items,
                               max_item=max_item):
        dentro = frozenset(
            b for b, (p, _) in menciones.items()
            if b not in usadas and tramo.inicio <= p - 1 < tramo.fin)
        if len(dentro) >= 2:
            salida.append(dentro)
            usadas |= dentro
    return tuple(salida)
