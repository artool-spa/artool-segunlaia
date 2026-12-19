#!/usr/bin/env python
"""Piloto del juez de polaridad (D56).

    python -m scripts.polaridad_piloto --humo --n 8
    python -m scripts.polaridad_piloto --muestra        # arma y describe el set

**El humo es sincrónico a propósito.** El batch solo cambia el PRECIO, no los
tokens: `usage` devuelve lo mismo por las dos vías, y un humo en batch tarda
hasta 24 h, que es exactamente lo que un humo no puede tardar. Lo que el humo
sincrónico NO verifica es la forma del endpoint de batch de cada proveedor —
eso va declarado como pendiente en el reporte, no dado por bueno.

**No escribe en BigQuery.** El piloto necesita su propia tabla y la creación
está a la espera de la señal del operador (instrucción explícita: no tocar
`dimension_marca`, `detalle_presencia` ni `visibilidad_marca`, y avisar antes
de crear una tabla propia). Mientras tanto el humo deja su salida en un JSONL
bajo `entregables/`, que está versionado: `/private/tmp` se borra solo y una
etiqueta pagada que se pierde se paga dos veces.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import random
import sys
import time
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from scripts import _destino
from segunlaia.scoring import polaridad as P

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RUN_ID = "beta-v1-20261119"
MATCHER = "alias-v4+u-5c8d9a914c33"
RAIZ = pathlib.Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------- red

def secreto(nombre: str) -> str:
    """La clave `nombre` (p. ej. `OPENAI_API_KEY`): de Secret Manager del
    proyecto y, solo si Secret Manager no la tiene o no está disponible (sin
    el secreto, sin permiso, sin la API o sin la biblioteca), de la variable
    de entorno del mismo nombre.

    Secret Manager gana a propósito: los jobs declaran esas variables, y una
    clave vieja en el entorno no debe reemplazar en silencio la vigente.
    """
    import os

    from google.api_core import exceptions as gexc
    from google.auth.exceptions import DefaultCredentialsError
    try:
        from google.cloud import secretmanager
        sm = secretmanager.SecretManagerServiceClient()
        return sm.access_secret_version(request={
            "name": f"projects/{PROJECT}/secrets/{nombre}/versions/latest"
        }).payload.data.decode().strip()
    except (ImportError, gexc.NotFound, gexc.PermissionDenied,
            DefaultCredentialsError):
        valor = (os.environ.get(nombre) or "").strip()
        if valor:
            return valor
        raise


def _post(url, headers, cuerpo, timeout=300):
    req = urllib.request.Request(
        url, data=json.dumps(cuerpo).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:700]


def llamada(juez: P.JuezPol, clave: str, caso: P.RespuestaCaso):
    """Devuelve `(texto_crudo, usage, modelo_efectivo, error)`.

    `usage` sale del proveedor, no de una estimación de largo: D52 midió que
    estimar por texto sale 2× corto, y la causa fue estructural.
    """
    if juez.proveedor == "openai":
        st, r = _post("https://api.openai.com/v1/chat/completions",
                      {"Authorization": f"Bearer {clave}"},
                      P.cuerpo_openai(juez, caso))
        if st != 200:
            return None, {}, None, f"HTTP {st}: {str(r)[:400]}"
        u = r.get("usage") or {}
        return (r["choices"][0]["message"]["content"],
                {"in": u.get("prompt_tokens", 0),
                 "out": u.get("completion_tokens", 0),
                 "razonamiento": ((u.get("completion_tokens_details") or {})
                                  .get("reasoning_tokens", 0))},
                r.get("model"), None)

    if juez.proveedor == "google":
        # ⚠️ La llave de Google viaja en la URL porque su API no acepta
        # header. OpenAI y Anthropic van por header y son seguras por
        # construcción; ésta no.
        # **Esta cadena NUNCA se imprime ni va en un mensaje de error.**
        # Para depurar, usar PB.url_segura(), que enmascara el ?key=.
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{juez.modelo}:generateContent?key={clave}")
        st, r = _post(url, {}, P.cuerpo_google(juez, caso))
        if st != 200:
            return None, {}, None, f"HTTP {st}: {str(r)[:400]}"
        u = r.get("usageMetadata") or {}
        uso = {"in": u.get("promptTokenCount", 0),
               # `candidatesTokenCount` NO incluye los tokens de razonamiento
               # en los modelos 3.x: se facturan como salida y vienen en
               # `thoughtsTokenCount`. Sumarlos acá es la diferencia entre el
               # costo medido y el costo facturado.
               "out": (u.get("candidatesTokenCount", 0)
                       + u.get("thoughtsTokenCount", 0)),
               "razonamiento": u.get("thoughtsTokenCount", 0)}
        try:
            texto = r["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError):
            return None, uso, r.get("modelVersion"), f"sin texto: {str(r)[:300]}"
        return texto, uso, r.get("modelVersion"), None

    if juez.proveedor == "anthropic":
        cuerpo = {"model": juez.modelo, "max_tokens": 8000,
                  "system": P.INSTRUCCION_POL,
                  "messages": [{"role": "user",
                                "content": P.mensaje_usuario(caso)}],
                  "output_config": {"format": {"type": "json_schema",
                                               "schema": P.SCHEMA_POL}}}
        st, r = _post("https://api.anthropic.com/v1/messages",
                      {"x-api-key": clave, "anthropic-version": "2023-06-01"},
                      cuerpo)
        if st != 200:
            return None, {}, None, f"HTTP {st}: {str(r)[:400]}"
        u = r.get("usage") or {}
        uso = {"in": u.get("input_tokens", 0),
               "out": u.get("output_tokens", 0), "razonamiento": 0}
        texto = next((b.get("text") for b in r.get("content", [])
                      if b.get("type") == "text"), None)
        if texto is None:
            return None, uso, r.get("model"), f"sin texto: {str(r)[:300]}"
        return texto, uso, r.get("model"), None

    if juez.proveedor == "perplexity":
        cuerpo = {"model": juez.modelo,
                  "messages": [{"role": "system", "content": P.INSTRUCCION_POL},
                               {"role": "user",
                                "content": P.mensaje_usuario(caso)}],
                  "temperature": 0,
                  "response_format": {"type": "json_schema",
                                      "json_schema": {"schema": P.SCHEMA_POL}}}
        st, r = _post("https://api.perplexity.ai/chat/completions",
                      {"Authorization": f"Bearer {clave}"}, cuerpo)
        if st != 200:
            return None, {}, None, f"HTTP {st}: {str(r)[:400]}"
        u = r.get("usage") or {}
        # `cost.request_cost` es el cargo fijo por llamada, al margen de los
        # tokens. Se guarda aparte: sumarlo a los tokens lo haría invisible.
        uso = {"in": u.get("prompt_tokens", 0),
               "out": u.get("completion_tokens", 0), "razonamiento": 0,
               "fijo": ((u.get("cost") or {}).get("request_cost") or 0.0)}
        try:
            texto = r["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None, uso, r.get("model"), f"sin texto: {str(r)[:300]}"
        return texto, uso, r.get("model"), None

    raise ValueError(f"proveedor desconocido: {juez.proveedor}")


# ------------------------------------------------------------------ BigQuery

#: Las respuestas con sus apariciones (`atribucion.apariciones_sql`): las del
#: matcher y las asignadas por una persona, cada una con su ancla. `{apariciones}`
#: se llena con esa subconsulta, que toma `@run_id` y `@matcher_version`.
SQL_RESPUESTAS = """
SELECT r.response_id, r.platform, r.category_id, r.reactivo_id, r.answer_text,
  ARRAY_AGG(STRUCT(m.mencion_id AS mencion_id, m.brand_id AS brand_id,
                   m.mencion AS mencion, m.pos_char AS pos_char,
                   m.veces AS veces, m.origen AS origen)
            ORDER BY m.pos_char, m.brand_id) AS menciones
FROM `{p}.{d}.raw_responses` r
JOIN {apariciones} m ON m.response_id = r.response_id
WHERE r.run_id=@run_id AND r.level='category' AND r.status='ok'
  AND r.reactivo_id IN UNNEST(@reactivos)
GROUP BY 1,2,3,4,5
"""


def sql_respuestas(project: str, dataset: str) -> str:
    from segunlaia.scoring.atribucion import apariciones_sql
    return SQL_RESPUESTAS.format(p=project, d=dataset,
                                 apariciones=apariciones_sql(project, dataset))


def traer(reactivos: list[str], matcher: str) -> list[P.RespuestaCaso]:
    from google.cloud import bigquery
    from segunlaia.config import DATA_DIR, load_alpha_brands
    nombres = {b.brand_id: b.name
               for b in load_alpha_brands(DATA_DIR / "brands.alpha.yaml")}
    c = bigquery.Client(project=PROJECT)
    job = c.query(sql_respuestas(PROJECT, DATASET),
                  job_config=bigquery.QueryJobConfig(query_parameters=[
                      bigquery.ScalarQueryParameter("run_id", "STRING", RUN_ID),
                      bigquery.ScalarQueryParameter("matcher_version", "STRING",
                                                    matcher),
                      bigquery.ArrayQueryParameter("reactivos", "STRING",
                                                   reactivos)]))
    casos = []
    for f in job.result():
        ms = tuple(P.MencionCaso(
            brand_id=m["brand_id"], marca_nombre=nombres.get(m["brand_id"],
                                                             m["brand_id"]),
            mencion=m["mencion"], pos_char=m["pos_char"],
            mencion_id=m["mencion_id"],
            veces=P.veces_de(m)) for m in f["menciones"])
        casos.append(P.RespuestaCaso(
            response_id=f["response_id"], run_id=RUN_ID,
            reactivo_id=f["reactivo_id"], platform=f["platform"],
            categoria=f["category_id"], answer_text=f["answer_text"],
            menciones=ms, matcher_version=matcher))
    return casos


# ------------------------------------------------------------------- muestra

def estrato(caso: P.RespuestaCaso) -> str:
    """El estrato de una RESPUESTA, derivado de sus menciones.

    La unidad de la llamada es la respuesta, así que el muestreo tiene que ser
    por respuesta — pero el estrato que importa es el de las menciones, porque
    el 1.418/6.559 **no está repartido parejo**: una muestra uniforme de
    respuestas subestima el desacuerdo justo donde la regla es más frágil.
    """
    etqs = {P.corte(caso.answer_text, m.pos_char,
                    P.encabezados(caso.answer_text))
            for m in caso.menciones}
    if P.AFIRMA_NEG in etqs:
        return "con_negativo"
    if P.AFIRMA_POS in etqs:
        return "solo_positivo"
    return "solo_abstencion"


def muestrear(casos, cupos: dict[str, int], semilla: int = 20260919):
    """Muestra estratificada y **determinista**.

    `random.Random(semilla)` y no `random()` global: retomar el piloto tiene
    que elegir los mismos casos, o el anti-join contra lo ya escrito no sirve
    de nada y se vuelve a pagar (misma razón que el `FARM_FINGERPRINT` de C12).
    """
    por = collections.defaultdict(list)
    for c in casos:
        por[estrato(c)].append(c)
    rng = random.Random(semilla)
    out = []
    for e, cupo in sorted(cupos.items()):
        pool = sorted(por.get(e, []), key=lambda c: c.response_id)
        rng.shuffle(pool)
        out.extend(pool[:cupo])
    return sorted(out, key=lambda c: c.response_id)


# ---------------------------------------------------------------------- humo

def jueces_del_humo():
    """Todos los jueces alcanzables, de base y sonda, sin repetir.

    El humo los corre **a todos sobre todas las respuestas**, al margen de la
    regla de familia: lo que mide es la TASA de tokens de cada juez, y para eso
    hace falta que cada uno vea el mismo material. La regla de familia se
    aplica después, en el recosteo y en el consenso — si se aplicara acá, los
    jueces se medirían sobre respuestas distintas y las tasas no serían
    comparables entre sí.
    """
    vistos, out = set(), []
    for j in list(P.JUECES_PILOTO) + list(P.SONDA_FAMILIA.values()):
        if j.identidad not in vistos:
            vistos.add(j.identidad)
            out.append(j)
    return out


def humo(args) -> int:
    casos = traer(args.reactivos, args.matcher_version)
    print(f"corpus: {len(casos)} respuestas con menciones · "
          f"reactivos={args.reactivos} · run_id={RUN_ID!r} · "
          f"matcher_version={args.matcher_version!r}")

    muestra = muestrear(casos, {"con_negativo": args.n,
                                "solo_positivo": args.n,
                                "solo_abstencion": args.n})
    jueces = jueces_del_humo()
    print(f"humo: {len(muestra)} respuestas, "
          f"{sum(len(c.menciones) for c in muestra)} menciones, "
          f"{len(jueces)} jueces\n")

    claves, caidos = {}, {}
    for j in jueces:
        try:
            claves[j.identidad] = secreto(j.secreto)
        except Exception as e:
            # **El TIPO, no el `str()`.** `except Exception` atrapa también
            # las excepciones de `google-cloud-secret-manager` y de los
            # clientes de los tres proveedores, y el formato de esos mensajes
            # no lo controlamos: pueden traer la ruta del recurso, la URL con
            # sus parámetros o material de credencial, y el día que cambien
            # de formato nadie se entera. El `[:120]` no protegía: no hay
            # ninguna razón para que lo sensible esté después del carácter
            # 120. Este camino corrió hoy 220 veces, con la llave de
            # Anthropic vencida.
            caidos[j.identidad] = f"secreto {j.secreto}: {type(e).__name__}"
    tot = {j.identidad: {"in": 0, "out": 0, "raz": 0, "fijo": 0.0, "men": 0,
                         "resp": 0, "ileg": 0, "err": 0, "seg": 0.0,
                         "efectivo": None, "juez": j} for j in jueces}
    filas = []

    for caso in muestra:
        heads = P.encabezados(caso.answer_text)
        _, orden = P.marcar(caso.answer_text, caso.menciones)
        regla = {i: P.corte(caso.answer_text, m.pos_char, heads)
                 for i, m in enumerate(orden, start=1)}
        vered: dict[int, dict[str, str]] = collections.defaultdict(dict)
        sonda_v: dict[int, str] = {}
        elegibles = {j.identidad for j in P.jueces_de(caso.platform)}
        la_sonda = P.sonda_de(caso.platform)
        print(f"  {caso.response_id[:12]} {caso.platform:15s} "
              f"{caso.categoria:22s} {len(orden):3d} menciones "
              f"({len(caso.answer_text)} chars, estrato={estrato(caso)})")
        for juez in jueces:
            if juez.identidad in caidos:
                continue
            t0 = time.time()
            crudo, uso, efectivo, err = llamada(juez, claves[juez.identidad], caso)
            dt = time.time() - t0
            t = tot[juez.identidad]
            t["seg"] += dt
            t["in"] += uso.get("in", 0)
            t["out"] += uso.get("out", 0)
            t["raz"] += uso.get("razonamiento", 0)
            t["fijo"] += uso.get("fijo", 0.0)
            t["efectivo"] = efectivo or t["efectivo"]
            rol = ("base" if juez.identidad in elegibles
                   else ("SONDA" if la_sonda and juez.identidad == la_sonda.identidad
                         else "fuera"))
            if err:
                t["err"] += 1
                print(f"      {juez.nombre:6s} {rol:5s} ERROR {err[:120]}")
                continue
            try:
                pol = P.parsear(crudo, len(orden))
            except P.SalidaIlegible as e:
                t["ileg"] += 1
                print(f"      {juez.nombre:6s} {rol:5s} ILEGIBLE {e}")
                continue
            t["resp"] += 1
            t["men"] += len(pol)
            for i, v in pol.items():
                if rol == "base":
                    vered[i][P.juez_version(juez)] = v
                elif rol == "SONDA":
                    sonda_v[i] = v
            d = collections.Counter(x.polaridad for x in pol.values())
            n_nem = sum(1 for x in pol.values() if x.no_es_la_marca)
            print(f"      {juez.nombre:6s} {rol:5s} {dt:5.1f}s "
                  f"in={uso['in']:5d} out={uso['out']:5d} "
                  f"raz={uso.get('razonamiento',0):5d} "
                  f"fijo={uso.get('fijo',0):.4f} {dict(d)}"
                  + (f" · no_es_la_marca={n_nem}" if n_nem else ""))

        for i, m in enumerate(orden, start=1):
            c = P.consenso(vered.get(i, {}))
            filas.append({
                "ancla_id": P.ancla_id(caso.run_id, caso.response_id,
                                       m.brand_id, m.pos_char),
                "response_id": caso.response_id, "brand_id": m.brand_id,
                "pos_char": m.pos_char, "mencion": m.mencion,
                "platform": caso.platform, "reactivo_id": caso.reactivo_id,
                "categoria": caso.categoria,
                "regla": regla[i], "veredictos": vered.get(i, {}),
                "sonda": sonda_v.get(i),
                "polaridad": c.polaridad,
                "motivo_pendiente": c.motivo_pendiente,
                "acuerdo": c.acuerdo,
            })

    salida = RAIZ / "entregables" / "polaridad-humo.jsonl"
    salida.parent.mkdir(exist_ok=True)
    salida.write_text("\n".join(json.dumps(f, ensure_ascii=False)
                                for f in filas) + "\n")
    print(f"\n  salida: {salida.relative_to(RAIZ)} ({len(filas)} menciones)")
    if caidos:
        print("\n  JUECES CAÍDOS (no se midieron):")
        for k, v in caidos.items():
            print(f"    {k}: {v}")

    tasas = {}
    for ident, t in tot.items():
        if t["resp"]:
            tasas[ident] = P.TasaMedida(t["in"] / t["resp"],
                                        t["out"] / t["resp"], medida=True)
    guardar_tasas(tasas, tot)
    return informe(tot, tasas, filas, casos, args)


ARCHIVO_TASAS = "entregables/polaridad-tasas.json"


def ya_pagado(client):
    """`{(ancla_id, juez_version)}` ya escrito para esta corrida y política.

    **Anti-join, no marca de agua.** `ancla_id` es un SHA-256: una fila nueva
    cae en una posición uniformemente aleatoria del orden, así que una marca de
    agua saltaría filas en silencio y reportaría «0 pendientes», que es
    exactamente como se ve un job terminado.

    Se trae entero a memoria a propósito: con 111.776 menciones × 4 jueces el
    conjunto cabe de sobra, y una consulta por respuesta multiplicaría el costo
    de BigQuery por el número de respuestas.
    """
    from google.cloud import bigquery
    from segunlaia.scoring import polaridad_bq as PBQ
    sql = PBQ.anclas_escritas_sql(PROJECT, DATASET)
    job = client.query(sql, job_config=bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("run", "STRING", RUN_ID)]))
    return {(f["ancla_id"], f["juez_version"]) for f in job.result()}


def falta(caso, orden, juez, pagado) -> bool:
    """¿Este juez tiene algo que hacer en esta respuesta?

    Basta **una** mención sin veredicto para que valga la llamada: la unidad
    de cobro es la respuesta y el juez las clasifica todas de una. Pedir que
    falten todas dejaría menciones sin etiquetar para siempre.
    """
    jv = P.juez_version(juez)
    return any((P.ancla_id(caso.run_id, caso.response_id, m.brand_id,
                           m.pos_char), jv) not in pagado for m in orden)


def filas_bq(caso, orden, regla, veredictos_por_juez, batch_id, etiqueta):
    """Una fila por (ancla, juez). El consenso NO se guarda: lo deriva la vista."""
    import datetime
    ahora = datetime.datetime.now(datetime.timezone.utc).isoformat()
    pol = P.politica_piloto()
    out = []
    for juez, (pols, efectivo, rol) in veredictos_por_juez.items():
        for i, m in enumerate(orden, start=1):
            if i not in pols:
                continue
            dic = pols[i]
            a = P.ancla_id(caso.run_id, caso.response_id, m.brand_id, m.pos_char)
            out.append({
                "veredicto_id": P.veredicto_id(a, P.juez_version(juez)),
                "ancla_id": a, "run_id": caso.run_id,
                "response_id": caso.response_id, "brand_id": m.brand_id,
                "pos_char": m.pos_char, "mencion": m.mencion,
                "matcher_version": caso.matcher_version,
                "reactivo_id": caso.reactivo_id, "platform": caso.platform,
                "categoria": caso.categoria,
                "polaridad": dic.polaridad,
                "no_es_la_marca": dic.no_es_la_marca,
                "rol": rol, "regla_corte": regla[i],
                "juez_version": P.juez_version(juez), "modelo": juez.modelo,
                "modelo_efectivo": efectivo, "familia_juez": juez.familia,
                "politica_version": pol.version, "prompt_sha": P.PROMPT_SHA,
                "corte_sha": P.huella_corte(), "batch_id": batch_id,
                "etiqueta": etiqueta, "creado_en": ahora})
    return out


def guardar_tasas(tasas, tot):
    """Fusiona con lo que ya hay: **gana la medición con más respuestas**.

    La primera versión sobrescribía el archivo, y una segunda pasada que no
    corría la sonda borraba sus tasas en silencio. El síntoma no es un error:
    es un recosteo que sale más barato porque un juez desapareció del cálculo.
    """
    previo = {}
    ruta = RAIZ / ARCHIVO_TASAS
    if ruta.exists():
        previo = json.loads(ruta.read_text())
    d = {ident: {"in_por_respuesta": round(t.tokens_in_por_respuesta, 1),
                 "out_por_respuesta": round(t.tokens_out_por_respuesta, 1),
                 "medida": t.medida,
                 "respuestas_medidas": tot[ident]["resp"],
                 "modelo_efectivo": tot[ident]["efectivo"]}
         for ident, t in sorted(tasas.items())}
    for k, v in previo.items():
        if v.get("respuestas_medidas", 0) > d.get(k, {}).get("respuestas_medidas", 0):
            d[k] = v
    ruta.write_text(json.dumps(dict(sorted(d.items())), indent=2,
                               ensure_ascii=False))
    print(f"  tasas: {ARCHIVO_TASAS}")


def superficies_bq(reactivos=None):
    from google.cloud import bigquery
    c = bigquery.Client(project=PROJECT)
    filtro = ("AND r.reactivo_id IN UNNEST(@reactivos)" if reactivos else "")
    sql = f"""
    SELECT r.platform, COUNT(DISTINCT r.response_id) AS respuestas,
           COUNT(m.mencion_id) AS menciones
    FROM `{PROJECT}.{DATASET}.raw_responses` r
    JOIN `{PROJECT}.{DATASET}.menciones` m USING (response_id)
    WHERE r.run_id=@run AND r.status='ok'
      AND m.run_id=@run AND m.matcher_version=@mv {filtro}
    GROUP BY 1 ORDER BY 1
    """
    params = [bigquery.ScalarQueryParameter("run", "STRING", RUN_ID),
              bigquery.ScalarQueryParameter("mv", "STRING", MATCHER)]
    if reactivos:
        params.append(bigquery.ArrayQueryParameter("reactivos", "STRING",
                                                   reactivos))
    job = c.query(sql, job_config=bigquery.QueryJobConfig(query_parameters=params))
    return [P.Superficie(f["platform"], f["respuestas"], f["menciones"])
            for f in job.result()]


def informe(tot, tasas, filas, casos, args) -> int:
    print("\n" + "=" * 74)
    print("TASAS MEDIDAS — tokens de `usage`, por RESPUESTA (la unidad de la llamada)")
    for ident, t in sorted(tot.items()):
        j = t["juez"]
        if not t["resp"]:
            print(f"  {ident:34s} SIN MEDIR ({t['err']} errores)")
            continue
        men = max(t["men"], 1)
        print(f"  {ident:34s} efectivo={t['efectivo']!r}")
        print(f"      {t['resp']} resp OK · {t['ileg']} ilegibles · "
              f"{t['err']} errores · {t['seg']/t['resp']:.1f}s/llamada")
        print(f"      por respuesta: {t['in']/t['resp']:7.0f} in + "
              f"{t['out']/t['resp']:7.0f} out (raz {t['raz']/t['resp']:6.0f})")
        print(f"      POR MENCIÓN:   {t['in']/men:7.0f} in + {t['out']/men:7.0f} out")
        c_men = P.costo_usd(t["in"], t["out"], j, batch=True,
                            llamadas=t["resp"]) / men
        print(f"      US$/mención en batch: {c_men:.8f}"
              + (f"   (+ US$ {j.costo_fijo_por_llamada} FIJO por llamada)"
                 if j.costo_fijo_por_llamada else ""))

    print("\n" + "=" * 74)
    print("RECOSTEO — regla de familia aplicada superficie por superficie")
    for etq, reactivos in (("piloto (muestra)", None),
                           ("1.4", ["1.4"]),
                           ("1.1-1.4", ["1.1", "1.2", "1.3", "1.4"]),
                           ("CORPUS ENTERO", None)):
        if etq == "piloto (muestra)":
            continue
        sup = superficies_bq(reactivos)
        base = P.costo_corrida(sup, tasas, con_sonda=False)
        consonda = P.costo_corrida(sup, tasas, con_sonda=True)
        print(f"\n  {etq}: {base['respuestas']} respuestas / "
              f"{base['menciones']} menciones")
        print(f"    3 jueces de base (regla de familia): US$ {base['total']:.2f}"
              f"   ({base['usd_por_mencion']:.8f} /mención)")
        for k, v in base["por_juez"].items():
            print(f"        {k:34s} US$ {v:7.2f}")
        if base["sin_tasa"]:
            print(f"        SIN TASA (no medidos): {base['sin_tasa']}")
        print(f"    + sonda de familia sobre TODO:       US$ {consonda['total']:.2f}")
    print("=" * 74)

    print("\nREGLA DETERMINISTA vs. CONSENSO")
    cruce = collections.Counter((f["regla"], f["polaridad"]) for f in filas)
    for (r, p), n in sorted(cruce.items(), key=lambda t: -t[1]):
        print(f"  regla={r:16s} consenso={p:10s} {n:4d}")

    desac = [f for f in filas if f["acuerdo"] is False]
    comparables = [f for f in filas if f["acuerdo"] is not None]
    print(f"\nDESACUERDO entre jueces de base: {len(desac)}/{len(comparables)} "
          f"({len(desac)/max(len(comparables),1)*100:.1f} %)")
    por_react = collections.Counter(f["reactivo_id"] for f in comparables)
    dis_react = collections.Counter(f["reactivo_id"] for f in desac)
    for r in sorted(por_react):
        print(f"  {r}: {dis_react[r]}/{por_react[r]} "
              f"({dis_react[r]/por_react[r]*100:.1f} %)")

    con_sonda = [f for f in filas if f["sonda"] and f["acuerdo"] is True]
    discrepa = [f for f in con_sonda if f["sonda"] != f["polaridad"]]
    mas_positiva = [f for f in discrepa
                    if f["sonda"] == "positivo" and f["polaridad"] != "positivo"]
    print(f"\nSESGO DE FAMILIA (sonda vs. consenso de los de fuera, "
          f"{len(con_sonda)} menciones con consenso):")
    print(f"  la sonda discrepa en {len(discrepa)} · de ellas "
          f"{len(mas_positiva)} son la sonda siendo MÁS positiva con su casa")

    malos = [f for f in filas
             if f["regla"] == P.AFIRMA_NEG and f["polaridad"] == "positivo"]
    print(f"\nMÉTRICA PRINCIPAL (error caro): menciones del lado «evitar» "
          f"según la regla que el consenso dejó POSITIVAS: {len(malos)}")
    for f in malos[:10]:
        print(f"    {f['brand_id']} · {f['platform']} · {f['categoria']} · "
              f"pos_char={f['pos_char']}")
    return 0


#: Tasa PROYECTADA para los jueces cuya llave no responde. No es medición y
#: viaja marcada: `costo_corrida` separa `medido` de `proyectado` y el informe
#: lo imprime. Se usa la tasa de `gpt-6-luna`, que es el juez cuyo perfil de
#: salida más se parece (misma forma de prompt, mismo schema) — pero el
#: tokenizador de Anthropic es otro y la cifra puede moverse. Es una cota, no
#: un número.
def tasas_proyectadas(tasas: dict) -> dict:
    ref = tasas.get("gpt-6-luna@default")
    if ref is None:
        return tasas
    out = dict(tasas)
    for j in list(P.JUECES_PILOTO) + list(P.SONDA_FAMILIA.values()):
        if j.proveedor == "anthropic" and j.identidad not in out:
            out[j.identidad] = P.TasaMedida(ref.tokens_in_por_respuesta,
                                            ref.tokens_out_por_respuesta,
                                            medida=False)
    return out


def cargar_tasas() -> dict:
    d = json.loads((RAIZ / ARCHIVO_TASAS).read_text())
    return {k: P.TasaMedida(v["in_por_respuesta"], v["out_por_respuesta"],
                            v["medida"]) for k, v in d.items()}


def recosteo(args) -> int:
    tasas = tasas_proyectadas(cargar_tasas())
    print("TASAS EN USO")
    for k, t in sorted(tasas.items()):
        print(f"  {k:34s} {t.tokens_in_por_respuesta:7.0f} in + "
              f"{t.tokens_out_por_respuesta:6.0f} out por respuesta"
              f"   {'MEDIDA' if t.medida else 'PROYECTADA (llave caída)'}")

    alcances = [("1.4", ["1.4"]), ("1.1-1.4", ["1.1", "1.2", "1.3", "1.4"]),
                ("CORPUS ENTERO", None)]
    print("\n" + "=" * 78)
    for etq, reactivos in alcances:
        sup = superficies_bq(reactivos)
        base = P.costo_corrida(sup, tasas, con_sonda=False)
        print(f"\n{etq}: {base['respuestas']} respuestas / {base['menciones']} menciones")
        print(f"  3 JUECES DE BASE: US$ {base['total']:.2f} "
              f"({base['usd_por_mencion']:.8f}/mención)   "
              f"[medido {base['medido']:.2f} · proyectado {base['proyectado']:.2f}]")
        for k, v in base["por_juez"].items():
            print(f"      {k:34s} US$ {v:8.2f}")
        sonda_todo = P.costo_corrida(sup, tasas, con_sonda=True)
        print(f"  + SONDA sobre todo: US$ {sonda_todo['total']:.2f} "
              f"(la sonda sola: US$ {sonda_todo['total']-base['total']:.2f})")
        # sonda sobre una muestra de `args.sonda_n` menciones por familia
        sonda_m = costo_sonda_muestra(sup, tasas, args.sonda_n)
        print(f"  + SONDA sobre {args.sonda_n} menciones por familia: "
              f"US$ {sonda_m:.2f}")
        print(f"  TOTAL RECOMENDADO (base + sonda muestreada): "
              f"US$ {base['total'] + sonda_m:.2f}")
    print("\n" + "=" * 78)
    return 0


def costo_sonda_muestra(superficies, tasas, n_por_familia: int) -> float:
    """La sonda sobre una muestra fija por familia, no sobre el corpus.

    Su trabajo es **medir el sesgo de casa**, y un sesgo se mide con una
    muestra: con 600 menciones por familia la banda de una tasa es de ±4 pp,
    de sobra para decidir si el diseño se sostiene. Correrla sobre el corpus
    entero cuesta dos órdenes de magnitud más por el mismo dato.
    """
    por_fam = collections.defaultdict(lambda: [0, 0])
    for s in superficies:
        fam = P.FAMILIA_SUPERFICIE.get(s.platform)
        if fam:
            por_fam[fam][0] += s.respuestas
            por_fam[fam][1] += s.menciones
    total = 0.0
    for fam, (resp, men) in por_fam.items():
        j = P.SONDA_FAMILIA.get(fam)
        t = tasas.get(j.identidad) if j else None
        if not (j and t and men):
            continue
        n = min(n_por_familia, men)
        # respuestas necesarias para juntar n menciones, con la densidad real
        llamadas = max(1, round(n * resp / men))
        total += P.costo_usd(round(t.tokens_in_por_respuesta * llamadas),
                             round(t.tokens_out_por_respuesta * llamadas),
                             j, batch=True, llamadas=llamadas)
    return total


def piloto(args) -> int:
    """La corrida del piloto: muestra estratificada, jueces de base en todas
    las respuestas y sonda de familia en las primeras `--sonda-resp`.

    **Sincrónica a propósito.** El batch ya está probado por su propio humo
    (OpenAI y Google aceptaron un despacho real), y cuesta la mitad — pero
    tarda hasta 24 h, y el piloto existe para decidir hoy si el diseño se
    sostiene. El costo se reporta en las dos monedas: lo gastado (sincrónico)
    y lo que la corrida grande costaría (batch).
    """
    from google.cloud import bigquery
    from segunlaia.scoring import polaridad_bq as PBQ

    casos = traer(args.reactivos, args.matcher_version)
    por_react = collections.defaultdict(list)
    for c in casos:
        por_react[c.reactivo_id].append(c)
    muestra = []
    muestra += muestrear(por_react.get("1.4", []),
                         {"con_negativo": args.n14, "solo_positivo": args.n14,
                          "solo_abstencion": args.n14})
    for r in sorted(k for k in por_react if k != "1.4"):
        muestra += muestrear(por_react[r], {"con_negativo": args.notros,
                                            "solo_positivo": args.notros,
                                            "solo_abstencion": args.notros})
    muestra = sorted(muestra, key=lambda c: c.response_id)
    print(f"PILOTO · {len(muestra)} respuestas · "
          f"{sum(len(c.menciones) for c in muestra)} menciones")
    print("  por reactivo:",
          dict(collections.Counter(c.reactivo_id for c in muestra)))
    print("  por estrato:", dict(collections.Counter(estrato(c) for c in muestra)))
    print(f"  sonda de familia en las primeras {args.sonda_resp} respuestas\n")

    jueces = jueces_del_humo()
    claves, caidos = {}, {}
    for j in jueces:
        try:
            claves[j.identidad] = secreto(j.secreto)
        except Exception as e:
            # Mismo criterio que arriba: el tipo, no el mensaje del proveedor.
            caidos[j.identidad] = type(e).__name__
    tot = {j.identidad: {"in": 0, "out": 0, "raz": 0, "fijo": 0.0, "men": 0,
                         "resp": 0, "ileg": 0, "err": 0, "seg": 0.0,
                         "efectivo": None, "juez": j} for j in jueces}
    client = bigquery.Client(project=PROJECT)
    pagado = ya_pagado(client)
    print(f"  ya pagado: {len(pagado)} pares (ancla, juez) en "
          f"politica_version={P.politica_piloto().version!r}")
    escritas, filas_mem, buffer = 0, [], []
    ahorro = collections.Counter()
    candado = threading.Lock()

    def procesar(n_caso):
        """Una respuesta: sus jueces en paralelo, y las filas que produce.

        El paralelismo es por LLAMADA, no por respuesta, porque los jueces
        tienen latencias muy distintas (flash 2,5 s, gemini-pro 7,1 s) y
        esperar al más lento de cada respuesta antes de empezar la siguiente
        desperdicia la mayor parte del tiempo.
        """
        n, caso = n_caso
        heads = P.encabezados(caso.answer_text)
        _, orden = P.marcar(caso.answer_text, caso.menciones)
        regla = {i: P.corte(caso.answer_text, m.pos_char, heads)
                 for i, m in enumerate(orden, start=1)}
        base = {j.identidad for j in P.jueces_de(caso.platform)}
        la_sonda = P.sonda_de(caso.platform) if n <= args.sonda_resp else None
        candidatos = [j for j in jueces
                      if (j.identidad in base
                          or (la_sonda and j.identidad == la_sonda.identidad))
                      and j.identidad not in caidos]
        corren = []
        for j in candidatos:
            if falta(caso, orden, j, pagado):
                corren.append(j)
            else:
                with candado:
                    ahorro[j.identidad] += 1
        vpj, vered, sonda_v = {}, collections.defaultdict(dict), {}
        nem, njueces = {}, {}
        for juez in corren:
            t0 = time.time()
            crudo, uso, efectivo, err = llamada(juez, claves[juez.identidad], caso)
            dt = time.time() - t0
            with candado:
                t = tot[juez.identidad]
                t["seg"] += dt
                t["in"] += uso.get("in", 0); t["out"] += uso.get("out", 0)
                t["raz"] += uso.get("razonamiento", 0)
                t["fijo"] += uso.get("fijo", 0.0)
                t["efectivo"] = efectivo or t["efectivo"]
                if err:
                    t["err"] += 1
                    continue
                try:
                    pol = P.parsear(crudo, len(orden))
                except P.SalidaIlegible:
                    t["ileg"] += 1
                    continue
                t["resp"] += 1; t["men"] += len(pol)
            rol = "base" if juez.identidad in base else "sonda"
            vpj[juez] = (pol, efectivo, rol)
            for i, v in pol.items():
                if rol == "base":
                    vered[i][P.juez_version(juez)] = v.polaridad
                    nem[i] = nem.get(i, 0) + (1 if v.no_es_la_marca else 0)
                    njueces[i] = njueces.get(i, 0) + 1
                else:
                    sonda_v[i] = v.polaridad
        fbq = filas_bq(caso, orden, regla, vpj, None, args.etiqueta)
        fmem = []
        for i, m in enumerate(orden, start=1):
            c = P.consenso(vered.get(i, {}))
            fmem.append({
                "response_id": caso.response_id, "brand_id": m.brand_id,
                "pos_char": m.pos_char, "platform": caso.platform,
                "reactivo_id": caso.reactivo_id, "categoria": caso.categoria,
                "regla": regla[i], "veredictos": vered.get(i, {}),
                "sonda": sonda_v.get(i), "polaridad": c.polaridad,
                "motivo_pendiente": c.motivo_pendiente, "acuerdo": c.acuerdo,
                "sospecha_no_es_la_marca":
                    nem.get(i, 0) * 2 > njueces.get(i, 0) > 0})
        return fbq, fmem

    with ThreadPoolExecutor(max_workers=args.hilos) as pool:
        for k, (fbq, fmem) in enumerate(
                pool.map(procesar, enumerate(muestra, start=1)), start=1):
            buffer += fbq
            filas_mem += fmem
            if len(buffer) >= 400:
                escritas += PBQ.escribir(client, PROJECT, DATASET, buffer)
                buffer = []
                print(f"    [{k}/{len(muestra)}] escritas {escritas} filas",
                      flush=True)
    if buffer:
        escritas += PBQ.escribir(client, PROJECT, DATASET, buffer)
    print(f"\n  BigQuery: {escritas} filas escritas en {PBQ.TABLA}")
    if ahorro:
        print("  LLAMADAS NO REPETIDAS (anti-join contra lo ya pagado):")
        for k, v in sorted(ahorro.items()):
            print(f"    {k:34s} {v:5d} respuestas salteadas")
        print(f"    total: {sum(ahorro.values())} llamadas que no se repagaron")

    tasas = {ident: P.TasaMedida(t["in"]/t["resp"], t["out"]/t["resp"], True)
             for ident, t in tot.items() if t["resp"]}
    guardar_tasas(tasas, tot)
    return informe(tot, tasas, filas_mem, casos, args)


# ==========================================================================
# Corrida por BATCH
# ==========================================================================

ARCHIVO_BATCHES = "entregables/polaridad-batches.json"


def _cliente():
    from google.cloud import bigquery
    return bigquery.Client(project=PROJECT)


def _reactivos(args) -> list[str]:
    """Con `--solo-faltantes-indice` los reactivos son los de la fórmula."""
    if args.solo_faltantes_indice:
        return list(REACTIVOS_INDICE)
    return args.reactivos


#: Reactivos de `conf-f2` (D2). Se confirma contra la fórmula al seleccionar.
REACTIVOS_INDICE = ("1.3",)


def _casos_del_despacho(client, args):
    """`(casos, exigidas)`. `exigidas` = anclas que exige `FaltanJuicios`
    (vacío si no se pidió `--solo-faltantes-indice`).

    La unidad de cobro es la RESPUESTA entera: el juez clasifica todas las
    menciones de una respuesta. Por eso se pide la respuesta completa y no
    solo el ancla faltante.
    """
    if not args.solo_faltantes_indice:
        return traer(args.reactivos, args.matcher_version), frozenset()
    from scripts import dimension_alpha as DA
    faltan, reactivos = DA.anclas_faltantes(
        client, PROJECT, DATASET, RUN_ID, args.matcher_version)
    if tuple(reactivos) != tuple(REACTIVOS_INDICE):
        raise SystemExit(f"la fórmula lee {reactivos}, no {REACTIVOS_INDICE}")
    exigidas = frozenset(faltan)
    resp = {r for r, _, _ in exigidas}
    casos = [c for c in traer(list(reactivos), args.matcher_version)
             if c.response_id in resp]
    vistas = {(c.response_id, m.brand_id, m.pos_char)
              for c in casos for m in c.menciones}
    if exigidas - vistas:
        raise SystemExit(
            f"{len(exigidas - vistas)} anclas exigidas no están en las "
            f"respuestas que trae `traer` (matcher/predicado distintos): "
            f"{sorted(exigidas - vistas)[:3]}")
    return casos, exigidas


def plan_despacho(casos, pagado, tasas, exigidas=frozenset()) -> dict:
    """Qué se pediría y cuánto costaría, SIN llamar a nada.

    Por juez: respuestas a cobrar (`falta`), menciones en esas respuestas,
    cuántas de las exigidas cubre, y costo batch y directo (`costo_usd` con
    las tasas medidas por respuesta, el método de `recosteo`).
    """
    por_juez, total, total_directo = {}, 0.0, 0.0
    for juez in P.JUECES_PILOTO:
        n, menciones, exig = 0, 0, 0
        for caso in casos:
            _, orden = P.marcar(caso.answer_text, caso.menciones)
            if not falta(caso, orden, juez, pagado):
                continue
            n += 1
            menciones += len(orden)
            exig += sum(1 for m in orden
                        if (caso.response_id, m.brand_id, m.pos_char)
                        in exigidas)
        t = tasas[juez.identidad]
        ti, to = round(t.tokens_in_por_respuesta * n), round(
            t.tokens_out_por_respuesta * n)
        usd = P.costo_usd(ti, to, juez, batch=True, llamadas=n)
        directo = P.costo_usd(ti, to, juez, batch=False, llamadas=n)
        por_juez[juez.modelo] = {"respuestas": n, "menciones": menciones,
                                 "exigidas_cubiertas": exig,
                                 "usd_batch": usd, "usd_directo": directo,
                                 "tasa_medida": t.medida}
        total += usd
        total_directo += directo
    return {"respuestas": len(casos),
            "menciones": sum(len(c.menciones) for c in casos),
            "exigidas": len(exigidas), "por_juez": por_juez,
            "total_usd": total, "total_directo_usd": total_directo}


def imprimir_plan(plan) -> None:
    print(f"PLAN · {plan['respuestas']} respuestas en alcance · "
          f"{plan['menciones']} menciones en ellas · "
          f"{plan['exigidas']} anclas exigidas por el índice")
    for m, j in plan["por_juez"].items():
        print(f"  {m:20s} {j['respuestas']:5d} respuestas · "
              f"{j['menciones']:5d} anclas · {j['exigidas_cubiertas']:4d} "
              f"exigidas · US$ {j['usd_batch']:.4f} batch · "
              f"US$ {j['usd_directo']:.4f} directo"
              + ("" if j["tasa_medida"] else "  (tasa proyectada)"))
    print(f"  TOTAL batch US$ {plan['total_usd']:.4f} · "
          f"directo US$ {plan['total_directo_usd']:.4f}")


def despachar(args) -> int:
    """Arma un batch por juez con lo que falta, y lo despacha.

    **El anti-join corre ANTES de armar las líneas**, así que un despacho
    repetido no vuelve a pedir lo ya pagado. Y los ids quedan en un archivo
    versionado *además* de en el metadata del proveedor: el archivo es
    comodidad, el metadata es la red de seguridad.
    """
    from segunlaia.scoring import polaridad_batch as PB

    client = _cliente()
    casos, exigidas = _casos_del_despacho(client, args)
    if args.limite:
        casos = sorted(casos, key=lambda c: c.response_id)[:args.limite]
    pagado = ya_pagado(client)
    print(f"alcance: {len(casos)} respuestas · matcher={args.matcher_version}"
          f" · reactivos={_reactivos(args)}")
    print(f"ya pagado: {len(pagado)} pares (ancla, juez)\n")

    # **El plan y el tope van ANTES de cualquier secreto o despacho.** Con
    # `--seco` o con el tope vencido no se pide ni una llave.
    plan = plan_despacho(casos, pagado, tasas_proyectadas(cargar_tasas()),
                         exigidas)
    imprimir_plan(plan)
    if args.seco:
        print("\n  --seco: no se llamó a ningún proveedor.")
        return 0
    if args.tope_usd is not None and plan["total_usd"] > args.tope_usd:
        print(f"\n  ABORTADO: estimado US$ {plan['total_usd']:.4f} > tope "
              f"US$ {args.tope_usd:.4f}. No se despachó nada.")
        return 3

    registro = {}
    for juez in P.JUECES_PILOTO:
        if juez.proveedor not in PB.DESPACHO:
            print(f"  {juez.modelo}: sin camino de batch, se saltea")
            continue
        clave = secreto(juez.secreto)
        lineas, n_resp = [], 0
        for caso in casos:
            _, orden = P.marcar(caso.answer_text, caso.menciones)
            if not falta(caso, orden, juez, pagado):
                continue
            lineas.append(P.linea_batch(juez, caso))
            n_resp += 1
        if not lineas:
            print(f"  {juez.modelo}: nada pendiente")
            continue
        bid, estado = PB.despachar(juez, clave, lineas, args.etiqueta)
        # **La clave es (juez, etiqueta), no el juez solo.** Con el juez solo,
        # un segundo despacho pisa el id del primero y el batch anterior deja
        # de ser recuperable desde el archivo (el id también vive en el
        # metadata del proveedor, pero el archivo existe para no depender
        # de eso).
        registro[f"{juez.identidad}|{args.etiqueta}"] = {
                                    "id": bid, "estado": estado,
                                    "respuestas": n_resp,
                                    "proveedor": juez.proveedor,
                                    "modelo": juez.modelo,
                                    "etiqueta": args.etiqueta}
        print(f"  {juez.modelo}: {n_resp} respuestas -> {bid} ({estado})")

    ruta = RAIZ / ARCHIVO_BATCHES
    previo = json.loads(ruta.read_text()) if ruta.exists() else {}
    previo.update(registro)
    ruta.write_text(json.dumps(previo, indent=2, ensure_ascii=False))
    print(f"\n  ids en {ARCHIVO_BATCHES}")
    return 0


def recoger(args) -> int:
    """Baja lo que haya terminado y lo escribe. Reanudable: lo que no está
    listo se deja para la próxima y no se pierde."""
    from google.cloud import bigquery
    from segunlaia.scoring import polaridad_batch as PB
    from segunlaia.scoring import polaridad_bq as PBQ

    ruta = RAIZ / ARCHIVO_BATCHES
    if not ruta.exists():
        print("no hay batches despachados"); return 1
    registro = json.loads(ruta.read_text())
    todos = traer(_reactivos(args), args.matcher_version)
    casos = {c.response_id: c for c in todos}
    client = bigquery.Client(project=PROJECT)
    pagado = ya_pagado(client)
    total_filas = 0

    pendientes, rotos, considerados = [], [], []
    for clave, info in sorted(registro.items()):
        identidad = clave.split("|")[0]
        if args.etiqueta and info.get("etiqueta") != args.etiqueta:
            continue
        juez = next((j for j in P.JUECES_PILOTO if j.identidad == identidad), None)
        if juez is None:
            print(f"  {identidad}: ya no es juez de base, se saltea"); continue
        considerados.append(juez.modelo)
        clave = secreto(juez.secreto)
        try:
            estado, listo, crudo = PB.ESTADO[juez.proveedor](clave, info["id"])
        except Exception as e:
            # **Un juez que revienta no puede hacer caer a los otros dos.**
            # Y tiene que CONTARSE: la primera versión propagaba la excepción
            # y el job moría después de escribir el primer juez — con lo que
            # "terminó sin decir 'todavía no'" se veía igual que "listo".
            # El tipo alcanza para diagnosticar y no arrastra el mensaje
            # del proveedor, que puede traer la URL —y para Google la URL
            # LLEVA LA LLAVE—. Si hiciera falta más detalle, sale de campos
            # que elegimos nosotros (el código HTTP), no del `str()`.
            rotos.append((juez.modelo, type(e).__name__))
            print(f"  {juez.modelo}: ERROR al consultar estado — "
                  f"{type(e).__name__}")
            continue
        if not listo:
            pendientes.append(juez.modelo)
            print(f"  {juez.modelo}: {estado} — todavía no"); continue
        salidas = PB.RECOLECCION[juez.proveedor](clave, crudo)
        filas, ilegibles, sin_caso = [], 0, 0
        for rid, (contenido, uso, efectivo) in salidas.items():
            caso = casos.get(rid)
            if caso is None:
                sin_caso += 1; continue
            _, orden = P.marcar(caso.answer_text, caso.menciones)
            heads = P.encabezados(caso.answer_text)
            try:
                pol = P.parsear(contenido, len(orden))
            except P.SalidaIlegible:
                ilegibles += 1; continue
            regla = {i: P.corte(caso.answer_text, m.pos_char, heads)
                     for i, m in enumerate(orden, start=1)}
            filas += filas_bq(caso, orden, regla,
                              {juez: (pol, efectivo, "base")},
                              info["id"], info["etiqueta"])
        # Filas que el anti-join no tenía: lo que de verdad se agrega. El resto
        # son menciones de la misma respuesta ya juzgadas (el juez las
        # reclasifica todas) y el MERGE por `veredicto_id` no las duplica.
        nuevas = sum(1 for f in filas
                     if (f["ancla_id"], f["juez_version"]) not in pagado)
        escritas = 0
        if args.seco:
            escritas = nuevas
        else:
            for i in range(0, len(filas), 2000):
                escritas += PBQ.escribir(client, PROJECT, DATASET,
                                         filas[i:i + 2000])
        total_filas += escritas
        print(f"  {juez.modelo}: {estado} · {len(salidas)} respuestas · "
              f"{ilegibles} ilegibles · {sin_caso} sin caso · "
              f"{len(filas)} filas leídas, {nuevas} nuevas · "
              + (f"{nuevas} se escribirían (--seco, no se escribió nada)"
                 if args.seco else f"{escritas} filas escritas"))
    print(f"\n  total {total_filas} filas"
          + (" (--seco: ninguna escrita)" if args.seco else ""))
    if not considerados:
        # **Cero trabajo hecho NO es todo el trabajo hecho.** Devolver 0 acá
        # hizo que un bucle `until` declarara "TODO RECOGIDO" con los tres
        # batches en vuelo: el registro había cambiado de forma debajo del
        # bucle y ningún juez matcheó, así que no hubo pendientes que
        # reportar. Tercera aparición de la misma familia en el día — éxito y
        # fracaso indistinguibles desde afuera.
        print(f"  NADA QUE CONSIDERAR: el registro no tiene batches para "
              f"etiqueta={args.etiqueta!r} con un juez de base vigente. "
              f"Eso NO es 'ya está todo recogido'.")
        return 2
    if rotos:
        # `tipo` ya es `type(e).__name__`, no el `str()` del proveedor.
        print(f"  ROTOS ({len(rotos)}): "
              + " · ".join(f"{m}: {tipo}" for m, tipo in rotos))
    if pendientes:
        print(f"  PENDIENTES ({len(pendientes)}): " + ", ".join(pendientes))
    # **El código de salida distingue los tres finales.** Sin esto, un crash
    # y un "ya está todo" se ven iguales desde afuera, que es como este humo
    # se declaró exitoso con dos de tres jueces sin escribir una fila.
    return 2 if rotos else (1 if pendientes else 0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--humo", action="store_true")
    ap.add_argument("--muestra", action="store_true")
    ap.add_argument("--n", type=int, default=4,
                    help="respuestas POR ESTRATO en el humo")
    ap.add_argument("--reactivos", nargs="+", default=["1.4"])
    ap.add_argument("--recosteo", action="store_true")
    ap.add_argument("--piloto", action="store_true")
    ap.add_argument("--despachar", action="store_true")
    ap.add_argument("--recoger", action="store_true")
    ap.add_argument("--limite", type=int, default=0,
                    help="tope de respuestas a despachar (para el humo)")
    ap.add_argument("--n14", type=int, default=80,
                    help="respuestas de 1.4 POR ESTRATO")
    ap.add_argument("--notros", type=int, default=7,
                    help="respuestas POR ESTRATO de cada otro reactivo")
    ap.add_argument("--sonda-resp", type=int, default=120)
    ap.add_argument("--etiqueta", default="piloto-20261002")
    ap.add_argument("--hilos", type=int, default=8)
    ap.add_argument("--tercero", default=None,
                    help="otro modelo de Anthropic como tercer juez de base "
                         "(corre bajo su propia politica_version)")
    ap.add_argument("--tercero-precios", nargs=2, type=float, default=None,
                    metavar=("IN", "OUT"))
    # Sin default y obligatorio: lo exige `test_matcher_version_explicita`
    # (un script que lee `menciones` no elige la versión por su cuenta).
    ap.add_argument("--matcher-version", required=True,
                    help="matcher_version de las menciones a juzgar; el "
                         "piloto original corrió con " + MATCHER)
    ap.add_argument("--solo-faltantes-indice", action="store_true",
                    help="solo las respuestas con anclas que exige "
                         "FaltanJuicios (reactivos de conf-f2)")
    ap.add_argument("--seco", action="store_true",
                    help="con --despachar: plan y costo, no llama a ningún "
                         "proveedor. Con --recoger: baja y parsea lo "
                         "terminado, cuenta las filas que escribiría y NO "
                         "escribe en BigQuery")
    ap.add_argument("--tope-usd", type=float, default=None,
                    help="aborta antes de despachar si el estimado lo supera")
    ap.add_argument("--sonda-n", type=int, default=600,
                    help="menciones por familia para la sonda de sesgo")
    args = ap.parse_args(argv)
    if args.tercero:
        # Se reasigna el atributo del MÓDULO y no una variable local porque
        # `jueces_de`, `politica_piloto` y `juez_version` leen `JUECES_PILOTO`
        # de ahí. Es explícito a propósito: el conjunto de jueces define la
        # huella, y una corrida con otro tercero **tiene que** quedar bajo otra
        # `politica_version` o las dos mediciones se mezclan.
        if not args.tercero_precios:
            ap.error("--tercero necesita --tercero-precios IN OUT "
                     "(verificados contra el proveedor, no de memoria)")
        antes = P.politica_piloto().version
        P.JUECES_PILOTO = P.con_tercero(args.tercero, *args.tercero_precios)
        ahora = P.politica_piloto().version
        if ahora == antes:
            raise SystemExit(
                f"--tercero {args.tercero!r} no movió politica_version "
                f"({antes}): la corrida se mezclaría con la anterior")
        print(f"TERCER JUEZ: {args.tercero} · politica_version={ahora}")
    if args.muestra:
        casos = traer(args.reactivos, args.matcher_version)
        c = collections.Counter(estrato(x) for x in casos)
        men = collections.Counter()
        for x in casos:
            hs = P.encabezados(x.answer_text)
            for m in x.menciones:
                men[P.corte(x.answer_text, m.pos_char, hs)] += 1
        print(f"respuestas {len(casos)} · menciones {sum(men.values())}")
        print("  estratos (respuestas):", dict(c))
        print("  etiquetas de la regla (menciones):", dict(men))
        return 0
    # `--recoger --seco` es el modo seco de la recolección (no escribe), no
    # el del despacho: por eso `recoger` se evalúa primero.
    if args.recoger:
        return recoger(args)
    if args.despachar or args.seco:
        return despachar(args)
    if args.piloto:
        return piloto(args)
    if args.recosteo:
        return recosteo(args)
    if args.humo:
        return humo(args)
    ap.error("elige --humo o --muestra")


if __name__ == "__main__":
    sys.exit(main())
