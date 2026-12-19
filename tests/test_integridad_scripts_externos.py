"""Todo <script src="https://..."> de las páginas del panel y del back-office
lleva `integrity` (SHA-384) y `crossorigin="anonymous"`, y la URL fija versión
exacta (C13)."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
PAGINAS = [
    "segunlaia/api/panel/static/index.html",
]


def _scripts_externos(ruta):
    html = (ROOT / ruta).read_text()
    return re.findall(r'<script\b[^>]*\bsrc="https?://[^"]+"[^>]*>', html)


def test_scripts_externos_con_integridad_y_version_exacta():
    total = 0
    for ruta in PAGINAS:
        for tag in _scripts_externos(ruta):
            total += 1
            assert re.search(r'integrity="sha384-[A-Za-z0-9+/]{64}"', tag), f"{ruta}: {tag}"
            assert 'crossorigin="anonymous"' in tag, f"{ruta}: {tag}"
            assert re.search(r"/\d+\.\d+\.\d+/", tag), f"{ruta}: sin versión exacta: {tag}"
    assert total == 2
