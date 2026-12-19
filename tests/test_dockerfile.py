"""Correspondencia Dockerfile ↔ pyproject (gotcha del stack: un extra que el
Dockerfile no instala degrada en silencio con import guards)."""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent






def test_sin_extras_de_runtime_fuera_del_dockerfile():
    """Si alguien agrega un extra distinto de 'dev' a pyproject, este test lo
    delata: el Dockerfile instala solo las deps base y un extra de runtime no
    instalado arrancaría el sistema degradado."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    extras = set(pyproject["project"].get("optional-dependencies", {}))
    assert extras <= {"dev"}, f"extras nuevos sin cablear al Dockerfile: {extras - {'dev'}}"


def test_imagen_de_captura_arranca_la_bateria_alpha():
    """La captura vigente es `segunlaia.alpha_job` y tiene su propia imagen."""
    dockerfile = (ROOT / "despliegue/Dockerfile.captura").read_text()
    assert "FROM python:3.12-slim" in dockerfile
    assert re.search(r"pip install [^\n]*\.", dockerfile)
    assert 'ENTRYPOINT ["python", "-m", "segunlaia.alpha_job"]' in dockerfile


def test_cloudbuild_de_captura_construye_esa_imagen_con_el_sha():
    config = (ROOT / "despliegue/cloudbuild.captura.yaml").read_text()
    assert "--file=despliegue/Dockerfile.captura" in config
    assert "/captura:${_SHA}" in config
    assert 'test -n "${_SHA}"' in config
