"""El filtro de jueces de las vistas de consenso (`polaridad.lente`).

Sin regla de familia, la vista de polaridad filtra por `juez_version` de los
tres jueces de base en toda superficie: la forma de la vista publicada. Con la
regla prendida filtraría por pares `(platform, juez_version)` más la familia
explícita. Sin BigQuery: se mira el SQL que se generaría.
"""
from __future__ import annotations

import re

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B

GENERACION = "alias-v8+u-bb8ab51319ab"


def _vigente(jueces) -> str:
    return B.create_view_vigente_sql("p", "d", jueces, con_dudosa=True,
                                     matcher_version=GENERACION,
                                     decisiones_desde="2000-01-01T00:00:00+00:00")


def _pares_del_sql(sql: str) -> set[tuple[str, str]]:
    m = re.search(r"CONCAT\(platform, '\|', juez_version\) IN \(([^)]*)\)", sql)
    assert m, "sin filtro por pares"
    return {tuple(x.split("|", 1)) for x in re.findall(r"'([^']+)'", m.group(1))}


def test_sin_regla_la_vigente_cuenta_a_los_tres_en_toda_superficie():
    sql = _vigente(P.lente())
    votos = sql[sql.index("WITH votos AS ("):sql.index("conteo AS (")]
    lista = ", ".join(f"'{P.juez_version(j)}'"
                      for j in sorted(P.JUECES_PILOTO, key=P.juez_version))
    assert f"juez_version IN ({lista})" in votos
    assert "CONCAT(platform" not in sql
    assert "familia_juez !=" not in sql


def test_con_la_regla_la_vigente_filtra_por_pares_y_familia(monkeypatch):
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    sql = _vigente(P.lente())
    assert _pares_del_sql(sql) == set(P.pares_elegibles())
    fam = {P.juez_version(j): j.familia for j in P.JUECES_PILOTO}
    for sup, jv in _pares_del_sql(sql):
        assert fam[jv] != P.FAMILIA_SUPERFICIE[sup], (sup, jv)
    votos = sql[sql.index("WITH votos AS ("):sql.index("conteo AS (")]
    assert "CONCAT(platform, '|', juez_version) IN (" in votos
    assert "AND familia_juez != CASE platform" in votos


@pytest.mark.parametrize("malo", [[("chatgpt", "j'1")], [("chat|gpt", "j1")],
                                  [("chatgpt", "j1"), "j2"]])
def test_pares_invalidos_no_entran_al_sql(malo):
    with pytest.raises(ValueError):
        B.create_view_vigente_sql("p", "d", malo)


class _Tabla:
    def __init__(self, q):
        self.view_query = q


class _Cli:
    def __init__(self, q):
        self.q = q

    def get_table(self, ref):
        return _Tabla(self.q)


def test_la_lectura_de_la_vigente_viva_entiende_lista_y_pares(monkeypatch):
    """`migrar_vista_generacion` relee los jueces de la vista viva: devuelve
    la lista o los pares, sin perderlos."""
    assert B._jueces_de_la_vigente(_Cli(_vigente(P.lente())), "p", "d") == \
        P.lente()
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    assert B._jueces_de_la_vigente(_Cli(_vigente(P.lente())), "p", "d") == \
        sorted(P.pares_elegibles())


def test_sin_regla_la_vista_de_d3_cuenta_a_los_tres_en_toda_superficie():
    from segunlaia.scoring import recomendacion_bq as RB
    from segunlaia.scoring import recomendacion_juez as RJ
    sql = RB.create_view_sql("p", "d", decisiones_desde="2000-01-01T00:00:00+00:00")
    votos = sql[sql.index("WITH votos AS ("):sql.index("conteo AS (")]
    lista = ", ".join(f"'{v}'" for v in sorted(
        RJ.juez_version(j) for j in P.JUECES_PILOTO))
    assert f"WHERE juez_version IN ({lista})" in votos
    assert "CONCAT(platform" not in sql and "CASE modelo" not in sql


def test_con_la_regla_la_vista_de_d3_filtra_por_pares(monkeypatch):
    from segunlaia.scoring import recomendacion_bq as RB
    from segunlaia.scoring import recomendacion_juez as RJ
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    sql = RB.create_view_sql("p", "d", decisiones_desde="2000-01-01T00:00:00+00:00")
    assert _pares_del_sql(sql) == set(RJ.pares_elegibles())
    assert "CASE modelo" in sql
