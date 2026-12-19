"""El atajo de documentación del CI: clasificador, lista de tests y guardia.

Un cambio que es solo documentación no corre la suite pesada en Actions ni
construye imágenes en Cloud Build. Lo que sostiene eso:

- `ci/patrones-documentacion.txt`: qué es documentación (lo lee
  `scripts/clasificar_cambios.py`).
- `ci/tests-de-documentos.txt`: los tests que sí leen documentos y por eso
  corren igual. La guardia de abajo exige que esté completa.
- `ci/trigger-main-construir-imagenes.yaml`: `ignoredFiles` del trigger de
  Cloud Build, idéntico a los patrones.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path

import pytest

from scripts import clasificar_cambios as cc

RAIZ = Path(__file__).resolve().parents[2]
TESTS = RAIZ / "tests"
LISTA = RAIZ / "ci" / "tests-de-documentos.txt"
TRIGGER = RAIZ / "ci" / "trigger-main-construir-imagenes.yaml"
WORKFLOW = RAIZ / ".github" / "workflows" / "ci.yml"
PATRONES = cc.leer_patrones()


def _lista_de_tests() -> list[str]:
    return [ln.split("#")[0].strip()
            for ln in LISTA.read_text(encoding="utf-8").splitlines()
            if ln.split("#")[0].strip()]


# --- el clasificador ---------------------------------------------------------

@pytest.mark.parametrize("ruta", [
    "STATUS.md", "README.md", "readme-T-ci.md", "contracts.md",
    "docs/CI-VISTA-PREVIA.md",
])
def test_es_documentacion(ruta):
    assert cc.es_documentacion(ruta, PATRONES)


@pytest.mark.parametrize("ruta", [
    "segunlaia/api/app.py", "tests/test_x.py", "pyproject.toml",
    ".github/workflows/ci.yml", "ci/patrones-documentacion.txt",
    "ci/tests-de-documentos.txt", "scripts/clasificar_cambios.py",
    "cloudbuild.main.yaml", "despliegue/Dockerfile.panel", "data/x.csv",
    "contracts/c5/brands.v1.schema.json",
    "segunlaia/api/README.md", "scripts/logos/README.md", ".t2/HEARTBEAT.md",
    "x.md.py", "docs/sub/otro.md", "contracts/c5/nota.md", "segunlaia/a.mdx",
])
def test_no_es_documentacion(ruta):
    assert not cc.es_documentacion(ruta, PATRONES)


def test_el_cambio_es_documentacion_solo_si_todo_lo_es():
    assert cc.solo_documentacion(["STATUS.md", "docs/ARQUITECTURA.md"], PATRONES)
    assert not cc.solo_documentacion(["STATUS.md", "segunlaia/a.py"], PATRONES)
    assert not cc.solo_documentacion(["segunlaia/a.py", "STATUS.md"], PATRONES)


def test_sin_archivos_no_es_documentacion():
    assert not cc.solo_documentacion([], PATRONES)
    assert not cc.solo_documentacion([""], PATRONES)


def test_la_estrella_no_cruza_carpetas_y_la_doble_si():
    assert cc.es_documentacion("a/b/c.md", ["**/*.md"])
    assert not cc.es_documentacion("a/b/c.md", ["*.md"])
    assert not cc.es_documentacion("a/b/c.md", ["a/*.md"])
    assert cc.es_documentacion("a/b.md", ["a/*.md"])


def test_tocar_la_maquinaria_del_ci_nunca_es_documentacion():
    for ruta in (".github/workflows/ci.yml", "ci/patrones-documentacion.txt",
                 "ci/tests-de-documentos.txt", "scripts/clasificar_cambios.py",
                 "ci/trigger-main-construir-imagenes.yaml"):
        assert not cc.es_documentacion(ruta, PATRONES), ruta


def test_los_patrones_no_alcanzan_lo_que_entra_a_las_imagenes():
    # Las imágenes copian segunlaia/, data/, assets/ y pyproject.toml. Si un
    # `.md` viviera ahí, saltarse el build dejaría la imagen atrás del código.
    for carpeta in ("segunlaia", "data", "assets"):
        for p in (RAIZ / carpeta).rglob("*.md"):
            ruta = p.relative_to(RAIZ).as_posix()
            assert not cc.es_documentacion(ruta, PATRONES), ruta
    for p in PATRONES:
        assert p.split("/")[0] in {"*.md", "docs"}, p


# --- el CLI, contra un repo de verdad ----------------------------------------

def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def _clasificar(repo, base, head="HEAD", monkeypatch=None):
    monkeypatch.setattr(cc, "RAIZ", repo)
    salida = repo / "salida"
    salida.unlink(missing_ok=True)
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    assert cc.main(["--base", base, "--head", head]) == 0
    return salida.read_text().strip()


def test_el_cli_clasifica_commits_reales(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "STATUS.md").write_text("uno\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")

    (tmp_path / "STATUS.md").write_text("dos\n")
    (tmp_path / "docs" / "N.md").write_text("n\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "solo docs")
    assert _clasificar(tmp_path, "HEAD~1", monkeypatch=monkeypatch) == "solo_documentacion=true"

    (tmp_path / "STATUS.md").write_text("tres\n")
    (tmp_path / "a.py").write_text("x = 2\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "docs y codigo")
    assert _clasificar(tmp_path, "HEAD~1", monkeypatch=monkeypatch) == "solo_documentacion=false"

    # Renombrar un .py a .md: el nombre viejo es código, no se cuela.
    _git(tmp_path, "mv", "a.py", "a.md")
    _git(tmp_path, "commit", "-qm", "renombre")
    assert _clasificar(tmp_path, "HEAD~1", monkeypatch=monkeypatch) == "solo_documentacion=false"


def test_si_git_falla_se_corre_todo(tmp_path, monkeypatch):
    monkeypatch.setattr(cc, "RAIZ", tmp_path)  # sin repo
    salida = tmp_path / "salida"
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    assert cc.main(["--base", "nada", "--head", "HEAD"]) == 0
    assert salida.read_text().strip() == "solo_documentacion=false"


# --- la guardia: todo test que lee documentos está en la lista ---------------

#: Marcas (en literales de texto, no en docstrings) de un test que nombra un
#: documento. Es una guardia por literales: una ruta armada a pedazos en tiempo
#: de ejecución no se ve; ahí vale la revisión humana.
_MARCA = re.compile(r"\.md\b|readme-T|(^|/)contracts($|[/.])|(^|/)docs($|/)|STATUS")

#: Archivos que nombran algo que parece documento y NO lo es, o no es uno de
#: los que cubren los patrones. Cada uno con su razón.
NO_LEEN_DOCUMENTACION = {
    "tests/paquete_de_datos/test_paquete_textos.py":
        "`LEAME.md` y `LICENCIA.md` son archivos del paquete de datos, no del repositorio",
}


def _archivos_que_nombran_documentos() -> set[str]:
    hallados = set()
    for p in TESTS.rglob("*.py"):
        arbol = ast.parse(p.read_text(encoding="utf-8"))
        docstrings = {id(n.value) for n in ast.walk(arbol)
                      if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                      and isinstance(n.value.value, str)}
        for n in ast.walk(arbol):
            if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and id(n) not in docstrings and len(n.value) < 200
                    and _MARCA.search(n.value)):
                hallados.add(p.relative_to(RAIZ).as_posix())
                break
    return hallados


def test_la_guardia_ve_a_los_lectores_conocidos():
    # Control positivo: si el rastreo dejara de ver estos, el test de abajo
    # pasaría vacío.
    vistos = _archivos_que_nombran_documentos()
    assert {"tests/test_arquitectura_universo.py"} <= vistos


def test_todo_test_que_lee_documentos_esta_en_la_lista():
    en_lista = set(_lista_de_tests())
    sueltos = sorted(_archivos_que_nombran_documentos() - en_lista
                     - set(NO_LEEN_DOCUMENTACION))
    assert not sueltos, (
        f"estos tests nombran documentos y no están en `ci/tests-de-documentos.txt`: "
        f"{sueltos}. Si leen un `.md` de los que cubren los patrones, agréguelos a la "
        f"lista; si no, a `NO_LEEN_DOCUMENTACION` con la razón.")


def test_la_lista_de_exentos_no_guarda_archivos_que_ya_no_nombran_documentos():
    vistos = _archivos_que_nombran_documentos()
    for ruta in NO_LEEN_DOCUMENTACION:
        assert ruta in vistos, f"{ruta} ya no nombra documentos: se quita de los exentos"
        assert ruta not in _lista_de_tests(), f"{ruta} está en la lista y en los exentos"


def test_la_lista_de_tests_existe_sin_repetidos():
    lista = _lista_de_tests()
    assert lista and len(lista) == len(set(lista))
    for ruta in lista:
        assert (RAIZ / ruta).is_file(), ruta
        assert ruta.startswith("tests/") and ruta.endswith(".py"), ruta
    assert "tests/ci/test_atajo_documentacion.py" in lista


# --- el trigger de Cloud Build y el workflow ---------------------------------



def test_el_workflow_no_usa_paths_y_conserva_el_check_suite():
    texto = WORKFLOW.read_text(encoding="utf-8")
    assert not re.search(r"^\s*paths(-ignore)?\s*:", texto, re.M)
    assert re.search(r"^  suite:$", texto, re.M)
    assert re.search(r"^    name: suite$", texto, re.M)
    assert "needs: [clasificar, tramo, documentos]" in texto
    assert "    if: always()" in texto


def test_el_workflow_cablea_clasificador_tramos_y_lista():
    texto = WORKFLOW.read_text(encoding="utf-8")
    assert "scripts/clasificar_cambios.py" in texto
    assert texto.count("needs.clasificar.outputs.solo_documentacion != 'true'") == 1
    assert texto.count("needs.clasificar.outputs.solo_documentacion == 'true'") == 1
    assert "ci/tests-de-documentos.txt" in texto
    # `suite` exige lo que le tocaba correr y que lo otro se haya saltado.
    assert 'test "$TRAMO" = "skipped"' in texto and 'test "$DOCUMENTOS" = "skipped"' in texto
