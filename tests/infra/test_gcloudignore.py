"""`.gcloudignore` no debe dejar fuera nada que un Dockerfile copia (sin red).

Una regla sin `/` inicial (p. ej. `publicacion/`) coincide con una carpeta de
ese nombre a cualquier profundidad y excluyó `segunlaia/publicacion/`: el build
del promotor falló con `No module named 'segunlaia.publicacion'`. Se aplica la
semántica de gitignore con `git check-ignore --no-index` sobre un repo temporal.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
COPIADOS = ("segunlaia", "scripts", "data", "assets")


def _git(*args, cwd, entrada=None):
    return subprocess.run(["git", *args], cwd=cwd, input=entrada, text=True,
                          capture_output=True, check=False)


def _excluidos(rutas, tmp_path):
    _git("init", "-q", cwd=tmp_path)
    (tmp_path / ".gitignore").write_text((RAIZ / ".gcloudignore").read_text())
    r = _git("check-ignore", "--no-index", "--stdin", cwd=tmp_path,
             entrada="\n".join(rutas) + "\n")
    assert r.returncode in (0, 1), r.stderr
    return set(r.stdout.split())


def _rastreados():
    r = _git("ls-files", "--", *COPIADOS, cwd=RAIZ)
    assert r.returncode == 0, r.stderr
    return [x for x in r.stdout.splitlines() if x]


def test_regla_conocida_publicacion_del_paquete_no_se_excluye(tmp_path):
    assert _excluidos(["segunlaia/publicacion/__main__.py"], tmp_path) == set()


def test_regla_de_la_raiz_si_excluye_el_exportador(tmp_path):
    assert _excluidos(["publicacion/exportar.py"], tmp_path) == {"publicacion/exportar.py"}


def test_ningun_archivo_copiado_por_los_dockerfile_queda_excluido(tmp_path):
    rutas = _rastreados()
    assert "segunlaia/__init__.py" in rutas
    assert sorted(_excluidos(rutas, tmp_path)) == []
