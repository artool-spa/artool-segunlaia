#!/usr/bin/env python
"""Sensibilidad de Visibilidad a los pesos por superficie (D34). Gasto cero.

Lo que importa no es cuánto se mueve el puntaje sino **cuánto se mueve la
decisión que alguien toma leyéndolo**. Un movimiento por debajo del piso de
ruido de su categoría no es un movimiento.

Y **cambiar de puesto y cambiar de puntaje no son la misma medida**: una marca
puede moverse 5 puntos sin cambiar de lugar, y otra moverse 0,5 y saltar tres
puestos porque estaba en un pelotón apretado. Se reportan las dos por
separado, nunca una como proxy de la otra.

    python -m scripts.sensibilidad_pesos --csv sens.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import itertools
import math
import statistics
import sys

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.menciones import config_de_version
from segunlaia.scoring.formula import VIGENTE as FORMULA_VIGENTE
from segunlaia.scoring.supresiones import (
    menciones_que_cuentan_sql, menciones_sin_regla_de_atribucion_sql)
from segunlaia.scoring.piso_ruido import CONFIANZA_DEFAULT, Z, piso_por_categoria
from segunlaia.scoring.visibilidad import (
    Respuesta, posiciones_con_empate, visibilidad_categoria,
)
from scripts.visibilidad_alpha import (
    DATASET, PROJECT, REACTIVOS, RUN_ID, agregar_matcher_version)

#: Los escenarios viven en `segunlaia/scoring/pesos.py`, que es la única
#: configuración de ponderación del scorer. Acá solo se usan, y solo los de
#: `PESOS.SENSIBILIDAD`: los mismos entre los que el índice mide
#: `sensibilidad_pesos`.
ESCENARIOS = {e: PESOS.ESCENARIOS[e] for e in PESOS.SENSIBILIDAD}
ETIQUETA = {e: PESOS.ETIQUETA[e] for e in ESCENARIOS}

#: Caso elegido ANTES de medir, porque un resultado nulo hay que poder
#: distinguirlo de un arnés roto: `Sencillito` saca el 100 % de su
#: visibilidad de Perplexity. Tiene que valer 0 en B (Perplexity fuera) y
#: caer a ~1/3 de C a D (16,7 → 5,8).
CANARIO = "sencillito"


def spearman(a, b):
    def rangos(v):
        orden = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(orden):
            j = i
            while j + 1 < len(orden) and v[orden[j + 1]] == v[orden[i]]:
                j += 1
            medio = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[orden[k]] = medio
            i = j + 1
        return r
    ra, rb = rangos(a), rangos(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return num / den if den else 1.0


SQL = """
SELECT r.response_id, r.platform, r.category_id, r.run_index, m.brand_id, m.pos_char
FROM `{p}.{d}.raw_responses` r
LEFT JOIN `{p}.{d}.menciones` m
  ON m.response_id = r.response_id AND m.matcher_version = @matcher_version
WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos)
"""


def consulta(project: str, dataset: str, matcher_version: str,
             formula=None) -> str:
    """El SQL de lectura, elegido por la fórmula (por defecto la vigente):
    con `regla_atribucion`, las apariciones que cuentan
    (`supresiones.menciones_que_cuentan_sql`); sin ella y con un matcher con
    supresión de solapes, `supresiones.menciones_sin_regla_de_atribucion_sql`;
    si no, `menciones` sin nombrar `dudosa_por`."""
    formula = FORMULA_VIGENTE if formula is None else formula
    solapes = config_de_version(matcher_version).suprimir_solapes
    sql = SQL.format(p=project, d=dataset)
    if formula.regla_atribucion is not None:
        if not solapes:
            raise ValueError(
                f"{formula.nombre} lee las apariciones, que necesitan "
                f"`menciones.dudosa_por`; {matcher_version!r} no las tiene")
        origen, marca = menciones_que_cuentan_sql(project, dataset), "a.cuenta"
    elif solapes:
        origen = menciones_sin_regla_de_atribucion_sql(project, dataset)
        marca = "rv.estado"
    else:
        return sql
    sql = sql.replace(
        f"`{project}.{dataset}.menciones` m\n  ON m.response_id"
        " = r.response_id AND m.matcher_version = @matcher_version",
        origen + " m\n  ON m.response_id = r.response_id")
    # Si alguien cambia SQL y el reemplazo no calza, que no lea la tabla
    # entera en silencio.
    assert marca in sql, "no se pudo sustituir la lectura de menciones"
    return sql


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
    # Holdings». Todo lo de abajo se indexa por el PAR
    # (categoría, marca): una marca en dos categorías tiene dos puntajes.
    brands, categorias = CAT.cargar_universo(DATA_DIR)
    por_cat = CAT.marcas_por_categoria(brands, categorias)
    nombre = {b.brand_id: b.name for b in brands}

    sql = consulta(args.project, args.dataset, args.matcher_version)
    job = client.query(sql,
                       job_config=bigquery.QueryJobConfig(query_parameters=[
                           bigquery.ScalarQueryParameter("run_id", "STRING", args.run_id),
                           bigquery.ScalarQueryParameter("matcher_version", "STRING",
                                                         args.matcher_version),
                           bigquery.ArrayQueryParameter("reactivos", "STRING",
                                                        list(REACTIVOS))]))
    crudo = {}
    for f in job.result():
        d = crudo.setdefault(f.response_id, {"p": f.platform, "c": f.category_id,
                                             "run": f.run_index, "m": {}})
        if f.brand_id is not None:
            d["m"][f.brand_id] = f.pos_char
    por_categoria = collections.defaultdict(list)
    for rid, d in crudo.items():
        por_categoria[d["c"]].append((d["run"], Respuesta(rid, d["p"], d["m"])))
    print(f"matcher_version={args.matcher_version} · {len(crudo)} respuestas · "
          f"{len(por_categoria)} categorías")

    # ---- piso de ruido por categoría, sobre ESTE matcher y ESTOS pesos -----
    # El piso se mide con peso igual: es la variación del instrumento, no del
    # ponderador. Usarlo como umbral en todos los escenarios es deliberado.
    series = {}
    for cat, marcas in por_cat.items():
        serie = {b: [] for b in marcas}
        for corrida in (1, 2, 3):
            rs = [r for run, r in por_categoria[cat] if run == corrida]
            q = visibilidad_categoria(rs, marcas)
            for b in marcas:
                serie[b].append(q[b].visibilidad)
        series[cat] = serie
    pisos, glob = piso_por_categoria(series, corridas=3)
    umbral = {c: p.umbral(args.confianza) for c, p in pisos.items()}
    print(f"piso global σ={glob:.2f} · umbral {args.confianza}% = "
          f"{glob * 1.645:.2f} · por categoría {min(umbral.values()):.2f}–"
          f"{max(umbral.values()):.2f}\n")

    # ---- Visibilidad y posición por escenario -----------------------------
    vis = {e: {} for e in ESCENARIOS}
    pos = {e: {} for e in ESCENARIOS}
    for cat, marcas in por_cat.items():
        rs = [r for _, r in por_categoria[cat]]
        for e, w in ESCENARIOS.items():
            q = visibilidad_categoria(rs, marcas,
                                      pesos=PESOS.normalizados(e))
            vis[e].update({(cat, b): x.visibilidad for b, x in q.items()})
            pos[e].update({(cat, b): p for b, p in posiciones_con_empate(
                list(q.values()), umbral[cat]).items()})

    # ---- canario ----------------------------------------------------------
    canario = next(k for k in sorted(vis["A"]) if k[1] == CANARIO)
    print("CANARIO (elegido antes de medir) —", nombre[CANARIO],
          f"({canario[0]}) saca el 100 % de su visibilidad de Perplexity:")
    for e in "ABCD":
        print(f"   {e} {ETIQUETA[e]:24} Vis = {vis[e][canario]:5.2f}")
    ok = (vis["B"][canario] == 0 and vis["D"][canario] < vis["C"][canario] / 2)
    print(f"   -> {'esperado: B=0 y D<C/2 · CUMPLE' if ok else '¡NO CUMPLE! revisar el arnés'}\n")

    # ---- 1 · por categoría ------------------------------------------------
    print(f"1 · POR CATEGORÍA ({len(por_cat)})")
    print(f"{'par':8}{'cambia el líder':>18}{'cambia algún orden':>22}"
          f"{'  (solo por encima del umbral de la categoría)'}")
    pares = list(itertools.combinations("ABCD", 2))
    for a, b in pares:
        lider = orden = 0
        for cat, marcas in por_cat.items():
            la = [m for m in marcas if pos[a][(cat, m)] == 1]
            lb = [m for m in marcas if pos[b][(cat, m)] == 1]
            if set(la) != set(lb):
                lider += 1
            # ¿algún par de marcas invierte su orden con una diferencia que
            # supera el umbral en ALGUNO de los dos escenarios?
            cambio = False
            for x, y in itertools.combinations(marcas, 2):
                da = vis[a][(cat, x)] - vis[a][(cat, y)]
                db = vis[b][(cat, x)] - vis[b][(cat, y)]
                if da * db < 0 and max(abs(da), abs(db)) > umbral[cat]:
                    cambio = True
                    break
            orden += cambio
        print(f"{a}→{b:6}{lider:>18}{orden:>22}")

    # ---- 2 · global -------------------------------------------------------
    print("\n2 · GLOBAL")
    todas = sorted(CAT.pares_esperados(por_cat))   # pares (categoría, marca)
    print(f"{'par':8}{'ρ de Spearman':>16}{'Δ máx de puntaje':>20}{'Δ máx de puesto':>18}")
    for a, b in pares:
        rho = spearman([vis[a][m] for m in todas], [vis[b][m] for m in todas])
        dmax = max(abs(vis[a][m] - vis[b][m]) for m in todas)
        pmax = max(abs(pos[a][m] - pos[b][m]) for m in todas)
        print(f"{a}→{b:6}{rho:16.4f}{dmax:20.1f}{pmax:18}")

    # ---- 3 · C contra D ---------------------------------------------------
    print("\n3 · C CONTRA D — marcas que se mueven más que el umbral de su categoría")
    movidas = []
    for cat, marcas in por_cat.items():
        for m in marcas:
            k = (cat, m)
            d = vis["D"][k] - vis["C"][k]
            if abs(d) > umbral[cat]:
                movidas.append((abs(d), d, k, pos["C"][k], pos["D"][k]))
    movidas.sort(reverse=True)
    print(f"   {len(movidas)} de {len(todas)} pares (categoría, marca) · "
          f"umbral de su propia categoría\n")
    print(f"   {'marca':28}{'categoría':22}{'Vis C':>8}{'Vis D':>8}{'Δ':>8}"
          f"{'umbral':>8}{'puesto':>10}")
    for _, d, (cat, m), pc, pd in movidas[:25]:
        k = (cat, m)
        print(f"   {nombre[m][:27]:28}{cat[:21]:22}{vis['C'][k]:8.1f}"
              f"{vis['D'][k]:8.1f}{d:+8.1f}{umbral[cat]:8.1f}"
              f"{f'{pc}→{pd}':>10}")

    # ---- 4 · sensibilidad al peso ----------------------------------------
    print("\n4 · MARCAS MÁS SENSIBLES AL PESO (rango entre los 4 escenarios)")
    rango = sorted(((max(vis[e][m] for e in ESCENARIOS)
                     - min(vis[e][m] for e in ESCENARIOS), m) for m in todas),
                   reverse=True)
    print(f"   {'marca':28}{'categoría':22}{'rango':>8}"
          f"{'   A':>7}{'B':>7}{'C':>7}{'D':>7}")
    for rg, (cat, m) in rango[:15]:
        print(f"   {nombre[m][:27]:28}{cat[:21]:22}{rg:8.1f}"
              + "".join(f"{vis[e][(cat, m)]:7.1f}" for e in "ABCD"))

    # ---- 5 · puntaje vs puesto -------------------------------------------
    print("\n5 · PUNTAJE Y PUESTO NO SON LA MISMA MEDIDA (C→D)")
    mucho_pts = [k for k in todas
                 if abs(vis["D"][k] - vis["C"][k]) > umbral[k[0]]
                 and pos["C"][k] == pos["D"][k]]
    poco_pts = [k for k in todas
                if abs(vis["D"][k] - vis["C"][k]) <= umbral[k[0]]
                and pos["C"][k] != pos["D"][k]]
    print(f"   se mueven MÁS que el umbral y NO cambian de puesto : {len(mucho_pts)}")
    print(f"   se mueven MENOS que el umbral y SÍ cambian de puesto: {len(poco_pts)}")
    for k in poco_pts[:6]:
        print(f"      {nombre[k[1]][:26]:28}Δ={vis['D'][k]-vis['C'][k]:+5.1f} "
              f"(umbral {umbral[k[0]]:.1f}) puesto {pos['C'][k]}→{pos['D'][k]}")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["brand_id", "nombre", "category_id", "umbral_categoria"]
                       + [f"vis_{e}" for e in "ABCD"]
                       + [f"pos_{e}" for e in "ABCD"])
            for cat, m in todas:
                k = (cat, m)
                w.writerow([m, nombre[m], cat, round(umbral[cat], 3)]
                           + [round(vis[e][k], 3) for e in "ABCD"]
                           + [pos[e][k] for e in "ABCD"])
        print(f"\n→ {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
