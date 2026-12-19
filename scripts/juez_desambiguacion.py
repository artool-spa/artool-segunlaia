#!/usr/bin/env python
"""Piloto del juez semántico de desambiguación (C12).

Cuatro pasos, cada uno reanudable:

    python -m scripts.juez_desambiguacion --juez gpt-6-luna --matcher-version alias-v4+u-… --humo
    python -m scripts.juez_desambiguacion --juez gpt-6-luna --matcher-version alias-v4+u-… --despachar
    python -m scripts.juez_desambiguacion --juez gpt-6-luna --matcher-version alias-v4+u-… --recoger
    python -m scripts.juez_desambiguacion --juez gpt-6-luna --matcher-version alias-v4+u-… --medir

**El humo es obligatorio antes de despachar y el script lo hace cumplir**:
`--despachar` corre un pre-flight y aborta si falla. El humo es más que el
pre-flight: corre llamadas sincrónicas sobre casos donde YA sabemos la
respuesta (leída a mano en el texto), verifica que la salida sea parseable,
que acierte en lo obvio, y mide tokens reales para proyectar el costo del
piloto antes de gastarlo.

**No hay archivo de estado local.** El id del batch se recupera del propio
proveedor filtrando por `metadata` — perder el terminal no pierde el
trabajo. `--recoger` persiste a BigQuery apenas llegan los resultados:
etiquetas pagadas que se pierden se pagan dos veces. Y el despacho
anti-junta contra lo ya escrito, así que retomar no vuelve a pagar.

Camino reusado de `scripts/descubrimiento_batch.py`, que ya funciona.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
import urllib.error
import urllib.request

from scripts import _destino
from segunlaia.config import (
    DATA_DIR, load_alpha_brands, load_alpha_categories,
)
from segunlaia.scoring import juez_bq as JBQ
from segunlaia.scoring import juez_desambiguacion as JD
from segunlaia.scoring.juez_desambiguacion import (
    JUECES, INSTRUCCION, SCHEMA_JSON, Caso, Juez, PARES_ORO, MODO_ORO,
)

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"
ETIQUETA = "segunlaia-juez-desambiguacion"

#: Precio de lista de `gpt-6-luna`, USD por millón de tokens, y el descuento
#: de batch. **Verificados contra la página del proveedor el 2026-10-01**
#: (developers.openai.com/api/docs/pricing: input US$ 0,10/1M, output
#: US$ 0,50/1M, batch 50 % sobre ambos) — misma disciplina que D24s. Si
#: cambian, se pasan por flag: `--precio-in`, `--precio-out`.
#:
#: El costo en dólares NO se puede medir contra la cuenta: la llave es de
#: service account y `GET /v1/organization/costs` devuelve 403 (falta el
#: scope `api.usage.read`). Lo que sí se mide son los TOKENS reales que
#: devuelve `usage` en cada llamada; el precio es el multiplicador y por eso
#: viaja verificado y parametrizable, no hardcodeado en silencio.
PRECIO_IN_POR_M = 0.10
PRECIO_OUT_POR_M = 0.50
DESCUENTO_BATCH = 0.50


def secreto(nombre: str) -> str:
    from google.cloud import secretmanager
    sm = secretmanager.SecretManagerServiceClient()
    return sm.access_secret_version(request={
        "name": f"projects/{PROJECT}/secrets/{nombre}/versions/latest"
    }).payload.data.decode().strip()


def _http(metodo, url, headers, cuerpo=None, binario=None):
    datos = binario if binario is not None else (
        json.dumps(cuerpo).encode() if cuerpo is not None else None)
    req = urllib.request.Request(url, data=datos, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            crudo = r.read()
            try:
                return r.status, json.loads(crudo.decode())
            except ValueError:
                return r.status, crudo.decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:600]


def _oa(clave):
    return {"Authorization": f"Bearer {clave}"}


# --------------------------------------------------------------------------
# Catálogo de marcas: nombre y sector legibles para el prompt
# --------------------------------------------------------------------------

def catalogo_marcas() -> dict[str, tuple[str, str]]:
    """brand_id -> (nombre para el prompt, sector legible).

    El nombre que ve el juez trae los alias entre paréntesis: sin ellos,
    `embotelladora-andina` se presentaría como "Embotelladora Andina" y el
    juez no tendría cómo saber que "Andina" a secas puede ser ella.
    El sector sale de `categories.alpha.yaml` y es dato del universo, no de
    la respuesta juzgada (ver principio 2 de `juez_desambiguacion.py`).
    Una marca en varias categorías las nombra todas; «Grupos o
    Holdings» no es un sector: una madre pura se presenta como
    grupo. Una marca de una sola categoría recibe el texto de siempre.
    """
    brands = load_alpha_brands(DATA_DIR / "brands.alpha.yaml")
    cats = {c.category_id: c for c in
            load_alpha_categories(DATA_DIR / "categories.alpha.yaml")}
    out = {}
    for b in brands:
        sectores = [f"{c.name} ({c.phrase_plural_simple})" if c
                    else cid
                    for cid in b.category_ids
                    for c in [cats.get(cid)]
                    if c is None or not c.es_grupos]
        alias = [a for a in b.aliases if a.lower() != b.name.lower()]
        nombre = b.name + (f" (también: {', '.join(alias)})" if alias else "")
        out[b.brand_id] = (nombre, (
            "es una de las " + " y de las ".join(sectores) + " en Chile"
            if sectores else "es un grupo o holding en Chile"))
    return out


def casos_desde_filas(filas, catalogo) -> list[Caso]:
    casos = []
    for f in filas:
        nombre, sector = catalogo.get(f["brand_id"], (f["brand_id"], ""))
        casos.append(Caso(
            mencion_id=f["mencion_id"], response_id=f["response_id"],
            run_id=f["run_id"], matcher_version=f["matcher_version"],
            brand_id=f["brand_id"], marca_nombre=nombre, marca_sector=sector,
            mencion=f["mencion"], pos_char=f["pos_char"],
            answer_text=f["answer_text"], platform=f["platform"],
            categoria_respuesta=f["categoria_respuesta"]))
    return casos


def pares_activos(args) -> dict:
    """Qué conjunto de pares se está corriendo.

    `oro` es el set limpio, con etiqueta por par verificada a mano.
    `dificiles` son los dos pares que se sabe MEZCLADOS: ahí no hay
    etiqueta de par que valga, y el punto es justamente ver si el juez
    produce veredictos mezclados o contesta siempre lo mismo.
    """
    return JD.PARES_ORO if args.set == "oro" else JD.PARES_DIFICILES


def consultar(client, sql, params):
    from google.cloud import bigquery
    qp = []
    for k, v in params.items():
        tipo = "INT64" if isinstance(v, int) else "STRING"
        qp.append(bigquery.ScalarQueryParameter(k, tipo, v))
    job = client.query(sql, job_config=bigquery.QueryJobConfig(
        query_parameters=qp))
    return [dict(r) for r in job.result()]


# --------------------------------------------------------------------------
# Humo: llamadas sincrónicas sobre casos de respuesta conocida
# --------------------------------------------------------------------------

def llamada_sincronica(juez: Juez, clave: str, caso: Caso):
    st, r = _http("POST", "https://api.openai.com/v1/chat/completions",
                  {**_oa(clave), "Content-Type": "application/json"},
                  {"model": juez.modelo,
                   "messages": [
                       {"role": "system", "content": INSTRUCCION},
                       {"role": "user", "content": JD.mensaje_usuario(caso)}],
                   "response_format": {"type": "json_schema", "json_schema": {
                       "name": "veredicto", "strict": True,
                       "schema": SCHEMA_JSON}}})
    if st != 200:
        return None, f"HTTP {st}: {str(r)[:300]}", {}, None
    contenido = r["choices"][0]["message"]["content"]
    uso = r.get("usage") or {}
    try:
        return JD.parsear(contenido), None, uso, r.get("model")
    except JD.VeredictoIlegible as e:
        return None, f"salida fuera de schema: {e} · crudo={contenido[:200]!r}", uso, r.get("model")


def costo(tokens_in, tokens_out, p_in, p_out, batch=True):
    bruto = tokens_in / 1e6 * p_in + tokens_out / 1e6 * p_out
    return bruto * (DESCUENTO_BATCH if batch else 1.0)


def humo(juez: Juez, clave: str, client, args) -> int:
    """Un caso por par de oro, sincrónico. Conocemos la respuesta de los 20."""
    catalogo = catalogo_marcas()
    sql = JBQ.casos_pendientes_sql(args.project, args.dataset,
                                   JD.pares_sql_valores(pares_activos(args)))
    filas = consultar(client, sql, {
        "matcher_version": args.matcher_version, "run_id": args.run_id,
        "juez_version": "__ninguno__", "por_par": args.humo_por_par})
    # Un caso por par, el primero de cada uno (el orden ya es determinista).
    por_par, elegidos = {}, []
    for f in filas:
        k = (f["brand_id"], f["categoria_respuesta"])
        if k not in por_par:
            por_par[k] = f
            elegidos.append(f)
    casos = casos_desde_filas(elegidos, catalogo)
    print(f"HUMO · {len(casos)} llamadas sincrónicas sobre casos de "
          f"respuesta conocida\n")

    aciertos = fallos = ilegibles = 0
    tin = tout = 0
    efectivo = None
    for c in casos:
        esperado = JD.etiqueta_oro(c.brand_id, c.categoria_respuesta,
                                    c.mencion_id)
        v, err, uso, modelo = llamada_sincronica(juez, clave, c)
        tin += uso.get("prompt_tokens", 0)
        tout += uso.get("completion_tokens", 0)
        efectivo = modelo or efectivo
        etq = f"{c.brand_id} × {c.categoria_respuesta}"
        if v is None:
            ilegibles += 1
            print(f"  ILEGIBLE  {etq:46s} {err}")
            continue
        ok = (v.es_la_marca == esperado)
        aciertos += ok
        fallos += (not ok)
        modo_oro = MODO_ORO.get((c.brand_id, c.categoria_respuesta))
        extra = ""
        if modo_oro:
            extra = f" · modo={v.modo} (oro {modo_oro})"
        print(f"  {'OK ' if ok else 'MAL'}       {etq:46s} "
              f"esperado={esperado!s:5s} juez={v.es_la_marca!s:5s} "
              f"conf={v.confianza}{extra}")
        if not ok:
            print(f"            «{c.mencion}» … "
                  f"{JD.resumen_fragmento(JD.ventana(c.answer_text, c.pos_char, c.mencion, 90))}")

    n = len(casos)
    print(f"\n  aciertos {aciertos}/{n} · fallos {fallos} · ilegibles {ilegibles}")
    print(f"  modelo efectivo: {efectivo!r}")
    print(f"\nCOSTO MEDIDO (sincrónico, sin descuento de batch)")
    print(f"  tokens: {tin} in / {tout} out en {n} llamadas "
          f"→ {tin/max(n,1):.0f} in + {tout/max(n,1):.0f} out por llamada")
    real = costo(tin, tout, args.precio_in, args.precio_out, batch=False)
    print(f"  precios usados: US$ {args.precio_in}/1M in · "
          f"US$ {args.precio_out}/1M out")
    print(f"  costo de este humo: US$ {real:.5f}")

    print("\nDESGLOSE DEL SET DE EVALUACIÓN")
    desglose = desglose_del_set(client, args)
    vacios = imprimir_desglose(desglose, pares_activos(args))
    total = len(desglose)
    if vacios:
        print(f"\n  PARA: {len(vacios)} pares de oro no tienen ninguna "
              f"mención en esta corrida.\n  El set mediría menos pares de "
              f"los que dice. Arregla PARES_ORO antes de pagar.")
        return 3
    pin, pout = tin / max(n, 1), tout / max(n, 1)
    proy = costo(pin * total, pout * total, args.precio_in, args.precio_out,
                 batch=True)
    proy_sin = costo(pin * total, pout * total, args.precio_in,
                     args.precio_out, batch=False)
    print(f"\nPROYECCIÓN DEL PILOTO ({total} menciones del set de evaluación)")
    print(f"  en batch (−{DESCUENTO_BATCH:.0%}): US$ {proy:.4f}")
    print(f"  sincrónico (referencia): US$ {proy_sin:.4f}")
    if proy > args.tope:
        print(f"\n  PARA: la proyección US$ {proy:.4f} supera el tope "
              f"US$ {args.tope:.2f}. No se despacha.")
        return 3
    if ilegibles or fallos > args.fallos_tolerados:
        print(f"\n  HUMO FALLÓ: {fallos} fallos (tolerados "
              f"{args.fallos_tolerados}) y {ilegibles} ilegibles. "
              f"No se despacha.")
        return 2
    print(f"\n  HUMO OK. Proyección bajo el tope. Se puede despachar.")
    return 0


def desglose_del_set(client, args) -> list[dict]:
    sql = JBQ.casos_del_set_sql(args.project, args.dataset,
                                JD.pares_sql_valores(pares_activos(args)))
    return consultar(client, sql, {
        "matcher_version": args.matcher_version, "run_id": args.run_id,
        "juez_version": "__ninguno__", "por_par": args.por_par})


def total_del_set(client, args) -> int:
    return len(desglose_del_set(client, args))


def imprimir_desglose(filas, pares) -> list[tuple[str, str]]:
    """Cuántas menciones aporta cada par, y **cuáles aportan cero**.

    Un par de oro que no existe en la corrida pedida no rompe nada: el set
    simplemente sale más chico, y el total se ve igual de razonable. Pasó de
    verdad — tres pares verificados a mano (`andina × mineras`,
    `vsp × vinas`, `vsp × transporte-publico`) existen solo en las corridas
    POC, bajo `category_id` que después se renombraron. Sin esta lista el
    piloto habría medido 17 pares creyendo que medía 20.
    """
    por_par = collections.Counter(
        (f["brand_id"], f["categoria_respuesta"]) for f in filas)
    vacios = []
    print(f"  {'par':48s} {'n':>4s}  oro")
    for par in sorted(pares):
        n = por_par.get(par, 0)
        oro = {True: "SÍ", False: "NO"}.get(pares[par], "—")
        print(f"  {par[0] + ' × ' + par[1]:48s} {n:4d}  {oro}"
              + ("   <-- VACÍO en esta corrida" if n == 0 else ""))
        if n == 0:
            vacios.append(par)
    pos = sum(n for par, n in por_par.items() if pares[par] is True)
    neg = sum(n for par, n in por_par.items() if pares[par] is False)
    print(f"  total {pos + neg} menciones · {pos} positivas / {neg} negativas")
    return vacios


# --------------------------------------------------------------------------
# Pre-flight / despacho / recolección
# --------------------------------------------------------------------------

def preflight(juez: Juez, clave: str) -> tuple[bool, str]:
    """Una llamada real con NUESTRA cuenta. Listar el modelo no alcanza (D19)."""
    caso = Caso(
        mencion_id="preflight", response_id="-", run_id="-",
        matcher_version="-", brand_id="lider",
        marca_nombre="Líder (también: Walmart Chile, Hiper Líder)",
        marca_sector="es uno de los supermercados en Chile",
        mencion="Líder", pos_char=5,
        answer_text="BCI Líder en activos y colocaciones del sistema bancario.",
        platform="-", categoria_respuesta=None)
    v, err, uso, modelo = llamada_sincronica(juez, clave, caso)
    if v is None:
        return False, err
    return True, (f"modelo efectivo={modelo!r} · veredicto="
                  f"{v.es_la_marca}/{v.confianza}/{v.modo} · "
                  f"tokens={uso.get('prompt_tokens')}+{uso.get('completion_tokens')}")


def despachar_openai(juez, clave, lineas, etiqueta):
    cuerpo = ("\n".join(json.dumps(l, ensure_ascii=False) for l in lineas)
              ).encode("utf-8")
    borde = "----segunlaia%d" % time.time()
    partes = [f"--{borde}\r\nContent-Disposition: form-data; "
              f'name="purpose"\r\n\r\nbatch\r\n'.encode(),
              f"--{borde}\r\nContent-Disposition: form-data; name=\"file\"; "
              f'filename="entrada.jsonl"\r\n'
              f"Content-Type: application/jsonl\r\n\r\n".encode(),
              cuerpo, f"\r\n--{borde}--\r\n".encode()]
    st, r = _http("POST", "https://api.openai.com/v1/files",
                  {**_oa(clave),
                   "Content-Type": f"multipart/form-data; boundary={borde}"},
                  binario=b"".join(partes))
    if st != 200:
        raise SystemExit(f"subida del archivo falló: HTTP {st} {str(r)[:400]}")
    print(f"archivo subido: {r['id']} ({len(cuerpo)/1e6:.2f} MB, "
          f"{len(lineas)} pedidos)")
    st, r = _http("POST", "https://api.openai.com/v1/batches",
                  {**_oa(clave), "Content-Type": "application/json"},
                  {"input_file_id": r["id"], "endpoint": "/v1/chat/completions",
                   "completion_window": "24h",
                   "metadata": {"proyecto": ETIQUETA, "juez": juez.nombre,
                                "juez_version": juez.juez_version,
                                "etiqueta": etiqueta}})
    if st != 200:
        raise SystemExit(f"creación del batch falló: HTTP {st} {str(r)[:400]}")
    return r["id"], r["status"]


def buscar_batch(juez, clave, etiqueta):
    """El batch más reciente de este juez, recuperado del proveedor.
    Sin archivo de estado local que se pueda perder."""
    st, r = _http("GET", "https://api.openai.com/v1/batches?limit=100", _oa(clave))
    if st != 200:
        raise SystemExit(f"listado de batches falló: HTTP {st} {str(r)[:300]}")
    propios = [b for b in r.get("data", [])
               if (b.get("metadata") or {}).get("proyecto") == ETIQUETA
               and (b.get("metadata") or {}).get("juez") == juez.nombre
               and (b.get("metadata") or {}).get("etiqueta") == etiqueta]
    return propios[0] if propios else None


def estado_batch(batch_id, clave):
    st, r = _http("GET", f"https://api.openai.com/v1/batches/{batch_id}",
                  _oa(clave))
    if st != 200:
        raise SystemExit(f"estado del batch falló: HTTP {st} {str(r)[:300]}")
    return r


def bajar_archivo(file_id, clave):
    st, r = _http("GET", f"https://api.openai.com/v1/files/{file_id}/content",
                  _oa(clave))
    if st != 200:
        raise SystemExit(f"descarga falló: HTTP {st} {str(r)[:300]}")
    return r if isinstance(r, str) else json.dumps(r)


def _vivo(batch):
    """¿Hay un batch de este juez que todavía sirve? Devuelve su id o None.
    No se despacha otro mientras exista: pedidos duplicados son pedidos
    pagados dos veces."""
    if not batch:
        return None
    return (batch["id"]
            if batch["status"] not in ("failed", "expired", "cancelled")
            else None)


# --------------------------------------------------------------------------
# Medición
# --------------------------------------------------------------------------

def medir(client, args) -> int:
    sql = JBQ.casos_del_set_sql(args.project, args.dataset,
                                JD.pares_sql_valores(pares_activos(args)))
    filas = consultar(client, sql, {
        "matcher_version": args.matcher_version, "run_id": args.run_id,
        "juez_version": args.juez_version, "por_par": args.por_par})
    etiquetados = [f for f in filas if f["es_la_marca"] is not None]
    print(f"SET DE EVALUACIÓN · {len(filas)} menciones · "
          f"{len(etiquetados)} con veredicto del juez\n")
    if not etiquetados:
        print("  nada que medir todavía.")
        return 1

    for f in etiquetados:
        f["oro"] = JD.etiqueta_oro(f["brand_id"], f["categoria_respuesta"],
                                   f["mencion_id"])
        assert f["oro"] is not None, f["mencion_id"]
        f["ok"] = (f["es_la_marca"] == f["oro"])

    n = len(etiquetados)
    ok = sum(f["ok"] for f in etiquetados)
    print(f"EXACTITUD GLOBAL (a): {ok}/{n} = {ok/n:.1%}\n")

    print("POR CLASE")
    for clase, nombre in ((True, "SÍ es la marca"), (False, "NO es la marca")):
        sub = [f for f in etiquetados if f["oro"] is clase]
        if not sub:
            continue
        a = sum(f["ok"] for f in sub)
        print(f"  {nombre:16s} n={len(sub):4d}  exactitud {a/len(sub):6.1%} "
              f"({a}/{len(sub)})")
    # Precisión/recall de la clase positiva: es la que decide si el juez
    # sirve para limpiar menciones (un falso negativo borra una mención real).
    vp = sum(1 for f in etiquetados if f["oro"] and f["es_la_marca"])
    fp = sum(1 for f in etiquetados if not f["oro"] and f["es_la_marca"])
    fn = sum(1 for f in etiquetados if f["oro"] and not f["es_la_marca"])
    if vp + fp:
        print(f"  precisión(SÍ) = {vp/(vp+fp):.1%}   recall(SÍ) = "
              f"{vp/max(vp+fn,1):.1%}")

    print("\nPOR NIVEL DE CONFIANZA  (lo que importa: un error en 'alta' no sirve)")
    for conf in ("alta", "media", "baja"):
        sub = [f for f in etiquetados if f["confianza"] == conf]
        if not sub:
            print(f"  {conf:6s} n=   0")
            continue
        a = sum(f["ok"] for f in sub)
        print(f"  {conf:6s} n={len(sub):4d} ({len(sub)/n:5.1%} del set)  "
              f"exactitud {a/len(sub):6.1%}  errores {len(sub)-a}")

    print("\nTASA DE ACEPTACIÓN POR SUPERFICIE  (chequeo de sesgo: gpt-6-luna "
          "\n  es de la misma familia que chatgpt y copilot)")
    por_plat = collections.defaultdict(list)
    for f in etiquetados:
        por_plat[f["platform"]].append(f)
    print(f"  {'superficie':16s} {'n':>5s} {'acepta':>8s} {'oro SÍ':>8s} "
          f"{'exactitud':>10s}")
    for plat in sorted(por_plat, key=lambda p: -len(por_plat[p])):
        sub = por_plat[plat]
        acepta = sum(1 for f in sub if f["es_la_marca"]) / len(sub)
        oro_si = sum(1 for f in sub if f["oro"]) / len(sub)
        exac = sum(f["ok"] for f in sub) / len(sub)
        print(f"  {plat:16s} {len(sub):5d} {acepta:8.1%} {oro_si:8.1%} "
              f"{exac:10.1%}")
    print("  `oro SÍ` es la proporción de positivos REALES en esa superficie: "
          "\n  sin esa columna, una tasa de aceptación distinta se confunde "
          "con\n  una mezcla de casos distinta.")

    print("\nMODO (b) — exactitud solo donde el modo se verificó a mano")
    con_oro = [f for f in etiquetados
               if (f["brand_id"], f["categoria_respuesta"]) in MODO_ORO]
    if con_oro:
        for par in sorted(MODO_ORO):
            sub = [f for f in con_oro
                   if (f["brand_id"], f["categoria_respuesta"]) == par]
            if not sub:
                continue
            esperado = MODO_ORO[par]
            a = sum(1 for f in sub if f["modo"] == esperado)
            print(f"  {par[0]} × {par[1]:24s} oro={esperado:11s} "
                  f"n={len(sub):3d} acierto {a/len(sub):6.1%}")
    print("  distribución de `modo` en el resto del set (descriptiva, "
          "sin oro):")
    resto = collections.Counter(
        f["modo"] for f in etiquetados
        if (f["brand_id"], f["categoria_respuesta"]) not in MODO_ORO)
    for m, c in resto.most_common():
        print(f"    {m:12s} {c}")
    return 0


def auditar(client, args) -> int:
    """Imprime, con su fragmento, cada mención donde el juez DISCREPA del oro.

    Existe porque el oro es por par y verificado sobre una muestra: una
    discrepancia puede ser el juez equivocándose o el par mal etiquetado, y
    desde el número no se distinguen. Leer las discrepancias da la cota
    superior; el número contra el oro de par es la inferior. Las dos se
    reportan, nunca una sola.
    """
    sql = """
WITH universo AS (
  SELECT m.mencion_id, m.brand_id, r.category_id AS categoria_respuesta,
         r.platform, m.mencion, m.pos_char, r.answer_text,
         ROW_NUMBER() OVER (
           PARTITION BY m.brand_id, r.category_id
           ORDER BY FARM_FINGERPRINT(m.mencion_id)) AS rn
  FROM `{p}.{d}.menciones` m
  JOIN `{p}.{d}.raw_responses` r USING (response_id)
  WHERE m.matcher_version = @matcher_version AND m.run_id = @run_id
    AND r.level = 'category' AND r.status = 'ok'
    AND (m.brand_id, r.category_id) IN ({pares})
)
SELECT u.*, v.es_la_marca, v.confianza, v.modo
FROM universo u
JOIN `{p}.{d}.{t}` v USING (mencion_id)
WHERE u.rn <= @por_par AND v.juez_version = @juez_version
""".format(p=args.project, d=args.dataset, t=JBQ.TABLA,
           pares=JD.pares_sql_valores(pares_activos(args)))
    filas = consultar(client, sql, {
        "matcher_version": args.matcher_version, "run_id": args.run_id,
        "juez_version": args.juez_version, "por_par": args.por_par})
    if args.todas:
        disc = filas
    else:
        disc = [f for f in filas
                if f["es_la_marca"] != JD.etiqueta_oro(
                    f["brand_id"], f["categoria_respuesta"], f["mencion_id"])]
    print(f"{len(disc)} discrepancias sobre {len(filas)} menciones "
          f"({len(disc)/max(len(filas),1):.1%})\n")
    for f in sorted(disc, key=lambda x: (x["brand_id"],
                                         x["categoria_respuesta"])):
        oro = JD.etiqueta_oro(f["brand_id"], f["categoria_respuesta"],
                              f["mencion_id"])
        print(f"— {f['brand_id']} × {f['categoria_respuesta']} "
              f"[{f['platform']}] oro={oro} juez={f['es_la_marca']} "
              f"conf={f['confianza']} modo={f['modo']}")
        print(f"  id={f['mencion_id']}")
        print(f"  {JD.resumen_fragmento(JD.ventana(f['answer_text'], f['pos_char'], f['mencion'], 130), 290)}\n")
    return 0


# --------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--juez", default="gpt-6-luna", choices=sorted(JUECES))
    ap.add_argument("--humo", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--despachar", action="store_true")
    ap.add_argument("--recoger", action="store_true")
    ap.add_argument("--medir", action="store_true")
    ap.add_argument("--todas", action="store_true",
                    help="con --auditar, imprime TODAS las menciones y no "
                         "solo las discrepancias (el set difícil no tiene "
                         "oro de par, así que no hay discrepancia que filtrar)")
    ap.add_argument("--auditar", action="store_true",
                    help="imprime cada discrepancia juez/oro con su fragmento")
    ap.add_argument("--crear-tabla", action="store_true")
    ap.add_argument("--batch-id", default=None)
    ap.add_argument("--etiqueta", default="piloto-v1")
    ap.add_argument("--set", default="oro", choices=("oro", "dificiles"),
                    help="'oro' = set limpio con etiqueta por par; "
                         "'dificiles' = los dos pares que se sabe mezclados")
    ap.add_argument("--por-par", type=int, default=20,
                    help="menciones por par de oro (el set es la suma)")
    ap.add_argument("--humo-por-par", type=int, default=1)
    ap.add_argument("--fallos-tolerados", type=int, default=1)
    ap.add_argument("--tope", type=float, default=5.0,
                    help="US$ máximos del piloto; si la proyección lo supera, para")
    ap.add_argument("--precio-in", type=float, default=PRECIO_IN_POR_M)
    ap.add_argument("--precio-out", type=float, default=PRECIO_OUT_POR_M)
    ap.add_argument("--run-id", default=RUN_ID)
    # OBLIGATORIA, sin default: este script LEE `menciones` (C10) y paga
    # etiquetas contra lo que lee. Hoy conviven `alias-v4` pelado y
    # `alias-v4+u-5c8d9a914c33`; un default elegiría uno de los dos en
    # silencio y las etiquetas pagadas quedarían atadas a un corpus que no es
    # el que se creía. El valor escrito a mano queda en el log de la corrida,
    # que es lo que permite auditar después sobre qué versión se juzgó.
    ap.add_argument("--matcher-version", required=True)
    ap.add_argument("--project", default=PROJECT)
    ap.add_argument("--dataset", default=DATASET)
    args = ap.parse_args(argv)

    juez = JUECES[args.juez]
    args.juez_version = juez.juez_version
    print(f"juez {juez.nombre} · modelo {juez.modelo} · "
          f"version {juez.juez_version}")
    pares = pares_activos(args)
    if args.set == "oro":
        print(f"set ORO: {len(pares)} pares verificados a mano "
              f"({sum(1 for v in pares.values() if v)} positivos / "
              f"{sum(1 for v in pares.values() if v is False)} negativos), "
              f"hasta {args.por_par} menciones por par\n")
    else:
        print(f"set DIFÍCIL: {len(pares)} pares que se sabe MEZCLADOS "
              f"(sin etiqueta de par), hasta {args.por_par} por par\n")

    from google.cloud import bigquery
    client = bigquery.Client(project=args.project)

    if args.crear_tabla:
        client.query(JBQ.create_table_sql(args.project, args.dataset)).result()
        print(f"tabla {args.project}.{args.dataset}.{JBQ.TABLA} lista")
        if not (args.humo or args.despachar or args.recoger or args.medir):
            return 0

    if args.set != "oro" and args.humo:
        ap.error("--humo solo vale sobre el set de oro: el humo compara "
                 "contra etiquetas fijadas ANTES de pagar, y las del set "
                 "difícil se leyeron después de ver los veredictos")

    if args.auditar:
        return auditar(client, args)

    if args.medir:
        return medir(client, args)

    clave = secreto(juez.secreto)

    if args.humo:
        return humo(juez, clave, client, args)

    if args.preflight or args.despachar:
        ok, detalle = preflight(juez, clave)
        print(f"PRE-FLIGHT: {'OK' if ok else 'FALLÓ'} · {detalle}")
        if not ok:
            print("\nNo se despacha nada. Un modelo listado en el catálogo no "
                  "es un modelo servido a esta cuenta (D19).")
            return 2
        if args.preflight and not args.despachar:
            return 0

    if args.despachar:
        existente = buscar_batch(juez, clave, args.etiqueta)
        vivo = _vivo(existente)
        if vivo:
            print(f"YA HAY un batch de este juez: {vivo}. No se despacha otro.")
            print(f"  recoge con: --juez {juez.nombre} --recoger")
            return 0
        catalogo = catalogo_marcas()
        sql = JBQ.casos_pendientes_sql(args.project, args.dataset,
                                       JD.pares_sql_valores(pares_activos(args)))
        filas = consultar(client, sql, {
            "matcher_version": args.matcher_version, "run_id": args.run_id,
            "juez_version": juez.juez_version, "por_par": args.por_par})
        if not filas:
            print("no hay casos pendientes: el set ya está completo para esta "
                  "versión del juez. Nada que pagar.")
            return 0
        casos = casos_desde_filas(filas, catalogo)
        print(f"{len(casos)} casos PENDIENTES (anti-join contra "
              f"{JBQ.TABLA}: lo ya pagado no se vuelve a pedir)")
        lineas = [JD.linea_batch(juez, c) for c in casos]
        ids = {l["custom_id"] for l in lineas}
        assert len(ids) == len(lineas), \
            "custom_id repetido: los resultados no se podrían indexar"
        bid, estado = despachar_openai(juez, clave, lineas, args.etiqueta)
        print(f"BATCH DESPACHADO: {bid} ({estado})")
        print(f"  recoge con: python -m scripts.juez_desambiguacion "
              f"--juez {juez.nombre} --recoger --etiqueta {args.etiqueta}")
        return 0

    if args.recoger:
        bid = args.batch_id
        if bid is None:
            b = buscar_batch(juez, clave, args.etiqueta)
            if b is None:
                print("no hay batch de este juez en el proveedor")
                return 1
            bid = b["id"]
        b = estado_batch(bid, clave)
        print(f"batch {bid} · estado {b['status']} · {b.get('request_counts')}")
        if b["status"] != "completed":
            print("todavía no está listo. Vuelve a correr esto mismo más tarde: "
                  "el id se recupera solo desde el proveedor.")
            return 4
        catalogo = catalogo_marcas()
        # Para armar las filas hace falta el caso completo (texto incluido),
        # y hace falta el set ENTERO y no solo lo pendiente: los veredictos
        # que llegan son los del despacho, que corrió antes de que se
        # escribiera nada. De ahí el `juez_version` imposible: apaga el
        # anti-join sin duplicar la consulta.
        sql_full = JBQ.casos_pendientes_sql(args.project, args.dataset,
                                            JD.pares_sql_valores(pares_activos(args)))
        filas = consultar(client, sql_full, {
            "matcher_version": args.matcher_version, "run_id": args.run_id,
            "juez_version": "__ninguno__", "por_par": args.por_par})
        casos = {c.mencion_id: c
                 for c in casos_desde_filas(filas, catalogo)}
        contenido = bajar_archivo(b["output_file_id"], clave)
        resumen = None
        escritas = 0
        for lote, resumen in JD.procesar_salida_batch(
                contenido.splitlines(), juez, casos, bid, args.etiqueta):
            if lote:
                print(f"  escribiendo {len(lote)} filas…", flush=True)
                escritas += JBQ.escribir(client, args.project, args.dataset, lote)
        print(f"LISTO · {resumen.leidos} veredictos leídos · "
              f"{resumen.ilegibles} ilegibles · {resumen.sin_caso} sin caso")
        print(f"  filas nuevas en {JBQ.TABLA}: {escritas}")
        real = costo(resumen.tokens_in, resumen.tokens_out,
                     args.precio_in, args.precio_out, batch=True)
        print(f"  COSTO MEDIDO del batch: {resumen.tokens_in} in / "
              f"{resumen.tokens_out} out → US$ {real:.4f} "
              f"(precios US$ {args.precio_in}/1M in, "
              f"US$ {args.precio_out}/1M out, batch -{DESCUENTO_BATCH:.0%})")
        print(f"  mide con: python -m scripts.juez_desambiguacion "
              f"--juez {juez.nombre} --medir")
        return 0

    ap.error("pasa --humo, --preflight, --despachar, --recoger o --medir")


if __name__ == "__main__":
    sys.exit(main())
