"""Produce `data/lugares_ai_mode.alpha.yaml`.

Tres pasos, cada uno relee lo que dejó el anterior:

  extraer    lee de BigQuery (solo lectura) las respuestas de Google AI Mode
             de la corrida y anota cada tarjeta de lugar con su data_id.
  consultar  pide a SerpApi Google Maps UNA vez por data_id. Guarda cada
             respuesta (redactada) en `<dir>/crudo/<data_id>.json`; un
             data_id que ya tiene archivo no se vuelve a pagar.
  escribir   arma el YAML desde los crudos guardados.

La llave sale de Secret Manager (`SERPAPI_API_KEY`) y no se imprime ni se
escribe: se borra de cada respuesta antes de guardarla.

    python scripts/lugares_ai_mode.py extraer --dir DIR
    python scripts/lugares_ai_mode.py consultar --dir DIR --tope 130
    python scripts/lugares_ai_mode.py escribir --dir DIR [--salida data/…]

La consulta es `engine=google_maps&data_cid=<CID decimal>`, sin `type`: el
CID es la segunda mitad del data_id leída como entero hexadecimal. Con el
data_id hexadecimal Maps no devuelve el lugar.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from scripts import _destino
from segunlaia.lugares_ai_mode import data_id_de_enlace

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROYECTO, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"
PLATAFORMA = "google_ai_mode"
SALIDA = Path(__file__).resolve().parents[1] / "data" / "lugares_ai_mode.alpha.yaml"

#: Una tarjeta en el texto: línea que empieza con los botones y su link.
_LINEA_TARJETA = re.compile(r"(?m)^(?:Llamar)?\[Cómo llegar\]\(([^)\s]*)\)")
TEXTO_COMO_LLEGAR = "Cómo llegar"


# ------------------------------------------------------------------ extraer

def _como_dict(raw_item) -> dict:
    while isinstance(raw_item, (str, bytes)):
        raw_item = json.loads(raw_item)
    return raw_item if isinstance(raw_item, dict) else {}


def _enlaces_como_llegar(o) -> list[str]:
    """Links «Cómo llegar» de los `snippet_links` del crudo, en orden de
    lectura, en cualquier profundidad (`list` y `text_blocks` anidados)."""
    out: list[str] = []
    if isinstance(o, dict):
        for l in o.get("snippet_links") or []:
            if isinstance(l, dict) and l.get("text") == TEXTO_COMO_LLEGAR and l.get("link"):
                out.append(l["link"])
        for k in ("text_blocks", "list"):
            out.extend(_enlaces_como_llegar(o.get(k)))
    elif isinstance(o, list):
        for v in o:
            out.extend(_enlaces_como_llegar(v))
    return out


def tarjetas_de_respuesta(response_id: str, answer_text: str | None, raw_item) -> list[dict]:
    """Una fila por tarjeta. `origen = "texto"` para las líneas de tarjeta de
    `answer_text` (las que el panel dibuja), con su posición 1-based y el
    offset de la línea; `origen = "crudo"` para links «Cómo llegar» del crudo
    que no tienen línea en el texto."""
    filas = []
    # Las líneas del bloque «### References» empiezan con «[i]»: no calzan.
    for k, m in enumerate(_LINEA_TARJETA.finditer(answer_text or ""), start=1):
        filas.append({"response_id": response_id, "origen": "texto", "posicion": k,
                      "offset": m.start(), "data_id": data_id_de_enlace(m.group(1))})
    vistos = {f["data_id"] for f in filas}
    crudo = [data_id_de_enlace(u)
             for u in _enlaces_como_llegar(_como_dict(raw_item).get("text_blocks"))]
    extra = [d for d in crudo if d not in vistos]
    for k, d in enumerate(extra, start=1):
        filas.append({"response_id": response_id, "origen": "crudo", "posicion": k,
                      "offset": None, "data_id": d})
    return filas


def extraer(dir_: Path) -> None:
    from google.cloud import bigquery
    sql = f"""
      SELECT response_id, answer_text, TO_JSON_STRING(raw_item) AS raw_item
      FROM `{PROYECTO}.{DATASET}.raw_responses`
      WHERE run_id = @run AND platform = @plataforma
        AND (REGEXP_CONTAINS(answer_text, r'(?m)^(?:Llamar)?\\[Cómo llegar\\]\\(')
             OR STRPOS(TO_JSON_STRING(raw_item), 'maps/dir') > 0)
      ORDER BY response_id"""
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run", "STRING", RUN_ID),
        bigquery.ScalarQueryParameter("plataforma", "STRING", PLATAFORMA)])
    filas = []
    respuestas = 0
    for r in bigquery.Client(project=PROYECTO).query(sql, job_config=cfg).result():
        respuestas += 1
        filas.extend(tarjetas_de_respuesta(r["response_id"], r["answer_text"], r["raw_item"]))
    (dir_ / "tarjetas.json").write_text(json.dumps(filas, indent=1, ensure_ascii=False))
    texto = [f for f in filas if f["origen"] == "texto"]
    crudo = [f for f in filas if f["origen"] == "crudo"]
    print(f"run_id={RUN_ID} plataforma={PLATAFORMA}: {respuestas} respuestas leídas")
    print(f"tarjetas en el texto: {len(texto)}; con data_id {sum(1 for f in texto if f['data_id'])},"
          f" sin data_id {sum(1 for f in texto if not f['data_id'])};"
          f" respuestas con tarjetas {len({f['response_id'] for f in texto})}")
    print(f"tarjetas solo en el crudo: {len(crudo)} en {len({f['response_id'] for f in crudo})} respuestas")
    print(f"data_id únicos: {len({f['data_id'] for f in filas if f['data_id']})}")


# ------------------------------------------------------------------ consultar

def cid_de(data_id: str) -> str:
    """El CID decimal: la segunda mitad del data_id como entero."""
    return str(int(data_id.split(":")[1], 16))


def _llave() -> str:
    from google.cloud import secretmanager
    nombre = f"projects/{PROYECTO}/secrets/SERPAPI_API_KEY/versions/latest"
    cli = secretmanager.SecretManagerServiceClient()
    return cli.access_secret_version(name=nombre).payload.data.decode().strip()


def _ssl():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _pedir(endpoint: str, params: dict, llave: str) -> tuple[int, str]:
    url = (f"https://serpapi.com/{endpoint}.json?"
           + urllib.parse.urlencode({**params, "api_key": llave}))
    try:
        with urllib.request.urlopen(url, timeout=180, context=_ssl()) as r:
            cuerpo, estado = r.read().decode("utf-8"), r.status
    except urllib.error.HTTPError as e:
        cuerpo, estado = e.read().decode("utf-8"), e.code
    return estado, cuerpo.replace(llave, "***REDACTED***")


def uso_del_mes(llave: str) -> int:
    """`this_month_usage` de la cuenta. No guarda la respuesta: trae la
    llave y el correo de la cuenta."""
    _, cuerpo = _pedir("account", {}, llave)
    return json.loads(cuerpo)["this_month_usage"]


def archivo_crudo(dir_: Path, data_id: str) -> Path:
    return dir_ / "crudo" / (data_id.replace(":", "_") + ".json")


def consultar(dir_: Path, tope: int) -> None:
    filas = json.loads((dir_ / "tarjetas.json").read_text())
    unicos = sorted({f["data_id"] for f in filas if f["data_id"]})
    pendientes = [d for d in unicos if not archivo_crudo(dir_, d).exists()]
    print(f"data_id únicos {len(unicos)}; ya consultados {len(unicos) - len(pendientes)};"
          f" pendientes {len(pendientes)}; tope {tope}")
    if len(pendientes) > tope:
        sys.exit(f"se necesitan {len(pendientes)} búsquedas y el tope es {tope}: no se consulta nada")
    if not pendientes:
        return
    llave = _llave()
    antes = uso_del_mes(llave)
    print(f"this_month_usage antes: {antes}")
    (dir_ / "crudo").mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(pendientes, start=1):
        estado, cuerpo = _pedir("search", {
            "engine": "google_maps", "data_cid": cid_de(d),
            "google_domain": "google.com", "hl": "es-419", "gl": "cl"}, llave)
        if estado != 200:
            print(f"[{i}] {d}: HTTP {estado}; no se guarda, se reintenta en la próxima corrida")
            continue
        archivo_crudo(dir_, d).write_text(cuerpo)
        titulo = (json.loads(cuerpo).get("place_results") or {}).get("title")
        print(f"[{i}/{len(pendientes)}] {d}: {titulo!r}")
    despues = uso_del_mes(llave)
    print(f"this_month_usage después: {despues} (diferencia {despues - antes},"
          f" incluye las 2 lecturas de cuenta si SerpApi las cobra)")


# ------------------------------------------------------------------ escribir

def entrada_de(data_id: str, respuesta: dict, consultado: str) -> dict:
    """La entrada del YAML desde la respuesta de SerpApi."""
    pr = respuesta.get("place_results") or {}
    if pr.get("title") and pr.get("data_id", "").lower() == data_id:
        e = {"nombre": pr["title"], "place_id": pr.get("place_id"),
             "direccion": pr.get("address") or ""}
        if pr.get("website"):
            e["website"] = pr["website"]
        # `country` viene de Maps en español. La dirección no sirve: las
        # chilenas no terminan en «Chile».
        if pr.get("country"):
            e["pais"] = pr["country"]
        e["consultado"] = consultado
        return e
    if pr.get("title"):
        motivo = f"Google Maps devolvió otro lugar ({pr.get('data_id')})"
    else:
        motivo = respuesta.get("error") or "Google Maps no devolvió el lugar"
    return {"nombre": None, "motivo": motivo, "consultado": consultado}


def escribir(dir_: Path, salida: Path) -> None:
    import yaml
    filas = json.loads((dir_ / "tarjetas.json").read_text())
    unicos = sorted({f["data_id"] for f in filas if f["data_id"]})
    datos = {}
    for d in unicos:
        p = archivo_crudo(dir_, d)
        if not p.exists():
            continue
        r = json.loads(p.read_text())
        creado = (r.get("search_metadata") or {}).get("created_at", "")
        consultado = creado[:10] if creado else dt.date.today().isoformat()
        datos[d] = entrada_de(d, r, consultado)
    cabecera = (
        "# Nombre de Google Maps de cada lugar de las tarjetas de Google AI Mode de la\n"
        f"# corrida {RUN_ID}. Clave: data_id del link «Cómo llegar».\n"
        "# Solo para mostrar; no es una mención ni atribuye a una marca.\n"
        "# Lo produce `scripts/lugares_ai_mode.py`.\n")
    cuerpo = yaml.safe_dump(datos, allow_unicode=True, sort_keys=False,
                            default_flow_style=False, width=1000)
    # La clave lleva «:»; entre comillas se lee igual y se ve como en el link.
    cuerpo = re.sub(r"(?m)^(0x[0-9a-f]+:0x[0-9a-f]+):$", r'"\1":', cuerpo)
    salida.write_text(cabecera + cuerpo)
    con = sum(1 for v in datos.values() if v["nombre"])
    paises = {}
    for v in datos.values():
        paises[v.get("pais")] = paises.get(v.get("pais"), 0) + 1
    print(f"lugares por país: {paises}")
    print(f"{salida}: {len(datos)} lugares, {con} con nombre, {len(datos) - con} sin nombre;"
          f" {len(unicos) - len(datos)} data_id sin consultar")
    texto = [f for f in filas if f["origen"] == "texto"]
    nombradas = sum(1 for f in texto if f["data_id"] and (datos.get(f["data_id"]) or {}).get("nombre"))
    print(f"tarjetas del texto con nombre: {nombradas} de {len(texto)}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paso", choices=["extraer", "consultar", "escribir"])
    ap.add_argument("--dir", type=Path, required=True, help="directorio durable de trabajo")
    ap.add_argument("--tope", type=int, default=130, help="máximo de búsquedas pagadas")
    ap.add_argument("--salida", type=Path, default=SALIDA)
    a = ap.parse_args(argv)
    a.dir.mkdir(parents=True, exist_ok=True)
    if a.paso == "extraer":
        extraer(a.dir)
    elif a.paso == "consultar":
        consultar(a.dir, a.tope)
    else:
        escribir(a.dir, a.salida)


if __name__ == "__main__":
    main()
