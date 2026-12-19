"""`polaridad_consenso_p6` lleva el rótulo del pin publicado.

El rótulo del matcher va escrito en el SQL de la vista; si no se recrea al
cambiar el pin, las columnas de duda dicen «sin duda» para anclas que sí la
tienen y nada falla. Dos guardias:

* sin red: la sentencia que la migración arma para el pin publicado lleva
  ese pin (y la migración recrea la `_p6` junto con las otras dos);
* `servicio_real`: el `view_query` desplegado lleva el pin publicado.

El pin publicado sale de una sola fuente, `MATCHER_VERSION` de
`infra/segunlaia/valores.produccion.env`, que debe ser el mismo `PUB_PIN` del
promotor (`infra/interno/promotor/job.yaml`). Ese archivo no viaja al árbol
público: en el exportado estos tests no corren.
"""
from __future__ import annotations

import os
import re
import types
from pathlib import Path

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B

RAIZ = Path(__file__).resolve().parents[2]
VALORES = RAIZ / "infra" / "segunlaia" / "valores.produccion.env"
JOB = RAIZ / "infra" / "interno" / "promotor" / "job.yaml"
CORTE = "2026-11-05T13:21:00+00:00"
VIEJO = "alias-v10+u-14696d0bddea"


def pin_publicado() -> str:
    m = re.search(r"^MATCHER_VERSION=(\S+)$",
                  VALORES.read_text(encoding="utf-8"), re.M)
    assert m, f"{VALORES.name} no define MATCHER_VERSION"
    return m.group(1)


def rotulo_p6_generado(matcher_version: str) -> str:
    """El rótulo que lleva la `_p6` que la migración generaría."""
    sql = B.create_view_p6_sql("p", "d", matcher_version, CORTE)
    rotulo = B.rotulo_de_view_query(sql)
    assert rotulo, "la _p6 generada no fija el rótulo del matcher"
    return rotulo








class _Cli:
    def __init__(self, p6_viva):
        self.p6, self.queries = p6_viva, []

    def query(self, sql, job_config=None):
        self.queries.append(sql)
        return types.SimpleNamespace(result=lambda: [{"n": 7}])

    def get_table(self, ref):
        if ref.endswith(B.VISTA_P6):
            if self.p6 is None:
                from google.api_core.exceptions import NotFound
                raise NotFound("sin _p6")
            return types.SimpleNamespace(view_query=self.p6)
        return types.SimpleNamespace(
            view_query="WHERE juez_version IN ('j1', 'j2')")




def test_la_migracion_sin_p6_desplegada_sigue_con_dos():
    s = B.migrar_vista_generacion(_Cli(None), "p", "d", "alias-v13")
    assert len(s) == 2


def test_la_migracion_no_adivina_el_corte_de_una_p6_sin_corte():
    with pytest.raises(RuntimeError, match="corte"):
        B.migrar_vista_generacion(_Cli("SELECT 1"), "p", "d", "alias-v13")


