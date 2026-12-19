"""`scripts/pin_de_la_corrida.py`: las variables del pin del panel, leídas de
`dimension_marca` para una corrida propia.

El panel trae por omisión el pin de la medición original, que no existe en
otro proyecto; sin el pin propio arranca y no muestra nada. Este script dice
exactamente qué declarar.
"""
from __future__ import annotations

import pytest

from scripts import pin_de_la_corrida as PIN
from segunlaia.scoring import formula as F

VIS = F.de_dimension("visibilidad", "E").version


class _Cliente:
    def __init__(self, filas):
        self.filas = filas
        self.params = None

    def query(self, sql, job_config=None):
        self.sql = sql
        self.params = {p.name: p.value for p in job_config.query_parameters}

        class _J:
            def result(s):
                return self.filas
        return _J()


def _fila(mv="alias-v10+u-aaaaaaaaaaaa", sup="atr-0+bbbbbbbbbbbb", n=10):
    return {"matcher_version": mv, "supresiones_version": sup, "filas": n}


def test_una_sola_combinacion_da_las_variables(capsys):
    cli = _Cliente([_fila()])
    assert PIN.correr(cli, "p", "d", "mi-medicion-1", "E") == 0
    salida = capsys.readouterr().out.splitlines()
    assert salida[-4:] == ["RUN_ID=mi-medicion-1",
                           "MATCHER_VERSION=alias-v10+u-aaaaaaaaaaaa",
                           "ESCENARIO_PESOS=E",
                           "SUPRESIONES_VERSION=atr-0+bbbbbbbbbbbb"]
    assert cli.params == {"run_id": "mi-medicion-1", "escenario": "E",
                          "formula_version": VIS, "confianza": "sin_margen"}


def test_supresiones_nulas_se_escriben_como_NULL(capsys):
    PIN.correr(_Cliente([_fila(sup=None)]), "p", "d", "r", "E")
    assert capsys.readouterr().out.splitlines()[-1] == "SUPRESIONES_VERSION=NULL"


def test_sin_filas_no_inventa_un_pin(capsys):
    assert PIN.correr(_Cliente([]), "p", "d", "r", "E") == 2
    out = capsys.readouterr().out
    assert "RUN_ID=" not in out and "poblar_indice" in out


def test_varias_combinaciones_se_listan_y_no_se_elige(capsys):
    filas = [_fila(), _fila(mv="alias-v10+u-cccccccccccc")]
    assert PIN.correr(_Cliente(filas), "p", "d", "r", "E") == 2
    out = capsys.readouterr().out
    assert "alias-v10+u-cccccccccccc" in out and "MATCHER_VERSION=" not in out


@pytest.mark.parametrize("escenario", ["D", "E"])
def test_la_formula_es_la_del_escenario(escenario):
    cli = _Cliente([_fila()])
    PIN.correr(cli, "p", "d", "r", escenario)
    assert cli.params["formula_version"] == F.de_dimension(
        "visibilidad", escenario).version


def test_matcher_del_arbol_sin_bigquery(monkeypatch, capsys):
    from google.cloud import bigquery
    from segunlaia.config import DATA_DIR
    from segunlaia.scoring import categorias as CAT
    from segunlaia.scoring.menciones import MATCHER_VERSION
    from segunlaia.universo_version import huella_universo

    def prohibido(*a, **kw):
        raise AssertionError("no debe abrir BigQuery")
    monkeypatch.setattr(bigquery, "Client", prohibido)
    assert PIN.main(["--matcher-del-arbol"]) == 0
    huella = huella_universo(CAT.cargar_universo(DATA_DIR)[0])
    assert capsys.readouterr().out.strip() == (
        f"MATCHER_VERSION={MATCHER_VERSION}+{huella}")


def test_sin_run_id_ni_matcher_del_arbol_es_un_error():
    with pytest.raises(SystemExit):
        PIN.main([])
