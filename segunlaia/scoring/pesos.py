"""Pesos por superficie del índice: configuración única.

**Todo peso del scorer vive acá.** Si hace falta buscar una constante de
ponderación en otro archivo, es un bug de este módulo.

De dónde sale cada peso
-----------------------
El escenario vigente es **E**, «usado en el último mes». Sus seis pesos salen
de una encuesta de uso de plataformas de IA en Chile, publicada en
https://www.artool.cl/estudios/ia/inteligencia-artificial/ : online, 18 y 19
de noviembre de 2026, 1.199 casos, margen de error de ±2,8 %. Pregunta:
«¿Cuáles de estas herramientas de inteligencia artificial has usado en el
último mes?» (respuesta múltiple). Uso en el último mes: ChatGPT 49 %,
respuestas con IA del buscador de Google 36 % (`google_ai_mode`), Gemini
33 %, Copilot 10 %, Claude 9 % y Perplexity 2 % (`ENCUESTA_E`).

Cada peso es el uso de la superficie dividido por la suma de los seis usos
(49 + 36 + 33 + 10 + 9 + 2 = 139), en porcentaje y redondeado a un decimal:
ChatGPT 35,3 · Google AI Mode 25,9 · Gemini 23,7 · Copilot 7,2 · Claude 6,5 ·
Perplexity 1,4 (`ESCENARIOS["E"]`, que suma 100,0). Los seis salen de la
encuesta; ninguno es un juicio.

A, B, C y D son los escenarios de la sensibilidad (`SENSIBILIDAD`): el rango
del puntaje de una marca entre ellos viaja en cada fila del índice. D sale de
otra pregunta de uso de plataformas, con base «uso frecuente».

> ⚠️ Esto **se ve en el panel**: `peso_es_juicio` alimenta una etiqueta
> visible. Dejarlo en `true` con un peso medido publica lo contrario de la
> verdad. Por eso hay un test que lo fija contra el VALOR escrito en
> `PROCEDENCIA`, no contra la intención de quien editó la tabla.

Quien cite estos pesos tiene que poder decir cuál vino de una encuesta y cuál
no. Por eso la procedencia viaja al lado de cada uno y no en un comentario.
"""
from __future__ import annotations

from dataclasses import dataclass

ESTUDIO = "estudio"
JUICIO = "juicio"

#: Fuente de los pesos del escenario D.
FUENTE_ESTUDIO = "encuesta de uso de plataformas de IA, n=800, base «uso frecuente»"


@dataclass(frozen=True)
class Procedencia:
    tipo: str      # ESTUDIO | JUICIO
    nota: str


#: De dónde sale el peso de cada superficie en el escenario **D**. A, B y C
#: no declaran la suya y usan esta (`procedencia_de`), como siempre lo
#: hicieron: sus filas se calcularon así.
PROCEDENCIA: dict[str, Procedencia] = {
    "chatgpt": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
    "gemini": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
    "perplexity": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
    "copilot": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
    "claude": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
    "google_ai_mode": Procedencia(ESTUDIO, FUENTE_ESTUDIO),
}

#: Fuente del escenario **E**. Otra pregunta que D: E mide «usado en el
#: último mes» y D mide «uso frecuente».
FUENTE_E = ("encuesta de uso de plataformas de IA, "
            "https://www.artool.cl/estudios/ia/inteligencia-artificial/ ; "
            "online, 18–19 nov 2026, n=1.199, ±2,8 %. «¿Cuáles de estas "
            "herramientas de inteligencia artificial has usado en el último "
            "mes?» (respuesta múltiple), base «usado en el último mes»")

#: El uso en el último mes de cada superficie, en porcentaje entero, como lo
#: publica la encuesta (ya redondeado: Perplexity 2 puede ser cualquier valor
#: entre 1,5 y 2,5). Con ellos se reproduce `ESCENARIOS["E"]`: cada peso es el
#: uso de la superficie dividido por la suma de los seis (139), redondeado a
#: un decimal. «Las respuestas con IA del buscador de Google» es
#: `google_ai_mode`.
ENCUESTA_E: dict[str, int] = {
    "chatgpt": 49, "google_ai_mode": 36, "gemini": 33,
    "copilot": 10, "claude": 9, "perplexity": 2,
}

#: Las dos opciones de la pregunta de E que no son superficies del índice y
#: quedan fuera del denominador.
ENCUESTA_E_FUERA: dict[str, int] = {"otra": 3, "ninguna": 19}

#: Procedencia de cada peso de E. Las seis salen de la encuesta.
PROCEDENCIA_E: dict[str, Procedencia] = {
    s: Procedencia(ESTUDIO, FUENTE_E) for s in ENCUESTA_E}

#: La procedencia de cada escenario que declara la suya. Un escenario que no
#: figura usa `PROCEDENCIA` (la de D): es lo que hicieron siempre A, B y C.
PROCEDENCIA_POR_ESCENARIO: dict[str, dict[str, Procedencia]] = {
    "D": PROCEDENCIA, "E": PROCEDENCIA_E}

#: Pesos anteriores de A–D. No se borran: las filas vigentes de
#: `visibilidad_marca` se calcularon con ellos, y sin este dict el delta
#: contra la fórmula anterior se mediría contra una fórmula que nunca existió.
#: **No se materializan**: no son un escenario elegible, son historia. E no
#: tiene histórico: nunca corrió con otros pesos.
HISTORICOS: dict[str, dict[str, float]] = {
    "A": {"chatgpt": 16.7, "gemini": 16.7, "google_ai_mode": 16.7,
          "perplexity": 16.7, "copilot": 16.7, "claude": 16.7},
    "B": {"chatgpt": 48.7, "gemini": 32.9, "copilot": 9.2, "claude": 9.2},
    "C": {"chatgpt": 32.5, "gemini": 21.9, "google_ai_mode": 16.7,
          "perplexity": 16.7, "copilot": 6.1, "claude": 6.1},
    "D": {"chatgpt": 30.8, "gemini": 20.8, "google_ai_mode": 30.8,
          "perplexity": 5.8, "copilot": 5.8, "claude": 5.8},
}

#: Los escenarios de pesos, **en porcentaje declarado**. A–D son los de la
#: sensibilidad (`SENSIBILIDAD`); E es el de la encuesta de uso de
#: plataformas (`ENCUESTA_E`). Se conservan con nombre —no se borran— porque
#: la sensibilidad se va a querer repetir cuando cambie el universo o entre
#: una superficie nueva.
#:
#: En **B** las dos superficies sin dato de uso quedan FUERA del dict, que es
#: como `visibilidad_categoria` las saca del denominador. Pesarlas 0 dentro de
#: un denominador de 6 no es lo mismo.
ESCENARIOS: dict[str, dict[str, float]] = {
    "A": {"chatgpt": 16.7, "gemini": 16.7, "google_ai_mode": 16.7,
          "perplexity": 16.7, "copilot": 16.7, "claude": 16.7},
    "B": {"chatgpt": 48.7, "gemini": 32.9, "copilot": 9.2, "claude": 9.2},
    "C": {"chatgpt": 32.5, "gemini": 21.9, "google_ai_mode": 16.7,
          "perplexity": 16.7, "copilot": 6.1, "claude": 6.1},
    "D": {"chatgpt": 30.9, "gemini": 20.8, "google_ai_mode": 27.0,
          "perplexity": 4.9, "copilot": 5.8, "claude": 10.6},
    # E: participación de cada superficie en «usado en el último mes»
    # (`ENCUESTA_E` / 139, un decimal). Suma 100,0.
    "E": {"chatgpt": 35.3, "google_ai_mode": 25.9, "gemini": 23.7,
          "copilot": 7.2, "claude": 6.5, "perplexity": 1.4},
}

#: Los escenarios entre los que se mide `sensibilidad_pesos` (el rango del
#: puntaje de una marca entre escenarios). **Es una lista fija y no
#: `ESCENARIOS` entero**: la sensibilidad viaja en cada fila del índice sin
#: entrar en su `dimension_id`, así que si un escenario nuevo entrara a este
#: rango, repoblar D reescribiría `sensibilidad_pesos` de sus filas con otro
#: significado bajo la misma identidad. Un escenario nuevo lleva el mismo
#: rango que los demás: el de A–D.
SENSIBILIDAD: tuple[str, ...] = ("A", "B", "C", "D")

ETIQUETA: dict[str, str] = {
    "A": "Peso igual",
    "B": "Solo lo medido",
    "C": "Imputación neutra",
    "D": "Imputación por alcance",
    "E": "Usado en el último mes",
}

#: Escenario vigente: E.
VIGENTE = "E"


class ErrorPesos(ValueError):
    """Configuración de pesos imposible."""


def escenario(nombre: str = VIGENTE) -> dict[str, float]:
    """Pesos declarados de un escenario, en porcentaje."""
    try:
        return dict(ESCENARIOS[nombre])
    except KeyError as e:
        raise ErrorPesos(
            f"escenario {nombre!r} desconocido; hay {sorted(ESCENARIOS)}") from e


def normalizados(nombre: str = VIGENTE) -> dict[str, float]:
    """Pesos que **suman exactamente 1**.

    **E suma 100,0 exacto**, así que para el escenario vigente normalizar es
    la identidad: el 35,3 % de ChatGPT es 35,3 %. D también suma 100,00
    exacto. A, B y C están redondeados a un decimal y NO suman 100 (A da
    100,2), así que la normalización hace falta: hace que el resultado no dependa de la escala en que alguien
    escriba la tabla, y vuelve a hacer falta en cuanto entre un peso con
    decimal.
    """
    crudos = escenario(nombre)
    total = sum(crudos.values())
    if total <= 0:
        raise ErrorPesos(f"el escenario {nombre!r} suma {total}")
    return {s: p / total for s, p in crudos.items()}


def vigentes() -> dict[str, float]:
    """Los pesos con los que corre el índice. Suman 1."""
    return normalizados(VIGENTE)


def procedencia_de(nombre: str = VIGENTE) -> dict[str, Procedencia]:
    """La procedencia de los pesos de un escenario. Sin una propia
    (A, B, C), la de D."""
    escenario(nombre)   # levanta si el escenario no existe
    return PROCEDENCIA_POR_ESCENARIO.get(nombre, PROCEDENCIA)


def procedencia(superficie: str, nombre: str = VIGENTE) -> Procedencia:
    try:
        return procedencia_de(nombre)[superficie]
    except KeyError as e:
        raise ErrorPesos(
            f"{superficie!r} no tiene procedencia declarada en el escenario "
            f"{nombre!r}. Un peso sin procedencia no se puede defender: "
            f"agrégala en PROCEDENCIA_POR_ESCENARIO.") from e


def superficies_por_juicio(nombre: str = VIGENTE) -> set[str]:
    """Las que NO salen de una medición en el escenario `nombre`. En D
    y en E, ninguna: las seis salen de una encuesta de uso y esto devuelve
    un conjunto vacío."""
    return {s for s, p in procedencia_de(nombre).items() if p.tipo == JUICIO}
