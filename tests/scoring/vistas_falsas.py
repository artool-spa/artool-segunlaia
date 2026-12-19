"""`get_table` para los BigQuery falsos de los tests de `dimension_alpha`.

`dimension_alpha.cargar_polaridades` compara la lente de la vista desplegada
con la huella de la fórmula (`verificar_lente`) antes de leerla. Un cliente
falso sin `get_table` no puede pasar por ahí; con esto devuelve la definición
que el repo aplicaría para la semántica pedida.
"""
from __future__ import annotations

import types

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ

CORTE = "2026-11-03T00:00:00+00:00"


def view_query(tabla: str, semantica: str) -> str:
    """La `view_query` de la vista `tabla` con los jueces de `semantica`."""
    respuesta = semantica == P.SEMANTICA_RESPUESTA
    corte = CORTE if respuesta else None
    if tabla.endswith(RB.VISTA):
        v = RJ.juez_version if respuesta else RJ.juez_version_primera
        return RB.create_view_sql("p", "d", jueces=RJ.lente(v),
                                  decisiones_desde=corte)
    if tabla.endswith(B.VISTA_VIGENTE):
        v = P.juez_version if respuesta else P.juez_version_primera
        return B.create_view_vigente_sql("p", "d", P.lente(v),
                                         decisiones_desde=corte)
    raise KeyError(tabla)


def get_table(semantica: str):
    """Un `get_table(ref)` que contesta con la vista de `semantica`."""
    return lambda ref: types.SimpleNamespace(view_query=view_query(ref,
                                                                   semantica))
