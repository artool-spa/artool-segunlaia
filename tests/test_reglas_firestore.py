"""Vigila la decisión «todo pasa por el servidor» sobre Firestore.

Las reglas niegan todo acceso de cliente (despliegue/firestore.rules). Eso solo es
correcto mientras ningún navegador use el SDK cliente de Firestore. Si uno
lo hace, este test falla y obliga a abrir las reglas de forma deliberada.
"""
import json
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ESTATICOS = [RAIZ / "segunlaia/api/panel/static"]
EXTENSIONES = {".js", ".mjs", ".html", ".htm", ".ts"}
# Cualquier forma de traer o usar Firestore desde el navegador.
PATRON = re.compile(
    r"firebase-firestore|firestore-compat|firebase/firestore|getFirestore|"
    r"initializeFirestore|firebase\.firestore\s*\(|firestore\.googleapis\.com|"
    r"\.collection\s*\(\s*['\"]segunlaia_",
    re.IGNORECASE,
)


def _archivos():
    for base in ESTATICOS:
        assert base.is_dir(), f"falta {base}"
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in EXTENSIONES:
                yield p


def test_hay_estaticos_que_vigilar():
    # Sin esto el test pasaría vacío si los estáticos se movieran.
    assert sum(1 for _ in _archivos()) >= 4


def test_ningun_estatico_usa_firestore_de_cliente():
    hallazgos = [
        f"{p.relative_to(RAIZ)}:{n}: {linea.strip()[:100]}"
        for p in _archivos()
        for n, linea in enumerate(p.read_text(errors="replace").splitlines(), 1)
        if PATRON.search(linea)
    ]
    assert not hallazgos, "código de cliente de Firestore en los estáticos:\n" + "\n".join(hallazgos)


def test_el_patron_detecta_lo_que_nombra():
    for muestra in [
        '<script src="https://www.gstatic.com/firebasejs/12/firebase-firestore-compat.js">',
        "import { getFirestore } from 'firebase/firestore'",
        "firebase.firestore().collection('x')",
        "db.collection('segunlaia_roles')",
    ]:
        assert PATRON.search(muestra), muestra


def test_reglas_niegan_todo_y_firebase_json_las_apunta():
    reglas = (RAIZ / "despliegue/firestore.rules").read_text()
    sin_comentarios = re.sub(r"//[^\n]*", "", reglas)
    permisos = re.findall(r"allow\s+[^;]*;", sin_comentarios)
    assert permisos == ["allow read, write: if false;"]
    assert re.search(r"match\s*/\{document=\*\*\}", sin_comentarios)
    cfg = json.loads((RAIZ / "despliegue/firebase.json").read_text())
    assert cfg["firestore"]["rules"] == "firestore.rules"
