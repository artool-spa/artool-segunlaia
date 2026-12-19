#!/usr/bin/env python
"""Piso de ruido de Visibilidad, global y por categoría, leyendo de
`segunlaia.menciones` (C10). Gasto cero.

    python -m scripts.piso_ruido_alpha
    python -m scripts.piso_ruido_alpha --csv piso.csv
"""
from __future__ import annotations

import argparse
import sys

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring.piso_ruido import (
    CONFIANZA_DEFAULT, Z, dispersion_es_real, piso_por_categoria,
    sigma_diferencia,
)
from segunlaia.scoring.formula import VIGENTE as FORMULA
from segunlaia.scoring.visibilidad import visibilidad_categoria
from scripts.visibilidad_alpha import (
    DATASET, PROJECT, RUN_ID, agregar_matcher_version, cargar_corpus)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--run-id", default=RUN_ID)
    agregar_matcher_version(ap)
    ap.add_argument("--confianza", required=True,
                    choices=sorted(Z), help="nivel de confianza del piso de ruido. OBLIGATORIO a propósito: determina el umbral de empate y por ahí la posición, los empates y el percentil, y desde ahora viaja adentro del `dimension_id`. Un default se hereda en silencio; un valor que hay que escribir queda en el log de la corrida.")
    ap.add_argument("--csv", default=None)
    args = ap.parse_args(argv)

    CORR.exigir_bateria_alpha(args.run_id)

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)
    # Cada marca en CADA categoría puntuable, sin «Grupos o
    # Holdings».
    por_cat = CAT.marcas_por_categoria(*CAT.cargar_universo(DATA_DIR))

    # **Por `cargar_corpus` y no por una consulta propia.** Esta tenía la
    # suya, armada con un `.replace()` sobre el SQL de `visibilidad_alpha`, y
    # construía las `Respuesta` SIN `grupos_lista`: medía el piso con la
    # fórmula nueva pero sin D50, o sea sobre puntajes que nadie escribe. El
    # umbral tiene que salir del MISMO cálculo que el puntaje que va a acotar.
    por_cat_resp = cargar_corpus(client, args.project, args.dataset,
                                 args.run_id, args.matcher_version, FORMULA)
    print(f"fórmula {FORMULA.version} · reactivos {FORMULA.reactivos} · "
          f"{sum(len(v) for v in por_cat_resp.values())} respuestas")

    # Las SEIS superficies entran: a nivel categoría todas corrieron
    # `run_index` 1, 2 y 3 (D24, verificado contra la tabla). La versión
    # anterior excluía a Copilot bajo la premisa —falsa— de que había corrido
    # con una sola repetición.
    series: dict[str, dict[str, list[float]]] = {}
    for cat, marcas in por_cat.items():
        serie = {b: [] for b in marcas}
        for corrida in (1, 2, 3):
            rs = [r for run, r in por_cat_resp[cat] if run == corrida]
            q = visibilidad_categoria(rs, marcas, formula=FORMULA)
            for b in marcas:
                serie[b].append(q[b].visibilidad)
        series[cat] = serie

    pisos, glob = piso_por_categoria(series, corridas=3)
    crudas = {c: p.sigma_cruda for c, p in pisos.items()}
    dfs = {c: p.df for c, p in pisos.items()}
    obs, esp, p = dispersion_es_real(crudas, dfs)

    z = Z[args.confianza]
    print(f"piso GLOBAL  σ = {glob:.2f} pts  →  umbral {args.confianza}% = {z*glob:.2f} pts\n")
    print(f"dispersión entre categorías: observada {obs:.2f} · esperada si el piso\n"
          f"fuera uniforme {esp:.2f} · p = {p:.3f}  →  "
          f"{'el piso por categoría es REAL' if p < 0.05 else 'compatible con puro ruido'}\n")
    print(f"{'categoría':26}{'n':>3}{'σ cruda':>9}{'σ encogida':>12}"
          f"{'peso':>7}{'umbral':>8}")
    for c, q in sorted(pisos.items(), key=lambda kv: -kv[1].sigma):
        print(f"{c[:25]:26}{q.marcas:3}{q.sigma_cruda:9.2f}{q.sigma:12.2f}"
              f"{q.peso:7.2f}{q.umbral(args.confianza):8.2f}")

    if args.csv:
        import csv
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["category_id", "marcas", "pares", "df", "sigma_cruda",
                        "sigma", "peso", f"umbral_{args.confianza}"])
            for c, q in sorted(pisos.items()):
                w.writerow([c, q.marcas, q.pares, q.df, round(q.sigma_cruda, 4),
                            round(q.sigma, 4), round(q.peso, 4),
                            round(q.umbral(args.confianza), 4)])
        print(f"\n→ {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
