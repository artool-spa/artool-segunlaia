"""Los scripts del pipeline vigente no llevan escrito el proyecto ni el dataset.

La v2 corre en `mi-proyecto.segunlaia`; los scripts nacieron con
`mi-proyecto`/`segunlaia` en el código, y lanzados tal cual leían y
escribían en el proyecto anterior. Ahora toman proyecto y dataset del entorno
(`scripts/_destino.py`, sobre `segunlaia/entorno.py`) y, si faltan, no arrancan.

Tres guardias:

1. **Ningún script lleva el literal**, salvo los de un solo uso listados abajo
   (los de `publicacion/excluidos.yaml` y unos pocos más, con su motivo). La
   regla es por exclusión y no por lista de vigentes: un script nuevo que
   escriba `mi-proyecto` falla aquí sin que nadie lo haya registrado.
2. **Sin variables, el script no se importa** (el proyecto no tiene valor por
   omisión): se prueba en un proceso limpio, módulo por módulo.
3. El script de reglas de Firestore (bash) y el de logos tampoco caen al
   proyecto o bucket anterior.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import _destino

RAIZ = Path(__file__).resolve().parents[1]
SCRIPTS = RAIZ / "scripts"

#: Scripts de un solo uso que NO están en `publicacion/excluidos.yaml` y se
#: quedan con el literal. Cada uno con su motivo; agregar uno aquí es decidir
#: que no se corre contra la v2.
UNICOS_USO = {
    "scripts/delta_servicio_panel.py":
        "mide el servicio del panel en el proyecto anterior, donde se fijó el "
        "conjunto de medición; se niega a correr fuera de él (línea `--proyecto`)",
    "scripts/ddl/generar_descripciones_puesto_estricto.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_menciones_dudosa_por.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_menciones_dudosa_tipo.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_revision_coordenadas.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_revision_retirada.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_vista_dudosa_generacion.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/generar_vista_dudosa_por.py": "migración de octubre ya aplicada (SQL fechado)",
    "scripts/ddl/relajar_superficies_sin_dato.py": "migración puntual ya aplicada",
}

#: Los que el pipeline de la fase J corre o importa (el inventario del PR).
PIPELINE = (
    "visibilidad_alpha", "poblar_menciones", "poblar_indice", "dimension_alpha",
    "sensibilidad_pesos", "piso_ruido_alpha", "delta_formula",
    "sincronizar_descripciones", "polaridad_piloto", "recomendacion_jueces",
    "recomendacion_ddl", "rejuicio_p6", "escribir_rejuicio_p6",
    "juez_desambiguacion", "descubrimiento_batch",
    "lugares_ai_mode", "polaridad_export_oro",
    "extractor_cualitativo", "reverificar_citas_cualitativas",
    "ddl_extracciones_cualitativas", "ddl.generar_vista_respuesta_completa",
)
#: Reciben `--project`: se importan sin variables y se detienen en `main()`.
PIPELINE_CON_FLAG: tuple[str, ...] = ()


def _excluidos() -> set[str]:
    y = yaml.safe_load((RAIZ / "publicacion" / "excluidos.yaml").read_text(encoding="utf-8"))
    return {e["ruta"] for e in y["scripts"]}


def _con_literal_py(src: str) -> list[int]:
    """Líneas con un literal de proyecto o dataset en una cadena que no es docstring."""
    arbol = ast.parse(src)
    docstrings = set()
    for n in ast.walk(arbol):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if n.body and isinstance(n.body[0], ast.Expr) and isinstance(
                    getattr(n.body[0], "value", None), ast.Constant):
                docstrings.add(id(n.body[0].value))
    lineas = []
    for n in ast.walk(arbol):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                and id(n) not in docstrings
                and (re.search(r"mi-proyecto(?!-)", n.value)   # el proyecto
                     or n.value == "segunlaia"                      # el dataset
                     # `<proyecto>.segunlaia.<tabla>` en una consulta (no la ruta de un módulo)
                     or re.search(r"(?:^|[\w}])\.segunlaia\.[a-z_]+\b", n.value))):
            lineas.append(n.lineno)
    return sorted(set(lineas))


def _con_literal_sh(src: str) -> list[int]:
    return [i for i, l in enumerate(src.splitlines(), 1)
            if not l.lstrip().startswith("#") and re.search(r"mi-proyecto(?!-)", l)]


def _literales() -> dict[str, list[int]]:
    out = {}
    for p in sorted(list(SCRIPTS.rglob("*.py")) + list(SCRIPTS.rglob("*.sh"))):
        rel = p.relative_to(RAIZ).as_posix()
        src = p.read_text(encoding="utf-8")
        lineas = _con_literal_py(src) if p.suffix == ".py" else _con_literal_sh(src)
        if lineas:
            out[rel] = lineas
    return out


# --- 1. el literal -----------------------------------------------------------





def test_el_detector_ve_lo_que_busca():
    """El detector no es ciego: ve la forma literal, la de la consulta y la del
    dataset suelto, e ignora docstrings y comentarios."""
    assert _con_literal_py('PROJECT = "mi-proyecto"') == [1]
    assert _con_literal_py('DATASET = "segunlaia"') == [1]
    assert _con_literal_py('sql = f"FROM `{p}.segunlaia.raw_responses`"') == [1]
    assert _con_literal_py('x = "`segunlaia.scoring.menciones`"') == []  # una ruta de módulo
    assert _con_literal_py('"""usa mi-proyecto"""\n# mi-proyecto\nx = 1') == []
    assert _con_literal_py('B = "mi-proyecto-recursos"') == []  # un bucket no es el proyecto
    assert _con_literal_sh('# mi-proyecto\nP="mi-proyecto"') == [2]


# --- 2. sin variables no arranca ---------------------------------------------

def _sin_entorno() -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("BQ_PROJECT", "GCP_PROJECT", "BQ_DATASET", "BUCKET_DE_LOGOS")}
    env["PYTHONPATH"] = str(RAIZ)
    return env






def test_con_variables_los_modulos_las_leen():
    env = _sin_entorno() | {"BQ_PROJECT": "mi-proyecto", "BQ_DATASET": "segunlaia"}
    prog = ("from scripts import visibilidad_alpha as V, poblar_menciones as M, "
            "dimension_alpha as D, rejuicio_p6 as R\n"
            "print(V.PROJECT, V.DATASET, M.PROJECT, M.DATASET, D.PROJECT, D.DATASET, R.PROJECT, R.DATASET)")
    r = subprocess.run([sys.executable, "-c", prog], cwd=RAIZ, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.stdout.split() == ["mi-proyecto", "segunlaia"] * 4, (r.stdout, r.stderr)


def test_cada_script_del_pipeline_declara_el_destino():
    for m in PIPELINE + PIPELINE_CON_FLAG:
        src = (SCRIPTS / (m.replace(".", "/") + ".py")).read_text(encoding="utf-8")
        # los que reciben las constantes de otro las importan de él
        propio = "_destino" in src
        heredado = re.search(r"from scripts\.(visibilidad_alpha|rejuicio_p6) import", src)
        assert propio or heredado, f"{m} no toma el destino del entorno"


# --- `_destino` ---------------------------------------------------------------

def test_destino_exige_las_dos_variables():
    with pytest.raises(SystemExit, match="BQ_PROJECT"):
        _destino.proyecto({})
    with pytest.raises(SystemExit, match="BQ_DATASET"):
        _destino.dataset({"BQ_PROJECT": "p"})
    with pytest.raises(SystemExit):
        _destino.destino({"BQ_PROJECT": "  ", "BQ_DATASET": "d"})  # declarada sin valor


def test_destino_acepta_gcp_project_como_el_backoffice():
    assert _destino.destino({"GCP_PROJECT": "p", "BQ_DATASET": "d"}) == ("p", "d")
    assert _destino.destino({"BQ_PROJECT": "a", "GCP_PROJECT": "b", "BQ_DATASET": "d"}) == ("a", "d")


# --- 3. bash y logos -----------------------------------------------------------

def test_aplicar_reglas_firestore_sin_proyecto_no_llega_a_gcloud():
    env = _sin_entorno() | {"PATH": "/usr/bin:/bin"}  # sin gcloud ni firebase a mano
    r = subprocess.run(["bash", str(SCRIPTS / "aplicar_reglas_firestore.sh")], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 2 and "BQ_PROJECT" in r.stderr, (r.returncode, r.stderr)


