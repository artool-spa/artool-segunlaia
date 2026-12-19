"""La cartera de la ficha de marca (contrato C22 §8).

Una cartera es la marca de la ficha más las marcas de su categoría que la
persona eligió como su competencia directa. El panel la compara contra el
promedio simple de **solo esas marcas**, con la misma regla que el promedio de
la categoría (C22 §1): una superficie que no nombra a una marca aporta su 0.

Aquí está lo que no depende del almacén: leer la lista pedida, decidir qué
marcas entran y armar el reparto de fuentes citadas de la cartera. Las
consultas las hace `app.py` con el store de cada dimensión.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

#: Cuántas marcas, además de la de la ficha, puede tener una cartera. Las que
#: pasan del tope se ignoran (y se devuelven en `ignoradas`). El front tiene
#: la misma constante (`TOPE_DE_CARTERA` en `app.js`); un test las compara.
TOPE_DE_CARTERA = 10

#: El largo máximo de un identificador de marca que se acepta en la lista. Uno
#: más largo no es una marca: se ignora sin consultarlo.
LARGO_MAXIMO_DE_ID = 80


def marcas_pedidas(crudo: str | None) -> list[str]:
    """`"a,b, c,,a"` → `["a", "b", "c"]`: sin vacíos ni repetidas, en el
    orden en que llegaron."""
    vistas: list[str] = []
    for parte in (crudo or "").split(","):
        b = parte.strip()
        if b and b not in vistas:
            vistas.append(b)
    return vistas


def elegir_miembros(brand_id: str, pedidas: Iterable[str],
                    de_la_categoria: Iterable[str]) -> tuple[list[str], list[str]]:
    """Las marcas de la cartera y las pedidas que no entran.

    La marca de la ficha va siempre primero. Entra una marca pedida si tiene
    fila en la categoría de la ficha y no se pasó el tope; la propia marca,
    una marca de otra categoría, una que no existe o una de más se devuelven
    en `ignoradas`, para que la pantalla las quite de la dirección.
    """
    validas = set(de_la_categoria)
    miembros, ignoradas = [brand_id], []
    for b in pedidas:
        if (b == brand_id or b not in validas or len(b) > LARGO_MAXIMO_DE_ID
                or len(miembros) - 1 >= TOPE_DE_CARTERA):
            ignoradas.append(b)
        else:
            miembros.append(b)
    return miembros, ignoradas


def dimension_de_cartera(clave: str, nombre: str, con_signo: bool,
                         filas: Iterable[Mapping], miembros: list[str],
                         promedio: dict | None) -> dict[str, Any]:
    """Una dimensión de la cartera: el puntaje de cada marca (`null` si no
    tiene fila en esa dimensión) y el promedio de las que la tienen."""
    por_id = {f.get("brand_id"): f.get("puntaje") for f in filas}
    return {
        "clave": clave,
        "nombre": nombre,
        "escala": "con_signo" if con_signo else "cero_a_cien",
        "promedio": promedio,
        "marcas": [{"brand_id": b, "puntaje": por_id.get(b)} for b in miembros],
    }


def fuentes_de_cartera(origenes: list[tuple[str, str, dict | None]]) -> dict[str, Any]:
    """El reparto de las citas por tipo de fuente de cada marca de la cartera
    y su promedio simple.

    `origenes` es `[(brand_id, nombre, respuesta de C17 o None)]`. Cada marca
    pesa lo mismo: el promedio de un tipo es la media de su porcentaje en las
    marcas que tienen citas, así que los porcentajes del promedio suman 100.
    Una marca sin citas (o cuyas fuentes no se pudieron leer) queda fuera del
    promedio y lo dice `hay_datos`.
    """
    tipos: list[dict[str, str]] = []
    marcas = []
    for brand_id, nombre, o in origenes:
        con = bool(o and o.get("hay_datos") and o.get("total"))
        if con and not tipos:
            tipos = [{"id": c["id"], "nombre": c["nombre"]} for c in o["categorias"]]
        marcas.append({
            "brand_id": brand_id, "nombre": nombre, "hay_datos": con,
            "total": int(o.get("total") or 0) if o else 0,
            # De las citas y no del `porcentaje` de C17, que viaja redondeado.
            "porcentajes": ({c["id"]: 100.0 * int(c["citas"]) / int(o["total"])
                             for c in o["categorias"]} if con else {}),
        })
    con_datos = [m for m in marcas if m["hay_datos"]]
    promedio = None
    if con_datos:
        promedio = {
            "marcas": len(con_datos),
            "porcentajes": {
                t["id"]: sum(m["porcentajes"].get(t["id"], 0.0) for m in con_datos) / len(con_datos)
                for t in tipos},
        }
    return {"tipos": tipos, "marcas": marcas, "promedio": promedio}
