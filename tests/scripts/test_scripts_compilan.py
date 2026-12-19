"""Todo script de `scripts/` compila y no usa nombres sin definir.

Los scripts no se importan (varios leen archivos, la red o BigQuery al
cargarse): se compilan y se revisan con la tabla de símbolos del propio
Python. Se detectan dos errores que solo aparecerían al correrlos:

- un nombre global que el módulo nunca define ni importa y que no es de
  Python (`builtins`);
- un nombre que el nivel del módulo usa antes de definirlo (el módulo se
  ejecuta de arriba abajo, así que falla al cargarse).
"""
from __future__ import annotations

import ast
import builtins
import symtable
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SCRIPTS = sorted(p for p in (RAIZ / "scripts").rglob("*.py") if "__pycache__" not in p.parts)

#: Lo que todo módulo tiene sin definirlo.
_DEL_MODULO = {"__file__", "__name__", "__doc__", "__spec__", "__loader__",
               "__package__", "__builtins__", "__path__", "__annotations__"}
_DE_PYTHON = set(dir(builtins)) | _DEL_MODULO


def _id(p: Path) -> str:
    return p.relative_to(RAIZ).as_posix()


def _tablas(t: symtable.SymbolTable):
    yield t
    for hija in t.get_children():
        yield from _tablas(hija)


def _definidos_en_el_modulo(arbol: ast.Module, modulo: symtable.SymbolTable) -> set[str]:
    nombres = {s.get_name() for s in modulo.get_symbols()
               if s.is_assigned() or s.is_imported() or s.is_namespace()}
    # Un `global x` dentro de una función que luego asigna `x` también la define.
    for n in ast.walk(arbol):
        if isinstance(n, ast.Global):
            nombres.update(n.names)
    return nombres


def nombres_sin_definir(fuente: str, ruta: str) -> list[str]:
    arbol = ast.parse(fuente, ruta)
    if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
           for n in ast.walk(arbol)):
        return []  # con `import *` no se sabe qué define el módulo
    modulo = symtable.symtable(fuente, ruta, "exec")
    definidos = _definidos_en_el_modulo(arbol, modulo) | _DE_PYTHON
    faltan = set()
    for t in _tablas(modulo):
        for s in t.get_symbols():
            if not s.is_referenced():
                continue
            global_ = (t.get_type() == "module" and not s.is_assigned() and not s.is_imported()
                       and not s.is_namespace()) or (t.get_type() != "module" and s.is_global())
            if global_ and s.get_name() not in definidos:
                faltan.add(s.get_name())
    return sorted(faltan)


class _Usos(ast.NodeVisitor):
    """Los nombres que lee una sentencia del nivel del módulo al ejecutarse:
    no entra en cuerpos de funciones ni lambdas (corren después)."""

    def __init__(self) -> None:
        self.leidos: set[str] = set()

    def visit_Name(self, n: ast.Name) -> None:
        if isinstance(n.ctx, ast.Load):
            self.leidos.add(n.id)

    def _firma(self, n) -> None:
        for d in getattr(n, "decorator_list", []):
            self.visit(d)
        a = n.args
        for x in [*a.defaults, *a.kw_defaults]:
            if x is not None:
                self.visit(x)

    def visit_FunctionDef(self, n) -> None:
        self._firma(n)

    visit_AsyncFunctionDef = visit_FunctionDef

    def _comprension(self, n) -> None:
        # Las variables de una comprensión son locales a ella.
        propias = {x.id for g in n.generators for x in ast.walk(g.target)
                   if isinstance(x, ast.Name)}
        interno = _Usos()
        for hijo in ast.iter_child_nodes(n):
            interno.visit(hijo)
        self.leidos |= interno.leidos - propias

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comprension

    def visit_Lambda(self, n: ast.Lambda) -> None:
        self._firma(n)


def _ligados(sentencia: ast.stmt) -> set[str]:
    nombres: set[str] = set()
    if isinstance(sentencia, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {sentencia.name}
    for n in ast.walk(sentencia):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            nombres.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            nombres.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nombres.add(n.name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            nombres.add(n.name)
    return nombres


def usados_antes_de_definirse(fuente: str, ruta: str) -> list[str]:
    arbol = ast.parse(fuente, ruta)
    del_modulo = set().union(*(_ligados(s) for s in arbol.body)) if arbol.body else set()
    ligados: set[str] = set()
    antes = set()
    for s in arbol.body:
        if isinstance(s, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
            # Lo que el bloque define puede usarse dentro del mismo bloque.
            ligados |= _ligados(s)
        u = _Usos()
        u.visit(s)
        antes |= {x for x in u.leidos - ligados if x in del_modulo and x not in _DE_PYTHON}
        ligados |= _ligados(s)
    return sorted(antes)


@pytest.mark.parametrize("ruta", SCRIPTS, ids=_id)
def test_el_script_compila_y_no_usa_nombres_sin_definir(ruta):
    fuente = ruta.read_text(encoding="utf-8")
    compile(fuente, str(ruta), "exec", dont_inherit=True)
    assert nombres_sin_definir(fuente, str(ruta)) == []
    assert usados_antes_de_definirse(fuente, str(ruta)) == []


def test_hay_scripts():
    assert len(SCRIPTS) > 20


@pytest.mark.parametrize("fuente, esperado", [
    ("print(TRABAJO)\n", ["TRABAJO"]),
    ("def f():\n    return CAT.x\n", ["CAT"]),
    ("import os\nclass A:\n    y = os.sep\n", []),
    ("def f():\n    global G\n    G = 1\ndef g():\n    return G\n", []),
    ("x = [i for i in range(3)]\nprint(__file__, len(x))\n", []),
    ("try:\n    import yaml\nexcept ImportError:\n    yaml = None\nprint(yaml)\n", []),
])
def test_detecta_el_nombre_sin_definir(fuente, esperado):
    assert nombres_sin_definir(fuente, "x.py") == esperado


@pytest.mark.parametrize("fuente, esperado", [
    ("print(REPO)\nREPO = 1\n", ["REPO"]),
    ("import os as _os\nX = _os.sep\n", []),
    ("def f():\n    return R\nR = 1\nf()\n", []),
    ("def f(a=R):\n    return a\nR = 1\n", ["R"]),
    ("@dec\ndef f():\n    pass\ndef dec(g):\n    return g\n", ["dec"]),
    ("X = [b for b in range(3)]\nb = 1\n", []),
    ("X = [b for b in Y]\nY = 1\n", ["Y"]),
])
def test_detecta_el_uso_antes_de_la_definicion(fuente, esperado):
    assert usados_antes_de_definirse(fuente, "x.py") == esperado
