"""Las marcas que ninguna respuesta nombró: van al final, sin puesto.

Una marca **sin ninguna mención** en las preguntas de una dimensión no muestra
un puesto mezclado con las demás: va al final de la lista con la etiqueta
«Sin menciones». Una marca que sí fue nombrada y cuyo puntaje da 0 (por
ejemplo, todas sus menciones neutras) conserva su 0,0 y su puesto.

**Qué cuenta como «sin menciones».** Cero filas de `menciones` (con el matcher
del pin) de esa marca en las respuestas de los reactivos de la dimensión. No
sirve `presencia_efectiva = 0`: una mención más allá del carácter 1000 suma
puntaje y cero de presencia, y una mención neutra da puntaje 0 con presencia
distinta de cero. Una mención eliminada
por revisión humana cuenta acá como mención (la revisión no se lee); en la
corrida vigente ninguna marca queda en ese caso.

**Dónde vive la regla.** Acá, en un solo lugar: el store consulta qué marcas
no fueron nombradas (una vez por proceso) y reparte las filas ya ajustadas.
Nada se escribe en BigQuery: el puesto que guarda la tabla sigue siendo el de
todas las marcas del rubro, y este módulo lo recalcula entre las nombradas con
la misma regla de puesto estricto que usa scoring.

Lo que decide el equipo vive en dos constantes y en nada más:

* `ROTULO`: el texto de la etiqueta.
* `DE_CUENTA_SOLO_CON_MENCIONES`: el «de N» del puesto cuenta solo las marcas
  con menciones («8º de las 8 mencionadas») o todas las del rubro
  («8º de 17»).
"""
from __future__ import annotations

import unicodedata
from typing import Any, Iterable

# Nada de scoring se importa: la imagen del panel no copia esos módulos.
# `tests/api/panel/test_sin_menciones.py` exige que la copia de abajo (la
# regla de puesto) coincida con la de scoring.

#: Marcas que el producto decide no mostrar aunque tengan menciones: pares
#: `(rubro, marca)`. Se tratan como si no estuvieran en el rubro: no salen en
#: ninguna lista ni gráfico, no cuentan en el «de las N mencionadas» ni en el
#: puesto de las demás, ni en el promedio, ni en el «N marcas» del rubro.
#: **No faltan Farmacias Belén ni Eléctrica Carén:** se ocultan solo en el sitio
#: público, y las agrega el exportador al árbol público
#: (`PARCHE_OCULTAS_SOLO_PUBLICAS` en `publicacion/reglas.py`). Aquí, en el
#: panel interno, se ven.
OCULTAS_POR_DECISION: frozenset[tuple[str, str]] = frozenset({
    ("supermercados", "ekono"),
    ("comida-rapida", "alsea-chile"),
    ("farmacias", "farmacias-belen"),
    ("generacion-electrica", "electrica-caren"),
})


def es_oculta_por_decision(category_id: Any, brand_id: Any) -> bool:
    return (category_id, brand_id) in OCULTAS_POR_DECISION


def ocultas_por_decision_en(category_id: Any) -> set[str]:
    return {b for c, b in OCULTAS_POR_DECISION if c == category_id}


#: El texto que ve el usuario en lugar del puesto.
ROTULO = "Sin menciones"

#: `True`: el puesto se dice sobre las marcas con menciones («8º de las 8
#: mencionadas»). `False`: sobre todas las del rubro («8º de 17»).
DE_CUENTA_SOLO_CON_MENCIONES = True

#: Decimales con que se publica el puntaje; con ellos se deciden los empates.
#: Los mismos de las fórmulas vigentes (un test lo compara).
DECIMALES_DEL_PUESTO = 4


def de_del_puesto(fila: dict) -> int | None:
    """El N de «puesto de N» de una fila: el único lugar que lo decide."""
    if DE_CUENTA_SOLO_CON_MENCIONES and "marcas_con_menciones" in fila:
        return fila["marcas_con_menciones"]
    return fila.get("categoria_marcas")


def de_texto(de: int | None) -> str | None:
    """El «de N» suelto: «de las 8 mencionadas» (o «de 1 mencionada»)."""
    if de is None:
        return None
    if DE_CUENTA_SOLO_CON_MENCIONES:
        return "de 1 mencionada" if de == 1 else f"de las {de} mencionadas"
    return f"de {de} marcas"


def texto_del_puesto(puesto: int, de: int) -> str:
    """El puesto entero: «8º de las 8 mencionadas»."""
    if DE_CUENTA_SOLO_CON_MENCIONES:
        return f"{puesto}º {de_texto(de)}"
    return f"{puesto}º de {de}"


def sql_de_marcas_nombradas(tabla_menciones: str, tabla_respuestas: str) -> str:
    """Las marcas nombradas por categoría de fila, en `(category_id, brand_id)`.

    La categoría de la fila es la de la respuesta. Parámetros: `run_id`,
    `matcher_version` y `reactivos` (los de la dimensión del store).
    """
    return f"""
    WITH respuestas AS (
      SELECT response_id, category_id
      FROM `{tabla_respuestas}`
      WHERE run_id = @run_id AND level = 'category' AND status = 'ok'
        AND reactivo_id IN UNNEST(@reactivos)
    ),
    nombradas AS (
      SELECT DISTINCT r.category_id, m.brand_id
      FROM `{tabla_menciones}` m JOIN respuestas r USING (response_id)
      WHERE m.run_id = @run_id AND m.matcher_version = @matcher_version
        AND m.brand_id IS NOT NULL
    )
    SELECT category_id, brand_id FROM nombradas
    """


def puestos_por_puntaje(puntajes: dict[str, float], decimales: int
                        ) -> tuple[dict[str, int], dict[str, list[str]],
                                   dict[str, float]]:
    """La regla de puesto estricto de scoring: `(posicion, empatada_con,
    percentil)`. Comparten puesto solo los puntajes idénticos al redondeo
    publicado; el siguiente salta (1, 1, 3). Percentil de Hazen con el rango
    medio de los idénticos."""
    redondo = {b: round(p, decimales) for b, p in puntajes.items()}
    n = len(redondo)
    posicion, companeros, percentil = {}, {}, {}
    for b, p in redondo.items():
        mejores = sum(1 for q in redondo.values() if q > p)
        iguales = sorted(x for x, q in redondo.items() if q == p and x != b)
        posicion[b] = mejores + 1
        companeros[b] = iguales
        rango = mejores + 1 + len(iguales) / 2.0
        percentil[b] = (n - rango + 0.5) / n * 100.0
    return posicion, companeros, percentil


def _clave_alfabetica(nombre: Any) -> tuple[str, str]:
    """Orden alfabético de lectura: sin tildes y sin mayúsculas, con el nombre
    original para desempatar."""
    base = unicodedata.normalize("NFD", str(nombre or ""))
    sin_tildes = "".join(c for c in base if not unicodedata.combining(c))
    return sin_tildes.casefold(), str(nombre or "")


def ajustes_de_categoria(filas: Iterable[dict],
                         nombradas: set[str]) -> dict[str, dict]:
    """`{brand_id: ajuste}` de UNA categoría.

    `filas` son las de la dimensión (`brand_id`, `puntaje`); `nombradas` es el
    conjunto de marcas con alguna mención. El puesto, el empate y el
    percentil se recalculan entre las nombradas con `puestos_por_puntaje`,
    la regla de scoring.
    """
    filas = list(filas)
    con = {f["brand_id"]: f["puntaje"] for f in filas
           if f["brand_id"] in nombradas}
    posicion, companeros, percentil = (
        puestos_por_puntaje(con, DECIMALES_DEL_PUESTO) if con
        else ({}, {}, {}))
    salida: dict[str, dict] = {}
    for f in filas:
        b = f["brand_id"]
        if b in con:
            salida[b] = {
                "sin_menciones": False,
                "posicion_categoria": posicion[b],
                "empatada_con": companeros[b],
                "percentil_en_categoria": percentil[b],
                "marcas_con_menciones": len(con),
            }
        else:
            salida[b] = {
                "sin_menciones": True,
                "posicion_categoria": None,
                "empatada_con": [],
                "percentil_en_categoria": None,
                "marcas_con_menciones": len(con),
            }
    return salida


def ajustes_de_dimension(filas: Iterable[dict],
                         nombradas: set[tuple[str, str]]
                         ) -> dict[tuple[str, str], dict]:
    """`{(category_id, brand_id): ajuste}` de todas las filas de la dimensión."""
    por_cat: dict[str, list[dict]] = {}
    for f in filas:
        if es_oculta_por_decision(f["category_id"], f["brand_id"]):
            continue
        por_cat.setdefault(f["category_id"], []).append(f)
    salida: dict[tuple[str, str], dict] = {}
    for cid, fs in por_cat.items():
        de_cat = {b for (c, b) in nombradas if c == cid}
        for b, a in ajustes_de_categoria(fs, de_cat).items():
            salida[(cid, b)] = a
    return salida


def sin_menciones_de(ajustes: dict[tuple[str, str], dict],
                     category_id: str) -> set[str]:
    """Las marcas de una categoría que ninguna respuesta nombró."""
    return {b for (c, b), a in ajustes.items()
            if c == category_id and a["sin_menciones"]}


def aplicar(fila: dict, ajustes: dict[tuple[str, str], dict]) -> dict:
    """La fila con el ajuste puesto. Una fila sin categoría o sin marca (no
    es una fila de la dimensión) pasa tal cual; una con ellas y sin ajuste es
    una selección que no cuadra con la consulta de menciones y falla fuerte."""
    cid, bid = fila.get("category_id"), fila.get("brand_id")
    if cid is None or bid is None:
        return fila
    try:
        salida = {**fila, **ajustes[(cid, bid)]}
        quitadas = len(ocultas_por_decision_en(cid))
        if quitadas and fila.get("categoria_marcas") is not None:
            # El total del rubro no cuenta a las que no se muestran.
            salida["categoria_marcas"] = fila["categoria_marcas"] - quitadas
        return salida
    except KeyError:
        raise LookupError(
            f"la fila {bid!r} de {cid!r} no está en el cálculo de marcas "
            "nombradas: la selección del panel no coincide con la consulta "
            "de menciones") from None


def ordenar(filas: list[dict]) -> list[dict]:
    """Las nombradas por puntaje (de mayor a menor) y las demás al final, por
    orden alfabético."""
    return sorted(filas, key=lambda f: (
        bool(f.get("sin_menciones")),
        0 if f.get("sin_menciones") else -(f.get("puntaje") or 0),
        _clave_alfabetica(f.get("nombre")) if f.get("sin_menciones")
        else (f.get("nombre") or "", "")))
