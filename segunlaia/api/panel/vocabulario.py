"""Los nombres legibles: el ÚNICO lugar donde un identificador se vuelve nombre.

El panel recibe identificadores técnicos —`google_ai_mode`,
`combustibles-gas`— porque es lo que trae la tabla. Ponerlos en pantalla es
pedirle al lector que hable el idioma de la base de datos. Traducirlos en
cada vista es peor: la séptima plataforma entraría con nombre en tres
pantallas y sin nombre en la cuarta, y nada se pondría rojo.

**Ninguno de los dos diccionarios se escribe acá.** Los dos se DERIVAN de la
declaración que ya existe en el repo, por la misma razón que el rótulo se
deriva de las filas: una tabla copiada es una tabla que se queda atrás.

- **Plataformas** → `segunlaia.api.maqueta.universe.SURFACES`, que es donde
  se declara una superficie de la medición (su `label` ya es su nombre de
  producto: «Google AI Mode», «ChatGPT»). Es el sitio obvio para la
  séptima: quien agrega una superficie la agrega ahí, y el panel la hereda
  sin tocar una línea.
- **Categorías** → `data/categories.alpha.yaml`, que trae un `name` por
  categoría y es el mismo archivo con el que el job arma las preguntas. No
  hay segunda lista que mantener. Las categorías retiradas de una medición
  anterior se nombran con su bloque `categorias_retiradas:`.

**Las dos fuentes fallan distinto, y por eso se tratan distinto.**

    dato que falta  (el YAML de `data/`)   →  DEGRADAR al identificador
    código que falta (un módulo del repo)  →  GRITAR al arrancar

Un `data/` incompleto es un entorno legítimo —una máquina sin el dump, el
YAML a medio escribir— y un 500 por una etiqueta sería peor que una celda
fea: `_categorias()` va envuelta y cacheada a propósito. Un módulo del
propio paquete que no importa no es un entorno: es un despliegue roto. Ahí
degradar ESCONDE el problema, y lo esconde del único lado que no sirve —el
panel arrancaría igual y volvería a pintar `google_ai_mode` y `chatgpt` en
crudo, o sea desharía en silencio una corrección visible, y el primero en
enterarse sería el cliente y no quien desplegó. Por eso el import de
`universe` es duro, de módulo y al tope del archivo: revienta al arrancar.
Hay tests que fijan las dos mitades del contraste.

**Degradación: el identificador, nunca un hueco.** Donde SÍ corresponde
degradar, se devuelve el identificador tal cual. Un panel que muestra
`copilot` es feo; uno que muestra una celda vacía es un panel roto.
"""
from __future__ import annotations

from contextvars import ContextVar
from functools import lru_cache
from typing import Mapping

# **Al arrancar, no al pintar.** Este import no va envuelto ni va adentro de
# la función: si el módulo se movió, el panel entero no importa y el
# despliegue se cae con el `ImportError` puesto, que es exactamente lo que
# tiene que pasar. Ver el contraste con `_categorias()` en el docstring.
#
# Se importa el MÓDULO, no el símbolo, porque `_plataformas()` lee
# `universe.SURFACES` en cada llamada: así el mapa sigue a la declaración
# viva y la derivación es testeable moviendo la declaración.
from segunlaia.api.maqueta import universe

# Un `SURFACES` renombrado también es código que falta, y sin esta línea se
# notaría recién al pintar, con un `AttributeError` adentro de una vista.
if not hasattr(universe, "SURFACES"):
    raise ImportError(
        "`segunlaia.api.maqueta.universe` ya no declara `SURFACES`: de ahí "
        "sale el nombre de producto de cada plataforma del panel. Sin eso "
        "la pantalla vuelve a mostrar `google_ai_mode` y `chatgpt` en "
        "crudo, así que el panel no arranca a propósito en vez de "
        "degradar en silencio."
    )


@lru_cache(maxsize=1)
def _plataformas() -> dict[str, str]:
    """`{platform: label}` leído de las superficies DECLARADAS.

    Cada plataforma aparece una sola vez en `SURFACES` —la identidad de una
    superficie es el par (platform, method), pero ninguna plataforma tiene
    hoy dos métodos—, así que el mapa es directo. Si alguna vez una tuviera
    dos, el último gana y las dos entradas dicen el mismo nombre de
    producto: el nombre es de la plataforma, no del método de captura.
    """
    return {
        s.platform: s.label
        for s in universe.SURFACES
        if s.platform and s.label
    }


@lru_cache(maxsize=1)
def _categorias() -> dict[str, str]:
    """`{category_id: name}` leído del YAML del universo.

    Envuelto a propósito: en un entorno sin `data/` —o con el archivo a
    medio escribir— esto devuelve un mapa vacío y el panel muestra los
    identificadores. Lo que no puede pasar es que el selector de categorías
    conteste 500 por una etiqueta.
    """
    try:
        from segunlaia.config import DATA_DIR, load_alpha_categories

        cats = load_alpha_categories(DATA_DIR / "categories.alpha.yaml")
    except Exception:
        return {}
    nombres = {c.category_id: c.name for c in cats if c.category_id and c.name}
    # Las RETIRADAS (`categorias_retiradas:` del mismo YAML) solo como
    # respaldo: las filas de una medición anterior todavía traen esos ids
    # (`combustibles-gas`) y se nombran igual. Una vigente siempre gana, y si
    # el bloque no se puede leer se degrada solo esto.
    try:
        from segunlaia.config import load_categorias_retiradas

        retiradas = load_categorias_retiradas(DATA_DIR / "categories.alpha.yaml")
    except Exception:
        retiradas = []
    for r in retiradas:
        nombres.setdefault(r.category_id, r.name)
    return nombres


def nombre_de_plataforma(plataforma: str | None) -> str:
    """«google_ai_mode» → «Google AI Mode». Sin nombre declarado, el id."""
    if not plataforma:
        return ""
    return _plataformas().get(plataforma, plataforma)


def plataformas_en_orden() -> list[dict]:
    """Las plataformas declaradas, `{id, nombre}`, en el orden de `SURFACES`."""
    return [{"id": p, "nombre": n} for p, n in _plataformas().items()]


#: Los nombres de rubro que declara quien sirve la petición, por encima del
#: YAML: los del manifiesto de un paquete de datos, que tiene que poder
#: levantarse sin el `data/` del repositorio. Lo fija, petición por
#: petición, la aplicación construida con `nombres_de_categoria`
#: (`create_panel_app`); fuera de ella vale `None` y nada cambia. Es una
#: variable de contexto y no un diccionario del módulo para que dos
#: aplicaciones en un mismo proceso (los tests) no se pisen.
NOMBRES_DECLARADOS: ContextVar[Mapping[str, str] | None] = ContextVar(
    "nombres_de_categoria_declarados", default=None)


def nombre_de_categoria(category_id: str | None) -> str:
    """«combustibles-gas» → «Combustibles y gas». Sin nombre, el id.

    Un nombre declarado para la petición (`NOMBRES_DECLARADOS`) gana; si no
    lo hay, el del YAML."""
    if not category_id:
        return ""
    declarados = NOMBRES_DECLARADOS.get()
    if declarados and declarados.get(category_id):
        return declarados[category_id]
    return _categorias().get(category_id, category_id)


def plataformas_sin_nombre(plataformas) -> list[str]:
    """Las que entrarían a la pantalla con su identificador puesto.

    Existe para el test que impide que la séptima plataforma llegue sin
    nombre: el panel degrada bien, pero degradar bien no es lo mismo que
    estar completo, y sin esto la única señal sería que alguien lo note en
    una captura.
    """
    declaradas = _plataformas()
    return sorted({p for p in plataformas if p and p not in declaradas})
