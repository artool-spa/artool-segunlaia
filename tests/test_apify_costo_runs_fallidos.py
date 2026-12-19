"""Lo que Apify cobra por un run que termina FAILED, ABORTED o TIMED-OUT
cuenta en el costo de las filas, igual que el de un run exitoso.

Un run fallido cobra al menos el arranque y los ítems que el actor alcanzó a
empujar, aunque no devuelva nada útil. El provider lo anota en el `raw_item`
de las filas del lote (`_costo_apify_usd`), que es lo que leen el gasto
informado y el tope (`costo_real.py`), y lo que queda persistido en
BigQuery para cuando el job se reanuda.

Stub en el borde del cliente de Apify, con la forma del modelo Run de
apify-client 3.x (ver `tests/test_apify_copilot_reintento.py`).
"""
import json

import pytest

from segunlaia.costo_real import costo_real_de_filas
from segunlaia.models import build_row
from tests.test_apify_copilot_reintento import (
    ITEM,
    PRECIO_ARRANQUE,
    PRECIO_ITEM,
    _copilot,
    _item_ok,
    _item_unavailable,
    _run_pagado,
)
from tests.test_apify_parse import _task


def _run_fallido(run_id, usage, conteos=None, status="FAILED"):
    run = _run_pagado(run_id, usage, conteos or {})
    run.status = status
    return run


def _costo(outcome):
    return json.loads(outcome.raw_item)["_costo_apify_usd"]


def _filas(tasks, outcomes):
    return [build_row(t, o, "2026-12-14T00:00:00Z") for t, o in zip(tasks, outcomes)]


class TestRunFallidoCuenta:
    @pytest.mark.parametrize("status", ["FAILED", "ABORTED", "TIMED-OUT"])
    def test_run_no_exitoso_sin_items_deja_su_costo_en_las_filas_de_error(self, status):
        """Los tres intentos del lote fallan; cada uno cobró US$ 0,10. Las
        dos filas de error llevan, entre ambas, los US$ 0,30 pagados."""
        provider, _ = _copilot([(_run_fallido(f"r{i}", 0.10, status=status), [])
                                for i in range(3)])
        tasks = [_task("a", platform="copilot"), _task("b", platform="copilot")]
        out = provider.harvest(tasks)
        assert [o.status for o in out] == ["error", "error"]
        assert sum(_costo(o) for o in out) == pytest.approx(0.30, abs=1e-5)
        total, fuentes = costo_real_de_filas(_filas(tasks, out))
        assert total == pytest.approx(0.30, abs=1e-5)
        assert fuentes == {"apify": 2}

    def test_los_items_que_el_run_fallido_alcanzo_a_empujar_son_piso(self):
        """`usage_total_usd` leído al terminar subestima (medido): los ítems
        del dataset del run fallido se cobran igual y fijan el piso."""
        items = [_item_unavailable("a"), _item_unavailable("b")]
        provider, _ = _copilot([(_run_fallido(f"r{i}", 0.0), items) for i in range(3)])
        out = provider.harvest([_task("a", platform="copilot"), _task("b", platform="copilot")])
        por_run = 2 * PRECIO_ITEM + PRECIO_ARRANQUE
        assert sum(_costo(o) for o in out) == pytest.approx(3 * por_run, abs=1e-5)

    def test_intento_fallido_y_luego_exitoso_suma_los_dos(self):
        provider, _ = _copilot([
            (_run_fallido("r1", 0.08), []),
            (_run_pagado("r2", 0.0, {ITEM: 1}), [_item_ok("a")]),
        ])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "ok"
        assert _costo(out[0]) == pytest.approx(0.08 + PRECIO_ITEM + PRECIO_ARRANQUE, abs=1e-6)

    def test_run_inexistente_no_inventa_costo(self):
        """`call` devolvió None: no hay run del que leer un cobro. La fila
        queda en error, sin costo anotado (no se inventa un número)."""
        provider, _ = _copilot([(None, []) for _ in range(3)])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "error"
        assert out[0].raw_item is None


class TestReintentoDeVaciosFallido:
    def test_reintento_cuyo_run_falla_suma_su_costo_al_vacio(self):
        """Primer run: la pregunta vuelve `unavailable` (cobrada). El run de
        reintento termina FAILED en sus tres intentos, US$ 0,05 cada uno. La
        fila sigue `empty` y lleva los cuatro cobros."""
        provider, _ = _copilot([
            (_run_pagado("r1", 0.0, {ITEM: 1}), [_item_unavailable("a")]),
            *[(_run_fallido(f"f{i}", 0.05), []) for i in range(3)],
        ])
        out = provider.harvest([_task("a", platform="copilot")])
        assert out[0].status == "empty"
        assert _costo(out[0]) == pytest.approx(
            PRECIO_ITEM + PRECIO_ARRANQUE + 3 * 0.05, abs=1e-6)
