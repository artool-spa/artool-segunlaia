"""Vuelve a verificar las citas ya extraídas con las reglas vigentes del
verificador (`segunlaia/cualitativa/citas.py`, `VERSION`), desde la salida
guardada del modelo (`extraccion_respuestas.salida_cruda`). No llama al
modelo: no cuesta nada.

**Seco por defecto**: dice cuántos ítems cambian de verificación, por sección
y por transición, y cuántas respuestas cambian su conteo de citas no
encontradas. Escribir exige `--ejecutar` y lo corre el operador con autorización:
actualiza SOLO las columnas de la cita (`cita`, `cita_modelo`, `pos_char`,
`largo`, `verificacion`, `verificador_version`) de las filas existentes y
`n_citas_no_encontradas`; no inserta ni borra.

    PYTHONPATH=. .venv/bin/python scripts/reverificar_citas_cualitativas.py --run-id alpha-v1-20260919
    ... --ejecutar --esperadas <ítems que cambian, del seco>

Aborta si una salida guardada no reconstruye exactamente los mismos ítems
(mismo `item_id`): eso querría decir que la validación cambió, y entonces no
es una re-verificación sino otra extracción.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from segunlaia.cualitativa import bq as XB, citas, filas as F, version  # noqa: E402
from scripts import _destino  # noqa: E402

# `XB.PROJECT` cae al proyecto anterior si falta la variable: aquí se exige.
_destino.destino()

COLS = XB.REVERIFICABLES[XB.T_ITEMS]


def reverificar(respuestas: list[dict], items: list[dict], textos: dict[str, str],
                extractor_version: str):
    """`(items_nuevos, respuestas_nuevas, transiciones, problemas)`: solo las
    filas que cambian; `problemas` lista respuestas cuya salida no reconstruye
    sus ítems."""
    por_resp: dict[str, list[dict]] = {}
    for it in items:
        por_resp.setdefault(it["response_id"], []).append(it)
    cambian_i, cambian_r, trans, problemas = [], [], Counter(), []
    for r in respuestas:
        if r["estado"] != "ok":
            continue
        rid = r["response_id"]
        resp = F.Respuesta(rid, r["run_id"], r["brand_id"], r["platform"], r["reactivo_id"],
                           r["registro"], r["web_search"], "", textos[rid], r["con_fuente"])
        res = F.Resultado(tipo="succeeded", stop_reason="end_turn", texto=r["salida_cruda"])
        fr, nuevos = F.filas(resp, res, extractor_version, "")
        viejos = {i["item_id"]: i for i in por_resp.get(rid, [])}
        if fr["estado"] != "ok" or {n["item_id"] for n in nuevos} != set(viejos):
            problemas.append(rid)
            continue
        for n in nuevos:
            v = viejos[n["item_id"]]
            trans[(n["seccion"], v["verificacion"], n["verificacion"])] += 1
            if any(v.get(c) != n[c] for c in COLS):
                cambian_i.append({"item_id": n["item_id"], "extractor_version": extractor_version,
                                  **{c: n[c] for c in COLS}})
        if fr["n_citas_no_encontradas"] != r["n_citas_no_encontradas"]:
            cambian_r.append({"response_id": rid, "extractor_version": extractor_version,
                              "n_citas_no_encontradas": fr["n_citas_no_encontradas"]})
    return cambian_i, cambian_r, trans, problemas


def resumen(trans: Counter, cambian_i, cambian_r, problemas) -> str:
    lin = [f"reglas del verificador: {citas.VERSION}"]
    for (sec, a, b), n in sorted(trans.items()):
        if a != b:
            lin.append(f"  {sec:11} {a:13} → {b:13} {n}")
    total = sum(trans.values())
    nf_a = sum(n for (s, a, b), n in trans.items() if a == "no_encontrada")
    nf_b = sum(n for (s, a, b), n in trans.items() if b == "no_encontrada")
    lin.append(f"ítems: {total} · no encontradas antes {nf_a}, después {nf_b} · "
               f"filas de ítems que cambian {len(cambian_i)} · respuestas cuyo conteo cambia {len(cambian_r)}")
    pierden = sum(n for (s, a, b), n in trans.items() if a != "no_encontrada" and b == "no_encontrada")
    lin.append(f"ítems que dejarían de encontrarse: {pierden}")
    if problemas:
        lin.append(f"ABORTA: {len(problemas)} respuestas no reconstruyen sus ítems: {problemas[:5]}")
    return "\n".join(lin)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--extractor-version", default=None)
    ap.add_argument("--ejecutar", action="store_true", help="ESCRIBE en BigQuery")
    ap.add_argument("--esperadas", type=int, default=None,
                    help="filas de ítems que cambian según el seco (obligatorio con --ejecutar)")
    args = ap.parse_args(argv)
    if args.ejecutar and args.esperadas is None:
        ap.error("--ejecutar exige --esperadas (la cifra del seco)")
    from google.cloud import bigquery
    v = args.extractor_version or version.extractor_version()
    client = bigquery.Client(project=XB.PROJECT)
    if args.ejecutar and "verificador_version" not in XB.columnas_reales(client, XB.T_ITEMS):
        print("falta la columna verificador_version: correr antes scripts/ddl_extracciones_cualitativas.py --ejecutar")
        return 2
    p = [bigquery.ScalarQueryParameter("r", "STRING", args.run_id),
         bigquery.ScalarQueryParameter("v", "STRING", v)]
    q = lambda sql: [dict(f) for f in client.query(  # noqa: E731
        sql, job_config=bigquery.QueryJobConfig(query_parameters=p)).result()]
    P, D = XB.PROJECT, XB.DATASET
    respuestas = q(f"SELECT * FROM `{P}.{D}.{XB.T_RESPUESTAS}` WHERE run_id = @r AND extractor_version = @v")
    items = q(f"SELECT * FROM `{P}.{D}.{XB.T_ITEMS}` WHERE run_id = @r AND extractor_version = @v")
    textos = {f["response_id"]: f["answer_text"] for f in q(
        f"SELECT r.response_id, r.answer_text FROM `{P}.{D}.raw_responses` r JOIN "
        f"`{P}.{D}.{XB.T_RESPUESTAS}` e ON e.response_id = r.response_id AND e.run_id = r.run_id "
        f"WHERE e.run_id = @r AND e.extractor_version = @v")}
    ci, cr, trans, problemas = reverificar(respuestas, items, textos, v)
    print(f"run {args.run_id} · {v} · {len(respuestas)} respuestas\n" + resumen(trans, ci, cr, problemas))
    if problemas:
        return 3
    if not args.ejecutar:
        print("--seco: no se escribió nada")
        return 0
    if len(ci) != args.esperadas:
        print(f"ABORTA: cambian {len(ci)} filas de ítems y se esperaban {args.esperadas}")
        return 3
    n_i = XB.actualizar(client, XB.T_ITEMS, ci)
    n_r = XB.actualizar(client, XB.T_RESPUESTAS, cr)
    print(f"actualizadas: {n_i} filas de ítems, {n_r} filas de respuestas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
