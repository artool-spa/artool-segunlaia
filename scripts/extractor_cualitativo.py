"""Extractor cualitativo (C19): modo seco, despacho y recolección.

Extrae, de las respuestas ya capturadas de un `run_id`, lo que cada plataforma
dice de cada marca (la zona cualitativa de la ficha). Usa Anthropic: la llave
`ANTHROPIC_API_KEY` (o el secreto del mismo nombre en Secret Manager) y el
modelo de `<paquete>/cualitativa/version.py`. La versión del extractor
(`extractor_version`) se calcula de ese archivo y se imprime en la primera
línea de la salida; es la que se usa en `--extractor` al empaquetar y en
`EXTRACTOR_VERSION` del panel. Guía completa: `docs/MEDICION.md`, sección 6.1.

**Seco por defecto**: sin `--despachar` ni `--recoger` no llama al modelo ni
escribe nada. Imprime las respuestas que faltan, los tokens estimados y el
costo con y sin caché del prompt.

    # seco (solo lectura en BigQuery; --contar-tokens usa la API de conteo, que no cobra)
    PYTHONPATH=. .venv/bin/python scripts/extractor_cualitativo.py \\
        --run-id <RUN_ID> --categorias <rubro> --contar-tokens 40

    # GASTA: crea los lotes (tarifa de lote; esperan hasta 24 h)
    ... --categorias <rubro> --despachar --tope-usd 6

    # escribe en BigQuery lo que devolvieron los lotes terminados de esta versión
    ... --categorias <rubro> --recoger

    # GASTA y ESCRIBE: vía síncrona (tarifa completa, sin esperar el lote);
    # para trabajos chicos (menos de unos US$ 10 no conviene ir por lotes)
    ... --marcas <brand_id> --despachar --sincrono --tope-usd 3

`--tope-usd` se compara con el techo estimado (el escenario más caro) antes de
despachar. El registro de lotes se anota en
`archivo/extractor-cualitativo/lotes.jsonl`, relativo a la carpeta de trabajo.

Códigos de salida: 0 bien · 2 argumentos · 3 el costo estimado supera el tope
· 4 hay lotes sin terminar (al recoger) o despachar pagaría dos veces.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

# Taxonomía y versión no leen configuración: la ayuda se arma sin proyecto.
from segunlaia.cualitativa import taxonomia as T  # noqa: E402
from segunlaia.cualitativa import version  # noqa: E402


def construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--categorias", nargs="*", default=[])
    ap.add_argument("--marcas", nargs="*", default=None)
    ap.add_argument("--reactivos", nargs="*", default=list(T.REACTIVOS))
    ap.add_argument("--contar-tokens", type=int, default=0, metavar="N",
                    help="mide tokens con la API de conteo sobre N peticiones (no cobra)")
    ap.add_argument("--imprimir", type=int, default=20, metavar="N")
    ap.add_argument("--despachar", action="store_true", help="GASTA: crea los lotes")
    ap.add_argument("--tope-usd", type=float, default=None)
    ap.add_argument("--sincrono", action="store_true",
                    help="con --despachar: GASTA y ESCRIBE por la vía síncrona (tarifa completa)")
    ap.add_argument("--hilos", type=int, default=4, help="llamadas a la vez con --sincrono")
    ap.add_argument("--tanda", type=int, default=10,
                    help="con --sincrono: cada cuántas respuestas se escribe en BigQuery")
    ap.add_argument("--recoger", action="store_true",
                    help="ESCRIBE en BigQuery los resultados de los lotes terminados")
    ap.add_argument("--lote", nargs="*", default=None, help="ids de lote a recoger")
    ap.add_argument("--ignorar-lote", nargs="*", default=[], metavar="ID",
                    help="lotes en curso que NO son de este extractor (no bloquean el despacho)")
    ap.add_argument("--reintentar", nargs="*", default=[],
                    choices=["invalida", "rechazada", "truncada"])
    ap.add_argument("--cache-ttl", choices=["5m", "1h"], default=version.CACHE_TTL)
    ap.add_argument("--json", type=Path, default=None, help="guarda el plan en este archivo")
    return ap


# `--help` no lee ni escribe nada: responde antes de exigir el proyecto.
if __name__ == "__main__" and {"-h", "--help"} & set(sys.argv[1:]):
    construir_parser().parse_args()

from segunlaia.cualitativa import bq as XB  # noqa: E402
from segunlaia.cualitativa import costo, filas as F, lote  # noqa: E402
from scripts import _destino  # noqa: E402

# `XB.PROJECT` cae al proyecto anterior si falta la variable: aquí se exige.
_destino.destino()

PROJECT = XB.PROJECT
#: La vista que lee la selección (`XB.seleccion_sql`); la crea
#: `scripts/crear_vistas_iniciales.py`.
VISTA_FUENTES = "fuentes"
REGISTRO_DIR = Path("archivo/extractor-cualitativo")
#: Caracteres por token para estimar SIN la API de conteo: la mediana que
#: midió la API de conteo sobre los mensajes del piloto (español con markdown
#: y URLs). Con `--contar-tokens` se mide sobre una muestra y se reemplaza.
#: Aplicado al prompt de sistema (prosa) lo sobreestima: el techo queda alto.
CHARS_POR_TOKEN_SUPUESTO = 2.33
#: Salida estimada mientras la corrida no tenga salida medida: un fijo por
#: petición (los campos y la envoltura del JSON salen aunque la respuesta sea
#: corta) más una fracción de los tokens de la respuesta, que vuelven como
#: citas. Sobre las 8.694 respuestas extraídas de la medición publicada la
#: salida real fue unos 700 tokens fijos más 0,35 por token de respuesta;
#: el escenario más alto (800 + 0,50) cubre la salida real de cada una de sus
#: 126 marcas (`tests/fixtures/cualitativa/salida_por_marca_real.json`).
SALIDA_FRACCION = (0.20, 0.35, 0.50)
SALIDA_FIJA = 800
#: Tokens por petición del esquema de salida y la envoltura, sin conteo (los
#: que midió la API de conteo en el piloto).
FIJO_SUPUESTO = 1347
ACIERTOS_CACHE = (0.0, 0.5, 0.9)


def universo(categorias: list[str], marcas: list[str] | None):
    from segunlaia.scoring.categorias import cargar_universo
    todas, cats = cargar_universo(RAIZ / "data")
    ids_cat = {c.category_id for c in cats}
    faltan = [c for c in categorias if c not in ids_cat]
    if faltan:
        raise SystemExit(f"categorías que no existen: {faltan}")
    sel = [m for m in todas
           if (set(m.category_ids) & set(categorias)) or (marcas and m.brand_id in marcas)]
    if marcas:
        desconocidas = set(marcas) - {m.brand_id for m in todas}
        if desconocidas:
            raise SystemExit(f"marcas que no existen: {sorted(desconocidas)}")
        if not categorias:
            sel = [m for m in todas if m.brand_id in marcas]
    nombres = {m.brand_id: (m.name, list(m.aliases)) for m in sel}
    cat_de = {m.brand_id: [c for c in m.category_ids if c in categorias] or ["(marca pedida)"]
              for m in sel}
    return nombres, cat_de


def cliente_bq():
    from google.cloud import bigquery
    return bigquery.Client(project=PROJECT)


def cliente_anthropic():
    """El cliente con la llave de `ANTHROPIC_API_KEY` o de Secret Manager. La
    llave vive solo en esta variable local: nunca en un dict que se imprima."""
    import anthropic
    llave = os.environ.get("ANTHROPIC_API_KEY")
    if not llave:
        from google.cloud import secretmanager
        sm = secretmanager.SecretManagerServiceClient()
        llave = sm.access_secret_version(request={
            "name": f"projects/{PROJECT}/secrets/ANTHROPIC_API_KEY/versions/latest"
        }).payload.data.decode("utf-8").strip()
    return anthropic.Anthropic(api_key=llave)


def salida_medida(client_bq, run_id: str, v: str) -> dict[str, float]:
    """Tokens de salida promedio por reactivo ya medidos con esta versión."""
    if not XB.tabla_existe(client_bq, XB.T_RESPUESTAS):
        return {}
    sql = (f"SELECT reactivo_id, AVG(tokens_salida) s, COUNT(*) n FROM "
           f"`{PROJECT}.{XB.DATASET}.{XB.T_RESPUESTAS}` WHERE run_id = @r "
           f"AND extractor_version = @v AND estado = 'ok' GROUP BY 1")
    from google.cloud import bigquery
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("r", "STRING", run_id),
        bigquery.ScalarQueryParameter("v", "STRING", v)])
    return {f["reactivo_id"]: float(f["s"]) for f in
            client_bq.query(sql, job_config=cfg).result() if f["n"] >= 10}


def muestra_estratificada(pets: list[dict], resps: list, n: int) -> list[int]:
    """Índices de una muestra que cubre cada reactivo, de corta a larga."""
    por_rx: dict[str, list[int]] = {}
    for i, r in enumerate(resps):
        por_rx.setdefault(r.reactivo_id, []).append(i)
    elegidos: list[int] = []
    k = max(1, n // max(1, len(por_rx)))
    for idx in por_rx.values():
        idx = sorted(idx, key=lambda i: len(resps[i].answer_text))
        paso = max(1, len(idx) // k)
        elegidos += idx[::paso][:k]
    return elegidos


def componer_tokens(*, n: int, sistema: int, esquema: int, caracteres: int,
                    caracteres_por_token: float) -> tuple[int, int]:
    """`(prefijo, variable)` de `n` peticiones.

    El prefijo que la API guarda en caché es el prompt de sistema MÁS el
    esquema de salida (el piloto leyó 3.397 tokens de caché por respuesta:
    2.061 de sistema y 1.336 de esquema). La parte variable es solo el
    mensaje de cada respuesta. Contar el esquema como entrada sin caché en
    cada petición sobreestimaba el piloto en un 14 %."""
    return sistema + esquema, round(caracteres / caracteres_por_token)


def aciertos_medidos(client_bq, run_id: str, v: str) -> float | None:
    """Fracción de respuestas ya pagadas de esta versión que leyeron el
    prefijo de la caché (≥ 10 filas), o None."""
    if not client_bq or not XB.tabla_existe(client_bq, XB.T_RESPUESTAS):
        return None
    from google.cloud import bigquery
    sql = (f"SELECT COUNT(*) n, COUNTIF(tokens_cache_lectura > 0) leen FROM "
           f"`{PROJECT}.{XB.DATASET}.{XB.T_RESPUESTAS}` WHERE run_id = @r "
           f"AND extractor_version = @v AND estado IN UNNEST(@p)")
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("r", "STRING", run_id),
        bigquery.ScalarQueryParameter("v", "STRING", v),
        bigquery.ArrayQueryParameter("p", "STRING", sorted(F.PAGADOS))])
    f = next(iter(client_bq.query(sql, job_config=cfg).result()))
    return round(f["leen"] / f["n"], 4) if f["n"] >= 10 else None


def salida_supuesta(respuesta_tokens: list[float]) -> dict[str, int]:
    """Tokens de salida totales por escenario, sin salida medida: un fijo por
    petición más una fracción de los tokens de cada respuesta."""
    return {f"supuesto {int(f * 100)} %": round(sum(f * t + SALIDA_FIJA for t in respuesta_tokens))
            for f in SALIDA_FRACCION}


def plan(args, resps, pets, client_bq) -> dict:
    v = version.extractor_version()
    n = len(pets)
    chars_var = [len(p["params"]["messages"][0]["content"]) for p in pets]
    medido = None
    if args.contar_tokens and n:
        ca = cliente_anthropic()
        base_params = dict(pets[0]["params"])
        base_params["messages"] = [{"role": "user", "content": "x"}]
        solo_x = dict(base_params, system=[{"type": "text", "text": "x"}])
        try:
            con_formato = True
            fijo = lote.contar_tokens(ca, solo_x)
        except Exception as e:  # el conteo no aceptó el formato: se cuenta sin él
            print(f"  aviso: el conteo no aceptó output_config ({type(e).__name__}); "
                  "se cuenta sin el esquema de salida")
            con_formato = False
            fijo = lote.contar_tokens(ca, solo_x, False)
        # fijo = esquema de salida + envoltura (lo que cada petición paga
        # aunque el prompt fuera vacío); sis = el prompt de sistema en caché
        sis = lote.contar_tokens(ca, base_params, con_formato) - fijo
        idx = muestra_estratificada(pets, resps, args.contar_tokens)
        ratios = []
        for i in idx:
            t = lote.contar_tokens(ca, pets[i]["params"], con_formato)
            ratios.append(chars_var[i] / max(1, t - sis - fijo))
        cpt = statistics.median(ratios)
        medido = {"sistema": sis, "fijo": fijo, "muestra": len(idx),
                  "chars_por_token": cpt, "con_formato": con_formato}
    else:
        cpt = CHARS_POR_TOKEN_SUPUESTO
        sis = round(len(lote.sistema()[0]["text"]) / cpt)
        fijo = FIJO_SUPUESTO
    sis, variable = componer_tokens(n=n, sistema=sis, esquema=fijo, caracteres=sum(chars_var),
                                    caracteres_por_token=cpt)
    respuesta_tokens = [len(r.answer_text) / cpt for r in resps]
    medida = salida_medida(client_bq, args.run_id, v) if client_bq else {}
    if medida and all(r.reactivo_id in medida for r in resps):
        sal = {"medida": round(sum(medida[r.reactivo_id] for r in resps))}
    else:
        sal = salida_supuesta(respuesta_tokens)
    tabla, desglose = {}, {}
    escenarios = [("sin caché", 0.0, "5m")] + [
        (f"{ttl} {int(a * 100)} %", a, ttl) for ttl in ("5m", "1h") for a in ACIERTOS_CACHE[1:]]
    a_med = aciertos_medidos(client_bq, args.run_id, v)
    if a_med is not None:
        escenarios.append((f"medido {a_med:.1%}", a_med, args_ttl[0]))
    for nombre, s in sal.items():
        tabla[nombre], desglose[nombre] = {}, {}
        for esc, a, ttl in escenarios:
            d = costo.escenario_desglose(n=n, sistema=sis, variable=variable, salida=s,
                                         aciertos=a, ttl=ttl)
            tabla[nombre][esc] = round(d["total"], 2)
            desglose[nombre][esc] = {k: round(u, 2) for k, u in d.items()}
    return {"extractor_version": v, "peticiones": n, "tokens_sistema": sis,
            "aciertos_medidos": a_med,
            "tokens_variables": variable, "tokens_salida": sal,
            "medicion_conteo": medido, "costo_usd": tabla, "desglose_usd": desglose}


args_ttl = [version.CACHE_TTL]


def imprimir_seco(resps, cat_de, p, imprimir: int) -> None:
    print(f"\nextractor_version {p['extractor_version']} · modelo {version.MODELO} · batch")
    print(f"respuestas pendientes: {len(resps)}")
    por = Counter((cat_de[r.brand_id][0], r.reactivo_id) for r in resps)
    for (cat, rx), k in sorted(por.items()):
        print(f"  {cat:22} {rx}  {k:5}")
    print("  por superficie: " + ", ".join(
        f"{pl} {k}" for pl, k in sorted(Counter(r.platform for r in resps).items())))
    print(f"  marcas: {len({r.brand_id for r in resps})} · caracteres de respuesta: "
          f"{sum(len(r.answer_text) for r in resps):,}".replace(",", "."))
    if imprimir:
        print(f"\nprimeras {min(imprimir, len(resps))} respuestas:")
        for r in resps[:imprimir]:
            print(f"  {r.response_id[:12]} {r.brand_id:28} {r.platform:15} {r.reactivo_id} "
                  f"{r.registro:10} {'web' if r.web_search else 'sin_web'} "
                  f"{len(r.answer_text):6} car · fuente {'sí' if r.con_fuente else 'no'}")
    print("\ntokens:")
    m = p["medicion_conteo"]
    if m:
        print(f"  medidos con la API de conteo (no cobra): prefijo de sistema {m['sistema']} "
              f"tokens; esquema y envoltura {m['fijo']} (van juntos en el prefijo en caché); {m['chars_por_token']:.2f} caracteres por token (mediana de "
              f"{m['muestra']} peticiones{'' if m['con_formato'] else ', sin el esquema de salida'})")
    else:
        print(f"  SUPUESTOS (sin --contar-tokens): {CHARS_POR_TOKEN_SUPUESTO} caracteres por token; "
              f"esquema y envoltura {FIJO_SUPUESTO} (en el prefijo en caché)")
    print(f"  prefijo en caché (sistema + esquema) ×{p['peticiones']}: {p['tokens_sistema'] * p['peticiones']:,} · "
          f"parte variable (mensaje de cada respuesta): {p['tokens_variables']:,}".replace(",", "."))
    for k, s in p["tokens_salida"].items():
        print(f"  salida ({k}): {s:,}".replace(",", "."))
    print("\ncosto estimado (US$, tarifa batch; caché = fracción de peticiones que leen el prefijo):")
    for k, fila in p["costo_usd"].items():
        print(f"  salida {k:16} " + " · ".join(f"{c}: {u:.2f}" for c, u in fila.items()))
    print("  (escribir la caché cuesta 1,25× la entrada con 5 min y 2× con 1 h; leerla, 0,1×)")
    print("\ndesglose (US$): entrada sin caché · escritura de caché · lectura de caché · salida = total")
    for k, fila in p["desglose_usd"].items():
        for esc in ("sin caché", "5m 50 %", "5m 90 %", "1h 90 %") + tuple(
                e for e in fila if e.startswith("medido")):
            d = fila[esc]
            print(f"  salida {k:16} {esc:10} {d['entrada']:7.2f} · {d['cache_escritura']:6.2f} · "
                  f"{d['cache_lectura']:6.2f} · {d['salida']:7.2f} = {d['total']:7.2f}")
    f = next(iter(p["costo_usd"].values()))
    if p.get("aciertos_medidos") is not None:
        med = next(e for e in f if e.startswith("medido"))
        print(f"  con los aciertos de caché medidos en esta versión ({p['aciertos_medidos']:.1%}): "
              + " · ".join(f"salida {k}: US$ {fila[med]:.2f}" for k, fila in p["costo_usd"].items()))
    print(f"  efecto de la caché sobre el prefijo ({p['tokens_sistema']} tokens × "
          f"{p['peticiones']}): con 5 min, {f['5m 50 %'] - f['sin caché']:+.2f} (50 % de aciertos) y "
          f"{f['5m 90 %'] - f['sin caché']:+.2f} (90 %); con 1 h, {f['1h 50 %'] - f['sin caché']:+.2f} "
          f"y {f['1h 90 %'] - f['sin caché']:+.2f}. Las peticiones usan {args_ttl[0]}.")


def registrar(evento: dict) -> None:
    """Bitácora local de lotes despachados y recogidos (conveniencia: la API
    basta para recuperar los resultados)."""
    REGISTRO_DIR.mkdir(parents=True, exist_ok=True)
    with open(REGISTRO_DIR / "lotes.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")


def recoger(args, resps, client_bq, reintentar) -> int:
    v = version.extractor_version()
    ca = cliente_anthropic()
    pendientes = {lote.custom_id(r.response_id, v): r for r in resps}
    ids = args.lote or lote.lotes_de_la_version(ca, v)
    if not ids:
        print("no hay lotes terminados de esta versión")
        return 0
    escritas, estados, usd = 0, Counter(), 0.0
    ahora = dt.datetime.now(dt.timezone.utc).isoformat()
    for lid in ids:
        try:
            pares = list(lote.recoger(ca, lid, pendientes, v))
        except RuntimeError as e:
            print(f"  {e}")
            return 4
        filas_r, filas_i = [], []
        for resp, res in pares:
            fr, fi = F.filas(resp, res, v, ahora)
            filas_r.append(fr)
            filas_i += fi
            estados[fr["estado"]] += 1
            usd += fr["costo_usd"] or 0.0
            pendientes.pop(lote.custom_id(resp.response_id, v), None)
        # ítems ANTES que la fila de la respuesta: si se corta acá, la
        # respuesta sigue pendiente y se vuelve a recoger sin pagar.
        for i in range(0, len(filas_i), 2000):
            XB.escribir(client_bq, XB.T_ITEMS, filas_i[i:i + 2000])
        for i in range(0, len(filas_r), 2000):
            escritas += XB.escribir(client_bq, XB.T_RESPUESTAS, filas_r[i:i + 2000],
                                    reemplazar=reintentar)
        registrar({"evento": "recogido", "lote_id": lid, "extractor_version": v,
                   "respuestas": len(filas_r), "items": len(filas_i), "en": ahora})
        print(f"  lote {lid}: {len(filas_r)} respuestas, {len(filas_i)} ítems")
    print(f"escritas {escritas} filas de respuesta · estados {dict(estados)} · "
          f"costo US$ {usd:.2f} · siguen pendientes {len(pendientes)}")
    return 0


def costo_techo(p: dict, sincrono: bool) -> float:
    """El escenario más caro del plan. La tabla es a tarifa batch; la vía
    síncrona cobra el doble (sin el descuento de Message Batches)."""
    techo = max(max(f.values()) for f in p["costo_usd"].values())
    return techo / costo.DESCUENTO_BATCH if sincrono else techo


def _escribir(client_bq, filas_r: list[dict], filas_i: list[dict],
              reemplazar: tuple[str, ...] = ()) -> int:
    """Ítems ANTES que las filas de respuesta: si se corta entre medio, la
    respuesta sigue pendiente (el MERGE de ítems es idempotente)."""
    for i in range(0, len(filas_i), 2000):
        XB.escribir(client_bq, XB.T_ITEMS, filas_i[i:i + 2000])
    n = 0
    for i in range(0, len(filas_r), 2000):
        n += XB.escribir(client_bq, XB.T_RESPUESTAS, filas_r[i:i + 2000],
                         reemplazar=reemplazar)
    return n


def sincrono(args, resps, pets, client_bq, reintentar=()) -> int:
    """GASTA y ESCRIBE: una llamada `messages.create` por respuesta, y las
    filas a BigQuery cada `--tanda` respuestas (lo pagado no espera al final
    para quedar escrito). Un error de la API queda como fila `error`, que la
    próxima corrida vuelve a pedir."""
    v = version.extractor_version()
    ca = cliente_anthropic()
    por_cid = {lote.custom_id(r.response_id, v): r for r in resps}
    escritas, estados, usd = 0, Counter(), 0.0
    tanda = max(1, args.tanda)
    with ThreadPoolExecutor(max_workers=max(1, args.hilos)) as ex:
        for i in range(0, len(pets), tanda):
            grupo = pets[i:i + tanda]
            resultados = list(ex.map(lambda pt: lote.extraer_sincrono(ca, pt), grupo))
            ahora = dt.datetime.now(dt.timezone.utc).isoformat()
            filas_r, filas_i = [], []
            for pt, res in zip(grupo, resultados):
                fr, fi = F.filas(por_cid[pt["custom_id"]], res, v, ahora)
                filas_r.append(fr)
                filas_i += fi
                estados[fr["estado"]] += 1
                usd += fr["costo_usd"] or 0.0
            escritas += _escribir(client_bq, filas_r, filas_i, reintentar)
            print(f"  {min(i + tanda, len(pets))}/{len(pets)} · estados {dict(estados)} · "
                  f"US$ {usd:.2f}", flush=True)
    registrar({"evento": "sincrono", "extractor_version": v, "run_id": args.run_id,
               "peticiones": len(pets), "marcas": args.marcas, "categorias": args.categorias,
               "estados": dict(estados), "costo_usd": round(usd, 4),
               "en": dt.datetime.now(dt.timezone.utc).isoformat()})
    print(f"escritas {escritas} filas de respuesta · estados {dict(estados)} · "
          f"costo US$ {usd:.2f} (tarifa síncrona)")
    return 0


def main(argv=None) -> int:
    ap = construir_parser()
    args = ap.parse_args(argv)
    if not args.categorias and not args.marcas:
        ap.error("pide --categorias o --marcas")
    if args.despachar and args.recoger:
        ap.error("--despachar y --recoger van por separado")
    if args.despachar and args.tope_usd is None:
        ap.error("--despachar exige --tope-usd")
    if args.sincrono and not args.despachar:
        ap.error("--sincrono va con --despachar")
    faltan = set(args.reactivos) - set(T.REACTIVOS)
    if faltan:
        ap.error(f"reactivos sin sección cualitativa: {sorted(faltan)}")

    reintentar = tuple(args.reintentar)
    pagados = F.PAGADOS - set(reintentar)
    nombres, cat_de = universo(args.categorias, args.marcas)
    client_bq = cliente_bq()
    if not XB.tabla_existe(client_bq, VISTA_FUENTES):
        print(f"falta la vista `{VISTA_FUENTES}` en {PROJECT}.{XB.DATASET}: la selección la "
              "lee para marcar las respuestas con fuente. Crearla con "
              "scripts/crear_vistas_iniciales.py (docs/MEDICION.md, sección 3.9) y relanzar.")
        return 2
    existe = XB.tabla_existe(client_bq, XB.T_RESPUESTAS)
    if not existe:
        print("aviso: la tabla de extracciones no existe todavía; todo está pendiente")
        if args.recoger or args.sincrono:
            print("crear las tablas antes de escribir (scripts/ddl_extracciones_cualitativas.py)")
            return 2
    v = version.extractor_version()
    resps = XB.seleccionar(client_bq, run_id=args.run_id, marcas=list(nombres),
                           reactivos=args.reactivos, version=v,
                           con_anti_join=existe, pagados=pagados)
    if args.recoger:
        return recoger(args, resps, client_bq, reintentar)

    args_ttl[0] = args.cache_ttl
    pets = lote.peticiones(resps, nombres, v, args.cache_ttl)
    p = plan(args, resps, pets, client_bq)
    imprimir_seco(resps, cat_de, p, args.imprimir)
    print(f"  techo: US$ {costo_techo(p, False):.2f} por lotes · "
          f"US$ {costo_techo(p, True):.2f} por la vía síncrona (--sincrono, sin descuento)")
    if args.json:
        args.json.write_text(json.dumps(p, ensure_ascii=False, indent=1))
    if not args.despachar:
        print("\n--seco: no se llamó al modelo ni se escribió nada")
        return 0
    techo = costo_techo(p, args.sincrono)
    if techo > args.tope_usd:
        print(f"\nABORTA: el escenario más caro (US$ {techo:.2f}"
              f"{', tarifa síncrona' if args.sincrono else ''}) supera el tope "
              f"(US$ {args.tope_usd:.2f})")
        return 3
    ca = cliente_anthropic()
    # Un resultado ya escrito en BQ no está «sin recoger» (p. ej. la truncada
    # que se reintenta): no debe bloquear. Lo que no está escrito sí bloquea.
    ya = (XB.recogidas(client_bq, run_id=args.run_id, version=v,
                       response_ids=[r.response_id for r in resps])
          if existe and resps else set())
    razones = lote.bloqueos_de_despacho(
        ca, v, {x["custom_id"] for x in pets}, frozenset(args.ignorar_lote),
        recogidos=frozenset(lote.custom_id(rid, v) for rid in ya))
    if razones:
        print("\nNO SE DESPACHA (se pagaría dos veces):")
        for r in razones:
            print(f"  {r}")
        return 4
    if args.sincrono:
        if not pets:
            print("\nnada pendiente: no se llama al modelo")
            return 0
        print(f"\nvía síncrona: {len(pets)} peticiones, techo estimado US$ {techo:.2f}")
        return sincrono(args, resps, pets, client_bq, reintentar)
    ids = lote.despachar(ca, pets)
    ahora = dt.datetime.now(dt.timezone.utc).isoformat()
    for lid in ids:
        registrar({"evento": "despachado", "lote_id": lid, "extractor_version": v,
                   "run_id": args.run_id, "peticiones": len(pets),
                   "categorias": args.categorias, "en": ahora})
    print(f"\ndespachados {len(pets)} peticiones en {len(ids)} lote(s): {', '.join(ids)}")
    print("recoger cuando terminen (hasta 24 h) con --recoger")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
