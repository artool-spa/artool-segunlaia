"""El sincronizador de descripciones es seco por defecto y solo escribe con
`--ejecutar`. Sin BigQuery: cliente falso que cuenta las llamadas de escritura.
"""
from __future__ import annotations

import pytest

pytest.importorskip("google.cloud.bigquery")

from google.cloud import bigquery  # noqa: E402

from scripts import sincronizar_descripciones as S  # noqa: E402


@pytest.fixture
def mundo(monkeypatch):
    escrituras = []

    class _Tabla:
        created, num_rows = "t0", 7

        def __init__(self):
            self.schema = [bigquery.SchemaField(
                "a", "STRING", mode="NULLABLE", description="vieja")]

    viva = _Tabla()

    class _Cliente:
        def __init__(self, **kw):
            pass

        def get_table(self, ref):
            return viva

        def update_table(self, tb, campos):
            escrituras.append(campos)
            viva.schema = tb.schema
            return viva

    monkeypatch.setattr(bigquery, "Client", _Cliente)
    monkeypatch.setattr(S, "TABLAS", [("t", lambda: [
        {"name": "a", "type": "STRING", "mode": "NULLABLE",
         "description": "nueva"}])])
    return escrituras, viva


def test_por_defecto_no_escribe_e_imprime_el_diff(mundo, capsys):
    escrituras, viva = mundo
    assert S.main([]) == 0
    assert escrituras == []
    assert viva.schema[0].description == "vieja"
    salida = capsys.readouterr().out
    assert "MODO SECO" in salida and "- vieja" in salida and "+ nueva" in salida


def test_dry_run_explicito_tampoco_escribe(mundo):
    escrituras, _ = mundo
    S.main(["--dry-run", "--ejecutar"])
    assert escrituras == []


def test_ejecutar_escribe_solo_el_schema(mundo):
    escrituras, viva = mundo
    assert S.main(["--ejecutar"]) == 0
    assert escrituras == [["schema"]]
    assert viva.schema[0].description == "nueva"
    assert viva.schema[0].field_type == "STRING"


def test_solo_rechaza_tabla_desconocida(mundo):
    assert S.main(["--solo", "no_existe"]) == 2


def test_solo_filtra_y_solo_escribe_esa_tabla(mundo, monkeypatch):
    escrituras, _ = mundo
    llamadas = []
    decl = [{"name": "a", "type": "STRING", "mode": "NULLABLE",
             "description": "nueva"}]
    monkeypatch.setattr(S, "TABLAS", [
        ("t1", lambda: llamadas.append("t1") or decl),
        ("t2", lambda: llamadas.append("t2") or decl)])
    assert S.main(["--ejecutar", "--solo", "t2"]) == 0
    assert llamadas == ["t2"] and len(escrituras) == 1


def test_avisa_de_columnas_declaradas_que_la_tabla_no_tiene():
    vivos = [bigquery.SchemaField("a", "STRING")]
    assert S._sin_vivo([{"name": "a"}, {"name": "b"}], vivos) == ["b"]
