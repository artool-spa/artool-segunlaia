"""Aplica la vista `fuentes` generada por `segunlaia.vista_fuentes.ddl`.

SECO por omisión: valida el DDL nuevo con `dry_run` (sin costo, sin crear
nada), muestra el diff contra la definición VIVA de la vista y cuenta, con una
consulta de solo lectura, cuántas filas cambiarían `url_final`, `dominio_real`
o `estado_resolucion` (vista viva contra el SELECT nuevo, fila a fila). No
escribe nada.

Con `--ejecutar`:
1. guarda la definición vigente en `--respaldo` (un `.sql` que la restaura con
   sus descripciones, y un `.json` con lo leído de BigQuery), y
2. corre el `CREATE OR REPLACE VIEW`.

Para volver atrás: `bq query --use_legacy_sql=false < <respaldo>.sql`.

Uso (proyecto y dataset del entorno, sin omisión):
  BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.aplicar_vista_fuentes \\
      --respaldo <dir> [--ejecutar]
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from segunlaia import vista_fuentes as V  # noqa: E402
from scripts import _destino  # noqa: E402


def select_de(ddl: str) -> str:
    """El SELECT de un `CREATE OR REPLACE VIEW … AS <select>`."""
    return ddl[ddl.index("\nAS\n") + 4:].strip()


def _texto(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def ddl_de_respaldo(project: str, dataset: str, view_query: str,
                    descripcion: str | None, columnas: list[tuple[str, str | None]]) -> str:
    """Un `CREATE OR REPLACE VIEW` que restaura la vista tal como está."""
    cols = ",\n  ".join(
        f'{n} OPTIONS(description="{_texto(d)}")' if d else n for n, d in columnas)
    opciones = f'\nOPTIONS(description="{_texto(descripcion)}")' if descripcion else ""
    return (f"CREATE OR REPLACE VIEW `{project}.{dataset}.{V.VISTA}`\n(\n  {cols}\n)"
            f"{opciones}\nAS\n{view_query.strip()}\n")


def sql_impacto(project: str, dataset: str, nuevo_select: str) -> str:
    """Filas cuya url_final, dominio_real o estado cambian, por plataforma.

    La vista no tiene clave: se empareja por (response_id, position,
    url_original) con su orden de aparición, lo que también hace visible
    un cambio en la cantidad de filas (`solo_antes`/`solo_despues`)."""
    clave = "response_id, position, url_original"
    return f"""
WITH antes AS (
  SELECT platform, {clave}, url_final, dominio_real, estado_resolucion,
         ROW_NUMBER() OVER (PARTITION BY {clave} ORDER BY url_final, dominio_real) AS k
  FROM `{project}.{dataset}.{V.VISTA}`
), despues AS (
  SELECT platform, {clave}, url_final, dominio_real, estado_resolucion,
         ROW_NUMBER() OVER (PARTITION BY {clave} ORDER BY url_final, dominio_real) AS k
  FROM ({nuevo_select})
)
SELECT COALESCE(a.platform, d.platform) AS platform,
       COUNTIF(a.k IS NULL) AS solo_despues,
       COUNTIF(d.k IS NULL) AS solo_antes,
       COUNTIF(a.k IS NOT NULL AND d.k IS NOT NULL
               AND a.dominio_real IS DISTINCT FROM d.dominio_real) AS cambia_dominio,
       COUNTIF(a.k IS NOT NULL AND d.k IS NOT NULL
               AND a.url_final IS DISTINCT FROM d.url_final) AS cambia_url,
       COUNTIF(a.k IS NOT NULL AND d.k IS NOT NULL
               AND a.estado_resolucion IS DISTINCT FROM d.estado_resolucion) AS cambia_estado
FROM antes a FULL JOIN despues d USING (response_id, position, url_original, k)
GROUP BY 1 ORDER BY 1
""".strip()


def correr(client, project: str, dataset: str, *, respaldo: str | None,
           ejecutar: bool, sello: str | None = None, salida=print,
           dry_run_config=None) -> dict:
    ddl = V.ddl(project, dataset)
    nuevo = select_de(ddl)
    vista = client.get_table(f"{project}.{dataset}.{V.VISTA}")
    vivo = (vista.view_query or "").strip()
    if dry_run_config is not None:
        client.query(ddl, job_config=dry_run_config)  # un DDL inválido lanza acá
        salida(f"DDL validado con dry_run: {project}.{dataset}.{V.VISTA}")
    diff = list(difflib.unified_diff(vivo.splitlines(), nuevo.splitlines(),
                                     "vista viva", "generada", lineterm="", n=1))
    salida("\n".join(diff) if diff else "sin diferencias con la vista viva")
    impacto = [dict(f) for f in client.query(sql_impacto(project, dataset, nuevo)).result()]
    for f in impacto:
        if any(v for k, v in f.items() if k != "platform"):
            salida(f"  {f}")
    salida(f"filas que cambian (todas las plataformas y corridas): "
           f"{sum(f['cambia_dominio'] for f in impacto)} de dominio_real, "
           f"{sum(f['cambia_url'] for f in impacto)} de url_final, "
           f"{sum(f['solo_antes'] + f['solo_despues'] for f in impacto)} aparecen/desaparecen")
    plan = {"diff": bool(diff), "impacto": impacto, "respaldo": None, "aplicada": False}
    if not ejecutar:
        salida("SECO: no se escribió nada. Para aplicar, --ejecutar.")
        return plan
    if not respaldo:
        raise SystemExit("--ejecutar exige --respaldo <dir>")
    sello = sello or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M")
    os.makedirs(respaldo, exist_ok=True)
    base = os.path.join(respaldo, f"vista_fuentes_{sello}")
    columnas = [(c.name, c.description) for c in vista.schema]
    with open(base + ".sql", "w", encoding="utf-8") as f:
        f.write(ddl_de_respaldo(project, dataset, vivo, vista.description, columnas))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump({"view_query": vivo, "description": vista.description,
                   "columnas": columnas}, f, ensure_ascii=False, indent=1)
    plan["respaldo"] = base + ".sql"
    salida(f"respaldo: {base}.sql (restaura con bq query --use_legacy_sql=false < {base}.sql)")
    client.query(ddl).result()
    plan["aplicada"] = True
    salida(f"aplicada: {project}.{dataset}.{V.VISTA}")
    return plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--respaldo", default=None, help="directorio del respaldo de la definición")
    ap.add_argument("--ejecutar", action="store_true")
    a = ap.parse_args(argv)
    project, dataset = _destino.destino()
    from google.cloud import bigquery
    client = bigquery.Client(project=project)
    correr(client, project, dataset, respaldo=a.respaldo, ejecutar=a.ejecutar,
           dry_run_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
