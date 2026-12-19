"""Las respuestas de Google AI Mode dibujadas como las ve el usuario en Google.

**Por qué existe.** `answer_text` de AI Mode es el
`reconstructed_markdown` de SerpApi: un markdown que SerpApi arma para que
quepa en texto, no la respuesta que ve el usuario. Dibujado con `markdown.py`
deja en pantalla los marcadores de cita sueltos (`[0] [1] [2]` sale como
«0] 1] 2]») y, en cada lugar recomendado, dos URLs crudas de Google
(`google.com/maps/dir/…` con `\\!4m6\\!…` y `google.com/goto?url=…`) entre
paréntesis. Medido sobre `beta-v1-20261119` (1.524 respuestas ok): 98 % trae
marcadores, 48 % algún `goto` y 1 % los links de Maps en el texto.

**De dónde sale la vista.** De `raw_item`, el JSON de SerpApi, que viene
estructurado: `text_blocks` tipados (`paragraph`, `heading`, `list`,
`table`), con `reference_indexes` (las citas de cada bloque, índices a
`references`), `snippet_highlighted_words` (lo que Google pone en negrita),
`snippet_links` (los enlaces dentro del texto) y, en los ítems de lista que
son lugares, `local_result` (nombre, calificación, reseñas, tipo, dirección,
estado). `references[i]` trae título, medio (`source`), extracto y el ícono
del sitio, del que sale el dominio cuando el enlace es un redirector.

**Lo que NO se puede replicar con lo capturado**, medido sobre las mismas
1.524: las fotos de las fuentes y la miniatura capturada de cada lugar (son
imágenes de Google y no se enlazan; la foto del lugar se pide aparte a
Google Places, ver más abajo), el botón «Llamar» (ningún lugar trae teléfono), la fecha de cada
fuente (0 de 6.790 referencias la traen) y la comuna junto a «Abierto» (solo
viene la dirección). El enlace «Sitio web» de un lugar es a veces un
redirector de Google (106 de 206): ese botón no se dibuja, porque el
redirector no se publica (la misma regla que las fuentes, `vistas.fuente`).

**El resaltado de la mención sigue siendo el de la medición.** `pos_char` es
un offset en `answer_text`, no en el crudo. Cada tramo de texto que se dibuja
(un párrafo, un título, el nombre de un lugar, una celda) se **ubica** en
`answer_text` avanzando en orden, tolerando las barras de escape que agrega
el markdown (`\\(`, `\\+`, `\\~`), y el resaltado se dibuja solo si TODO su
tramo cae dentro de un tramo ubicado. Si no, no se marca y se declara, igual
que en `app._resaltado_fiel`: un resaltado corrido señala el texto
equivocado; no resaltar no señala nada.

**La foto del lugar** (`fotos_lugares.py`). Si `con_foto(data_cid)` dice
que sí, la ficha lleva un hueco de 120×120 (`aim-lugar-foto`, con el
`data_cid`) que la pantalla llena después con la foto que se pide a Google
Places y el nombre de su autor. Aquí no sale ninguna imagen ni URL de
Google: el hueco está vacío, y sin `con_foto` la ficha es la de siempre.

**Cuándo no aplica.** Sin `text_blocks`, o con tarjetas de lugar del formato
anterior (las de `ai-mode-v1`, sin nombre, que `tarjetas.py` dibuja y
titula), `render` devuelve `None` y la respuesta sigue por el camino de
siempre, limpia con `limpiar_texto`.
"""
from __future__ import annotations

import bisect
import html
import json
import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qs, urlparse

from segunlaia.api.panel.markdown import Resaltado, abrir_mencion
from segunlaia.scoring import ai_mode as AM

#: Caracteres que el markdown de SerpApi puede escapar con `\`.
_ESCAPABLES = frozenset("\\`*_{}[]()#+-.!|~<>$%&=:\"'/")
#: Un marcador de cita del markdown: `[0]`, `[12]`. No el texto de un enlace
#: que es un número (`el [208](https://…)` de Peugeot): ese es respuesta.
_MARCADOR = re.compile(r"[ \t]*\[\d{1,3}\](?!\()")
#: Un enlace crudo de Google entre paréntesis escapados: el «Cómo llegar» y el
#: «Sitio web» de un lugar, tal como los escribe el markdown.
_URL_DE_GOOGLE = re.compile(
    r"(?<!\])[ \t]*(?<!\])\\?\(https?://(?:www\.)?google\.[a-z.]+/(?:maps|goto)"
    r"[^\s]*?\\?\)")
#: Una cita escrita por el modelo dentro del texto: `[2.2]`, `[1.13, 2.21]`.
_CITA_EN_TEXTO = re.compile(
    r"[ \t]?\[\d{1,3}(?:\.\d{1,3})?(?:,\s*\d{1,3}(?:\.\d{1,3})?)*\]")
#: La misma cita en `answer_text`, donde el markdown la escapa: `\\[22.1\\]`.
#: Solo con las dos barras: `[Ley N° 19.995](…)` es un enlace, no una cita.
_CITA_ESCAPADA = re.compile(
    r"[ \t]?\\\[\d{1,3}(?:\.\d{1,3})?(?:,\s*\d{1,3}(?:\.\d{1,3})?)*\\\]")
#: Las marcas con que SerpApi delimita lo que Google destaca. Llegan en inglés
#: (`[Highlight start]`) y en español (`[Inicio del texto destacado]`,
#: `[Fin del texto destacado]`), en cualquier caja. En el crudo el tramo ya sale
#: en negrita por `snippet_highlighted_words`: se borra la marca con el espacio
#: que sobra (el de después de la de inicio; el de antes de la de fin, y también
#: el de después si sigue puntuación: «la prensa [Highlight end] ,» → «la
#: prensa,»).
_DESTACADO_INICIO = r"(?:Highlight\s+start|Inicio\s+del\s+texto\s+destacado)"
_DESTACADO_FIN = r"(?:Highlight\s+end|Fin\s+del\s+texto\s+destacado)"
_DESTACADO_CRUDO = re.compile(
    rf"\[{_DESTACADO_INICIO}\][ \t]?|[ \t]?\[{_DESTACADO_FIN}\](?:[ \t](?=[,.;:)]))?",
    re.IGNORECASE)
#: Las mismas marcas en `answer_text`, con o sin barras: `\\[Highlight start\\]`.
_DESTACADO_ESCAPADO = re.compile(
    rf"\\*\[(?:{_DESTACADO_INICIO}|{_DESTACADO_FIN})\\*\]", re.IGNORECASE)
#: El `$…$` de LaTeX que Google dibuja como fórmula: aquí se deja el texto.
_LATEX = re.compile(r"\$(?=\S)((?:\\\$|[^$\n]){1,200}?)(?<=\S)\$")


# ── Lectura del crudo ─────────────────────────────────────────────────────

def crudo(raw_item) -> dict | None:
    """El crudo de SerpApi como dict, o `None` si no sirve para dibujar la
    respuesta: sin `text_blocks`, ilegible, o con tarjetas del formato
    anterior (`ai_mode.es_bloque_de_tarjeta`), que siguen su propio camino."""
    try:
        d = AM._como_dict(raw_item)
    except (TypeError, ValueError):
        return None
    bloques = d.get("text_blocks")
    if not isinstance(bloques, list) or not bloques:
        return None
    if any(AM.es_bloque_de_tarjeta(b) for b in AM._bloques(bloques)):
        return None
    return d


def dominio_de_referencia(ref: dict) -> str | None:
    """El dominio de una referencia: el de su enlace si es directo; si es un
    redirector de Google, el del ícono (`faviconV2?url=<sitio>`)."""
    link = ref.get("link") or ""
    host = _host(link)
    if host and not _es_de_google(link):
        return host
    q = parse_qs(urlparse(ref.get("source_icon") or "").query)
    return _host((q.get("url") or [""])[0])


def _host(url: str) -> str | None:
    try:
        h = (urlparse(url).hostname or "").lower()
    except ValueError:
        return None
    if not h or "." not in h:
        return None
    return h[4:] if h.startswith("www.") else h


def _es_de_google(url: str) -> bool:
    """¿Es un enlace interno de Google (redirector, búsqueda, Maps)?"""
    h = _host(url) or ""
    return bool(re.fullmatch(r"google\.[a-z]{2,3}(?:\.[a-z]{2})?", h))


def _es_enlace_de_maps(url: str | None) -> bool:
    """¿Es una ruta de Google Maps que se puede ofrecer tal cual? https, host
    de Google y ruta bajo `/maps`. No basta con que «/maps» aparezca en la
    URL: `javascript://x.cl/maps` lo cumple y tiene host."""
    if not url or not url.startswith("https://") or not _es_de_google(url):
        return False
    # Un `\` (en cualquier parte) o un `@` en la autoridad hacen que el
    # navegador y `urlparse` lean hosts distintos
    # (`https://www.google.com\@x.cl/maps`): fuera. El `@` de la ruta sí
    # vale: Maps lo usa para las coordenadas (`/maps/place/x/@-33.4,-70.6`).
    autoridad = url[len("https://"):].split("/", 1)[0]
    if "\\" in url or "@" in autoridad:
        return False
    try:
        ruta = urlparse(url).path
    except ValueError:
        return False
    return ruta == "/maps" or ruta.startswith("/maps/")


def _es_publicable(url: str | None) -> bool:
    """Un enlace que se puede ofrecer: http(s) y no de Google."""
    return bool(url) and url.startswith(("https://", "http://")) \
        and not _es_de_google(url)


# ── Ubicación de cada tramo en `answer_text` ──────────────────────────────

#: Un enlace de markdown: `[texto](url)`. En el crudo es solo `texto`.
_ENLACE_MD = re.compile(r"\[([^\]\n]*)\]\((?:[^)\s\\]|\\.)*\)")


def _texto_limpio(src: str) -> tuple[str, list[int]]:
    """`answer_text` sin la sintaxis que el markdown agrega al texto del
    crudo —barras de escape y `[texto](url)`—, con el offset en `src` de
    cada carácter que queda."""
    chars: list[str] = []
    offs: list[int] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "$":
            # Una fórmula llega con sus barras tal cual, igual que en el
            # crudo: se copia sin resolver escapes.
            m = _LATEX.match(src, i)
            if m is not None and "\\" in m.group(1):
                chars.extend(src[i:m.end()])
                offs.extend(range(i, m.end()))
                i = m.end()
                continue
        if c == "[":
            m = _ENLACE_MD.match(src, i)
            if m is not None:
                # Se queda el texto del enlace (con sus escapes resueltos).
                j = m.start(1)
                while j < m.end(1):
                    if src[j] == "\\" and j + 1 < m.end(1) and src[j + 1] in _ESCAPABLES:
                        j += 1
                    chars.append(src[j])
                    offs.append(j)
                    j += 1
                i = m.end()
                continue
        if c == "\\" and i + 1 < n and src[i + 1] in _ESCAPABLES:
            chars.append(src[i + 1])
            offs.append(i + 1)
            i += 2
            continue
        chars.append(c)
        offs.append(i)
        i += 1
    return "".join(chars), offs


class _Ubicador:
    """Ubica los tramos que se dibujan en `answer_text`, en orden.

    Un tramo es el texto de un bloque del crudo. En `answer_text` aparece
    con la sintaxis del markdown encima (barras de escape delante de la
    puntuación, enlaces `[texto](url)`): se busca en el texto sin esa
    sintaxis (`_texto_limpio`) y se traduce de vuelta. Se busca desde el
    último tramo ubicado: el markdown sigue el orden de los bloques.
    """

    def __init__(self, fuente: str) -> None:
        self.src = fuente
        self.limpio, self.offs = _texto_limpio(fuente)
        self.cursor = 0

    def ubicar(self, texto: str) -> list[int] | None:
        """El offset (0-based) en `answer_text` de cada carácter de `texto`,
        o `None` si el tramo no aparece."""
        if not texto:
            return None
        i = self.limpio.find(texto, self.cursor)
        if i >= 0:
            self.cursor = i + len(texto)
            return self.offs[i:i + len(texto)]
        # Una fórmula (`$2\\% …$`) llega con sus barras tal cual: el tramo
        # está en el texto crudo y no en el limpio.
        desde = self.offs[self.cursor] if self.cursor < len(self.offs) else len(self.src)
        j = self.src.find(texto, desde)
        if j < 0:
            return None
        self.cursor = bisect.bisect_left(self.offs, j + len(texto))
        return list(range(j, j + len(texto)))


@dataclass(frozen=True)
class _Tramo:
    """Texto a dibujar con su ubicación en `answer_text` (o `None`)."""
    texto: str
    offs: list[int] | None


# ── Dibujo de un tramo con negritas, enlaces y resaltados ─────────────────

class _Pintor:
    def __init__(self, fuente: str, resaltados: list[Resaltado],
                 refs: list[dict], fuentes: dict[int, dict],
                 con_foto: Callable[[str], bool] | None = None) -> None:
        self.con_foto = con_foto
        self.ubicador = _Ubicador(fuente)
        self.src = fuente
        # (ini, fin) 0-based en `answer_text` de cada resaltado.
        self.tramos = [(r.inicio - 1, r.fin - 1) for r in resaltados]
        self.resaltados = resaltados
        self.puestos: set[int] = set()
        self.refs = refs
        self.fuentes = fuentes

    # Resaltados ──────────────────────────────────────────────────────────
    def _marcas(self, offs: list[int] | None) -> list[tuple[int, int, int]]:
        """Los resaltados que caen ENTEROS en el tramo: `(a, b, idx)` en
        coordenadas del tramo. Entero quiere decir que cada carácter del
        tramo marcado está en el tramo dibujado, contiguo, y que lo que
        falta son solo barras de escape."""
        if not offs:
            return []
        pos = {o: k for k, o in enumerate(offs)}
        out = []
        for idx, (s, e) in enumerate(self.tramos):
            if e <= s:
                continue
            ks = [pos[o] for o in range(s, e) if o in pos]
            if not ks or ks != list(range(ks[0], ks[-1] + 1)):
                continue
            faltan = [o for o in range(s, e) if o not in pos]
            if any(self.src[o] != "\\" for o in faltan):
                continue
            out.append((ks[0], ks[-1] + 1, idx))
        # Dos resaltados encimados no se pueden dibujar como dos `<mark>`
        # enteros: se queda el primero.
        out.sort()
        limpios, fin = [], -1
        for a, b, idx in out:
            if a >= fin:
                limpios.append((a, b, idx))
                fin = b
        return limpios

    def tramo(self, texto: str) -> _Tramo:
        return _Tramo(texto, self.ubicador.ubicar(texto))

    def inline(self, t: _Tramo, negritas=(), codigos=(), enlaces=(),
               latex=()) -> str:
        """El HTML de un tramo. `negritas`/`codigos`: textos a destacar;
        `enlaces`: `(texto, url)`; `latex`: fórmulas a dejar como texto."""
        texto, offs = t.texto, t.offs
        borrar = [False] * len(texto)
        cambio: dict[int, str] = {}
        _limpiar_formulas(texto, latex, borrar, cambio)
        # Un «\\n» literal en el texto del crudo es un salto de línea que
        # llegó escapado: se dibuja como espacio.
        for m in re.finditer(r"\\n(?![a-zA-Z])|\\n(?=[A-ZÁÉÍÓÚÑ])", texto):
            borrar[m.start()] = True
            cambio[m.start() + 1] = " "
        # Las citas que el modelo escribió dentro del texto («[2.2]»,
        # «[1.13, 2.21]») no llevan a ninguna parte; el chip del bloque ya
        # dice de dónde sale.
        for m in _CITA_EN_TEXTO.finditer(texto):
            for k in range(m.start(), m.end()):
                borrar[k] = True
        for m in _DESTACADO_CRUDO.finditer(texto):
            for k in range(m.start(), m.end()):
                borrar[k] = True
        n = len(texto)
        neg, cod, enl = [False] * n, [False] * n, [None] * n
        for w in negritas or ():
            for m in re.finditer(re.escape(w), texto):
                for k in range(m.start(), m.end()):
                    neg[k] = True
        for w in codigos or ():
            for m in re.finditer(re.escape(w), texto):
                for k in range(m.start(), m.end()):
                    cod[k] = True
        for txt, url in enlaces or ():
            if not txt or not _es_publicable(url):
                continue
            i = texto.find(txt)
            if i >= 0:
                for k in range(i, i + len(txt)):
                    enl[k] = url
        mark = [None] * n
        for a, b, idx in self._marcas(offs):
            if any(borrar[a:b]):
                continue
            for k in range(a, b):
                mark[k] = idx
            self.puestos.add(idx)
        partes: list[str] = []
        abierta = None
        k = 0
        while k < n:
            if borrar[k]:
                k += 1
                continue
            clave = (mark[k], enl[k], neg[k], cod[k])
            j = k
            trozo = []
            while j < n and (borrar[j] or (mark[j], enl[j], neg[j], cod[j]) == clave):
                if not borrar[j]:
                    trozo.append(cambio.get(j, texto[j]))
                j += 1
            if mark[k] != abierta:
                if abierta is not None:
                    partes.append("</mark>")
                if mark[k] is not None:
                    partes.append(abrir_mencion(self.resaltados[mark[k]]))
                abierta = mark[k]
            s = _esc("".join(trozo))
            if cod[k]:
                s = f"<code>{s}</code>"
            if neg[k]:
                s = f"<strong>{s}</strong>"
            if enl[k]:
                s = (f'<a href="{_esc(enl[k])}" target="_blank" '
                     f'rel="noopener noreferrer">{s}</a>')
            partes.append(s)
            k = j
        if abierta is not None:
            partes.append("</mark>")
        return "".join(partes)

    def bloque_inline(self, b: dict, texto: str | None = None) -> str:
        """El texto de un bloque, con sus negritas, enlaces y citas."""
        t = self.tramo(texto if texto is not None else (b.get("snippet") or ""))
        cuerpo = self.inline(
            t, negritas=b.get("snippet_highlighted_words"),
            codigos=b.get("snippet_inline_code"),
            enlaces=[(l.get("text"), l.get("link"))
                     for l in b.get("snippet_links") or []
                     if isinstance(l, dict)],
            latex=b.get("snippet_latex"))
        return cuerpo + self.chip(b.get("reference_indexes"))

    # Citas ───────────────────────────────────────────────────────────────
    def destino(self, i: int) -> str | None:
        """A dónde lleva la fuente `i` (0-based): la URL final si se conoce,
        si no la portada de su dominio; `None` si no hay ninguna."""
        f = self.fuentes.get(i + 1) or {}
        if _es_publicable(f.get("url")):
            return f["url"]
        ref = self.refs[i] if 0 <= i < len(self.refs) else {}
        if _es_publicable(ref.get("link")):
            return ref["link"]
        dom = f.get("dominio") or dominio_de_referencia(ref)
        return f"https://{dom}/" if dom and _es_publicable(f"https://{dom}/") else None

    def etiqueta(self, i: int) -> str | None:
        ref = self.refs[i] if 0 <= i < len(self.refs) else {}
        return (ref.get("source") or dominio_de_referencia(ref)
                or (self.fuentes.get(i + 1) or {}).get("dominio"))

    def chip(self, indices) -> str:
        """El chip de cita al final del bloque: el medio de la primera
        fuente y «+N» por las demás, como lo dibuja Google."""
        idx = [i for i in (indices or []) if isinstance(i, int)
               and 0 <= i < len(self.refs)]
        if not idx:
            return ""
        nombre = self.etiqueta(idx[0])
        if not nombre:
            return ""
        mas = f' <span class="aim-chip-mas">+{len(idx) - 1}</span>' \
            if len(idx) > 1 else ""
        titulos = " · ".join(
            filter(None, (self.refs[i].get("title") or self.etiqueta(i)
                          for i in idx)))
        destino = self.destino(idx[0])
        dentro = f"{_esc(nombre)}{mas}"
        if destino:
            return (f' <a class="aim-chip" href="{_esc(destino)}" target="_blank" '
                    f'rel="noopener noreferrer" title="{_esc(titulos)}">{dentro}</a>')
        return f' <span class="aim-chip" title="{_esc(titulos)}">{dentro}</span>'


#: Los comandos de LaTeX que aparecen en las respuestas, con lo que Google
#: dibuja en su lugar.
_SIMBOLOS = {"approx": "≈", "times": "×", "cdot": "·", "pm": "±",
             "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "to": "→"}
_COMANDO = re.compile(r"\\(" + "|".join(sorted(_SIMBOLOS, key=len, reverse=True))
                      + r")(?![a-zA-Z])\s?")


def _limpiar_formulas(texto: str, latex, borrar: list[bool],
                      cambio: dict[int, str]) -> None:
    """Marca para borrar (o cambiar) la sintaxis de LaTeX que el crudo trae
    en el texto: los `$` de una fórmula (las que el crudo declara en
    `snippet_latex` o las que llevan un comando adentro), `\\text{…}`, los
    comandos de símbolo (`\\approx` → ≈) y la barra delante de `%`, `$`,
    `&`, `_`, `#`."""
    for m in _LATEX.finditer(texto):
        dentro = m.group(1)
        if (latex and dentro in latex) or "\\" in dentro:
            borrar[m.start()] = borrar[m.end() - 1] = True
    for m in re.finditer(r"\\text\{([^{}\n]*)\}", texto):
        for k in range(m.start(), m.start(1)):
            borrar[k] = True
        borrar[m.end() - 1] = True
    for m in _COMANDO.finditer(texto):
        for k in range(m.start() + 1, m.end()):
            borrar[k] = True
        cambio[m.start()] = _SIMBOLOS[m.group(1)]
    for m in re.finditer(r"\\[%$&_#]", texto):
        borrar[m.start()] = True
    for m in re.finditer(r"\\,", texto):
        borrar[m.start()] = borrar[m.start() + 1] = True


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


# ── Bloques ───────────────────────────────────────────────────────────────

def _numero(n) -> str:
    """Un entero con separador de miles chileno: 6200 → «6.200»."""
    return f"{int(n):,}".replace(",", ".")


def _lugar(p: _Pintor, item: dict) -> str:
    """La ficha de un lugar: nombre, calificación, reseñas, tipo, dirección,
    estado, la descripción con su cita y los enlaces que se pueden abrir."""
    lr = item.get("local_result") or {}
    partes = []
    nombre = lr.get("title") or ""
    if nombre:
        partes.append(f'<p class="aim-lugar-nombre">{p.inline(p.tramo(nombre))}</p>')
    ficha = []
    rating = lr.get("rating")
    if isinstance(rating, (int, float)):
        llenas = max(0, min(5, round(rating)))
        estrellas = "★" * llenas + "☆" * (5 - llenas)
        txt = f'{rating:.1f}'.replace(".", ",")
        ficha.append(f'<span class="aim-calificacion">{txt} '
                     f'<span class="aim-estrellas" aria-hidden="true">{estrellas}</span></span>')
        resenas = lr.get("reviews")
        if isinstance(resenas, int):
            palabra = "reseña" if resenas == 1 else "reseñas"
            ficha[-1] += f' <span class="aim-resenas">({_numero(resenas)} {palabra})</span>'
    if lr.get("price"):
        ficha.append(_esc(str(lr["price"])))
    if lr.get("type"):
        ficha.append(_esc(lr["type"]))
    if ficha:
        partes.append(f'<p class="aim-lugar-ficha">{" · ".join(ficha)}</p>')
    donde = [x for x in (lr.get("open_state"), lr.get("address")) if x]
    if donde:
        estado = lr.get("open_state")
        html_donde = " · ".join(
            (f'<span class="aim-estado">{_esc(x)}</span>' if x == estado else _esc(x))
            for x in donde)
        partes.append(f'<p class="aim-lugar-donde">{html_donde}</p>')
    if item.get("snippet"):
        partes.append(f'<p class="aim-lugar-desc">{p.bloque_inline(item)}</p>')
    elif item.get("reference_indexes"):
        partes.append(f'<p class="aim-lugar-desc">{p.chip(item.get("reference_indexes"))}</p>')
    botones = []
    for l in item.get("snippet_links") or []:
        if not isinstance(l, dict):
            continue
        texto, url = l.get("text"), l.get("link") or ""
        if texto == AM.TEXTO_COMO_LLEGAR and _es_enlace_de_maps(url):
            # El de Maps se ofrece tal cual: es la ruta al lugar en Google
            # Maps, no un redirector.
            botones.append((texto, url))
        elif texto and _es_publicable(url):
            botones.append((texto, url))
    if botones:
        enlaces = "".join(
            f'<a href="{_esc(u)}" target="_blank" rel="noopener noreferrer">{_esc(t)}</a>'
            for t, u in botones)
        partes.append(f'<p class="aim-lugar-botones">{enlaces}</p>')
    # Lo que quedó en el markdown después de la ficha (tipo, dirección…) no
    # es respuesta: el cursor sigue desde la descripción.
    cid = lr.get("data_cid")
    if _hay_foto(p, cid):
        # El hueco de la foto, con su tamaño desde el principio: cuando la
        # imagen llega no mueve nada.
        return (f'<div class="aim-lugar aim-lugar-con-foto">'
                f'<div class="aim-lugar-cuerpo">{"".join(partes)}</div>'
                f'<figure class="aim-lugar-foto" data-lugar="{_esc(cid)}">'
                f'<span class="aim-foto-caja"></span>'
                f'<figcaption class="aim-foto-autor"></figcaption></figure></div>')
    return f'<div class="aim-lugar">{"".join(partes)}</div>'


def _hay_foto(p: _Pintor, cid) -> bool:
    if p.con_foto is None or not isinstance(cid, str) or not cid:
        return False
    try:
        return bool(p.con_foto(cid))
    except Exception:  # noqa: BLE001 - sin foto, la ficha de siempre
        return False


def _lista(p: _Pintor, items: list) -> str:
    lis = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        if it.get("local_result"):
            lis.append(f'<li class="aim-li-lugar">{_lugar(p, it)}{_hijos(p, it)}</li>')
            continue
        cuerpo = p.bloque_inline(it) if it.get("snippet") else p.chip(
            it.get("reference_indexes"))
        lis.append(f"<li>{cuerpo}{_hijos(p, it)}</li>")
    return f"<ul>{''.join(lis)}</ul>" if lis else ""


def _hijos(p: _Pintor, b: dict) -> str:
    return _lista(p, b.get("list")) if b.get("list") else ""


def _tabla(p: _Pintor, b: dict) -> str:
    filas = b.get("detailed")
    if not isinstance(filas, list) or not filas:
        filas = [[{"snippet": c} for c in fila] for fila in b.get("table") or []]
    out = []
    for n, fila in enumerate(filas):
        tag = "th" if n == 0 else "td"
        celdas = "".join(
            f"<{tag}>{p.bloque_inline(c) if isinstance(c, dict) else ''}</{tag}>"
            for c in fila or [])
        out.append(f"<tr>{celdas}</tr>")
    if not out:
        return ""
    return f'<div class="tabla-scroll"><table>{"".join(out)}</table></div>'


def _video(b: dict) -> str:
    v = b.get("video") or {}
    url = v.get("link")
    if not _es_publicable(url):
        return ""
    return (f'<p class="aim-video"><a href="{_esc(url)}" target="_blank" '
            f'rel="noopener noreferrer">Ver video en {_esc(_host(url) or "")}</a></p>')


def _bloque(p: _Pintor, b: dict) -> str:
    tipo = b.get("type")
    if tipo == "heading":
        return f"<h4>{p.bloque_inline(b)}</h4>"
    if tipo == "list":
        return _lista(p, b.get("list"))
    if tipo == "table":
        return _tabla(p, b)
    out = f"<p>{p.bloque_inline(b)}</p>" if b.get("snippet") else ""
    return out + _video(b) + _hijos(p, b)


def _fuentes(p: _Pintor) -> str:
    """La lista de fuentes: título (con su enlace), medio y dominio, y el
    extracto que muestra Google."""
    if not p.refs:
        return ""
    lis = []
    for i, ref in enumerate(p.refs):
        titulo = ref.get("title") or p.etiqueta(i) or "Fuente"
        destino = p.destino(i)
        cab = (f'<a href="{_esc(destino)}" target="_blank" rel="noopener noreferrer">'
               f"{_esc(titulo)}</a>" if destino else _esc(titulo))
        dom = (p.fuentes.get(i + 1) or {}).get("dominio") or dominio_de_referencia(ref)
        if dom and _es_de_google(f"https://{dom}/"):
            dom = None
        medio = [x for x in (ref.get("source"), dom) if x]
        if len(medio) == 2 and medio[0].lower() == medio[1].lower():
            medio = medio[:1]
        meta = (f'<span class="aim-fuente-medio">{_esc(" · ".join(medio))}</span>'
                if medio else "")
        extracto = (f'<span class="aim-fuente-extracto">'
                    f'{_esc(ref["snippet"].replace(chr(92) + "n", " "))}</span>'
                    if ref.get("snippet") else "")
        lis.append(f'<li>{meta}<span class="aim-fuente-titulo">{cab}</span>{extracto}</li>')
    n = len(lis)
    rotulo = "1 fuente" if n == 1 else f"{n} fuentes"
    return (f'<details class="aim-fuentes"><summary>{rotulo}</summary>'
            f'<ol>{"".join(lis)}</ol></details>')


@dataclass(frozen=True)
class Vista:
    """El HTML de la respuesta y qué resaltados (índices de la lista que se
    pasó) quedaron sin dibujar."""
    html: str
    no_puestos: list[int]


def render(fuente: str, raw_item, resaltados: list[Resaltado],
           fuentes: list[dict] | None = None,
           con_foto: Callable[[str], bool] | None = None) -> Vista | None:
    """La respuesta de AI Mode dibujada desde el crudo, o `None` si el crudo
    no sirve (`crudo`).

    `fuentes`: las de la vista `fuentes` (C12), con `position` 1-based y,
    traducidas por `vistas.fuente`, `url` (la final, si se conoce) y
    `dominio`. `con_foto(data_cid)`: si la ficha de ese lugar lleva el hueco
    de la foto (`fotos_lugares.FotosDeLugares.mostrable`)."""
    d = crudo(raw_item)
    if d is None:
        return None
    refs = [r if isinstance(r, dict) else {} for r in d.get("references") or []]
    por_pos = {}
    for f in fuentes or []:
        if isinstance(f, dict) and isinstance(f.get("position"), int):
            por_pos[f["position"]] = f
    p = _Pintor(fuente or "", resaltados, refs, por_pos, con_foto)
    cuerpo = "".join(_bloque(p, b) for b in d["text_blocks"] if isinstance(b, dict))
    html_ = f'<div class="aim">{cuerpo}{_fuentes(p)}</div>'
    return Vista(html_, [i for i in range(len(resaltados)) if i not in p.puestos])


# ── Sin crudo: el texto limpio ────────────────────────────────────────────

def limpiar_texto(texto: str) -> str:
    """`answer_text` sin marcadores de cita (`[0]`, `\\[22.1\\]`), sin las
    marcas de destacado (`\\[Highlight start\\]`) y sin enlaces crudos de
    Google.

    Para cuando no hay crudo que dibujar. Lo quitado se reemplaza por
    espacios, uno por carácter, para que `pos_char` siga apuntando a lo
    mismo (como `ruido.enmascarar_ruido`)."""
    def tapar(m: re.Match) -> str:
        return " " * (m.end() - m.start())
    texto = _URL_DE_GOOGLE.sub(tapar, texto or "")
    texto = _DESTACADO_ESCAPADO.sub(tapar, texto)
    return _MARCADOR.sub(tapar, _CITA_ESCAPADA.sub(tapar, texto))


def leer_fuentes(valor) -> list[dict]:
    """Las fuentes de la fila, que pueden llegar como lista o como JSON."""
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            return []
    return [f for f in valor or [] if isinstance(f, dict)]
