"""Captura en dos pasos: `NIVEL` y `MARCAS_INCLUIDAS`.

Paso A: solo las preguntas de rubro (`NIVEL=rubro`, reactivos 1.1–1.4).
Paso B: solo las de marca (`NIVEL=marca`), y solo para las marcas que el
paso A mencionó en la 1.1 (`MARCAS_INCLUIDAS`). Los dos filtros se componen
con ETAPA/CATEGORIAS_PRIORIDAD y relanzan con el MISMO RUN_ID.

Ningún test llama a un servicio pagado: providers falsos y BigQuery falso.
"""
import json
from pathlib import Path

import pytest

from segunlaia import alpha_job
from segunlaia import config as cfg
from segunlaia.alpha_checkpoint import costo_por_llamada
from segunlaia.models import HarvestTask

from test_alpha_job import _BigQueryFalso, _sin_gasto_previo  # noqa: F401
from test_alpha_etapas import _clase, _correr

DATA = Path(__file__).parent.parent / "data"
PRI = {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "lanzamiento"}


@pytest.fixture(scope="module")
def alpha():
    return (cfg.load_alpha_brands(DATA / "brands.alpha.yaml"),
            cfg.load_alpha_categories(DATA / "categories.alpha.yaml"),
            cfg.load_reactivos(DATA / "reactivos.alpha.yaml"))


def _tarea(level, sujeto):
    return HarvestTask(
        run_id="r", method="api", platform="chatgpt", locale="none",
        level=level, brand_id=sujeto if level == "brand" else None,
        category_id=sujeto if level == "category" else None,
        prompt_id="p", prompt_text="t", run_index=1)


def _resumen(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


# --- NIVEL ------------------------------------------------------------------

class TestNivel:
    @pytest.mark.parametrize("valor,esperado", [
        (None, "todo"), ("", "todo"), ("  ", "todo"), ("todo", "todo"),
        ("rubro", "rubro"), ("MARCA", "marca"), (" rubro ", "rubro")])
    def test_valores_validos(self, valor, esperado):
        assert alpha_job.validar_nivel(valor) == esperado

    @pytest.mark.parametrize("valor", ["categoria", "brand", "category",
                                       "rubros", "rubro,marca", "ambos"])
    def test_un_nivel_invalido_aborta_nombrando_la_variable(self, valor):
        with pytest.raises(SystemExit, match="NIVEL"):
            alpha_job.validar_nivel(valor)

    def test_rubro_admite_solo_categoria_y_marca_solo_marca(self):
        rubro = alpha_job.Alcance("rubro", None)
        marca = alpha_job.Alcance("marca", None)
        todo = alpha_job.Alcance("todo", None)
        cat, br = _tarea("category", "banca"), _tarea("brand", "m1")
        assert (rubro.admite(cat), rubro.admite(br)) == (True, False)
        assert (marca.admite(cat), marca.admite(br)) == (False, True)
        assert (todo.admite(cat), todo.admite(br)) == (True, True)
        assert not todo.activo and rubro.activo and marca.activo


# --- MARCAS_INCLUIDAS -------------------------------------------------------

class TestMarcasIncluidas:
    def test_sin_variable_no_hay_filtro(self, alpha):
        assert alpha_job.marcas_incluidas_de({}, alpha[0]) is None

    def test_lista_literal(self, alpha):
        got = alpha_job.marcas_incluidas_de(
            {"MARCAS_INCLUIDAS": " aquachile, blumar ,,"}, alpha[0])
        assert got == frozenset({"aquachile", "blumar"})

    @pytest.mark.parametrize("valor", ["", "   ", ",", " , ,"])
    def test_lista_vacia_explicita_aborta_no_es_todas(self, alpha, valor):
        with pytest.raises(SystemExit, match="vac"):
            alpha_job.marcas_incluidas_de({"MARCAS_INCLUIDAS": valor},
                                          alpha[0])

    def test_un_id_desconocido_aborta_nombrandolo(self, alpha):
        with pytest.raises(SystemExit, match="aquachilee"):
            alpha_job.marcas_incluidas_de(
                {"MARCAS_INCLUIDAS": "blumar,aquachilee"}, alpha[0])

    def test_archivo_local_uno_por_linea_con_comentarios(self, alpha,
                                                         tmp_path):
        ruta = tmp_path / "marcas.txt"
        ruta.write_text("# paso B\naquachile\n\n  blumar  \n# fin\n")
        got = alpha_job.marcas_incluidas_de(
            {"MARCAS_INCLUIDAS": str(ruta)}, alpha[0])
        assert got == frozenset({"aquachile", "blumar"})

    def test_archivo_local_vacio_aborta(self, alpha, tmp_path):
        ruta = tmp_path / "marcas.txt"
        ruta.write_text("# nada\n\n")
        with pytest.raises(SystemExit, match="vac"):
            alpha_job.marcas_incluidas_de(
                {"MARCAS_INCLUIDAS": str(ruta)}, alpha[0])

    def test_una_ruta_que_no_existe_aborta_y_no_se_lee_como_id(self, alpha,
                                                               tmp_path):
        ruta = tmp_path / "no-esta.txt"
        with pytest.raises(SystemExit, match="no existe"):
            alpha_job.marcas_incluidas_de(
                {"MARCAS_INCLUIDAS": str(ruta)}, alpha[0])

    def test_gs_se_lee_con_storage(self, alpha, monkeypatch):
        leidas = []

        def leer(uri):
            leidas.append(uri)
            return "aquachile\nblumar\n"

        monkeypatch.setattr(alpha_job, "_leer_gcs", leer)
        got = alpha_job.marcas_incluidas_de(
            {"MARCAS_INCLUIDAS": "gs://b/paso-b.txt"}, alpha[0])
        assert leidas == ["gs://b/paso-b.txt"]
        assert got == frozenset({"aquachile", "blumar"})

    def test_con_nivel_rubro_aborta_porque_no_tendria_efecto(self, alpha):
        with pytest.raises(SystemExit, match="MARCAS_INCLUIDAS"):
            alpha_job.alcance_de({"NIVEL": "rubro",
                                  "MARCAS_INCLUIDAS": "blumar"}, alpha[0])

    def test_limita_solo_las_tareas_de_marca(self):
        a = alpha_job.Alcance("todo", frozenset({"m1"}))
        assert a.activo
        assert a.admite(_tarea("brand", "m1"))
        assert not a.admite(_tarea("brand", "m2"))
        assert a.admite(_tarea("category", "banca")), (
            "las de rubro no se tocan")


# --- El job entero ----------------------------------------------------------

def _marcas_prioritarias(alpha):
    brands, categories, _ = alpha
    pri = alpha_job.categorias_de_prioridad("lanzamiento", categories)
    return sorted(b.brand_id for b in brands if set(b.category_ids) & pri)


class TestDosPasosDeExtremoAExtremo:
    def test_paso_a_solo_pregunta_rubros(self, monkeypatch, capsys):
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {**PRI, "NIVEL": "rubro"}) == 0
        assert {r["level"] for r in bq.rows} == {"category"}
        # 12 categorías de captura (9 rubros + 3 componentes de alimentos)
        # × 4 reactivos de categoría (1.1–1.4).
        assert len(bq.rows) == 12 * 4
        resumen = _resumen(capsys)
        est = resumen["estimacion"]["chatgpt/api"]
        assert est["tareas"] == 48
        assert est["costo_usd"] == pytest.approx(
            48 * costo_por_llamada("chatgpt", "api"))

    def test_paso_b_solo_las_marcas_incluidas(self, monkeypatch, alpha,
                                              capsys):
        brands, _, _ = alpha
        elegidas = _marcas_prioritarias(alpha)[:3]
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {**PRI, "NIVEL": "marca",
                        "MARCAS_INCLUIDAS": ",".join(elegidas)}) == 0
        assert {r["level"] for r in bq.rows} == {"brand"}
        assert {r["brand_id"] for r in bq.rows} == set(elegidas)
        rc = cfg.RunConfig(run_id="run-etapas", platforms=["chatgpt"],
                           methods=["api"], n_runs=1, api_locale="cl")
        esperadas = [t for t in cfg.expand_alpha_tasks(rc, brands, alpha[1],
                                                       alpha[2])
                     if t.brand_id in elegidas]
        assert len(bq.rows) == len(esperadas)
        assert _resumen(capsys)["estimacion"]["chatgpt/api"]["tareas"] == len(
            esperadas)

    def test_marca_incluida_fuera_de_la_etapa_no_se_despacha_y_se_avisa(
            self, monkeypatch, alpha, capsys, caplog):
        brands, categories, _ = alpha
        pri = alpha_job.categorias_de_prioridad("lanzamiento", categories)
        ajena = next(b.brand_id for b in brands
                     if b.category_ids and not set(b.category_ids) & pri)
        propia = _marcas_prioritarias(alpha)[0]
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {**PRI, "NIVEL": "marca",
                        "MARCAS_INCLUIDAS": f"{propia},{ajena}"}) == 0
        assert {r["brand_id"] for r in bq.rows} == {propia}
        resumen = _resumen(capsys)
        assert resumen["alcance"]["marcas_sin_tareas"] == [ajena]
        assert ajena in caplog.text

    def test_paso_a_mas_paso_b_con_todas_las_marcas_es_la_etapa_entera(
            self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        cls = _clase("chatgpt")
        assert _correr(monkeypatch, bq, {"chatgpt": cls},
                       {**PRI, "NIVEL": "rubro"}) == 0
        assert _correr(monkeypatch, bq, {"chatgpt": cls},
                       {**PRI, "NIVEL": "marca", "MARCAS_INCLUIDAS":
                        ",".join(_marcas_prioritarias(alpha))}) == 0
        ids = [r["response_id"] for r in bq.rows]
        # 2176 = la etapa 'prioridad' entera de una plataforma capaz
        # (test_alpha_etapas::test_las_dos_etapas_juntas...); eran 1924
        # antes de que la 2.1 pasara a ir solo en base, y 2016
        # antes de sumar CMP a minería (2026-11-21); 2048 desde que Novandino
        # entra al catálogo; 2176 con las 8 marcas de
        # diciembre en banca, clínicas y farmacias.
        assert len(ids) == len(set(ids)) == 2176

    def test_el_paso_a_relanzado_no_vuelve_a_pagar_y_estima_cero(
            self, monkeypatch, capsys):
        bq = _BigQueryFalso()
        cls = _clase("chatgpt")
        env = {**PRI, "NIVEL": "rubro"}
        _correr(monkeypatch, bq, {"chatgpt": cls}, env)
        capsys.readouterr()
        antes = cls.llamadas
        assert _correr(monkeypatch, bq, {"chatgpt": cls}, env) == 0
        assert cls.llamadas == antes
        est = _resumen(capsys)["estimacion"]["chatgpt/api"]
        assert (est["tareas"], est["costo_usd"]) == (0, 0)

    def test_sin_escribir_con_nivel_no_exige_el_universo_completo(
            self, monkeypatch, alpha, capsys):
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", {
            "chatgpt": (_clase("chatgpt"), "K", "M")})
        rc = alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                             "PLATFORMS": "chatgpt", "METHODS": "api",
                             "K": "k", "NIVEL": "rubro"})
        assert rc == 0
        brands, categories, reactivos = alpha
        rc_ = cfg.RunConfig(run_id="r", platforms=["chatgpt"],
                            methods=["api"], n_runs=1, api_locale="cl")
        de_rubro = sum(1 for t in cfg.expand_alpha_tasks(
            rc_, brands, categories, reactivos) if t.level == "category")
        assert _resumen(capsys)["total"] == de_rubro

    def test_sin_escribir_con_marcas_incluidas_sin_etapa(self, monkeypatch,
                                                    alpha, capsys):
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", {
            "chatgpt": (_clase("chatgpt"), "K", "M")})
        rc = alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                             "PLATFORMS": "chatgpt", "METHODS": "api",
                             "K": "k", "NIVEL": "marca",
                             "MARCAS_INCLUIDAS": "aquachile"})
        assert rc == 0
        brands, categories, reactivos = alpha
        rc_ = cfg.RunConfig(run_id="r", platforms=["chatgpt"],
                            methods=["api"], n_runs=1, api_locale="cl")
        de_aquachile = sum(1 for t in cfg.expand_alpha_tasks(
            rc_, brands, categories, reactivos) if t.brand_id == "aquachile")
        assert 0 < _resumen(capsys)["total"] == de_aquachile

    @pytest.mark.parametrize("env", [
        {"NIVEL": "rubros"},
        {"MARCAS_INCLUIDAS": ""},
        {"MARCAS_INCLUIDAS": "no-es-una-marca"},
        {"NIVEL": "rubro", "MARCAS_INCLUIDAS": "aquachile"},
    ])
    def test_config_invalida_aborta_antes_de_construir_providers(
            self, monkeypatch, env):
        construidos = []
        monkeypatch.setattr(alpha_job, "build_alpha_providers",
                            lambda *a, **kw: construidos.append(1))
        with pytest.raises(SystemExit):
            alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                            "PLATFORMS": "chatgpt", **env})
        assert construidos == []


# --- v2: Alimentos se mide solo con `alimentos` -------------

LISTA_V2 = ("afp,alimentos,banca,clinicas,farmacias,mineria,seguros,"
            "supermercados,telecomunicaciones,tiendas-departamento")


class TestListaExplicitaV2:
    def test_paso_a_con_la_lista_explicita_no_pregunta_carnes_ni_lacteos(
            self, monkeypatch):
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": LISTA_V2,
                        "NIVEL": "rubro"}) == 0
        cats = {r["category_id"] for r in bq.rows}
        assert cats == set(LISTA_V2.split(","))
        assert len(bq.rows) == 10 * 4   # 10 rubros × 1.1–1.4

    def test_paso_b_sin_etapa_incluye_marcas_de_carnes_y_lacteos(
            self, monkeypatch, alpha, capsys):
        """Con ETAPA=prioridad y la lista v2, una marca SOLO de lácteos o
        carnes quedaría sin tareas (su rubro no está en la lista): el paso B
        va sin ETAPA; MARCAS_INCLUIDAS ya acota."""
        brands, _, _ = alpha
        lactea = next(b.brand_id for b in brands if b.category_ids
                      and set(b.category_ids) <= {"lacteos", "carnes-avicola"})
        bq = _BigQueryFalso()
        _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": LISTA_V2,
                 "NIVEL": "marca", "MARCAS_INCLUIDAS": lactea})
        assert bq.rows == []
        assert _resumen(capsys)["alcance"]["marcas_sin_tareas"] == [lactea]
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       {"NIVEL": "marca", "MARCAS_INCLUIDAS": lactea}) == 0
        assert {r["brand_id"] for r in bq.rows} == {lactea}
