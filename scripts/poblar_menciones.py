#!/usr/bin/env python
"""Puebla `segunlaia.menciones` con `metodo='alias'` (C10).

Gasto cero: no llama a ninguna API de pago. Solo lee `raw_responses` y
escribe `menciones`.

Reanudable e idempotente. Recorre las respuestas ordenadas por `response_id`
Retoma por **anti-join** contra `menciones`: procesa lo que todavía no tiene
filas para esta `matcher_version`. Relanzarlo es siempre seguro y siempre
barato.

El rótulo del anti-join es el COMPUESTO (`alias-v4+u-…`), igual que el que se
escribe. Es lo que hace que un universo nuevo reprocese todo en vez de dar
por hechas las respuestas de un inventario viejo: con el rótulo de config
pelado, cambiar el YAML habría saltado las 46.626 ya escritas y puesto las
~250 restantes con alias nuevos bajo la misma etiqueta.

ANTES DE UN REPOBLADO: PASAR LA HUELLA QUE SE ESPERA
----------------------------------------------------
Derivar la huella cierra «rótulo nuevo, universo viejo»: el rótulo sale del
YAML que se cargó, así que no hay forma de escribir `+u-<nuevo>` leyendo el
inventario viejo. Lo que NO cierra solo es el error del operador: correr
sobre un árbol que todavía no tiene el universo que uno cree, y escribir
140.000 filas con la etiqueta correcta del árbol equivocado.

Para eso la huella esperada **se escribe en la línea de comandos**:

    python -m scripts.poblar_menciones --matcher-version alias-v4+u-<esperada>

El job levanta si el universo cargado no es ese, antes de escribir una sola
fila. Correr sin la huella (`--matcher-version alias-v4`) es legítimo y
deriva la del árbol, pero entonces **nadie verificó nada**: el valor va al
log y recién ahí se mira. Para un repoblado, escribirla es obligatorio — y
la esperada se saca corriendo `huella_universo` contra el árbol, nunca
copiándola de un mensaje: cambió cuatro veces en un día.

    python -m scripts.poblar_menciones --dry-run --limite 200
    python -m scripts.poblar_menciones --run-id alpha-v1-20260919
    python -m scripts.poblar_menciones --run-id todas
    python -m scripts.poblar_menciones --crear-tabla

`--run-id todas` barre las 9 corridas registradas en
`segunlaia/scoring/corridas.py`, incluidas las técnicas: el matcher es gasto
cero y el texto ya está pagado. **Tener menciones no es poder rankear** — qué
corrida admite qué métrica lo decide ese registro, no este script.
"""
from __future__ import annotations

import argparse
import sys
import time

from scripts import _destino
from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring.menciones import (
    MATCHER_VERSION, ConfigMatcher, MatcherAlias, config_de_version,
    rotulo_de_version, universo_de_version, version_de_config,
)
from segunlaia.universo_version import describir_universo

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", default=PROJECT)
    p.add_argument("--dataset", default=DATASET)
    p.add_argument("--run-id", default=RUN_ID,
                   help="una corrida, o 'todas' para barrer las registradas")
    p.add_argument("--matcher-version", default=MATCHER_VERSION)
    p.add_argument("--nivel", default=None, choices=["brand", "category"],
                   help="restringe a un nivel; por default barre los dos")
    p.add_argument("--lote", type=int, default=2000,
                   help="respuestas por MERGE")
    p.add_argument("--limite", type=int, default=None)
    p.add_argument("--crear-tabla", action="store_true")
    p.add_argument("--dry-run", action="store_true",
                   help="matchea y cuenta, no escribe nada")
    p.add_argument("--sin-reglas-ambiguas", action="store_true",
                   help="desactiva R1/R2 — solo para comparar versiones. "
                        "Rotula las filas 'exp:…', NUNCA 'alias-v*'")
    return p.parse_args(argv)


def construir_matcher(args, brands) -> MatcherAlias:
    """Matcher y **rótulo**, los dos de la misma fuente.

    El rótulo que termina en las filas sale de la config, no de
    `--matcher-version` por su cuenta. Las dos vías por las que antes podían
    divergir quedan cerradas acá:

    * `--matcher-version alias-v4` prende R1 refinada **sola**, porque la
      config vive en `CONFIGS`. Antes el flag era un parámetro aparte y
      nadie lo pasaba: el job habría escrito 140.000 filas rotuladas `v4`
      con R1 vieja, y el delta no habría medido nada.
    * `--sin-reglas-ambiguas` **se lleva el rótulo puesto**: apaga R1/R2 y la
      config resultante no es ninguna versión publicada, así que
      `version_de_config` la rotula `exp:sinr1+sinr2`. Antes esas filas
      podían entrar a la tabla rotuladas como la versión vigente.

    Y la tercera, que es la que cierra esta vuelta: **la huella del universo
    no se pasa, se deriva** de `brands` adentro de `MatcherAlias`. Lo que sí
    viaja es la huella *pedida* en `--matcher-version`, si se escribió una,
    para que el matcher la contraste contra el universo que cargó y levante
    si no es el mismo. Sin eso, pedir `alias-v4+u-<viejo>` contra un YAML
    nuevo habría escrito en silencio bajo la huella nueva — «pedí X, salió
    Y», que es la misma familia de defecto un nivel más arriba.
    """
    config = config_de_version(args.matcher_version)
    huella_pedida = universo_de_version(args.matcher_version)
    if args.sin_reglas_ambiguas:
        config = ConfigMatcher(aplicar_r1=False, aplicar_r2=False,
                               r1_refinada=config.r1_refinada,
                               enmascarar_ruido=config.enmascarar_ruido,
                               suprimir_solapes=config.suprimir_solapes,
                               alias_por_categoria=config.alias_por_categoria)
    pedido = version_de_config(config, huella_pedida)
    return MatcherAlias(brands, pedido, config=config)


def barrer_corrida(args, client, matcher, bigquery, run_id) -> MBQ.Progreso:
    """Barre UNA corrida de punta a punta. Devuelve su progreso."""
    sql = MBQ.respuestas_sql(args.project, args.dataset, run_id,
                             args.nivel, args.limite,
                             con_ruido=matcher.config.enmascarar_ruido,
                             con_categoria=matcher.config.alias_por_categoria,
                             con_crudo=matcher.config.ai_mode_fuentes)
    params = [
        bigquery.ScalarQueryParameter("run_id", "STRING", run_id),
        # El rótulo del matcher, NO `args.matcher_version`: si el anti-join
        # mirara el pedido y las filas salieran con el derivado, el job
        # reprocesaría todo cada vez y nunca convergería.
        bigquery.ScalarQueryParameter("matcher_version", "STRING",
                                      matcher.matcher_version),
    ]
    if args.nivel:
        params.append(bigquery.ScalarQueryParameter("nivel", "STRING", args.nivel))

    # Solo alias-v6 escribe `dudosa_por`; con el resto el MERGE es el de siempre.
    con_dudosa = (matcher.config.suprimir_solapes
                  or matcher.config.alias_por_categoria)
    t0 = time.time()
    prog = MBQ.Progreso()
    lote: list[dict] = []
    filas = client.query(
        sql, job_config=bigquery.QueryJobConfig(query_parameters=params)).result()

    def volcar():
        nonlocal lote
        if not lote:
            return
        if args.dry_run:
            print(f"  [dry-run] {len(lote)} filas listas, no se escriben")
        else:
            # Solo alias-v6 pasa `con_dudosa`: la llamada de v4/v5 no cambia.
            extra = {"con_dudosa": True} if con_dudosa else {}
            prog.insertadas += MBQ.escribir(client, args.project, args.dataset,
                                            lote, **extra)
        lote = []

    for r in filas:
        menciones = matcher.menciones(
            r.response_id, r.run_id, r.answer_text,
            **MBQ.argumentos_de_ruido(matcher.config, r),
            **MBQ.argumentos_de_categoria(matcher, r))
        lote.extend(MBQ.filas_de_respuesta(menciones, con_dudosa))
        prog.respuestas += 1
        prog.menciones += len(menciones)
        if prog.respuestas % args.lote == 0:
            volcar()
            print(f"  {prog.respuestas} respuestas · {prog.menciones} menciones "
                  f"· {prog.insertadas} insertadas · {time.time()-t0:.0f}s",
                  flush=True)
    volcar()
    print(f"  LISTO · {prog.respuestas} respuestas · {prog.menciones} menciones "
          f"· {prog.insertadas} insertadas · {time.time()-t0:.0f}s")
    return prog


def main(argv=None) -> int:
    args = parse_args(argv)
    from google.cloud import bigquery

    # El matcher se construye ANTES del cliente a propósito: si se pidió una
    # huella y el árbol tiene otra, la compuerta cierra en Python puro, sin
    # haber tocado BigQuery.
    brands = load_alpha_brands(DATA_DIR / "brands.alpha.yaml")
    matcher = construir_matcher(args, brands)
    client = bigquery.Client(project=args.project)
    # `describir_universo` y no solo la huella: un hash suelto en un log no se
    # puede auditar, y estos conteos permiten reconstruir contra qué YAML
    # corrió el repoblado. El valor NO está escrito en ninguna parte del
    # código — se calcula acá, contra el árbol real, cada vez.
    u = describir_universo(brands)
    print(f"universo: {u['marcas']} marcas · {u['alias']} alias · "
          f"{u['categorias']} categorías · {u['universo_version']}")
    print(f"matcher_version={matcher.matcher_version} · {matcher.config}")
    if rotulo_de_version(matcher.matcher_version) != rotulo_de_version(
            args.matcher_version):
        print(f"OJO: se pidió {args.matcher_version!r} y las filas salen "
              f"rotuladas {matcher.matcher_version!r} — manda la config.")
    if universo_de_version(args.matcher_version) is None:
        print(f"la huella no se pidió, se derivó del YAML cargado: "
              f"{matcher.universo_version}")

    if args.crear_tabla:
        ddl = MBQ.create_table_sql(args.project, args.dataset)
        print(ddl)
        if args.dry_run:
            print("[dry-run] no se creó la tabla")
        else:
            client.query(ddl).result()
            print("tabla lista")

    corridas = sorted(CORR.CORRIDAS) if args.run_id == "todas" else [args.run_id]
    if len(corridas) > 1:
        print(f"\nbarriendo {len(corridas)} corridas registradas")

    total = MBQ.Progreso()
    resumen = []
    for run_id in corridas:
        c = CORR.registradas().get(run_id)
        etiqueta = "" if c is None else f"  [{c.tipo} · {c.bateria}]"
        print(f"\n=== {run_id}{etiqueta} ===")
        prog = barrer_corrida(args, client, matcher, bigquery, run_id)
        total.respuestas += prog.respuestas
        total.menciones += prog.menciones
        total.insertadas += prog.insertadas
        resumen.append((run_id, prog))

    if len(corridas) > 1:
        print(f"\n{'run_id':30}{'respuestas':>12}{'menciones':>12}{'insertadas':>12}")
        for run_id, p in resumen:
            print(f"{run_id[:29]:30}{p.respuestas:12}{p.menciones:12}{p.insertadas:12}")
        print(f"{'TOTAL':30}{total.respuestas:12}{total.menciones:12}"
              f"{total.insertadas:12}")
    if total.respuestas:
        print(f"\n{total.menciones/total.respuestas:.2f} menciones por respuesta")
    return 0


if __name__ == "__main__":
    sys.exit(main())
