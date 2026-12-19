#!/usr/bin/env python
"""Re-juicio de 1.2, 1.3 y 1.4 con los jueces P6, en modo por lotes.

    # cuenta respuestas, llamadas y costo estimado; no llama a nadie
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> --seco
    # arma los casos (lee BigQuery) y los guarda en la carpeta
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> --preparar
    # solo las respuestas con anclas que FaltanJuicios exige (carpeta propia)
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> \\
        --solo-anclas-sin-veredicto --carpeta <otra> --seco
    # lote de prueba, después el resto (mismo comando sin --muestra)
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> --enviar --muestra 50
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> --recoger
    PYTHONPATH=. python -m scripts.rejuicio_p6 --matcher-version <v> --resumen

Estado, reanudación y tope: `segunlaia/scoring/rejuicio_p6.py`. Todo lo
recogido queda en `resultados.jsonl` de la carpeta; a BigQuery lo lleva
`scripts/escribir_rejuicio_p6.py`. **Este script no escribe en BigQuery ni
en Firestore**: solo lee `raw_responses` y las apariciones.

`--recoger` sale con 0 si no queda nada en vuelo, 1 si hay lotes sin
terminar y 2 si hubo errores al consultar.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import subprocess
import sys
import tempfile

from scripts import _destino
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import rejuicio_p6 as R

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"

SQL_RESPUESTAS = """
SELECT r.response_id, r.platform, r.category_id, r.reactivo_id, r.answer_text,
  ARRAY_AGG(STRUCT(m.mencion_id AS mencion_id, m.brand_id AS brand_id,
                   m.mencion AS mencion, m.pos_char AS pos_char,
                   m.veces AS veces, m.origen AS origen)
            ORDER BY m.pos_char, m.brand_id) AS menciones
FROM `{p}.{d}.raw_responses` r
JOIN {apariciones} m ON m.response_id = r.response_id
WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos){filtro}
GROUP BY 1, 2, 3, 4, 5
"""

SQL_FUENTES = """
SELECT response_id, sources,
  IF(platform = 'google_ai_mode', raw_item, NULL) AS raw_item
FROM `{p}.{d}.raw_responses`
WHERE run_id = @run_id AND response_id IN UNNEST(@ids)
"""


def sql_respuestas(con_categorias: bool) -> str:
    from segunlaia.scoring.atribucion import apariciones_sql
    return SQL_RESPUESTAS.format(
        p=PROJECT, d=DATASET, apariciones=apariciones_sql(PROJECT, DATASET),
        filtro=("\n  AND r.category_id IN UNNEST(@categorias)"
                if con_categorias else ""))


def cargar_universo(commit: str | None):
    """Las marcas del universo: `data/brands.alpha.yaml` del árbol, o la de
    `commit` (para armar contra una generación de menciones anterior)."""
    from segunlaia.config import DATA_DIR, load_alpha_brands
    if commit is None:
        return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")
    raiz = pathlib.Path(__file__).resolve().parents[1]
    yaml = subprocess.run(["git", "show", f"{commit}:data/brands.alpha.yaml"],
                          cwd=raiz, check=True, capture_output=True).stdout
    with tempfile.TemporaryDirectory() as d:
        ruta = pathlib.Path(d) / "brands.alpha.yaml"
        ruta.write_bytes(yaml)
        return load_alpha_brands(ruta)


def leer_bq(args) -> tuple[list[dict], dict, dict]:
    """`(filas, fuentes, crudos)` de las respuestas de los reactivos P6 con
    sus apariciones. Solo lectura en BigQuery."""
    from google.cloud import bigquery
    from segunlaia.scoring import menciones as MEN
    client = bigquery.Client(project=PROJECT)
    params = [bigquery.ScalarQueryParameter("run_id", "STRING", args.run_id),
              bigquery.ScalarQueryParameter("matcher_version", "STRING",
                                            args.matcher_version),
              bigquery.ArrayQueryParameter("reactivos", "STRING",
                                           list(R.REACTIVOS))]
    if args.categorias:
        params.append(bigquery.ArrayQueryParameter(
            "categorias", "STRING", sorted(args.categorias)))
    filas = list(client.query(
        sql_respuestas(bool(args.categorias)),
        job_config=bigquery.QueryJobConfig(query_parameters=params)).result())
    # Copilot (ruido) y Google AI Mode (tarjetas de lugar, `alias-v10`).
    copilot = [f["response_id"] for f in filas
               if f["platform"] in (MEN.PLATAFORMA_RUIDO, "google_ai_mode")]
    fuentes, crudos = {}, {}
    if copilot:
        for f in client.query(
                SQL_FUENTES.format(p=PROJECT, d=DATASET),
                job_config=bigquery.QueryJobConfig(query_parameters=[
                    bigquery.ScalarQueryParameter("run_id", "STRING",
                                                  args.run_id),
                    bigquery.ArrayQueryParameter("ids", "STRING", copilot)])
        ).result():
            fuentes[f["response_id"]] = [dict(s) for s in f["sources"] or []]
            if f["raw_item"] is not None:
                crudos[f["response_id"]] = f["raw_item"]
    filas = [{**dict(f), "menciones": [dict(m) for m in f["menciones"]]}
             for f in filas]
    return filas, fuentes, crudos


#: Las dimensiones que leen veredictos P6; sus anclas sin veredicto son las
#: que exige `FaltanJuicios` al poblarlas.
DIMENSIONES_P6 = ("confiabilidad", "recomendacion_espontanea")


def rubros_de_la_guardia(categorias) -> set | None:
    """Los rubros con que se acota la guardia: `categorias`, o `None` (sin
    acotar). Las categorías que la corrida no pregunta y puntúa en uno de
    ellos las agrega la guardia misma (`dimension_alpha.rubros_del_universo`)."""
    if not categorias:
        return None
    return set(categorias)


def anclas_sin_veredicto(args) -> set:
    """`{(response_id, brand_id, pos_char)}` que `FaltanJuicios` exigiría
    al poblar las dimensiones P6 con `--matcher-version`: la misma guardia
    (`dimension_alpha.anclas_faltantes`), no una copia. Solo lectura en
    BigQuery; necesita las menciones de esa versión ya escritas."""
    from google.cloud import bigquery
    from scripts import dimension_alpha as DA
    client = bigquery.Client(project=PROJECT)
    out = set()
    # Con `--categorias` la guardia se acota a esos rubros: sin `rubros=` exige
    # datos de TODAS las categorías de la fórmula y, en una corrida capturada
    # por etapas, levanta «declara categorías sin datos».
    rubros = rubros_de_la_guardia(args.categorias)
    for clave in DIMENSIONES_P6:
        faltan, reactivos = DA.anclas_faltantes(
            client, PROJECT, DATASET, args.run_id, args.matcher_version,
            clave=clave, rubros=rubros)
        if not set(reactivos) <= set(R.REACTIVOS):
            raise SystemExit(f"{clave} lee {reactivos}, fuera de los "
                             f"reactivos P6 {R.REACTIVOS}")
        out |= {(r, b, int(p)) for r, b, p in faltan}
    return out


def armar_desde_bq(args) -> tuple[R.Armado, set | None]:
    """`(armado, anclas exigidas)`. Con `--solo-anclas-sin-veredicto`, solo
    las respuestas que tienen alguna; si no, todas y `None`. Solo lectura en
    BigQuery."""
    from segunlaia.scoring import menciones as MEN
    brands = cargar_universo(args.universo_commit)
    matcher = MEN.MatcherAlias(brands, matcher_version=args.matcher_version)
    filas, fuentes, crudos = leer_bq(args)
    from segunlaia.scoring.atribucion import ORIGEN_MATCHER
    if not any(m["origen"] == ORIGEN_MATCHER
               for f in filas for m in f["menciones"]):
        # Sin menciones de la versión, la guardia tampoco ve anclas: el cero
        # de «sin veredicto» sería falso. Las asignadas por una persona no
        # dependen de la versión y no cuentan.
        raise SystemExit(
            f"no hay menciones de {args.matcher_version} en {args.run_id} "
            f"para los reactivos {R.REACTIVOS}: poblarlas antes "
            f"(scripts.poblar_menciones)")
    exigidas = None
    if args.solo_anclas_sin_veredicto:
        # Por si la guardia trae anclas de fuera del alcance: solo
        # cuentan las anclas de las respuestas del alcance.
        en_alcance = {f["response_id"] for f in filas}
        exigidas = {x for x in anclas_sin_veredicto(args)
                    if x[0] in en_alcance}
        filas = R.acotar_a_anclas(filas, exigidas)
    nombres = {b.brand_id: b.name for b in brands}
    a = R.armar(filas, fuentes, matcher, nombres, args.run_id,
                args.matcher_version, crudos)
    if exigidas is not None:
        faltan = R.anclas_no_cubiertas(a.casos, exigidas)
        if faltan:
            raise SystemExit(
                f"{len(faltan)} anclas sin veredicto no están en las "
                f"respuestas armadas (predicados distintos, o la respuesta "
                f"no cuadra): {sorted(faltan)[:3]}")
    return a, exigidas


def imprimir_anclas(exigidas: set) -> None:
    por_r = collections.defaultdict(list)
    for rid, b, pos in sorted(exigidas):
        por_r[rid].append(f"{b}@{pos}")
    print(f"anclas sin veredicto: {len(exigidas)} en {len(por_r)} respuestas")
    for rid, xs in sorted(por_r.items()):
        print(f"  {rid}  {', '.join(xs)}")


def meta_de(args, a: R.Armado, exigidas: set | None = None) -> dict:
    extra = ({} if exigidas is None else
             {"anclas_exigidas": [list(x) for x in sorted(exigidas)]})
    return {**extra, "run_id": args.run_id,
            "matcher_version": args.matcher_version,
            "prompt_sha": P.PROMPT_SHA_P6,
            "universo_commit": args.universo_commit,
            "categorias": sorted(args.categorias or []) or "todas",
            "reactivos": list(R.REACTIVOS), "respuestas": len(a.casos),
            "no_cuadran": len(a.no_cuadran), "armado_en": R.ahora()}


def cargar_casos(args) -> list[P.RespuestaCaso]:
    """Los casos guardados por `--preparar`, verificando que correspondan a
    esta `matcher_version` y a este código (`PROMPT_SHA_P6`)."""
    c = args.carpeta
    if not (c / "meta.json").exists():
        raise SystemExit(f"falta {c / 'meta.json'}: correr --preparar")
    meta = json.loads((c / "meta.json").read_text(encoding="utf-8"))
    if meta["matcher_version"] != args.matcher_version:
        raise SystemExit(f"los casos de {c} son de {meta['matcher_version']}"
                         f", no de {args.matcher_version}")
    if meta["prompt_sha"] != P.PROMPT_SHA_P6:
        raise SystemExit(f"los casos se armaron con el prompt "
                         f"{meta['prompt_sha']} y el código es "
                         f"{P.PROMPT_SHA_P6}")
    return [R.caso_de_dict(d) for d in R.leer_jsonl(c / "casos.jsonl")]


def imprimir_plan(casos, est: R.Estado, tope: float, tamano: int) -> None:
    por_r = collections.Counter(c.reactivo_id for c in casos)
    print(f"respuestas: {len(casos)} ({', '.join(f'{r}: {n}' for r, n in sorted(por_r.items()))})")
    print(f"marcas: {sum(len(c.menciones) for c in casos)} · apariciones "
          f"señaladas: {sum(len(P.apariciones_de(m)) for c in casos for m in c.menciones)}")
    lotes = R.armar_lotes(casos, est, tamano)
    est_total = sum(l.estimado_usd for l in lotes)
    por_juez = collections.defaultdict(lambda: [0, 0.0])
    for l in lotes:
        por_juez[l.juez.nombre][0] += len(l.casos)
        por_juez[l.juez.nombre][1] += l.estimado_usd
    print(f"llamadas pendientes: {sum(v[0] for v in por_juez.values())} en "
          f"{len(lotes)} lotes de hasta {tamano}")
    for j, (n, u) in sorted(por_juez.items()):
        print(f"  {j:6} {n:5} llamadas · estimado US$ {u:7.2f}")
    print(f"costo estimado (cota, precio de lote): US$ {est_total:.2f}")
    print(f"gastado real: US$ {est.gastado:.4f} · comprometido en vuelo: "
          f"US$ {est.comprometido:.2f} · tope: US$ {tope:.2f}")
    if est.gastado + est.comprometido + est_total > tope:
        print("  AVISO: lo pendiente no cabe entero bajo el tope; --enviar "
              "se detendrá en el primer lote que lo supere.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--matcher-version", required=True,
                    help="generación de menciones que se juzga (completa, "
                         "con la huella del universo)")
    ap.add_argument("--run-id", default=RUN_ID)
    ap.add_argument("--carpeta", type=pathlib.Path, default=R.CARPETA)
    ap.add_argument("--universo-commit", default=None,
                    help="commit de data/brands.alpha.yaml que escribió esas "
                         "menciones (por omisión, el del árbol)")
    ap.add_argument("--categorias", nargs="+", default=None,
                    help="acota a estas categorías (por omisión, todas)")
    ap.add_argument("--solo-anclas-sin-veredicto", action="store_true",
                    help="solo las respuestas con anclas que FaltanJuicios "
                         "exige con esta --matcher-version; va con una "
                         "--carpeta propia, y escribir_rejuicio_p6 lleva "
                         "a BigQuery solo esas anclas")
    ap.add_argument("--serial", action="store_true",
                    help="con --enviar: un lote por vez, y solo con nada en "
                         "vuelo (el tope se decide con el gasto real)")
    acc = ap.add_mutually_exclusive_group()
    acc.add_argument("--seco", action="store_true",
                     help="(por omisión) arma en memoria y cuenta; no "
                          "guarda ni llama")
    acc.add_argument("--preparar", action="store_true")
    acc.add_argument("--enviar", action="store_true")
    acc.add_argument("--recoger", action="store_true")
    acc.add_argument("--resumen", action="store_true")
    ap.add_argument("--muestra", type=int, default=None,
                    help="con --enviar: solo las N respuestas del lote de "
                         "prueba (orden fijo)")
    ap.add_argument("--tope-usd", type=float, default=R.TOPE_USD)
    ap.add_argument("--tamano-lote", type=int, default=500)
    ap.add_argument("--marcar-fallido", default=None, metavar="LOTE",
                    help="registra fallo_envio para un lote con intento y "
                         "sin envío, DESPUÉS de comprobar en el proveedor "
                         "que no se creó")
    ap.add_argument("--rehacer", action="store_true",
                    help="con --preparar: reemplaza casos ya armados (solo "
                         "si no hay lotes)")
    args = ap.parse_args(argv)
    c = args.carpeta
    if args.solo_anclas_sin_veredicto and c.resolve() == R.CARPETA.resolve():
        raise SystemExit(
            f"--solo-anclas-sin-veredicto va con una carpeta propia: "
            f"{R.CARPETA} es la del re-juicio completo")

    if args.marcar_fallido:
        if args.marcar_fallido not in R.estado(c).huerfanos:
            print(f"{args.marcar_fallido} no es un lote huérfano")
            return 2
        R.agregar_jsonl(c / "lotes.jsonl", [{
            "evento": "fallo_envio", "lote": args.marcar_fallido,
            "error": "marcado a mano: no se creó en el proveedor",
            "en": R.ahora()}])
        print(f"{args.marcar_fallido}: fallo_envio registrado")
        return 0

    if args.preparar or not (args.enviar or args.recoger or args.resumen):
        a, exigidas = armar_desde_bq(args)
        print(f"run_id={args.run_id} · matcher_version={args.matcher_version}"
              f" · prompt_sha={P.PROMPT_SHA_P6} · universo "
              f"{args.universo_commit or 'del árbol'}")
        if exigidas is not None:
            imprimir_anclas(exigidas)
        print(f"no cuadran con menciones: {len(a.no_cuadran)}"
              + (f" — p. ej. {json.dumps(a.no_cuadran[:5], ensure_ascii=False)[:1500]}"
                 if a.no_cuadran else ""))
        print(f"respuestas con marcas que el matcher ve y no tienen fila: "
              f"{len(a.sin_fila)}")
        mismo = ((c / "meta.json").exists() and json.loads(
            (c / "meta.json").read_text())["matcher_version"]
            == args.matcher_version)
        est = R.estado(c) if mismo else R.Estado(set(), {}, {}, {}, 0.0, 0.0)
        imprimir_plan(a.casos, est, args.tope_usd, args.tamano_lote)
        m = R.muestra(a.casos, 50)
        print(f"lote de prueba (--muestra 50): estimado US$ "
              f"{sum(R.costo_estimado(j, x) for j in R.JUECES for x in m):.2f}")
        if not args.preparar:
            print("\nSECO: no se guardó nada ni se llamó a ningún proveedor.")
            return 0
        if exigidas is not None and not exigidas:
            print("nada que juzgar: no hay anclas sin veredicto.")
            return 0
        if a.no_cuadran:
            print("NO se guarda: hay respuestas que no cuadran con menciones.")
            return 2
        if (c / "casos.jsonl").exists():
            if not args.rehacer:
                print(f"ya hay casos en {c}; --rehacer para reemplazarlos")
                return 2
            if (c / "lotes.jsonl").exists():
                print("hay lotes registrados: no se reemplazan los casos")
                return 2
            (c / "casos.jsonl").unlink()
        R.agregar_jsonl(c / "casos.jsonl", [R.caso_a_dict(x) for x in a.casos])
        (c / "meta.json").write_text(json.dumps(
            meta_de(args, a, exigidas), indent=1, ensure_ascii=False))
        print(f"guardado: {c / 'casos.jsonl'} ({len(a.casos)} respuestas)")
        return 0

    casos = cargar_casos(args)
    por_id = {x.response_id: x for x in casos}
    if args.resumen:
        return resumen(c, casos)

    from segunlaia.scoring import polaridad_batch as PB
    from scripts.polaridad_piloto import secreto
    claves = {}

    def clave(j):
        if j.nombre not in claves:
            claves[j.nombre] = secreto(j.secreto)
        return claves[j.nombre]

    if args.enviar:
        sub = R.muestra(casos, args.muestra) if args.muestra else casos
        est = R.estado(c)
        lotes = R.armar_lotes(sub, est, args.tamano_lote)
        imprimir_plan(sub, est, args.tope_usd, args.tamano_lote)
        r = R.enviar(c, lotes, args.tope_usd,
                     lambda j, lineas, et: PB.despachar(j, clave(j), lineas, et),
                     etiqueta=f"p6-{'muestra' if args.muestra else 'completo'}",
                     serial=args.serial)
        print(f"enviados: {len(r.enviados)} lotes")
        if r.esperando:
            print("SERIAL: hay un lote en vuelo; --recoger y volver a "
                  "--enviar")
            return 1
        if r.retenido is not None:
            print(f"CORTE: el lote de {r.retenido.juez.nombre} "
                  f"({len(r.retenido.casos)} respuestas, estimado US$ "
                  f"{r.retenido.estimado_usd:.2f}) superaría el tope de US$ "
                  f"{args.tope_usd:.2f}; no se envió ni él ni los siguientes")
            return 2
        if r.error:
            print(f"ERROR al enviar: {r.error}")
            return 2
        return 0

    r = R.recoger(c, por_id,
                  lambda j, bid: PB.ESTADO[j.proveedor](clave(j), bid),
                  lambda j, info: PB.RECOLECCION[j.proveedor](clave(j), info))
    for lid, juez, st, n in r["recogidos"]:
        print(f"  recogido {lid} {juez}: {st}, {n} respuestas")
    for lid, juez, st in r["pendientes"]:
        print(f"  en vuelo {lid} {juez}: {st}")
    for lid, err in r["rotos"]:
        print(f"  ERROR {lid}: {err}")
    est = R.estado(c)
    print(f"gastado real acumulado: US$ {est.gastado:.4f}")
    return 2 if r["rotos"] else (1 if r["pendientes"] else 0)


def resumen(carpeta: pathlib.Path, casos) -> int:
    est = R.estado(carpeta)
    res = R.leer_jsonl(carpeta / "resultados.jsonl")
    print(f"gastado real: US$ {est.gastado:.4f} · en vuelo: "
          f"{len(est.en_vuelo)} lotes (US$ {est.comprometido:.2f} estimado)")
    por_juez = collections.Counter(j for j, _ in est.hechos)
    print("legibles por juez: " + ", ".join(f"{j} {n}" for j, n in
                                            sorted(por_juez.items())))
    errs = collections.Counter(r["error"].split(":")[0] for r in res
                               if r["error"])
    print(f"errores (se vuelven a pedir): {dict(errs)}")
    if est.huerfanos:
        print(f"AVISO lotes sin registro de envío: {sorted(est.huerfanos)}")
    ds = R.decisiones(casos, res)
    for r in R.REACTIVOS:
        sub = [d for d in ds if d.reactivo_id == r]
        tres = [d for d in sub if len(d.votos) == 3]
        print(f"{r}: {len(sub)} anclas con votos, {len(tres)} con 3 · "
              + ", ".join(f"{k} {v}" for k, v in sorted(collections.Counter(
                  d.etiqueta for d in tres).items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
