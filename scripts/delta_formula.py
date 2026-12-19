#!/usr/bin/env python
"""Delta entre la fórmula vigente de Visibilidad y la de D47–D51. Gasto cero.

**No escribe nada.** Corre las dos fórmulas sobre el MISMO corpus y el mismo
`matcher_version`, en memoria, y reporta qué se mueve. Comparar contra los
números de un informe no sirve: el corpus sigue creciendo, así que la única
comparación honesta es recalcular las dos con lo que hay hoy.

    python -m scripts.delta_formula --matcher-version alias-v2

Qué reporta, y por qué cada cosa:

* **Marcas que cambian de puntaje** y cuántas se mueven más que el umbral de
  su categoría. Moverse menos que el piso de ruido no es moverse.
* **Categorías que cambian de líder**, con nombre: es la pregunta que hace
  cualquiera que mire el panel.
* **Marcas que cruzan el umbral de empate** — entran o salen de un grupo.
* **Empatadas nuevas por la regla de lista**, aislando ese efecto del resto.
  El panel dibuja bandas de empate y pidió este número aparte.
* **Prominencias > 100**, que la fórmula nueva hace posibles (D49 + D27).
* **Distribución de la presencia por superficie**, que pasa de 7 valores
  posibles a 4.
"""
from __future__ import annotations

import argparse
import statistics
import sys

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.formula import vis_f1, vis_f2
from segunlaia.scoring.piso_ruido import CONFIANZA_DEFAULT, Z, piso_por_categoria
from segunlaia.scoring.ranking import ficha_categoria
from segunlaia.scoring.visibilidad import Respuesta, visibilidad_categoria
from scripts.visibilidad_alpha import (
    DATASET, PROJECT, RUN_ID, agregar_matcher_version, cargar_corpus)


def _umbrales(por_cat, marcas_de, formula, confianza):
    """Piso de ruido POR CATEGORÍA, medido con esta fórmula y peso igual.

    Con peso igual a propósito: el piso describe el instrumento, no el
    ponderador, así que es el mismo umbral en los cuatro escenarios.
    """
    series = {}
    for cat, marcas in marcas_de.items():
        serie = {b: [] for b in marcas}
        for corrida in (1, 2, 3):
            rs = [r for run, r in por_cat[cat] if run == corrida]
            q = visibilidad_categoria(rs, marcas, formula=formula)
            for b in marcas:
                serie[b].append(q[b].visibilidad)
        series[cat] = serie
    pisos, glob = piso_por_categoria(series, corridas=3)
    return {c: p.umbral(confianza) for c, p in pisos.items()}, glob, pisos


def _fichas(por_cat, marcas_de, formula, umbral):
    """`{(categoría, marca): (categoría, ficha)}`. La clave es el PAR: una
    marca en dos categorías tiene dos fichas, y con la marca sola
    de clave la segunda pisaba a la primera."""
    salida = {}
    for cat, marcas in marcas_de.items():
        rs = [r for _, r in por_cat[cat]]
        for b, f in ficha_categoria(rs, marcas, umbral[cat],
                                    formula=formula).items():
            salida[(cat, b)] = (cat, f)
    return salida


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--run-id", default=RUN_ID)
    agregar_matcher_version(ap)
    ap.add_argument("--confianza", required=True,
                    choices=sorted(Z), help="nivel de confianza del piso de ruido. OBLIGATORIO a propósito: determina el umbral de empate y por ahí la posición, los empates y el percentil, y desde ahora viaja adentro del `dimension_id`. Un default se hereda en silencio; un valor que hay que escribir queda en el log de la corrida.")
    ap.add_argument("--escenario", default="D",
                    # `vis-f1` corre con los pesos históricos: solo hay
                    # delta para los escenarios que los tienen (E no: el
                    # vigente desde 2026-11-23 nunca corrió con otros pesos).
                    choices=sorted(PESOS.HISTORICOS))
    args = ap.parse_args(argv)
    CORR.exigir_bateria_alpha(args.run_id)

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)
    # Cada marca en CADA categoría puntuable, sin «Grupos o
    # Holdings».
    brands, categorias = CAT.cargar_universo(DATA_DIR)
    marcas_de = CAT.marcas_por_categoria(brands, categorias)
    nombre = {b.brand_id: b.name for b in brands}

    f_vieja, f_nueva = vis_f1(args.escenario), vis_f2(args.escenario)
    print(f"vieja: {f_vieja.version} · reactivos {f_vieja.reactivos}")
    print(f"nueva: {f_nueva.version} · reactivos {f_nueva.reactivos}")

    corpus = {f.nombre: cargar_corpus(client, args.project, args.dataset,
                                      args.run_id, args.matcher_version, f)
              for f in (f_vieja, f_nueva)}
    for f in (f_vieja, f_nueva):
        n = sum(len(v) for v in corpus[f.nombre].values())
        print(f"  corpus {f.nombre}: {n} respuestas, "
              f"{len(corpus[f.nombre])} categorías")

    # --- piso de ruido, remedido sobre el corpus nuevo ---
    res = {}
    for f in (f_vieja, f_nueva):
        u, glob, pisos = _umbrales(corpus[f.nombre], marcas_de, f, args.confianza)
        res[f.nombre] = (u, glob, pisos)
        print(f"  piso {f.nombre}: σ global {glob:.2f} · umbral "
              f"{args.confianza}% {min(u.values()):.2f}–{max(u.values()):.2f} "
              f"(global {glob * 1.645:.2f})")

    u_v, u_n = res[f_vieja.nombre][0], res[f_nueva.nombre][0]
    vieja = _fichas(corpus[f_vieja.nombre], marcas_de, f_vieja, u_v)
    nueva = _fichas(corpus[f_nueva.nombre], marcas_de, f_nueva, u_n)

    # --- la regla de lista, aislada ---
    sin_lista = _fichas(
        {c: [(run, Respuesta(r.response_id, r.platform, r.menciones))
             for run, r in v]
         for c, v in corpus[f_nueva.nombre].items()},
        marcas_de, f_nueva, u_n)

    print(f"\n=== delta de puntaje ({len(nueva)} marcas) ===")
    # «marcas» cuenta pares (categoría, marca): una marca en dos categorías
    # se compara en cada una.
    cambian = [b for b in nueva
               if abs(nueva[b][1].visibilidad - vieja[b][1].visibilidad) > 1e-9]
    sobre = [b for b in cambian
             if abs(nueva[b][1].visibilidad - vieja[b][1].visibilidad)
             > u_n[nueva[b][0]]]
    deltas = [nueva[b][1].visibilidad - vieja[b][1].visibilidad for b in nueva]
    print(f"cambian de puntaje: {len(cambian)} de {len(nueva)} "
          f"({100 * len(cambian) / len(nueva):.1f} %)")
    print(f"se mueven MÁS que el umbral de su categoría: {len(sobre)} "
          f"({100 * len(sobre) / len(nueva):.1f} %)")
    print(f"delta medio {statistics.mean(deltas):+.2f} · mediana "
          f"{statistics.median(deltas):+.2f} · rango "
          f"{min(deltas):+.2f}..{max(deltas):+.2f}")

    print("\n=== líderes de categoría ===")
    def lider(d, cat):
        ms = [(k[1], f) for k, (c, f) in d.items() if c == cat]
        top = min(ms, key=lambda kv: (kv[1].posicion_categoria, -kv[1].visibilidad))
        return {b for b, f in ms if f.posicion_categoria == top[1].posicion_categoria}
    cambios = []
    for cat in sorted(marcas_de):
        a, b = lider(vieja, cat), lider(nueva, cat)
        if a != b:
            cambios.append((cat, a, b))
    print(f"categorías que cambian de líder: {len(cambios)} de {len(marcas_de)}")
    for cat, a, b in cambios:
        print(f"  {cat}: {sorted(nombre[x] for x in a)} → "
              f"{sorted(nombre[x] for x in b)}")

    print("\n=== empates ===")
    emp_v = sum(1 for b in vieja if vieja[b][1].empatada_con)
    emp_n = sum(1 for b in nueva if nueva[b][1].empatada_con)
    emp_s = sum(1 for b in sin_lista if sin_lista[b][1].empatada_con)
    cruzan = [b for b in nueva
              if bool(vieja[b][1].empatada_con) != bool(nueva[b][1].empatada_con)]
    print(f"marcas empatadas: vieja {emp_v} · nueva {emp_n}")
    print(f"marcas que CRUZAN el umbral de empate (entran o salen): {len(cruzan)}")
    nuevas_lista = [b for b in nueva
                    if set(nueva[b][1].empatada_con)
                    - set(sin_lista[b][1].empatada_con)]
    print(f"empatadas NUEVAS por la regla de lista (D50 aislada): "
          f"{len(nuevas_lista)} · sin la regla habría {emp_s}")
    mueve = [b for b in nueva
             if abs(nueva[b][1].visibilidad - sin_lista[b][1].visibilidad) > 1e-9]
    sobre_l = [b for b in mueve
               if abs(nueva[b][1].visibilidad - sin_lista[b][1].visibilidad)
               > u_n[nueva[b][0]]]
    print(f"marcas cuyo PUNTAJE mueve la regla de lista: {len(mueve)} "
          f"({len(sobre_l)} por encima del umbral de su categoría)")

    print("\n=== prominencia > 100 (consecuencia de D49 + D27) ===")
    altas = [(b, nueva[b][1].prominencia) for b in nueva
             if nueva[b][1].prominencia is not None
             and nueva[b][1].prominencia > 100.0]
    print(f"marcas con prominencia > 100: {len(altas)}")
    for b, v in sorted(altas, key=lambda kv: -kv[1])[:5]:
        print(f"  {nombre[b[1]]} ({nueva[b][0]}): {v:.1f}")

    print("\n=== presencia por superficie: de 7 valores a 4 ===")
    for etiqueta, d in (("vieja", vieja), ("nueva sin D50", sin_lista),
                        ("nueva", nueva)):
        vals = sorted({round(s.presencia_efectiva, 1)
                       for _, f in d.values() for s in f.superficies})
        ceros = sum(1 for _, f in d.values() for s in f.superficies
                    if s.presencia_efectiva == 0)
        tot = sum(len(f.superficies) for _, f in d.values())
        print(f"  {etiqueta}: {len(vals)} valores posibles {vals} · "
              f"celdas en 0: {ceros}/{tot} ({100 * ceros / tot:.1f} %)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
