"""Con xdist, un módulo que lanza Chrome corre entero en UN worker.

El fixture `visto` de cada módulo de navegador es `scope="module"`: corre el
arnés una vez por worker que recibe tests del módulo. Con `-n auto` y el
reparto `load`, los tests de un mismo módulo caían en los dos workers del
runner (2 núcleos) y el arnés corría dos veces a la vez: en la corrida verde de
#401, `test_ficha_pintada` mostró dos `setup` de 197 s y 189 s, y lo mismo
`test_rubros_pintados` y `test_responsivo_pintado`. Dos Chrome con WebGL por
software se quitan la CPU entre ellos y a los demás arneses, que llegaban al
tope de 240 s.

El reparto lo hace `pytest_xdist_make_scheduler` de `tests/conftest.py`.
Estas pruebas corren una suite de muestra con `-n 2` y ese hook, el real.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from tests.api.navegador import correr

RAIZ = Path(__file__).resolve().parents[2]

MODULO = '''
import os, time
import pytest
{importa}

@pytest.fixture(scope="module")
def visto():
    with open({salida!r}, "a") as f:
        f.write(os.environ.get("PYTEST_XDIST_WORKER", "-") + "\\n")
    return True

@pytest.mark.parametrize("i", range(16))
def test_mira(visto, i):
    time.sleep(0.05)
'''


def _workers_que_corrieron_el_fixture(tmp_path, importa: str) -> set[str]:
    salida = tmp_path / "workers.txt"
    (tmp_path / "test_muestra.py").write_text(MODULO.format(importa=importa, salida=str(salida)))
    # El hook real del repo, no una copia: si `tests/conftest.py` dejara de repartir así, esto lo ve.
    (tmp_path / "conftest.py").write_text("from tests.conftest import pytest_xdist_make_scheduler  # noqa: F401\n")
    r = correr(
        [sys.executable, "-m", "pytest", "-n", "2", "-p", "no:cacheprovider", "-q",
         "--rootdir", str(tmp_path), "-c", os.devnull, str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
        env={**os.environ, "PYTHONPATH": str(RAIZ)})
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return set(salida.read_text().split())


def test_un_modulo_de_navegador_corre_su_arnes_en_un_solo_worker(tmp_path):
    workers = _workers_que_corrieron_el_fixture(tmp_path, "from tests.api.navegador import chrome")
    assert len(workers) == 1, f"el fixture del módulo corrió en {sorted(workers)}"


def test_control_un_modulo_sin_navegador_se_reparte(tmp_path):
    """Control: sin importar `chrome`, los 16 tests se reparten y el fixture corre en los dos
    workers. Si esto dejara de pasar, la prueba de arriba no distinguiría nada."""
    workers = _workers_que_corrieron_el_fixture(tmp_path, "")
    assert len(workers) == 2, f"el fixture del módulo corrió en {sorted(workers)}"


def test_reconoce_el_import_de_una_linea_y_el_de_varias():
    """Los dos estilos con que los archivos reales importan `chrome`."""
    from tests.api.navegador import archivo_de_navegador

    tests = RAIZ / "tests"
    assert archivo_de_navegador(tests / "api/panel/test_tema_pintado.py")  # `import chrome as _chrome`
    assert archivo_de_navegador(tests / "api/test_navegador_se_cierra.py")  # `import (\n …, chrome, …)`
    assert not archivo_de_navegador(tests / "api/panel/test_app.py")
