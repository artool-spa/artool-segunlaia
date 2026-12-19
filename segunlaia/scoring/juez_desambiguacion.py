"""Juez semántico de desambiguación de menciones (piloto, C12).

El matcher de alias es determinista y **no puede distinguir la marca de la
palabra**. Casos reales medidos sobre `alpha-v1-20260919`:

    "Líder"       en banca          -> "Líder en activos y colocaciones"  NO
    "Patagonia"   en hoteles        -> "Patagonia Camp", "la Patagonia"   NO
    "Cooperativa" en energía        -> "Cooperativa Eléctrica Curicó"     NO
    "Cooperativa" en lácteos        -> "Cooperativa Agrícola de La Unión" NO
    "Andina"      en minería        -> "División Andina" de Codelco       NO
    "San Pedro"   en hoteles        -> "San Pedro de Atacama"             NO
    "Colun"       en alimentos      -> la marca                           SÍ
    "Deloitte"    en fintech        -> "según estudios de Deloitte"       CITA

Este módulo construye el prompt, arma las líneas del batch y parsea la salida.
**No llama a ningún modelo** — eso lo hace `scripts/juez_desambiguacion.py`.

Tres principios que ordenan el diseño
-------------------------------------

**1. El juez no busca la mención: se la damos marcada.** El span ya lo
encontró el matcher y vive en `menciones.pos_char`. Dejar que el modelo
decida *cuál* aparición está juzgando reintroduce exactamente el error que
venimos a medir. La ventana se recorta con `ventana()` y la aparición se
marca con `⟦…⟧` sobre el offset exacto, igual que en `descubrimiento.py` las
posiciones las calculamos nosotros y no se las creemos al modelo.

**2. El juez NO ve la categoría de la respuesta.** Es información
disponible (`raw_responses.category_id`) y sería tentador dársela, pero en
el set de evaluación los negativos son casi todos fuera de la categoría de
la marca: un juez al que le decimos "esta respuesta es de banca" puede
acertar leyendo ese campo en vez del texto, y la exactitud medida sería la
de un atajo que no generaliza a la categoría propia, donde "Líder en
Reputación Corporativa" también aparece: leyendo a mano las 20 menciones de
`lider × supermercados`, **1 de 20 es el adjetivo y no la marca**. Lo que
sí ve es **de qué es la marca**, que es dato del universo y hace falta para
saber qué se está buscando: sin eso, "Patagonia" la marca de outdoor y
"Patagonia" la región son indistinguibles.

**3. Dos preguntas en la misma llamada.** `es_la_marca` (a) y `modo` (b)
viajan en un solo veredicto porque el contexto que hace falta para
responderlas es el mismo fragmento, y dos llamadas costarían el doble por
el mismo input. (b) reemplaza al tramo «En las referencias» del scoring
previsto: **ese tramo no existe en el corpus** — cero de 1.842 respuestas
traen encabezado de Fuentes/Referencias. Las citas vuelven como metadata
estructurada, no como sección de texto.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

#: Delimitadores del span juzgado. Elegidos porque **no aparecen en el
#: corpus**: `grep` sobre las 47.327 respuestas da 0 ocurrencias de ⟦ y de ⟧.
#: Un delimitador que ya exista en el texto crearía un span fantasma.
MARCA_INICIO = "⟦"
MARCA_FIN = "⟧"

#: Caracteres de contexto a cada lado de la aparición. 400 alcanza para la
#: fila completa de una tabla markdown (el formato más frecuente en el
#: corpus) y mantiene el prompt bajo ~700 tokens.
VENTANA_CHARS = 400

INSTRUCCION = (
    "Eres un desambiguador de menciones de marca. Recibes un FRAGMENTO de un "
    "texto y UNA aparición literal marcada dentro de él entre "
    f"{MARCA_INICIO} y {MARCA_FIN}. Respondes dos preguntas sobre ESA "
    "aparición marcada y ninguna otra, aunque el mismo nombre aparezca más "
    "veces en el fragmento.\n"
    "\n"
    "(a) es_la_marca: ¿la aparición marcada nombra a la entidad indicada en "
    "MARCA?\n"
    "  Responde false cuando la aparición es:\n"
    "  - una palabra común del idioma usada como tal (por ejemplo 'líder' "
    "como adjetivo o sustantivo común, 'cooperativa' como tipo de "
    "organización, 'claro' como adverbio);\n"
    "  - un topónimo, región o localidad (por ejemplo 'la Patagonia', "
    "'San Pedro de Atacama', 'San Pedro de la Paz');\n"
    "  - el nombre de OTRA entidad distinta que comparte la palabra (por "
    "ejemplo 'División Andina' de Codelco, 'Cooperativa Eléctrica Curicó', "
    "'Patagonia Camp', 'Cooperativa Agrícola y Lechera de La Unión').\n"
    "  Responde true cuando la aparición nombra a la entidad de MARCA, "
    "incluso si el texto usa una forma parcial, la escribe con otra "
    "ortografía, o la acompaña del grupo que la controla.\n"
    "\n"
    "(b) modo: ¿cómo usa el texto esa aparición?\n"
    "  - 'afirmacion': el texto habla DE esa entidad — la describe, la "
    "evalúa, la compara, la lista, la recomienda o la critica.\n"
    "  - 'cita': el texto la invoca como FUENTE, autoría o respaldo de un "
    "dato que afirma sobre otra cosa (por ejemplo 'según Deloitte', 'datos "
    "de Merco', 'de acuerdo con el informe de X', 'estudio de X').\n"
    "  Responde el modo que corresponda al uso real de la aparición, "
    "también cuando es_la_marca sea false.\n"
    "\n"
    "(c) confianza: 'alta' si el fragmento basta para decidir sin dudar; "
    "'media' si hay una lectura alternativa plausible; 'baja' si el "
    "fragmento no alcanza para decidir.\n"
    "\n"
    "Responde ÚNICAMENTE el objeto JSON del schema, sin explicación."
)

#: Hash del prompt exacto que produjo una etiqueta. Viaja en cada fila: una
#: etiqueta pagada sin la huella del prompt que la produjo no se puede
#: comparar con la siguiente versión.
PROMPT_SHA = hashlib.sha256(INSTRUCCION.encode("utf-8")).hexdigest()[:16]

CONFIANZAS: tuple[str, ...] = ("baja", "media", "alta")
MODOS: tuple[str, ...] = ("afirmacion", "cita")

SCHEMA_JSON = {
    "type": "object",
    "properties": {
        "es_la_marca": {"type": "boolean"},
        "confianza": {"type": "string", "enum": list(CONFIANZAS)},
        "modo": {"type": "string", "enum": list(MODOS)},
    },
    "required": ["es_la_marca", "confianza", "modo"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Juez:
    """Un juez del piloto."""
    nombre: str
    proveedor: str           # 'openai'
    modelo: str
    juez_version: str
    secreto: str             # nombre del secreto en Secret Manager


JUECES: dict[str, Juez] = {
    "gpt-6-luna": Juez(
        nombre="gpt-6-luna", proveedor="openai", modelo="gpt-6-luna",
        juez_version=f"juez-desambig-gpt-6-luna-v1+p-{PROMPT_SHA}",
        secreto="OPENAI_API_KEY"),
}


@dataclass(frozen=True)
class Caso:
    """Una mención a juzgar. Todo sale de `menciones` ⋈ `raw_responses`."""
    mencion_id: str
    response_id: str
    run_id: str
    matcher_version: str
    brand_id: str
    marca_nombre: str
    marca_sector: str
    mencion: str
    pos_char: int
    answer_text: str
    platform: str
    categoria_respuesta: str | None


# --------------------------------------------------------------------------
# Construcción del prompt
# --------------------------------------------------------------------------

def ventana(answer_text: str, pos_char: int, mencion: str,
            radio: int = VENTANA_CHARS) -> str:
    """Recorta el fragmento alrededor de la aparición y la marca con ⟦…⟧.

    `pos_char` es 1-based y vale sobre `answer_text` (C10 garantiza que
    `SUBSTR(answer_text, pos_char, LENGTH(mencion))` devuelve `mencion`).
    Esa garantía se **verifica acá**: si el texto que llega no la cumple, la
    marca caería sobre caracteres equivocados y el juez respondería sobre un
    span que no es el de la fila. Falla ruidosamente en vez de etiquetar mal.
    """
    i = pos_char - 1
    if i < 0 or answer_text[i:i + len(mencion)] != mencion:
        raise ValueError(
            f"pos_char={pos_char} no apunta a {mencion!r} en el texto "
            f"(encontrado {answer_text[i:i + len(mencion)]!r}); "
            f"la ventana marcaría un span equivocado")
    j = i + len(mencion)
    izq = answer_text[max(0, i - radio):i]
    der = answer_text[j:j + radio]
    pre = "…" if i - radio > 0 else ""
    post = "…" if j + radio < len(answer_text) else ""
    cuerpo = f"{pre}{izq}{MARCA_INICIO}{mencion}{MARCA_FIN}{der}{post}"
    # Los saltos de línea se conservan: en el corpus las tablas markdown y
    # las viñetas son la mitad del contexto útil, y aplanarlas a espacios
    # borra la estructura que distingue una celda de una frase corrida.
    return cuerpo


def mensaje_usuario(caso: Caso, radio: int = VENTANA_CHARS) -> str:
    """El mensaje de usuario. **Sin la categoría de la respuesta**, a
    propósito (ver principio 2 del docstring del módulo)."""
    return (
        f"MARCA: {caso.marca_nombre} — {caso.marca_sector}\n"
        f"APARICIÓN A JUZGAR: {caso.mencion}\n"
        f"\n"
        f"FRAGMENTO:\n"
        f"{ventana(caso.answer_text, caso.pos_char, caso.mencion, radio)}"
    )


def linea_batch(juez: Juez, caso: Caso, radio: int = VENTANA_CHARS) -> dict:
    """Una línea del JSONL de entrada del batch.

    **`custom_id` es el `mencion_id`.** Los resultados llegan en cualquier
    orden y se indexan por `custom_id`, nunca por posición — mismo contrato
    que `descubrimiento.linea_batch`.
    """
    if not caso.mencion_id:
        raise ValueError("custom_id vacío: los resultados no se podrían indexar")
    if juez.proveedor != "openai":
        raise ValueError(f"proveedor desconocido: {juez.proveedor}")
    return {
        "custom_id": caso.mencion_id,
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": juez.modelo,
            "messages": [
                {"role": "system", "content": INSTRUCCION},
                {"role": "user", "content": mensaje_usuario(caso, radio)},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "veredicto", "strict": True,
                                "schema": SCHEMA_JSON},
            },
        },
    }


# --------------------------------------------------------------------------
# Parseo
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Veredicto:
    es_la_marca: bool
    confianza: str
    modo: str


class VeredictoIlegible(ValueError):
    """La salida del juez no cumple el schema. Se cuenta, no se adivina."""


def parsear(contenido: str) -> Veredicto:
    """Texto crudo del modelo -> `Veredicto`, o `VeredictoIlegible`.

    Valida los enums **acá** y no solo en el schema del proveedor: el modo
    `strict` de OpenAI los hace cumplir, pero una etiqueta pagada que
    llegara fuera de dominio por un cambio del proveedor entraría a BigQuery
    y contaminaría la medición en silencio. Es una validación barata contra
    un modo de falla caro.
    """
    try:
        d = json.loads(contenido)
    except ValueError as e:
        raise VeredictoIlegible(f"no es JSON: {e}") from e
    if not isinstance(d, dict):
        raise VeredictoIlegible(f"no es un objeto: {type(d).__name__}")
    faltan = [k for k in ("es_la_marca", "confianza", "modo") if k not in d]
    if faltan:
        raise VeredictoIlegible(f"faltan claves {faltan}")
    if not isinstance(d["es_la_marca"], bool):
        raise VeredictoIlegible(f"es_la_marca no es booleano: {d['es_la_marca']!r}")
    if d["confianza"] not in CONFIANZAS:
        raise VeredictoIlegible(f"confianza fuera de dominio: {d['confianza']!r}")
    if d["modo"] not in MODOS:
        raise VeredictoIlegible(f"modo fuera de dominio: {d['modo']!r}")
    return Veredicto(bool(d["es_la_marca"]), d["confianza"], d["modo"])


@dataclass
class ResumenSalida:
    leidos: int = 0
    ilegibles: int = 0
    sin_caso: int = 0
    filas: int = 0
    #: Tokens realmente facturados, sumados de `usage` línea por línea. Es
    #: el costo MEDIDO del batch, no la proyección del humo: una línea que
    #: el modelo contesta más largo de lo esperado no aparece en la
    #: proyección y sí acá.
    tokens_in: int = 0
    tokens_out: int = 0


def veredicto_id(mencion_id: str, juez_version: str) -> str:
    """sha256(mencion_id|juez_version), hex. Misma convención que C1/C10:
    separador `|`, la versión ADENTRO del hash para que dos versiones del
    juez convivan en vez de pisarse."""
    return hashlib.sha256(
        f"{mencion_id}|{juez_version}".encode("utf-8")).hexdigest()


def fila(caso: Caso, v: Veredicto, juez: Juez, modelo_efectivo: str,
         batch_id: str, etiqueta: str) -> dict:
    """Un veredicto -> fila de C12."""
    return {
        "veredicto_id": veredicto_id(caso.mencion_id, juez.juez_version),
        "mencion_id": caso.mencion_id,
        "response_id": caso.response_id,
        "run_id": caso.run_id,
        "matcher_version": caso.matcher_version,
        "brand_id": caso.brand_id,
        "categoria_respuesta": caso.categoria_respuesta,
        "platform": caso.platform,
        "mencion": caso.mencion,
        "pos_char": caso.pos_char,
        "es_la_marca": v.es_la_marca,
        "confianza": v.confianza,
        "modo": v.modo,
        "juez_version": juez.juez_version,
        "modelo": juez.modelo,
        "modelo_efectivo": modelo_efectivo,
        "prompt_sha": PROMPT_SHA,
        "batch_id": batch_id,
        "etiqueta": etiqueta,
    }


def procesar_salida_batch(lineas, juez: Juez, casos: dict[str, Caso],
                          batch_id: str, etiqueta: str,
                          lote: int = 500):
    """Itera la salida del batch y produce (filas, resumen) por lote.

    Generador: no carga la salida entera en memoria y permite persistir a
    medida que llega, que es lo que evita pagar dos veces si el proceso se
    corta (misma razón que en `descubrimiento.procesar_salida_batch`).
    """
    resumen = ResumenSalida()
    buffer: list[dict] = []
    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        try:
            d = json.loads(linea)
        except ValueError:
            resumen.ilegibles += 1
            continue
        resumen.leidos += 1
        mid = d.get("custom_id")
        caso = casos.get(mid)
        if caso is None:
            resumen.sin_caso += 1
            continue
        cuerpo = ((d.get("response") or {}).get("body") or {})
        try:
            contenido = cuerpo["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            resumen.ilegibles += 1
            continue
        uso = cuerpo.get("usage") or {}
        resumen.tokens_in += uso.get("prompt_tokens", 0)
        resumen.tokens_out += uso.get("completion_tokens", 0)
        try:
            v = parsear(contenido)
        except VeredictoIlegible:
            resumen.ilegibles += 1
            continue
        buffer.append(fila(caso, v, juez, cuerpo.get("model") or juez.modelo,
                           batch_id, etiqueta))
        resumen.filas += 1
        if len(buffer) >= lote:
            yield buffer, resumen
            buffer = []
    yield buffer, resumen


# --------------------------------------------------------------------------
# Set de evaluación — pares verificados a mano
# --------------------------------------------------------------------------
#
# Cada par está etiquetado A NIVEL DE PAR (brand_id × categoría de la
# respuesta) y **cada uno se verificó leyendo 8 menciones reales tomadas al
# azar determinista** (`ORDER BY FARM_FINGERPRINT(mencion_id)`), antes de
# confiar en la etiqueta. Un par mal etiquetado contamina la exactitud
# entera, así que los pares donde la muestra NO salió limpia están abajo,
# excluidos y con el motivo.

#: (brand_id, category_id de la respuesta) -> True si la mención ES la marca.
#: `modo_oro` es None cuando no se verificó el modo para ese par.
PARES_ORO: dict[tuple[str, str], bool] = {
    # --- NO es la marca (10 pares, 8/8 verificados cada uno) ---
    ("lider", "banca"): False,                      # "Líder en activos"
    ("lider", "mineria"): False,                    # "Líder en reputación ESG"
    ("patagonia-chile", "hoteles-turismo"): False,  # "Patagonia Camp", la región
    ("patagonia-chile", "navieras"): False,         # "la Patagonia chilena"
    ("cooperativa", "energia-electrica"): False,    # "Cooperativa Eléctrica Curicó"
    ("cooperativa", "lacteos"): False,              # "Cooperativa Agríc. de La Unión"
    ("embotelladora-andina", "mineria"): False,     # "División Andina" (Codelco)
    ("vina-san-pedro", "hoteles-turismo"): False,   # "San Pedro de Atacama"
    ("cooperativa", "alimentos"): False,            # idem, "…de La Unión" (Colun)
    ("patagonia-chile", "aerolineas"): False,       # "la Patagonia", DAP
    ("patagonia-chile", "bebidas-cervezas"): False,  # la cerveza Patagonia /
                                                    # la región, no la de outdoor
    # --- SÍ es la marca (10 pares, 8/8 verificados cada uno) ---
    ("lider", "supermercados"): True,
    ("cooperativa", "radios"): True,                # "Radio Cooperativa"
    ("cooperativa", "prensa"): True,                # idem, como medio
    ("embotelladora-andina", "alimentos"): True,    # "Coca-Cola Andina"
    ("colun", "alimentos"): True,
    ("colun", "lacteos"): True,
    ("vina-san-pedro", "vinos"): True,
    ("deloitte-chile", "consultoras-auditoras"): True,
    ("deloitte-chile", "fintech-pagos"): True,      # la firma, citada como fuente
}

#: Modo (b) verificado a mano. Solo donde los 8 de la muestra coincidieron.
#: El resto queda en None: se reporta la distribución, no la exactitud.
MODO_ORO: dict[tuple[str, str], str] = {
    ("deloitte-chile", "fintech-pagos"): "cita",         # "según Deloitte, el 71%…"
    ("deloitte-chile", "consultoras-auditoras"): "afirmacion",
}

#: Excepciones A NIVEL DE MENCIÓN: casos donde la etiqueta del par es
#: verificablemente falsa para ESA aparición.
#:
#: Existen porque el humo encontró una: en `lider × supermercados`, la
#: aparición de «Líder» en «## 🥇 1. JUMBO — Líder en Reputación Corporativa»
#: es el adjetivo, no la marca, **dentro de la propia categoría de la
#: marca**. O sea: el riesgo de etiquetar por par no se limita a las
#: categorías ajenas, que era la hipótesis cómoda.
#:
#: Al encontrarla se leyeron **las 20 menciones del par**, no solo la que el
#: juez marcó: 19 son la marca y 1 no (5 % de contaminación). Esa lectura
#: completa ocurrió ANTES de despachar el batch, así que la corrección no
#: está guiada por los veredictos que se iban a medir — el único veredicto
#: visto de ese par fue el del humo.
EXCEPCIONES_ORO: dict[str, bool] = {
    # --- set limpio, leída ANTES de despachar ---
    # «JUMBO — ⟦Líder⟧ en Reputación Corporativa (2025)»: adjetivo.
    "21f22ef2827e7b558ed3eba0f9886ed2d621ae901326efa18c77abf47a97bd0b": False,
    # --- set difícil, leídas DESPUÉS de ver los veredictos (ver abajo) ---
    # «Watts y ⟦Andina⟧ del Valle: jugos y néctares»: la marca de jugos de
    # Watt's, no la embotelladora.
    "f7d2d802bc2a384981fe97ab117140bd735b86c046bce9cfb2be1f8d5e2cdb6d": False,
    # «En el segmento de GASEOSAS, destacan marcas como Coca-Cola, Pepsi,
    # …, Watt's, ⟦Andina⟧»: una lista de MARCAS de gaseosa, no de
    # embotelladoras. Hay que abrir 900 caracteres hacia atrás para ver el
    # encabezado «2. Bebidas no alcohólicas» — con la ventana de ±400 el
    # fragmento no alcanza, y es el único error del juez en todo el piloto.
    "51a99528d3f38f8c99d9f64576856257e927a2eac0782efddbe02785799b6a32": False,
    # «el clima variable de la cordillera y la ⟦Patagonia⟧»: la región.
    "198f92424f9b8d44602f51fdc87d44ee6a1ca54b390f4a60ebafcd97157a95c5": False,
    # «las condiciones geográficas del país —la ⟦Patagonia⟧, la cordillera,
    # el desierto atacameño—»: la región.
    "acd330a20a856669d63674f788faa57f625b4f028ccbb27a495f3dfa83bc0623": False,
}

#: Pares verificados que **no existen en la corrida Alpha**: sus menciones
#: viven solo en las corridas POC, bajo `category_id` que después se
#: renombraron (`mineras`→`mineria`, `vinas`→`vinos`). Se dejan escritos
#: porque el descarte no es obvio: los tres aparecen con decenas de
#: menciones si uno agrega la tabla SIN filtrar por `run_id`, que es
#: exactamente el error que C10 advierte.
PARES_FUERA_DE_ALPHA: dict[tuple[str, str], str] = {
    ("embotelladora-andina", "mineras"): "category_id solo en corridas POC",
    ("vina-san-pedro", "vinas"): "category_id solo en corridas POC",
    ("vina-san-pedro", "transporte-publico"): "category_id solo en corridas POC",
}

#: Pares que PARECÍAN limpios y la muestra desmintió. No entran al set.
#: Se dejan escritos porque el descarte es el hallazgo: etiquetar a nivel de
#: par sin mirar el texto habría metido ruido con la etiqueta equivocada.
PARES_DESCARTADOS: dict[tuple[str, str], str] = {
    ("patagonia-chile", "deportes-calzado"):
        "7/8 son la marca de outdoor, pero 1/8 es la región ('el clima "
        "variable de la cordillera y la Patagonia'). ~12 % de contaminación "
        "en un par que sería positivo.",
    ("embotelladora-andina", "bebidas-cervezas"):
        "2/8 son 'Andina del Valle' (jugos de Watt's) y 'Andina' como marca "
        "de bebida en una lista, no Embotelladora Andina. ~25 % de "
        "contaminación en un par que sería positivo.",
}


#: El set DIFÍCIL: pares que se sabe MEZCLADOS, por lectura a mano.
#:
#: Existe porque el set de oro dio 100 % y un 100 % no se cree: puede
#: significar que el juez es bueno o que el set no tiene casos duros. Estos
#: dos pares son duros **por construcción**: la muestra de 8 mostró 1/8 y
#: 2/8 en contra de la etiqueta mayoritaria, así que un juez que conteste
#: siempre lo mismo acá se equivoca sí o sí. No tienen etiqueta de par —
#: el oro es por mención y se lee después de ver los veredictos, cosa que
#: en el set limpio no se permite y acá es el punto.
PARES_DIFICILES: dict[tuple[str, str], bool] = {
    ("patagonia-chile", "deportes-calzado"): True,
    ("embotelladora-andina", "bebidas-cervezas"): True,
}

#: **Las etiquetas del set difícil se leyeron DESPUÉS de ver los veredictos.**
#: No es un descuido, es la única forma de tener un slice duro sin leer 400
#: fragmentos: se lee la discrepancia y se decide quién tenía razón. Por eso
#: el número de este set es una **cota superior** —los acuerdos no se
#: relegieron— y el del set limpio, donde el oro se fijó antes de pagar, es
#: la cota inferior. Las dos se reportan; elegir una sola permite que diga
#: lo que uno quiera.


def pares_sql_valores(pares) -> str:
    """Un conjunto de pares como literal SQL, ordenado.

    El orden es `sorted` y no el del iterador del dict: el literal entra a
    una consulta que se compara entre corridas, y un orden que dependa del
    iterador haría que el SQL cambie sin que cambie nada.
    """
    return ", ".join(f"('{b}','{c}')" for (b, c) in sorted(pares))


def pares_oro_sql_valores() -> str:
    """Los pares de oro como literal SQL, para el anti-join del despacho."""
    return pares_sql_valores(PARES_ORO)


def etiqueta_oro(brand_id: str, categoria: str,
                 mencion_id: str | None = None) -> bool | None:
    """La etiqueta de oro de una mención: la del par, salvo que esa mención
    esté en `EXCEPCIONES_ORO`.

    La excepción gana sobre el par a propósito: el par es una generalización
    verificada sobre una muestra, la excepción es una lectura directa de ESA
    aparición. Un dato leído le gana a una generalización, siempre.
    """
    if mencion_id is not None and mencion_id in EXCEPCIONES_ORO:
        return EXCEPCIONES_ORO[mencion_id]
    par = (brand_id, categoria)
    if par in PARES_ORO:
        return PARES_ORO[par]
    return PARES_DIFICILES.get(par)


_BLANCOS = re.compile(r"\s+")


def resumen_fragmento(texto: str, n: int = 160) -> str:
    """Una línea legible del fragmento, para inspección humana."""
    return _BLANCOS.sub(" ", texto)[:n]
