"""Acuicultura con `conf-f8`, medida: la fuente de
`sin_dato_acuicultura.fixture.json`.

blumar sale en las 3 respuestas de perplexity y las 3 menciones son
neutrales: esa superficie no tiene puntaje. Las filas son las que
`dimension_alpha.calcular` produce con las menciones de
`alias-v9+u-14696d0bddea` y el consenso de los votos P6 del re-juicio
(`_archivo/segunlaia/rejuicio-p6-2026-11/resultados.jsonl`), pasadas por
`indice_bq.fila_comparable` y `fila_detalle`, con la forma que devuelve
`BigQueryPanelStore.superficies`.

Regenerar (solo lectura en BigQuery; necesita la carpeta del re-juicio):

    PYTHONPATH=. python -m tests.api.panel.datos_sin_dato_acuicultura
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURE = Path(__file__).with_name("sin_dato_acuicultura.fixture.json")
CATEGORIA = "acuicultura"
MATCHER = "alias-v9+u-14696d0bddea"


def cargar() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _generar() -> dict:
    import types

    from google.cloud import bigquery

    from segunlaia.scoring import rejuicio_p6 as R
    from scripts import antes_despues_p6 as AD
    from scripts import dimension_alpha as DA
    from scripts.rejuicio_p6 import DATASET, PROJECT, RUN_ID, cargar_casos

    args = types.SimpleNamespace(matcher_version=MATCHER, run_id=RUN_ID,
                                 carpeta=R.CARPETA)
    ds = R.decisiones(cargar_casos(args),
                      R.leer_jsonl(R.CARPETA / "resultados.jsonl"))
    pin = AD.pines()
    ns = types.SimpleNamespace(project=PROJECT, dataset=DATASET,
                               run_id=RUN_ID, matcher_version=MATCHER,
                               confianza=pin["confianza"])
    r = DA.calcular(bigquery.Client(project=PROJECT), ns, "confiabilidad",
                    pin["escenario"], cargar=AD.cargador(ds))
    det = {d["dimension_id"]: d for d in r["detalle"]}
    puntajes, superficies = [], {}
    for f in r["filas"]:
        if f["category_id"] != CATEGORIA:
            continue
        d = det[f["dimension_id"]]
        puntajes.append({k: f[k] for k in (
            "brand_id", "nombre", "category_id", "categoria_marcas",
            "dimension", "puntaje", "posicion_categoria", "empatada_con",
            "percentil_en_categoria", "respuestas")}
            | {"presencia": d["presencia_efectiva"],
               "prominencia": d["prominencia"]})
        por_p = {s["plataforma"]: s for s in d["superficies"]}
        superficies[f["brand_id"]] = [
            {"plataforma": s["plataforma"], "peso": s["peso"],
             "peso_es_juicio": s["peso_es_juicio"], "puntaje": s["puntaje"],
             "respuestas": s["respuestas"],
             "presencia": por_p[s["plataforma"]]["presencia_efectiva"],
             "prominencia": por_p[s["plataforma"]]["prominencia"]}
            for s in f["superficies"]]
    return {"fuente": {"formula_version": r["formula"].version,
                       "matcher_version": MATCHER, "run_id": RUN_ID,
                       "consenso": "votos P6, mayoría de 3"},
            "puntajes": sorted(puntajes, key=lambda f: f["brand_id"]),
            "superficies": superficies}


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(_generar(), ensure_ascii=False, indent=1)
                       + "\n", encoding="utf-8")
    print(f"→ {FIXTURE}")
