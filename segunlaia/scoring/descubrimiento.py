"""Descubrimiento de entidades fuera del universo — `metodo='descubrimiento'`.

Extrae, sobre las 3.520 respuestas de nivel categoría, las entidades que
**no** están en `data/brands.alpha.yaml`. Dos extractores para contrastar
(decisión del equipo, D24s), los dos en **batch** (50 % de descuento) y con salida
estructurada contra schema.

Principio que ordena todo el módulo
-----------------------------------
**El modelo devuelve nombres; las posiciones las calculamos nosotros.**
`pos_char`, `veces` y `orden` salen de buscar el nombre en `answer_text` con
el mismo código determinista del matcher de alias. Un LLM no tiene por qué
saber contar caracteres, y una posición inventada contamina el corpus sin
dejar rastro. Como efecto lateral, un nombre que el modelo alucinó **no
aparece en el texto y se descarta solo** — la verificación es gratis.

`brand_id` queda poblado cuando el nombre extraído sí resulta estar en el
universo. C10 lo declara: `brand_id IS NULL` ⇒ `metodo='descubrimiento'`,
pero no al revés. Esa es la vía para medir el recall del descubrimiento
contra el matcher determinista.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from segunlaia.scoring.menciones import (
    Mencion, MatcherAlias, normalizar, plegar_acentos,
)

INSTRUCCION = (
    "Extrae TODAS las entidades nombradas que aparecen en el texto: marcas, "
    "empresas, instituciones y organizaciones. Devuelve cada nombre EXACTAMENTE "
    "como aparece escrito en el texto, sin traducir, sin corregir y sin "
    "expandir siglas. No incluyas personas, lugares, ni nombres que no estén "
    "literalmente en el texto. No inventes."
)

#: Schema de salida (JSON Schema, para OpenAI).
SCHEMA_JSON = {
    "type": "object",
    "properties": {
        "entidades": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"nombre": {"type": "string"}},
                "required": ["nombre"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["entidades"],
    "additionalProperties": False,
}

#: El mismo schema en el dialecto de Google (tipos en mayúscula, sin
#: `additionalProperties`).
SCHEMA_GOOGLE = {
    "type": "OBJECT",
    "properties": {
        "entidades": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"nombre": {"type": "STRING"}},
                "required": ["nombre"],
            },
        }
    },
    "required": ["entidades"],
}


@dataclass(frozen=True)
class Extractor:
    """Un extractor de descubrimiento."""
    nombre: str
    proveedor: str           # 'openai' | 'google'
    modelo: str
    matcher_version: str
    secreto: str             # nombre del secreto en Secret Manager


EXTRACTORES: dict[str, Extractor] = {
    "gpt-6-luna": Extractor(
        nombre="gpt-6-luna", proveedor="openai", modelo="gpt-6-luna",
        matcher_version="desc-gpt-6-luna-v1", secreto="OPENAI_API_KEY"),
    "gemini-3.8-flash": Extractor(
        nombre="gemini-3.8-flash", proveedor="google", modelo="gemini-3.8-flash",
        matcher_version="desc-gemini-3.8-flash-v1", secreto="GOOGLE_AI_API_KEY"),
}


# --------------------------------------------------------------------------
# Construcción del batch
# --------------------------------------------------------------------------

def linea_batch(extractor: Extractor, response_id: str, answer_text: str) -> dict:
    """Una línea del JSONL de entrada del batch.

    **`custom_id` es el `response_id` y nada más.** Los resultados del batch
    llegan en cualquier orden; se indexan por `custom_id`, nunca por posición.
    """
    if not response_id:
        raise ValueError("custom_id vacío: los resultados no se podrían indexar")
    if extractor.proveedor == "openai":
        return {
            "custom_id": response_id,
            "method": "POST",
            "url": "/v1/chat/completions",
            "body": {
                "model": extractor.modelo,
                "messages": [
                    {"role": "system", "content": INSTRUCCION},
                    {"role": "user", "content": answer_text},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "entidades", "strict": True,
                                    "schema": SCHEMA_JSON},
                },
            },
        }
    if extractor.proveedor == "google":
        return {
            "key": response_id,
            "request": {
                "system_instruction": {"parts": [{"text": INSTRUCCION}]},
                "contents": [{"role": "user", "parts": [{"text": answer_text}]}],
                "generation_config": {
                    "response_mime_type": "application/json",
                    "response_schema": SCHEMA_GOOGLE,
                },
            },
        }
    raise ValueError(f"proveedor desconocido: {extractor.proveedor}")


def custom_id_de(linea: dict, extractor: Extractor) -> str:
    return linea["custom_id"] if extractor.proveedor == "openai" else linea["key"]


# --------------------------------------------------------------------------
# Lectura del resultado
# --------------------------------------------------------------------------

class ResultadoIlegible(ValueError):
    """La línea del batch no trae una respuesta utilizable."""


def nombres_de_resultado(linea: dict, extractor: Extractor) -> tuple[str, list[str]]:
    """`(response_id, nombres)` de una línea de salida del batch.

    Levanta `ResultadoIlegible` cuando la fila trae un error del proveedor o
    un JSON que no cumple el schema. El llamador cuenta esas filas y sigue:
    **una respuesta que falló no puede hacer caer el resto de un batch ya
    pagado.**
    """
    try:
        if extractor.proveedor == "openai":
            rid = linea["custom_id"]
            if linea.get("error"):
                raise ResultadoIlegible(str(linea["error"])[:200])
            cuerpo = linea["response"]["body"]
            texto = cuerpo["choices"][0]["message"]["content"]
        else:
            rid = linea["key"]
            if linea.get("error"):
                raise ResultadoIlegible(str(linea["error"])[:200])
            texto = (linea["response"]["candidates"][0]["content"]
                     ["parts"][0]["text"])
    except ResultadoIlegible:
        raise
    except (KeyError, IndexError, TypeError) as e:
        raise ResultadoIlegible(f"forma inesperada: {type(e).__name__} {e}") from e

    try:
        datos = json.loads(texto)
        crudos = [e["nombre"] for e in datos["entidades"]]
    except (ValueError, KeyError, TypeError) as e:
        raise ResultadoIlegible(f"JSON fuera de schema: {e}") from e

    vistos, salida = set(), []
    for n in crudos:
        if not isinstance(n, str):
            continue
        n = n.strip()
        clave = plegar_acentos(n).lower()
        if n and clave not in vistos:
            vistos.add(clave)
            salida.append(n)
    return rid, salida


# --------------------------------------------------------------------------
# Ubicación determinista en el texto
# --------------------------------------------------------------------------

_W = r"[0-9A-Za-z_]"


def _patron(nombre: str) -> re.Pattern[str] | None:
    n = plegar_acentos(nombre).strip()
    if not n:
        return None
    return re.compile(r"(?<!" + _W + r")" + re.escape(n) + r"(?!" + _W + r")",
                      re.IGNORECASE)


@dataclass(frozen=True)
class ResumenUbicacion:
    ubicadas: int = 0
    no_estan_en_el_texto: int = 0
    del_universo: int = 0


def menciones_de_descubrimiento(
    response_id: str, run_id: str, answer_text: str, nombres: list[str],
    matcher: MatcherAlias, matcher_version: str,
) -> tuple[list[Mencion], ResumenUbicacion]:
    """Ubica cada nombre extraído en el texto y arma las filas C10.

    Un nombre que el modelo devolvió pero que **no está en el texto** se
    descarta y se cuenta: es una alucinación, y el contrato no la puede
    guardar porque `pos_char` no existiría.
    """
    texto = normalizar(answer_text or "")
    del_universo = {m.brand_id: m for m in matcher.menciones(response_id, run_id,
                                                             answer_text or "")}
    # clave normalizada de cada marca conocida, para resolver `brand_id`
    conocidas = {plegar_acentos(m.mencion).lower(): bid
                 for bid, m in del_universo.items()}

    salida: list[Mencion] = []
    ubicadas = perdidas = enuniverso = 0
    ya: set[str] = set()
    for nombre in nombres:
        pat = _patron(nombre)
        if pat is None:
            continue
        aciertos = list(pat.finditer(texto))
        if not aciertos:
            perdidas += 1
            continue
        clave = plegar_acentos(nombre).lower()
        if clave in ya:
            continue
        ya.add(clave)
        primera = aciertos[0]
        brand_id = conocidas.get(clave)
        if brand_id is not None:
            enuniverso += 1
        ubicadas += 1
        salida.append(Mencion(
            response_id=response_id, run_id=run_id,
            matcher_version=matcher_version, brand_id=brand_id,
            mencion=(answer_text or "")[primera.start():primera.end()],
            pos_char=primera.start() + 1, veces=len(aciertos),
            metodo="descubrimiento",
            # C10: `confianza` hereda `riesgo_matching`, que solo existe para
            # marcas del universo. Una entidad descubierta no lo tiene.
            confianza=None,
        ))
    salida.sort(key=lambda m: (m.pos_char, m.brand_id or "", m.mencion))
    return salida, ResumenUbicacion(ubicadas, perdidas, enuniverso)


# --------------------------------------------------------------------------
# Procesamiento de la salida del batch
# --------------------------------------------------------------------------

@dataclass
class ResumenBatch:
    """Qué pasó con un archivo de salida de batch."""
    leidas: int = 0
    ilegibles: int = 0
    sin_texto: int = 0
    ubicadas: int = 0
    no_estan_en_el_texto: int = 0
    del_universo: int = 0
    filas: int = 0


def procesar_salida_batch(
    lineas, extractor: Extractor, textos: dict[str, str], run_id: str,
    matcher: MatcherAlias, filas_por_lote: int = 5000,
):
    """Recorre la salida del batch y va entregando lotes de filas C10.

    Generador de `(lote, resumen)`: el llamador escribe cada lote apenas lo
    recibe. **Los resultados se indexan por `custom_id`, nunca por posición**
    — llegan en cualquier orden.

    Una fila ilegible (error del proveedor, JSON fuera de schema) se cuenta y
    se sigue: **un batch ya pagado no puede caerse entero porque una
    respuesta falló**. Lo mismo con una respuesta que el batch devuelve y que
    no está en `textos` — no se puede ubicar nada sin el texto original.

    El resumen que acompaña a cada lote es acumulado, así que el último vale
    por toda la corrida.
    """
    resumen = ResumenBatch()
    lote: list[Mencion] = []
    for linea in lineas:
        if isinstance(linea, str):
            if not linea.strip():
                continue
            try:
                linea = json.loads(linea)
            except ValueError:
                resumen.ilegibles += 1
                continue
        try:
            rid, nombres = nombres_de_resultado(linea, extractor)
        except ResultadoIlegible:
            resumen.ilegibles += 1
            continue
        resumen.leidas += 1
        texto = textos.get(rid)
        if texto is None:
            resumen.sin_texto += 1
            continue
        ms, ub = menciones_de_descubrimiento(
            rid, run_id, texto, nombres, matcher, extractor.matcher_version)
        resumen.ubicadas += ub.ubicadas
        resumen.no_estan_en_el_texto += ub.no_estan_en_el_texto
        resumen.del_universo += ub.del_universo
        lote.extend(ms)
        if len(lote) >= filas_por_lote:
            resumen.filas += len(lote)
            yield lote, resumen
            lote = []
    resumen.filas += len(lote)
    yield lote, resumen
