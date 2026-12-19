#!/usr/bin/env python
"""Extractores de descubrimiento en batch (C10, `metodo='descubrimiento'`).

Tres pasos, cada uno reanudable:

    python -m scripts.descubrimiento_batch --extractor gpt-6-luna --preflight
    python -m scripts.descubrimiento_batch --extractor gpt-6-luna --despachar
    python -m scripts.descubrimiento_batch --extractor gpt-6-luna --recoger

**El pre-flight es obligatorio antes de despachar** y el script lo hace
cumplir: `--despachar` corre el pre-flight primero y aborta si falla. El
proyecto ya perdió una corrida porque `gemini-2.5-flash` dejó de servirse a
cuentas nuevas (D19); que un modelo esté en la página de precios no garantiza
que nos lo sirvan.

**No hay archivo de estado local.** El id del batch se recupera del propio
proveedor filtrando por `metadata`, así que perder el terminal no pierde el
trabajo. `--recoger` persiste a BigQuery apenas llegan los resultados:
etiquetas pagadas que se pierden se pagan dos veces.

Batch elimina el peor gotcha del proyecto —el job que se cuelga vivo sin
avanzar— porque no hay conexión HTTP de larga duración.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

from scripts import _destino
from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring import descubrimiento as DESC
from segunlaia.scoring.descubrimiento import (
    EXTRACTORES, INSTRUCCION, SCHEMA_GOOGLE, SCHEMA_JSON, Extractor,
    ResultadoIlegible, ResumenUbicacion, linea_batch,
    menciones_de_descubrimiento, nombres_de_resultado,
)
from segunlaia.scoring.menciones import MatcherAlias

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"
ETIQUETA = "segunlaia-descubrimiento"


def secreto(nombre: str) -> str:
    from google.cloud import secretmanager
    sm = secretmanager.SecretManagerServiceClient()
    return sm.access_secret_version(request={
        "name": f"projects/{PROJECT}/secrets/{nombre}/versions/latest"
    }).payload.data.decode().strip()


def _http(metodo, url, headers, cuerpo=None, binario=None):
    datos = binario if binario is not None else (
        json.dumps(cuerpo).encode() if cuerpo is not None else None)
    req = urllib.request.Request(url, data=datos, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            crudo = r.read()
            try:
                return r.status, json.loads(crudo.decode())
            except ValueError:
                return r.status, crudo.decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:600]


# --------------------------------------------------------------------------
# Pre-flight
# --------------------------------------------------------------------------

def preflight(ex: Extractor, clave: str) -> tuple[bool, str]:
    """Una llamada real con NUESTRA cuenta. Listar el modelo no alcanza."""
    sonda = "Los bancos grandes en Chile son Banco de Chile y BCI."
    if ex.proveedor == "openai":
        st, r = _http("POST", "https://api.openai.com/v1/chat/completions",
                      {"Authorization": f"Bearer {clave}",
                       "Content-Type": "application/json"},
                      {"model": ex.modelo,
                       "messages": [{"role": "system", "content": INSTRUCCION},
                                    {"role": "user", "content": sonda}],
                       "response_format": {"type": "json_schema", "json_schema": {
                           "name": "entidades", "strict": True, "schema": SCHEMA_JSON}}})
        if st != 200:
            return False, f"HTTP {st}: {str(r)[:300]}"
        efectivo = r.get("model")
        contenido = r["choices"][0]["message"]["content"]
    else:
        # ⚠️ La llave de Google viaja en la URL porque su API no acepta
        # header. Va inline a propósito: así no existe una variable `url`
        # que alguien pueda imprimir para depurar. Si llega a extraerse a
        # una variable, enmascararla antes de imprimirla.
        st, r = _http("POST",
                      f"https://generativelanguage.googleapis.com/v1beta/"
                      f"models/{ex.modelo}:generateContent?key={clave}",
                      {"Content-Type": "application/json"},
                      {"systemInstruction": {"parts": [{"text": INSTRUCCION}]},
                       "contents": [{"role": "user", "parts": [{"text": sonda}]}],
                       "generationConfig": {"responseMimeType": "application/json",
                                            "responseSchema": SCHEMA_GOOGLE}})
        if st != 200:
            return False, f"HTTP {st}: {str(r)[:300]}"
        efectivo = r.get("modelVersion")
        contenido = r["candidates"][0]["content"]["parts"][0]["text"]
    try:
        nombres = [e["nombre"] for e in json.loads(contenido)["entidades"]]
    except (ValueError, KeyError, TypeError) as e:
        # **Acotado a lo que de verdad pueden tirar `json.loads` y un acceso
        # por clave**, que es lo mismo que ya hace `descubrimiento.parsear`.
        # Antes era un `except Exception` ancho, en un archivo que lee llaves
        # de proveedor: no había fuga demostrada —lo que envuelve es la
        # salida del modelo, y el `str()` de un error de JSON o de un
        # `KeyError` es inocuo—, pero **un `except` ancho no promete nada
        # sobre lo que va a capturar mañana**. Con los tipos acotados sí
        # sabemos qué puede traer este mensaje; lo que no esperábamos se
        # propaga en vez de volverse una cadena.
        return False, f"salida fuera de schema: {type(e).__name__}: {e}"
    # El modelo EFECTIVO, no el alias pedido — el hallazgo alias-vs-snapshot
    # de C1: un proveedor puede reapuntar un alias sin avisar.
    return True, f"modelo efectivo={efectivo!r} · entidades={nombres}"


# --------------------------------------------------------------------------
# Despacho y recolección (solo OpenAI por ahora; Google va por su Batch API)
# --------------------------------------------------------------------------

def _oa(clave):
    return {"Authorization": f"Bearer {clave}"}


def despachar_openai(ex, clave, lineas, etiqueta):
    cuerpo = ("\n".join(json.dumps(l, ensure_ascii=False) for l in lineas)
              ).encode("utf-8")
    borde = "----segunlaia%d" % time.time()
    partes = []
    for campo, valor in (("purpose", "batch"),):
        partes.append(f"--{borde}\r\nContent-Disposition: form-data; "
                      f'name="{campo}"\r\n\r\n{valor}\r\n'.encode())
    partes.append(f"--{borde}\r\nContent-Disposition: form-data; name=\"file\"; "
                  f'filename="entrada.jsonl"\r\n'
                  f"Content-Type: application/jsonl\r\n\r\n".encode())
    partes.append(cuerpo)
    partes.append(f"\r\n--{borde}--\r\n".encode())
    st, r = _http("POST", "https://api.openai.com/v1/files",
                  {**_oa(clave), "Content-Type": f"multipart/form-data; boundary={borde}"},
                  binario=b"".join(partes))
    if st != 200:
        raise SystemExit(f"subida del archivo falló: HTTP {st} {str(r)[:400]}")
    file_id = r["id"]
    print(f"archivo subido: {file_id} ({len(cuerpo)/1e6:.1f} MB, {len(lineas)} pedidos)")
    st, r = _http("POST", "https://api.openai.com/v1/batches",
                  {**_oa(clave), "Content-Type": "application/json"},
                  {"input_file_id": file_id, "endpoint": "/v1/chat/completions",
                   "completion_window": "24h",
                   "metadata": {"proyecto": ETIQUETA, "extractor": ex.nombre,
                                "matcher_version": ex.matcher_version,
                                "etiqueta": etiqueta}})
    if st != 200:
        raise SystemExit(f"creación del batch falló: HTTP {st} {str(r)[:400]}")
    return r["id"], r["status"]


def buscar_batch_openai(ex, clave, etiqueta):
    """Recupera el batch más reciente de este extractor desde el proveedor.
    No hay archivo de estado local que se pueda perder.

    Filtra por `etiqueta` además de por extractor para que un batch de humo
    (`--etiqueta smoke`) no se confunda con el de la corrida real ni le
    bloquee el despacho."""
    st, r = _http("GET", "https://api.openai.com/v1/batches?limit=100", _oa(clave))
    if st != 200:
        raise SystemExit(f"listado de batches falló: HTTP {st} {str(r)[:300]}")
    propios = [b for b in r.get("data", [])
               if (b.get("metadata") or {}).get("proyecto") == ETIQUETA
               and (b.get("metadata") or {}).get("extractor") == ex.nombre
               and (b.get("metadata") or {}).get("etiqueta") == etiqueta]
    return propios[0] if propios else None


def estado_batch_openai(batch_id, clave):
    st, r = _http("GET", f"https://api.openai.com/v1/batches/{batch_id}", _oa(clave))
    if st != 200:
        raise SystemExit(f"estado del batch falló: HTTP {st} {str(r)[:300]}")
    return r


def bajar_archivo_openai(file_id, clave):
    st, r = _http("GET", f"https://api.openai.com/v1/files/{file_id}/content", _oa(clave))
    if st != 200:
        raise SystemExit(f"descarga falló: HTTP {st} {str(r)[:300]}")
    return r if isinstance(r, str) else json.dumps(r)


# --------------------------------------------------------------------------
# Google — Batch API de Gemini
# --------------------------------------------------------------------------
#
# ESTADO: escrito y armado, **nada de esto se pudo ejercitar contra la API**.
# El tope de gasto mensual del proyecto de AI Studio está agotado y devuelve
# 429 a todo lo que no sea lectura — se probó, y **hasta subir un archivo de
# 800 bytes rebota con 429**, así que ni siquiera el camino de upload quedó
# validado.
#
# Lo único verificado contra la cuenta real: `GET /v1beta/files` y
# `GET /v1beta/batches` responden 200 (los endpoints existen y la llave los
# alcanza) y `gemini-3.8-flash` está en el catálogo servido.
#
# O sea: **esto es código sin probar.** El primer `--despachar` que corra de
# verdad es el que lo valida, y por eso conviene correrlo primero con
# `--limite 5 --etiqueta smoke`, como se hizo con OpenAI. Lo que sí protege
# es el pre-flight: no hay forma de despachar sin que antes una llamada real
# devuelva 200.

_G = "https://generativelanguage.googleapis.com"


def subir_archivo_google(clave, cuerpo: bytes, nombre="entrada.jsonl"):
    """Upload simple (multipart) a la Files API."""
    lindero = "----segunlaia%d" % time.time()
    meta = json.dumps({"file": {"display_name": nombre}}).encode()
    partes = [
        f"--{lindero}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode(),
        meta, b"\r\n",
        f"--{lindero}\r\nContent-Type: application/jsonl\r\n\r\n".encode(),
        cuerpo, f"\r\n--{lindero}--\r\n".encode(),
    ]
    st, r = _http("POST", f"{_G}/upload/v1beta/files?key={clave}&uploadType=multipart",
                  {"Content-Type": f"multipart/related; boundary={lindero}"},
                  binario=b"".join(partes))
    if st != 200:
        raise SystemExit(f"subida a Google falló: HTTP {st} {str(r)[:400]}")
    return r["file"]["name"]


def despachar_google(ex, clave, lineas, etiqueta):
    cuerpo = ("\n".join(json.dumps(l, ensure_ascii=False) for l in lineas)).encode("utf-8")
    nombre = subir_archivo_google(clave, cuerpo)
    print(f"archivo subido: {nombre} ({len(cuerpo)/1e6:.1f} MB, {len(lineas)} pedidos)")
    st, r = _http("POST", f"{_G}/v1beta/models/{ex.modelo}:batchGenerateContent?key={clave}",
                  {"Content-Type": "application/json"},
                  {"batch": {"display_name": f"{ETIQUETA}:{ex.nombre}:{etiqueta}",
                             "input_config": {"file_name": nombre}}})
    if st != 200:
        raise SystemExit(f"creación del batch falló: HTTP {st} {str(r)[:400]}")
    return r["name"], r.get("metadata", {}).get("state", "desconocido")


def buscar_batch_google(ex, clave, etiqueta):
    st, r = _http("GET", f"{_G}/v1beta/batches?key={clave}&pageSize=100", {})
    if st != 200:
        raise SystemExit(f"listado de batches falló: HTTP {st} {str(r)[:300]}")
    marca = f"{ETIQUETA}:{ex.nombre}:{etiqueta}"
    propios = [b for b in (r.get("operations") or [])
               if (b.get("metadata") or {}).get("displayName") == marca]
    return propios[0] if propios else None


def estado_batch_google(nombre, clave):
    st, r = _http("GET", f"{_G}/v1beta/{nombre}?key={clave}", {})
    if st != 200:
        raise SystemExit(f"estado del batch falló: HTTP {st} {str(r)[:300]}")
    return r


def bajar_archivo_google(nombre, clave):
    st, r = _http("GET", f"{_G}/v1beta/{nombre}:download?alt=media&key={clave}", {})
    if st != 200:
        raise SystemExit(f"descarga falló: HTTP {st} {str(r)[:300]}")
    return r if isinstance(r, str) else json.dumps(r)


# --------------------------------------------------------------------------

def _filas(lote):
    """Agrupa el lote por respuesta antes de numerar.

    `orden` de C10 es el rank DENTRO de una respuesta. Numerar el lote
    entero de corrido daría órdenes de 1 a 5.000 y rompería el contrato.
    """
    import collections as _c
    por_resp = _c.defaultdict(list)
    for m in lote:
        por_resp[m.response_id].append(m)
    filas = []
    for ms in por_resp.values():
        filas.extend(MBQ.filas_de_respuesta(ms))
    return filas


def _vivo(batch, ex):
    """¿Hay un batch de este extractor que todavía sirve? Devuelve su id o None.

    No se despacha uno nuevo mientras exista: 3.520 pedidos duplicados son
    3.520 pedidos pagados dos veces.
    """
    if not batch:
        return None
    if ex.proveedor == "openai":
        return (batch["id"]
                if batch["status"] not in ("failed", "expired", "cancelled") else None)
    meta = batch.get("metadata") or {}
    estado = meta.get("state", "")
    malo = estado.endswith(("FAILED", "CANCELLED", "EXPIRED"))
    return batch["name"] if not malo else None


def respuestas_categoria(client, project, dataset, run_id, limite=None):
    from google.cloud import bigquery
    sql = (f"SELECT response_id, run_id, answer_text\n"
           f"FROM `{project}.{dataset}.raw_responses`\n"
           f"WHERE run_id = @run_id AND level = 'category' AND status = 'ok'\n"
           f"ORDER BY response_id")
    if limite:
        sql += f"\nLIMIT {int(limite)}"
    job = client.query(sql, job_config=bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("run_id", "STRING", run_id)]))
    return [(f.response_id, f.run_id, f.answer_text) for f in job.result()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--extractor", required=True, choices=sorted(EXTRACTORES))
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--despachar", action="store_true")
    ap.add_argument("--recoger", action="store_true")
    ap.add_argument("--batch-id", default=None)
    ap.add_argument("--etiqueta", default=RUN_ID)
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--run-id", default=RUN_ID)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    args = ap.parse_args(argv)

    ex = EXTRACTORES[args.extractor]
    clave = secreto(ex.secreto)
    print(f"extractor {ex.nombre} · modelo {ex.modelo} · "
          f"matcher_version {ex.matcher_version}")

    if args.preflight or args.despachar:
        ok, detalle = preflight(ex, clave)
        print(f"PRE-FLIGHT: {'OK' if ok else 'FALLÓ'} · {detalle}")
        if not ok:
            print("\nNo se despacha nada. Un modelo listado en el catálogo no es\n"
                  "un modelo servido a esta cuenta — esa es toda la razón de\n"
                  "existir de este paso (D19).")
            return 2
        if args.preflight and not args.despachar:
            return 0

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)

    if args.despachar:
        filas = respuestas_categoria(client, args.project, args.dataset,
                                     args.run_id, args.limite)
        print(f"{len(filas)} respuestas de nivel categoría · "
              f"{sum(len(t) for _, _, t in filas)/1e6:.2f} M caracteres")
        buscar = buscar_batch_openai if ex.proveedor == "openai" else buscar_batch_google
        existente = buscar(ex, clave, args.etiqueta)
        vivo = _vivo(existente, ex)
        if vivo:
            print(f"YA HAY un batch de este extractor: {vivo}. No se despacha otro.")
            print(f"  recoge con: --extractor {ex.nombre} --recoger")
            return 0
        lineas = [linea_batch(ex, rid, txt) for rid, _, txt in filas]
        ids = {l["custom_id"] for l in lineas}
        assert len(ids) == len(lineas), "custom_id repetido: los resultados no se podrían indexar"
        despachar = despachar_openai if ex.proveedor == "openai" else despachar_google
        bid, estado = despachar(ex, clave, lineas, args.etiqueta)
        print(f"BATCH DESPACHADO: {bid} ({estado})")
        print(f"  recoge con: python -m scripts.descubrimiento_batch "
              f"--extractor {ex.nombre} --recoger")
        return 0

    if args.recoger:
        bid = args.batch_id
        if bid is None:
            buscar = buscar_batch_openai if ex.proveedor == "openai" else buscar_batch_google
            b = buscar(ex, clave, args.etiqueta)
            if b is None:
                print("no hay batch de este extractor en el proveedor")
                return 1
            bid = b["id"] if ex.proveedor == "openai" else b["name"]
        if ex.proveedor == "openai":
            b = estado_batch_openai(bid, clave)
            estado, listo = b["status"], b["status"] == "completed"
            salida_id = b.get("output_file_id")
            detalle = b.get("request_counts")
        else:
            b = estado_batch_google(bid, clave)
            meta = b.get("metadata") or {}
            estado = meta.get("state", "?")
            listo = bool(b.get("done"))
            salida_id = ((b.get("response") or {}).get("responsesFile"))
            detalle = meta.get("batchStats")
        print(f"batch {bid} · estado {estado} · {detalle}")
        if not listo:
            print("todavía no está listo. Vuelve a correr esto mismo más tarde: "
                  "el id se recupera solo desde el proveedor.")
            return 4

        brands = load_alpha_brands(DATA_DIR / "brands.alpha.yaml")
        matcher = MatcherAlias(brands, "alias-v4")
        textos = {rid: txt for rid, _, txt in respuestas_categoria(
            client, args.project, args.dataset, args.run_id)}

        bajar = bajar_archivo_openai if ex.proveedor == "openai" else bajar_archivo_google
        contenido = bajar(salida_id, clave)
        resumen = None
        for lote, resumen in DESC.procesar_salida_batch(
                contenido.splitlines(), ex, textos, args.run_id, matcher):
            if lote:
                print(f"  escribiendo {len(lote)} filas…", flush=True)
                MBQ.escribir(client, args.project, args.dataset, _filas(lote))
        print(f"LISTO · {resumen.leidas} respuestas leídas · "
              f"{resumen.ilegibles} ilegibles · {resumen.sin_texto} sin texto")
        print(f"  filas escritas en menciones            : {resumen.filas}")
        print(f"  entidades ubicadas en el texto         : {resumen.ubicadas}")
        print(f"  devueltas pero AUSENTES (alucinadas)   : "
              f"{resumen.no_estan_en_el_texto}")
        print(f"  de las ubicadas, ya en el universo     : {resumen.del_universo}")
        return 0

    ap.error("pasa --preflight, --despachar o --recoger")


if __name__ == "__main__":
    sys.exit(main())
