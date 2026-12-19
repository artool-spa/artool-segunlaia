"""Resuelve los envoltorios de UNA corrida y UNA plataforma, en dos fases.

Por omisión, los `google.com/goto` de Google AI Mode (GET); con
`--plataforma gemini`, los de Vertex AI Search (HEAD, como declara su entrada
en `REDIRECTORES`).

`resolver_urls --incluir-goto` resuelve y escribe en `urls_resueltas` en el
mismo paso, con 12 hilos y sin pausa, sobre todo el dataset. Para el rezago de
`goto` eso no sirve: es un host de Google al que no queremos parecerle un
crawler, y lo resuelto tiene que quedar a salvo antes de tocar BigQuery. Por eso
este script separa la red de la escritura:

1. `pedir`: lee de BigQuery los `goto` pendientes de la corrida (solo lectura),
   pide cada uno con GET SIN seguir la redirección (solo el código y la
   `Location`; nunca el sitio citado), con pocos hilos y una pausa por pedido,
   y anota cada respuesta en `resultados.jsonl` dentro de `--dir` en el acto.
   Reanudable: lo que ya tiene un estado terminal en el archivo no se vuelve a
   pedir. Se detiene solo ante la primera señal de bloqueo (429, o un 302 que
   lleva a una página de Google en vez del sitio, como `google.com/sorry`).
2. `cargar`: lleva lo terminal de `resultados.jsonl` a `urls_resueltas`, UNA
   fila por envoltorio y solo los que la tabla aún no tiene. Seco por omisión
   (cuenta lo que insertaría); con `--ejecutar`, respalda la tabla y escribe.

Por qué una fila por envoltorio y solo terminales: la vista `fuentes` une
`urls_resueltas` sin deduplicar, así que dos filas del mismo envoltorio
duplicarían la cita en la vista. Lo transitorio (timeout, 5xx) se queda en el
archivo y se vuelve a pedir.

Uso (proyecto y dataset del entorno, sin omisión):
  BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.resolver_goto \\
      pedir --run beta-v1-20261119 --dir <dir> [--limite 50] [--hilos 2] [--pausa 1.0]
  BQ_PROJECT=mi-proyecto BQ_DATASET=segunlaia python3 -m scripts.resolver_goto \\
      cargar --dir <dir> [--ejecutar]
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
import random
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from segunlaia import redirectores as R  # noqa: E402
from scripts import _destino  # noqa: E402

PLATAFORMA = "google_ai_mode"
GOTO = next(r for r in R.REDIRECTORES if r.superficie == "google_ai_mode/api")
VERTEX = next(r for r in R.REDIRECTORES if r.superficie == "gemini/api")
#: El redirector que se pide por plataforma. Gemini va con HEAD (lo que su
#: entrada declara), goto con GET; ninguno sigue la redirección.
REDIRECTOR_DE = {PLATAFORMA: GOTO, "gemini": VERTEX}
ARCHIVO = "resultados.jsonl"


def _ahora() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def es_bloqueo(estado: str, url_final: str | None, prefijo: str = GOTO.prefijo) -> bool:
    """La respuesta dice que Google nos frenó, no adónde va el envoltorio.

    Un captcha llega como 302 a `google.com/sorry/...` (o a la página de
    consentimiento): `resolver` lo marcaría `ok` con un destino falso. 429 y
    503 son las otras formas en que Google limita. Otros hosts de Google SÍ
    son destinos legítimos (translate.google.com, que es un proxy declarado;
    support., maps., play.), así que no se mira el dominio completo.
    """
    if estado in ("http_429", "http_503"):
        return True
    u = urlparse(url_final or "")
    host = (u.hostname or "").lower()
    if estado != "ok":
        return False
    return (host in ("google.com", "www.google.com") and u.path.startswith("/sorry")) \
        or host == "consent.google.com" or (url_final or "").startswith(prefijo)


def leer_resultados(directorio: str) -> dict[str, dict]:
    """El último intento por envoltorio, del archivo local."""
    ruta = os.path.join(directorio, ARCHIVO)
    ultimo: dict[str, dict] = {}
    if not os.path.exists(ruta):
        return ultimo
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea:
                continue
            try:
                fila = json.loads(linea)
            except json.JSONDecodeError:
                continue  # una línea cortada por un corte de luz: se vuelve a pedir
            ultimo[fila["url_redirectora"]] = fila
    return ultimo


def _cargable(fila: dict) -> bool:
    return R.es_terminal(fila["estado"]) and not fila.get("bloqueo")


def pendientes_de_bq(client, project: str, dataset: str, run_id: str,
                     plataforma: str = PLATAFORMA) -> list[str]:
    sql = R.sql_pendientes(project, dataset, incluir_opcionales=True,
                           run_id=run_id, plataformas=[plataforma])
    urls = [f["url"] for f in client.query(sql).result()]
    # El filtro por plataforma ya deja solo AI Mode; esto lo hace explícito:
    # este script no le pide nada a ningún otro redirector.
    red = REDIRECTOR_DE[plataforma]
    return sorted(u for u in urls if R.redirector_de(u) is red)


def pedir(urls, directorio: str, *, hilos: int = 2, pausa: float = 1.0,
          limite: int | None = None, abrir=None, dormir=time.sleep,
          salida=print, plataforma: str = PLATAFORMA) -> dict:
    """Pide los envoltorios que el archivo aún no tiene resueltos."""
    os.makedirs(directorio, exist_ok=True)
    previos = leer_resultados(directorio)
    red = REDIRECTOR_DE[plataforma]
    cola = [u for u in urls if R.redirector_de(u) is red
            and not (u in previos and _cargable(previos[u]))]
    if limite:
        cola = cola[:limite]
    abrir = abrir or (R._get_sin_seguir if red.metodo == "GET" else R._head_sin_seguir)
    candado = threading.Lock()
    alto = threading.Event()
    conteo: Counter = Counter()
    tiempos: list[float] = []
    ruta = os.path.join(directorio, ARCHIVO)
    salida(f"{len(urls)} pendientes en BigQuery; {len(previos)} ya en el archivo; "
           f"se piden {len(cola)} con {hilos} hilos y {pausa:.2f} s de pausa")

    with open(ruta, "a", encoding="utf-8") as archivo:
        try:
            fcntl.flock(archivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"otra corrida tiene tomado {ruta}")

        def uno(url: str) -> None:
            if alto.is_set():
                return
            codigo: list[int] = []

            def medido(u, timeout):
                c, loc = abrir(u, timeout)
                codigo.append(c)
                return c, loc

            t0 = time.monotonic()
            r = R.resolver(url, abrir=medido)
            seg = round(time.monotonic() - t0, 3)
            bloqueo = es_bloqueo(r.estado, r.url_final, red.prefijo)
            fila = {"url_redirectora": url, "url_final": r.url_final,
                    "estado": r.estado, "codigo": codigo[0] if codigo else None,
                    "segundos": seg, "resuelto_en": _ahora(), "bloqueo": bloqueo}
            with candado:
                archivo.write(json.dumps(fila, ensure_ascii=False) + "\n")
                archivo.flush()
                conteo["bloqueo" if bloqueo else r.estado] += 1
                tiempos.append(seg)
                hechas = sum(conteo.values())
                if hechas % 200 == 0:
                    salida(f"  {hechas}/{len(cola)} {dict(conteo)}")
            if bloqueo:
                alto.set()
                salida(f"ALTO: señal de bloqueo ({r.estado} → {r.url_final}); "
                       "no se pide nada más. Esperar antes de reanudar.")
                return
            dormir(pausa * random.uniform(0.75, 1.25))

        with ThreadPoolExecutor(max_workers=max(1, hilos)) as pool:
            list(pool.map(uno, cola))

    tiempos.sort()
    resumen = {"pedidas": sum(conteo.values()), "conteo": dict(conteo),
               "detenido": alto.is_set(),
               "mediana_s": tiempos[len(tiempos) // 2] if tiempos else None,
               "p95_s": tiempos[int(len(tiempos) * 0.95)] if tiempos else None}
    salida(f"resumen: {resumen}")
    return resumen


# --- cargar ------------------------------------------------------------------

def sql_ya_en_tabla(project: str, dataset: str, prefijo: str = GOTO.prefijo) -> str:
    return (f"SELECT DISTINCT url_redirectora FROM `{project}.{dataset}.{R.TABLA_RESUELTAS}` "
            f"WHERE STARTS_WITH(url_redirectora, '{prefijo}')")


def filas_a_cargar(resultados: dict[str, dict], ya: set[str]) -> tuple[list[dict], Counter]:
    """Una fila por envoltorio, terminal, sin bloqueo y que la tabla no tenga."""
    motivos: Counter = Counter()
    filas = []
    for url, f in sorted(resultados.items()):
        if f.get("bloqueo"):
            motivos["bloqueo (no se carga)"] += 1
        elif not R.es_terminal(f["estado"]):
            motivos[f"transitorio {f['estado']} (se vuelve a pedir)"] += 1
        elif url in ya:
            motivos["ya en la tabla"] += 1
        else:
            motivos[f"a insertar: {f['estado']}"] += 1
            filas.append({"url_redirectora": url, "url_final": f["url_final"],
                          "estado": f["estado"], "resuelto_en": f["resuelto_en"]})
    return filas, motivos


def _lotes(filas: list[dict]):
    lote, peso = [], 0
    for f in filas:
        p = len(json.dumps(f, ensure_ascii=False).encode()) + 2
        if lote and (len(lote) >= R.TAMANO_LOTE or peso + p > R.LIMITE_BYTES_LOTE):
            yield lote
            lote, peso = [], 0
        lote.append(f)
        peso += p
    if lote:
        yield lote


def cargar(client, project: str, dataset: str, directorio: str, *,
           ejecutar: bool = False, sello: str | None = None, salida=print,
           plataforma: str = PLATAFORMA) -> dict:
    red = REDIRECTOR_DE[plataforma]
    resultados = {u: f for u, f in leer_resultados(directorio).items()
                  if R.redirector_de(u) is red}
    ya = {f["url_redirectora"] for f in client.query(
        sql_ya_en_tabla(project, dataset, red.prefijo)).result()}
    filas, motivos = filas_a_cargar(resultados, ya)
    destino = f"{project}.{dataset}.{R.TABLA_RESUELTAS}"
    salida(f"{len(resultados)} envoltorios en {ARCHIVO}; {len(ya)} de {plataforma} ya en {destino}")
    for m, n in sorted(motivos.items()):
        salida(f"  {m}: {n}")
    salida(f"insertaría {len(filas)} filas en {destino}")
    plan = {"insertar": len(filas), "motivos": dict(motivos), "respaldo": None, "escritas": 0}
    if not ejecutar:
        salida("SECO: no se escribió nada. Para escribir, --ejecutar.")
        return plan
    if not filas:
        return plan
    sello = sello or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M")
    respaldo = f"respaldo_{R.TABLA_RESUELTAS}_{sello}"
    client.query(f"CREATE TABLE `{project}.{dataset}.{respaldo}` "
                 f"COPY `{destino}`").result()
    plan["respaldo"] = respaldo
    salida(f"respaldo: {project}.{dataset}.{respaldo}")
    for lote in _lotes(filas):
        errores = client.insert_rows_json(destino, lote)
        if errores:
            raise RuntimeError(f"BigQuery rechazó filas tras escribir {plan['escritas']} "
                               f"(volver a correr carga solo el resto): {errores[:3]}")
        plan["escritas"] += len(lote)
        salida(f"  escritas {plan['escritas']}/{len(filas)}")
    return plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="fase", required=True)
    p = sub.add_parser("pedir", help="pide a la red y anota en el archivo local (no escribe en BQ)")
    p.add_argument("--run", required=True)
    p.add_argument("--plataforma", choices=sorted(REDIRECTOR_DE), default=PLATAFORMA)
    p.add_argument("--dir", required=True)
    p.add_argument("--limite", type=int, default=None)
    p.add_argument("--hilos", type=int, default=2)
    p.add_argument("--pausa", type=float, default=1.0,
                   help="segundos entre pedidos de cada hilo (±25 %%)")
    c = sub.add_parser("cargar", help="lleva lo resuelto a urls_resueltas (seco por omisión)")
    c.add_argument("--dir", required=True)
    c.add_argument("--plataforma", choices=sorted(REDIRECTOR_DE), default=PLATAFORMA)
    c.add_argument("--ejecutar", action="store_true")
    a = ap.parse_args(argv)
    project, dataset = _destino.destino()
    from google.cloud import bigquery
    client = bigquery.Client(project=project)
    if a.fase == "pedir":
        urls = pendientes_de_bq(client, project, dataset, a.run, a.plataforma)
        pedir(urls, a.dir, hilos=a.hilos, pausa=a.pausa, limite=a.limite,
              plataforma=a.plataforma)
    else:
        cargar(client, project, dataset, a.dir, ejecutar=a.ejecutar,
               plataforma=a.plataforma)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
