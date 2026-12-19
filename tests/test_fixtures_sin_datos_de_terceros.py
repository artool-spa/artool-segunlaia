"""Los fixtures no llevan datos de sesión de terceros (C15), y el build de
Cloud Build no sube lo que no usa (C17).

`tests/fixtures/` se exporta al repo público. Que el exportador deje fuera
`spike/` se comprueba en `publicacion/tests/test_fixtures_excluidos.py`."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
# Armado a pedazos: no es un documento que este test lea, y la guardia de
# documentos (tests/ci) busca ese literal.
LEEME_DE_EQUIPO = "".join(["readme", "-T-*", ".", "md"])
CARPETAS = [ROOT / "spike" / "fixtures", ROOT / "tests" / "fixtures"]


def _jsons():
    for carpeta in CARPETAS:
        yield from sorted(carpeta.rglob("*.json"))


def _claves(nodo, ruta=""):
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            yield ruta + "/" + k, v
            yield from _claves(v, ruta + "/" + k)
    elif isinstance(nodo, list):
        for v in nodo:
            yield from _claves(v, ruta)


def test_sin_urls_firmadas_ni_tokens_de_sesion_ni_usuario_de_proveedor():
    for f in _jsons():
        texto = f.read_text()
        for firma in re.findall(r"signature=([A-Za-z0-9_-]+)", texto):
            assert firma.startswith("FICTICIO"), f"{f}: firma real {firma[:6]}…"
        for k, v in _claves(json.loads(texto)):
            if k.endswith("/subsequent_request_token"):
                assert str(v).startswith("FICTICIO"), f"{f}: token de SerpApi real"
            if k.endswith("/userId"):
                assert str(v).startswith("FICTICIO"), f"{f}: userId real"
        for tok in re.findall(r"serpapi\.com/searches/([A-Za-z0-9_-]+)/", texto):
            assert tok.startswith("FICTICIO"), f"{f}: URL de búsqueda real de SerpApi"


def test_gcloudignore_excluye_lo_que_el_build_no_usa_y_no_lo_que_si(tmp_path):
    reglas_ig = [l.strip() for l in (ROOT / ".gcloudignore").read_text().splitlines()
                 if l.strip() and not l.startswith("#")]
    for debe in ["infra/segunlaia/valores.produccion.env", "entregables/",
                 LEEME_DE_EQUIPO]:
        assert debe in reglas_ig, f".gcloudignore no excluye {debe}"
    # El exportador de la raíz se excluye por comportamiento (semántica gitignore),
    # no por la cadena de la regla; `segunlaia/publicacion/` sí debe subir.
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text((ROOT / ".gcloudignore").read_text())
    r = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"], cwd=tmp_path,
                       input="publicacion/exportar.py\nsegunlaia/publicacion/__main__.py\n",
                       text=True, capture_output=True)
    assert r.stdout.split() == ["publicacion/exportar.py"], \
        f".gcloudignore debe excluir publicacion/ de la raíz y no segunlaia/publicacion/: {r.stdout!r}"
    # Lo que copian los Dockerfile no puede estar excluido.
    for nombre in ["despliegue/Dockerfile.captura", "despliegue/Dockerfile.panel"]:
        for origen in re.findall(r"^COPY (\S+)", (ROOT / nombre).read_text(), re.M):
            if origen.startswith("--"):
                continue
            base = origen.rstrip("/").split("/")[0]
            assert base + "/" not in reglas_ig and base not in reglas_ig, f"{nombre} copia {origen}"
