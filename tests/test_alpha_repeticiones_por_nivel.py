"""Repeticiones por nivel: `N_RUNS_RUBRO` / `N_RUNS_MARCA` (2026-11-19).

Incidente real (captura-whln8, RUN_ID beta-v1-20261119): el paso A se
capturó con N_RUNS=3 (preguntas de rubro, run_index 1–3) y el paso B con
N_RUNS=1 (marcas). El universo del paso B se expandía con n_runs=1, así que
las filas de rubro con run_index 2–3 que ya estaban en BigQuery no eran de
«este run»: el contador `despachado` no las sembraba y el checkpoint #1
abortó con «sobran 280» por superficie DESPUÉS de pagar el primer trozo.

Ningún test llama a un servicio pagado: providers falsos y BigQuery falso.
"""
import json
from pathlib import Path

import pytest

from segunlaia import alpha_job
from segunlaia import config as cfg

from test_alpha_job import _BigQueryFalso, _sin_gasto_previo  # noqa: F401
from test_alpha_etapas import _clase, _correr

DATA = Path(__file__).parent.parent / "data"
RUBROS = {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "banca,seguros"}


@pytest.fixture(scope="module")
def alpha():
    return (cfg.load_alpha_brands(DATA / "brands.alpha.yaml"),
            cfg.load_alpha_categories(DATA / "categories.alpha.yaml"),
            cfg.load_reactivos(DATA / "reactivos.alpha.yaml"))


def _marcas(alpha, n=3):
    brands, _, _ = alpha
    return [b.brand_id for b in brands if "banca" in b.category_ids][:n]


def _paso_a(monkeypatch, bq, prov):
    """Paso A tal como se corrió: rubros con N_RUNS=3."""
    assert _correr(monkeypatch, bq, prov,
                   {**RUBROS, "NIVEL": "rubro", "N_RUNS": "3"}) == 0
    assert {r["run_index"] for r in bq.rows} == {1, 2, 3}


class TestRepeticiones:
    def test_por_omision_las_dos_son_n_runs(self):
        assert alpha_job.repeticiones_de({}) == (1, 1)
        assert alpha_job.repeticiones_de({"N_RUNS": "3"}) == (3, 3)

    def test_cada_nivel_puede_tener_las_suyas(self):
        env = {"N_RUNS": "1", "N_RUNS_RUBRO": "3"}
        assert alpha_job.repeticiones_de(env) == (3, 1)
        env = {"N_RUNS": "3", "N_RUNS_MARCA": "1"}
        assert alpha_job.repeticiones_de(env) == (3, 1)

    @pytest.mark.parametrize("env", [{"N_RUNS_RUBRO": "0"},
                                     {"N_RUNS_MARCA": "-1"},
                                     {"N_RUNS_MARCA": "uno"},
                                     {"N_RUNS": "0"}])
    def test_un_valor_invalido_aborta(self, env):
        with pytest.raises(SystemExit, match="N_RUNS"):
            alpha_job.repeticiones_de(env)

    def test_la_expansion_usa_las_de_cada_nivel(self, alpha):
        brands, categories, reactivos = alpha
        tareas = alpha_job.expandir_tareas(
            "r", ["chatgpt"], ["api"], "cl", brands, categories, reactivos,
            n_rubro=3, n_marca=1)
        assert {t.run_index for t in tareas if t.level == "category"} == {1, 2, 3}
        assert {t.run_index for t in tareas if t.level == "brand"} == {1}
        iguales = alpha_job.expandir_tareas(
            "r", ["chatgpt"], ["api"], "cl", brands, categories, reactivos,
            n_rubro=2, n_marca=2)
        rc = cfg.RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=2, api_locale="cl")
        assert [t.response_id for t in iguales] == [
            t.response_id for t in cfg.expand_alpha_tasks(
                rc, brands, categories, reactivos)], (
            "con las dos iguales, la expansión es la de siempre, en el mismo "
            "orden")

    def test_la_declaracion_multiplica_cada_nivel_por_lo_suyo(self, alpha):
        brands, categories, reactivos = alpha
        d = alpha_job.declare_expectations(
            brands, categories, reactivos, ["chatgpt"], ["api"], 3, n_runs_marca=1)
        e = cfg.expected_alpha_counts(brands, categories, reactivos,
                                      no_search_capable=True)
        assert d["chatgpt/api"]["total"] == (
            3 * e["category_total"] + e["brand_total"])


def test_sin_escribir_con_repeticiones_distintas_cierra_contra_lo_despachado(
        monkeypatch, alpha, capsys):
    monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", {
        "chatgpt": (_clase("chatgpt"), "K", "M")})
    assert alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                           "PLATFORMS": "chatgpt", "METHODS": "api", "K": "k",
                           "N_RUNS_RUBRO": "2", "N_RUNS_MARCA": "1"}) == 0
    resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    brands, categories, reactivos = alpha
    e = cfg.expected_alpha_counts(brands, categories, reactivos,
                                  no_search_capable=True)
    assert resumen["total"] == 2 * e["category_total"] + e["brand_total"]


class TestIncidenteBetaV1:
    """Paso A con N_RUNS=3, paso B con N_RUNS=1, mismo RUN_ID."""

    def test_paso_b_con_n_runs_1_aborta_ANTES_de_pagar(self, monkeypatch,
                                                       alpha):
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt"), "claude": _clase("claude")}
        _paso_a(monkeypatch, bq, prov)
        llamadas = {p: c.llamadas for p, c in prov.items()}
        filas = len(bq.rows)
        with pytest.raises(SystemExit, match="N_RUNS_RUBRO"):
            _correr(monkeypatch, bq, prov,
                    {"NIVEL": "marca", "N_RUNS": "1",
                     "MARCAS_INCLUIDAS": ",".join(_marcas(alpha))})
        assert {p: c.llamadas for p, c in prov.items()} == llamadas, (
            "abortar después de pagar un trozo es justo lo que pasó")
        assert len(bq.rows) == filas

    def test_paso_b_con_repeticiones_por_nivel_completa(self, monkeypatch,
                                                        alpha, capsys):
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt"), "claude": _clase("claude")}
        _paso_a(monkeypatch, bq, prov)
        de_rubro = len(bq.rows)
        marcas = _marcas(alpha)
        capsys.readouterr()
        assert _correr(monkeypatch, bq, prov,
                       {"NIVEL": "marca", "N_RUNS_RUBRO": "3",
                        "N_RUNS_MARCA": "1",
                        "MARCAS_INCLUIDAS": ",".join(marcas),
                        # checkpoints en cada trozo: el que falló era el #1
                        "CHECKPOINT_UMBRAL_USD": "0.5"}) == 0
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert len(resumen["checkpoints"]) > 1
        nuevas = bq.rows[de_rubro:]
        assert {r["level"] for r in nuevas} == {"brand"}
        assert {r["run_index"] for r in nuevas} == {1}
        assert {r["brand_id"] for r in nuevas} == set(marcas)
        ids = [r["response_id"] for r in bq.rows]
        assert len(ids) == len(set(ids))

    def test_otra_superficie_del_mismo_run_no_cuenta_como_ajena(
            self, monkeypatch, alpha):
        """API y Copilot corren en ejecuciones separadas con el mismo
        RUN_ID: las filas de la otra superficie no son «ajenas»."""
        bq = _BigQueryFalso()
        _paso_a(monkeypatch, bq, {"claude": _clase("claude")})
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {**RUBROS, "NIVEL": "rubro", "N_RUNS": "3"}) == 0

    def test_relanzar_el_mismo_paso_sigue_funcionando(self, monkeypatch):
        bq = _BigQueryFalso()
        cls = _clase("chatgpt")
        _paso_a(monkeypatch, bq, {"chatgpt": cls})
        antes = cls.llamadas
        _paso_a(monkeypatch, bq, {"chatgpt": cls})
        assert cls.llamadas == antes
