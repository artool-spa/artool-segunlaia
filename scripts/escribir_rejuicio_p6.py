#!/usr/bin/env python
"""Lleva los votos del re-juicio P6 de la carpeta local a BigQuery.

    # seco (por omisión): qué tabla, cuántas filas, qué versión
    PYTHONPATH=. python -m scripts.escribir_rejuicio_p6 --matcher-version <v>
    # escribe (lo corre el operador)
    PYTHONPATH=. python -m scripts.escribir_rejuicio_p6 --matcher-version <v> --escribir

Una fila por (ancla, juez) de cada resultado legible de `resultados.jsonl`:
1.3 a `polaridad_menciones` (`pol-…-v3+p-<sha>`), 1.2 y 1.4 a
`recomendacion_veredictos` (`rec-…-v3+p-<sha>`). MERGE insert-si-falta por
`veredicto_id`: repetir no duplica y las filas de otros jueces no se tocan.
Si `meta.json` trae `anclas_exigidas` (`rejuicio_p6
--solo-anclas-sin-veredicto`), solo esas anclas.
El consenso no se escribe: lo derivan las vistas
(`scripts/ddl/generar_vista_respuesta_completa.py --jueces p6`).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import pathlib
import sys

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as PBQ
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ
from segunlaia.scoring import rejuicio_p6 as R
from scripts.rejuicio_p6 import DATASET, PROJECT, RUN_ID, cargar_casos


def resumen_filas(nombre: str, filas: list[dict], ya: set | None) -> None:
    jv = collections.Counter(f["juez_version"] for f in filas)
    anclas = {f["ancla_id"] for f in filas}
    print(f"\n{PROJECT}.{DATASET}.{nombre}: {len(filas)} filas, "
          f"{len(anclas)} anclas")
    for k, n in sorted(jv.items()):
        print(f"  {k}: {n}")
    if ya is not None:
        nuevas = sum(1 for f in filas
                     if (f["ancla_id"], f["juez_version"]) not in ya)
        print(f"  nuevas (no escritas aún): {nuevas}")


def ya_escritas(client, tabla_sql: str, run_id: str) -> set:
    from google.cloud import bigquery
    job = client.query(tabla_sql, job_config=bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("run", "STRING",
                                                        run_id)]))
    return {(f["ancla_id"], f["juez_version"]) for f in job.result()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--matcher-version", required=True)
    ap.add_argument("--run-id", default=RUN_ID)
    ap.add_argument("--carpeta", type=pathlib.Path, default=R.CARPETA)
    ap.add_argument("--lote", default=None,
                    help="nombre lógico de la escritura (por omisión "
                         "p6-<fecha>)")
    ap.add_argument("--escribir", action="store_true")
    ap.add_argument("--sin-bq", action="store_true",
                    help="seco sin consultar qué ya está escrito")
    args = ap.parse_args(argv)
    casos = cargar_casos(args)
    res = R.leer_jsonl(args.carpeta / "resultados.jsonl")
    est = R.estado(args.carpeta)
    lote = args.lote or f"p6-{dt.date.today():%Y%m%d}"
    meta = json.loads((args.carpeta / "meta.json").read_text(encoding="utf-8"))
    anclas = None
    if "anclas_exigidas" in meta:
        anclas = {P.ancla_id(args.run_id, r, b, p)
                  for r, b, p in meta["anclas_exigidas"]}
        print(f"solo las {len(anclas)} anclas de meta.json (las que no "
              f"tenían veredicto); las demás de esas respuestas conservan "
              f"el suyo")
    pol, rec = R.filas_bq(casos, res, lote, anclas=anclas)
    print(f"run_id={args.run_id} · matcher_version={args.matcher_version} · "
          f"prompt_sha={P.PROMPT_SHA_P6} · lote={lote}")
    print(f"jueces: {', '.join(P.lente_p6())} · {', '.join(RJ.lente_p6())}")
    print(f"resultados legibles: {len(est.hechos)} de "
          f"{len(casos) * len(R.JUECES)} (respuesta × juez) · en vuelo: "
          f"{len(est.en_vuelo)} lotes")
    client = None
    if not args.sin_bq or args.escribir:
        from google.cloud import bigquery
        client = bigquery.Client(project=PROJECT)
    ya_pol = ya_rec = None
    if client is not None:
        ya_pol = ya_escritas(client, PBQ.anclas_escritas_sql(PROJECT, DATASET),
                             args.run_id)
        ya_rec = ya_escritas(client, RB.anclas_escritas_sql(PROJECT, DATASET),
                             args.run_id)
    resumen_filas(PBQ.TABLA, pol, ya_pol)
    resumen_filas(RB.TABLA, rec, ya_rec)
    if not args.escribir:
        print("\nSECO: no se escribió nada. Para escribir: --escribir.")
        return 0
    n_pol = sum(PBQ.escribir(client, PROJECT, DATASET, pol[i:i + 2000])
                for i in range(0, len(pol), 2000))
    n_rec = sum(RB.escribir(client, PROJECT, DATASET, rec[i:i + 2000])
                for i in range(0, len(rec), 2000))
    print(f"\nescritas: {PBQ.TABLA} {n_pol} · {RB.TABLA} {n_rec}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
