"""`scripts/crear_vistas_iniciales.py`: las vistas que lee el panel, creadas
desde el código en un dataset que todavía no las tiene.

Los scripts que las mantienen (`aplicar_vista_fuentes`,
`ddl/generar_vista_respuesta_completa`) leen primero la vista desplegada, así
que en un proyecto nuevo fallan con `NotFound`. Este crea solo las que faltan
y nunca reemplaza una existente.
"""
from __future__ import annotations

import pytest
from google.api_core.exceptions import NotFound

from scripts import crear_vistas_iniciales as C
from scripts.ddl.generar_vista_respuesta_completa import sentencias
from segunlaia import vista_fuentes as V
from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.universo_version import huella_universo

CORTE = "1970-01-01T00:00:00+00:00"


@pytest.fixture(scope="module")
def matcher_version():
    from segunlaia.scoring.menciones import MATCHER_VERSION
    brands, _ = CAT.cargar_universo(DATA_DIR)
    return f"{MATCHER_VERSION}+{huella_universo(brands)}"


class _Cliente:
    def __init__(self, existentes=()):
        self.existentes = set(existentes)
        self.sql: list[str] = []

    def get_table(self, ref):
        if ref.rsplit(".", 1)[1] not in self.existentes:
            raise NotFound(ref)
        return object()

    def query(self, sql, job_config=None):
        self.sql.append(sql)

        class _J:
            def result(self_inner):
                return []
        return _J()


def test_en_seco_no_crea_nada(matcher_version, capsys):
    cli = _Cliente()
    faltan = C.correr(cli, "p", "d", matcher_version, CORTE, ejecutar=False)
    assert sorted(faltan) == sorted(C.VISTAS)
    assert cli.sql == []
    assert "SECO" in capsys.readouterr().out


def test_crea_las_cuatro_desde_el_codigo(matcher_version):
    cli = _Cliente()
    C.correr(cli, "p", "d", matcher_version, CORTE, ejecutar=True)
    vista_desplegada = (f"AND matcher_version = '{matcher_version}' "
                        "ancla_hermana_id")
    p6 = sentencias(vista_desplegada, CORTE, "p", "d", jueces="p6")
    esperadas = {V.ddl("p", "d").strip(), *(s.strip() for s in p6),
                 IBQ.ddl_vista_publica("p", "d").strip()}
    assert {s.strip() for s in cli.sql} == esperadas
    assert len(cli.sql) == 4


def test_una_vista_que_ya_existe_no_se_toca(matcher_version):
    cli = _Cliente(existentes={"fuentes", "dimension_marca_publica"})
    faltan = C.correr(cli, "p", "d", matcher_version, CORTE, ejecutar=True)
    assert sorted(faltan) == ["polaridad_consenso_p6", "recomendacion_consenso_p6"]
    assert len(cli.sql) == 2 and not any("`p.d.fuentes`" in s for s in cli.sql)


def test_un_rotulo_de_otro_universo_se_rechaza_antes_de_consultar():
    cli = _Cliente()
    with pytest.raises(SystemExit, match="universo"):
        C.correr(cli, "p", "d", "alias-v10+u-000000000000", CORTE, ejecutar=True)
    assert cli.sql == []
