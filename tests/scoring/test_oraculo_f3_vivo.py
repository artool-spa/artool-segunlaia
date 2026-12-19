"""Oráculo de reproducción de `vis-f3`/`conf-f3` sobre la medición publicada.

Solo lectura de BigQuery (cientos de MB facturados): **no corre en la suite
normal**. Se pide con

    SEGUNLAIA_ORACULO_F3=1 PYTHONPATH=. python -m pytest \
        tests/scoring/test_oraculo_f3_vivo.py -s -p no:cacheprovider

Medición: `alpha-v1-20260919`, `alias-v7+u-bb8ab51319ab`, escenario D,
confianza 90. Línea base: las filas `vis-f2`/`conf-f2` de
`dimension_marca_publica` (`supresiones_version` NULL).

* (a) sin decisiones: `polaridad_revision` se lee vacía.
* (b) con las decisiones vigentes de la corrida.

Mientras `polaridad_revision` no tenga las columnas de
`2026-10-16_polaridad_revision_coordenadas.sql`, la consulta las recibe en
NULL (que es lo que valen en todas sus filas hasta que algo las escriba).
Control: (c) con una negación sintética de todas las menciones de una marca
en 1.1 (solo en la consulta, nada se escribe), Visibilidad tiene que moverse;
si no se mueve, el arnés no ve las decisiones. Cada caso compara fila a fila (dimensión, categoría, marca): |Δ puntaje| y
puesto. Además recalcula `vis-f2`/`conf-f2` hoy, para separar una diferencia
de la regla de una deriva del dato desde que se publicó.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib

import pytest

from segunlaia.scoring import formula as F

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

if os.environ.get("SEGUNLAIA_ORACULO_F3") != "1":
    pytest.skip("oráculo vivo: se pide con SEGUNLAIA_ORACULO_F3=1",
                allow_module_level=True)

P, D = "mi-proyecto", "segunlaia"
RUN = "alpha-v1-20260919"
MV = "alias-v7+u-bb8ab51319ab"
ESC, CONF = "D", "90"
TOL = 1e-9
SALIDA = pathlib.Path(os.environ.get(
    "SEGUNLAIA_ORACULO_F3_SALIDA",
    "salidas/oraculo_f3.json"))

_COLUMNAS_NUEVAS = (("response_id", "STRING"), ("brand_id", "STRING"),
                    ("pos_char", "INT64"), ("largo", "INT64"),
                    ("ancla_par", "STRING"))


class _Cliente:
    """El cliente real, con `polaridad_revision` sustituida por `fuente`."""
    def __init__(self, real, fuente):
        self.real, self.fuente = real, fuente
        self.consultas: list[str] = []

    def query(self, sql, job_config=None):
        tabla = f"`{P}.{D}.polaridad_revision`"
        if self.fuente is not None:
            sql = sql.replace(tabla, self.fuente)
        self.consultas.append(sql)
        return self.real.query(sql, job_config=job_config)


def _fuente(real, vacia: bool) -> str | None:
    existentes = {r["column_name"] for r in real.query(
        f"SELECT column_name FROM `{P}.{D}.INFORMATION_SCHEMA.COLUMNS` "
        f"WHERE table_name = 'polaridad_revision'").result()}
    faltan = [(c, t) for c, t in _COLUMNAS_NUEVAS if c not in existentes]
    if not faltan and not vacia:
        return None
    extra = "".join(f", CAST(NULL AS {t}) AS {c}" for c, t in faltan)
    filtro = " WHERE FALSE" if vacia else ""
    return f"(SELECT *{extra} FROM `{P}.{D}.polaridad_revision`{filtro})"


#: Marca cuyo corpus de 1.1 se niega entero en el control (c).
MARCA_CONTROL = "uc"


def _fuente_control(real) -> str:
    """Las decisiones vigentes (con las columnas nuevas en NULL si faltan)
    más un «no es la marca» sintético sobre cada mención de `MARCA_CONTROL`."""
    base = _fuente(real, vacia=False) or f"`{P}.{D}.polaridad_revision`"
    cols = ("ancla_id, run_id, estado, alcance, revisor, motivo, decidido_en, "
            "response_id, brand_id, pos_char, largo, ancla_par")
    return f"""(
  SELECT {cols} FROM {base}
  UNION ALL
  SELECT TO_HEX(SHA256(CONCAT(m.run_id, '|', m.response_id, '|', m.brand_id,
           '|', CAST(m.pos_char AS STRING)))), m.run_id, 'confirmado',
         'aparicion', 'oraculo', CAST(NULL AS STRING),
         TIMESTAMP '2000-01-01', m.response_id, m.brand_id, m.pos_char,
         CAST(NULL AS INT64), CAST(NULL AS STRING)
  FROM `{P}.{D}.menciones` m
  JOIN `{P}.{D}.raw_responses` r USING (response_id)
  WHERE m.run_id = '{RUN}' AND m.matcher_version = '{MV}'
    AND m.brand_id = '{MARCA_CONTROL}' AND r.reactivo_id = '1.1'
)"""


def _calcular(cliente, clave, formula_fn):
    from scripts import dimension_alpha as DA
    previa = F._POR_DIMENSION[clave]
    F._POR_DIMENSION[clave] = formula_fn
    try:
        args = argparse.Namespace(project=P, dataset=D, run_id=RUN,
                                  matcher_version=MV, confianza=CONF)
        r = DA.calcular(cliente, args, clave, ESC)
    finally:
        F._POR_DIMENSION[clave] = previa
    return r


def _filas(r):
    return {(r["dimension"].clave, f["category_id"], f["brand_id"]):
            (f["puntaje"], f["posicion_categoria"]) for f in r["filas"]}


def _comparar(a: dict, b: dict) -> dict:
    assert set(a) == set(b), (sorted(set(a) ^ set(b))[:5])
    deltas = [abs(a[k][0] - b[k][0]) for k in a]
    puestos = [k for k in a if a[k][1] != b[k][1]]
    return {"filas": len(a), "max_abs_delta": max(deltas),
            "filas_delta_ge_tol": sum(d >= TOL for d in deltas),
            "puestos_distintos": len(puestos), "ejemplos": puestos[:5]}


@pytest.fixture(scope="module")
def real():
    from google.cloud import bigquery
    return bigquery.Client(project=P)


@pytest.fixture(scope="module")
def publicada(real):
    from google.cloud import bigquery
    versiones = [F.vis_f2(ESC).version, F.conf_f2(ESC).version]
    filas = real.query(
        f"""SELECT dimension, category_id, brand_id, puntaje,
                   posicion_categoria
            FROM `{P}.{D}.dimension_marca_publica`
            WHERE run_id = @run AND matcher_version = @mv
              AND escenario_pesos = @esc AND confianza_umbral = @conf
              AND formula_version IN UNNEST(@fv)
              AND supresiones_version IS NULL""",
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run", "STRING", RUN),
            bigquery.ScalarQueryParameter("mv", "STRING", MV),
            bigquery.ScalarQueryParameter("esc", "STRING", ESC),
            bigquery.ScalarQueryParameter("conf", "STRING", CONF),
            bigquery.ArrayQueryParameter("fv", "STRING", versiones)])).result()
    return {(f["dimension"], f["category_id"], f["brand_id"]):
            (f["puntaje"], f["posicion_categoria"]) for f in filas}


def test_oraculo_a_y_b(real, publicada):
    informe = {"medicion": {"run_id": RUN, "matcher_version": MV,
                            "escenario": ESC, "confianza": CONF},
               "linea_base": "dimension_marca_publica vis-f2/conf-f2, "
                             "supresiones_version NULL",
               "filas_publicadas": len(publicada)}
    vacia = _Cliente(real, _fuente(real, vacia=True))
    viva = _Cliente(real, _fuente(real, vacia=False))
    f2, f3a, f3b, dec = {}, {}, {}, {}
    for clave, fn2, fn3 in (("visibilidad", F.vis_f2, F.vis_f3),
                            ("confiabilidad", F.conf_f2, F.conf_f3)):
        f2.update(_filas(_calcular(viva, clave, fn2)))
        ra = _calcular(vacia, clave, fn3)
        rb = _calcular(viva, clave, fn3)
        f3a.update(_filas(ra))
        f3b.update(_filas(rb))
        dec[clave] = {"a": ra["decisiones"].version,
                      "b": rb["decisiones"].version,
                      "formula": rb["formula"].version}
    control = _Cliente(real, _fuente_control(real))
    rc = _calcular(control, "visibilidad", F.vis_f3)
    fc = _filas(rc)
    vis_pub = {k: v for k, v in publicada.items() if k[0] == "visibilidad"}
    informe["c_control_negacion_vs_publicada"] = {
        "marca": MARCA_CONTROL, "decisiones": rc["decisiones"].version,
        **_comparar(fc, vis_pub),
        "puntaje_marca": {k[1]: v[0] for k, v in fc.items()
                          if k[2] == MARCA_CONTROL}}
    informe["f3_leyo_las_apariciones"] = all(
        any("WHERE a.cuenta" in q for q in c.consultas)
        for c in (vacia, viva, control))
    informe["decisiones"] = dec
    informe["f2_hoy_vs_publicada"] = _comparar(f2, publicada)
    informe["a_f3_sin_decisiones_vs_publicada"] = _comparar(f3a, publicada)
    informe["b_f3_con_decisiones_vs_publicada"] = _comparar(f3b, publicada)
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(informe, indent=2, ensure_ascii=False,
                                 default=str), encoding="utf-8")
    print(json.dumps(informe, indent=2, ensure_ascii=False, default=str))
    for caso in ("a_f3_sin_decisiones_vs_publicada",
                 "b_f3_con_decisiones_vs_publicada"):
        assert informe[caso]["filas_delta_ge_tol"] == 0, caso
        assert informe[caso]["puestos_distintos"] == 0, caso
    assert dec["visibilidad"]["a"].startswith("atr-0+")
    assert informe["f3_leyo_las_apariciones"]
    c = informe["c_control_negacion_vs_publicada"]
    assert c["filas_delta_ge_tol"] > 0, "el control no movió nada"
    assert set(c["puntaje_marca"].values()) == {0.0}
