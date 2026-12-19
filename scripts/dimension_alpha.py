#!/usr/bin/env python
"""Calcula UNA dimensión del índice, en seco, y opcionalmente la compara con
otra. Gasto cero: solo lee BigQuery.

🔒 **No escribe nada.** No tiene flag de escritura: para poblar está
`poblar_indice.py`, que tiene su propia traba.

    python -m scripts.dimension_alpha --dimension confiabilidad \
        --matcher-version alias-v4+u-5c8d9a914c33 --delta-contra visibilidad

Qué hace, en este orden, y por qué importa el orden:

1. Deriva la `Formula` de la dimensión (`formula.de_dimension`), que cruza
   los reactivos declarados en código contra los que el YAML le asigna.
2. Carga **solo** el corpus que esa fórmula declara, con los tres predicados
   (`run_id`, `level='category'`, `status='ok'`). Omitir `run_id` barre 36
   respuestas de corridas POC: el conteo no se ve raro, se ve grande.
3. **Mide el piso de ruido sobre ESE corpus**, con el mismo cálculo que el
   puntaje que va a acotar — grupos de lista incluidos. Reusar el piso de
   otra dimensión es la familia de error de `UMBRAL_EMPATE_DEFAULT`.
4. Arma las fichas y las filas de `dimension_marca` con la `Clave` real.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import statistics
import sys

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring import formula as F
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.piso_ruido import (
    CONFIANZA_DEFAULT, Z, dispersion_es_real, piso_por_categoria)
from segunlaia.scoring.ranking import FichaMarca, ficha_categoria
from segunlaia.scoring.visibilidad import visibilidad_categoria
from scripts.visibilidad_alpha import (
    DATASET, PROJECT, RUN_ID, agregar_matcher_version, cargar_corpus,
    cargar_corpus_con_decisiones)

CORRIDAS = (1, 2, 3)


def consulta_polaridades(project: str, dataset: str,
                         formula: F.Formula | None = None) -> str:
    """La polaridad EFECTIVA de cada ancla: la decisión humana si
    existe, el consenso de los tres jueces si no. De la vista VIGENTE, que ya
    viene filtrada a los jueces de producción. `mencion_eliminada` viaja para
    sacar la mención entera (C11: no cuenta en ninguna fórmula, ni como
    presencia).

    Con una fórmula con `regla_etiqueta` (D3) lee la etiqueta efectiva de
    `recomendacion_consenso_vigente` (la de una persona si existe; si no, la
    de consenso), en la columna `polaridad`."""
    if formula is not None and formula.regla_etiqueta is not None:
        return f"""
SELECT response_id, brand_id, pos_char, etiqueta AS polaridad,
       mencion_eliminada
FROM `{project}.{dataset}.{vista_de(formula)}`
WHERE run_id = @run_id
  AND reactivo_id IN UNNEST(@reactivos)
"""
    return f"""
SELECT response_id, brand_id, pos_char, polaridad, mencion_eliminada
FROM `{project}.{dataset}.{vista_de(formula)}`
WHERE run_id = @run_id
  AND reactivo_id IN UNNEST(@reactivos)
"""


class LenteDiscrepa(ValueError):
    """La vista de consenso desplegada no cuenta los votos que la fórmula
    declara en su huella."""


def vista_de(formula: F.Formula | None) -> str:
    """La vista de consenso que lee `consulta_polaridades` para la fórmula:
    la de su `fuente` (`vista.columna`), que está en la huella. Así el rótulo
    no puede nombrar una vista y el cálculo leer otra."""
    from segunlaia.scoring import polaridad_bq as PB
    regla = None if formula is None else (formula.regla_etiqueta
                                          or formula.regla_signo)
    if regla is None:
        return PB.VISTA_VIGENTE
    return regla.fuente.split(".")[0]


def verificar_lente(view_query: str, formula: F.Formula) -> None:
    """¿La vista desplegada cuenta los votos que la fórmula declara?

    Las fórmulas leen la vista por su nombre, y su lente (`juez_version IN
    (…)`) la fija el DDL que se aplicó, no el código. Sin esto, `conf-f6`
    calculada sobre la vista de `respuesta-completa`, o `conf-f7` sobre la
    de `primera-aparicion`, escribirían filas con un rótulo que declara
    otros jueces.

    * Con jueces en la huella (`conf-f5` en adelante, `rec-f4` en adelante):
      `polaridad.huella_de_lente` de la vista tiene que ser esa huella.
    * Sin jueces en la huella (las anteriores): la vista no puede ser de
      `respuesta-completa`, que no existía cuando se definieron.
    * Una vista de `respuesta-completa` tiene que traer el corte de las
      decisiones humanas (`decisiones_desde`).
    """
    from segunlaia.scoring import polaridad as P
    from segunlaia.scoring import polaridad_bq as PB
    regla = formula.regla_etiqueta or formula.regla_signo
    if regla is None:
        raise LenteDiscrepa(f"{formula.nombre} no lee jueces")
    lente = PB.jueces_de_view_query(view_query, vista_de(formula))
    try:
        respuesta = P.exige_corte_de_decisiones(lente)
    except ValueError as e:
        raise LenteDiscrepa(str(e)) from e
    if regla.jueces:
        if P.huella_de_lente(lente) != regla.jueces:
            raise LenteDiscrepa(
                f"{formula.nombre} declara los jueces {regla.jueces} y "
                f"{vista_de(formula)} cuenta {sorted(map(str, lente))} "
                f"({P.huella_de_lente(lente)}): la fórmula leería votos que "
                f"no son los de su huella")
    elif respuesta:
        raise LenteDiscrepa(
            f"{formula.nombre} es anterior a {P.SEMANTICA_RESPUESTA} y "
            f"{vista_de(formula)} cuenta jueces de esa semántica")
    if respuesta and "decidido_en >= TIMESTAMP" not in view_query:
        raise LenteDiscrepa(
            f"{vista_de(formula)} cuenta jueces de {P.SEMANTICA_RESPUESTA} "
            f"sin corte de decisiones humanas: aplicaría decisiones que "
            f"juzgaron la primera aparición")


def cargar_polaridades(client, project: str, dataset: str, run_id: str,
                       formula: F.Formula) -> list:
    from google.cloud import bigquery
    verificar_lente(client.get_table(
        f"{project}.{dataset}.{vista_de(formula)}").view_query, formula)
    job = client.query(
        consulta_polaridades(project, dataset, formula),
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
            bigquery.ArrayQueryParameter("reactivos", "STRING",
                                         list(formula.reactivos)),
        ]))
    return list(job.result())


def alcance(por_categoria: dict, formula: F.Formula, *,
            todas: bool = False, rubros=None) -> dict:
    """Solo las categorías donde la fórmula se calcula (`regla_etiqueta.
    categorias`, D3); sin esa regla, todas. `todas` no recorta: lo usa el
    informe antes/después para ver la fórmula en rubros que no publica.

    `rubros` (una corrida que se captura por etapas): además, solo esas
    categorías. Cada una que la fórmula calcula tiene que tener datos; las
    demás de la fórmula quedan fuera sin levantar, porque todavía no se
    capturaron."""
    cats = None
    if formula.regla_etiqueta is not None and not todas:
        from segunlaia.scoring import recomendacion_juez as RJ
        cats = set(formula.regla_etiqueta.categorias or RJ.CATEGORIAS)
    if rubros is not None:
        cats = set(rubros) if cats is None else cats & set(rubros)
    if cats is None:
        return por_categoria
    faltan = sorted(cats - set(por_categoria))
    if faltan:
        raise ValueError(f"{formula.nombre} declara categorías sin datos: "
                         f"{faltan}")
    return {c: v for c, v in por_categoria.items() if c in cats}


def rubros_del_universo(rubros, puntuadas_en: dict[str, str]):
    """Las categorías del UNIVERSO de un cálculo acotado a `rubros`: esas y
    las que la corrida no pregunta (`Corrida.puntuadas_en`) cuyas marcas se
    puntúan en uno de ellos."""
    if rubros is None:
        return None
    return set(rubros) | {c for c, r in puntuadas_en.items() if r in rubros}


class FaltanJuicios(ValueError):
    """Hay menciones vigentes de la categoría sin ancla juzgada."""


class AtribucionDiscrepa(ValueError):
    """Una mención del corpus figura como eliminada en la vista de polaridad:
    las apariciones y la vista no dicen lo mismo sobre esa ancla."""


def adjuntar_polaridades(corpus: dict, filas,
                         por_cat: dict[str, list[str]],
                         faltan_out: list | None = None, *,
                         con_regla_atribucion: bool = False) -> dict:
    """Pega a cada `Respuesta` la polaridad de sus menciones.

    **Manda `menciones`, no el consenso.** El corpus ya trae solo las
    menciones vigentes del predicado (`run_id`, `matcher_version`,
    supresiones: `visibilidad_alpha.cargar_corpus`); el consenso solo las
    ENRIQUECE. Se recorre el corpus y se busca cada mención por su ancla
    exacta `(response_id, brand_id, pos_char)` —la de `polaridad.ancla_id`,
    sin `matcher_version`—. Un ancla del consenso que no corresponde a
    ninguna mención vigente (suprimida, movida de posición, fuera del
    universo tras un repoblado) **se ignora**: no se lee, no levanta y no
    mueve ningún puntaje.

    **Guardia:** una mención vigente de una marca de la categoría
    sin ancla en su posición NO se puntúa ni se excluye en silencio:
    levanta `FaltanJuicios` con cuántas faltan, y hay que juzgarlas antes de
    poblar. Las menciones de marcas de otras categorías no se exigen (no
    entran al cálculo). Una con `mencion_eliminada` sale de `menciones`: no
    cuenta ni ocupa posición.

    `con_regla_atribucion` (fórmulas con `regla_atribucion`): el corpus ya
    viene sin las menciones negadas, así que una del corpus con
    `mencion_eliminada` no se descuenta otra vez: levanta
    `AtribucionDiscrepa`, porque la vista y las apariciones discrepan sobre
    esa ancla. Es exclusión de conjunto, no resta.

    `faltan_out`: si se pasa una lista, las anclas que faltan se vuelcan ahí
    (`(response_id, brand_id, pos_char)`) y **no se levanta**: es la misma
    lógica de la guardia para quien necesita saber CUÁLES faltan (el juicio
    de anclas), sin copiarla.
    """
    import dataclasses
    from segunlaia.scoring.visibilidad import ErrorVisibilidad
    por_ancla: dict[tuple[str, str, int], tuple[str, bool]] = {}
    for f in filas:
        k = (f["response_id"], f["brand_id"], int(f["pos_char"]))
        if k in por_ancla:
            raise ErrorVisibilidad(
                f"ancla repetida {k}: dos polaridades para la misma "
                f"aparición")
        por_ancla[k] = (f["polaridad"], bool(f["mencion_eliminada"]))
    salida: dict = {}
    faltan: list[tuple[str, str, int]] = []
    for cat, lista in corpus.items():
        universo = set(por_cat.get(cat, ()))
        nueva = []
        for run, r in lista:
            men, pols = dict(r.menciones), {}
            for b, pos in r.menciones.items():
                a = por_ancla.get((r.response_id, b, pos))
                if a is None:
                    if b in universo:
                        faltan.append((r.response_id, b, pos))
                    continue
                if a[1]:
                    if con_regla_atribucion:
                        raise AtribucionDiscrepa(
                            f"la mención {(r.response_id, b, pos)} está en el "
                            f"corpus y la vista de polaridad la da por "
                            f"eliminada: las apariciones y la vista no dicen "
                            f"lo mismo sobre esa ancla")
                    del men[b]
                    continue
                pols[b] = a[0]
            nueva.append((run, dataclasses.replace(
                r, menciones=men, polaridades=pols)))
        salida[cat] = nueva
    if faltan_out is not None:
        faltan_out.extend(faltan)
        return salida
    if faltan:
        raise FaltanJuicios(
            f"faltan {len(faltan)} anclas por juzgar: menciones vigentes de "
            f"la categoría sin juicio en polaridad_consenso_vigente (p. ej. "
            f"{faltan[0]}). Hay que juzgarlas antes de poblar; "
            f"no se cuentan como 0 ni se excluyen en silencio.")
    return salida


def anclas_faltantes(client, project: str, dataset: str, run_id: str,
                     matcher_version: str, clave: str = "confiabilidad",
                     escenario: str = PESOS.VIGENTE, rubros=None):
    """Las anclas que `FaltanJuicios` exigiría para poblar `clave`.

    Devuelve `(faltan, reactivos)`; `faltan` = `[(response_id, brand_id,
    pos_char)]`. Solo SELECT. Usa el mismo corpus y la misma guardia que
    `calcular`: menciones vigentes del predicado, de marcas de la categoría.
    """
    formula = F.de_dimension(clave, escenario)
    brands, categorias = CAT.cargar_universo(DATA_DIR)
    por_cat = CAT.marcas_por_categoria(brands, categorias)
    corpus = cargar_corpus(client, project, dataset, run_id,
                           matcher_version, formula)
    pe = CORR.puntuadas_en(run_id)
    por_cat = CAT.con_puntuadas_en(alcance(
        por_cat, formula, rubros=rubros_del_universo(rubros, pe)), pe)
    corpus = alcance(corpus, formula, rubros=rubros)
    faltan: list = []
    adjuntar_polaridades(corpus, cargar_polaridades(
        client, project, dataset, run_id, formula), por_cat,
        faltan_out=faltan,
        con_regla_atribucion=formula.regla_atribucion is not None)
    return faltan, tuple(formula.reactivos)


def medir_piso(por_cat: dict, corpus: dict, formula: F.Formula,
               confianza: str):
    """Piso de ruido por categoría de las fórmulas con margen.
    `(pisos, glob, umbral, obs_celda, (obs, esp, pval))`."""
    # --- piso de ruido SOBRE ESTE CORPUS, con esta fórmula ---
    # Peso IGUAL a propósito: el piso describe el INSTRUMENTO, no el
    # ponderador, así que es el mismo umbral en los cuatro escenarios.
    series, obs_celda = {}, []
    for cat, marcas in por_cat.items():
        serie = {b: [] for b in marcas}
        for corrida in CORRIDAS:
            rs = [r for run, r in corpus[cat] if run == corrida]
            obs_celda.append(len(rs))
            q = visibilidad_categoria(rs, marcas, formula=formula)
            for b in marcas:
                serie[b].append(q[b].visibilidad)
        series[cat] = serie
    pisos, glob = piso_por_categoria(series, corridas=len(CORRIDAS))
    umbral = {c: p.umbral(confianza) for c, p in pisos.items()}
    crudas = {c: p.sigma_cruda for c, p in pisos.items()}
    obs, esp, pval = dispersion_es_real(crudas, {c: p.df for c, p in pisos.items()})
    return pisos, glob, umbral, obs_celda, (obs, esp, pval)


def calcular(client, args, clave: str, escenario: str, cargar=None,
             todas_las_categorias: bool = False):
    """Todo lo de una dimensión: fórmula, corpus, piso, fichas, filas.

    `cargar`: con la firma de `cargar_polaridades`, reemplaza la lectura de
    la vista de consenso (el informe antes/después del re-juicio la arma en
    memoria con los votos locales). `todas_las_categorias`: sin el recorte
    de alcance de D3 (`alcance(todas=True)`); no es para poblar."""
    cargar = cargar or cargar_polaridades
    formula = F.de_dimension(clave, escenario)
    d = DIM.por_clave(clave)
    # Cada marca en CADA categoría puntuable, sin «Grupos o
    # Holdings». La fila ya lleva `category_id` en el grano y en el
    # `dimension_id`: una marca de una sola categoría da la fila de siempre.
    brands, categorias = CAT.cargar_universo(DATA_DIR)
    por_cat = CAT.marcas_por_categoria(brands, categorias)
    # `rubros`: corrida capturada por etapas, se calcula solo lo completo.
    # `pe`: categorías que la corrida no pregunta y el rubro en que se
    # puntúan sus marcas (`Corrida.puntuadas_en`).
    rubros = getattr(args, "rubros", None)
    pe = CORR.puntuadas_en(args.run_id)
    por_cat = CAT.con_puntuadas_en(alcance(
        por_cat, formula, todas=todas_las_categorias,
        rubros=rubros_del_universo(rubros, pe)), pe)
    nombre = {b.brand_id: b.name for b in brands}

    # Con `regla_atribucion`, `decisiones` es el conjunto que se aplicó al
    # corpus; su `version` entra al `dimension_id` y a `supresiones_version`.
    corpus, decisiones = cargar_corpus_con_decisiones(
        client, args.project, args.dataset, args.run_id,
        args.matcher_version, formula)
    corpus = alcance(corpus, formula, todas=todas_las_categorias,
                     rubros=rubros)
    sin_corpus = sorted(set(por_cat) - set(corpus))
    if sin_corpus:
        raise ValueError(
            f"categorías del universo sin respuestas en {args.run_id}: "
            f"{sin_corpus[:8]} (acotar con `rubros` a las capturadas, o "
            f"declararlas en `Corrida.puntuadas_en`)")
    if formula.regla_etiqueta is not None:
        # D3: la etiqueta de consenso de cada mención viaja en `polaridades`.
        corpus = adjuntar_polaridades(
            corpus, cargar(
                client, args.project, args.dataset, args.run_id, formula),
            por_cat,
            con_regla_atribucion=formula.regla_atribucion is not None)
    if formula.regla_signo is not None:
        # D57: las dimensiones de juicio necesitan la polaridad de
        # cada mención. Las de D1 no la leen: no gastan ni un byte en ella.
        corpus = adjuntar_polaridades(
            corpus, cargar(
                client, args.project, args.dataset, args.run_id, formula),
            por_cat,
            con_regla_atribucion=formula.regla_atribucion is not None)
    n_resp = sum(len(v) for v in corpus.values())
    con_lista = sum(1 for v in corpus.values() for _, r in v if r.grupos_lista)

    if formula.regla_puesto is not None:
        # puesto estricto por puntaje; no se mide piso de ruido.
        # `IBQ.Clave` exige confianza 'sin_margen' a estas fórmulas.
        pisos, glob, obs_celda, disp = {}, None, [], None
        umbral = {c: None for c in por_cat}
    else:
        pisos, glob, umbral, obs_celda, disp = medir_piso(
            por_cat, corpus, formula, args.confianza)

    # --- fichas y filas ---
    ahora = dt.datetime.now(dt.timezone.utc)
    fichas: list[FichaMarca] = []
    filas: list[dict] = []
    detalle: list[dict] = []
    for cat, marcas in sorted(por_cat.items()):
        rs = [r for _, r in corpus[cat]]
        for b, f in sorted(ficha_categoria(rs, marcas, umbral[cat],
                                           formula=formula).items()):
            f = FichaMarca(
                brand_id=f.brand_id, category_id=cat,
                categoria_marcas=f.categoria_marcas, visibilidad=f.visibilidad,
                presencia_efectiva=f.presencia_efectiva,
                prominencia=f.prominencia,
                posicion_categoria=f.posicion_categoria,
                empatada_con=f.empatada_con,
                percentil_en_categoria=f.percentil_en_categoria,
                umbral_empate_categoria=f.umbral_empate_categoria,
                respuestas=f.respuestas, superficies=f.superficies,
                sensibilidad_pesos=f.sensibilidad_pesos,
                sensibilidad_alta=f.sensibilidad_alta)
            fichas.append(f)
            k = IBQ.Clave(run_id=args.run_id,
                          matcher_version=args.matcher_version,
                          formula=formula, dimension=clave, brand_id=b,
                          category_id=cat, confianza=args.confianza,
                          supresiones=decisiones)
            detalle.append(IBQ.fila_detalle(f, k))
            # **La MISMA `Clave` para las dos tablas.** Dos construcciones
            # podrían divergir y la FK dejaría de unir.
            filas.append(IBQ.fila_comparable(f, k, nombre=nombre[b],
                                             calculado_at=ahora))
    CAT.verificar_por_categoria(fichas, por_cat)
    return dict(
        dimension=d, formula=formula, decisiones=decisiones,
        corpus=corpus, n_resp=n_resp,
        con_lista=con_lista, pisos=pisos, glob=glob, umbral=umbral,
        disp=disp, obs_celda=obs_celda, fichas=fichas,
        filas=filas, detalle=detalle, nombre=nombre, por_cat=dict(por_cat))


def informe(r, confianza: str) -> None:
    d, f = r["dimension"], r["formula"]
    print(f"\n{'='*72}\nD{d.numero} {d.nombre} · nivel {d.nivel} · zona "
          f"{d.zona.nombre}\n{'='*72}")
    print(f"fórmula        {f.version}")
    dec = r.get("decisiones")
    print(f"decisiones     "
          f"{dec.version if dec is not None else '— (la fórmula no las lee)'}")
    print(f"reactivos      {'/'.join(f.reactivos)}")
    print(f"corpus         {r['n_resp']} respuestas "
          f"(run_id + level='category' + status='ok'), "
          f"{len(r['corpus'])} categorías")
    print(f"               {r['con_lista']} con enumeración coordinada (D50)")
    if r["glob"] is None:
        print("\nPUESTO estricto por puntaje: sin piso de ruido ni "
              "umbral; comparten puesto solo los puntajes idénticos")
        print(f"\nFILAS EN SECO contra `{IBQ.TABLA_COMPARABLE}`")
        print(f"  {len(r['filas'])} filas · "
              f"{len({x['brand_id'] for x in r['filas']})} marcas · "
              f"{len({x['category_id'] for x in r['filas']})} categorías")
        return
    o = r["obs_celda"]
    print(f"celdas del piso: {len(o)} celdas (categoría × corrida), "
          f"{min(o)}–{max(o)} respuestas por celda "
          f"(mediana {statistics.median(o):.0f}, total {sum(o)})")
    glob, (obs, esp, pval) = r["glob"], r["disp"]
    print(f"\nPISO DE RUIDO — medido sobre ESTE corpus, misma fórmula")
    print(f"  σ global de la diferencia  {glob:.2f} pts")
    print(f"  umbral global {confianza}%        {Z[confianza]*glob:.2f} pts")
    u = r["umbral"]
    lo = min(u.items(), key=lambda kv: kv[1])
    hi = max(u.items(), key=lambda kv: kv[1])
    print(f"  umbral por categoría       {lo[1]:.2f} ({lo[0]}) – "
          f"{hi[1]:.2f} ({hi[0]})")
    print(f"  dispersión entre categorías: observada {obs:.2f} · esperada si "
          f"el piso fuera uniforme {esp:.2f} · p = {pval:.3f} → "
          f"{'el piso por categoría es REAL' if pval < 0.05 else 'compatible con puro ruido'}")
    print(f"\nFILAS EN SECO contra `{IBQ.TABLA_COMPARABLE}` "
          f"(grano: brand_id × dimension × escenario_pesos × category_id)")
    print(f"  {len(r['filas'])} filas · {len({x['brand_id'] for x in r['filas']})} "
          f"marcas · {len({x['category_id'] for x in r['filas']})} categorías")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--run-id", default=RUN_ID)
    agregar_matcher_version(ap)
    ap.add_argument("--dimension", required=True,
                    choices=sorted(F._POR_DIMENSION))
    ap.add_argument("--delta-contra", default=None,
                    choices=sorted(F._POR_DIMENSION))
    ap.add_argument("--escenario", default=PESOS.VIGENTE,
                    choices=sorted(PESOS.ESCENARIOS))
    ap.add_argument("--confianza", required=True,
                    choices=sorted(Z) + [IBQ.SIN_MARGEN], help="'sin_margen' con las fórmulas de puesto estricto; si no, nivel de confianza del piso de ruido. OBLIGATORIO a propósito: determina el umbral de empate y por ahí la posición, los empates y el percentil, y desde ahora viaja adentro del `dimension_id`. Un default se hereda en silencio; un valor que hay que escribir queda en el log de la corrida.")
    ap.add_argument("--csv", default=None)
    ap.add_argument("--csv-piso", default=None)
    args = ap.parse_args(argv)
    CORR.exigir_bateria_del_indice(args.run_id)

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)

    a = calcular(client, args, args.dimension, args.escenario)
    informe(a, args.confianza)

    if args.csv:
        import csv, json
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            cols = [c["name"] for c in IBQ.COMPARABLE_SCHEMA]
            w.writerow(cols)
            for x in a["filas"]:
                w.writerow([json.dumps(x[c], ensure_ascii=False)
                            if isinstance(x[c], (list, dict)) else x[c]
                            for c in cols])
        print(f"  → {args.csv}")
    if args.csv_piso:
        import csv
        with open(args.csv_piso, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["category_id", "marcas", "pares", "df", "sigma_cruda",
                        "sigma", "peso", f"umbral_{args.confianza}"])
            for c, q in sorted(a["pisos"].items()):
                w.writerow([c, q.marcas, q.pares, q.df, round(q.sigma_cruda, 4),
                            round(q.sigma, 4), round(q.peso, 4),
                            round(q.umbral(args.confianza), 4)])
        print(f"  → {args.csv_piso}")

    if args.delta_contra:
        b = calcular(client, args, args.delta_contra, args.escenario)
        informe(b, args.confianza)
        delta(a, b)
    return 0


def delta(a, b) -> None:
    """¿Cuánto se mueve el orden entre las dos dimensiones?

    **El predicado va pegado a cada cifra.** «Cambia de orden» se mide sobre
    pares de marcas de la MISMA categoría, no sobre un puesto: el puesto
    cruza fronteras de grupos de empate sin que la marca se mueva, y eso es
    lo que `ranking.py` advierte en su encabezado.
    """
    na, nb = a["dimension"].nombre, b["dimension"].nombre
    print(f"\n{'='*72}\nDELTA  {na} ({a['formula'].version})\n"
          f"   vs  {nb} ({b['formula'].version})\n{'='*72}")

    pa = {(x["category_id"], x["brand_id"]): x for x in a["filas"]}
    pb = {(x["category_id"], x["brand_id"]): x for x in b["filas"]}
    comunes = sorted(set(pa) & set(pb))
    print(f"base: {len(comunes)} filas (marca × categoría) presentes en las "
          f"dos dimensiones · escenario {a['formula'].escenario}")

    # --- 1. marcas con orden distinto ---
    por_cat = collections.defaultdict(list)
    for k in comunes:
        por_cat[k[0]].append(k[1])
    disc_crudo, disc_real = set(), set()
    pares_tot = pares_crudo = pares_real = 0
    for cat, marcas in por_cat.items():
        # Sin margen el umbral es None: todo cambio de signo cuenta.
        ua = a["umbral"][cat] or 0.0
        ub = b["umbral"][cat] or 0.0
        for i in range(len(marcas)):
            for j in range(i + 1, len(marcas)):
                x, y = marcas[i], marcas[j]
                sa = pa[(cat, x)]["puntaje"] - pa[(cat, y)]["puntaje"]
                sb = pb[(cat, x)]["puntaje"] - pb[(cat, y)]["puntaje"]
                pares_tot += 1
                if sa * sb >= 0:
                    continue
                pares_crudo += 1
                disc_crudo |= {(cat, x), (cat, y)}
                # **La cifra que vale.** Un par cuya diferencia no supera el
                # piso de ruido DE SU categoría EN ESA dimensión no afirma un
                # orden: invertirlo no es una inversión, es ruido. Cada
                # dimensión se mide contra SU propio umbral, que es el que
                # salió de SU corpus.
                if abs(sa) >= ua and abs(sb) >= ub:
                    pares_real += 1
                    disc_real |= {(cat, x), (cat, y)}
    print(f"\n1 · ORDEN DISTINTO")
    print(f"  pares comparados (marca×marca, misma categoría)   {pares_tot}")
    print(f"  pares que invierten el SIGNO                      {pares_crudo} "
          f"({100*pares_crudo/pares_tot:.1f} %)")
    print(f"  ...y que ADEMÁS superan el piso de ruido en LAS   {pares_real} "
          f"({100*pares_real/pares_tot:.1f} %)")
    print(f"     DOS dimensiones (|Δ| ≥ umbral de su categoría)      ← la cifra que vale")
    print(f"  filas marca×categoría en una inversión real       {len(disc_real)} "
          f"de {len(comunes)} ({100*len(disc_real)/len(comunes):.1f} %)")
    print(f"  marcas distintas involucradas                     "
          f"{len({m for _, m in disc_real})}")

    # --- 2. categorías que cambian de líder ---
    cambian, lideres = [], {}
    for cat in sorted(por_cat):
        def cabeza(p):
            fs = [p[(cat, m)] for m in por_cat[cat]]
            top = min(x["posicion_categoria"] for x in fs)
            return frozenset(x["brand_id"] for x in fs
                             if x["posicion_categoria"] == top)
        la, lb = cabeza(pa), cabeza(pb)
        lideres[cat] = (la, lb)
        if la != lb:
            cambian.append(cat)
    print(f"\n2 · LÍDER DE CATEGORÍA")
    print(f"  categorías comparadas                    {len(por_cat)}")
    print(f"  con cabeza DISTINTA (conjunto, no marca) {len(cambian)} "
          f"({100*len(cambian)/len(por_cat):.1f} %)")
    disj = [c for c in cambian if not (lideres[c][0] & lideres[c][1])]
    print(f"  con cabeza SIN NINGUNA marca en común    {len(disj)} "
          f"({100*len(disj)/len(por_cat):.1f} %)  ← el cambio de verdad")
    for c in disj[:15]:
        la, lb = lideres[c]
        print(f"      {c:28} {na[:4]}: {', '.join(sorted(la))[:34]:36}"
              f"{nb[:4]}: {', '.join(sorted(lb))}")

    # --- 3. correlación de puntajes ---
    xs = [pa[k]["puntaje"] for k in comunes]
    ys = [pb[k]["puntaje"] for k in comunes]
    r = statistics.correlation(xs, ys)
    print(f"\n3 · ¿LA DIMENSIÓN NUEVA AGREGA INFORMACIÓN?")
    print(f"  correlación de Pearson de los puntajes   r = {r:.3f}")
    print(f"  (r≈1 significa que D2 repite a D1 y no justifica su costo; "
          f"r bajo\n   significa que mide otra cosa, que es el punto)")


if __name__ == "__main__":
    sys.exit(main())
