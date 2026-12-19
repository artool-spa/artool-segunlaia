"""Resuelve los redirectores de fuente pendientes y los guarda en `urls_resueltas`.

Es la jornada de `segunlaia.redirectores.resolver_jornada` con una puerta de
línea de comandos. El job `captura` ya la corre solo al cerrar cada
ejecución (`RESOLVER_CITAS=off` lo apaga); este script cubre lo que quedó
pendiente (corte por tiempo, proceso muerto) y las corridas anteriores. Lo
pendiente queda en `pendiente` (sin `url_final` ni `dominio_real` en la vista
`fuentes`). Los redirectores de Gemini caducan: se corre pronto.

SECO por defecto: cuenta los pendientes por prefijo, estima el tiempo y no
pide nada a la red ni escribe. Con `--ejecutar`:

1. respalda `urls_resueltas` si tiene filas (`CREATE TABLE … COPY`), y
2. resuelve y escribe por lotes (append-only, idempotente: lo terminal no se
   vuelve a pedir; ver `redirectores.sql_pendientes`).

Cada redirector recibe UNA petición sin seguir la redirección (HEAD para
Gemini, GET para `google.com/goto`), nunca al sitio citado.

Uso (proyecto y dataset del entorno, sin omisión):
  BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.resolver_urls
  BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.resolver_urls --ejecutar
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from segunlaia import redirectores as R  # noqa: E402
from scripts import _destino  # noqa: E402

#: Segundos por petición medidos el 2026-11-19 sobre 8 redirectores de
#: `beta-v1-20261119` (HEAD sin seguir: 0,81 a 1,12 s). Solo para estimar.
SEGUNDOS_POR_URL = 1.0


def sql_pendientes_por_prefijo(project: str, dataset: str,
                               incluir_opcionales: bool) -> str:
    """Los pendientes de `sql_pendientes`, contados por prefijo."""
    casos = " ".join(f"WHEN STARTS_WITH(url, '{r.prefijo}') THEN '{r.superficie}'"
                     for r in R.REDIRECTORES)
    return (f"SELECT CASE {casos} ELSE 'otro' END AS superficie, COUNT(*) AS n\n"
            f"FROM ({R.sql_pendientes(project, dataset, incluir_opcionales=incluir_opcionales)})\n"
            "GROUP BY 1 ORDER BY 1")


def tabla_existe(client, project: str, dataset: str) -> bool:
    filas = client.query(
        f"SELECT COUNT(*) AS n FROM `{project}.{dataset}.INFORMATION_SCHEMA.TABLES` "
        f"WHERE table_name = '{R.TABLA_RESUELTAS}'").result()
    return next(iter(filas))["n"] > 0


def filas_en_tabla(client, project: str, dataset: str) -> int:
    filas = client.query(
        f"SELECT COUNT(*) AS n FROM `{project}.{dataset}.{R.TABLA_RESUELTAS}`").result()
    return next(iter(filas))["n"]


def sql_respaldo(project: str, dataset: str, sello: str) -> tuple[str, str]:
    destino = f"respaldo_{R.TABLA_RESUELTAS}_{sello}"
    return destino, (f"CREATE TABLE `{project}.{dataset}.{destino}` "
                     f"COPY `{project}.{dataset}.{R.TABLA_RESUELTAS}`")


def correr(client, project: str, dataset: str, *, ejecutar: bool,
           incluir_opcionales: bool = False, hilos: int = 12,
           limite: int | None = None, abrir=None, sello: str | None = None,
           salida=print) -> dict:
    """El plan (siempre) y, con `ejecutar`, el respaldo y la jornada."""
    existe = tabla_existe(client, project, dataset)
    previas = filas_en_tabla(client, project, dataset) if existe else 0
    salida(f"{project}.{dataset}.{R.TABLA_RESUELTAS}: "
           f"{'existe' if existe else 'NO existe'}, {previas} filas")
    if existe:
        pendientes = {f["superficie"]: f["n"] for f in client.query(
            sql_pendientes_por_prefijo(project, dataset, incluir_opcionales)).result()}
    else:
        # Sin tabla no hay anti-join posible: se cuentan sobre raw_responses
        # con una tabla vacía equivalente (la crea `resolver_jornada`).
        pendientes = {f["superficie"]: f["n"] for f in client.query(
            sql_pendientes_por_prefijo(project, dataset, incluir_opcionales)
            .replace(f"`{project}.{dataset}.{R.TABLA_RESUELTAS}`",
                     "(SELECT CAST(NULL AS STRING) AS url_redirectora, "
                     "CAST(NULL AS STRING) AS estado LIMIT 0)")).result()}
    total = sum(pendientes.values())
    for sup, n in sorted(pendientes.items()):
        salida(f"  pendientes {sup}: {n} URLs distintas")
    salida(f"  total {total} URLs; estimado {total * SEGUNDOS_POR_URL / max(hilos, 1) / 60:.1f} "
           f"min con {hilos} hilos; costo de red: una petición por URL, sin seguirla")
    plan = {"existe": existe, "previas": previas, "pendientes": pendientes,
            "respaldo": None, "conteo": {}}
    if not ejecutar:
        salida("SECO: no se pidió nada a la red ni se escribió. Para ejecutar, --ejecutar.")
        return plan
    if previas:
        sello = sello or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M")
        destino, sql = sql_respaldo(project, dataset, sello)
        client.query(sql).result()
        plan["respaldo"] = destino
        salida(f"respaldo: {project}.{dataset}.{destino}")
    plan["conteo"] = R.resolver_jornada(
        client, project, dataset, limite=limite, abrir=abrir, hilos=hilos,
        incluir_opcionales=incluir_opcionales)
    salida(f"resueltas por estado: {plan['conteo']}")
    return plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ejecutar", action="store_true",
                    help="pide a la red y escribe (por omisión, seco)")
    ap.add_argument("--incluir-goto", action="store_true",
                    help="resuelve también google.com/goto (opcional, apagado por omisión)")
    ap.add_argument("--hilos", type=int, default=12)
    ap.add_argument("--limite", type=int, default=None,
                    help="tope de URLs en esta pasada (lote de prueba)")
    a = ap.parse_args(argv)
    project, dataset = _destino.destino()
    from google.cloud import bigquery
    client = bigquery.Client(project=project)
    correr(client, project, dataset, ejecutar=a.ejecutar,
           incluir_opcionales=a.incluir_goto, hilos=a.hilos, limite=a.limite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
