"""`scripts/aplicar_vista_fuentes.py`: seco por omisión, respaldo antes del DDL."""
from __future__ import annotations

import json

import pytest

from scripts import aplicar_vista_fuentes as S


class _Col:
    def __init__(self, name, description):
        self.name, self.description = name, description


class _Vista:
    view_query = "SELECT 1 AS response_id"
    description = 'La vista "vieja"'
    schema = [_Col("response_id", "id"), _Col("dominio_real", None)]


class _Cliente:
    def __init__(self):
        self.sql: list[str] = []
        self.orden: list[str] = []
        self.dry: list[str] = []

    def get_table(self, nombre):
        return _Vista()

    def query(self, sql, job_config=None):
        if job_config is not None:
            self.dry.append(sql)
        else:
            self.sql.append(sql)
            if sql.startswith("CREATE OR REPLACE VIEW"):
                self.orden.append("ddl")

        class _J:
            def result(self_inner):
                return [{"platform": "gemini", "solo_despues": 0, "solo_antes": 0,
                         "cambia_dominio": 0, "cambia_url": 0, "cambia_estado": 0}]
        return _J()


def test_seco_valida_y_no_aplica(tmp_path):
    c = _Cliente()
    plan = S.correr(c, "p", "d", respaldo=str(tmp_path), ejecutar=False,
                    salida=lambda *_: None, dry_run_config=object())
    assert plan["aplicada"] is False
    assert len(c.dry) == 1 and c.dry[0].startswith("CREATE OR REPLACE VIEW `p.d.fuentes`")
    assert not any(s.startswith("CREATE") for s in c.sql)
    assert list(tmp_path.iterdir()) == []


def test_ejecutar_respalda_antes_de_reemplazar(tmp_path):
    c = _Cliente()
    escrito = []

    def salida(m):
        if m.startswith("respaldo:"):
            escrito.append(sorted(p.name for p in tmp_path.iterdir()))
            assert c.orden == [], "el respaldo va ANTES del DDL"
    plan = S.correr(c, "p", "d", respaldo=str(tmp_path), ejecutar=True, sello="X",
                    salida=salida)
    assert plan["aplicada"] and c.orden == ["ddl"]
    assert escrito == [["vista_fuentes_X.json", "vista_fuentes_X.sql"]]
    sql = (tmp_path / "vista_fuentes_X.sql").read_text()
    assert sql.startswith("CREATE OR REPLACE VIEW `p.d.fuentes`")
    assert sql.rstrip().endswith("SELECT 1 AS response_id")
    assert 'OPTIONS(description="La vista \\"vieja\\"")' in sql
    assert 'response_id OPTIONS(description="id")' in sql
    assert json.loads((tmp_path / "vista_fuentes_X.json").read_text())["view_query"] \
        == "SELECT 1 AS response_id"


def test_ejecutar_sin_respaldo_no_aplica():
    c = _Cliente()
    with pytest.raises(SystemExit):
        S.correr(c, "p", "d", respaldo=None, ejecutar=True, salida=lambda *_: None)
    assert c.orden == []


def test_el_impacto_compara_la_vista_viva_con_el_select_nuevo():
    sql = S.sql_impacto("p", "d", "SELECT NUEVO")
    assert "FROM `p.d.fuentes`" in sql and "FROM (SELECT NUEVO)" in sql
    assert "IS DISTINCT FROM" in sql
