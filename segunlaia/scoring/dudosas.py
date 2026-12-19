"""Menciones dudosas por doble nombramiento: selección y alimentación.

Una respuesta que nombra la marca larga («Clínica Bupa») y además la corta
suelta («… y después llamé a Bupa») deja, en `alias-v6`, una fila de la corta
marcada `dudosa_por = <brand_id de la larga>` (C10). Esa fila no se da por
buena ni se descarta: entra al ciclo de jueces y de revisión humana.

Este módulo es **puro**: no llama a ningún juez, no lee ni escribe BigQuery.
Hace dos cosas, las dos independientes de cómo se enrute la duda hacia la
persona (esa decisión está abierta, ver C11 § «Doble nombramiento»):

* `plan_de_dudosas`: de las menciones de una corrida, cuáles son dudosas y
  cuáles de ellas todavía no tienen veredicto de los jueces. Una dudosa casi
  siempre es un ancla NUEVA: el ancla es `(run_id, response_id, brand_id,
  pos_char)` y la corta que sobrevive es la aparición suelta, cuyo `pos_char`
  suele ser otro que el de la primera aparición de `alias-v4`, la que quedaba
  dentro del nombre largo. Una etiqueta no se arrastra por cercanía
  (`polaridad.REGLA_REPOBLADO`), así que esas anclas nacen sin veredicto.
* `casos_para_jueces`: arma los `RespuestaCaso` que consume el juez de
  polaridad, restringidos a esas anclas, para pagar solo lo que falta.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Iterable, Mapping

from segunlaia.scoring.menciones import TIPO_ALIAS_COMPARTIDO, Mencion
from segunlaia.scoring.polaridad import (
    MencionCaso, RespuestaCaso, ancla_id,
)


@dataclass(frozen=True)
class Dudosa:
    """Una mención dudosa, con su ancla y la marca larga que la origina."""
    ancla_id: str
    response_id: str
    run_id: str
    brand_id: str
    pos_char: int
    mencion: str
    dudosa_por: str
    mencion_id: str
    matcher_version: str
    #: Clase de duda: `nombre_largo` o `alias_compartido`. `None`
    #: en una fila escrita antes de la columna (tipo desconocido).
    dudosa_tipo: str | None = None


@dataclass(frozen=True)
class PlanDeDudosas:
    dudosas: tuple[Dudosa, ...]
    #: Dudosas cuya ancla no tiene veredicto de los jueces: lo que falta pagar.
    a_juzgar: tuple[Dudosa, ...]
    #: Dudosas cuya ancla ya tiene veredicto: no se vuelven a juzgar.
    ya_juzgadas: tuple[Dudosa, ...]


def es_dudosa(m: Mencion) -> bool:
    """Predicado de la duda: `dudosa_por` no nulo. Es el que lleva la columna
    de C10; no se recalcula por otro camino."""
    return m.dudosa_por is not None


def dudosa_de(m: Mencion) -> Dudosa:
    if m.dudosa_por is None:
        raise ValueError(f"la mención de {m.brand_id!r} no es dudosa")
    return Dudosa(
        ancla_id=ancla_id(m.run_id, m.response_id, m.brand_id, m.pos_char),
        response_id=m.response_id, run_id=m.run_id, brand_id=m.brand_id,
        pos_char=m.pos_char, mencion=m.mencion, dudosa_por=m.dudosa_por,
        mencion_id=m.mencion_id, matcher_version=m.matcher_version,
        dudosa_tipo=m.dudosa_tipo)


def hermana_de(d: Dudosa, dudosas: Iterable[Dudosa]) -> Dudosa | None:
    """La fila hermana de una dudosa por alias compartido: la de la
    OTRA marca, misma respuesta y misma aparición. Es la que el consumidor
    marca «no es la marca» cuando la persona elige la marca de `d`.

    Es inequívoca solo si se cumple todo: `d` es `alias_compartido`; en la
    misma respuesta y corrida (`run_id`, `response_id`, `matcher_version`)
    hay EXACTAMENTE dos dudosas `alias_compartido` con ese `pos_char`; y cada
    una tiene como `dudosa_por` la `brand_id` de la otra. Con tres o más
    marcas en el mismo tramo, un `pos_char` distinto, o una fila sin
    `dudosa_tipo` (anterior a la columna), devuelve `None`: no se adivina, y
    el consumidor no debe ofrecer la decisión en un solo paso. Una dudosa
    `nombre_largo` nunca tiene hermana (la larga no es una duda suya).
    """
    if d.dudosa_tipo != TIPO_ALIAS_COMPARTIDO:
        return None
    grupo = [x for x in dudosas
             if x.dudosa_tipo == TIPO_ALIAS_COMPARTIDO
             and (x.run_id, x.response_id, x.matcher_version, x.pos_char)
             == (d.run_id, d.response_id, d.matcher_version, d.pos_char)]
    if len(grupo) != 2:
        return None
    otra = next((x for x in grupo if x.brand_id != d.brand_id), None)
    if (otra is None or d.dudosa_por != otra.brand_id
            or otra.dudosa_por != d.brand_id):
        return None
    return otra


def plan_de_dudosas(menciones: Iterable[Mencion],
                    anclas_con_veredicto: Iterable[str]) -> PlanDeDudosas:
    """Selecciona las dudosas y separa las que faltan por juzgar.

    `anclas_con_veredicto`: `ancla_id` que ya tienen veredicto de los jueces
    de producción (en la práctica, la lectura de `polaridad_consenso_vigente`;
    aquí es un conjunto, para que los tests no necesiten BigQuery).
    Determinista: ordena por `(response_id, pos_char, brand_id)`.
    """
    juzgadas = set(anclas_con_veredicto)
    todas = sorted((dudosa_de(m) for m in menciones if es_dudosa(m)),
                   key=lambda d: (d.response_id, d.pos_char, d.brand_id))
    return PlanDeDudosas(
        dudosas=tuple(todas),
        a_juzgar=tuple(d for d in todas if d.ancla_id not in juzgadas),
        ya_juzgadas=tuple(d for d in todas if d.ancla_id in juzgadas))


def casos_para_jueces(plan: PlanDeDudosas,
                      respuestas: Mapping[str, RespuestaCaso],
                      nombres: Mapping[str, str]) -> list[RespuestaCaso]:
    """`RespuestaCaso` con SOLO las anclas dudosas que faltan por juzgar.

    `respuestas`: `response_id` -> la respuesta (texto, plataforma, reactivo,
    categoría); su campo `menciones` se ignora. `nombres`: `brand_id` -> nombre
    de la marca (el juez ve de qué marca se trata, no la categoría).

    **Qué cambia respecto del camino de producción** (a confirmar con el equipo junto
    con la decisión de enrutamiento): el juez de polaridad recibe en estos
    casos solo las menciones dudosas marcadas, no todas las de la respuesta.
    El texto sigue entero, así que el nombre largo está a la vista, pero sin
    marca ⟦n⟧ porque su veredicto ya existe o es de otra ancla.

    Levanta si una dudosa apunta a una respuesta que no se entregó: sin texto
    no hay ventana que marcar, y callar dejaría anclas sin juzgar sin avisar.
    """
    por_respuesta: dict[str, list[Dudosa]] = {}
    for d in plan.a_juzgar:
        por_respuesta.setdefault(d.response_id, []).append(d)
    faltan = sorted(set(por_respuesta) - set(respuestas))
    if faltan:
        raise KeyError(f"faltan {len(faltan)} respuestas para juzgar, p. ej. "
                       f"{faltan[0]!r}")
    casos = []
    for rid in sorted(por_respuesta):
        ds = por_respuesta[rid]
        base = respuestas[rid]
        casos.append(dataclasses.replace(
            base,
            menciones=tuple(MencionCaso(
                brand_id=d.brand_id,
                marca_nombre=nombres.get(d.brand_id, d.brand_id),
                mencion=d.mencion, pos_char=d.pos_char,
                mencion_id=d.mencion_id) for d in ds),
            matcher_version=ds[0].matcher_version))
    return casos
