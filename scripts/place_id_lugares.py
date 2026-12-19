"""Llena `lugares_place_id`: el `place_id` de Google de cada lugar de las fichas
de Google AI Mode, para pedir su foto a Google Places (`segunlaia/api/panel/fotos_lugares.py`).

El `place_id` es lo único de Places que los términos permiten guardar sin
plazo (https://developers.google.com/maps/documentation/places/web-service/policies).
Las fichas traen `local_result.data_cid` (el id hexadecimal de Maps) y no
`place_id`: se obtiene con la búsqueda Maps de SerpApi
(`scripts/lugares_ai_mode.py consultar`, 1 crédito de búsqueda por lugar),
salvo los que ya están en `data/lugares_ai_mode.alpha.yaml`, que no se pagan
de nuevo.

**Seco por omisión.** Cada paso que gasta o escribe exige `--ejecutar`, y lo
corre el operador:

    BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python -m scripts.place_id_lugares ddl [--ejecutar]
    … extraer   --dir DIR [--run-id beta-v1-20261119]   # solo lectura
    … consultar --dir DIR --tope 100 [--ejecutar]         # gasta créditos de SerpApi
    … cargar    --dir DIR [--ejecutar]                    # MERGE en BigQuery

`DIR` debe ser durable (no el scratchpad): guarda cada respuesta pagada.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

from scripts import _destino
from scripts import lugares_ai_mode as S

PROYECTO, DATASET = _destino.destino()
TABLA = "lugares_place_id"
RUN_ID = "beta-v1-20261119"
PLATAFORMA = "google_ai_mode"
_DATA_CID = re.compile(r"0x[0-9a-f]{1,16}:0x[0-9a-f]{1,16}")
YAML_ALPHA = Path(__file__).resolve().parents[1] / "data" / "lugares_ai_mode.alpha.yaml"


def ddl(proyecto: str = PROYECTO, dataset: str = DATASET) -> str:
    return f"""CREATE TABLE IF NOT EXISTS `{proyecto}.{dataset}.{TABLA}` (
  data_cid STRING NOT NULL OPTIONS(description="Id de Maps del lugar, como lo trae local_result.data_cid de Google AI Mode: 0x…:0x…"),
  place_id STRING OPTIONS(description="place_id de Google (Places API). NULL si Maps no devolvió el lugar"),
  motivo STRING OPTIONS(description="Por qué no hay place_id, si no lo hay"),
  fuente STRING NOT NULL OPTIONS(description="serpapi_google_maps o lugares_ai_mode.alpha.yaml"),
  consultado DATE OPTIONS(description="Día en que se consultó a Maps"),
  cargado TIMESTAMP NOT NULL OPTIONS(description="Cuándo se cargó la fila")
)
OPTIONS(description="data_cid → place_id de los lugares de las fichas de Google AI Mode. Lo llena scripts/place_id_lugares.py; lo lee el panel para pedir la foto a Google Places (fotos_lugares.py). Solo el place_id: los términos de Places no permiten guardar fotos ni otros datos.")"""


# ------------------------------------------------------------------ extraer

def data_cids(o) -> list[str]:
    """Los `local_result.data_cid` válidos de un crudo, a cualquier profundidad."""
    out: list[str] = []
    if isinstance(o, dict):
        lr = o.get("local_result")
        if isinstance(lr, dict):
            cid = (lr.get("data_cid") or "").lower()
            if _DATA_CID.fullmatch(cid):
                out.append(cid)
        for v in o.values():
            out.extend(data_cids(v))
    elif isinstance(o, list):
        for v in o:
            out.extend(data_cids(v))
    return out


def extraer(dir_: Path, run_id: str) -> None:
    from google.cloud import bigquery
    sql = f"""
      SELECT response_id, TO_JSON_STRING(raw_item) AS raw_item
      FROM `{PROYECTO}.{DATASET}.raw_responses`
      WHERE run_id = @run AND platform = @plataforma
        AND STRPOS(TO_JSON_STRING(raw_item), 'data_cid') > 0"""
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run", "STRING", run_id),
        bigquery.ScalarQueryParameter("plataforma", "STRING", PLATAFORMA)])
    fichas = 0
    unicos: set[str] = set()
    for r in bigquery.Client(project=PROYECTO).query(sql, job_config=cfg).result():
        cids = data_cids(S._como_dict(r["raw_item"]))
        fichas += len(cids)
        unicos.update(cids)
    (dir_ / "data_cids.json").write_text(json.dumps(sorted(unicos), indent=1))
    print(f"run_id={run_id}: {fichas} fichas de lugar con data_cid, {len(unicos)} lugares distintos")


# ------------------------------------------------------------------ consultar

def del_yaml_alpha(ruta: Path = YAML_ALPHA) -> dict[str, dict]:
    """Las entradas con `place_id` que ya se pagaron para la corrida alpha."""
    import yaml
    datos = yaml.safe_load(ruta.read_text()) or {}
    return {k.lower(): v for k, v in datos.items() if isinstance(v, dict) and v.get("place_id")}


def pendientes(dir_: Path, conocidos: dict) -> list[str]:
    cids = json.loads((dir_ / "data_cids.json").read_text())
    return [c for c in cids if c not in conocidos and not S.archivo_crudo(dir_, c).exists()]


def consultar(dir_: Path, tope: int, ejecutar: bool) -> None:
    conocidos = del_yaml_alpha()
    falta = pendientes(dir_, conocidos)
    print(f"lugares sin place_id ni consulta guardada: {len(falta)};"
          f" costo: {len(falta)} créditos de búsqueda de SerpApi; tope {tope}")
    if not ejecutar:
        print("--seco: no se consultó nada (agrega --ejecutar)")
        return
    # `S.consultar` lee `tarjetas.json` y salta lo que ya tiene crudo.
    (dir_ / "tarjetas.json").write_text(json.dumps([{"data_id": c} for c in falta]))
    S.consultar(dir_, tope)


# ------------------------------------------------------------------ cargar

def filas(dir_: Path, conocidos: dict, cargado: str) -> list[dict]:
    out = []
    for c in json.loads((dir_ / "data_cids.json").read_text()):
        if c in conocidos:
            out.append({"data_cid": c, "place_id": conocidos[c]["place_id"], "motivo": None,
                        "fuente": "lugares_ai_mode.alpha.yaml",
                        "consultado": str(conocidos[c].get("consultado") or "") or None,
                        "cargado": cargado})
            continue
        p = S.archivo_crudo(dir_, c)
        if not p.exists():
            continue
        r = json.loads(p.read_text())
        creado = (r.get("search_metadata") or {}).get("created_at", "")
        e = S.entrada_de(c, r, creado[:10] or None)
        out.append({"data_cid": c, "place_id": e.get("place_id") if e.get("nombre") else None,
                    "motivo": e.get("motivo"), "fuente": "serpapi_google_maps",
                    "consultado": e.get("consultado"), "cargado": cargado})
    return out


MERGE = """MERGE `{t}` T
USING (SELECT * FROM UNNEST(@filas)) S
ON T.data_cid = S.data_cid
WHEN MATCHED THEN UPDATE SET place_id = S.place_id, motivo = S.motivo, fuente = S.fuente,
  consultado = SAFE_CAST(S.consultado AS DATE), cargado = TIMESTAMP(S.cargado)
WHEN NOT MATCHED THEN INSERT (data_cid, place_id, motivo, fuente, consultado, cargado)
  VALUES (S.data_cid, S.place_id, S.motivo, S.fuente, SAFE_CAST(S.consultado AS DATE), TIMESTAMP(S.cargado))"""


def cargar(dir_: Path, ejecutar: bool) -> None:
    from google.cloud import bigquery
    ahora = dt.datetime.now(dt.timezone.utc).isoformat()
    fs = filas(dir_, del_yaml_alpha(), ahora)
    con = sum(1 for f in fs if f["place_id"])
    total = len(json.loads((dir_ / "data_cids.json").read_text()))
    print(f"{len(fs)} filas ({con} con place_id); {total - len(fs)} lugares sin consultar")
    campos = ("data_cid", "place_id", "motivo", "fuente", "consultado", "cargado")
    param = bigquery.ArrayQueryParameter("filas", "STRUCT", [
        bigquery.StructQueryParameter(None, *(
            bigquery.ScalarQueryParameter(k, "STRING", f[k]) for k in campos)) for f in fs])
    cli = bigquery.Client(project=PROYECTO)
    sql = MERGE.format(t=f"{PROYECTO}.{DATASET}.{TABLA}")
    cfg = bigquery.QueryJobConfig(query_parameters=[param], dry_run=not ejecutar)
    job = cli.query(sql, job_config=cfg)
    if not ejecutar:
        print("--seco: MERGE validado en dry_run, no se escribió nada (agrega --ejecutar)")
        return
    job.result()
    print(f"MERGE aplicado: {job.num_dml_affected_rows} filas")


def correr_ddl(ejecutar: bool) -> None:
    from google.cloud import bigquery
    sql = ddl()
    print(sql)
    cli = bigquery.Client(project=PROYECTO)
    cli.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True)).result()
    print("-- validado por BigQuery en modo dry_run (no cambia nada)")
    if not ejecutar:
        print("--seco: no se creó nada (agrega --ejecutar)")
        return
    cli.query(sql).result()
    print("aplicada")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["ddl", "extraer", "consultar", "cargar"])
    ap.add_argument("--dir", type=Path, help="directorio durable de trabajo")
    ap.add_argument("--run-id", default=RUN_ID)
    ap.add_argument("--tope", type=int, default=100, help="máximo de búsquedas pagadas")
    ap.add_argument("--ejecutar", action="store_true", help="gasta o escribe (sin esto, seco)")
    a = ap.parse_args(argv)
    if a.paso == "ddl":
        correr_ddl(a.ejecutar)
        return
    if a.dir is None:
        ap.error("--dir es obligatorio")
    a.dir.mkdir(parents=True, exist_ok=True)
    if a.paso == "extraer":
        extraer(a.dir, a.run_id)
    elif a.paso == "consultar":
        consultar(a.dir, a.tope, a.ejecutar)
    else:
        cargar(a.dir, a.ejecutar)


if __name__ == "__main__":
    sys.exit(main())
