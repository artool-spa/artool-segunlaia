"""`poblar_indice` se niega si el YAML no es el universo del rótulo pedido.

El MERGE de `dimension_marca` actualiza en su lugar las filas de un
`dimension_id`, y ese id lleva `matcher_version`. Con otro inventario de alias
bajo el mismo rótulo se reescribirían filas publicadas y quedarían vivas las
de marcas quitadas. La guardia corre también en seco y antes de BigQuery.
"""
from __future__ import annotations

import pytest

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.universo_version import (
    UniversoNoCalza, exigir_universo_del_rotulo, huella_universo)
from scripts import poblar_indice as PI

ARGS = ["--dimension", "visibilidad", "--confianza", "sin_margen"]


@pytest.fixture(scope="module")
def marcas():
    return CAT.cargar_universo(DATA_DIR)[0]


@pytest.fixture
def sin_bq(monkeypatch):
    """Si la guardia no corta antes, crear el cliente es la señal."""
    from google.cloud import bigquery
    llamadas = []

    def cliente(*a, **k):
        llamadas.append(1)
        raise AssertionError("tocó BigQuery antes de la guardia")
    monkeypatch.setattr(bigquery, "Client", cliente)
    return llamadas


def test_la_huella_del_yaml_calza(marcas):
    h = huella_universo(marcas)
    assert exigir_universo_del_rotulo(f"alias-v8+{h}", marcas) == h


def test_huella_distinta_se_niega_y_dice_cual_es_cual(marcas):
    h = huella_universo(marcas)
    with pytest.raises(UniversoNoCalza) as e:
        exigir_universo_del_rotulo("alias-v8+u-000000000000", marcas)
    assert "u-000000000000" in str(e.value) and h in str(e.value)


def test_rotulo_sin_huella_se_niega(marcas):
    with pytest.raises(UniversoNoCalza, match="no trae la huella"):
        exigir_universo_del_rotulo("alias-v8", marcas)


@pytest.mark.parametrize("extra", [[], ["--dry-run"],
                                   ["--escribir-autorizado-por-t0"]])
def test_poblar_indice_se_niega_con_huella_ajena(sin_bq, capsys, extra):
    with pytest.raises(SystemExit) as e:
        PI.main(["--matcher-version", "alias-v8+u-000000000000", *ARGS, *extra])
    assert "NO SE ESCRIBE" in str(e.value) and "u-000000000000" in str(e.value)
    assert not sin_bq


def test_poblar_indice_se_niega_sin_huella(sin_bq):
    with pytest.raises(SystemExit):
        PI.main(["--matcher-version", "alias-v8", *ARGS])
    assert not sin_bq


def test_poblar_indice_con_la_huella_correcta_llega_a_bigquery(
        marcas, sin_bq):
    with pytest.raises(AssertionError, match="tocó BigQuery"):
        PI.main(["--matcher-version", f"alias-v8+{huella_universo(marcas)}",
                 *ARGS])


class _Alto(Exception):
    pass


@pytest.mark.parametrize("extra, trabada", [
    ([], True),
    (["--escribir-autorizado-por-t0"], False),
    (["--escribir"], False),
    (["--escribir", "--dry-run"], True),
])
def test_escribir_es_un_alias_de_la_traba(marcas, monkeypatch, capsys,
                                          extra, trabada):
    """`--escribir` saca la misma traba que el nombre largo; `--dry-run`
    sigue mandando."""
    from google.cloud import bigquery

    class _Cliente:
        def __getattr__(self, nombre):
            raise _Alto(nombre)
    monkeypatch.setattr(bigquery, "Client", lambda *a, **k: _Cliente())
    with pytest.raises(_Alto):
        PI.main(["--matcher-version", f"alias-v8+{huella_universo(marcas)}",
                 *ARGS, *extra])
    assert ("TRABADA" in capsys.readouterr().out) is trabada
