"""Despacho y recolección por BATCH de los jueces de polaridad (D56).

**Existe porque el alcance aprobado no cabe sincrónico.** 1.2+1.3+1.4 son
2.895 respuestas × 3 jueces: sincrónico cuesta el doble que en batch y rompe
el techo aprobado. El batch no es una optimización acá, es la condición para
poder correrlo.

Tres proveedores, tres formas, y **ninguna se parece a la otra** — por eso
cada una tiene su función en vez de un `if` adentro de una sola:

    openai      POST /v1/files (multipart) -> POST /v1/batches
                resultados: JSONL por linea, `custom_id`
    google      POST /v1beta/models/{m}:batchGenerateContent (inline)
                resultados: `response.inlinedResponses`, `metadata.key`
    anthropic   POST /v1/messages/batches
                resultados: JSONL en `results_url`, `custom_id`

**Sin archivo de estado local.** Los ids de batch se recuperan del propio
proveedor filtrando por metadata: perder el terminal no pierde el trabajo, y
una etiqueta pagada que se pierde se paga dos veces.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

ETIQUETA_PROYECTO = "segunlaia-polaridad"


def url_segura(url):
    """La URL con el valor de `?key=` reemplazado por `***`.

    **Existe para que la prohibición tenga salida.** La llave de Google viaja
    en la URL porque su API no acepta header; OpenAI y Anthropic van por
    header y son seguras por construcción. Alguien va a necesitar depurar un
    batch que falla, y si lo único que hay es la URL cruda va a escribir
    `print(url)`. Con esto a mano escribe `print(url_segura(url))`, que es
    igual de rápido y no filtra.

    Enmascara el valor COMPLETO: no hay prefijo seguro de una credencial.
    No sirve para mensajes de error ni para `SystemExit` —ahí van el código
    HTTP y el cuerpo, como ya está—; sirve para depurar a mano.
    """
    return re.sub(r"([?&]key=)[^&\s]*", r"\1***", url)


def _http(metodo, url, headers, cuerpo=None, binario=None, timeout=600):
    datos = binario if binario is not None else (
        json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None)
    req = urllib.request.Request(url, data=datos, headers=headers,
                                 method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            crudo = r.read()
            try:
                return r.status, json.loads(crudo.decode())
            except ValueError:
                return r.status, crudo.decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:800]


# ------------------------------------------------------------------- OpenAI

def despachar_openai(clave, lineas, etiqueta, juez):
    cuerpo = ("\n".join(json.dumps(l, ensure_ascii=False) for l in lineas)
              ).encode("utf-8")
    borde = "----segunlaia%d" % time.time()
    partes = [
        f"--{borde}\r\nContent-Disposition: form-data; "
        f'name="purpose"\r\n\r\nbatch\r\n'.encode(),
        f'--{borde}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="entrada.jsonl"\r\n'
        f"Content-Type: application/jsonl\r\n\r\n".encode(),
        cuerpo, f"\r\n--{borde}--\r\n".encode()]
    st, r = _http("POST", "https://api.openai.com/v1/files",
                  {"Authorization": f"Bearer {clave}",
                   "Content-Type": f"multipart/form-data; boundary={borde}"},
                  binario=b"".join(partes))
    if st != 200:
        raise SystemExit(f"openai: subida falló HTTP {st} {str(r)[:400]}")
    st, r = _http("POST", "https://api.openai.com/v1/batches",
                  {"Authorization": f"Bearer {clave}",
                   "Content-Type": "application/json"},
                  {"input_file_id": r["id"],
                   "endpoint": "/v1/chat/completions",
                   "completion_window": "24h",
                   "metadata": {"proyecto": ETIQUETA_PROYECTO,
                                "etiqueta": etiqueta, "juez": juez}})
    if st != 200:
        raise SystemExit(f"openai: creación falló HTTP {st} {str(r)[:400]}")
    return r["id"], r["status"]


def estado_openai(clave, bid):
    st, r = _http("GET", f"https://api.openai.com/v1/batches/{bid}",
                  {"Authorization": f"Bearer {clave}"})
    if st != 200:
        raise SystemExit(f"openai: estado HTTP {st}")
    listo = r["status"] in ("completed", "failed", "expired", "cancelled")
    return r["status"], listo, r


def recoger_openai(clave, info):
    """`{response_id: (contenido, usage, modelo_efectivo)}`."""
    fid = info.get("output_file_id")
    if not fid:
        return {}
    st, txt = _http("GET", f"https://api.openai.com/v1/files/{fid}/content",
                    {"Authorization": f"Bearer {clave}"})
    if st != 200:
        raise SystemExit(f"openai: descarga HTTP {st}")
    out = {}
    for linea in (txt if isinstance(txt, str) else json.dumps(txt)).splitlines():
        if not linea.strip():
            continue
        d = json.loads(linea)
        cuerpo = ((d.get("response") or {}).get("body") or {})
        try:
            contenido = cuerpo["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            continue
        u = cuerpo.get("usage") or {}
        out[d["custom_id"]] = (contenido,
                               {"in": u.get("prompt_tokens", 0),
                                "out": u.get("completion_tokens", 0)},
                               cuerpo.get("model"))
    return out


# ------------------------------------------------------------------- Google

def despachar_google(clave, lineas, etiqueta, juez, modelo):
    # ⚠️ La llave de Google viaja en la URL porque su API no acepta header.
    # OpenAI y Anthropic van por header y son seguras por construcción; ésta
    # no, y la diferencia tiene que ser visible para quien edite.
    # **Esta cadena NUNCA se imprime ni va en un mensaje de error.**
    # Para depurar, usar url_segura(), que enmascara el ?key=.
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{modelo}:batchGenerateContent?key={clave}")
    st, r = _http("POST", url, {"Content-Type": "application/json"},
                  {"batch": {"displayName": f"{ETIQUETA_PROYECTO}-{etiqueta}",
                             "inputConfig": {"requests": {"requests": lineas}}}})
    if st != 200:
        raise SystemExit(f"google: creación falló HTTP {st} {str(r)[:400]}")
    return r["name"], (r.get("metadata") or {}).get("state")


def estado_google(clave, nombre):
    # ⚠️ La llave de Google viaja en la URL porque su API no acepta header.
    # **Esta cadena NUNCA se imprime ni va en un mensaje de error.**
    # Para depurar, usar url_segura(), que enmascara el ?key=.
    st, r = _http("GET", f"https://generativelanguage.googleapis.com/v1beta/"
                         f"{nombre}?key={clave}", {})
    if st != 200:
        raise SystemExit(f"google: estado HTTP {st}")
    estado = (r.get("metadata") or {}).get("state")
    listo = estado not in ("BATCH_STATE_PENDING", "BATCH_STATE_RUNNING")
    return estado, listo, r


def recoger_google(clave, info):
    inl = ((info.get("response") or {}).get("inlinedResponses")
           or {}).get("inlinedResponses") or []
    out = {}
    for x in inl:
        k = (x.get("metadata") or {}).get("key")
        resp = x.get("response") or {}
        try:
            contenido = resp["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError):
            continue
        u = resp.get("usageMetadata") or {}
        out[k] = (contenido,
                  {"in": u.get("promptTokenCount", 0),
                   "out": (u.get("candidatesTokenCount", 0)
                           + u.get("thoughtsTokenCount", 0))},
                  resp.get("modelVersion"))
    return out


# ---------------------------------------------------------------- Anthropic

def despachar_anthropic(clave, lineas, etiqueta, juez):
    st, r = _http("POST", "https://api.anthropic.com/v1/messages/batches",
                  {"x-api-key": clave, "anthropic-version": "2023-06-01",
                   "Content-Type": "application/json"},
                  {"requests": lineas})
    if st != 200:
        raise SystemExit(f"anthropic: creación falló HTTP {st} {str(r)[:400]}")
    return r["id"], r["processing_status"]


def estado_anthropic(clave, bid):
    st, r = _http("GET",
                  f"https://api.anthropic.com/v1/messages/batches/{bid}",
                  {"x-api-key": clave, "anthropic-version": "2023-06-01"})
    if st != 200:
        raise SystemExit(f"anthropic: estado HTTP {st}")
    return r["processing_status"], r["processing_status"] == "ended", r


def recoger_anthropic(clave, info):
    url = info.get("results_url")
    if not url:
        return {}
    st, txt = _http("GET", url, {"x-api-key": clave,
                                 "anthropic-version": "2023-06-01"})
    if st != 200:
        raise SystemExit(f"anthropic: resultados HTTP {st}")
    out = {}
    for linea in (txt if isinstance(txt, str) else json.dumps(txt)).splitlines():
        if not linea.strip():
            continue
        d = json.loads(linea)
        res = d.get("result") or {}
        if res.get("type") != "succeeded":
            continue
        msg = res["message"]
        texto = next((b.get("text") for b in msg.get("content", [])
                      if b.get("type") == "text"), None)
        if texto is None:
            continue
        u = msg.get("usage") or {}
        out[d["custom_id"]] = (texto,
                               {"in": u.get("input_tokens", 0),
                                "out": u.get("output_tokens", 0)},
                               msg.get("model"))
    return out


# ------------------------------------------------------------------ fachada

DESPACHO = {"openai": despachar_openai, "google": despachar_google,
            "anthropic": despachar_anthropic}
ESTADO = {"openai": estado_openai, "google": estado_google,
          "anthropic": estado_anthropic}
RECOLECCION = {"openai": recoger_openai, "google": recoger_google,
               "anthropic": recoger_anthropic}


def despachar(juez, clave, lineas, etiqueta):
    """Devuelve `(id_del_batch, estado)`."""
    if juez.proveedor == "google":
        return despachar_google(clave, lineas, etiqueta, juez.nombre,
                                juez.modelo)
    if juez.proveedor not in DESPACHO:
        raise ValueError(f"sin camino de batch: {juez.proveedor} "
                         f"(perplexity no tiene: solo sonar-deep-research)")
    return DESPACHO[juez.proveedor](clave, lineas, etiqueta, juez.nombre)
