"""Captura por etapas de rubro y parada limpia por cuota diaria.

Contexto: Gemini con búsqueda tiene 1.500 solicitudes/día por proyecto y la
captura necesita ~4,4 días. Se capturan primero los 10 rubros del
lanzamiento en las 6 plataformas (`ETAPA=prioridad`) y después el resto
(`ETAPA=resto`), relanzando con el MISMO RUN_ID. Cuando la cuota diaria se
agota, el job termina limpio y no deja filas de error que impidan
recapturar al día siguiente.

Ningún test llama a un servicio pagado: providers falsos y BigQuery falso.
"""
import threading
from pathlib import Path

import pytest

from segunlaia import alpha_job
from segunlaia import config as cfg
from segunlaia.alpha_concurrencia import (
    MARCA_CUOTA_DIARIA, ProviderConcurrente, es_cuota_diaria)
from segunlaia.models import HarvestOutcome, HarvestTask
from segunlaia.providers.base import ProviderError

from test_alpha_job import _BigQueryFalso, _sin_gasto_previo  # noqa: F401

DATA = Path(__file__).parent.parent / "data"

ERROR_DIARIO = ("429 RESOURCE_EXHAUSTED. You exceeded your current quota "
                "(quotaId: GenerateRequestsPerDayPerProjectPerModel)")
ERROR_POR_MINUTO = ("429 RESOURCE_EXHAUSTED. Quota exceeded "
                    "(quotaId: GenerateRequestsPerMinutePerProjectPerModel)")


@pytest.fixture(scope="module")
def alpha():
    return (cfg.load_alpha_brands(DATA / "brands.alpha.yaml"),
            cfg.load_alpha_categories(DATA / "categories.alpha.yaml"),
            cfg.load_reactivos(DATA / "reactivos.alpha.yaml"))


@pytest.fixture(scope="module")
def universo_gemini(alpha):
    brands, categories, reactivos = alpha
    rc = cfg.RunConfig(run_id="x", platforms=["gemini"], methods=["api"],
                       n_runs=1, api_locale="cl")
    return alpha_job.aplicar_excepciones_de_locale(
        cfg.expand_alpha_tasks(rc, brands, categories, reactivos))


def _etapa(alpha, nombre, rubros="lanzamiento", **extra):
    brands, categories, _ = alpha
    env = {"ETAPA": nombre, "CATEGORIAS_PRIORIDAD": rubros, **extra}
    return alpha_job.etapa_de(env, ["gemini"], brands, categories)


# --- Qué entra en cada etapa ---------------------------------------------

class TestParticionPorRubro:
    def test_los_diez_rubros_son_los_del_panel(self):
        """Los del lanzamiento son los que el panel publicaba entonces: la
        lista de hoy cambió Alimentos por Isapres (ya capturada entera) y
        sumó los nueve rubros del 2026-12-03, y cambiar la lista del panel no
        cambia qué se captura primero."""
        from segunlaia.api.panel.store import CATEGORIAS_LISTADAS
        nueve = {"aerolineas", "courier-logistica", "distribucion-electrica",
                 "estaciones-servicio", "forestal-celulosa", "gas",
                 "generacion-electrica", "sanitarias", "transmision-electrica",
                 "ecommerce"}
        assert nueve <= set(CATEGORIAS_LISTADAS)
        assert alpha_job.CATEGORIAS_LANZAMIENTO == tuple(sorted(
            (set(CATEGORIAS_LISTADAS) - {"isapres"} - nueve)
            | {"alimentos", "carnes-avicola", "lacteos"}))

    def test_lanzamiento_captura_alimentos_carnes_y_lacteos(self, alpha):
        _, categories, _ = alpha
        ids = alpha_job.categorias_de_prioridad("lanzamiento", categories)
        assert {"alimentos", "carnes-avicola", "lacteos"} <= ids
        assert len(ids) == 9 + 3  # 9 rubros + alimentos, carnes-avicola y lacteos

    def test_un_rubro_desconocido_aborta_antes_de_gastar(self, alpha):
        _, categories, _ = alpha
        with pytest.raises(SystemExit, match="bancas"):
            alpha_job.categorias_de_prioridad("banca,bancas", categories)

    def test_sin_rubros_la_etapa_aborta(self, alpha):
        brands, categories, _ = alpha
        with pytest.raises(SystemExit, match="CATEGORIAS_PRIORIDAD"):
            alpha_job.etapa_de({"ETAPA": "prioridad"}, ["gemini"], brands,
                               categories)

    @pytest.mark.parametrize("valor", ["prioritaria", "1", "ambas", "resto,todo"])
    def test_una_etapa_invalida_aborta(self, valor):
        with pytest.raises(SystemExit, match="ETAPA"):
            alpha_job.validar_etapa(valor)

    def test_prioridad_y_resto_son_complementos_exactos(self, alpha,
                                                        universo_gemini):
        pri = _etapa(alpha, "prioridad")
        res = _etapa(alpha, "resto")
        en_pri = {t.response_id for t in universo_gemini if pri.admite(t)}
        en_res = {t.response_id for t in universo_gemini if res.admite(t)}
        assert en_pri and en_res
        assert not (en_pri & en_res), "una tarea en las dos etapas se pagaría dos veces"
        assert en_pri | en_res == {t.response_id for t in universo_gemini}

    def test_cifras_de_gemini_con_los_datos_de_hoy(self, alpha, universo_gemini):
        pri = _etapa(alpha, "prioridad")
        mias = [t for t in universo_gemini if pri.admite(t)]
        con = [t for t in mias if t.web_search is not False]
        # Eran 1.924 y 1.609 antes de que la 2.1 va solo en base.
        # +14 mineras; +16 y +13 con CMP (2026-11-21); +16 y +13 con Novandino
        # en el catálogo.
        # +128 y +104 con las 8 marcas de diciembre en banca, clínicas y
        # farmacias.
        assert (len(mias), len(con)) == (2176, 1777)
        assert sum(1 for t in con if t.level == "category") == 48  # 12 cat x 4
        resto = [t for t in universo_gemini if not pri.admite(t)
                 and t.web_search is not False]
        # +203 por los rubros eléctricos (2026-12-03), ninguno prioritario:
        # 15 marcas × 13 con búsqueda y 2 rubros netos × 4.
        # +637 = 49 de las marcas de diciembre fuera de los
        # rubros de lanzamiento × 13 tareas con búsqueda.
        assert len(resto) == 7230

    def test_marca_multicategoria_entra_con_un_solo_rubro_prioritario(self):
        """La principal es de otro rubro; la secundaria es prioritaria."""
        etapa = alpha_job.Etapa(
            "prioridad", frozenset({"banca"}),
            {"m1": {"retail", "banca"}, "m2": {"retail"}})
        marca = lambda b: HarvestTask(   # noqa: E731
            run_id="r", method="api", platform="gemini", locale="none",
            level="brand", brand_id=b, category_id=None, prompt_id="p",
            prompt_text="t", run_index=1)
        assert etapa.admite(marca("m1"))
        assert not etapa.admite(marca("m2"))
        resto = alpha_job.Etapa("resto", etapa.categorias,
                                etapa.categorias_de_marca)
        assert not resto.admite(marca("m1"))
        assert resto.admite(marca("m2"))

    def test_la_etapa_puede_limitarse_a_una_plataforma(self, alpha):
        brands, categories, _ = alpha
        etapa = alpha_job.etapa_de(
            {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "banca",
             "ETAPA_PLATAFORMAS": "gemini"},
            ["gemini", "chatgpt"], brands, categories)
        t = lambda p: HarvestTask(   # noqa: E731
            run_id="r", method="api", platform=p, locale="none",
            level="category", brand_id=None, category_id="seguros",
            prompt_id="p", prompt_text="t", run_index=1)
        assert not etapa.admite(t("gemini"))   # seguros no es banca
        assert etapa.admite(t("chatgpt"))      # chatgpt corre completo

    def test_etapa_plataformas_ajena_aborta(self, alpha):
        brands, categories, _ = alpha
        with pytest.raises(SystemExit, match="ETAPA_PLATAFORMAS"):
            alpha_job.etapa_de(
                {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "banca",
                 "ETAPA_PLATAFORMAS": "perplexity"},
                ["gemini"], brands, categories)


# --- Detección de la cuota diaria ----------------------------------------

class TestDeteccionDeCuotaDiaria:
    def test_el_429_diario_se_reconoce(self):
        assert es_cuota_diaria(ProviderError(ERROR_DIARIO))

    def test_el_429_por_minuto_NO_es_cuota_diaria(self):
        assert not es_cuota_diaria(ProviderError(ERROR_POR_MINUTO))

    def test_un_error_comun_que_dice_daily_no_es_cuota(self):
        assert not es_cuota_diaria(ProviderError("500 daily build failed"))

    def test_la_causa_original_tambien_cuenta(self):
        try:
            try:
                raise RuntimeError(ERROR_DIARIO)
            except RuntimeError as inner:
                raise ProviderError("gemini/api: fallo") from inner
        except ProviderError as exc:
            assert es_cuota_diaria(exc)


class _InnerQueSeAgota:
    """Provider que atiende `ok` llamadas y después devuelve el 429 diario."""
    platform = "gemini"
    method = "api"

    def __init__(self, ok, error=ERROR_DIARIO):
        self.ok, self.error, self.llamadas = ok, error, 0
        self._lock = threading.Lock()

    def harvest(self, tasks):
        with self._lock:
            self.llamadas += 1
            n = self.llamadas
        if n > self.ok:
            raise ProviderError(self.error)
        return [HarvestOutcome(answer_text="ok") for _ in tasks]


def _tareas(n):
    return [HarvestTask(run_id="r", method="api", platform="gemini",
                        locale="none", level="category", brand_id=None,
                        category_id=f"c{i}", prompt_id=f"p{i}", prompt_text="t",
                        run_index=1) for i in range(n)]


class TestProviderConcurrenteAnteCuotaDiaria:
    def _correr(self, ok, n=40, error=ERROR_DIARIO, concurrencia=4):
        esperas = []
        inner = _InnerQueSeAgota(ok, error)
        prov = ProviderConcurrente(inner, concurrencia=concurrencia,
                                   sleep=esperas.append)
        return inner, prov, esperas, prov.harvest(_tareas(n))

    def test_no_reintenta_ni_espera_y_marca_lo_que_falta(self):
        inner, prov, esperas, out = self._correr(ok=10)
        assert esperas == [], "esperar segundos no cura una cuota diaria"
        assert len(out) == 40, "el contrato exige un outcome por tarea"
        hechas = [o for o in out if o.status == "ok"]
        marcadas = [o for o in out
                    if (o.error_message or "").startswith(MARCA_CUOTA_DIARIA)]
        assert len(hechas) == 10 and len(marcadas) == 30
        # Con cuota agotada no se sigue golpeando al proveedor: a lo más las
        # llamadas que ya estaban en vuelo.
        assert inner.llamadas <= 10 + 4
        assert prov.cuota_diaria_agotada.is_set()

    def test_el_429_por_minuto_sigue_reintentando_como_siempre(self):
        inner, prov, esperas, out = self._correr(
            ok=0, n=1, error=ERROR_POR_MINUTO)
        assert len(esperas) == 3 and inner.llamadas == 4
        assert not prov.cuota_diaria_agotada.is_set()
        assert not out[0].error_message.startswith(MARCA_CUOTA_DIARIA)


# --- Qué se persiste de un trozo cortado por cuota ------------------------

def _fila(level, sujeto, status="ok", marca=False):
    return {"level": level, "status": status,
            "brand_id": sujeto if level == "brand" else None,
            "category_id": sujeto if level == "category" else None,
            "platform": "gemini", "method": "api",
            "error_message": (f"{MARCA_CUOTA_DIARIA}: x" if marca else
                              ("otro" if status == "error" else None)),
            "response_id": f"{level}-{sujeto}-{status}-{marca}"}


class TestSepararFilasPorCuota:
    def _summary(self, filas):
        c = {"ok": 0, "empty": 0, "error": 0}
        for f in filas:
            c[f["status"]] += 1
        return {"total": len(filas), **c, "platforms_down": [],
                "by_platform": {"gemini/api": {
                    "total": len(filas), **c, "down": c["ok"] == 0,
                    "platform_detail": "m"}}}

    def test_sin_cuota_no_toca_nada(self):
        filas = [_fila("brand", "a"), _fila("brand", "b", "error")]
        q, r, s = alpha_job.separar_filas_por_cuota(filas, self._summary(filas))
        assert q == filas and r == [] and s["error"] == 1

    def test_se_retiene_el_sujeto_entero_no_solo_la_fila_marcada(self):
        """Una marca cortada a la mitad rompería la igualdad de registros."""
        filas = [_fila("brand", "a"), _fila("brand", "b"),
                 _fila("brand", "b", "error", marca=True),
                 _fila("brand", "c", "error", marca=True)]
        q, r, s = alpha_job.separar_filas_por_cuota(filas, self._summary(filas))
        assert {f["brand_id"] for f in q} == {"a"}
        assert len(r) == 3
        assert (s["total"], s["ok"], s["error"]) == (1, 1, 0)
        assert s["by_platform"]["gemini/api"]["total"] == 1

    def test_un_error_comun_NO_se_retiene(self):
        """Un error de verdad sigue siendo una fila de error (regla C1)."""
        filas = [_fila("brand", "a", "error"),
                 _fila("brand", "b", "error", marca=True)]
        q, r, s = alpha_job.separar_filas_por_cuota(filas, self._summary(filas))
        assert [f["brand_id"] for f in q] == ["a"]
        assert s["error"] == 1

    def test_si_todo_el_trozo_era_cuota_no_queda_plataforma_caida(self):
        filas = [_fila("brand", "a", "error", marca=True)]
        sm = self._summary(filas)
        sm["platforms_down"] = ["gemini/api"]
        q, r, s = alpha_job.separar_filas_por_cuota(filas, sm)
        assert q == [] and s["platforms_down"] == [] and s["by_platform"] == {}


# --- El job entero: etapas y cuota, contra BigQuery falso -----------------

class _Provider:
    """Provider falso de plataforma `nombre` que atiende `cupo` llamadas por
    "día" y después devuelve el 429 diario. `cupo=None` no tiene tope."""
    method = "api"
    supports_no_search = True
    cupo = None
    llamadas = 0
    _lock = threading.Lock()

    def __init__(self, api_key, model=None, temperature=0, seed=None,
                 search=True):
        self.search = search
        self.model = "fake"

    def harvest(self, tasks):
        cls = type(self)
        with cls._lock:
            cls.llamadas += len(tasks)
            pasado = cls.cupo is not None and cls.llamadas > cls.cupo
        if pasado:
            raise ProviderError(ERROR_DIARIO)
        return [HarvestOutcome(
            answer_text="ok", platform_detail="fake",
            sources=[{"title": "t", "url": "u", "domain": "d", "position": 1}]
            if self.search else []) for _ in tasks]


def _clase(nombre, cupo=None):
    return type(f"_P_{nombre}", (_Provider,),
                {"platform": nombre, "cupo": cupo, "llamadas": 0,
                 "_lock": threading.Lock()})


def _correr(monkeypatch, bq, proveedores, env_extra=None):
    """`proveedores`: {plataforma: clase}. Mismo cableado que
    `_correr_job_con_bq` de test_alpha_job, pero con varias plataformas."""
    monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", {
        p: (c, f"KEY_{p.upper()}", f"MODEL_{p.upper()}")
        for p, c in proveedores.items()})
    monkeypatch.setattr(alpha_job, "_bq_client", lambda p: object())
    import segunlaia.bq as bqmod
    monkeypatch.setattr(bqmod, "ensure_schema", lambda *a, **kw: None)
    monkeypatch.setattr(
        bqmod, "write_rows_idempotent",
        lambda client, project, dataset, rows, **kw: (
            bq.persistir(rows, kw.get("replace_error_rows", False))
            or len(rows)))
    monkeypatch.setattr(
        bqmod, "existing_response_ids",
        lambda c, p, d, run_id, table="raw_responses", exclude_statuses=():
        bq.response_ids(run_id, exclude_statuses))
    monkeypatch.setattr(
        alpha_job, "consultar_checkpoint",
        lambda client, project, dataset, run_id, table="raw_responses", retiradas=():
        bq.agregar(run_id, retiradas))
    env = {"RUN_ID": "run-etapas", "GCP_PROJECT": "p",
           "PLATFORMS": ",".join(proveedores), "METHODS": "api", "N_RUNS": "1",
           "CHECKPOINT_UMBRAL_USD": "3", "TROZO_OBJETIVO_USD": "3",
           **{f"KEY_{p.upper()}": "k" for p in proveedores},
           **(env_extra or {})}
    return alpha_job.main(env)


def _esperado(alpha, plataformas=1):
    brands, categories, reactivos = alpha
    return plataformas * cfg.expected_alpha_counts(
        brands, categories, reactivos, no_search_capable=True)["total"]


def _por_plataforma(bq):
    out = {}
    for r in bq.rows:
        out[r["platform"]] = out.get(r["platform"], 0) + 1
    return out


class TestEtapasDeExtremoAExtremo:
    PRI = {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "lanzamiento"}
    RES = {"ETAPA": "resto", "CATEGORIAS_PRIORIDAD": "lanzamiento"}

    def test_las_dos_etapas_juntas_dan_exactamente_el_run_completo(
            self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        prov = {"chatgpt": _clase("chatgpt"), "claude": _clase("claude")}
        assert _correr(monkeypatch, bq, prov, self.PRI) == 0
        tras_pri = _por_plataforma(bq)
        assert tras_pri == {"chatgpt": 2176, "claude": 2176}  # marcas de diciembre en el catálogo
        assert _correr(monkeypatch, bq, prov, self.RES) == 0
        ids = [r["response_id"] for r in bq.rows]
        assert len(ids) == len(set(ids)) == _esperado(alpha, 2), (
            "dos etapas deben sumar el run completo, sin duplicar")
        assert all(r["status"] == "ok" for r in bq.rows)

    def test_la_etapa_1_solo_pregunta_por_los_rubros_prioritarios(
            self, monkeypatch, alpha):
        brands, _, _ = alpha
        pri_ids = alpha_job.categorias_de_prioridad(
            "lanzamiento", alpha[1])
        cats = {b.brand_id: set(b.category_ids) for b in brands}
        bq = _BigQueryFalso()
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")},
                       self.PRI) == 0
        for r in bq.rows:
            if r["level"] == "category":
                assert r["category_id"] in pri_ids
            else:
                assert cats[r["brand_id"]] & pri_ids

    def test_relanzar_la_misma_etapa_no_vuelve_a_llamar_ni_duplica(
            self, monkeypatch):
        bq = _BigQueryFalso()
        cls = _clase("chatgpt")
        assert _correr(monkeypatch, bq, {"chatgpt": cls}, self.PRI) == 0
        antes, filas = cls.llamadas, len(bq.rows)
        assert _correr(monkeypatch, bq, {"chatgpt": cls}, self.PRI) == 0
        assert cls.llamadas == antes and len(bq.rows) == filas

    def test_el_cierre_declara_la_etapa_y_el_total_pendiente(
            self, monkeypatch, capsys):
        import json
        bq = _BigQueryFalso()
        _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt")}, self.PRI)
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert resumen["etapa"] == "prioridad"
        cob = resumen["cobertura"]
        assert cob["run_completo"] is False
        e = cob["por_superficie"]["chatgpt/api"]
        assert e["persistidas"] == 2176 and e["pendientes_total"] > 0  # marcas de diciembre en el catálogo
        assert e["pendientes_en_alcance"] == 0
        decl = resumen["declaracion"]["chatgpt/api"]["etapa"]
        assert decl["tareas_de_la_etapa"] == 2176  # marcas de diciembre en el catálogo

    def test_al_completar_el_run_el_cierre_verifica_el_total_declarado(
            self, monkeypatch, capsys):
        import json
        bq = _BigQueryFalso()
        cls = _clase("chatgpt")
        _correr(monkeypatch, bq, {"chatgpt": cls}, self.PRI)
        _correr(monkeypatch, bq, {"chatgpt": cls}, self.RES)
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert resumen["cobertura"]["run_completo"] is True

    def test_sin_escribir_con_etapa_verifica_contra_las_tareas_de_la_etapa(
            self, monkeypatch, capsys):
        monkeypatch.setattr(alpha_job, "API_PROVIDER_CLASSES", {
            "chatgpt": (_clase("chatgpt"), "K", "M")})
        rc = alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                             "PLATFORMS": "chatgpt", "METHODS": "api",
                             "K": "k", **self.PRI})
        assert rc == 0

    def test_la_etapa_sin_rubros_aborta_antes_de_construir_providers(
            self, monkeypatch):
        construidos = []
        monkeypatch.setattr(alpha_job, "build_alpha_providers",
                            lambda *a, **kw: construidos.append(1))
        with pytest.raises(SystemExit):
            alpha_job.main({"RUN_ID": "r", "SIN_ESCRIBIR_BQ": "on",
                            "PLATFORMS": "chatgpt", "ETAPA": "prioridad"})
        assert construidos == []


class TestCuotaDiariaDeExtremoAExtremo:
    def test_el_job_termina_limpio_y_no_deja_errores_en_la_tabla(
            self, monkeypatch, alpha, capsys):
        import json
        bq = _BigQueryFalso()
        gem = _clase("claude", cupo=600)   # una plataforma con cuota diaria
        assert _correr(monkeypatch, bq, {"chatgpt": _clase("chatgpt"),
                                         "claude": gem}) == 0
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        # Las demás plataformas terminaron completas.
        assert _por_plataforma(bq)["chatgpt"] == _esperado(alpha)
        # La que se quedó sin cuota está incompleta, sin NINGUNA fila de error.
        assert 0 < _por_plataforma(bq)["claude"] < _esperado(alpha)
        assert [r for r in bq.rows if r["status"] == "error"] == []
        assert resumen["error"] == 0
        cortes = [(c["superficie"], c["brazo"]) for c in resumen["cuota_diaria"]]
        assert {s for s, _ in cortes} == {"claude/api"}
        assert len(cortes) == len(set(cortes)), (
            "cada superficie y brazo corta UNA vez: no sigue despachando "
            "trozos vacíos")
        assert resumen["cobertura"]["run_completo"] is False
        # No siguió golpeando al proveedor: cupo + lo que estaba en vuelo.
        assert gem.llamadas <= 600 + 4 * 25

    def test_al_dia_siguiente_se_completa_sin_duplicar_ni_re_pagar(
            self, monkeypatch, alpha, capsys):
        import json
        bq = _BigQueryFalso()
        dia1 = _clase("claude", cupo=600)
        _correr(monkeypatch, bq, {"claude": dia1})
        persistidas_dia1 = len(bq.rows)
        dia2 = _clase("claude")
        assert _correr(monkeypatch, bq, {"claude": dia2}) == 0
        resumen = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        ids = [r["response_id"] for r in bq.rows]
        assert len(ids) == len(set(ids)) == _esperado(alpha)
        assert dia2.llamadas == _esperado(alpha) - persistidas_dia1, (
            "el día 2 solo hace lo que faltaba")
        assert all(r["status"] == "ok" for r in bq.rows)
        assert resumen["cobertura"]["run_completo"] is True

    def test_la_cuota_en_una_etapa_se_retoma_con_la_misma_etapa(
            self, monkeypatch, alpha):
        bq = _BigQueryFalso()
        env = {"ETAPA": "prioridad", "CATEGORIAS_PRIORIDAD": "lanzamiento"}
        _correr(monkeypatch, bq, {"claude": _clase("claude", cupo=500)}, env)
        assert 0 < len(bq.rows) < 2176  # marcas de diciembre en el catálogo
        assert _correr(monkeypatch, bq, {"claude": _clase("claude")}, env) == 0
        assert len(bq.rows) == 2176
        assert [r for r in bq.rows if r["status"] == "error"] == []


class TestCoberturaDelRun:
    """El cierre por etapas: el esperado de una ejecución parcial son SUS
    tareas, y el total del run solo se exige cuando está completo."""

    def _t(self, i, platform="gemini"):
        return HarvestTask(run_id="r", method="api", platform=platform,
                           locale="none", level="category", brand_id=None,
                           category_id=f"c{i}", prompt_id="p", prompt_text="t",
                           run_index=1)

    def test_una_tarea_de_la_etapa_sin_hacer_y_sin_cuota_es_perdida(self):
        universo = [self._t(i) for i in range(4)]
        persistidas = {t.response_id for t in universo[:3]}
        with pytest.raises(cfg.AlphaCountMismatch, match="sin hacer"):
            alpha_job.cobertura_del_run(
                universo, universo, persistidas, {"gemini/api": {"total": 4}},
                set(), sobrantes=[])

    def test_la_misma_tarea_pendiente_con_cuota_en_la_superficie_se_acepta(self):
        universo = [self._t(i) for i in range(4)]
        persistidas = {t.response_id for t in universo[:3]}
        cob = alpha_job.cobertura_del_run(
            universo, universo, persistidas, {"gemini/api": {"total": 4}},
            {"gemini/api"}, sobrantes=[])
        assert cob["run_completo"] is False
        assert cob["por_superficie"]["gemini/api"]["pendientes_total"] == 1

    def test_lo_que_no_es_de_la_etapa_no_es_una_perdida(self):
        universo = [self._t(i) for i in range(4)]
        etapa = universo[:2]
        persistidas = {t.response_id for t in etapa}
        cob = alpha_job.cobertura_del_run(
            universo, etapa, persistidas, {"gemini/api": {"total": 4}},
            set(), sobrantes=[])
        e = cob["por_superficie"]["gemini/api"]
        assert (e["pendientes_en_alcance"], e["pendientes_total"]) == (0, 2)

    def test_run_completo_con_total_distinto_al_declarado_falla(self):
        universo = [self._t(i) for i in range(4)]
        persistidas = {t.response_id for t in universo}
        with pytest.raises(cfg.AlphaCountMismatch, match="declararon"):
            alpha_job.cobertura_del_run(
                universo, universo, persistidas, {"gemini/api": {"total": 5}},
                set(), sobrantes=[])

    def test_una_fila_fuera_de_lo_despachable_falla(self):
        """Rodeo del filtro de etapa: se escribió algo que no tocaba."""
        universo = [self._t(i) for i in range(4)]
        etapa = universo[:2]
        ajena = {"response_id": universo[3].response_id}
        with pytest.raises(cfg.AlphaCountMismatch, match="no pertenec"):
            alpha_job.cobertura_del_run(
                universo, etapa, set(), {"gemini/api": {"total": 4}}, set(),
                sobrantes=[ajena])
