#!/usr/bin/env python
"""Calcula la Visibilidad de todas las categorías leyendo de
`segunlaia.menciones` (C10) — **nunca del texto crudo**.

Gasto cero: solo consulta BigQuery.

    python -m scripts.visibilidad_alpha --categoria banca
    python -m scripts.visibilidad_alpha --todas --csv salida.csv
"""
from __future__ import annotations

import argparse
import collections
import sys

from scripts import _destino
from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.menciones import (
    MATCHER_VERSION, config_de_version, universo_de_version,
)
from segunlaia.scoring import atribucion as ATR
from segunlaia.scoring.supresiones import (
    menciones_que_cuentan_sql, menciones_sin_regla_de_atribucion_sql)
from segunlaia.scoring import listas as LISTAS
from segunlaia.scoring.formula import Formula
from segunlaia.scoring.formula import VIGENTE as FORMULA_VIGENTE
from segunlaia.scoring.visibilidad import (
    UMBRAL_EMPATE, Respuesta, percentiles_categoria,
    posiciones_con_empate, visibilidad_categoria,
)

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "alpha-v1-20260919"

#: Reactivos que alimentan Visibilidad. **Sale de la fórmula vigente, no de
#: una tupla propia**: el corpus es una de las cosas que mueven el número, así
#: que vive adentro de la huella que rotula la fila. Desde D47 es solo 1.1
#: (recuerdo espontáneo); 1.3 pasó a la dimensión Confiabilidad, que todavía
#: no se calcula.
REACTIVOS = FORMULA_VIGENTE.reactivos


def agregar_matcher_version(ap: argparse.ArgumentParser) -> None:
    """`--matcher-version` **obligatoria y sin default**, para los scripts
    que leen `segunlaia.menciones`.

    Tenía `default=MATCHER_VERSION`, y eso es la misma forma del defecto que
    se cerró dentro del matcher —rótulo y comportamiento que pueden divergir
    sin aviso—, un nivel más arriba: el default apunta a la versión
    **vigente**, no a la que se quiso medir. Hoy coinciden; el día que entre
    `alias-v5`, correr estos scripts sin flag va a leer v5 creyendo leer v4 y
    el número va a salir igual, redondo y sin advertencia. En
    `poblar_indice`, que **escribe**, las filas saldrían rotuladas con
    una versión que nadie pidió y —MERGE aditivo sobre el id de la fila—
    convivirían con las viejas sin pisarlas: tabla impecable, delta que no
    mide lo que dice medir.

    `required=True` y no un default mejor: un valor que hay que escribir en
    la línea de comandos **queda en el log de la corrida**, y eso es lo que
    permite auditar después qué se calculó. La vigente viaja en el `help`
    como pista, que es informativa y no operativa.

    El caso contrario es `scripts/poblar_menciones.py`, que **sí** defaultea
    a propósito: ahí la versión *deriva la config* del matcher, así que
    correrlo sin flag escribe la vigente con la config de la vigente y no hay
    divergencia posible. La distinción está fijada en
    `tests/scoring/test_matcher_version_explicita.py`.
    """
    ap.add_argument(
        "--matcher-version", required=True, type=_version_de_lectura,
        help=f"versión de `segunlaia.menciones` a LEER. Obligatoria a "
             f"propósito: así queda en el log qué se calculó. El rótulo de "
             f"config vigente es {MATCHER_VERSION}, y lo que está escrito en "
             f"la tabla es el COMPUESTO `{MATCHER_VERSION}+u-…`.")


def _version_de_lectura(version: str) -> str:
    """Avisa —y no rechaza— cuando el rótulo a leer no identifica un universo.

    **Avisa**, porque los rótulos sin huella son datos legítimos: `alias-v1`,
    `alias-v2` y las filas `alias-v4` anteriores a la huella siguen en la
    tabla y hay que poder medirlas. Rechazarlas rompería el cálculo del piso
    de ruido, que compara versiones viejas a propósito.

    **Y avisa igual**, porque el rótulo compuesto abre un modo de falla nuevo
    del lado de la LECTURA: después del repoblado conviven filas `alias-v4` y
    `alias-v4+u-…`, así que pedir el rótulo pelado no devuelve vacío —
    devuelve las del universo viejo, con un número redondo y plausible. Un
    resultado equivocado es peor que ninguno, y esta línea es lo único que
    separa las dos cosas en el log de la corrida.
    """
    if universo_de_version(version) is None:
        print(f"OJO: {version!r} no identifica un universo de alias. Si la "
              f"tabla ya tiene filas con huella, esta consulta lee el "
              f"inventario VIEJO y el número va a salir igual de redondo.",
              file=sys.stderr)
    return version


def consulta(project: str, dataset: str, con_dudosa: bool = False, *,
             con_atribucion: bool = False) -> str:
    """Respuestas de categoría con sus menciones.

    `con_atribucion` (fórmulas con `regla_atribucion`): lee
    `supresiones.menciones_que_cuentan_sql`, las apariciones que cuentan,
    una por marca y respuesta.

    `con_dudosa` (fórmulas sin regla de atribución, matcher con supresión de
    solapes): lee `supresiones.menciones_sin_regla_de_atribucion_sql`, que
    deja fuera las dudosas sin decidir. Con los dos en `False` el SQL lee
    `menciones` y no nombra la columna `dudosa_por`.

    `LEFT JOIN`: una respuesta donde no se detectó ninguna marca de la
    categoría **tiene que aparecer igual**. Si se cayera del resultado, su
    denominador desaparecería y el promedio de la superficie subiría — que es
    justo el error que convierte "no la nombró" en "no hay dato".
    """
    if con_atribucion:
        origen = menciones_que_cuentan_sql(project, dataset)
        union = "ON m.response_id = r.response_id"
    elif con_dudosa:
        origen = menciones_sin_regla_de_atribucion_sql(project, dataset)
        union = "ON m.response_id = r.response_id"
    else:
        origen = f"`{project}.{dataset}.menciones`"
        union = ("ON m.response_id = r.response_id\n"
                 " AND m.matcher_version = @matcher_version")
    return f"""
SELECT r.response_id, r.platform, r.category_id, r.run_index, r.answer_text,
       r.reactivo_id, m.brand_id, m.pos_char, LENGTH(m.mencion) AS largo_mencion
FROM `{project}.{dataset}.raw_responses` r
LEFT JOIN {origen} m
  {union}
WHERE r.run_id = @run_id
  AND r.level = 'category'
  AND r.status = 'ok'
  AND r.reactivo_id IN UNNEST(@reactivos)
"""


def cargar_corpus(client, project: str, dataset: str, run_id: str,
                  matcher_version: str, formula: Formula,
                  ) -> dict[str, list[tuple[int, Respuesta]]]:
    """`{category_id: [(run_index, Respuesta), …]}`, con D50 ya resuelto.

    **Acá es el único lugar donde `answer_text` entra al cálculo**, y no para
    buscar marcas: las menciones llegan de C10 y lo único que se deriva del
    texto es qué marcas quedaron dentro de una enumeración coordinada
    (`listas.grupos_de_lista`). `visibilidad.py` sigue sin abrir el texto.

    Si la fórmula no declara regla de lista —`vis-f1`— no se mira el texto en
    absoluto y los grupos quedan vacíos, que es lo que hace que correr la
    fórmula vieja sobre este mismo corpus dé exactamente el número viejo.

    La consulta la elige la fórmula: con `regla_atribucion`, las apariciones
    que cuentan (una fila por marca y respuesta: una segunda levanta); sin
    ella, la lectura de `vis-f2`/`conf-f2`.
    """
    from google.cloud import bigquery
    con_atribucion = formula.regla_atribucion is not None
    solapes = config_de_version(matcher_version).suprimir_solapes
    if con_atribucion and not solapes:
        raise ValueError(
            f"{formula.nombre} lee las apariciones, que necesitan "
            f"`menciones.dudosa_por`; {matcher_version!r} es de una versión "
            f"sin supresión de solapes")
    job = client.query(
        consulta(project, dataset, solapes, con_atribucion=con_atribucion),
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
            bigquery.ScalarQueryParameter("matcher_version", "STRING",
                                          matcher_version),
            bigquery.ArrayQueryParameter("reactivos", "STRING",
                                         list(formula.reactivos)),
        ]))
    crudo: dict[str, dict] = {}
    for f in job.result():
        d = crudo.setdefault(f.response_id, {
            "platform": f.platform, "category_id": f.category_id,
            "run": f.run_index, "reactivo_id": f.reactivo_id, "texto": f.answer_text, "men": {}})
        if f.brand_id is not None:
            if con_atribucion and f.brand_id in d["men"]:
                raise ValueError(
                    f"dos apariciones de {f.brand_id!r} en {f.response_id!r}: "
                    f"la fuente tiene que dar una por marca y respuesta")
            d["men"][f.brand_id] = (f.pos_char, f.largo_mencion)

    regla = formula.regla_lista
    por_cat: dict[str, list[tuple[int, Respuesta]]] = collections.defaultdict(list)
    for rid, d in crudo.items():
        grupos = ()
        if regla is not None and d["men"]:
            grupos = LISTAS.grupos_de_lista(
                d["texto"] or "", d["men"],
                min_items=regla.min_items, max_item=regla.max_item)
        por_cat[d["category_id"]].append((d["run"], Respuesta(
            response_id=rid, platform=d["platform"],
            menciones={b: pos for b, (pos, _) in d["men"].items()},
            grupos_lista=grupos, reactivo_id=d["reactivo_id"])))
    return por_cat


def cargar_corpus_con_decisiones(client, project: str, dataset: str,
                                 run_id: str, matcher_version: str,
                                 formula: Formula):
    """`(corpus, decisiones)`. Con `regla_atribucion`, el conjunto de
    decisiones se lee antes y después del corpus y tiene que ser el mismo:
    si cambió en medio, levanta `atribucion.DecisionesCambiaron` y no hay
    número que rotular. Sin regla, `decisiones` es `None` (la fórmula no lee
    decisiones de atribución).
    """
    if formula.regla_atribucion is None:
        return cargar_corpus(client, project, dataset, run_id,
                             matcher_version, formula), None
    antes = ATR.cargar(client, project, dataset, run_id)
    corpus = cargar_corpus(client, project, dataset, run_id,
                           matcher_version, formula)
    despues = ATR.cargar(client, project, dataset, run_id)
    if despues.version != antes.version:
        raise ATR.DecisionesCambiaron(
            f"las decisiones de atribución cambiaron mientras se leía el "
            f"corpus ({antes.version} → {despues.version}); volver a calcular")
    return corpus, antes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--run-id", default=RUN_ID)
    agregar_matcher_version(ap)
    ap.add_argument("--categoria", default=None)
    ap.add_argument("--todas", action="store_true")
    ap.add_argument("--escenario", default=PESOS.VIGENTE,
                    choices=sorted(PESOS.ESCENARIOS),
                    help="escenario de pesos; el vigente es D (D35)")
    ap.add_argument("--peso-igual", action="store_true",
                    help="ignora los pesos y promedia parejo (diagnóstico)")
    ap.add_argument("--prominencia-directa", action="store_true",
                    help="D27 opción (b). YA NO ES UN PARÁMETRO SUELTO: "
                         "construye otra Formula, con otra huella, así que "
                         "el número y el rótulo no pueden divergir.")
    ap.add_argument(
        "--umbral", type=float, required=True,
        help="umbral de empate en puntos. OBLIGATORIO a propósito: el piso de "
             "ruido depende del CORPUS, y el corpus cambió con D47. Un "
             "default traería la cifra medida sobre 1.1+1.3 (5,80) y la "
             "aplicaría a un corpus de la mitad del tamaño. El umbral GLOBAL "
             "de 1.1 depende del matcher y hay que decir cuál: 8,19 sobre "
             "`alias-v2`, 8,13 sobre `alias-v4`, 8,11 sobre "
             "`alias-v4+u-5c8d9a914c33`. (El 8,18 que circulaba era el de "
             "`alias-v2` sin decirlo.) Y lo operativo es el valor POR "
             "CATEGORÍA, no éste: "
             "`python -m scripts.piso_ruido_alpha`.")
    ap.add_argument("--csv", default=None)
    args = ap.parse_args(argv)

    # Compuerta, no comentario: Visibilidad se define sobre los reactivos
    # 1.1/1.3 del universo Alpha. Sobre una corrida de la POC saldría un
    # número que no significa nada comparable, y el código no se caería.
    c = CORR.exigir_bateria_alpha(args.run_id)
    w = None if args.peso_igual else PESOS.normalizados(args.escenario)
    print(f"corrida {c.run_id} · {c.marcas} marcas · {c.categorias} categorías")
    if w is None:
        print("pesos: IGUALES entre superficies (diagnóstico, no es el índice)")
    else:
        print(f"pesos: escenario {args.escenario} "
              f"«{PESOS.ETIQUETA[args.escenario]}» — "
              + " · ".join(f"{s} {100*p:.1f}%"
                           for s, p in sorted(w.items(), key=lambda kv: -kv[1])))
        juicio = sorted(PESOS.superficies_por_juicio(args.escenario) & set(w))
        if juicio:
            print(f"        {', '.join(juicio)}: peso por JUICIO, no medido")

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)

    # Cada marca en CADA categoría puntuable, sin «Grupos o
    # Holdings».
    brands, categorias = CAT.cargar_universo(DATA_DIR)
    por_categoria = CAT.marcas_por_categoria(brands, categorias)
    nombre = {b.brand_id: b.name for b in brands}

    # La fórmula se arma ANTES de leer: `--prominencia-directa` y el
    # escenario cambian la huella, y la huella es lo que se imprime en el log
    # de la corrida.
    import dataclasses
    formula = dataclasses.replace(
        FORMULA_VIGENTE.con_escenario(args.escenario),
        prominencia_derivada=not args.prominencia_directa)

    por_cat = {c: [r for _, r in v] for c, v in cargar_corpus(
        client, args.project, args.dataset, args.run_id,
        args.matcher_version, formula).items()}
    n_resp = sum(len(v) for v in por_cat.values())
    con_lista = sum(1 for v in por_cat.values() for r in v if r.grupos_lista)
    print(f"leídas {n_resp} respuestas de {len(por_cat)} categorías desde "
          f"`menciones` (matcher_version={args.matcher_version}, "
          f"fórmula {formula.version})")
    print(f"  {con_lista} respuestas traen al menos una enumeración coordinada "
          f"(D50)")

    objetivo = sorted(por_cat) if args.todas else [args.categoria]
    if objetivo == [None]:
        ap.error("pasa --categoria o --todas")

    filas = []
    for cat in objetivo:
        puntajes = visibilidad_categoria(
            por_cat[cat], por_categoria.get(cat, []), pesos=w,
            formula=formula)
        lista = list(puntajes.values())
        pos = posiciones_con_empate(lista, args.umbral)
        pct = percentiles_categoria(lista, args.umbral)
        if not args.todas or args.categoria:
            print(f"\n=== {cat} · {len(lista)} marcas · "
                  f"{puntajes[lista[0].brand_id].respuestas} respuestas · "
                  f"umbral de empate {args.umbral:.2f} ===")
            print(f"{'pos':>4} {'marca':32}{'Vis':>7}{'Pres':>7}{'Prom':>7}{'pctil':>7}")
        for q in sorted(lista, key=lambda x: (-x.visibilidad, x.brand_id)):
            filas.append((cat, q.brand_id, nombre[q.brand_id], pos[q.brand_id],
                          q.visibilidad, q.presencia, q.prominencia,
                          pct[q.brand_id], q.superficies))
            if not args.todas or args.categoria:
                pr = f"{q.prominencia:7.1f}" if q.prominencia is not None else "      —"
                print(f"{pos[q.brand_id]:>4} {nombre[q.brand_id][:31]:32}"
                      f"{q.visibilidad:7.1f}{q.presencia:7.1f}{pr}"
                      f"{pct[q.brand_id]:7.1f}")

    if args.csv:
        import csv
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["category_id", "brand_id", "nombre", "posicion",
                        "visibilidad", "presencia", "prominencia", "percentil",
                        "superficies"])
            w.writerows(filas)
        print(f"\n{len(filas)} filas → {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
