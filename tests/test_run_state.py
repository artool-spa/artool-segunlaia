"""Estado de corrida segunlaia_runs/{run_id} (contrato C7).

Rediseño por plataforma (2026-09-01, bug real en producción — ver
el docstring de segunlaia/run_state.py): el estado se lleva
POR PLATAFORMA (`platform_status`) y los agregados de nivel-corrida se
derivan de ahí, para que una ejecución PARCIAL sobre un run_id existente
(ej. recuperar solo la plataforma que se cayó) no pise el resto.
"""
import pytest

from segunlaia.run_state import (
    COLLECTION,
    build_state_doc,
    final_state,
    read_run_state,
    write_run_state,
)


def _doc(state="running", **overrides):
    kwargs = dict(
        existing=None,
        declared_platforms=["chatgpt/scraped"],
        methods=["scraped"], n_runs=3,
        started_at="2026-08-28T00:00:00+00:00",
    )
    kwargs.update(overrides)
    return build_state_doc("run-1", state, **kwargs)


def _platform_update(state="done", total_tasks=10, ok=10, empty=0, error=0,
                     started_at="2026-08-28T00:00:00+00:00",
                     finished_at="2026-08-28T00:10:00+00:00", model=None):
    return {
        "state": state, "total_tasks": total_tasks,
        "counters": {"ok": ok, "empty": empty, "error": error},
        "started_at": started_at, "finished_at": finished_at, "model": model,
    }


class TestBuildStateDoc:
    def test_documento_nuevo_sin_existing(self):
        doc = _doc()
        assert doc["run_id"] == "run-1"
        assert doc["state"] == "running"
        assert doc["platforms"] == ["chatgpt"]
        assert doc["total_tasks"] == 0  # nada completó todavía en esta llamada
        assert doc["counters"] == {"ok": 0, "empty": 0, "error": 0}
        assert doc["finished_at"] is None
        assert doc["platform_status"] == {}
        assert doc["updated_at"]

    def test_estado_invalido_rechazado(self):
        with pytest.raises(ValueError, match="state"):
            _doc(state="volando")

    def test_platform_updates_se_reflejan_en_platform_status_y_agregados(self):
        doc = _doc(
            declared_platforms=["chatgpt/api"],
            platform_updates={"chatgpt/api": _platform_update(
                state="done", total_tasks=384, ok=384, model="gpt-4o")},
        )
        assert doc["platform_status"]["chatgpt/api"]["state"] == "done"
        assert doc["platform_status"]["chatgpt/api"]["model"] == "gpt-4o"
        assert doc["total_tasks"] == 384
        assert doc["counters"] == {"ok": 384, "empty": 0, "error": 0}
        assert doc["api_models"] == {"chatgpt": "gpt-4o"}
        assert doc["platforms_down"] == []

    def test_plataforma_failed_aparece_en_platforms_down(self):
        doc = _doc(
            declared_platforms=["chatgpt/api"],
            platform_updates={"chatgpt/api": _platform_update(
                state="failed", total_tasks=384, ok=0, error=384)},
        )
        assert doc["platforms_down"] == ["chatgpt/api"]
        assert doc["platform_status"]["chatgpt/api"]["had_failure"] is True

    def test_api_web_search_y_api_models_default_none_y_vacio(self):
        """Sin overrides, 'api' no está en methods (default del fixture es
        scraped) — no aplica, no un booleano falso escondido."""
        doc = _doc()
        assert doc["api_web_search"] is None
        assert doc["api_models"] == {}

    def test_api_web_search_off_se_persiste_como_false_no_none(self):
        """False es un valor real (modo sin búsqueda), no debe colapsar al
        default None de 'no aplica' — son dos estados distintos."""
        doc = _doc(methods=["api"], api_web_search=False)
        assert doc["api_web_search"] is False

    # -- El escenario real (2026-09-01): recuperación parcial ---------------

    def test_recuperacion_parcial_no_pisa_las_plataformas_no_tocadas(self):
        """Reproduce EXACTAMENTE el bug real: corrida de 3 plataformas
        (chatgpt/gemini/claude, 384 tareas c/u = 1.152), chatgpt agota
        crédito (falla entera), gemini/claude completan 384/384 ok. Luego
        una ejecución de RECUPERACIÓN — mismo run_id, SOLO chatgpt — corrige
        su resultado. El documento final debe describir las 3 plataformas,
        1.152 tareas, y conservar el registro de que chatgpt se había
        caído."""
        # Ejecución 1: running -> final (chatgpt falla, gemini/claude ok)
        run1_declared = ["chatgpt/api", "gemini/api", "claude/api"]
        running1 = build_state_doc(
            "run-x", "running", existing=None,
            declared_platforms=run1_declared, methods=["api"], n_runs=3,
            started_at="2026-08-31T10:00:00+00:00",
            api_web_search=False,
        )
        assert running1["platforms"] == ["chatgpt", "claude", "gemini"]

        final1 = build_state_doc(
            "run-x", "done_with_errors", existing=running1,
            declared_platforms=run1_declared, methods=["api"], n_runs=3,
            started_at="2026-08-31T10:00:00+00:00",
            finished_at="2026-08-31T10:30:00+00:00",
            api_web_search=False,
            platform_updates={
                "chatgpt/api": _platform_update(
                    state="failed", total_tasks=384, ok=0, error=384,
                    started_at="2026-08-31T10:00:00+00:00",
                    finished_at="2026-08-31T10:05:00+00:00", model="gpt-4o"),
                "gemini/api": _platform_update(
                    state="done", total_tasks=384, ok=384,
                    started_at="2026-08-31T10:00:00+00:00",
                    finished_at="2026-08-31T10:20:00+00:00",
                    model="gemini-3.6-flash"),
                "claude/api": _platform_update(
                    state="done", total_tasks=384, ok=384,
                    started_at="2026-08-31T10:00:00+00:00",
                    finished_at="2026-08-31T10:30:00+00:00",
                    model="claude-sonnet-4-6"),
            },
        )
        assert final1["total_tasks"] == 1152
        assert final1["platforms_down"] == ["chatgpt/api"]
        assert final1["state"] == "done_with_errors"

        # Ejecución 2: RECUPERACIÓN — solo chatgpt, mismo run_id, el equipo cargó
        # crédito. declared_platforms de ESTA ejecución es angosto (refleja
        # el override real --update-env-vars=PLATFORMS=chatgpt), pero
        # `existing` trae la historia completa.
        recovery_declared = ["chatgpt/api"]
        running2 = build_state_doc(
            "run-x", "running", existing=final1,
            declared_platforms=recovery_declared, methods=["api"], n_runs=3,
            started_at="2026-09-01T09:00:00+00:00",
            api_web_search=False,
        )
        # Ni bien arranca la recuperación (antes de que chatgpt termine),
        # gemini/claude siguen presentes — el bug real los borraba.
        assert running2["platforms"] == ["chatgpt", "claude", "gemini"]
        assert running2["total_tasks"] == 1152
        assert running2["api_models"] == {
            "chatgpt": "gpt-4o", "gemini": "gemini-3.6-flash",
            "claude": "claude-sonnet-4-6",
        }

        final2 = build_state_doc(
            "run-x", "done", existing=running2,
            declared_platforms=recovery_declared, methods=["api"], n_runs=3,
            started_at="2026-09-01T09:00:00+00:00",
            finished_at="2026-09-01T09:10:00+00:00",
            api_web_search=False,
            platform_updates={
                "chatgpt/api": _platform_update(
                    state="done", total_tasks=384, ok=384,
                    started_at="2026-09-01T09:00:00+00:00",
                    finished_at="2026-09-01T09:10:00+00:00", model="gpt-4o"),
            },
        )

        # Las 3 plataformas, 1.152 tareas — el bug real los dejaba en
        # {'chatgpt'} y 384.
        assert final2["platforms"] == ["chatgpt", "claude", "gemini"]
        assert final2["total_tasks"] == 1152
        # counters: 1.152 ok, 0 error — chatgpt se recuperó, no se duplicó
        # (no se suman los 384 error viejos de chatgpt con sus 384 ok
        # nuevos: la actualización REEMPLAZA la contribución de chatgpt).
        assert final2["counters"] == {"ok": 1152, "empty": 0, "error": 0}
        # Ya no está caído: se recuperó.
        assert final2["platforms_down"] == []
        # Pero el registro de que SÍ se cayó se conserva — información
        # valiosa, no ruido a limpiar (instrucción explícita del operador).
        assert final2["platform_status"]["chatgpt/api"]["had_failure"] is True
        assert final2["platform_status"]["gemini/api"]["had_failure"] is False
        assert final2["platform_status"]["claude/api"]["had_failure"] is False
        # gemini/claude conservan su propio started_at/finished_at de la
        # ejecución 1 — la recuperación no los tocó.
        assert final2["platform_status"]["gemini/api"]["finished_at"] == (
            "2026-08-31T10:20:00+00:00")
        # api_models sigue completo.
        assert final2["api_models"] == {
            "chatgpt": "gpt-4o", "gemini": "gemini-3.6-flash",
            "claude": "claude-sonnet-4-6",
        }
        # started_at de nivel-corrida es el de la PRIMERA ejecución, no el
        # de la recuperación.
        assert final2["started_at"] == "2026-08-31T10:00:00+00:00"
        assert final2["state"] == "done"


class TestFinalState:
    def test_sin_errores_es_done(self):
        assert final_state({"ok": 10, "empty": 1, "error": 0}) == "done"

    def test_errores_parciales_es_done_with_errors(self):
        assert final_state({"ok": 9, "empty": 0, "error": 2}) == "done_with_errors"

    def test_todo_fallido_es_failed(self):
        assert final_state({"ok": 0, "empty": 0, "error": 11}) == "failed"


class FakeSnapshot:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return self._data


class FakeFirestore:
    def __init__(self, seed: dict | None = None):
        self.writes = []
        self._store: dict[str, dict] = dict(seed or {})

    def collection(self, name):
        self._col = name
        return self

    def document(self, doc_id):
        self._doc = doc_id
        return self

    def set(self, doc):
        self.writes.append((self._col, self._doc, doc))
        self._store[self._doc] = doc

    def get(self):
        return FakeSnapshot(self._store.get(self._doc))


class TestWriteRunState:
    def test_escribe_en_segunlaia_runs_por_run_id(self):
        client = FakeFirestore()
        doc = _doc()
        write_run_state(client, doc)
        assert client.writes == [(COLLECTION, "run-1", doc)]


class TestReadRunState:
    def test_run_id_inexistente_devuelve_none(self):
        client = FakeFirestore()
        assert read_run_state(client, "no-existe") is None

    def test_lee_el_documento_existente(self):
        client = FakeFirestore()
        doc = _doc()
        write_run_state(client, doc)
        assert read_run_state(client, "run-1") == doc
