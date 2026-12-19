"""La vista previa de un rubro al compartirse (`/rubro/<id>`).

WhatsApp, las redes y los buscadores no ven el fragmento (`#/categoria/…`):
para ellos todas las páginas del panel eran la misma. `/rubro/<id>` sirve el
mismo `index.html` del panel con las etiquetas Open Graph de ese rubro, y el
front, al ver esa dirección, abre el rubro (`app.js`, `rubroDeLaDireccion`).

**Qué dice.** El título es «<Rubro> · <nombre del panel>». La descripción
es un texto fijo por rubro: «¿Qué marcas de <rubro> recomiendan las IA en
Chile? Míralo en <nombre del panel>.». No nombra marcas ni lleva cifras ni
posiciones, así que no consulta ningún dato (`descripcion` solo recibe el
nombre del rubro) y no puede quedar desactualizada ni dar por líder a quien
dejó de serlo.

**Todo lo que entra al HTML se escapa** (el nombre del rubro
incluido), y las etiquetas se reemplazan exactamente una vez: si
`index.html` cambia y una no está, falla a la vista en vez de servir una
página a medias.
"""
from __future__ import annotations

import html
import re
from urllib.parse import quote

#: Cómo se escribe el rubro a mitad de frase cuando la regla por omisión no
#: sirve. La regla baja la inicial y deja tal cual un nombre con otra
#: mayúscula (una sigla como «AFP» queda «AFP»); esta tabla es para los que
#: igual deben ir en minúscula. `test_og_por_rubro.py` fija la forma de CADA
#: rubro del catálogo: uno nuevo no pasa hasta que alguien revisa cómo se lee.
EN_FRASE: dict[str, str] = {
    "banca": "bancos",
    "forestal-celulosa": "empresas forestales y de celulosa",
    "grupos-holdings": "grupos o holdings",
    "mineria": "empresas mineras",
    "sanitarias": "empresas sanitarias",
}


def en_frase(category_id: str, nombre: str) -> str:
    """El nombre del rubro para ir a mitad de frase: «Clínicas y prestadores
    de salud» → «clínicas y prestadores de salud». Con otra mayúscula
    además de la inicial y sin excepción, queda tal cual: bajar una sigla
    es peor que dejar una mayúscula."""
    if category_id in EN_FRASE:
        return EN_FRASE[category_id]
    if not nombre or any(c.isupper() for c in nombre[1:]):
        return nombre
    return nombre[0].lower() + nombre[1:]


def descripcion(nombre_rubro: str, nombre_panel: str) -> str:
    """La frase de la vista previa (sin escapar). `nombre_rubro` va en su
    forma a mitad de frase (`en_frase`). Solo depende de los dos nombres."""
    return (f"¿Qué marcas de {nombre_rubro} recomiendan las IA en Chile? "
            f"Míralo en {nombre_panel}.")


def titulo(nombre_rubro: str, nombre_panel: str) -> str:
    return f"{nombre_rubro} · {nombre_panel}"


def url(origen: str, category_id: str) -> str:
    return f"{origen}/rubro/{quote(category_id, safe='')}"


#: Cada etiqueta que cambia, por su atributo identificador.
_ETIQUETAS = {
    "description": re.compile(r'<meta name="description" content="[^"]*">'),
    "og:title": re.compile(r'<meta property="og:title" content="[^"]*">'),
    "og:description": re.compile(r'<meta property="og:description" content="[^"]*">'),
    "og:url": re.compile(r'<meta property="og:url" content="[^"]*">'),
}
_TWITTER_CARD = '<meta name="twitter:card" content="summary_large_image">'


def _poner(pagina: str, patron: re.Pattern, nuevo: str) -> str:
    hallados = len(patron.findall(pagina))
    if hallados != 1:
        raise RuntimeError(
            f"index.html cambió: se esperaba una vez {patron.pattern!r} y hay "
            f"{hallados}. Ajustar `og_rubro.py`.")
    return patron.sub(lambda _m: nuevo, pagina, count=1)


def con_etiquetas(pagina: str, *, titulo_og: str, descripcion_og: str,
                  url_og: str) -> str:
    """`pagina` (el `index.html` ya renderizado) con las etiquetas del rubro.
    Escapa los tres valores."""
    t = html.escape(titulo_og, quote=True)
    d = html.escape(descripcion_og, quote=True)
    u = html.escape(url_og, quote=True)
    pagina = _poner(pagina, _ETIQUETAS["description"],
                    f'<meta name="description" content="{d}">')
    pagina = _poner(pagina, _ETIQUETAS["og:title"],
                    f'<meta property="og:title" content="{t}">')
    pagina = _poner(pagina, _ETIQUETAS["og:description"],
                    f'<meta property="og:description" content="{d}">')
    pagina = _poner(pagina, _ETIQUETAS["og:url"],
                    f'<meta property="og:url" content="{u}">')
    return _poner(pagina, re.compile(re.escape(_TWITTER_CARD)),
                  _TWITTER_CARD
                  + f'\n<meta name="twitter:title" content="{t}">'
                  + f'\n<meta name="twitter:description" content="{d}">'
                  + f'\n<link rel="canonical" href="{u}">')
