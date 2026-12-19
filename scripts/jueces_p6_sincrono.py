#!/usr/bin/env python
"""Jueces P6 por la vía SÍNCRONA, sobre los casos que armó `rejuicio_p6 --preparar`.

Para trabajos chicos (bajo ~US$ 10–30) el lote no compensa: puede pasar horas
en cola. Este script hace las mismas llamadas que las líneas del lote
(`polaridad.linea_batch_p6`), una por (juez, respuesta), y deja el estado en
la MISMA carpeta y con los mismos archivos que `rejuicio_p6`, así que
`escribir_rejuicio_p6` y `rejuicio_p6 --resumen` funcionan igual.

    # plan y costo, sin llamar a nadie
    PYTHONPATH=. python -m scripts.jueces_p6_sincrono --carpeta <c> \\
        --matcher-version <v> --tope-usd 30
    # llamar
    PYTHONPATH=. python -m scripts.jueces_p6_sincrono --carpeta <c> \\
        --matcher-version <v> --tope-usd 30 --ejecutar

**Lo pagado se persiste al llegar.** Cada salida se agrega (append + fsync) a
`sincrono.jsonl` apenas vuelve, con su uso y su costo SÍNCRONO real (precio
de lista, sin descuento de lote). Después, por tramos, se registran los
eventos `intento`/`enviado`/`recogido` y `resultados.jsonl` con
`rejuicio_p6.recoger` (que anota el costo a precio de lote: el gasto real es
el de `sincrono.jsonl`).

**Reanudable.** Lo que ya está en `sincrono.jsonl` no se vuelve a pedir: un
tramo cortado a la mitad se completa con las llamadas que faltan y se
recoge. Un (juez, respuesta) con resultado legible en `resultados.jsonl` no
se pide de nuevo; uno ilegible se reintenta hasta `MAX_INTENTOS`.

**Tope por costo real.** Antes de cada tramo: gasto síncrono real acumulado
+ estimación síncrona del tramo (2 × la cota de lote) ≤ `--tope-usd`. Si no
cabe, se detiene. El tope es del acumulado de la carpeta.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from scripts import _destino
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_batch as PB
from segunlaia.scoring import rejuicio_p6 as R

PROJECT, DATASET = _destino.destino()
ARCHIVO = "sincrono.jsonl"


def costo_sincrono(juez: P.JuezPol, uso: dict) -> float:
    return P.costo_usd(uso.get("in", 0) or 0, uso.get("out", 0) or 0, juez,
                       batch=False, llamadas=1)


def llamar(juez: P.JuezPol, clave: str, linea: dict):
    """`(contenido, uso, modelo_efectivo)` o levanta `RuntimeError` con el
    código HTTP (nunca la URL: la de Google lleva la llave)."""
    if juez.proveedor == "openai":
        st, r = PB._http("POST", "https://api.openai.com/v1/chat/completions",
                         {"Authorization": f"Bearer {clave}",
                          "Content-Type": "application/json"}, linea["body"])
        if st != 200:
            raise RuntimeError(f"openai HTTP {st} {str(r)[:300]}")
        u = r.get("usage") or {}
        return (r["choices"][0]["message"]["content"],
                {"in": u.get("prompt_tokens", 0),
                 "out": u.get("completion_tokens", 0)}, r.get("model"))
    if juez.proveedor == "google":
        # ⚠️ La llave va en la URL: esta cadena NUNCA se imprime.
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{juez.modelo}:generateContent?key={clave}")
        st, r = PB._http("POST", url, {"Content-Type": "application/json"},
                         linea["request"])
        if st != 200:
            raise RuntimeError(f"google HTTP {st} {str(r)[:300]}")
        partes = r["candidates"][0]["content"]["parts"]
        texto = next(p["text"] for p in partes
                     if "text" in p and not p.get("thought"))
        u = r.get("usageMetadata") or {}
        return (texto, {"in": u.get("promptTokenCount", 0),
                        "out": (u.get("candidatesTokenCount", 0)
                                + u.get("thoughtsTokenCount", 0))},
                r.get("modelVersion"))
    if juez.proveedor == "anthropic":
        st, r = PB._http("POST", "https://api.anthropic.com/v1/messages",
                         {"x-api-key": clave,
                          "anthropic-version": "2023-06-01",
                          "Content-Type": "application/json"}, linea["params"])
        if st != 200:
            raise RuntimeError(f"anthropic HTTP {st} {str(r)[:300]}")
        texto = next(b["text"] for b in r.get("content", [])
                     if b.get("type") == "text")
        u = r.get("usage") or {}
        return (texto, {"in": u.get("input_tokens", 0),
                        "out": u.get("output_tokens", 0)}, r.get("model"))
    raise ValueError(f"proveedor sin camino síncrono: {juez.proveedor}")


def leer_sincrono(carpeta: pathlib.Path) -> dict:
    """`{(lote, juez, response_id): fila}` de lo pagado (gana la última)."""
    return {(x["lote"], x["juez"], x["response_id"]): x
            for x in R.leer_jsonl(carpeta / ARCHIVO)}


def gastado_sincrono(carpeta: pathlib.Path) -> float:
    return sum(x["costo_usd_sincrono"] for x in leer_sincrono(carpeta).values())


def recoger_tramo(carpeta, lid, juez, casos_por_id):
    """Marca el tramo como enviado (si falta) y lo recoge desde
    `sincrono.jsonl`."""
    eventos = R.leer_jsonl(carpeta / "lotes.jsonl")
    if not any(e["evento"] == "enviado" and e["lote"] == lid for e in eventos):
        R.agregar_jsonl(carpeta / "lotes.jsonl", [{
            "evento": "enviado", "lote": lid, "batch_id": f"sincrono-{lid}",
            "estado": "sincrono", "en": R.ahora()}])
    pag = leer_sincrono(carpeta)
    salidas = {rid: (x["contenido"], x["uso"], x["modelo_efectivo"])
               for (l, j, rid), x in pag.items()
               if l == lid and x["contenido"] is not None}
    return R.recoger(carpeta, casos_por_id,
                     lambda j, b: ("completed (síncrono)", True, {}),
                     lambda j, info: salidas)


def correr_tramo(carpeta, lid, juez, casos, clave, hilos, candado):
    """Pide lo que falta del tramo `lid` y persiste cada salida al llegar."""
    hecho = {rid for (l, j, rid) in leer_sincrono(carpeta) if l == lid}
    faltan = [c for c in casos if c.response_id not in hecho]

    def una(c):
        linea = P.linea_batch_p6(juez, c)
        try:
            contenido, uso, efectivo = llamar(juez, clave, linea)
            err = None
        except Exception as e:  # noqa: BLE001
            contenido, uso, efectivo, err = None, {}, None, str(e)[:400]
        fila = {"lote": lid, "juez": juez.nombre,
                "response_id": c.response_id, "contenido": contenido,
                "uso": uso, "modelo_efectivo": efectivo, "error": err,
                "costo_usd_sincrono": round(costo_sincrono(juez, uso), 8),
                "en": R.ahora()}
        with candado:
            R.agregar_jsonl(carpeta / ARCHIVO, [fila])
        return fila

    with ThreadPoolExecutor(max_workers=hilos) as ex:
        filas = list(ex.map(una, faltan))
    return filas


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--carpeta", type=pathlib.Path, required=True)
    ap.add_argument("--matcher-version", required=True)
    ap.add_argument("--tope-usd", type=float, required=True,
                    help="tope del gasto síncrono REAL acumulado de la carpeta")
    ap.add_argument("--tramo", type=int, default=40,
                    help="respuestas por tramo (unidad de tope y de registro)")
    ap.add_argument("--hilos", type=int, default=8)
    ap.add_argument("--muestra", type=int, default=None)
    ap.add_argument("--ejecutar", action="store_true")
    args = ap.parse_args(argv)
    from scripts import rejuicio_p6 as S
    c = args.carpeta
    casos = S.cargar_casos(argparse.Namespace(
        carpeta=c, matcher_version=args.matcher_version))
    if args.muestra:
        casos = R.muestra(casos, args.muestra)
    por_id = {x.response_id: x for x in S.cargar_casos(argparse.Namespace(
        carpeta=c, matcher_version=args.matcher_version))}

    # 1 · Tramos cortados a la mitad: se completan antes que nada.
    est = R.estado(c)
    pendientes_de_antes = dict(est.huerfanos) | dict(est.en_vuelo)
    gastado = gastado_sincrono(c)
    pend = R.pendientes(casos, est)
    est_sinc = {j.nombre: 2 * sum(R.costo_estimado(j, x) for x in pend[j.nombre])
                for j in R.JUECES}
    print(f"casos: {len(casos)} · gastado síncrono real: US$ {gastado:.4f} · "
          f"tope US$ {args.tope_usd:.2f}")
    for j in R.JUECES:
        print(f"  {j.nombre:6} pendientes {len(pend[j.nombre]):5} · estimado "
              f"síncrono (cota) US$ {est_sinc[j.nombre]:.2f}")
    print(f"  tramos a medias: {len(pendientes_de_antes)} · total estimado "
          f"US$ {sum(est_sinc.values()):.2f}")
    if not args.ejecutar:
        print("SECO: no se llamó a ningún proveedor.")
        return 0

    from scripts.polaridad_piloto import secreto
    claves = {j.nombre: secreto(j.secreto) for j in R.JUECES}
    candado = threading.Lock()
    por_nombre = {j.nombre: j for j in R.JUECES}
    for lid, intento in sorted(pendientes_de_antes.items()):
        j = por_nombre[intento["juez"]]
        cs = [por_id[r] for r in intento["response_ids"]]
        correr_tramo(c, lid, j, cs, claves[j.nombre], args.hilos, candado)
        print(f"  completado tramo {lid} {j.nombre}: "
              f"{recoger_tramo(c, lid, j, por_id)['recogidos']}")

    # 2 · Tramos nuevos, intercalados por juez (el tope corta parejo).
    while True:
        est = R.estado(c)
        pend = R.pendientes(casos, est)
        trozos = [(j, pend[j.nombre][:args.tramo]) for j in R.JUECES
                  if pend[j.nombre]]
        if not trozos:
            break
        for j, cs in trozos:
            gastado = gastado_sincrono(c)
            estim = 2 * sum(R.costo_estimado(j, x) for x in cs)
            if gastado + estim > args.tope_usd:
                print(f"CORTE: gastado US$ {gastado:.4f} + tramo {j.nombre} "
                      f"US$ {estim:.4f} > tope US$ {args.tope_usd:.2f}")
                return 2
            lid = R.lotes_id()
            R.agregar_jsonl(c / "lotes.jsonl", [{
                "evento": "intento", "lote": lid, "juez": j.nombre,
                "proveedor": j.proveedor, "modelo": j.modelo,
                "prompt_sha": P.PROMPT_SHA_P6,
                "response_ids": [x.response_id for x in cs],
                "estimado_usd": round(estim / 2, 6), "via": "sincrono",
                "en": R.ahora()}])
            filas = correr_tramo(c, lid, j, cs, claves[j.nombre], args.hilos,
                                 candado)
            errs = [f["error"] for f in filas if f["error"]]
            r = recoger_tramo(c, lid, j, por_id)
            print(f"  {lid} {j.nombre}: {len(cs)} pedidas · {len(errs)} con "
                  f"error HTTP · gastado síncrono US$ {gastado_sincrono(c):.4f}",
                  flush=True)
            if errs:
                print(f"    p. ej. {errs[0][:200]}")
            if len(errs) == len(cs) > 1:
                # Proveedor caído: no se insiste. Una sola respuesta que
                # falla se reintenta hasta MAX_INTENTOS y queda con error.
                print("TODAS fallaron en este tramo: se detiene")
                return 2
    est = R.estado(c)
    print(f"LISTO · gastado síncrono real US$ {gastado_sincrono(c):.4f} · "
          f"resultados legibles {len(est.hechos)} · con error "
          f"{sum(est.errores.values())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
