"""Que el camino que maneja los secretos de los tres proveedores no los filtre.

**No es hipotético: este camino corrió hoy**, 220 veces, con la llave de
Anthropic vencida. `except Exception` atrapa también las excepciones de
`google-cloud-secret-manager` y de los clientes de los tres proveedores, y el
formato de esos mensajes no lo controlamos: pueden traer la ruta del recurso,
la URL con sus parámetros o material de credencial. El `[:120]` no protegía:
no hay ninguna razón para que lo sensible esté después del carácter 120.

Los tests miran el AST, **no el texto**. Un `grep` por `str(e)` ya nos falló
antes en este proyecto —tercera vez con la misma familia de error— porque
`"client" not in fuente` matcheaba adentro de «cliente».
"""
from __future__ import annotations

import ast
import pathlib

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[2]
FUENTES = [RAIZ / "scripts" / "polaridad_piloto.py",
           RAIZ / "segunlaia" / "scoring" / "polaridad_batch.py"]

# Lo único que puede salir de una excepción ajena: su TIPO, y los campos que
# elegimos nosotros. `.code` y `.read()` son de `urllib.error.HTTPError`: el
# código HTTP y el cuerpo de la respuesta, que es material del proveedor pero
# no credencial nuestra.
ATRIBUTOS_PERMITIDOS = {"code", "read", "reason", "status"}
# Nuestras propias excepciones: su `str()` lo escribimos nosotros.
NUESTRAS = {"SalidaIlegible"}


def _arbol(ruta):
    return ast.parse(ruta.read_text(), filename=str(ruta))


def _nombres_de_tipo(handler):
    t = handler.type
    if t is None:
        return {"<desnudo>"}
    partes = t.elts if isinstance(t, ast.Tuple) else [t]
    out = set()
    for p in partes:
        while isinstance(p, ast.Attribute):
            p = p.value if not isinstance(p.value, ast.Name) else p
            out.add(getattr(p, "attr", ""))
            break
        if isinstance(p, ast.Name):
            out.add(p.id)
        elif isinstance(p, ast.Attribute):
            out.add(p.attr)
    return out


def _usos_crudos(handler):
    """Usos del nombre ligado que NO son `type(e).__name__` ni atributo OK."""
    if handler.name is None:
        return []
    nombre, malos = handler.name, []

    class V(ast.NodeVisitor):
        def visit_Call(self, nodo):
            # `type(e)` consume la referencia: es el uso que queremos.
            if (isinstance(nodo.func, ast.Name) and nodo.func.id == "type"
                    and len(nodo.args) == 1
                    and isinstance(nodo.args[0], ast.Name)
                    and nodo.args[0].id == nombre):
                return
            self.generic_visit(nodo)

        def visit_Attribute(self, nodo):
            if (isinstance(nodo.value, ast.Name) and nodo.value.id == nombre
                    and nodo.attr in ATRIBUTOS_PERMITIDOS):
                return
            self.generic_visit(nodo)

        def visit_Name(self, nodo):
            if nodo.id == nombre:
                malos.append(nodo.lineno)

    for s in handler.body:
        V().visit(s)
    return malos


@pytest.mark.parametrize("ruta", FUENTES, ids=lambda r: r.name)
def test_ninguna_excepcion_ajena_se_formatea_cruda(ruta):
    """El `str()` de una excepción que no es nuestra no llega a la salida."""
    ofensas = []
    for nodo in ast.walk(_arbol(ruta)):
        if not isinstance(nodo, ast.ExceptHandler):
            continue
        if _nombres_de_tipo(nodo) & NUESTRAS:
            continue           # nuestro mensaje, lo escribimos nosotros
        for ln in _usos_crudos(nodo):
            ofensas.append(f"{ruta.name}:{ln}")
    assert not ofensas, (
        "excepción ajena usada cruda (esperado: `type(e).__name__` o un "
        f"campo nuestro) en {ofensas}")


@pytest.mark.parametrize("ruta", FUENTES, ids=lambda r: r.name)
def test_la_url_con_la_llave_no_se_imprime_ni_se_lanza(ruta):
    """`url` nunca entra a un `print` ni a un `raise`.

    La llave de Google va en la URL —`?key=`— porque su API no acepta header.
    OpenAI y Anthropic van por header y son seguras por construcción.
    """
    ofensas = []
    for nodo in ast.walk(_arbol(ruta)):
        destino = None
        if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name):
            if nodo.func.id == "print":
                destino = "print"
        elif isinstance(nodo, ast.Raise):
            destino = "raise"
        if destino is None:
            continue
        for sub in ast.walk(nodo):
            # `url_segura(url)` es la salida ofrecida: desactiva la ofensa.
            if (isinstance(sub, ast.Call) and len(sub.args) == 1
                    and getattr(sub.func, "id", getattr(sub.func, "attr", ""))
                    == "url_segura"):
                continue
            if isinstance(sub, ast.Name) and sub.id == "url":
                ofensas.append(f"{ruta.name}:{sub.lineno} ({destino})")
    assert not ofensas, f"la URL con la llave llega a la salida en {ofensas}"


def test_url_segura_enmascara_el_valor_entero():
    from segunlaia.scoring.polaridad_batch import url_segura
    llave = "AIzaSyB_una_llave_de_verdad_tiene_39_caracteres"
    for cruda in (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"m:batchGenerateContent?key={llave}",
        f"https://generativelanguage.googleapis.com/v1beta/b/1?key={llave}"
        f"&alt=json",
    ):
        segura = url_segura(cruda)
        assert llave not in segura
        # **Ningún prefijo de una credencial es seguro.** Un enmascarado que
        # deja los primeros caracteres no es un enmascarado.
        assert llave[:8] not in segura
        assert "key=***" in segura
        assert segura.startswith("https://generativelanguage.googleapis.com")


def test_url_segura_deja_intacta_la_que_no_lleva_llave():
    from segunlaia.scoring.polaridad_batch import url_segura
    u = "https://api.openai.com/v1/batches/batch_abc123"
    assert url_segura(u) == u
