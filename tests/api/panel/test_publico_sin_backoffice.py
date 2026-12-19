"""Lo que se sirve al público no nombra el backoffice.

Cuenta como público todo lo que un visitante puede ver o descargar desde
`segunlaia.mi-dominio.example`, `/panel` y las demás páginas públicas:

- cada archivo de `segunlaia/api/panel/static/` y de `landing/` (texto
  visible, `<meta>`, comentarios de HTML, JS y CSS, URL y dominios);
- las páginas HTML sueltas del panel (`acceso_portada.html`, etc.);
- los literales de texto del código del panel, que son los que pueden
  terminar en una respuesta o en un mensaje de error de la API pública.
  Se excluyen las docstrings, porque no salen del servidor. Los comentarios
  de Python tampoco salen, y `ast` no los ve.

La búsqueda no distingue mayúsculas e incluye «backoffice», «back-office»,
«back office» y `backoffice.` en dominios.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PANEL = Path(__file__).resolve().parents[3] / "segunlaia" / "api" / "panel"

PROHIBIDO = re.compile(rb"back[\s_-]?office", re.IGNORECASE)


def _archivos_servidos() -> list[Path]:
    servidos = [p for carpeta in ("static", "landing")
                for p in sorted((PANEL / carpeta).rglob("*")) if p.is_file()]
    servidos += sorted(PANEL.glob("*.html"))
    return servidos


def _literales_no_docstring(fuente: str) -> list[tuple[int, str]]:
    arbol = ast.parse(fuente)
    docstrings = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            cuerpo = nodo.body
            if (cuerpo and isinstance(cuerpo[0], ast.Expr)
                    and isinstance(cuerpo[0].value, ast.Constant)
                    and isinstance(cuerpo[0].value.value, str)):
                docstrings.add(id(cuerpo[0].value))
    return [(n.lineno, n.value) for n in ast.walk(arbol)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


def test_hay_archivos_servidos_que_revisar():
    """Sin esto, una ruta mal escrita dejaría el test verde sin mirar nada."""
    nombres = {p.name for p in _archivos_servidos()}
    assert {"index.html", "app.js", "styles.css"} <= nombres


@pytest.mark.parametrize(
    "archivo", _archivos_servidos(), ids=lambda p: str(p.relative_to(PANEL)))
def test_archivo_servido_no_nombra_el_backoffice(archivo: Path):
    contenido = archivo.read_bytes()
    hallazgos = [
        (contenido.count(b"\n", 0, m.start()) + 1, m.group().decode())
        for m in PROHIBIDO.finditer(contenido)]
    assert not hallazgos, f"{archivo.name}: {hallazgos}"


@pytest.mark.parametrize(
    "modulo", sorted(PANEL.glob("*.py")), ids=lambda p: p.name)
def test_textos_de_la_api_publica_no_nombran_el_backoffice(modulo: Path):
    hallazgos = [
        (linea, texto[:80])
        for linea, texto in _literales_no_docstring(
            modulo.read_text(encoding="utf-8"))
        if PROHIBIDO.search(texto.encode())]
    assert not hallazgos, f"{modulo.name}: {hallazgos}"
