"""Filas de una categoría retirada: se reconocen, no abortan el arranque.

Incidente (relanzamiento de `beta-v1-20261119` con el catálogo que retira
`energia-electrica`): BigQuery trae 12 respuestas de rubro por superficie de
una categoría que el universo ya no pregunta, `verificar_arranque` las contó
como «ajenas» y abortó antes de despachar. Esas filas se reconocen al
arrancar y en los checkpoints; no se despacha nada nuevo para ellas, y una
categoría desconocida (no retirada) sigue abortando.

Providers falsos y BigQuery falso: nada de esto llama a un servicio pagado.
"""
import json
from pathlib import Path

import pytest

from segunlaia import alpha_checkpoint as ck
from segunlaia import alpha_job

from test_alpha_job import _BigQueryFalso, _sin_gasto_previo  # noqa: F401
from test_alpha_etapas import _clase, _correr
from test_alpha_repeticiones_por_nivel import RUBROS, _marcas, alpha  # noqa: F401

RETIRADA = "combustibles-gas"      # declarada en `categorias_retiradas:`
DESCONOCIDA = "categoria-fantasma"  # ni vigente ni retirada


def test_el_yaml_vigente_declara_la_retirada_de_los_tests():
    assert RETIRADA in alpha_job.load_retiradas({})
    assert DESCONOCIDA not in alpha_job.load_retiradas({})


def _paso_a(monkeypatch, bq, prov):
    assert _correr(monkeypatch, bq, prov,
                   {**RUBROS, "NIVEL": "rubro", "N_RUNS": "3"}) == 0


def _inyectar(bq, categoria, n=3, nivel="category"):
    """Filas del run con una categoría que el universo no tiene: copia de una
    fila real de rubro, con otro response_id."""
    base = next(r for r in bq.rows if r["level"] == "category")
    for i in range(n):
        bq.rows.append({**base, "response_id": f"{base['response_id']}-x{categoria}{i}",
                        "category_id": categoria, "level": nivel})


class TestArranque:
    def test_filas_de_categoria_retirada_no_abortan_ni_se_vuelven_a_pedir(
            self, monkeypatch, alpha, capsys):
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt")}
        _paso_a(monkeypatch, bq, prov)
        _inyectar(bq, RETIRADA)
        llamadas = prov["chatgpt"].llamadas
        filas = len(bq.rows)
        capsys.readouterr()
        # Paso B con checkpoint en cada trozo: el arranque Y los checkpoints
        # tienen que reconocer las 3 filas retiradas.
        assert _correr(monkeypatch, bq, prov,
                       {"NIVEL": "marca", "N_RUNS_RUBRO": "3", "N_RUNS_MARCA": "1",
                        "MARCAS_INCLUIDAS": ",".join(_marcas(alpha)),
                        "CHECKPOINT_UMBRAL_USD": "0.5"}) == 0
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert len(resumen["checkpoints"]) > 1
        assert prov["chatgpt"].llamadas > llamadas          # las marcas sí corrieron
        nuevas = bq.rows[filas:]
        assert {r["level"] for r in nuevas} == {"brand"}
        assert RETIRADA not in {r["category_id"] for r in nuevas}, (
            "nunca se despachan tareas nuevas para una categoría retirada")

    def test_categoria_desconocida_no_retirada_sigue_abortando(
            self, monkeypatch):
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt")}
        _paso_a(monkeypatch, bq, prov)
        _inyectar(bq, DESCONOCIDA)
        llamadas = prov["chatgpt"].llamadas
        with pytest.raises(SystemExit, match="no reconoce"):
            _correr(monkeypatch, bq, prov, {**RUBROS, "NIVEL": "rubro", "N_RUNS": "3"})
        assert prov["chatgpt"].llamadas == llamadas

    def test_solo_las_filas_de_rubro_de_la_retirada_se_reconocen(
            self, monkeypatch):
        """Una fila de MARCA con el id retirado no está en el universo y no es
        un rubro retirado: sigue siendo ajena."""
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt")}
        _paso_a(monkeypatch, bq, prov)
        _inyectar(bq, RETIRADA, n=1, nivel="brand")
        with pytest.raises(SystemExit, match="no reconoce"):
            _correr(monkeypatch, bq, prov, {**RUBROS, "NIVEL": "rubro", "N_RUNS": "3"})


class TestFuncionesPuras:
    INT = [{"platform": "chatgpt", "method": "api", "filas": 15,
            "filas_retiradas": 3}]

    def test_verificar_arranque_descuenta_las_retiradas(self):
        alpha_job.verificar_arranque(self.INT, {("chatgpt", "api"): 12},
                                     [("chatgpt", "api")])

    def test_verificar_arranque_sin_retiradas_es_identico_al_de_antes(self):
        # Sin la clave (BigQuery sin retiradas / dobles viejos) y con 0.
        for fila in ({"platform": "chatgpt", "method": "api", "filas": 15},
                     {"platform": "chatgpt", "method": "api", "filas": 15,
                      "filas_retiradas": 0}):
            with pytest.raises(SystemExit, match="chatgpt/api': 3"):
                alpha_job.verificar_arranque([fila], {("chatgpt", "api"): 12},
                                             [("chatgpt", "api")])

    def test_verificar_arranque_sobrantes_ademas_de_las_retiradas_abortan(self):
        with pytest.raises(SystemExit, match="chatgpt/api': 1"):
            alpha_job.verificar_arranque(self.INT, {("chatgpt", "api"): 11},
                                         [("chatgpt", "api")])

    def _fila(self, filas, retiradas):
        return {"platform": "chatgpt", "method": "api", "filas": filas,
                "response_ids_unicos": filas, "sin_reactivo_id": 0,
                "sin_registro": 0, "sin_web_search": 0,
                "sin_busqueda_con_fuentes": 0, "filas_retiradas": retiradas}

    def test_checkpoint_descuenta_las_retiradas(self):
        r = ck.verificar_checkpoint(
            [self._fila(15, 3)], [], despachado_por_superficie={("chatgpt", "api"): 12},
            registros_esperados={}, gasto_usd=1.0, numero=1)
        assert r["checkpoint"] == 1

    def test_checkpoint_sigue_detectando_sobrantes_y_faltantes(self):
        for filas, verbo in ((16, "sobran 1"), (14, "faltan 1")):
            with pytest.raises(ck.CheckpointFailed, match=verbo):
                ck.verificar_checkpoint(
                    [self._fila(filas, 3)], [],
                    despachado_por_superficie={("chatgpt", "api"): 12},
                    registros_esperados={}, gasto_usd=1.0, numero=1)


class TestConsultaReal:
    """El doble de BigQuery reimplementa el predicado; esto fija el del SQL
    real y que los ids retirados viajen como parámetro."""

    def test_el_sql_cuenta_solo_rubros_de_las_retiradas_y_las_pasa_por_parametro(self):
        class _Job:
            def result(self):
                return []

        class _Cliente:
            def __init__(self):
                self.consultas = []

            def query(self, sql, job_config=None):
                self.consultas.append((sql, job_config))
                return _Job()

        c = _Cliente()
        ck.consultar_checkpoint(c, "p", "d", "run", retiradas=(RETIRADA, "otra"))
        sql, config = c.consultas[0]
        assert "COUNTIF(level = 'category' AND category_id IN UNNEST(@retiradas))" in sql
        pasados = {p.name: p.values for p in config.query_parameters
                   if hasattr(p, "values")}
        assert pasados == {"retiradas": [RETIRADA, "otra"]}

    def test_sin_retiradas_el_parametro_viaja_vacio(self):
        class _C:
            def query(self, sql, job_config=None):
                self.config = getattr(self, "config", job_config)  # la 1.ª: integridad
                return type("J", (), {"result": lambda s: []})()

        c = _C()
        ck.consultar_checkpoint(c, "p", "d", "run")
        assert [p.values for p in c.config.query_parameters
                if p.name == "retiradas" and hasattr(p, "values")] == [[]]
