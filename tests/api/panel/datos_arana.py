"""El universo de prueba de la araña: seis ejes y los casos que la rompen.

**Por qué no se extiende `datos_panel.DATOS`.** Ese fixture lo comparten
veinte archivos de test y sus cifras están adentro de aserciones —cuántas
marcas tiene el ranking, qué dice la bajada de la categoría—. Agregarle
marcas para esta tanda haría fallar tests que no tienen nada que ver con el
gráfico, y el rojo apuntaría al sitio equivocado. Acá se arma un universo
propio con la MISMA forma de C11 (se reusa su constructor de filas y sus
constantes de corpus), que es lo que hace que estos datos no se despeguen
del schema real.

**Las seis plataformas son las seis declaradas**, pedidas a
`universe.SURFACES` y no escritas a mano: si entrara una séptima, este
fixture la tiene al día y los tests de geometría la cuentan sola.

Los casos que viven acá, y por qué cada uno:

- `mutuales-seguridad` — la categoría normal. `achs` encabeza y `mutual` va
  segunda, así que sirve para los dos lados: la ficha de una marca
  cualquiera (la serie de atrás es la cabeza) y la ficha de la cabeza (la
  serie de atrás es la segunda). `mutual` trae **un 100 y un 0** a
  propósito: son los dos extremos de la escala y los dos únicos valores
  cuya posición en el gráfico se puede afirmar sin calcular nada — el 100
  toca el anillo de afuera y el 0 cae en el centro exacto.
- `chica` — la cabeza EMPATADA. `uno` y `dos` comparten el puesto 1, que es
  la situación de las categorías cuya cabeza está empatada: no hay una
  líder única a la que apuntar, y la serie se identifica por su nombre.
  `cero` vive acá: las seis superficies en 0, que es la marca cuya araña
  colapsa a un punto.
- `sola` — una sola marca medida. No hay segunda serie y eso se declara.
- `despareja` — la cabeza no tiene medición en todas las superficies de la
  ficha. Media serie se dibujaría igual que una entera, así que no se
  dibuja y la frase lo dice.
"""
from __future__ import annotations

from segunlaia.api.maqueta.universe import SURFACES
from tests.api.panel.datos_panel import RESPUESTAS_POR_SUPERFICIE, _fila

# Las plataformas, en el orden en que las devuelve `store.superficies`:
# por peso descendente y, a peso igual, alfabético. El peso NO se dibuja en
# la araña —decisión del equipo— pero sí decide el orden de los ejes, así que
# tiene que estar.
PESOS = {
    "chatgpt": 0.3086, "google_ai_mode": 0.3086, "gemini": 0.2084,
    "claude": 0.0581, "copilot": 0.0581, "perplexity": 0.0581,
}
PLATAFORMAS = sorted(
    (s.platform for s in SURFACES), key=lambda p: (-PESOS.get(p, 0.0), p)
)


def _superficies(valores: dict) -> list[dict]:
    """Una superficie por plataforma con valor declarado.

    `prominencia` es NULL cuando el valor es 0, igual que en la tabla: la
    marca no apareció en ninguna de las respuestas de esa superficie, así
    que «qué tan arriba sale cuando sale» no tiene respuesta. Es lo que el
    panel dibuja como vértice hueco en el centro.
    """
    return [
        {
            "plataforma": p, "peso": PESOS[p],
            "peso_es_juicio": p == "google_ai_mode",
            "puntaje": v, "presencia": v,
            "respuestas": RESPUESTAS_POR_SUPERFICIE,
            "prominencia": None if v == 0 else v,
        }
        for p, v in ((p, valores[p]) for p in PLATAFORMAS if p in valores)
    ]


def _todas(v: float) -> dict:
    return {p: v for p in PLATAFORMAS}


DATOS = {
    "puntajes": [
        _fila("achs", "ACHS", "mutuales-seguridad", 89.9, 100.0, 89.9, 1, 3, perc=83.3),
        _fila("mutual", "Mutual de Seguridad", "mutuales-seguridad",
              79.8, 100.0, 79.8, 2, 3, perc=50.0),
        _fila("ist", "IST", "mutuales-seguridad", 66.7, 94.9, 70.3, 3, 3, perc=16.7),
        # La cabeza empatada: mismo puesto y `empatada_con` simétrico.
        _fila("uno", "Marca Uno", "chica", 40.0, 50.0, 80.0, 1, 3, ("dos",), umbral=8.0),
        _fila("dos", "Marca Dos", "chica", 38.0, 50.0, 76.0, 1, 3, ("uno",), umbral=8.0),
        # El cero medido: las respuestas de su categoría, ninguna la nombró.
        _fila("cero", "Marca Cero", "chica", 0.0, 0.0, None, 3, 3, umbral=8.0),
        _fila("unica", "Marca Única", "sola", 61.0, 70.0, 87.1, 1, 1),
        # Series chicas: el radar ajusta su escala (máximo de las dos series: 18 → eje de 0 a 20).
        _fila("baja1", "Marca Baja Uno", "bajas", 10.0, 20.0, 50.0, 1, 3, umbral=8.0),
        _fila("baja2", "Marca Baja Dos", "bajas", 7.0, 15.0, 46.0, 2, 3, umbral=8.0),
        _fila("baja3", "Marca Baja Tres", "bajas", 3.0, 8.0, 37.0, 3, 3, umbral=8.0),
        _fila("coja", "Marca Coja", "despareja", 70.0, 80.0, 87.5, 1, 2),
        _fila("pareja", "Marca Pareja", "despareja", 50.0, 60.0, 83.3, 2, 2),
    ],
    "superficies": {
        # Los dos extremos de la escala, puestos a mano: `chatgpt` en 100
        # toca el anillo de afuera y `claude` en 0 cae en el centro.
        "mutual": _superficies({
            "chatgpt": 100.0, "google_ai_mode": 72.5, "gemini": 40.0,
            "claude": 0.0, "copilot": 55.0, "perplexity": 83.3,
        }),
        "achs": _superficies({
            "chatgpt": 100.0, "google_ai_mode": 95.0, "gemini": 90.0,
            "claude": 95.0, "copilot": 95.0, "perplexity": 85.0,
        }),
        "ist": _superficies({
            "chatgpt": 60.0, "google_ai_mode": 55.0, "gemini": 70.0,
            "claude": 50.0, "copilot": 45.0, "perplexity": 30.0,
        }),
        "uno": _superficies({
            "chatgpt": 45.0, "google_ai_mode": 50.0, "gemini": 35.0,
            "claude": 30.0, "copilot": 40.0, "perplexity": 25.0,
        }),
        "dos": _superficies({
            "chatgpt": 42.0, "google_ai_mode": 48.0, "gemini": 33.0,
            "claude": 28.0, "copilot": 38.0, "perplexity": 23.0,
        }),
        "cero": _superficies(_todas(0.0)),
        "baja1": _superficies({"chatgpt": 18.0, "google_ai_mode": 12.0, "gemini": 9.0,
                               "claude": 6.0, "copilot": 3.0, "perplexity": 0.0}),
        "baja2": _superficies({"chatgpt": 12.0, "google_ai_mode": 9.0, "gemini": 6.0,
                               "claude": 3.0, "copilot": 3.0, "perplexity": 0.0}),
        "baja3": _superficies({"chatgpt": 6.0, "google_ai_mode": 3.0, "gemini": 3.0,
                               "claude": 0.0, "copilot": 0.0, "perplexity": 0.0}),
        "unica": _superficies({
            "chatgpt": 70.0, "google_ai_mode": 65.0, "gemini": 60.0,
            "claude": 55.0, "copilot": 50.0, "perplexity": 45.0,
        }),
        # A la cabeza le falta una superficie: su serie no se puede cerrar
        # sin inventar el vértice que falta.
        "coja": _superficies({
            p: 75.0 for p in PLATAFORMAS if p != "perplexity"
        }),
        "pareja": _superficies(_todas(50.0)),
    },
    "apertura": {},
    "respuestas": {},
    "validacion": {"filas": 9, "marcas": 9, "categorias": 4,
                   "filas_comparables": 9, "cardinalidad_intacta": True},
    "invariante": {"cada_offset_apunta_a_su_mencion": True},
}
