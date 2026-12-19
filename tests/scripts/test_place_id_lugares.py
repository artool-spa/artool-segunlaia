"""`scripts/place_id_lugares.py`: qué lugares se pagan, qué filas se cargan y
que nada gaste ni escriba sin `--ejecutar`. Sin red ni BigQuery."""
from __future__ import annotations

import json

import pytest

from scripts import lugares_ai_mode as S
from scripts import place_id_lugares as P
from tests.api.panel import datos_ai_mode as D

ALEMANA = "0x9662ced513235f8f:0xb555d18f0071c68c"
DAVILA = "0x9662c5be392e19a9:0x9971d897a27d16f5"
NUEVO = "0x1:0x2"
RESPUESTA = {"search_metadata": {"created_at": "2026-11-19 10:00:00 UTC"},
             "place_results": {"title": "Clínica Dávila", "place_id": "ChIJdavilaFalso01",
                               "data_id": DAVILA}}


def test_los_data_cid_salen_de_las_fichas_del_crudo() -> None:
    assert P.data_cids(D.RAW) == [ALEMANA, DAVILA]


@pytest.fixture
def dir_(tmp_path):
    (tmp_path / "data_cids.json").write_text(json.dumps([ALEMANA, DAVILA, NUEVO]))
    S.archivo_crudo(tmp_path, DAVILA).parent.mkdir(parents=True)
    S.archivo_crudo(tmp_path, DAVILA).write_text(json.dumps(RESPUESTA))
    return tmp_path


CONOCIDOS = {ALEMANA: {"place_id": "ChIJalemanaFalso01", "consultado": "2026-11-17"}}


def test_no_se_paga_lo_que_ya_esta_en_el_yaml_ni_lo_ya_consultado(dir_) -> None:
    assert P.pendientes(dir_, CONOCIDOS) == [NUEVO]


def test_consultar_en_seco_no_gasta(dir_, monkeypatch, capsys) -> None:
    monkeypatch.setattr(P, "del_yaml_alpha", lambda: CONOCIDOS)
    monkeypatch.setattr(S, "consultar", lambda *a: pytest.fail("gastó en seco"))
    P.consultar(dir_, 100, ejecutar=False)
    assert "1 créditos" in capsys.readouterr().out


def test_consultar_con_ejecutar_paga_solo_los_pendientes(dir_, monkeypatch) -> None:
    monkeypatch.setattr(P, "del_yaml_alpha", lambda: CONOCIDOS)
    pedidos = []
    monkeypatch.setattr(S, "consultar", lambda d, tope: pedidos.append(
        json.loads((d / "tarjetas.json").read_text())))
    P.consultar(dir_, 100, ejecutar=True)
    assert pedidos == [[{"data_id": NUEVO}]]


def test_las_filas_llevan_el_place_id_del_yaml_y_el_de_maps(dir_) -> None:
    filas = {f["data_cid"]: f for f in P.filas(dir_, CONOCIDOS, "2026-11-19T00:00:00+00:00")}
    assert set(filas) == {ALEMANA, DAVILA}, "lo no consultado no se carga"
    assert filas[ALEMANA]["place_id"] == "ChIJalemanaFalso01"
    assert filas[ALEMANA]["fuente"] == "lugares_ai_mode.alpha.yaml"
    assert filas[DAVILA]["place_id"] == "ChIJdavilaFalso01"
    assert filas[DAVILA]["consultado"] == "2026-11-19"


def test_si_maps_devolvio_otro_lugar_no_se_guarda_su_place_id(dir_) -> None:
    otro = {**RESPUESTA, "place_results": {**RESPUESTA["place_results"], "data_id": "0x9:0x9"}}
    S.archivo_crudo(dir_, DAVILA).write_text(json.dumps(otro))
    (f,) = [f for f in P.filas(dir_, {}, "x") if f["data_cid"] == DAVILA]
    assert f["place_id"] is None and f["motivo"]


def test_el_ddl_no_recrea_la_tabla() -> None:
    sql = P.ddl("p", "d")
    assert sql.startswith("CREATE TABLE IF NOT EXISTS `p.d.lugares_place_id`")
    assert "data_cid STRING NOT NULL" in sql and "place_id STRING" in sql
