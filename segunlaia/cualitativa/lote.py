"""Cliente de Message Batches de Anthropic para el extractor cualitativo (C19).

**Sin archivo de estado obligatorio.** El `custom_id` de cada petición lleva
la respuesta y la huella de la versión del extractor, así que los
resultados se identifican solos: perder la terminal no pierde lo pagado,
porque `lotes_de_la_version` los vuelve a encontrar en la API (los
resultados viven 29 días) y la escritura en BigQuery es idempotente.

`client` es un `anthropic.Anthropic` o un doble de test con la misma
superficie (`messages.batches.create/retrieve/results/list`,
`messages.count_tokens`).
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator

import anthropic

from segunlaia.cualitativa import costo, esquema, prompt, version
from segunlaia.cualitativa.filas import Respuesta, Resultado

MAX_PETICIONES_LOTE = 10_000   # bajo el límite de la API (100.000 y 256 MB)
LARGO_PREFIJO_RESPUESTA = 48


def custom_id(response_id: str, extractor_version: str) -> str:
    """`<48 hex de response_id>_<huella de 12 hex>`: 61 caracteres, dentro del
    patrón de la API (`^[a-zA-Z0-9_-]{1,64}$`)."""
    huella = extractor_version.split("-", 1)[1]
    return f"{response_id[:LARGO_PREFIJO_RESPUESTA]}_{huella}"


def es_de_la_version(cid: str, extractor_version: str) -> bool:
    return cid.endswith("_" + extractor_version.split("-", 1)[1])


def sistema(ttl: str = version.CACHE_TTL) -> list[dict]:
    return [{"type": "text", "text": prompt.SISTEMA,
             "cache_control": {"type": "ephemeral", "ttl": ttl}}]


def parametros(resp: Respuesta, marca: str, alias: list[str],
               ttl: str = version.CACHE_TTL) -> dict:
    """Los parámetros de una petición a `messages.create`."""
    p = version.PARAMETROS
    return {
        "model": version.MODELO,
        "max_tokens": p["max_tokens"],
        "thinking": p["thinking"],
        "output_config": {
            "effort": p["output_config_effort"],
            "format": {"type": "json_schema", "schema": esquema.ESQUEMA},
        },
        "system": sistema(ttl),
        "messages": [{"role": "user", "content": prompt.mensaje_usuario(
            marca=marca, alias=alias, reactivo_id=resp.reactivo_id,
            registro=resp.registro, web_search=resp.web_search,
            pregunta=resp.prompt_text, respuesta=resp.answer_text)}],
    }


def peticiones(respuestas: Iterable[Respuesta], nombres: dict[str, tuple[str, list[str]]],
               extractor_version: str, ttl: str = version.CACHE_TTL) -> list[dict]:
    out, vistos = [], set()
    for r in respuestas:
        cid = custom_id(r.response_id, extractor_version)
        if cid in vistos:
            raise ValueError(f"custom_id repetido: {cid}")
        vistos.add(cid)
        marca, alias = nombres[r.brand_id]
        out.append({"custom_id": cid, "params": parametros(r, marca, alias, ttl)})
    return out


def despachar(client, pets: list[dict]) -> list[str]:
    """Crea los lotes y devuelve sus ids. Es el ÚNICO punto que gasta."""
    ids = []
    for i in range(0, len(pets), MAX_PETICIONES_LOTE):
        lote = client.messages.batches.create(requests=pets[i:i + MAX_PETICIONES_LOTE])
        ids.append(lote.id)
    return ids


def _resultados(client, lt) -> list:
    """Resultados de un lote terminado, o `[]` si ya no los tiene.

    Un lote terminado puede no tener `results_url`: sus resultados vencieron
    (la API los guarda 29 días) o no llegó a producir ninguno. Pedírselos
    al SDK levanta `AnthropicError`; acá se tratan como «no trae nada»: no
    hay resultados que recoger ni peticiones que puedan pagarse dos veces.

    Un lote vencido puede conservar `results_url` y aun así la API responde
    404 «has no available results» (`NotFoundError`): se trata igual. Solo
    el 404: un 5xx, un 429 o un corte de red no prueban que el lote esté
    vacío, y devolver `[]` ahí dejaría despachar peticiones ya pagadas.
    """
    if lt.processing_status != "ended" or not getattr(lt, "results_url", None):
        return []
    try:
        return list(client.messages.batches.results(lt.id))
    except anthropic.NotFoundError:
        return []


def lotes_de_la_version(client, extractor_version: str) -> list[str]:
    """Ids de los lotes terminados que contienen peticiones de esta versión."""
    ids = []
    for lt in client.messages.batches.list(limit=100):
        res = _resultados(client, lt)
        if res and es_de_la_version(res[0].custom_id, extractor_version):
            ids.append(lt.id)
    return ids


def bloqueos_de_despacho(client, extractor_version: str, cids: set[str],
                         ignorar: frozenset[str] = frozenset(),
                         recogidos: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Razones para NO despachar: volver a enviar una petición ya enviada la
    paga dos veces. Bloquea si hay un lote sin terminar (no se puede saber
    qué contiene hasta que termina), salvo que su id venga en `ignorar` (quien
    despacha afirma que no es de este extractor), o si un lote terminado de
    esta versión trae resultados de peticiones que se iban a enviar (hay que
    recogerlos primero). `recogidos`: custom_id cuyo resultado YA está
    escrito en BigQuery para esta versión (p. ej. una `truncada` que se
    reintenta): su resultado en el lote no es «sin recoger» y no bloquea."""
    razones = []
    for lt in client.messages.batches.list(limit=100):
        if lt.processing_status != "ended":
            if lt.id not in ignorar:
                razones.append(f"el lote {lt.id} está {lt.processing_status}")
            continue
        ya = [r.custom_id for r in _resultados(client, lt)
              if es_de_la_version(r.custom_id, extractor_version)
              and r.custom_id in cids and r.custom_id not in recogidos]
        if ya:
            razones.append(f"el lote {lt.id} ya trae {len(ya)} de estas "
                           f"peticiones sin recoger")
    return razones


def _uso(u, ttl: str = version.CACHE_TTL, batch: bool = True) -> dict:
    g = lambda k: getattr(u, k, None) or 0  # noqa: E731
    d = {"tokens_entrada": g("input_tokens"),
         "tokens_cache_escritura": g("cache_creation_input_tokens"),
         "tokens_cache_lectura": g("cache_read_input_tokens"),
         "tokens_salida": g("output_tokens")}
    d["costo_usd"] = round(costo.costo_usd(
        entrada=d["tokens_entrada"], salida=d["tokens_salida"],
        cache_escritura=d["tokens_cache_escritura"],
        cache_lectura=d["tokens_cache_lectura"], ttl=ttl, batch=batch), 8)
    return d


def _ttl_escrito(u) -> str:
    """El TTL con que se escribió la caché, según el desglose de `usage`."""
    cc = getattr(u, "cache_creation", None)
    if cc is not None and (getattr(cc, "ephemeral_1h_input_tokens", 0) or 0) > 0:
        return "1h"
    return "5m"


def resultado(r, lote_id: str) -> Resultado:
    """Un elemento de `batches.results` como `Resultado`."""
    tipo = r.result.type
    if tipo != "succeeded":
        err = getattr(r.result, "error", None)
        return Resultado(tipo=tipo, lote_id=lote_id,
                         detalle=f"{tipo}: {getattr(err, 'type', '') or ''} "
                                 f"{getattr(getattr(err, 'error', None), 'message', '') or ''}".strip())
    return resultado_de_mensaje(r.result.message, lote_id)


def resultado_de_mensaje(msg, lote_id: str | None, batch: bool = True) -> Resultado:
    """Un `Message` de la API (del lote o de `messages.create`) como
    `Resultado`; `batch` elige la tarifa con que se anota `costo_usd`."""
    texto = next((b.text for b in msg.content if b.type == "text"), None)
    detalle = None
    if msg.stop_reason == "refusal":
        sd = getattr(msg, "stop_details", None)
        detalle = f"refusal: {getattr(sd, 'category', None)}"
    return Resultado(tipo="succeeded", stop_reason=msg.stop_reason, texto=texto,
                     modelo=msg.model, lote_id=lote_id, detalle=detalle,
                     **_uso(msg.usage, _ttl_escrito(msg.usage), batch))


#: `lote_id` de una fila extraída por la vía síncrona: no hay lote; queda el
#: id del mensaje para poder rastrearla.
PREFIJO_SINCRONO = "sincrono:"


def extraer_sincrono(client, pet: dict) -> Resultado:
    """Una petición por la vía síncrona (`messages.create`), a tarifa
    completa. GASTA. Un error de la API vuelve como `errored` (estado
    `error`, que la reanudación vuelve a pedir), nunca como excepción."""
    try:
        msg = client.messages.create(**pet["params"])
    except Exception as e:  # noqa: BLE001 — cualquier falla queda en la fila
        return Resultado(tipo="errored", lote_id=PREFIJO_SINCRONO.rstrip(":"),
                         detalle=f"errored: {type(e).__name__} {str(e)[:300]}".strip())
    return resultado_de_mensaje(msg, PREFIJO_SINCRONO + (getattr(msg, "id", "") or ""),
                                batch=False)


def recoger(client, lote_id: str, pendientes: dict[str, Respuesta],
            extractor_version: str) -> Iterator[tuple[Respuesta, Resultado]]:
    """Resultados del lote que corresponden a respuestas pendientes de esta
    versión. Un resultado de otra versión o de una respuesta ya escrita se
    ignora (nunca se sobreescribe lo pagado)."""
    lt = client.messages.batches.retrieve(lote_id)
    if lt.processing_status != "ended":
        raise RuntimeError(f"el lote {lote_id} no ha terminado: {lt.processing_status}")
    if not getattr(lt, "results_url", None):
        raise RuntimeError(f"el lote {lote_id} terminó sin resultados disponibles "
                           "(vencidos a los 29 días o nunca producidos)")
    for r in client.messages.batches.results(lote_id):
        if not es_de_la_version(r.custom_id, extractor_version):
            continue
        resp = pendientes.get(r.custom_id)
        if resp is not None:
            yield resp, resultado(r, lote_id)


def contar_tokens(client, params: dict, con_formato: bool = True) -> int:
    """Tokens de entrada de una petición, con la API de conteo (no cobra).

    Con `con_formato` incluye el esquema de salida y la configuración de
    razonamiento, que también se cobran como entrada."""
    kw = {k: params[k] for k in ("model", "system", "messages")}
    if con_formato:
        kw["output_config"] = params["output_config"]
        kw["thinking"] = params["thinking"]
    return client.messages.count_tokens(**kw).input_tokens
