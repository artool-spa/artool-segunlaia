"""Render de las respuestas de los LLM, con la mención resaltada en `pos_char`.

Resuelve de una vez los dos requisitos que chocan de frente:

1. **Cero markdown crudo en pantalla.** Las respuestas vienen llenas de
   markdown: en la categoría `banca`, 252 de 293 menciones caen en respuestas
   que contienen `**`, y 103 en respuestas con tablas `|`.
2. **La mención se resalta en `pos_char`**, que es un offset sobre el markdown
   CRUDO. Si se renderiza primero, los offsets dejan de apuntar a nada.

Por qué chocan, medido sobre las 12.411 menciones de `alias-v2` en el corpus
de Visibilidad (1.980 respuestas, reactivos 1.1 y 1.3): **4.445 menciones
están pegadas a un `**` que abre** y 3.189 a uno que cierra. El 36 % vive
adentro de una negrita. Marcar sobre el crudo y renderizar después rompería
el delimitador.

**Cómo se concilian**, medido sobre las mismas 12.411:

* `SUBSTR(answer_text, pos_char, LENGTH(mencion)) = mencion` se cumple
  **12.411 de 12.411**. Esa mitad SÍ es una invariante del dato y tiene su
  test vivo: si un repoblado corriera los offsets, el síntoma sería un
  resaltado sobre el texto **equivocado**, que no se ve.

* La otra mitad —que ninguna mención traiga un carácter de markdown
  adentro— **era** una invariante del dato y **dejó de serlo**. Desde
  `alias-v3` el matcher guarda el alias tal cual aparece en el texto, y hay
  alias que ahí vienen con un `\\-` o pegados a un `**`: `Colo\\-Colo`,
  `la **Segunda`, `grupo **Ultramar`. No va a volver a cumplirse.

**Entonces el render se hace cargo** (D-panel-2). Un resaltado cuyo tramo
contiene un delimitador sale igual como UN solo `<mark>`: la sintaxis se
consume, el elemento que abriría adentro de la mención se suprime, y la
etiqueta no se cierra en el medio. Lo que se pierde es la negrita o la
cursiva de ese tramo; lo que se gana es el resaltado.

**El límite, que es lo que no se puede aflojar:** el `<mark>` nunca cubre
más que la mención. Un resaltado corrido señala el texto equivocado y no se
nota; uno partido se nota. Por eso, cuando el tramo no se puede cubrir con
una etiqueta bien formada —cruza una celda de tabla, un borde de bloque, o
nació adentro de un elemento que cierra antes—, el render **parte** el
resaltado y lo DECLARA, y `app._resaltado_fiel` prefiere no marcar nada.

Eso no se asume: `render_con_diagnostico` lo VERIFICA en caliente y
`tests/api/panel/test_invariante_viva.py` pasa las menciones vivas enteras
por el renderer y exige el diagnóstico vacío.

**Decisión de política sobre el markdown sin cerrar** (D-panel-1): un `**` o
un `` ` `` sin pareja dentro del bloque se **descarta**, no se emite como
texto. Un renderer estándar los mostraría literales, y eso es exactamente lo
prohibido. Un `*` suelto rodeado de espacios SÍ se conserva: ahí no es
sintaxis, es un carácter (una multiplicación, una viñeta suelta), y borrarlo
sería mutilar el texto del modelo.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

from segunlaia.scoring.ai_mode import lineas_de_tarjeta

#: El encabezado de una tarjeta de lugar sin nombre reconocido. No inventa un
#: nombre ni dice por qué falta (ver `tarjetas.py`).
ROTULO_SIN_NOMBRE = "Lugar mencionado"
#: Botón de la tarjeta que llega sin link (Google no entrega el número).
_LLAMAR = "Llamar"


@dataclass(frozen=True)
class Encabezado:
    """El encabezado de una tarjeta de lugar con una nota al pie. Un `str`
    a secas es un encabezado sin nota."""

    nombre: str
    nota: str | None = None


@dataclass(frozen=True)
class Resaltado:
    """Un tramo a resaltar, en las coordenadas de `segunlaia.menciones`.

    `inicio` es `pos_char`: **1-based**, como lo guarda la tabla y como lo
    entiende `SUBSTR` de BigQuery. No se normaliza a 0-based en la frontera
    para que el valor que viaja por la API sea el mismo que está en la fila.
    """

    inicio: int
    largo: int
    etiqueta: str | None = None
    #: La clase de la mención (`clase_de_mencion`): sale como modificador
    #: `mencion-<tono>` del `<mark>`. `None` deja el resaltado de siempre.
    tono: str | None = None
    #: El `title` del `<mark>`: dice la clase con palabras, para que el color
    #: no sea la única señal.
    rotulo: str | None = None

    @property
    def fin(self) -> int:
        return self.inicio + self.largo


def abrir_mencion(r: Resaltado) -> str:
    """La etiqueta que abre el resaltado de `r`. La usan los dos dibujos de
    una respuesta (este módulo y `vista_ai_mode`), para que no difieran."""
    clase = f"mencion mencion-{r.tono}" if r.tono else "mencion"
    etq = f' data-etiqueta="{_esc(r.etiqueta)}"' if r.etiqueta else ""
    titulo = f' title="{_esc(r.rotulo)}"' if r.rotulo else ""
    return f'<mark class="{clase}"{etq}{titulo}>'


@dataclass
class Diagnostico:
    """Lo que el render no pudo hacer bien. Vacío es lo esperado.

    No es logging: es la verificación en caliente de la propiedad sobre la
    que se construyó este módulo — **cada resaltado sale como UN `<mark>`
    que cubre su tramo entero**.

    Cruzar un delimitador de markdown ya NO cae acá: desde D-panel-2 el
    render consume la sintaxis sin partir la etiqueta. Lo que cae acá es lo
    que no se puede cubrir con una etiqueta bien formada: un tramo que cruza
    una celda de tabla o un borde de bloque (`partidos`), uno que se quedó
    corto porque parte de la mención es un marcador que el bloque se comió
    (`incompletos`), uno que cayó entero adentro de sintaxis que no se
    imprime (`no_emitidos`) y uno cuyo offset no entra en el texto
    (`fuera_de_rango`).

    `incompletos` es el que importa más y el que un detector ingenuo no
    tiene: ahí sale UN solo `<mark>`, más corto, y contar emisiones lo daría
    por bueno.
    """

    partidos: list[int] = field(default_factory=list)
    incompletos: list[int] = field(default_factory=list)
    no_emitidos: list[int] = field(default_factory=list)
    fuera_de_rango: list[int] = field(default_factory=list)

    @property
    def limpio(self) -> bool:
        return not (
            self.partidos
            or self.incompletos
            or self.no_emitidos
            or self.fuera_de_rango
        )


class _Ctx:
    def __init__(self, src: str, resaltados: list[Resaltado],
                 tarjetas: dict[int, str | Encabezado] | None = None) -> None:
        self.src = src
        # Tarjetas de lugar (Google AI Mode): `{offset del comienzo de la
        # línea de la tarjeta: encabezado}`. `None` = la plataforma no tiene tarjetas y ninguna
        # línea se lee como tal.
        self.tarjetas = tarjetas
        self.lineas_de_tarjeta: dict[int, int] = (
            dict(lineas_de_tarjeta(src)) if tarjetas is not None else {})
        # Las notas al pie de los encabezados, en el orden en que se dibujan:
        # la nota k es la llamada k.
        self.notas: list[str] = []
        # A coordenadas 0-based [ini, fin) y ordenados. El orden importa:
        # `_texto` recorre los tramos en una sola pasada.
        self.tramos: list[tuple[int, int, Resaltado, int]] = []
        self.diag = Diagnostico()
        for i, r in enumerate(resaltados):
            ini, fin = r.inicio - 1, r.fin - 1
            if ini < 0 or fin > len(src) or fin <= ini:
                self.diag.fuera_de_rango.append(i)
                continue
            self.tramos.append((ini, fin, r, i))
        self.tramos.sort(key=lambda t: t[0])
        self.emisiones: dict[int, int] = {}
        # Cuántos caracteres del resaltado llegaron efectivamente a la
        # pantalla. Contar EMISIONES no alcanza: cuando el tramo se come un
        # delimitador, la sintaxis se consume y sale UN solo `<mark>` más
        # corto — un resaltado corrido, no partido, y por lo tanto invisible
        # para un detector que solo cuente veces.
        self.cubiertos: dict[int, int] = {}
        # El `<mark>` que quedó ABIERTO entre dos emisiones de texto. Es lo
        # que permite que la sintaxis consumida adentro de una mención no
        # parta el resaltado: `_texto` no cierra la etiqueta cuando el tramo
        # sigue más allá del trozo que está emitiendo, y el siguiente trozo
        # continúa adentro de la MISMA etiqueta en vez de abrir otra.
        self.abierto: int | None = None
        # Posiciones de sintaxis que `_inline` tiene que consumir en silencio
        # cuando llegue a ellas: el delimitador que CIERRA un énfasis cuyo
        # delimitador de apertura se suprimió por caer adentro de un tramo
        # (D-panel-2). Sin esto el cierre quedaría huérfano y se emparejaría
        # con el siguiente delimitador del párrafo, moviendo una negrita a
        # un lugar donde el texto no la tenía.
        self.silenciada: dict[int, int] = {}

    def rango_en(self, pos: int) -> tuple[int, int, int] | None:
        """`(ini, fin, idx)` del tramo que CONTIENE `pos`, si hay alguno.

        «Contiene» es `ini <= pos < fin`: un tramo que termina justo en
        `pos` no lo contiene, y por eso un delimitador pegado al final de
        una mención se interpreta normalmente.
        """
        for ini, fin, _r, idx in self.tramos:
            if ini <= pos < fin:
                return (ini, fin, idx)
        return None

    def consumir(self, ini: int, fin: int) -> None:
        """Acredita `src[ini:fin)` como sintaxis consumida ADENTRO del tramo.

        `cubiertos` responde «¿el `<mark>` da cuenta de la mención entera?».
        Con la sintaxis consumida, el texto que sale a pantalla es más corto
        que el tramo de la fuente: sin esta acreditación todo resaltado que
        se comiera un `**` quedaría marcado como `incompletos` para siempre,
        que es el mismo rojo de antes con otro nombre.

        Acredita SOLO la intersección con el tramo. La sintaxis que cae
        fuera no suma: lo que se mide es que cada carácter de la mención
        esté o bien dibujado adentro del `<mark>` o bien consumido como
        sintaxis, nunca que el `<mark>` haya llegado más lejos.
        """
        for t_ini, t_fin, _r, idx in self.tramos:
            a, b = max(t_ini, ini), min(t_fin, fin)
            if b > a:
                self.cubiertos[idx] = self.cubiertos.get(idx, 0) + (b - a)

    def cerrar(self) -> Diagnostico:
        for ini, fin, _r, i in self.tramos:
            veces = self.emisiones.get(i, 0)
            if veces == 0:
                self.diag.no_emitidos.append(i)
                continue
            if veces > 1:
                self.diag.partidos.append(i)
            if self.cubiertos.get(i, 0) != fin - ini:
                self.diag.incompletos.append(i)
        return self.diag


_ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def _cerrar(ctx: _Ctx) -> str:
    """Cierra el `<mark>` que haya quedado abierto. Vacío si no hay ninguno.

    Cerrar acá PARTE el resaltado —la próxima emisión abre otra etiqueta y
    el diagnóstico lo cuenta como `partidos`—, y eso es exactamente lo que
    tiene que pasar cuando el tramo no se puede cubrir con una sola
    etiqueta bien formada. Un resaltado partido se ve; uno que se derrama
    fuera de la mención señala el texto equivocado y no se ve.
    """
    if ctx.abierto is None:
        return ""
    ctx.abierto = None
    return "</mark>"


def _texto(ctx: _Ctx, ini: int, fin: int) -> str:
    """Emite el texto de `src[ini:fin)` escapado, con los `<mark>` adentro.

    **Todo el texto del documento sale por acá**, sea de un párrafo, de una
    celda de tabla, de un ítem de lista o de un encabezado. Por eso el
    resaltado no depende del tipo de bloque: no hay un camino por el que un
    texto llegue a la pantalla sin pasar por esta función.

    **La etiqueta queda abierta cuando el tramo sigue más allá de `fin`.**
    Esa es la pieza que hace que una mención con sintaxis adentro salga de
    una sola pieza: `_inline` consume el delimitador sin emitir nada y el
    trozo siguiente entra en la MISMA etiqueta. Quien necesita cerrarla
    antes —porque va a abrir o cerrar un elemento— llama a `_cerrar`.

    **El `<mark>` nunca cubre más que la mención**, y eso no depende de
    quién llame: el texto que entra se recorta a `[t_ini, t_fin)` con
    `max`/`min`, y entre dos trozos de un mismo tramo no se emite nada
    (sintaxis consumida no imprime). Si la etiqueta queda abierta es porque
    `b == fin`, así que no queda texto de este trozo por emitir después.
    """
    if fin <= ini:
        return ""
    partes: list[str] = []
    # Red de seguridad: una etiqueta abierta que no continúa en este trozo
    # se cierra antes de emitir nada. Pasa cuando el tramo cruza un borde
    # que no es sintaxis —una celda de tabla, una línea de un bloque de
    # código— y ahí el resaltado tiene que salir partido, no corrido.
    if ctx.abierto is not None:
        viva = next(
            (t for t in ctx.tramos if t[3] == ctx.abierto), None
        )
        if viva is None or not (viva[0] <= ini < viva[1]):
            partes.append(_cerrar(ctx))
    cursor = ini
    for t_ini, t_fin, r, idx in ctx.tramos:
        if t_fin <= ini or t_ini >= fin:
            continue
        a, b = max(t_ini, ini), min(t_fin, fin)
        if b <= a:
            continue
        if a > cursor:
            partes.append(_cerrar(ctx))
            partes.append(_esc(ctx.src[cursor:a]))
        if ctx.abierto == idx:
            # Viene abierta de antes: en el medio solo hubo sintaxis
            # consumida, así que el resaltado sigue siendo UNO.
            partes.append(_esc(ctx.src[a:b]))
        else:
            partes.append(_cerrar(ctx))
            partes.append(abrir_mencion(r) + _esc(ctx.src[a:b]))
            ctx.emisiones[idx] = ctx.emisiones.get(idx, 0) + 1
            ctx.abierto = idx
        ctx.cubiertos[idx] = ctx.cubiertos.get(idx, 0) + (b - a)
        if b == t_fin:
            partes.append("</mark>")
            ctx.abierto = None
        cursor = b
    if cursor < fin:
        partes.append(_cerrar(ctx))
        partes.append(_esc(ctx.src[cursor:fin]))
    return "".join(partes)


# ── Inline ────────────────────────────────────────────────────────────────

_URL = re.compile(r"https?://[^\s<>\)\]]+")
# El corchete y el paréntesis pueden venir escapados: ver `_lee_delim`.
_LINK = re.compile(
    r"\\?\[([^\]\n]*?)\\?\]\\?\((https?://[^\s\)]+|/[^\s\)]*)\\?\)"
)


def _lee_delim(src: str, i: int, fin: int) -> tuple[int, str, bool] | None:
    """Lee un delimitador de énfasis en `i`, en su forma plana o ESCAPADA.

    Dos superficies —`google_ai_mode` y `copilot`— devuelven el markdown con
    los marcadores escapados: el texto crudo trae `\\*\\*Hoy,` y no `**Hoy,`.
    Medido sobre el corpus: 15 asteriscos escapados en una sola respuesta de
    `google_ai_mode`, y una de `copilot` que ARRANCA con `\\*\\*`.

    Un renderer ingenuo los des-escapa y termina imprimiendo `**` en
    pantalla, que es exactamente lo prohibido: el escape desaparece y los
    asteriscos quedan a la vista. Por eso las dos formas se leen igual.

    Devuelve `(largo_en_la_fuente, símbolo, es_doble)`. El largo importa: la
    forma escapada ocupa el doble de caracteres en la fuente, y de eso
    dependen los offsets de `pos_char`.
    """
    if i >= fin:
        return None
    c = src[i]
    if c == "\\" and i + 1 < fin and src[i + 1] in "*_":
        sym = src[i + 1]
        if i + 3 < fin and src[i + 2] == "\\" and src[i + 3] == sym:
            return (4, sym, True)
        return (2, sym, False)
    if c in "*_":
        if i + 1 < fin and src[i + 1] == c:
            return (2, c, True)
        return (1, c, False)
    return None


def _busca_delim(
    src: str, desde: int, fin: int, sym: str, doble: bool
) -> tuple[int, int] | None:
    """El próximo delimitador que cierra, en cualquiera de las dos formas."""
    j = desde
    while j < fin:
        d = _lee_delim(src, j, fin)
        if d and d[1] == sym and d[2] == doble:
            return (j, d[0])
        j += 1
    return None


def _cerrar_si_nacio_adentro(ctx: _Ctx, previa: int | None) -> str:
    """Cierra el `<mark>` que se ABRIÓ adentro del elemento que va a cerrar.

    `<strong><mark>Red</strong> y</mark>` no es HTML. Una etiqueta que nació
    adentro de un elemento no puede sobrevivirlo, así que se cierra acá y el
    resaltado sale partido — el caso contrario, el que ya venía abierto
    desde afuera (`<mark>la <em>X</em> y</mark>`), anida bien y se deja
    seguir.
    """
    if ctx.abierto is not None and ctx.abierto != previa:
        return _cerrar(ctx)
    return ""


def _inline(ctx: _Ctx, ini: int, fin: int, anidado: bool = False) -> str:
    """Recorre `src[ini:fin)` resolviendo la sintaxis inline.

    Una sola pasada de izquierda a derecha. Cada vez que reconoce un
    delimitador CON su pareja dentro del rango, consume la sintaxis y recursa
    sobre el contenido; si no la encuentra, el delimitador se descarta
    (D-panel-1) y sigue.

    **D-panel-2 — un elemento cuya apertura cae ADENTRO de una mención se
    suprime.** Lo que se emite entonces es solo su contenido, con la
    sintaxis consumida, y el `<mark>` sigue abierto por encima: la mención
    sale de una sola pieza. Lo que se pierde es la negrita o la cursiva de
    ese tramo; lo que se gana es el resaltado, que es para lo que existe el
    drill-down.

    El porqué de suprimir en vez de anidar: un elemento que abre adentro de
    la mención casi siempre CIERRA afuera —`la **Segunda Fuerza
    Exportadora**` para la mención `la **Segunda`—, y ahí no hay anidamiento
    posible. `<mark>la <strong>Segunda</mark> Fuerza…</strong>` no es HTML,
    y la única alternativa que sí lo es —abrir el `<mark>` adentro del
    `<strong>`— lo haría arrancar DESPUÉS del comienzo de la mención o
    terminar después del final. Un `<mark>` que se derrama fuera de la
    mención señala el texto equivocado y no se nota; por eso se prefiere
    perder el énfasis.

    El delimitador que CIERRA ese elemento se anota en `ctx.silenciada` para
    consumirlo cuando el recorrido llegue: dejarlo suelto lo emparejaría con
    el siguiente del párrafo y movería una negrita a donde no estaba.

    `anidado` dice si esta llamada es el contenido de un elemento. Solo la
    llamada de más afuera —la que hace `_bloques`— cierra el `<mark>` al
    terminar: el borde de un bloque sí parte el resaltado, el de un elemento
    que anida bien no.
    """
    src = ctx.src
    out: list[str] = []
    i = ini
    plano = i  # arranque del tramo de texto plano pendiente de emitir

    def volcar(hasta: int) -> None:
        nonlocal plano
        if hasta > plano:
            out.append(_texto(ctx, plano, hasta))
        plano = hasta

    def saltar(desde: int, largo: int) -> None:
        """Descarta `largo` caracteres de sintaxis sin emitirlos.

        No cierra el `<mark>`: la sintaxis consumida adentro de una mención
        es justamente lo que el resaltado tiene que poder atravesar sin
        partirse. Lo que sí hace es ACREDITARLA, para que `cubiertos` siga
        respondiendo «la mención entera está dada por el `<mark>`».
        """
        nonlocal i, plano
        volcar(desde)
        ctx.consumir(desde, desde + largo)
        i = desde + largo
        plano = i

    while i < fin:
        # El cierre de un elemento que se suprimió más atrás (D-panel-2).
        silenciado = ctx.silenciada.pop(i, None)
        if silenciado is not None:
            saltar(i, silenciado)
            continue

        c = src[i]

        # Código inline. Gana sobre todo lo demás: adentro no hay sintaxis.
        if c == "`":
            cierre = src.find("`", i + 1)
            if cierre != -1 and cierre < fin:
                if ctx.rango_en(i) is not None:
                    ctx.silenciada[cierre] = 1
                    saltar(i, 1)  # D-panel-2: el <code> partiría el <mark>
                    continue
                volcar(i)
                previa = ctx.abierto
                cuerpo = _texto(ctx, i + 1, cierre)
                out.append(
                    f"<code>{cuerpo}{_cerrar_si_nacio_adentro(ctx, previa)}</code>"
                )
                i = cierre + 1
                plano = i
                continue
            saltar(i, 1)  # sin pareja → se descarta el backtick
            continue

        # Link [texto](url), con los corchetes planos o escapados.
        if c == "[" or (c == "\\" and i + 1 < fin and src[i + 1] == "["):
            m = _LINK.match(src, i, fin)
            if m:
                if ctx.rango_en(i) is not None:
                    # D-panel-2: el `<a>` partiría el `<mark>`. Queda el
                    # texto del link, que es lo que se lee; se pierde el
                    # enlace, que acá vale menos que el resaltado.
                    ctx.silenciada[m.end(1)] = m.end() - m.end(1)
                    saltar(i, m.start(1) - i)
                    continue
                volcar(i)
                # El backslash sale SOLO del href, que es atributo y no texto:
                # el texto del link sigue pasando por `_inline`, así que los
                # offsets de `pos_char` no se mueven.
                url = m.group(2).replace("\\", "")
                ctx.consumir(m.start(), m.start(1))
                ctx.consumir(m.end(1), m.end())
                previa = ctx.abierto
                cuerpo = _inline(ctx, m.start(1), m.end(1), True)
                out.append(
                    f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">'
                    f"{cuerpo}{_cerrar_si_nacio_adentro(ctx, previa)}</a>"
                )
                i = m.end()
                plano = i
                continue
            saltar(i, 2 if c == "\\" else 1)  # corchete que no abre un link
            continue

        # Énfasis, en forma plana o escapada.
        d = _lee_delim(src, i, fin)
        if d is not None:
            largo, sym, doble = d
            if doble:
                cierre = _busca_delim(src, i + largo, fin, sym, True)
                if cierre is not None and cierre[0] > i + largo:
                    if ctx.rango_en(i) is not None:
                        ctx.silenciada[cierre[0]] = cierre[1]
                        saltar(i, largo)  # D-panel-2
                        continue
                    volcar(i)
                    ctx.consumir(i, i + largo)
                    ctx.consumir(cierre[0], cierre[0] + cierre[1])
                    previa = ctx.abierto
                    cuerpo = _inline(ctx, i + largo, cierre[0], True)
                    out.append(
                        f"<strong>{cuerpo}"
                        f"{_cerrar_si_nacio_adentro(ctx, previa)}</strong>"
                    )
                    i = cierre[0] + cierre[1]
                    plano = i
                    continue
                saltar(i, largo)  # sin pareja → se descarta (D-panel-1)
                continue
            # Cursiva: el delimitador tiene que PEGAR al contenido. Un `*`
            # rodeado de espacios no es sintaxis, es un carácter — «3 * 4»
            # sobrevive y «*así*» se convierte.
            pega_der = i + largo < fin and not src[i + largo].isspace()
            if pega_der:
                j = i + largo
                elegido = None
                while j < fin:
                    if src[j] == "\n":
                        break
                    dd = _lee_delim(src, j, fin)
                    if dd and dd[1] == sym and not dd[2] and not src[j - 1].isspace():
                        elegido = (j, dd[0])
                        break
                    j += 1
                if elegido is not None:
                    if ctx.rango_en(i) is not None:
                        ctx.silenciada[elegido[0]] = elegido[1]
                        saltar(i, largo)  # D-panel-2
                        continue
                    volcar(i)
                    ctx.consumir(i, i + largo)
                    ctx.consumir(elegido[0], elegido[0] + elegido[1])
                    previa = ctx.abierto
                    cuerpo = _inline(ctx, i + largo, elegido[0], True)
                    out.append(
                        f"<em>{cuerpo}"
                        f"{_cerrar_si_nacio_adentro(ctx, previa)}</em>"
                    )
                    i = elegido[0] + elegido[1]
                    plano = i
                    continue
            if largo > 1:
                # `\*` suelto: el backslash es sintaxis y el asterisco texto.
                volcar(i)
                ctx.consumir(i, i + largo - 1)
                out.append(_texto(ctx, i + largo - 1, i + largo))
                i += largo
                plano = i
                continue
            i += 1  # `*` suelto: se queda como texto plano
            continue

        # Escape de markdown: \( \) \[ …  El backslash se come y el
        # carácter se emite literal, sin interpretarse.
        if c == "\\" and i + 1 < fin and src[i + 1] in "\\`{}[]()#+-.!|>":
            volcar(i)
            ctx.consumir(i, i + 1)
            out.append(_texto(ctx, i + 1, i + 2))
            i += 2
            plano = i
            continue

        # URL suelta → link. Los modelos las escriben sin corchetes.
        if c in "hH":
            m = _URL.match(src, i, fin)
            if m:
                if ctx.rango_en(i) is not None:
                    # D-panel-2: el `<a>` partiría el `<mark>`. La URL queda
                    # como texto, que es lo que ya se veía en pantalla.
                    i += 1
                    continue
                volcar(i)
                u = m.group(0)
                previa = ctx.abierto
                cuerpo = _texto(ctx, m.start(), m.end())
                out.append(
                    f'<a href="{_esc(u)}" target="_blank" rel="noopener noreferrer">'
                    f"{cuerpo}{_cerrar_si_nacio_adentro(ctx, previa)}</a>"
                )
                i = m.end()
                plano = i
                continue

        i += 1

    volcar(fin)
    if not anidado:
        out.append(_cerrar(ctx))
    return "".join(out)


# ── Bloques ───────────────────────────────────────────────────────────────

_H = re.compile(r"[ \t]*(#{1,6})[ \t]+")
_HR = re.compile(r"[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_VINETA = re.compile(r"([ \t]*)([-*+])[ \t]+")
_NUM = re.compile(r"([ \t]*)(\d{1,3})[.)][ \t]+")
_CITA = re.compile(r"[ \t]*>[ \t]?")
_SEP_TABLA = re.compile(r"[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)+\|?[ \t]*$")


def _lineas(src: str) -> list[tuple[int, int]]:
    """Los rangos [ini, fin) de cada línea, SIN el salto. Offsets absolutos."""
    out: list[tuple[int, int]] = []
    i = 0
    n = len(src)
    while i <= n:
        j = src.find("\n", i)
        if j == -1:
            out.append((i, n))
            break
        out.append((i, j))
        i = j + 1
    return out


def _celdas(src: str, ini: int, fin: int) -> list[tuple[int, int]]:
    """Parte una fila de tabla en los rangos de sus celdas."""
    a = ini
    b = fin
    while a < b and src[a] in " \t":
        a += 1
    while b > a and src[b - 1] in " \t":
        b -= 1
    if a < b and src[a] == "|":
        a += 1
    if b > a and src[b - 1] == "|":
        b -= 1
    out: list[tuple[int, int]] = []
    cur = a
    k = a
    while k < b:
        if src[k] == "|":
            out.append((cur, k))
            cur = k + 1
        k += 1
    out.append((cur, b))
    return [(x + (0), y) for x, y in out]


def _recortar(src: str, ini: int, fin: int) -> tuple[int, int]:
    while ini < fin and src[ini] in " \t":
        ini += 1
    while fin > ini and src[fin - 1] in " \t":
        fin -= 1
    return ini, fin


def _tarjeta(ctx: _Ctx, a: int, b: int) -> str | None:
    """Una línea `Llamar[Cómo llegar](…)[Sitio web](…)Descripción` como
    tarjeta: el encabezado, la descripción y los dos enlaces aparte.

    Google dibuja el nombre del lugar arriba de los botones, pero el texto no
    lo trae; el encabezado sale de `ctx.tarjetas` (ver `tarjetas.py`) y, si
    no está, es `ROTULO_SIN_NOMBRE`. «Llamar» no se muestra: llega sin link.

    La descripción y los enlaces pasan por `_inline`, como cualquier texto,
    así que el resaltado funciona igual: la mención de una tarjeta es el
    texto «Sitio web» y su `<mark>` queda adentro de ese enlace. La tarjeta
    que contiene un resaltado lleva además `con-mencion`.

    `None` si la línea no tiene la forma esperada: se lee como párrafo.
    """
    src = ctx.src
    i = a + len(_LLAMAR) if src.startswith(_LLAMAR, a) else a
    llegar = _LINK.match(src, i, b)
    if llegar is None:
        return None
    enlaces = [llegar]
    sitio = _LINK.match(src, llegar.end(), b)
    if sitio is not None and sitio.group(1) == "Sitio web":
        enlaces.append(sitio)
    else:
        sitio = None
    enc = (ctx.tarjetas or {}).get(a)
    if isinstance(enc, str):
        enc = Encabezado(enc)
    nombre = enc.nombre if enc else None
    llamada = ""
    if enc and enc.nota:
        ctx.notas.append(enc.nota)
        llamada = f'<sup class="tarjeta-lugar-llamada">{len(ctx.notas)}</sup>'
    d_ini, d_fin = _recortar(src, enlaces[-1].end(), b)
    con_mencion = any(t_ini < b and t_fin > a for t_ini, t_fin, _r, _i in ctx.tramos)
    clase = "tarjeta-lugar con-mencion" if con_mencion else "tarjeta-lugar"
    clase_nombre = ("tarjeta-lugar-nombre" if nombre
                    else "tarjeta-lugar-nombre sin-nombre")
    partes = [f'<div class="{clase}">',
              f'<p class="{clase_nombre}">{_esc(nombre or ROTULO_SIN_NOMBRE)}'
              f'{llamada}</p>']
    if d_fin > d_ini:
        partes.append(f"<p>{_inline(ctx, d_ini, d_fin)}</p>")
    partes.append('<p class="tarjeta-lugar-botones">'
                  + " ".join(_inline(ctx, m.start(), m.end()) for m in enlaces)
                  + "</p></div>")
    return "".join(partes)


def _bloques(ctx: _Ctx, rangos: list[tuple[int, int]]) -> str:
    src = ctx.src
    out: list[str] = []
    i = 0
    n = len(rangos)

    def vacia(k: int) -> bool:
        a, b = rangos[k]
        return not src[a:b].strip()

    while i < n:
        if vacia(i):
            i += 1
            continue
        a, b = rangos[i]
        linea = src[a:b]

        # Tarjeta de lugar de Google AI Mode
        if a in ctx.lineas_de_tarjeta:
            tarjeta = _tarjeta(ctx, a, b)
            if tarjeta is not None:
                out.append(tarjeta)
                i += 1
                continue

        # Código en bloque
        if linea.lstrip().startswith("```"):
            j = i + 1
            cuerpo: list[str] = []
            while j < n and not src[rangos[j][0] : rangos[j][1]].lstrip().startswith("```"):
                cuerpo.append(_texto(ctx, rangos[j][0], rangos[j][1]))
                j += 1
            out.append("<pre><code>" + "\n".join(cuerpo) + "</code></pre>")
            i = j + 1
            continue

        # Regla horizontal
        if _HR.fullmatch(linea):
            out.append("<hr>")
            i += 1
            continue

        # Encabezado
        m = _H.match(linea)
        if m:
            nivel = min(len(m.group(1)) + 1, 6)  # h1 lo pone la página, no el texto
            ini_t, fin_t = _recortar(src, a + m.end(), b)
            # Un encabezado puede terminar en ### de cierre; se descarta.
            while fin_t > ini_t and src[fin_t - 1] == "#":
                fin_t -= 1
            ini_t, fin_t = _recortar(src, ini_t, fin_t)
            out.append(f"<h{nivel}>{_inline(ctx, ini_t, fin_t)}</h{nivel}>")
            i += 1
            continue

        # Tabla: una fila con | y debajo el separador
        if "|" in linea and i + 1 < n and _SEP_TABLA.fullmatch(src[rangos[i + 1][0] : rangos[i + 1][1]]):
            enc = _celdas(src, a, b)
            filas: list[list[tuple[int, int]]] = []
            j = i + 2
            while j < n and not vacia(j) and "|" in src[rangos[j][0] : rangos[j][1]]:
                filas.append(_celdas(src, rangos[j][0], rangos[j][1]))
                j += 1
            th = "".join(
                f"<th>{_inline(ctx, *_recortar(src, x, y))}</th>" for x, y in enc
            )
            trs = []
            for f in filas:
                tds = "".join(
                    f"<td>{_inline(ctx, *_recortar(src, x, y))}</td>" for x, y in f
                )
                trs.append(f"<tr>{tds}</tr>")
            out.append(
                f'<div class="tabla-scroll"><table><thead><tr>{th}</tr></thead>'
                f"<tbody>{''.join(trs)}</tbody></table></div>"
            )
            i = j
            continue

        # Cita
        if _CITA.match(linea):
            rangos_cita: list[tuple[int, int]] = []
            j = i
            while j < n and _CITA.match(src[rangos[j][0] : rangos[j][1]]):
                ca, cb = rangos[j]
                mm = _CITA.match(src[ca:cb])
                rangos_cita.append((ca + mm.end(), cb))
                j += 1
            out.append(f"<blockquote>{_bloques(ctx, rangos_cita)}</blockquote>")
            i = j
            continue

        # Listas
        m_v, m_n = _VINETA.match(linea), _NUM.match(linea)
        if m_v or m_n:
            ordenada = m_n is not None
            items: list[list[tuple[int, int]]] = []
            j = i
            while j < n:
                la, lb = rangos[j]
                l = src[la:lb]
                if not l.strip():
                    if j + 1 < n and (
                        _VINETA.match(src[rangos[j + 1][0] : rangos[j + 1][1]])
                        or _NUM.match(src[rangos[j + 1][0] : rangos[j + 1][1]])
                    ):
                        j += 1
                        continue
                    break
                mv, mn = _VINETA.match(l), _NUM.match(l)
                if mv or mn:
                    if (mn is not None) != ordenada:
                        break
                    mk = mn or mv
                    items.append([(la + mk.end(), lb)])
                elif items and l[:1] in " \t":
                    ca, cb = _recortar(src, la, lb)
                    items[-1].append((ca, cb))
                else:
                    break
                j += 1
            lis = []
            for it in items:
                lis.append("<li>" + " ".join(_inline(ctx, x, y) for x, y in it) + "</li>")
            etq = "ol" if ordenada else "ul"
            out.append(f"<{etq}>{''.join(lis)}</{etq}>")
            i = j
            continue

        # Párrafo: líneas seguidas hasta una vacía o hasta otro bloque.
        j = i
        trozos: list[tuple[int, int]] = []
        while j < n and not vacia(j):
            la, lb = rangos[j]
            l = src[la:lb]
            if j > i and (
                la in ctx.lineas_de_tarjeta
                or _H.match(l)
                or _VINETA.match(l)
                or _NUM.match(l)
                or _CITA.match(l)
                or _HR.fullmatch(l)
                or l.lstrip().startswith("```")
            ):
                break
            trozos.append(_recortar(src, la, lb))
            j += 1
        cuerpo = " ".join(_inline(ctx, x, y) for x, y in trozos)
        if cuerpo.strip():
            out.append(f"<p>{cuerpo}</p>")
        i = j

    return "".join(out)


def render_con_diagnostico(
    fuente: str, resaltados: list[Resaltado] | None = None,
    tarjetas: dict[int, str | Encabezado] | None = None,
    corte: int | None = None,
) -> tuple[str, Diagnostico]:
    """Renderiza y devuelve además qué resaltados no salieron enteros.

    `tarjetas`: ver `_tarjeta`. `None` (lo normal) no lee ninguna línea como
    tarjeta de lugar; un dict, aunque vacío, sí.

    `corte`: offset desde el cual no se muestra nada (el bloque de fuentes de
    Google AI Mode, ver `tarjetas.TarjetasDeLugar.corte`). Los offsets de lo
    anterior no se mueven; un resaltado que caiga después sale como no
    emitido y `app._resaltado_fiel` lo declara.

    El diagnóstico es la verificación en caliente de la propiedad del
    módulo, no un log: `limpio == False` significa que ese resaltado NO
    salió como un solo `<mark>` que cubre su tramo entero, y aguas abajo
    `app._resaltado_fiel` prefiere no marcarlo antes que marcarlo mal.
    """
    ctx = _Ctx(fuente or "", list(resaltados or []), tarjetas)
    rangos = _lineas(ctx.src if corte is None else ctx.src[:corte])
    html_out = _bloques(ctx, rangos)
    # Red de seguridad: ninguna etiqueta sale abierta del render. No se
    # espera que haga falta —`_inline` cierra al terminar cada bloque y
    # `_texto` cierra lo que no continúa—, pero un `<mark>` sin cerrar
    # arrastraría el resaltado sobre todo lo que viene después en la
    # pantalla, que es el derrame que este módulo no se puede permitir.
    html_out += _cerrar(ctx)
    if ctx.notas:
        # Al pie de la respuesta, numeradas como sus llamadas.
        html_out += '<div class="tarjetas-notas">' + "".join(
            f"<p><sup>{k}</sup> {_esc(nota)}</p>"
            for k, nota in enumerate(ctx.notas, start=1)) + "</div>"
    return html_out, ctx.cerrar()


def render(fuente: str, resaltados: list[Resaltado] | None = None,
           tarjetas: dict[int, str | Encabezado] | None = None,
           corte: int | None = None) -> str:
    """El render a secas. Para cuando el diagnóstico se mira en otro lado."""
    return render_con_diagnostico(fuente, resaltados, tarjetas, corte)[0]


def texto_plano(fuente: str) -> str:
    """El texto sin markdown, para donde no se puede poner HTML.

    Un `title=` de HTML, un `alt=` o un aria-label no renderizan etiquetas:
    si el motivo de un logo viniera con `**negrita**`, los asteriscos se
    verían tal cual. Pasa por el MISMO parser que la pantalla —y no por un
    regex aparte— para que las dos limpiezas no se separen con el tiempo:
    una segunda implementación es una segunda política, y tarde o temprano
    difieren.
    """
    import re as _re

    html_out = render(fuente or "")
    sin_etiquetas = _re.sub(r"<[^>]+>", " ", html_out)
    import html as _html

    return _re.sub(r"\s+", " ", _html.unescape(sin_etiquetas)).strip()
