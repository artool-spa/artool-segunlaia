#!/usr/bin/env python
"""Juicio de D3 (Recomendación espontánea): despacho y recolección por batch.

**Seco por defecto.** Sin `--despachar` ni `--recoger` no llama a ningún
proveedor ni escribe nada: lee las apariciones en BigQuery (solo lectura),
descuenta lo ya escrito en `recomendacion_veredictos` y muestra anclas,
respuestas y costo estimado por juez.

    # seco (lo que se pagaría), con dos prompts de ejemplo
    PYTHONPATH=. python -m scripts.recomendacion_jueces \
        --matcher-version alias-v8+u-bb8ab51319ab --mostrar 2
    # despacho (el operador con autorización); aborta si el estimado supera el tope
    ... --despachar --lote d3-20261018 --tope-usd 8
    # recolección reanudable; --seco cuenta sin escribir
    ... --recoger --lote d3-20261018 [--seco]

Alcance: respuestas de nivel categoría con `status='ok'` de 1.2 y 1.4 en
`recomendacion_juez.CATEGORIAS`, con **todas** sus apariciones
(`atribucion.apariciones_sql`: del matcher y asignadas por una persona,
también dudosas y negadas), igual que el despacho de polaridad. La unidad de
cobro es la respuesta: un juez clasifica todas sus anclas de una vez, así
que se pide la respuesta si le falta al menos una.

Reanudable: los ids de lote quedan en `entregables/recomendacion-batches.json`
(versionado) y en el metadata del proveedor; `--recoger` escribe con MERGE
insert-si-falta, así que repetirlo no duplica.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import pathlib
import sys

from scripts import _destino
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"
RAIZ = pathlib.Path(__file__).resolve().parents[1]
ARCHIVO_BATCHES = "entregables/recomendacion-batches.json"
ARCHIVO_TASAS = "entregables/polaridad-tasas.json"

SQL_RESPUESTAS = """
SELECT r.response_id, r.platform, r.category_id, r.reactivo_id, r.answer_text,
  ARRAY_AGG(STRUCT(m.mencion_id AS mencion_id, m.brand_id AS brand_id,
                   m.mencion AS mencion, m.pos_char AS pos_char,
                   m.veces AS veces, m.origen AS origen)
            ORDER BY m.pos_char, m.brand_id) AS menciones
FROM `{p}.{d}.raw_responses` r
JOIN {apariciones} m ON m.response_id = r.response_id
WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos)
  AND r.category_id IN UNNEST(@categorias)
GROUP BY 1, 2, 3, 4, 5
"""


def sql_respuestas(project: str, dataset: str) -> str:
    from segunlaia.scoring.atribucion import apariciones_sql
    return SQL_RESPUESTAS.format(p=project, d=dataset,
                                 apariciones=apariciones_sql(project, dataset))


def traer(client, run_id: str, matcher_version: str,
          categorias: tuple[str, ...] | None = None) -> list[P.RespuestaCaso]:
    """Respuestas de 1.2 y 1.4 con sus apariciones; `categorias` = None son
    las juzgadas (`recomendacion_juez.CATEGORIAS`)."""
    from google.cloud import bigquery
    from segunlaia.config import DATA_DIR, load_alpha_brands
    nombres = {b.brand_id: b.name
               for b in load_alpha_brands(DATA_DIR / "brands.alpha.yaml")}
    job = client.query(sql_respuestas(PROJECT, DATASET),
                       job_config=bigquery.QueryJobConfig(query_parameters=[
                           bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
                           bigquery.ScalarQueryParameter(
                               "matcher_version", "STRING", matcher_version),
                           bigquery.ArrayQueryParameter(
                               "reactivos", "STRING", list(RJ.REACTIVOS)),
                           bigquery.ArrayQueryParameter(
                               "categorias", "STRING",
                               list(categorias or RJ.CATEGORIAS))]))
    casos = []
    for f in job.result():
        ms = tuple(P.MencionCaso(
            brand_id=m["brand_id"],
            marca_nombre=nombres.get(m["brand_id"], m["brand_id"]),
            mencion=m["mencion"], pos_char=m["pos_char"],
            mencion_id=m["mencion_id"],
            veces=P.veces_de(m)) for m in f["menciones"])
        casos.append(P.RespuestaCaso(
            response_id=f["response_id"], run_id=run_id,
            reactivo_id=f["reactivo_id"], platform=f["platform"],
            categoria=f["category_id"], answer_text=f["answer_text"],
            menciones=ms, matcher_version=matcher_version))
    return sorted(casos, key=lambda c: c.response_id)


def ya_pagado(client, run_id: str) -> set[tuple[str, str]]:
    """`{(ancla_id, juez_version)}` escritos. Tabla inexistente = vacío."""
    from google.api_core.exceptions import NotFound
    from google.cloud import bigquery
    try:
        job = client.query(RB.anclas_escritas_sql(PROJECT, DATASET),
                           job_config=bigquery.QueryJobConfig(query_parameters=[
                               bigquery.ScalarQueryParameter("run", "STRING", run_id)]))
        return {(f["ancla_id"], f["juez_version"]) for f in job.result()}
    except NotFound:
        print(f"  (la tabla {RB.TABLA} no existe todavía: nada pagado)")
        return set()


def anclas(caso: P.RespuestaCaso) -> list[P.MencionCaso]:
    """Las apariciones en el orden en que el prompt las numera."""
    return P.marcar(caso.answer_text, caso.menciones)[1]


def falta(caso: P.RespuestaCaso, juez: P.JuezPol, pagado) -> bool:
    jv = RJ.juez_version(juez)
    return any((P.ancla_id(caso.run_id, caso.response_id, m.brand_id,
                           m.pos_char), jv) not in pagado
               for m in anclas(caso))


def cargar_tasas() -> dict[str, P.TasaMedida]:
    d = json.loads((RAIZ / ARCHIVO_TASAS).read_text())
    return {k: P.TasaMedida(v["in_por_respuesta"], v["out_por_respuesta"],
                            medida=v["medida"]) for k, v in d.items()}


def plan(casos, pagado, tasas, universo: dict[str, set[str]]) -> dict:
    """Qué se pediría y cuánto costaría, por juez, sin llamar a nadie."""
    por_juez = {}
    for juez in P.JUECES_PILOTO:
        pedir = [c for c in casos if falta(c, juez, pagado)]
        t = tasas[juez.identidad]
        uno = RJ.costo_estimado(juez, t, 1)
        # El costo se paga por respuesta; se reparte entre universo y resto
        # en proporción a las anclas de cada respuesta.
        n_univ = n_resto = 0
        usd_univ = usd_resto = 0.0
        for c in pedir:
            u = sum(1 for m in c.menciones
                    if m.brand_id in universo.get(c.categoria, ()))
            r = len(c.menciones) - u
            n_univ += u
            n_resto += r
            usd_univ += uno * u / len(c.menciones)
            usd_resto += uno * r / len(c.menciones)
        por_juez[juez.modelo] = {
            "juez_version": RJ.juez_version(juez),
            "respuestas": len(pedir), "anclas": n_univ + n_resto,
            "anclas_universo": n_univ, "anclas_resto": n_resto,
            "usd_batch": RJ.costo_estimado(juez, t, len(pedir)),
            "usd_batch_universo": usd_univ, "usd_batch_resto": usd_resto,
            "usd_directo": RJ.costo_estimado(juez, t, len(pedir), batch=False),
        }
    celdas = collections.Counter()
    for c in casos:
        for m in c.menciones:
            k = "universo" if m.brand_id in universo.get(c.categoria, ()) else "otra"
            celdas[(c.reactivo_id, c.categoria, k)] += 1
    return {
        "respuestas": len(casos),
        "anclas": sum(len(c.menciones) for c in casos),
        "anclas_universo": sum(v for (_, _, k), v in celdas.items()
                               if k == "universo"),
        "celdas": {f"{r}|{cat}|{k}": v
                   for (r, cat, k), v in sorted(celdas.items())},
        "por_juez": por_juez,
        "total_usd_batch": sum(j["usd_batch"] for j in por_juez.values()),
        "total_usd_directo": sum(j["usd_directo"] for j in por_juez.values()),
    }


def imprimir_plan(p: dict) -> None:
    print(f"\nALCANCE · {p['respuestas']} respuestas · {p['anclas']} anclas "
          f"({p['anclas_universo']} de marcas del universo de su categoría)")
    print("  reactivo · categoría · anclas (universo / otras marcas)")
    filas = collections.defaultdict(dict)
    for k, v in p["celdas"].items():
        r, cat, tipo = k.split("|")
        filas[(r, cat)][tipo] = v
    for (r, cat), d in sorted(filas.items()):
        print(f"    {r}  {cat:22s} {d.get('universo', 0):4d} / {d.get('otra', 0):4d}")
    print("\nPOR JUEZ (lo que falta pagar; tasas por respuesta medidas en "
          "polaridad, proxy)")
    for m, j in p["por_juez"].items():
        print(f"  {m:20s} {j['respuestas']:4d} respuestas · {j['anclas']:5d} "
              f"anclas · US$ {j['usd_batch']:.4f} batch · "
              f"US$ {j['usd_directo']:.4f} directo")
        print(f"  {'':20s} universo {j['anclas_universo']:5d} anclas · US$ "
              f"{j['usd_batch_universo']:.4f} | resto {j['anclas_resto']:5d} "
              f"anclas · US$ {j['usd_batch_resto']:.4f}  (batch, prorrateo "
              f"por anclas de cada respuesta)")
    tu = sum(j["usd_batch_universo"] for j in p["por_juez"].values())
    tr = sum(j["usd_batch_resto"] for j in p["por_juez"].values())
    print(f"  TOTAL US$ {p['total_usd_batch']:.4f} batch (universo US$ "
          f"{tu:.4f} · resto US$ {tr:.4f}) · "
          f"US$ {p['total_usd_directo']:.4f} directo")


def mostrar(casos, n: int) -> None:
    for c in casos[:n]:
        print("\n" + "-" * 72)
        print(f"response_id={c.response_id} · {c.reactivo_id} · {c.categoria} "
              f"· {c.platform}")
        print("SISTEMA:\n" + RJ.INSTRUCCIONES[c.reactivo_id])
        print("\nUSUARIO:\n" + RJ.mensaje_usuario(c))


def despachar(args, client, casos, pagado, p) -> int:
    from segunlaia.scoring import polaridad_batch as PB
    from scripts.polaridad_piloto import secreto
    if args.tope_usd is None:
        print("\n  --despachar exige --tope-usd. No se despachó nada.")
        return 3
    if p["total_usd_batch"] > args.tope_usd:
        print(f"\n  ABORTADO: estimado US$ {p['total_usd_batch']:.4f} > tope "
              f"US$ {args.tope_usd:.4f}. No se despachó nada.")
        return 3
    ruta = RAIZ / ARCHIVO_BATCHES
    registro = json.loads(ruta.read_text()) if ruta.exists() else {}
    for juez in P.JUECES_PILOTO:
        clave_reg = f"{juez.identidad}|{args.lote}"
        if clave_reg in registro:
            print(f"  {juez.modelo}: el lote {args.lote} ya está despachado "
                  f"({registro[clave_reg]['id']}); se saltea")
            continue
        lineas = [RJ.linea_batch(juez, c) for c in casos
                  if falta(c, juez, pagado)]
        if not lineas:
            print(f"  {juez.modelo}: nada pendiente")
            continue
        bid, estado = PB.despachar(juez, secreto(juez.secreto), lineas,
                                   args.lote)
        registro[clave_reg] = {"id": bid, "estado": estado,
                               "respuestas": len(lineas),
                               "proveedor": juez.proveedor,
                               "modelo": juez.modelo, "lote": args.lote,
                               "prompt_sha": RJ.PROMPT_SHA}
        # Se guarda tras cada juez: un corte a mitad no pierde los ids.
        ruta.write_text(json.dumps(registro, indent=2, ensure_ascii=False))
        print(f"  {juez.modelo}: {len(lineas)} respuestas -> {bid} ({estado})")
    print(f"\n  ids en {ARCHIVO_BATCHES}")
    return 0


def estado(args) -> int:
    """Estado de cada lote del registro, sin bajar resultados ni escribir.
    Código de salida: 0 todos terminados, 1 alguno en vuelo, 2 error o nada
    que consultar."""
    from segunlaia.scoring import polaridad_batch as PB
    from scripts.polaridad_piloto import secreto
    ruta = RAIZ / ARCHIVO_BATCHES
    registro = json.loads(ruta.read_text()) if ruta.exists() else {}
    vistos, en_vuelo, rotos = 0, 0, 0
    for clave_reg, info in sorted(registro.items()):
        if info.get("lote") != args.lote:
            continue
        juez = next((j for j in P.JUECES_PILOTO
                     if j.identidad == clave_reg.split("|")[0]), None)
        if juez is None:
            continue
        vistos += 1
        try:
            est, listo, _ = PB.ESTADO[juez.proveedor](secreto(juez.secreto),
                                                     info["id"])
        except Exception as e:  # el mensaje puede traer la URL con la llave
            rotos += 1
            print(f"  {juez.modelo:20s} ERROR {type(e).__name__}")
            continue
        en_vuelo += 0 if listo else 1
        print(f"  {juez.modelo:20s} {info['id']} · {est} · "
              f"{'TERMINADO' if listo else 'en vuelo'}")
    if vistos == 0:
        print(f"  sin lotes para {args.lote!r} en {ARCHIVO_BATCHES}")
        return 2
    return 2 if rotos else (1 if en_vuelo else 0)


def recoger(args, client, casos, pagado) -> int:
    """Baja lo terminado y lo escribe. Código de salida: 0 todo recogido,
    1 hay lotes en vuelo, 2 hubo errores o no había nada que recoger."""
    from segunlaia.scoring import polaridad_batch as PB
    from scripts.polaridad_piloto import secreto
    ruta = RAIZ / ARCHIVO_BATCHES
    if not ruta.exists():
        print("no hay lotes despachados")
        return 2
    registro = json.loads(ruta.read_text())
    por_id = {c.response_id: c for c in casos}
    ahora = dt.datetime.now(dt.timezone.utc).isoformat()
    considerados, pendientes, rotos, total = 0, [], [], 0
    for clave_reg, info in sorted(registro.items()):
        if info.get("lote") != args.lote:
            continue
        identidad = clave_reg.split("|")[0]
        juez = next((j for j in P.JUECES_PILOTO if j.identidad == identidad),
                    None)
        if juez is None:
            print(f"  {identidad}: no es juez de base, se saltea")
            continue
        if info.get("prompt_sha") != RJ.PROMPT_SHA:
            rotos.append((juez.modelo, "prompt_sha distinto del código"))
            print(f"  {juez.modelo}: el lote se pidió con el prompt "
                  f"{info.get('prompt_sha')} y el código es {RJ.PROMPT_SHA}; "
                  f"no se escribe")
            continue
        considerados += 1
        clave = secreto(juez.secreto)
        try:
            estado, listo, crudo = PB.ESTADO[juez.proveedor](clave, info["id"])
        except Exception as e:  # el mensaje puede traer la URL con la llave
            rotos.append((juez.modelo, type(e).__name__))
            print(f"  {juez.modelo}: ERROR al consultar estado — "
                  f"{type(e).__name__}")
            continue
        if not listo:
            pendientes.append(juez.modelo)
            print(f"  {juez.modelo}: {estado} — todavía no")
            continue
        salidas = PB.RECOLECCION[juez.proveedor](clave, crudo)
        filas, ilegibles, sin_caso = [], 0, 0
        for rid, (contenido, _uso, efectivo) in salidas.items():
            caso = por_id.get(rid)
            if caso is None:
                sin_caso += 1
                continue
            orden = anclas(caso)
            try:
                etq = RJ.parsear(contenido, len(orden), caso.reactivo_id)
            except P.SalidaIlegible:
                ilegibles += 1
                continue
            filas += [RB.fila(caso, m, etq[i], juez, efectivo, info["id"],
                              args.lote, ahora)
                      for i, m in enumerate(orden, start=1)]
        nuevas = sum(1 for f in filas
                     if (f["ancla_id"], f["juez_version"]) not in pagado)
        escritas = nuevas if args.seco else sum(
            RB.escribir(client, PROJECT, DATASET, filas[i:i + 2000])
            for i in range(0, len(filas), 2000))
        total += escritas
        print(f"  {juez.modelo}: {estado} · {len(salidas)} respuestas · "
              f"{ilegibles} ilegibles · {sin_caso} sin caso · {len(filas)} "
              f"filas, {nuevas} nuevas · "
              + (f"{nuevas} se escribirían (--seco)" if args.seco
                 else f"{escritas} escritas"))
    print(f"\n  total {total} filas" + (" (--seco: ninguna escrita)"
                                       if args.seco else ""))
    if considerados == 0 and not rotos:
        print(f"  NADA QUE CONSIDERAR para el lote {args.lote!r}: eso no es "
              f"'todo recogido'.")
        return 2
    if rotos:
        print("  ROTOS: " + " · ".join(f"{m}: {t}" for m, t in rotos))
        return 2
    if pendientes:
        print("  PENDIENTES: " + ", ".join(pendientes))
        return 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-id", default=RUN_ID)
    ap.add_argument("--matcher-version", required=True,
                    help="generación de menciones de las apariciones")
    ap.add_argument("--mostrar", type=int, default=0,
                    help="imprime N prompts completos (sistema y usuario)")
    ap.add_argument("--salida", default=None,
                    help="guarda el plan en JSON")
    ap.add_argument("--despachar", action="store_true")
    ap.add_argument("--recoger", action="store_true")
    ap.add_argument("--estado", action="store_true",
                    help="con --lote: estado de cada lote, sin bajar ni "
                         "escribir nada")
    ap.add_argument("--seco", action="store_true",
                    help="con --recoger: baja y parsea, no escribe")
    ap.add_argument("--lote", default=None,
                    help="nombre del despacho; obligatorio con --despachar "
                         "y --recoger")
    ap.add_argument("--tope-usd", type=float, default=None)
    ap.add_argument("--categorias", nargs="+", default=None,
                    help="acota a estas categorías (por defecto, las "
                         "juzgadas: recomendacion_juez.CATEGORIAS)")
    args = ap.parse_args(argv)
    if (args.despachar or args.recoger or args.estado) and not args.lote:
        ap.error("--despachar, --recoger y --estado exigen --lote")
    if args.estado:
        return estado(args)
    if args.despachar and args.recoger:
        ap.error("uno a la vez")

    from google.cloud import bigquery
    from segunlaia.config import DATA_DIR
    from segunlaia.scoring import categorias as CAT
    client = bigquery.Client(project=PROJECT)
    brands, cats = CAT.cargar_universo(DATA_DIR)
    universo = {c: set(v) for c, v in
                CAT.marcas_por_categoria(brands, cats).items()}
    if args.categorias:
        desconocidas = sorted(set(args.categorias) - set(universo))
        if desconocidas:
            ap.error(f"categorías desconocidas: {desconocidas}")
    casos = traer(client, args.run_id, args.matcher_version,
                  tuple(sorted(args.categorias)) if args.categorias else None)
    print(f"categorías: {', '.join(sorted(args.categorias or RJ.CATEGORIAS))}")
    pagado = ya_pagado(client, args.run_id)
    print(f"run_id={args.run_id} · matcher_version={args.matcher_version} · "
          f"reactivos={'/'.join(RJ.REACTIVOS)} · prompt_sha={RJ.PROMPT_SHA}")
    print(f"ya escrito: {len(pagado)} pares (ancla, juez)")
    if args.recoger:
        return recoger(args, client, casos, pagado)
    p = plan(casos, pagado, cargar_tasas(), universo)
    imprimir_plan(p)
    if args.mostrar:
        mostrar(casos, args.mostrar)
    if args.salida:
        pathlib.Path(args.salida).write_text(
            json.dumps(p, indent=2, ensure_ascii=False))
        print(f"\n  plan en {args.salida}")
    if not args.despachar:
        print("\nSECO: no se llamó a ningún proveedor ni se escribió nada.")
        return 0
    return despachar(args, client, casos, pagado, p)


if __name__ == "__main__":
    sys.exit(main())
