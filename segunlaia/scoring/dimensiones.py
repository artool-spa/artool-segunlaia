"""Las 7 dimensiones del índice Según la IA y qué reactivo alimenta a cada una.

**El mapa sale de `data/reactivos.alpha.yaml` (bloque `dimensiones:` + el
`dimension_indice` de cada reactivo). Acá no se declara: se lee.** Antes vivía
en tres copias desincronizadas, después en una copia declarada acá, y desde el
PR #13 el YAML es la fuente. Este módulo lo envuelve en el vocabulario del
índice —`Dimension`, `Zona` con su motivo— y expone la API que el panel
consume.

⚠️ LO QUE ESTE MÓDULO YA NO VERIFICA, Y DÓNDE SE VERIFICA AHORA
---------------------------------------------------------------
`verificar_contra_bateria()` cruzaba un mapa **declarado acá** contra el YAML.
Con el mapa saliendo del YAML, ese cruce compararía el archivo consigo mismo:
pasaría siempre, dejaría de proteger, y **nada se pondría rojo**. Es la misma
forma que un `--dry-run` que da 571 contra 571. Así que el cruce no se
conserva por las dudas — se reparte, y queda escrito dónde cayó cada parte:

| Qué protegía el cruce | Dónde vive ahora |
| :- | :- |
| Todo reactivo activo entra en exactamente una dimensión | `config.load_reactivos` — FK `dimension_indice` + huérfanos. Y «exactamente una» pasó a ser **cierto por construcción**: un reactivo declara UN slug, no una lista. |
| Ninguna dimensión nombra un reactivo que no existe | Por construcción: la relación va del reactivo a la dimensión, no al revés. No hay cómo nombrar uno inexistente. |
| Ninguna dimensión mezcla niveles | `config.load_reactivos` — `r.level == dims[r.dimension_indice].nivel`, reactivo por reactivo, que implica que ninguna mezcla. |
| Numeración sin huecos ni repetidos | `config.load_dimensiones_indice` — `orden` tiene que ser 1..N. |
| Ninguna dimensión sin reactivos | `config.load_reactivos` — `vacias`. |

**Lo que queda acá es lo que el YAML NO garantiza por construcción**, y es por
eso que `verificar_contra_bateria()` sigue existiendo: la zona pública como
prefijo sin salto, el formato del slug —que es VALOR DE DATO en BigQuery— y
que cada zona del YAML tenga un motivo declarado.

**Y lo que ninguna de las dos cosas protege es que el YAML siga diciendo lo
que se fijó.** Eso no se puede verificar desde adentro del YAML por
definición. La segunda fuente independiente es la tabla pineada
`MAPA_DE_LAS_SIETE` en `tests/scoring/test_dimensiones.py` (y `MAPA_CERRADO` en
`tests/test_dimensiones_indice.py`, del lado de T1): no son cifras derivadas
que puedan cambiar solas, son **la decisión misma**. Si el YAML se aparta de
ellas el test se cae aunque el YAML y este módulo estén perfectamente de
acuerdo entre sí. Esa es la única pata del esquema que no es tautológica, y
por eso es la que hay que defender de un «arreglo» que la actualice para que
pase.

Ninguna dimensión mezcla niveles
--------------------------------
Una dimensión es de **categoría** (se pregunta por el rubro y se mide quién
aparece) o de **marca** (se pregunta por la marca y se mide qué se dice de
ella). Mezclarlas haría un promedio de dos cosas que no se promedian. Lo
impide el cargador del YAML, reactivo por reactivo.

Zona pública y zona privada
---------------------------
No es una bandera de permisos: es una propiedad del contenido. **La
única privada, D7, es la que puede mostrar algo adverso sobre la marca:**
recoge controversias, sanciones y quejas. D6 (la ficha de hechos: sitio
oficial, fundación, controlador, gerente general) es pública: el panel la
muestra a los invitados.

El YAML declara la **etiqueta** (`zona: publica`); el **motivo** vive acá,
porque es prosa de producto y no dato de configuración. Viaja en el dato
(`Zona.motivo`) y no en un comentario, por la misma razón que `PROCEDENCIA` en
`pesos.py`: quien muestre la etiqueta tiene que poder decir por qué.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: **API estable.** Este módulo se importa desde fuera de `scoring` —el panel
#: borra su propio mapa y lee este—, así que lo de abajo no cambia de firma
#: sin avisar. Lo que no está acá es interno.
__all__ = [
    "Dimension", "Zona", "PUBLICA", "PRIVADA", "DIMENSIONES",
    "DIMENSIONES_DEL_INDICE", "VIGENTE", "ErrorDimensiones",
    "por_clave", "de_reactivo", "mapa_reactivos", "publicas", "privadas",
    "otras", "rotulo_cobertura", "descripcion_del_indice",
    "verificar_invariantes", "verificar_contra_bateria",
]

NIVEL_CATEGORIA = "categoria"
NIVEL_MARCA = "marca"

#: `level` de `reactivos.alpha.yaml` → nivel de dimensión. El YAML dice
#: 'category'/'brand'; acá se nombra en el vocabulario del índice.
_NIVEL_YAML = {"category": NIVEL_CATEGORIA, "brand": NIVEL_MARCA}


@dataclass(frozen=True)
class Zona:
    nombre: str
    motivo: str


PUBLICA = Zona(
    "publica",
    "Describe cómo la marca aparece y qué se recomienda. Nada de lo que mide "
    "puede ser adverso ni desmentible: es presencia y preferencia.")

PRIVADA = Zona(
    "privada",
    "Es una de las dos únicas dimensiones que pueden mostrar algo ADVERSO o "
    "EQUIVOCADO sobre la marca: controversias, sanciones y quejas por un "
    "lado, y hechos contrastables contra la realidad por el otro. Un error "
    "del modelo acá queda en evidencia con nombre y apellido, así que no se "
    "publica sin que la marca lo vea primero.")


@dataclass(frozen=True)
class Dimension:
    numero: int
    clave: str
    nombre: str
    reactivos: tuple[str, ...]
    nivel: str
    zona: Zona


class ErrorDimensiones(ValueError):
    """El mapa de dimensiones no cierra contra la batería."""


#: Etiqueta de zona del YAML → la `Zona` con su motivo. El YAML declara la
#: etiqueta; el motivo es prosa de producto y vive en código.
_ZONAS: dict[str, Zona] = {PUBLICA.nombre: PUBLICA, PRIVADA.nombre: PRIVADA}


def _construir(path=None) -> tuple[Dimension, ...]:
    """Arma el mapa desde el YAML. **Única fuente.**

    Cualquier inconsistencia interna del YAML ya la levantó el cargador de
    `config` (ver la tabla del docstring del módulo), así que acá no se
    revalida: revalidar sería comparar el archivo consigo mismo.
    """
    from segunlaia import config as cfg
    path = path or (cfg.DATA_DIR / "reactivos.alpha.yaml")
    dims = cfg.load_dimensiones_indice(path)
    reactivos = cfg.load_reactivos(path)
    por_dim: dict[str, list[str]] = {}
    for r in reactivos:
        por_dim.setdefault(r.dimension_indice, []).append(r.reactivo_id)
    salida = []
    for d in dims:
        zona = _ZONAS.get(d.zona)
        if zona is None:
            raise ErrorDimensiones(
                f"la dimensión {d.dimension_id!r} declara zona {d.zona!r} y "
                f"este módulo no tiene su MOTIVO. Una etiqueta de zona sin "
                f"motivo llega al panel como una palabra sin respaldo: "
                f"agrega la Zona acá, no saques la guarda. "
                f"Conocidas: {sorted(_ZONAS)}")
        salida.append(Dimension(
            numero=d.orden, clave=d.dimension_id, nombre=d.nombre,
            reactivos=tuple(sorted(por_dim.get(d.dimension_id, ()))),
            nivel=_NIVEL_YAML[d.nivel], zona=zona))
    return tuple(salida)


#: El mapa, cerrado por el equipo y **leído del YAML**. La zona pública se lee
#: D1..D6 sin salto: la privada queda al final a propósito, para que «las
#: seis públicas» sea un prefijo y no una lista con huecos. Esa propiedad el
#: YAML no la garantiza — la exige `verificar_invariantes()`.
DIMENSIONES: tuple[Dimension, ...] = _construir()

#: Cuántas dimensiones tiene el índice. **Derivado, nunca un literal**: el
#: valor que viaja en cada fila de C11 y el mapa de arriba no pueden
#: divergir, que es justo lo que pasó cuando decía 5 y la lista de nombres
#: decía otra cosa.
DIMENSIONES_DEL_INDICE = len(DIMENSIONES)

#: La dimensión que este dominio calcula hoy.
VIGENTE = DIMENSIONES[0]


def por_clave(clave: str) -> Dimension:
    for d in DIMENSIONES:
        if d.clave == clave:
            return d
    raise ErrorDimensiones(
        f"{clave!r} no es una dimensión; hay {[d.clave for d in DIMENSIONES]}")


def de_reactivo(reactivo_id: str) -> Dimension:
    """A qué dimensión alimenta un reactivo. **Lo que el panel necesitaba** y
    por lo que mantenía una tupla a mano."""
    for d in DIMENSIONES:
        if reactivo_id in d.reactivos:
            return d
    raise ErrorDimensiones(
        f"el reactivo {reactivo_id!r} no alimenta ninguna dimensión")


def mapa_reactivos() -> dict[str, str]:
    """`{reactivo_id: clave_de_dimension}` — la forma consumible del mapa."""
    return {r: d.clave for d in DIMENSIONES for r in d.reactivos}


def publicas() -> tuple[Dimension, ...]:
    return tuple(d for d in DIMENSIONES if d.zona is PUBLICA)


def privadas() -> tuple[Dimension, ...]:
    return tuple(d for d in DIMENSIONES if d.zona is PRIVADA)


def otras(clave: str, *, total_declarado: int | None = None
          ) -> tuple[Dimension, ...]:
    """Las dimensiones que NO son la que se está mirando.

    Es el rótulo más importante que el panel tiene en pantalla: «1 de las 7;
    las otras seis no están medidas». Enumerarlas mal es peor que no
    enumerarlas, porque un nombre equivocado en pantalla se lee como un dato.

    `total_declarado` es el `dimensiones_del_indice` que viene **en la fila**.
    Si no calza con este mapa, se devuelve una tupla **vacía**: significa que
    la fila fue escrita contra otra versión del índice y este módulo no puede
    nombrar sus dimensiones. El llamador puede seguir diciendo el número —que
    lo tiene en el dato— sin inventar nombres. La guarda es del panel y se
    conserva al absorber el módulo, no se pierde.
    """
    d = por_clave(clave)
    if total_declarado is not None and total_declarado != DIMENSIONES_DEL_INDICE:
        return ()
    return tuple(x for x in DIMENSIONES if x is not d)


def rotulo_cobertura(clave: str, total_declarado: int | None = None) -> str:
    """«Visibilidad: 1 de 7 dimensiones. Las otras seis —…— no se calculan.»

    Cuando `total_declarado` no calza, dice el número y **no** los nombres.
    """
    d = por_clave(clave)
    total = DIMENSIONES_DEL_INDICE if total_declarado is None else total_declarado
    resto = otras(clave, total_declarado=total_declarado)
    cabeza = f"{d.nombre}: 1 de {total} dimensiones del índice."
    if not resto:
        return (f"{cabeza} Las otras {total - 1} no se pueden nombrar desde "
                f"acá: la fila declara {total} dimensiones y este mapa tiene "
                f"{DIMENSIONES_DEL_INDICE}.")
    return (f"{cabeza} Las otras {len(resto)} —"
            + ", ".join(x.nombre for x in resto) + "— todavía no se calculan.")


def motivo_de_zona() -> str:
    """Las dos zonas con su motivo, para meter en la descripción de la
    columna `zona`. Se genera: el motivo vive en `Zona`, no en un `.md`."""
    return " ".join(f"'{z.nombre}': {z.motivo}" for z in (PUBLICA, PRIVADA))


def descripcion_del_indice() -> str:
    """Una línea por dimensión, para meter en la descripción de una columna.

    Se genera y no se escribe a mano: era la cuarta copia del mapa.
    """
    return " · ".join(f"D{d.numero} {d.nombre} ({'/'.join(d.reactivos)}, "
                      f"nivel {d.nivel}, zona {d.zona.nombre})"
                      for d in DIMENSIONES)


#: Slug de dimensión: **es VALOR DE DATO** — termina en la columna
#: `dimension` de `dimension_marca`, así que cambiarlo después es migrar
#: filas, no renombrar una variable.
_SLUG = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")

#: Artículos que NO van en un slug. Cinco de los siete ya eran sin artículo;
#: los dos que lo traían eran la excepción de su propia lista.
_ARTICULOS = ("_de_la_", "_del_", "_de_los_", "_de_las_", "_el_", "_la_")


def verificar_invariantes(dimensiones=None) -> None:
    """Las propiedades que el YAML **no garantiza por construcción**.

    Esto es lo que queda del viejo `verificar_contra_bateria()` después de que
    el mapa pasó a salir del YAML. Lo que se fue, se fue al cargador de
    `config` o quedó cierto por construcción — la tabla está en el docstring
    del módulo. Lo que quedó acá es lo que ningún cargador puede decidir
    mirando el YAML solo:

    1. **La zona pública es un prefijo sin salto.** Nada en el YAML impide
       declarar D3 privada y D4 pública; «las públicas» volvería a ser una
       lista con huecos que cada consumidor tiene que conocer de memoria.
    2. **El slug es un identificador apto para una columna de BigQuery**, y
       sin artículos. El YAML acepta cualquier string.
    3. **Cada zona tiene su motivo** — lo exige `_construir()` al armar, y se
       re-afirma acá para que borrar la guarda de allá ponga algo rojo.

    Lo que esto NO verifica, y hay que decirlo en vez de taparlo: **que el
    YAML siga diciendo lo que se fijó.** Ninguna propiedad interna puede
    decidir eso. La segunda fuente es la tabla pineada en los tests.
    """
    dims = DIMENSIONES if dimensiones is None else tuple(dimensiones)
    if not dims:
        raise ErrorDimensiones("el mapa quedó vacío")
    for d in dims:
        if not d.reactivos:
            raise ErrorDimensiones(f"D{d.numero} {d.nombre} sin reactivos")
        if not _SLUG.match(d.clave):
            raise ErrorDimensiones(
                f"{d.clave!r} no es un slug: es VALOR DE DATO en la columna "
                f"`dimension` de BigQuery, así que tiene que ser "
                f"[a-z0-9_] sin mayúsculas, acentos ni espacios")
        if any(a in f"_{d.clave}_" for a in _ARTICULOS):
            raise ErrorDimensiones(
                f"{d.clave!r} trae un artículo; los slugs van sin artículo "
                f"(C9) y cambiarlo después es migrar filas")
        if d.zona not in _ZONAS.values():
            raise ErrorDimensiones(
                f"D{d.numero} {d.nombre} tiene una zona sin motivo declarado")
    # **Ningún reactivo alimenta dos dimensiones.** Hoy es cierto por
    # construcción —`dimension_indice` es un escalar y `_construir()` hace un
    # `append` por reactivo—, pero la guarda se conserva porque el camino
    # para romperla es concreto: si el YAML gana una lista `reactivos:` por
    # dimensión, que es la forma natural de escribirlo, un id repetido
    # contaría dos veces en el índice sin que nada se queje. `mapa_reactivos()`
    # NO lo atajaría: devuelve un dict y el duplicado colapsa en silencio.
    visto: dict[str, int] = {}
    for d in dims:
        for r in d.reactivos:
            if r in visto:
                raise ErrorDimensiones(
                    f"el reactivo {r} alimenta D{visto[r]} y D{d.numero}; un "
                    f"reactivo entra en EXACTAMENTE una dimensión o cuenta "
                    f"dos veces en el índice")
            visto[r] = d.numero
    pub = [d.numero for d in dims if d.zona is PUBLICA]
    if pub != list(range(1, len(pub) + 1)):
        raise ErrorDimensiones(
            f"la zona pública tiene que ser un prefijo sin salto, es {pub}")


def verificar_contra_bateria(reactivos) -> None:
    """**DEPRECADO — ya no cruza nada, y ese es el punto.**

    Mientras el mapa se declaraba acá, esto lo cruzaba contra el YAML. Con el
    mapa saliendo del YAML, el cruce comparó el archivo consigo mismo: pasa
    siempre y no protege. Se conserva la firma porque es API que el panel
    importa, y delega en `verificar_invariantes()`, que sí verifica algo.

    `reactivos` se acepta y **se usa para una sola cosa**: confirmar que el
    cargador que produjo esa lista es el mismo que produjo este mapa. Si
    alguien carga la batería desde otro YAML y pasa esa lista acá, los
    reactivos no van a calzar y esto se cae — que es lo único honesto que
    todavía se puede cruzar.
    """
    verificar_invariantes()
    del_yaml = {r.reactivo_id for r in reactivos}
    mios = {r for d in DIMENSIONES for r in d.reactivos}
    if del_yaml != mios:
        raise ErrorDimensiones(
            f"la batería que se pasó no es la que armó este mapa — sobran "
            f"{sorted(del_yaml - mios)}, faltan {sorted(mios - del_yaml)}. "
            f"Este módulo lee {__name__.split('.')[0]}/data/"
            f"reactivos.alpha.yaml; si cargaste otro archivo, el mapa que "
            f"estás verificando no es el que vas a usar.")


# **Compuerta, no comentario.** Las invariantes se exigen al IMPORTAR y no
# solo en un test: el slug termina en la columna `dimension` de BigQuery, así
# que un YAML con un slug malformado o con la zona pública partida tiene que
# impedir que el módulo cargue, no producir filas que después hay que migrar.
verificar_invariantes()
