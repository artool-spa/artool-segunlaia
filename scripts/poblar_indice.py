#!/usr/bin/env python
"""Puebla las dos tablas del índice (D54) y la vista pública.

🔒 **LA ESCRITURA ESTÁ TRABADA.** Sin `--escribir-autorizado-por-t0` hace
dry-run y sale, diga lo que diga `--dry-run`. Misma traba, mismo nombre y
misma razón que el retirado `poblar_visibilidad.py`.

    python -m scripts.poblar_indice --matcher-version alias-v4+u-5c8d9a914c33 \
        --confianza 90 --dimension visibilidad --dimension confiabilidad \
        --escribir-autorizado-por-t0

Qué escribe, y qué NO
---------------------
* `dimension_marca` — lo comparable entre dimensiones. Grano
  `(brand_id, dimension, escenario_pesos, category_id)` y corrida.
* `detalle_presencia` — la anatomía de las dimensiones medidas por quién
  aparece y dónde. **Se nombra por la anatomía y no por la dimensión**: D1 y
  D2 comparten maquinaria y por lo tanto anatomía, y `dimension_id` ya las
  distingue. Clonar la tabla por dimensión habría sido dos esquemas idénticos.
* `dimension_marca_publica` — la vista, definida por `WHERE zona = 'publica'`.

**`visibilidad_marca` NO se toca.** Se congela: sus filas quedan intactas y se
le pone la nota en la descripción de la tabla. Nada de `--migrar-schema`.

Guardia de huella
-----------------
El `--matcher-version` tiene que traer el `+u-…` del universo que hay hoy en
`data/brands.alpha.yaml`. Si no calza, o no trae huella, el script se niega,
también en seco: el MERGE actualiza en su lugar las filas de ese id, y con otro
inventario de alias reescribiría las publicadas.

El MERGE es por `dimension_id`
------------------------------
Que lleva adentro `run_id`, `matcher_version`, `escenario_pesos`,
`formula_version`, `confianza_umbral`, `dimension`, `brand_id`,
`category_id` y, con una fórmula con regla de atribución y al menos una
decisión, `supresiones_version` (`atr-<n>+<sha12>`, `atribucion.Decisiones`):
cambiar las decisiones da filas nuevas y no reescribe las publicadas. Dos fórmulas, dos matchers o dos niveles de confianza conviven
sin pisarse **por aritmética**: sus ids no se pueden generar mutuamente.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.piso_ruido import Z
from segunlaia.universo_version import (
    UniversoNoCalza, exigir_universo_del_rotulo)
from scripts.dimension_alpha import calcular
from scripts.visibilidad_alpha import (
    DATASET, PROJECT, RUN_ID, agregar_matcher_version)

NOTA_CONGELAMIENTO = (
    "CONGELADA el 2026-10-02. No se escribe mas en esta tabla. Sus filas se "
    "conservan intactas (3.416: 427 marcas x 4 escenarios x 2 matchers, "
    "calculado_at entre 2026-09-25 y 2026-10-01) porque son la medicion que "
    "el panel sirvio y la vara contra la que se mide el delta. LO QUE SIGUE "
    "VIVO ESTA EN `dimension_marca` + `detalle_presencia`, que es el modelo "
    "de D54: una fila por (brand_id, dimension, escenario_pesos, "
    "category_id). Dos diferencias que hacen que los numeros NO sean "
    "comparables fila a fila: (1) la columna `presencia` de aca se llama alla "
    "`presencia_efectiva` y NO significa lo mismo -con la tabla de tramos de "
    "D49 una mencion mas alla de los mil caracteres suma 20 puntos y CERO de "
    "presencia-; (2) estas filas se calcularon sobre el corpus 1.1+1.3, que "
    "D47 partio en dos dimensiones. El puntaje de aca no es el de ninguna de "
    "las dos de alla.")


def _merge(client, bigquery, project, dataset, tabla, schema, filas, dry):
    """MERGE por `dimension_id` desde una tabla temporal cargada por API."""
    destino = f"{project}.{dataset}.{tabla}"
    cols = [c["name"] for c in schema]
    if dry:
        print(f"    [dry-run] {len(filas)} filas -> {tabla} (no se envía nada)")
        return 0
    tmp = f"{project}.{dataset}._staging_{tabla}_{dt.datetime.now(dt.timezone.utc):%Y%m%d%H%M%S}"
    job = client.load_table_from_json(
        filas, tmp,
        job_config=bigquery.LoadJobConfig(
            # El schema de la staging se DERIVA del mismo `COMPARABLE_SCHEMA`
            # que generó el DDL del destino. Dejarlo autodetectar es cómo un
            # REQUIRED se vuelve NULLABLE y un INT64 se vuelve FLOAT64 sin que
            # nada falle hasta el MERGE.
            schema=[bigquery.SchemaField.from_api_repr(f)
                    for f in IBQ._schema_api(
                        schema, IBQ.DESCRIPCIONES_COMPARABLE
                        if tabla == IBQ.TABLA_COMPARABLE
                        else IBQ.DESCRIPCIONES_DETALLE)],
            write_disposition="WRITE_TRUNCATE"))
    job.result()
    try:
        sets = ", ".join(f"T.{c} = S.{c}" for c in cols if c != "dimension_id")
        sql = (f"MERGE `{destino}` T USING `{tmp}` S "
               f"ON T.dimension_id = S.dimension_id "
               f"WHEN MATCHED THEN UPDATE SET {sets} "
               f"WHEN NOT MATCHED THEN INSERT ({', '.join(cols)}) "
               f"VALUES ({', '.join('S.' + c for c in cols)})")
        q = client.query(sql)
        q.result()
        print(f"    {tabla}: {q.num_dml_affected_rows} filas afectadas")
        return q.num_dml_affected_rows
    finally:
        client.delete_table(tmp, not_found_ok=True)


def solo_categorias(filas: list[dict], categorias) -> list[dict]:
    """Las filas de esas categorías; `None` = todas. Sirve para escribir solo
    una categoría nueva sin reescribir —con otro
    `calculado_at`— las filas ya publicadas de las demás."""
    if categorias is None:
        return filas
    pedidas = set(categorias)
    hay = {f["category_id"] for f in filas}
    if pedidas - hay:
        raise SystemExit(f"categorías sin filas: {sorted(pedidas - hay)}")
    return [f for f in filas if f["category_id"] in pedidas]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--run-id", default=RUN_ID)
    agregar_matcher_version(ap)
    ap.add_argument("--dimension", action="append", required=True,
                    help="repetible; una por dimensión a poblar")
    ap.add_argument("--confianza", required=True,
                    choices=sorted(Z) + [IBQ.SIN_MARGEN],
                    help="OBLIGATORIA: viaja adentro del dimension_id")
    ap.add_argument("--escenario", default=None, choices=sorted(PESOS.ESCENARIOS),
                    help="uno solo; por default se pueblan TODOS "
                         "los de pesos.ESCENARIOS")
    ap.add_argument("--categoria", action="append", default=None,
                    help="repetible; escribe solo las filas de esas "
                         "categorías (por defecto, todas)")
    ap.add_argument("--rubros", default=None,
                    help="csv de category_id: CALCULA solo esas categorías "
                         "(corrida capturada por etapas: solo los rubros "
                         "completos). Las categorías no preguntadas que la "
                         "corrida puntúa en uno de ellos se suman solas "
                         "(`Corrida.puntuadas_en`). A diferencia de "
                         "--categoria, que filtra después de calcular")
    ap.add_argument("--crear-tablas", action="store_true")
    ap.add_argument("--congelar-visibilidad-marca", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--escribir-autorizado-por-t0", "--escribir", action="store_true",
                    help="saca la traba. Sin esto NO se escribe.")
    args = ap.parse_args(argv)
    dry = not args.escribir_autorizado_por_t0 or args.dry_run
    CORR.exigir_bateria_del_indice(args.run_id)
    # Guardia de huella: también en seco, y antes de tocar BigQuery. El MERGE
    # actualiza en su lugar las filas del id, así que el YAML tiene que ser el
    # que produjo el `+u-…` pedido.
    try:
        exigir_universo_del_rotulo(
            args.matcher_version, CAT.cargar_universo(DATA_DIR)[0])
    except UniversoNoCalza as e:
        raise SystemExit(f"NO SE ESCRIBE NI SE SIMULA: {e}")

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)
    if dry:
        print("🔒 escritura TRABADA o --dry-run — nada de lo de abajo se envía.\n")

    if args.crear_tablas:
        print("DDL:")
        for sql in (IBQ.ddl_comparable(args.project, args.dataset),
                    IBQ.ddl_detalle(args.project, args.dataset),
                    IBQ.ddl_vista_publica(args.project, args.dataset)):
            cab = sql.splitlines()[0]
            if dry:
                print(f"  [dry-run] {cab}")
            else:
                client.query(sql).result()
                print(f"  OK {cab}")

    rubros = (None if args.rubros is None else
              sorted({c.strip() for c in args.rubros.split(",") if c.strip()}))
    if rubros is not None:
        print(f"rubros: {len(rubros)} · {', '.join(rubros)}")
    escenarios = [args.escenario] if args.escenario else sorted(PESOS.ESCENARIOS)
    total_c = total_d = 0
    for clave in args.dimension:
        d = DIM.por_clave(clave)
        comp, det = [], []
        for esc in escenarios:
            a = argparse.Namespace(project=args.project, dataset=args.dataset,
                                   run_id=args.run_id,
                                   matcher_version=args.matcher_version,
                                   confianza=args.confianza,
                                   rubros=rubros)
            r = calcular(client, a, clave, esc)
            comp += r["filas"]; det += r["detalle"]
            if esc == escenarios[0]:
                dec = r["decisiones"]
                print(f"\nD{d.numero} {d.nombre} · "
                      f"decisiones {dec.version if dec is not None else '—'} · "
                      f"{r['n_resp']} respuestas · "
                      + ("puesto estricto, sin margen" if r["glob"] is None
                         else f"σ {r['glob']:.2f} · umbral {args.confianza}% "
                              f"global {Z[args.confianza]*r['glob']:.2f}"))
            # La huella depende del escenario (los pesos van adentro): una
            # versión por escenario, con su nombre. Una sola línea con la del
            # primero se leía como «la» versión y no es la que fija el panel.
            print(f"  escenario {esc} · {r['formula'].version}")
        # El dimension_id se cruza con el detalle por posición: mismo filtro.
        ids = {x["dimension_id"] for x in solo_categorias(comp, args.categoria)}
        comp = [x for x in comp if x["dimension_id"] in ids]
        det = [x for x in det if x["dimension_id"] in ids]
        # El grano es el PAR (categoría, marca), no la marca: una marca en
        # dos categorías tiene dos filas por escenario.
        pares = len({(x['category_id'], x['brand_id']) for x in comp})
        marcas = len({x['brand_id'] for x in comp})
        print(f"  esperado por grano: {pares} pares (categoría, marca) de "
              f"{marcas} marcas × {len(escenarios)} escenarios = "
              f"{pares*len(escenarios)} · generadas {len(comp)}")
        assert len(comp) == len(det) == pares * len(escenarios)
        assert len({x['dimension_id'] for x in comp}) == len(comp)
        total_c += _merge(client, bigquery, args.project, args.dataset,
                          IBQ.TABLA_COMPARABLE, IBQ.COMPARABLE_SCHEMA, comp, dry)
        total_d += _merge(client, bigquery, args.project, args.dataset,
                          IBQ.TABLA_DETALLE, IBQ.DETALLE_SCHEMA, det, dry)

    if args.congelar_visibilidad_marca:
        sql = (f"ALTER TABLE `{args.project}.{args.dataset}.visibilidad_marca` "
               f"SET OPTIONS(description={IBQ._lit(NOTA_CONGELAMIENTO)})")
        if dry:
            print("\n  [dry-run] nota de congelamiento en visibilidad_marca")
        else:
            client.query(sql).result()
            print("\n  OK nota de congelamiento en visibilidad_marca "
                  "(SOLO la descripción; ninguna fila se toca)")
    print(f"\ntotal: {total_c} comparables · {total_d} de detalle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
