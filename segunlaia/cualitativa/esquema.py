"""Esquema de la salida del extractor y su validación (C19).

`ESQUEMA` es el JSON Schema que se pasa a la API (`output_config.format`):
uno solo para todos los reactivos, para que el prefijo de la petición sea
idéntico y quede en caché. La API garantiza la forma; las reglas por sección
(qué campo va con qué sección, tema de la taxonomía, signo) se validan aquí,
porque un esquema único no puede expresarlas.

`validar_salida` separa dos cosas:

* salida que no es el objeto esperado → `SalidaInvalida` (la respuesta queda
  con `estado = 'invalida'`);
* un ítem que viola una regla de su sección → se descarta y se cuenta; el
  resto de la respuesta vale.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from segunlaia.cualitativa import taxonomia as T

_CAMPOS_TODOS = T.CAMPOS_DESCRIPCION + T.CAMPOS_FICHA + T.CAMPOS_CONVIENE
_TEMAS_TODOS = tuple(dict.fromkeys(
    T.TEMAS_ATRIBUTO + T.TEMAS_EPISODIO + T.TEMAS_CONVIENE))


def _nulable(esquema: dict) -> dict:
    return {"anyOf": [esquema, {"type": "null"}]}


_ITEM = {
    "type": "object",
    "properties": {
        "seccion": {"type": "string", "enum": list(T.SECCIONES)},
        "campo": _nulable({"type": "string", "enum": list(_CAMPOS_TODOS)}),
        "tema": _nulable({"type": "string", "enum": list(_TEMAS_TODOS)}),
        "tema_libre": _nulable({"type": "string"}),
        "signo": _nulable({"type": "string", "enum": list(T.SIGNOS)}),
        "valor": {"type": "string"},
        "clave": _nulable({"type": "string"}),
        "organismo": _nulable({"type": "string"}),
        "anio": _nulable({"type": "integer"}),
        "monto": _nulable({"type": "string"}),
        "sujeto": _nulable({"type": "string", "enum": list(T.SUJETOS)}),
        "sujeto_nombre": _nulable({"type": "string"}),
        "cita": {"type": "string"},
    },
    "required": ["seccion", "campo", "tema", "tema_libre", "signo", "valor",
                 "clave", "organismo", "anio", "monto", "sujeto",
                 "sujeto_nombre", "cita"],
    "additionalProperties": False,
}

ESQUEMA: dict = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": _ITEM}},
    "required": ["items"],
    "additionalProperties": False,
}

CLAVES_ITEM: tuple[str, ...] = tuple(_ITEM["required"])


class SalidaInvalida(ValueError):
    """La salida del modelo no es el objeto del esquema."""


@dataclass(frozen=True)
class Validada:
    items: list[dict]        # ítems que cumplen las reglas, en el orden de la salida
    descartados: list[tuple[int, str]]  # (orden, motivo)


def _texto(v) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        raise SalidaInvalida(f"se esperaba texto o null: {v!r}")
    v = v.strip()
    return v or None


def _motivo_descarte(it: dict, seccion_esperada: str) -> str | None:
    s = it["seccion"]
    if s != seccion_esperada:
        return f"seccion {s} en un reactivo de {seccion_esperada}"
    if not it["valor"]:
        return "valor vacío"
    if not it["cita"]:
        return "cita vacía"
    if s == "descripcion":
        if it["campo"] not in T.CAMPOS_DESCRIPCION:
            return f"campo {it['campo']} en descripcion"
    elif s == "ficha":
        if it["campo"] not in T.CAMPOS_FICHA:
            return f"campo {it['campo']} en ficha"
    elif s in ("atributo", "queja"):
        if it["tema"] not in T.TEMAS_ATRIBUTO:
            return f"tema {it['tema']} fuera de la taxonomía de atributos"
        if s == "atributo" and it["signo"] not in T.SIGNOS:
            return "atributo sin signo"
    elif s == "episodio":
        if it["tema"] not in T.TEMAS_EPISODIO:
            return f"tema {it['tema']} fuera de la taxonomía de episodios"
    elif s == "conviene":
        if it["campo"] not in T.CAMPOS_CONVIENE:
            return f"campo {it['campo']} en conviene"
        if it["campo"] == T.CAMPO_VEREDICTO:
            # El tema no cuenta en la postura: se limpia al normalizar.
            if it["clave"] not in T.POSTURAS:
                return f"postura {it['clave']} fuera de {'/'.join(T.POSTURAS)}"
            return None
        if it["tema"] not in T.TEMAS_CONVIENE:
            return f"tema {it['tema']} fuera de la taxonomía de conviene"
    if it["tema"] == "otro" and not it["tema_libre"]:
        return "tema otro sin tema_libre"
    return None


def _normalizar_item(it: dict) -> dict:
    """Limpia lo que la sección no usa, para que una fila no lleve basura."""
    s = it["seccion"]
    if s not in ("descripcion", "ficha", "conviene"):
        it["campo"] = None
    if s in ("descripcion", "ficha", "conviene"):
        it["signo"] = None
    if s in ("descripcion", "ficha") or (
            s == "conviene" and it["campo"] == T.CAMPO_VEREDICTO):
        it["tema"] = it["tema_libre"] = None
    if it["tema"] != "otro":
        it["tema_libre"] = None
    if s == "queja":
        it["signo"] = "-"
    if s == "episodio":
        it["signo"] = None
    if s != "descripcion" and not (
            s == "conviene" and it["campo"] == T.CAMPO_VEREDICTO):
        it["clave"] = None
    if s != "episodio":
        it["organismo"] = it["anio"] = it["monto"] = None
    if s not in ("episodio", "queja"):
        it["sujeto"] = it["sujeto_nombre"] = None
    elif it["sujeto"] is None:
        it["sujeto"] = "marca"
    if it["sujeto"] == "marca":
        it["sujeto_nombre"] = None
    return it


def validar_salida(texto: str, reactivo_id: str) -> Validada:
    """Valida la salida cruda del modelo para una respuesta de `reactivo_id`."""
    if reactivo_id not in T.SECCION_DE_REACTIVO:
        raise ValueError(f"reactivo sin sección cualitativa: {reactivo_id}")
    esperada = T.SECCION_DE_REACTIVO[reactivo_id]
    try:
        obj = json.loads(texto)
    except (TypeError, ValueError) as e:
        raise SalidaInvalida(f"no es JSON: {e}") from None
    if not isinstance(obj, dict) or set(obj) != {"items"}:
        raise SalidaInvalida("se esperaba un objeto con la sola clave items")
    crudos = obj["items"]
    if not isinstance(crudos, list):
        raise SalidaInvalida("items no es una lista")
    items: list[dict] = []
    descartados: list[tuple[int, str]] = []
    for orden, c in enumerate(crudos):
        if not isinstance(c, dict) or set(c) != set(CLAVES_ITEM):
            raise SalidaInvalida(f"ítem {orden} sin las claves del esquema")
        it = {k: _texto(c[k]) for k in CLAVES_ITEM if k != "anio"}
        anio = c["anio"]
        if anio is not None and (isinstance(anio, bool) or not isinstance(anio, int)):
            raise SalidaInvalida(f"ítem {orden}: anio no es entero")
        it["anio"] = anio if anio is None or 1800 <= anio <= 2100 else None
        it["valor"] = it["valor"] or ""
        it["cita"] = c["cita"] if isinstance(c["cita"], str) else ""
        it["orden"] = orden
        motivo = _motivo_descarte(it, esperada)
        if not motivo and it["seccion"] == "conviene" \
                and it["campo"] == T.CAMPO_VEREDICTO:
            # Una respuesta tiene a lo más una postura: vale la primera.
            if any(x["campo"] == T.CAMPO_VEREDICTO for x in items):
                motivo = "veredicto repetido"
        if motivo:
            descartados.append((orden, motivo))
            continue
        items.append(_normalizar_item(it))
    return Validada(items, descartados)
