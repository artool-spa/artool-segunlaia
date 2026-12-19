"""De la salida del modelo a las filas de C19 (`extraccion_items` y
`extraccion_respuestas`). Sin E/S: recibe la respuesta y el resultado."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from segunlaia.cualitativa import citas, esquema, mojibake

ESTADOS = ("ok", "invalida", "rechazada", "truncada", "error")
#: Estados ya pagados: la reanudación no los vuelve a despachar.
PAGADOS = frozenset({"ok", "invalida", "rechazada", "truncada"})

_IDENTIDAD = ("response_id", "run_id", "brand_id", "platform", "reactivo_id",
              "registro", "web_search")


@dataclass(frozen=True)
class Respuesta:
    """Una fila de `raw_responses` con lo que el extractor necesita."""
    response_id: str
    run_id: str
    brand_id: str
    platform: str
    reactivo_id: str
    registro: str
    web_search: bool
    prompt_text: str
    answer_text: str
    con_fuente: bool


@dataclass(frozen=True)
class Resultado:
    """Lo que devolvió el batch para una petición."""
    tipo: str                  # succeeded | errored | canceled | expired
    stop_reason: str | None = None
    texto: str | None = None   # el bloque de texto (JSON) de la salida
    modelo: str | None = None
    lote_id: str | None = None
    detalle: str | None = None
    tokens_entrada: int | None = None
    tokens_cache_escritura: int | None = None
    tokens_cache_lectura: int | None = None
    tokens_salida: int | None = None
    costo_usd: float | None = None


def item_id(response_id: str, extractor_version: str, orden: int) -> str:
    return hashlib.sha256(
        f"{response_id}|{extractor_version}|{orden}".encode()).hexdigest()


def filas(resp: Respuesta, res: Resultado, extractor_version: str,
          extraido_en: str) -> tuple[dict, list[dict]]:
    """`(fila de extraccion_respuestas, filas de extraccion_items)`."""
    items: list[dict] = []
    descartados = 0
    detalle = res.detalle
    if res.tipo != "succeeded":
        estado = "error"
    elif res.stop_reason == "refusal":
        estado = "rechazada"
    elif res.stop_reason == "max_tokens":
        estado = "truncada"
    else:
        try:
            v = esquema.validar_salida(res.texto or "", resp.reactivo_id)
            estado = "ok"
        except esquema.SalidaInvalida as e:
            estado, detalle = "invalida", str(e)
        else:
            # El modelo a veces emite UTF-8 leído como cp1250/latin-2/cp1256
            # («operaciĂłn»). Se repara ANTES de verificar la cita (la cita
            # reparada sí está en `answer_text`) y lo irrecuperable se descarta:
            # texto roto no se escribe.
            reparados, rotos = [], []
            for it in v.items:
                it2, motivo = mojibake.reparar_item(it)
                if motivo:
                    rotos.append((it["orden"], motivo))
                else:
                    reparados.append(it2)
            descartadas = list(v.descartados) + rotos
            descartados = len(descartadas)
            if descartadas:
                detalle = "; ".join(f"{o}: {m}" for o, m in descartadas)[:1000]
            for it in reparados:
                ver = citas.verificar(resp.answer_text, it["cita"])
                fila = {k: getattr(resp, k) for k in _IDENTIDAD}
                fila.update({
                    "item_id": item_id(resp.response_id, extractor_version,
                                       it["orden"]),
                    "extractor_version": extractor_version,
                    "con_fuente": resp.con_fuente,
                    "orden": it["orden"],
                    "seccion": it["seccion"], "campo": it["campo"],
                    "tema": it["tema"], "tema_libre": it["tema_libre"],
                    "signo": it["signo"], "valor": it["valor"],
                    "clave": it["clave"], "organismo": it["organismo"],
                    "anio": it["anio"], "monto": it["monto"],
                    "sujeto": it["sujeto"], "sujeto_nombre": it["sujeto_nombre"],
                    "cita": ver.cita,
                    "cita_modelo": it["cita"] if it["cita"] != ver.cita else None,
                    "pos_char": ver.pos_char, "largo": ver.largo,
                    "verificacion": ver.verificacion,
                    "verificador_version": citas.VERSION,
                })
                items.append(fila)
    respuesta = {k: getattr(resp, k) for k in _IDENTIDAD}
    respuesta.update({
        "extractor_version": extractor_version,
        "estado": estado,
        "modelo": res.modelo, "lote_id": res.lote_id,
        "salida_cruda": res.texto, "detalle_error": detalle,
        "tokens_entrada": res.tokens_entrada,
        "tokens_cache_escritura": res.tokens_cache_escritura,
        "tokens_cache_lectura": res.tokens_cache_lectura,
        "tokens_salida": res.tokens_salida,
        "costo_usd": res.costo_usd,
        "n_items": len(items),
        "n_items_descartados": descartados,
        "n_citas_no_encontradas": sum(
            1 for i in items if i["verificacion"] == citas.NO_ENCONTRADA),
        "con_fuente": resp.con_fuente,
        "extraido_en": extraido_en,
    })
    return respuesta, items
