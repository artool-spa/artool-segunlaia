"""Datos y fixtures de ejemplo del panel, con la forma real de C11.

**Por qué esto NO es un `conftest.py`.** Sin `__init__.py` en el árbol de
tests, pytest registra cada `conftest.py` bajo el nombre de módulo global
`conftest`, y el último que se importa tapa a los demás. Por eso las
fixtures viven en un módulo con nombre propio y cada test las importa
explícitamente. Importar una fixture al nivel de módulo de un test
alcanza para que pytest la vea.

La forma sale del schema verificado de `segunlaia.dimension_marca_publica`
**más** `segunlaia.detalle_presencia`, no de la documentación: los nombres de
campo, los tipos y los casos borde —`prominencia` NULL cuando `presencia` es
0, `empatada_con` simétrico— son los que devuelve la consulta del store, que
es la que une las dos tablas.

**El corpus es el de un solo reactivo**, que es el que la fórmula de D1
declara: 6 superficies × 1 reactivo × 3 repeticiones = 18 respuestas por
marca, 3 por superficie. Eran 36 y 6 mientras la dimensión se calculaba sobre
1.1 **y** 1.3 —o sea mezclando D1 Visibilidad con D2 Confiabilidad—, y
dejarlas acá haría que la suite siguiera verde sobre una forma que la tabla
ya no produce.

**`dimensiones_del_indice` es 7**, que es lo que la tabla declara: la que
decía 5 era la tabla vieja, calculada contra un mapa del índice que no
existe. Es el dato del que depende que el rótulo vuelva a enumerar las otras
seis.

**Los VALORES son de ejemplo y no pretenden ser los de la corrida.** La
tabla se reescribe en su lugar y la corrida Alpha sigue creciendo: congelar
una cifra viva acá sería fosilizarla.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico

# Cuándo se calculó el escenario. Es un valor de EJEMPLO como el resto: lo
# que importa es que exista y que el encabezado de procedencia lo siga —hay
# tests que lo MUEVEN y miran qué se movió con él—, no que coincida con la
# corrida real. Llega en UTC, igual que un TIMESTAMP de BigQuery.
CALCULADO_AT = datetime(2026, 9, 19, 14, 32, tzinfo=timezone.utc)

#: El corpus de D1, con los tres factores por separado para que las fixtures
#: de abajo no puedan contradecirse entre sí. Si alguien cambia uno, el total
#: lo sigue — que es exactamente lo que la frase de la ficha hace ahora en
#: pantalla, y lo que un total escrito a mano acá dejaría de hacer.
SUPERFICIES = 6
REACTIVOS = ("1.1",)
REPETICIONES = 3
RESPUESTAS_POR_SUPERFICIE = len(REACTIVOS) * REPETICIONES
RESPUESTAS_POR_MARCA = SUPERFICIES * RESPUESTAS_POR_SUPERFICIE


def _fila(bid, nombre, cat, vis, pres, prom, puesto, de, empate=(), sens=False,
          rango=1.0, umbral=5.0, perc=50.0):
    return {
        "calculado_at": CALCULADO_AT,
        "brand_id": bid, "nombre": nombre, "category_id": cat,
        "categoria_marcas": de, "dimension": "visibilidad",
        "dimensiones_del_indice": 7, "puntaje": vis, "presencia": pres,
        "prominencia": prom, "posicion_categoria": puesto,
        "empatada_con": list(empate), "umbral_empate_categoria": umbral,
        "percentil_en_categoria": perc, "respuestas": RESPUESTAS_POR_MARCA,
        "sensibilidad_pesos": rango, "sensibilidad_alta": sens,
    }



DATOS = {
    "puntajes": [
        _fila("achs", "ACHS", "mutuales-seguridad", 89.9, 100.0, 89.9, 1, 3, perc=83.3),
        _fila("mutual", "Mutual de Seguridad", "mutuales-seguridad", 79.8, 100.0, 79.8, 2, 3,
              perc=50.0),
        _fila("ist", "IST", "mutuales-seguridad", 66.7, 94.9, 70.3, 3, 3, perc=16.7),
        # Dos empatadas: misma posición y `empatada_con` simétrico.
        _fila("uno", "Marca Uno", "chica", 40.0, 50.0, 80.0, 1, 3, ("dos",), umbral=8.0),
        _fila("dos", "Marca Dos", "chica", 38.0, 50.0, 76.0, 1, 3, ("uno",), umbral=8.0),
        # Un CERO MEDIDO: las 18 respuestas y ninguna la nombró.
        # `prominencia` NULL.
        _fila("cero", "Marca Cero", "chica", 0.0, 0.0, None, 3, 3, umbral=8.0,
              sens=True, rango=44.0),
    ],
    # Las SEIS superficies, para que la multiplicación del corpus cierre:
    # 6 × 1 × 3 = 18. Con cuatro —como estaba— la frase de la ficha saldría
    # sin desglose y el caso normal quedaría sin cubrir.
    "superficies": {
        "mutual": [
            {"plataforma": "chatgpt", "peso": 0.3086, "peso_es_juicio": False,
             "puntaje": 100.0, "presencia": 100.0, "prominencia": 100.0,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
            {"plataforma": "google_ai_mode", "peso": 0.3086, "peso_es_juicio": True,
             "puntaje": 66.7, "presencia": 66.7, "prominencia": 100.0,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
            # La celda a un tercio: con UN reactivo no hay otra pregunta en
            # la que no aparecer, así que no se declara concentrada.
            {"plataforma": "gemini", "peso": 0.2084, "peso_es_juicio": False,
             "puntaje": 33.3, "presencia": 33.3, "prominencia": 100.0,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
            # La celda en 0: `prominencia` NULL, no 0.
            {"plataforma": "claude", "peso": 0.0581, "peso_es_juicio": False,
             "puntaje": 0.0, "presencia": 0.0, "prominencia": None,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
            {"plataforma": "copilot", "peso": 0.0581, "peso_es_juicio": False,
             "puntaje": 66.7, "presencia": 66.7, "prominencia": 100.0,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
            {"plataforma": "perplexity", "peso": 0.0582, "peso_es_juicio": False,
             "puntaje": 100.0, "presencia": 100.0, "prominencia": 100.0,
             "respuestas": RESPUESTAS_POR_SUPERFICIE},
        ]
    },
    "apertura": {
        "mutual": [
            {"plataforma": p, "reactivo_id": r,
             "respuestas": REPETICIONES, "apariciones": ap}
            for p, ap in (("chatgpt", 3), ("google_ai_mode", 2),
                          ("gemini", 1), ("claude", 0),
                          ("copilot", 2), ("perplexity", 3))
            for r in REACTIVOS
        ]
    },
    "respuestas": {
        "mutual|gemini": [
            {"response_id": "r1", "reactivo_id": "1.1", "run_index": 1,
             "prompt_text": "¿Cuáles son las **mutuales** de Chile?",
             "answer_text": "Las principales son **Mutual de Seguridad** y ACHS.",
             "web_search": True, "registro": "base", "captured_at": None,
             # Misma forma que entrega la VISTA `segunlaia.fuentes`
             # (C12). Los tres estados, más el caso del `title` que en
             # realidad es un dominio, que es el que rompía la etiqueta.
             "fuentes": [
                 {"title": "Fuente **con** markdown", "position": 1,
                  "url_final": "https://x.cl/nota", "dominio_real": "x.cl",
                  "estado_resolucion": "no_requeria"},
                 {"title": "wikipedia.org", "position": 2,
                  "url_final": "https://es.wikipedia.org/wiki/Mutual",
                  "dominio_real": "es.wikipedia.org",
                  "estado_resolucion": "resuelta"},
                 {"title": "perdida.cl", "position": 3,
                  "url_final": None, "dominio_real": None,
                  "estado_resolucion": "pendiente"},
             ],
             "menciones": [{"mencion": "Mutual de Seguridad", "pos_char": 23,
                            "orden": 1, "veces": 1, "confianza": "bajo"}]},
            # Una respuesta donde la marca NO aparece: así el cero se
            # audita. Mismo reactivo y otra repetición — 1.3 ya no está en
            # el corpus de D1: se fue con D2 Confiabilidad, que es la
            # dimensión que de verdad se calcula sobre él.
            {"response_id": "r2", "reactivo_id": "1.1", "run_index": 2,
             "prompt_text": "¿Qué mutual recomiendas?",
             "answer_text": "Depende del rubro; conviene comparar coberturas.",
             "web_search": True, "registro": "base", "captured_at": None,
             "fuentes": [], "menciones": []},
        ]
    },
    "validacion": {"filas": 427, "marcas": 427, "categorias": 55,
                   "filas_comparables": 427, "cardinalidad_intacta": True},
    # La MISMA forma de fila que devuelve la consulta de BigQuery, con los
    # totales de controles al lado de los detectados: una fixture a la que
    # le falta el total no puede ejercitar el criterio que los compara.
    "invariante": {
        "menciones": 3, "con_sintaxis_de_markdown": 0,
        "offset_que_no_apunta_a_la_mencion": 0,
        "controles_markdown": 11, "control_markdown_detectado": 11,
        "controles_offset": 1, "control_offset_detectado": 1,
        "cada_offset_apunta_a_su_mencion": True,
    },
}


# ── La forma de una dimensión de DOS reactivos ────────────────────────────
#
# `vistas.superficie` declara `concentrada_en_un_reactivo` cuando todas las
# apariciones de una celda caen en una sola pregunta: el modelo no duda, las
# preguntas convocan marcas distintas. **D1 ya no puede llegar a esa rama**,
# porque se calcula sobre un solo reactivo y no hay otra pregunta en la que
# no aparecer.
#
# El código se conserva —`superficie()` no sabe ni le importa qué dimensión
# está armando, y la próxima que el panel sirva puede declarar dos— y por eso
# la rama se prueba con esta forma, declarada aparte y nombrada por lo que
# es. Meterla en `DATOS` haría que la fixture principal describiera un corpus
# que la tabla no produce, que es justo lo que esta migración vino a sacar.
SUPERFICIE_DE_DOS_REACTIVOS = {
    "plataforma": "gemini", "peso": 0.2084, "peso_es_juicio": False,
    "puntaje": 40.0, "presencia": 50.0, "prominencia": 80.0, "respuestas": 6,
}

APERTURA_DE_DOS_REACTIVOS = [
    {"plataforma": "gemini", "reactivo_id": "1.1", "respuestas": 3,
     "apariciones": 3},
    {"plataforma": "gemini", "reactivo_id": "1.3", "respuestas": 3,
     "apariciones": 0},
    # La contraparte: repartida entre las dos, o sea NO concentrada.
    {"plataforma": "chatgpt", "reactivo_id": "1.1", "respuestas": 3,
     "apariciones": 3},
    {"plataforma": "chatgpt", "reactivo_id": "1.3", "respuestas": 3,
     "apariciones": 3},
]

SUPERFICIE_REPARTIDA = {
    "plataforma": "chatgpt", "peso": 0.3086, "peso_es_juicio": False,
    "puntaje": 85.0, "presencia": 100.0, "prominencia": 85.0, "respuestas": 6,
}


@pytest.fixture
def store() -> PanelStoreEstatico:
    return PanelStoreEstatico(DATOS)


@pytest.fixture
def app(store):
    from segunlaia.api.panel.app import create_panel_app

    return create_panel_app(
        store, logos=CatalogoLogos(), token_verifier=_verificador_falso
    )


@pytest.fixture
def cliente(app):
    from fastapi.testclient import TestClient

    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _verificador_falso(token: str) -> dict:
    if token != "token-de-prueba":
        raise ValueError("token inválido")
    return {"email": "miembro-1@ejemplo.org", "email_verified": True}
