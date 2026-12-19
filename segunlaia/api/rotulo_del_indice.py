"""El rótulo de «1 de N dimensiones», sobre el ÚNICO mapa del índice.

**Acá no hay mapa.** El mapa vive en `segunlaia/scoring/dimensiones.py` y es
el único del repo: siete dimensiones, con su número, su nombre, los reactivos
que las alimentan, su nivel y su zona, cruzado contra `reactivos.alpha.yaml`
por `verificar_contra_bateria()`. Este módulo solo lo PRESENTA.

── POR QUÉ ESTE ARCHIVO EXISTE Y NO TRAE NOMBRES ───────────────────────────

El panel tenía su propio mapa, derivado del
campo `dimension` de `data/reactivos.alpha.yaml`. Ese campo numera los
BLOQUES de la batería (1 categoría, 2 descripción, 3 riesgo, 4 recomendación
dirigida, 5 ficha), no las dimensiones del índice: el bloque 1 se parte en
tres dimensiones. Derivarlo de ahí daba cinco dimensiones donde hay siete, y
las tres de categoría salían fundidas en una sola llamada «Visibilidad».

Estaba mal de tres maneras a la vez, y las tres estaban en pantalla: el
ORDEN (la dimensión 2 no era la que el panel decía), la REDACCIÓN (dos
nombres con palabras de más) y el CONTEO (cinco contra siete). Cuál es cada
una se lee en el mapa; acá no se repite ni como ejemplo, que es la forma en
que se hizo la copia anterior. Ese archivo se borró. Lo que sobrevive es lo de acá, que es
PRESENTACIÓN y no mapa:

* los números en palabras, porque el rótulo los escribe así;
* la enumeración en castellano («a, b, c y d»);
* y la guarda de **callar antes que nombrar mal**, que es la pieza que el
  mapa de `scoring` no tiene en esta forma y que impide que una lista
  desactualizada se imprima sobre un total nuevo.

Un archivo que solo formatea no puede desincronizarse del mapa, porque no
tiene nada que sincronizar. Por eso no se llama `dimensiones.py`: si hubiera
dos archivos con ese nombre volveríamos al defecto que vinimos a arreglar.

── LA TRANSICIÓN QUE ESTÁ PASANDO AHORA MISMO ──────────────────────────────

`visibilidad_marca` (C11) se calculó con el modelo viejo y cada fila declara
`dimensiones_del_indice = 5`. El mapa tiene 7. Mientras las dos cosas no
coincidan, `otras_dimensiones()` devuelve `[]` A PROPÓSITO y el rótulo dice
el número que trae el dato sin enumerar las otras: «Visibilidad — 1 de las
cinco dimensiones del índice. Las otras cuatro no están medidas.»

Es la respuesta honesta, no una degradación: el dato declara un índice de
cinco y este mapa no puede nombrar las dimensiones de ESE índice. El día que
C11 escriba 7, la guarda deja de dispararse sola y el rótulo vuelve a
enumerar sin que nadie toque este archivo.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Sequence

from segunlaia.scoring import dimensiones as mapa

#: Cuántas dimensiones tiene el índice SEGÚN EL MAPA. Derivado, nunca un
#: literal: es el mismo valor que `scoring` deriva de su tupla. Ojo, no es lo
#: que declara el dato que servimos hoy — ver el docstring.
TOTAL_DEL_MAPA = mapa.DIMENSIONES_DEL_INDICE

# Los números en palabras. Viven acá —y no en `vistas.py`— porque las dos
# frases que los usan (el rótulo del panel y las no-promesas de la maqueta)
# cuentan lo mismo: cuántas dimensiones hay y cuántas faltan.
# Arranca en el 2 a propósito: 0 y 1 nunca se escriben en palabras en estas
# frases («las otras 0 no están medidas» no se dice, y «1 de las…» ya lleva
# su cifra), y ponerlos obligaría a decidir entre «uno» y «una» sin saber
# qué sustantivo viene detrás.
_PALABRAS = {
    2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis", 7: "siete",
    8: "ocho", 9: "nueve", 10: "diez",
}


def palabra(n: int) -> str:
    """`4` → «cuatro». Degrada a la cifra, nunca a un hueco."""
    return _PALABRAS.get(n, str(n))


def _plano(x: Any) -> str:
    """Minúsculas y sin tildes, para comparar un identificador con un nombre.

    La columna `dimension` de C11 trae slugs en minúscula; el mapa trae
    además el nombre de producto, con mayúscula inicial y tildes. Comparar
    en crudo dependería de que las dos escrituras coincidan, que es justo lo
    que no se puede garantizar entre una tabla y un texto editorial.

    El slug y el nombre se indexan por SEPARADO —ver `_POR_TEXTO`—, así que
    acá no hace falta convertir uno en el otro: alcanza con bajar la caja y
    sacar las tildes. (Ningún nombre de dimensión se escribe en este
    archivo, ni como ejemplo: hay un test que lee los comentarios.)
    """
    s = unicodedata.normalize("NFKD", str(x))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.strip().lower()


_POR_TEXTO = {}
for _d in mapa.DIMENSIONES:
    _POR_TEXTO[_plano(_d.clave)] = _d
    _POR_TEXTO[_plano(_d.nombre)] = _d
    _POR_TEXTO[_d.numero] = _d


def dimension_de(medida: Any) -> mapa.Dimension | None:
    """La dimensión que el dato está nombrando, o `None` si el mapa no la
    conoce.

    Acepta el número (`1`), el slug de C11 y el nombre de producto. `None`
    es un resultado válido y no un error: significa que no se puede afirmar
    nada, y quien pregunta tiene que callarse en vez de inventar.

    Es deliberado que esto NO use `mapa.por_clave()`, que levanta: en
    `scoring` un slug desconocido es un error de programa, y acá es un dato
    que llegó de una tabla. La misma diferencia que hay entre un `KeyError` y
    un `.get()`.
    """
    if isinstance(medida, bool) or medida is None:
        return None
    if isinstance(medida, int):
        return _POR_TEXTO.get(medida)
    return _POR_TEXTO.get(_plano(medida))


def otras_dimensiones(medida: Any, total: Any) -> list[str]:
    """Los NOMBRES de las dimensiones que no son la medida, o `[]`.

    **La guarda de presentación del panel**, y la razón por la que este
    archivo no desapareció al absorber el mapa de `scoring`. `[]` es la
    respuesta honesta en los dos casos en que nombrarlas sería mentir, y los
    dos se comprueban contra el DATO y no contra una suposición:

    * **El total no calza con el mapa.** `total` sale de
      `dimensiones_del_indice`, que viaja en cada fila de C11. Hoy dice 5 y
      el mapa tiene 7: enumerar sería afirmar una lista de siete nombres
      sobre un índice que el dato declara de cinco.
    * **La dimensión medida no está en el mapa.** Si el panel empezara a
      mostrar una dimensión que acá no tiene nombre, no se puede saber cuál
      excluir — y la lista incluiría a la que se está mirando, que es el
      error más visible posible en ese rótulo.

    Quien recibe `[]` dice el número («las otras cuatro no están medidas») y
    no enumera. Eso sigue siendo cierto.
    """
    d = dimension_de(medida)
    if d is None:
        return []
    try:
        total = int(total)
    except (TypeError, ValueError):
        return []
    return [x.nombre for x in mapa.otras(d.clave, total_declarado=total)]


def enumeradas(nombres: Sequence[str], *, minuscula: bool = False) -> str:
    """«a, b, c y d». Vacío si no hay nada que enumerar.

    `minuscula` baja la inicial para cuando la lista va DENTRO de una
    frase: ninguno de estos nombres es un nombre propio, así que
    «confiabilidad» en mitad de una oración es lo correcto y «Confiabilidad»
    es el nombre pegado sin mirar dónde cae.
    """
    xs = [(n[:1].lower() + n[1:]) if minuscula else n for n in nombres]
    if not xs:
        return ""
    if len(xs) == 1:
        return xs[0]
    return ", ".join(xs[:-1]) + " y " + xs[-1]


def frase_de_las_otras(medida: Any, total: Any) -> str:
    """«las otras seis —a, b, c…—» o, si no se pueden nombrar, «las otras
    cuatro».

    La frase que las dos no-promesas de la maqueta meten en medio de una
    oración. Se arma acá —y no en `coverage.py`— porque las dos formas, la
    que enumera y la que se calla, tienen que elegirse con el mismo criterio
    que el rótulo del panel: el mismo dato y la misma guarda, o son dos
    verdades conviviendo otra vez.
    """
    try:
        faltan = max(int(total) - 1, 0)
    except (TypeError, ValueError):
        return "las otras"
    otras = otras_dimensiones(medida, total)
    if not otras:
        return f"las otras {palabra(faltan)}"
    return (f"las otras {palabra(len(otras))} "
            f"—{enumeradas(otras, minuscula=True)}—")
