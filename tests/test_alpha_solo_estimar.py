"""`SOLO_ESTIMAR=on`: la captura dice cuántas tareas y cuántos USD pediría,
sin claves, sin BigQuery y sin construir un solo proveedor.

`SIN_ESCRIBIR_BQ=on` no sirve para eso: hace todas las llamadas y las paga. Quien
mide por primera vez en su propio proyecto necesita la cifra antes de gastar.
"""
from __future__ import annotations

import json

import pytest

from segunlaia import alpha_job
from segunlaia.alpha_checkpoint import costo_por_llamada

RUBRO = "farmacias"


def _prohibir_gasto(monkeypatch):
    def no(*a, **kw):
        raise AssertionError("SOLO_ESTIMAR no puede construir proveedores ni abrir BigQuery")
    monkeypatch.setattr(alpha_job, "build_alpha_providers", no)
    monkeypatch.setattr(alpha_job, "_bq_client", no)


def _resumen(capsys) -> dict:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_estima_un_rubro_sin_claves_ni_proyecto(monkeypatch, capsys):
    _prohibir_gasto(monkeypatch)
    rc = alpha_job.main({
        "RUN_ID": "prueba", "SOLO_ESTIMAR": "on",
        "PLATFORMS": "chatgpt,claude", "METHODS": "api",
        "ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": RUBRO})
    assert rc == 0
    r = _resumen(capsys)
    assert r["solo_estimar"] is True
    est = r["estimacion"]
    assert set(est) == {"chatgpt/api", "claude/api"}
    for sup, e in est.items():
        plataforma, metodo = sup.split("/")
        assert e["tareas"] > 0
        assert e["costo_usd"] == pytest.approx(
            e["tareas"] * costo_por_llamada(plataforma, metodo))
    assert r["costo_estimado_usd"] == pytest.approx(
        sum(e["costo_usd"] for e in est.values()))


def test_la_etapa_acota_la_estimacion(monkeypatch, capsys):
    _prohibir_gasto(monkeypatch)
    base = {"RUN_ID": "prueba", "SOLO_ESTIMAR": "on",
            "PLATFORMS": "perplexity", "METHODS": "api"}
    alpha_job.main({**base, "ETAPA": "prioridad",
                    "CATEGORIAS_PRIORIDAD": RUBRO})
    un_rubro = _resumen(capsys)["estimacion"]["perplexity/api"]["tareas"]
    alpha_job.main(base)
    todo = _resumen(capsys)["estimacion"]["perplexity/api"]["tareas"]
    assert 0 < un_rubro < todo


def test_con_proyecto_declarado_tampoco_abre_bigquery(monkeypatch, capsys):
    _prohibir_gasto(monkeypatch)
    rc = alpha_job.main({
        "RUN_ID": "prueba", "SOLO_ESTIMAR": "on", "GCP_PROJECT": "p",
        "PLATFORMS": "gemini", "METHODS": "api"})
    assert rc == 0
    assert _resumen(capsys)["estimacion"]["gemini/api"]["tareas"] > 0


def test_sin_la_variable_el_job_sigue_exigiendo_proyecto(monkeypatch):
    _prohibir_gasto(monkeypatch)
    with pytest.raises(SystemExit, match="GCP_PROJECT"):
        alpha_job.main({"RUN_ID": "prueba", "PLATFORMS": "gemini",
                        "METHODS": "api"})
