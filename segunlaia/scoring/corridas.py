"""Registro de corridas — qué es cada `run_id`, y qué se puede comparar con qué.

`segunlaia.menciones` (C10) cubre **todas** las corridas: el matcher es gasto
cero y el texto ya está pagado, así que detectar menciones espontáneas en el
corpus viejo sale gratis. Pero *tener menciones* y *poder rankear* no son lo
mismo, y este módulo existe para que la diferencia no dependa de que alguien
se acuerde.

Las dos trampas que este registro previene
------------------------------------------

**1 · El puntaje de Visibilidad NO es comparable entre corridas.** No es una
sutileza de método: el denominador es literalmente otro. `alpha-v1-20260919`
midió 427 marcas en 55 categorías con los reactivos 1.1 y 1.3;
`run-poc-20260829-1` midió 20 marcas en 3 categorías con los prompts P1/P2,
que ni siquiera preguntan lo mismo. Una marca puede "subir" entre corridas
solo porque su categoría pasó de tener 3 competidores a tener 11.

Graficar una serie de tiempo con esos puntos lado a lado produce un gráfico
que parece una tendencia y es un cambio de instrumento.

**2 · Tres corridas son pruebas de infraestructura, no medición.**
`ensayo-gemini-2`, `lente-smoke-20260912-1903` y `sonda-scraped-20260922`
suman 157 respuestas de humo. Sus menciones se persisten —cuestan cero y
sirven para depurar— pero **no entran en ninguna métrica**, y
`exigir_medicion` lo hace cumplir en vez de confiar en que se lea este
párrafo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

#: Baterías de preguntas. Dos corridas solo son comparables si comparten
#: batería **y** universo.
ALPHA = "alpha"              # 13 reactivos, universo de 427 marcas / 55 categorías
BETA = "beta"                # batería v2: los mismos reactivos de categoría 1.1–1.4
POC = "poc"                  # P1–P7, universo de 20 marcas
EXPERIMENTO = "experimento"  # Lente de Audiencia, variantes de P3

MEDICION = "medicion"
TECNICA = "tecnica"


class CorridaDesconocida(KeyError):
    """Un `run_id` que no está declarado acá.

    Se levanta a propósito en vez de asumir un default: una corrida nueva que
    aparece sin registrarse es exactamente el momento en que hay que decidir
    si entra a las métricas, y con qué se puede comparar.
    """


class CorridaNoComparable(ValueError):
    """Se pidió una métrica sobre una corrida que no la admite."""


@dataclass(frozen=True)
class Corrida:
    run_id: str
    tipo: str            # MEDICION | TECNICA
    bateria: str         # ALPHA | POC | EXPERIMENTO
    marcas: int          # marcas distintas en la corrida (0 = solo categoría)
    categorias: int
    superficies: int
    nota: str
    #: Categorías del universo que esta corrida NO pregunta como rubro, y el
    #: rubro preguntado en que se puntúan sus marcas: pares `(no_preguntada,
    #: rubro)` (tupla y no dict: la corrida es inmutable). La no preguntada no tiene corpus propio ni filas en el
    #: índice; sus marcas entran al universo del rubro, que se calcula con
    #: sus propias respuestas (`categorias.con_puntuadas_en`).
    puntuadas_en: tuple[tuple[str, str], ...] = field(default=())


#: Contado contra `raw_responses` el 2026-09-23, no copiado de la documentación.
CORRIDAS: dict[str, Corrida] = {
    "run-poc-20260829-1": Corrida(
        "run-poc-20260829-1", MEDICION, POC, 20, 3, 4,
        "POC 1.0, batería completa P1–P7, scraped."),
    "run-poc-20260830-2-cat": Corrida(
        "run-poc-20260830-2-cat", MEDICION, POC, 0, 11, 4,
        "POC 1.0, categorías nuevas (D9). Solo nivel categoría, P1/P2."),
    "run-poc11-api-search-1": Corrida(
        "run-poc11-api-search-1", MEDICION, POC, 20, 14, 4,
        "POC 1.1 con búsqueda web, API oficial."),
    "run-poc11-api-nosearch-1": Corrida(
        "run-poc11-api-nosearch-1", MEDICION, POC, 20, 14, 3,
        "POC 1.1 sin búsqueda: el modo memoria del modelo."),
    "lente-smoke-20260912-1903": Corrida(
        "lente-smoke-20260912-1903", TECNICA, EXPERIMENTO, 1, 0, 1,
        "Smoke del Experimento Lente de Audiencia. 16 filas."),
    "lente-full-20260912": Corrida(
        "lente-full-20260912", MEDICION, EXPERIMENTO, 20, 0, 3,
        "Experimento Lente de Audiencia completo. 13 condiciones sobre P3; "
        "las 540 filas `status='induction'` quedan fuera del scoring."),
    "ensayo-gemini-2": Corrida(
        "ensayo-gemini-2", TECNICA, ALPHA, 0, 34, 1,
        "Ensayo del nivel categoría de la batería Alpha antes del barrido. "
        "Una sola superficie, cobertura parcial."),
    "alpha-v1-20260919": Corrida(
        "alpha-v1-20260919", MEDICION, ALPHA, 427, 55, 6,
        "Medición Alpha v1: el universo completo. La única con los 13 "
        "reactivos sobre las 427 marcas."),
    "sonda-scraped-20260922": Corrida(
        "sonda-scraped-20260922", TECNICA, ALPHA, 0, 1, 2,
        "Sonda de la superficie scrapeada (copilot). 8 filas."),
    "beta-v1-20261119": Corrida(
        "beta-v1-20261119", MEDICION, BETA, 472, 57, 6,
        "Edición beta (v2), proyecto mi-proyecto. Universo de main "
        "u-af08657d80bc (472 marcas, 57 rubros puntuables); se captura por "
        "etapas con el mismo run_id (paso A: preguntas de rubro; paso B: "
        "preguntas de marca). Alimentos se pregunta SOLO con la categoría "
        "`alimentos`, y las marcas de carnes-avicola y lacteos, que no se "
        "preguntan, se puntúan en ella.",
        puntuadas_en=(("carnes-avicola", "alimentos"),
                      ("lacteos", "alimentos"))),
}

CORRIDAS_TECNICAS = frozenset(
    r for r, c in CORRIDAS.items() if c.tipo == TECNICA)
CORRIDAS_DE_MEDICION = frozenset(
    r for r, c in CORRIDAS.items() if c.tipo == MEDICION)


#: Variable con la ruta de un YAML de corridas propias: las de quien mide en
#: su propio proyecto, sin editar este módulo. Cada elemento de la lista es
#: una corrida de medición:
#:
#:     - run_id: mi-medicion-2027-01
#:       bateria: beta            # alpha | beta (las del índice)
#:       nota: Un rubro, seis superficies.
#:       puntuadas_en: {}         # opcional (ver `Corrida.puntuadas_en`)
#:
#: Se lee en cada consulta, no al importar: así un test o un proceso que
#: cambia la variable no queda con el registro de antes.
VARIABLE_CORRIDAS_PROPIAS = "CORRIDAS_PROPIAS"
_CAMPOS_PROPIOS = {"run_id", "bateria", "nota", "puntuadas_en", "tipo",
                   "marcas", "categorias", "superficies"}


class CorridasPropiasInvalidas(ValueError):
    """El YAML de `CORRIDAS_PROPIAS` no se puede usar tal como está."""


def corridas_propias(env=None) -> dict[str, Corrida]:
    """Las corridas del YAML de `CORRIDAS_PROPIAS`; `{}` sin la variable."""
    env = os.environ if env is None else env
    ruta = (env.get(VARIABLE_CORRIDAS_PROPIAS) or "").strip()
    if not ruta:
        return {}
    archivo = Path(ruta)
    if not archivo.is_file():
        raise CorridasPropiasInvalidas(
            f"{VARIABLE_CORRIDAS_PROPIAS}={ruta}: el archivo no existe.")
    import yaml
    datos = yaml.safe_load(archivo.read_text(encoding="utf-8"))
    if not isinstance(datos, list):
        raise CorridasPropiasInvalidas(
            f"{ruta}: se espera una lista de corridas (cada una con run_id, "
            f"bateria y nota).")
    out: dict[str, Corrida] = {}
    for i, d in enumerate(datos):
        donde = f"{ruta}, corrida {i + 1}"
        if not isinstance(d, dict):
            raise CorridasPropiasInvalidas(f"{donde}: no es un mapa.")
        sobran = sorted(set(d) - _CAMPOS_PROPIOS)
        if sobran:
            raise CorridasPropiasInvalidas(f"{donde}: campos desconocidos {sobran}.")
        run_id = str(d.get("run_id") or "").strip()
        if not run_id:
            raise CorridasPropiasInvalidas(f"{donde}: falta run_id.")
        if run_id in CORRIDAS:
            raise CorridasPropiasInvalidas(
                f"{donde}: {run_id!r} ya está en el registro del código; "
                f"use otro run_id.")
        if run_id in out:
            raise CorridasPropiasInvalidas(f"{donde}: run_id {run_id!r} repetida.")
        if d.get("tipo", MEDICION) != MEDICION:
            raise CorridasPropiasInvalidas(
                f"{donde}: tipo {d.get('tipo')!r}; una corrida propia es "
                f"siempre de medición ({MEDICION!r}).")
        if d.get("bateria") not in BATERIAS_DEL_INDICE:
            raise CorridasPropiasInvalidas(
                f"{donde}: bateria {d.get('bateria')!r}; debe ser una de "
                f"{list(BATERIAS_DEL_INDICE)}.")
        nota = str(d.get("nota") or "").strip()
        if not nota:
            raise CorridasPropiasInvalidas(f"{donde}: falta nota.")
        puntuadas_en = d.get("puntuadas_en") or {}
        if not isinstance(puntuadas_en, dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in puntuadas_en.items()):
            raise CorridasPropiasInvalidas(
                f"{donde}: puntuadas_en es un mapa «categoría no preguntada: "
                f"rubro en que se puntúan sus marcas».")
        out[run_id] = Corrida(
            run_id, MEDICION, d["bateria"], int(d.get("marcas") or 0),
            int(d.get("categorias") or 0), int(d.get("superficies") or 0),
            nota, puntuadas_en=tuple(puntuadas_en.items()))
    return out


def registradas(env=None) -> dict[str, Corrida]:
    """Las corridas del código más las de `CORRIDAS_PROPIAS`."""
    return {**CORRIDAS, **corridas_propias(env)}


def corrida(run_id: str) -> Corrida:
    try:
        return registradas()[run_id]
    except KeyError as e:
        raise CorridaDesconocida(
            f"{run_id!r} no está en CORRIDAS. Decláralo en "
            f"segunlaia/scoring/corridas.py (o, en una medición propia, en "
            f"el YAML de {VARIABLE_CORRIDAS_PROPIAS}) antes de usarlo en una "
            f"métrica: hay que decidir si es medición o prueba, y con qué "
            f"compara."
        ) from e


def es_tecnica(run_id: str) -> bool:
    return corrida(run_id).tipo == TECNICA


def exigir_medicion(run_id: str) -> Corrida:
    """Compuerta para cualquier métrica. Levanta si la corrida es técnica."""
    c = corrida(run_id)
    if c.tipo == TECNICA:
        raise CorridaNoComparable(
            f"{run_id!r} es una prueba de infraestructura ({c.nota}), no una "
            f"medición. Sus menciones están en la tabla a propósito, pero no "
            f"entran en ninguna métrica.")
    return c


#: Baterías sobre las que el índice está definido: la Alpha y su sucesora
#: beta (v2), que conserva los reactivos de categoría 1.1–1.4 con su
#: significado. No son comparables entre sí (`comparables`): otra batería.
BATERIAS_DEL_INDICE = (ALPHA, BETA)


def puntuadas_en(run_id: str) -> dict[str, str]:
    """`Corrida.puntuadas_en` de una corrida registrada; `{}` si no lo está
    (los cálculos en memoria de los tests no registran su corrida)."""
    c = registradas().get(run_id)
    return {} if c is None else dict(c.puntuadas_en)


def exigir_bateria_alpha(run_id: str) -> Corrida:
    """Compuerta del indicador de Visibilidad sobre la batería Alpha.

    Visibilidad se define sobre los reactivos 1.1 y 1.3 del universo Alpha.
    Corriéndola sobre una corrida de la POC saldría un número —el código no
    se caería— y ese número no significaría nada comparable.

    Solo la Alpha. El pipeline del índice usa `exigir_bateria_del_indice`.
    """
    c = exigir_medicion(run_id)
    if c.bateria != ALPHA:
        raise CorridaNoComparable(
            f"{run_id!r} usa la batería {c.bateria!r} ({c.marcas} marcas, "
            f"{c.categorias} categorías), no la Alpha. Visibilidad no está "
            f"definida ahí: el denominador es otro.")
    return c


def exigir_bateria_del_indice(run_id: str) -> Corrida:
    """Compuerta del pipeline del índice (`poblar_indice`,
    `dimension_alpha`): la Alpha o su sucesora beta
    (`BATERIAS_DEL_INDICE`), que conserva los reactivos 1.1–1.4."""
    c = exigir_medicion(run_id)
    if c.bateria not in BATERIAS_DEL_INDICE:
        raise CorridaNoComparable(
            f"{run_id!r} usa la batería {c.bateria!r} ({c.marcas} marcas, "
            f"{c.categorias} categorías), no la Alpha ni la beta. El índice "
            f"no está definido ahí: el denominador es otro.")
    return c


def comparables(a: str, b: str) -> bool:
    """¿Las midió el MISMO instrumento? (misma batería y mismo universo)

    Es la precondición de cualquier comparación, no su permiso: dos corridas
    comparables pueden seguir siendo incomparables por otra razón.

    El único par que cumple hoy es `run-poc11-api-search-1` contra
    `run-poc11-api-nosearch-1` — y no son dos puntos en el tiempo sino los
    dos brazos de la misma medición, que es justo la comparación para la que
    la POC 1.1 se diseñó.

    **Para la batería Alpha no hay ningún par.** `alpha-v1-20260919` es la
    única medición con ese instrumento, así que la primera serie de tiempo
    posible es contra la Alpha v2.
    """
    ca, cb = corrida(a), corrida(b)
    if TECNICA in (ca.tipo, cb.tipo):
        return False
    return (ca.bateria == cb.bateria
            and ca.marcas == cb.marcas
            and ca.categorias == cb.categorias)
