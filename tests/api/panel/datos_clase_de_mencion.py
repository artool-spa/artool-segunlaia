"""Datos de «Las respuestas de la IA» con la clase de cada mención.

Los de `datos_respuestas` más 1.3 en chatgpt: seis corridas —positiva, mixta,
pendiente (sin clase), eliminada (sin clase), una cuya fila es de otra marca
(sin clase) y una que no nombra a la marca— y la clase de `ch2-1` (1.2):
desaconsejada, más `ch2-2`, que no la nombra. Los usan `test_clase_de_mencion.py` y el arnés de navegador.
"""
from __future__ import annotations

from tests.api.panel.datos_panel import DATOS
from tests.api.panel.datos_respuestas import BID, _fila, filas

#: Las filas de la vista de consenso: dos con clase, una `pendiente`, una
#: eliminada y una de OTRA marca (las tres últimas no pueden pintar una clase),
#: y la de 1.2.
CLASES = [
    {"response_id": "ch3-1", "brand_id": BID, "plataforma": "chatgpt",
     "reactivo_id": "1.3", "valor": "positivo"},
    {"response_id": "ch3-2", "brand_id": BID, "plataforma": "chatgpt",
     "reactivo_id": "1.3", "valor": "mixto"},
    {"response_id": "ch3-3", "brand_id": BID, "plataforma": "chatgpt",
     "reactivo_id": "1.3", "valor": "pendiente"},
    {"response_id": "ch3-4", "brand_id": BID, "plataforma": "chatgpt",
     "reactivo_id": "1.3", "valor": "negativo", "mencion_eliminada": True},
    {"response_id": "ch3-5", "brand_id": "achs", "plataforma": "chatgpt",
     "reactivo_id": "1.3", "valor": "positivo"},
    {"response_id": "ch2-1", "brand_id": BID, "plataforma": "chatgpt",
     "reactivo_id": "1.2", "valor": "desaconsejada"},
]


def datos(clases=None) -> dict:
    f = filas() + [_fila(f"ch3-{i}", "chatgpt", "1.3", i, level="category")
                   for i in (1, 2, 3, 4, 5)]
    # Una de 1.3 y una de 1.2 que no nombran a la marca: sin mención no hay
    # clase, ni siquiera «sin clasificar».
    f.append(_fila("ch3-6", "chatgpt", "1.3", 6, level="category",
                   aparece=False))
    f.append(_fila("ch2-2", "chatgpt", "1.2", 2, level="category",
                   aparece=False))
    return {**DATOS, "respuestas_crudas": f,
            "clases_de_mencion": CLASES if clases is None else clases}


