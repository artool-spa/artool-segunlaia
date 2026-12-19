"""`--matcher-version` es OBLIGATORIA en los scripts que LEEN C10/C11.

Por qué este test existe
------------------------
Los cuatro scripts que leen `segunlaia.menciones` para calcular Visibilidad
tenían `--matcher-version` con `default=MATCHER_VERSION`. Es la misma forma
del defecto que se cerró dentro del matcher —rótulo y comportamiento que
pueden divergir sin que nadie se entere—, pero un nivel más arriba: el
default apunta a la versión *vigente*, no a la versión *que se quiso medir*.

El modo de falla es silencioso y diferido:

1. Hoy `MATCHER_VERSION` vale `alias-v4` y el default da lo correcto **por
   casualidad**, porque justo se quiere medir la vigente.
2. Mañana entra `alias-v5`. Quien corra `python -m scripts.piso_ruido_alpha`
   sin flag —tal cual está escrito en el README— va a leer v5 creyendo que
   lee v4, y el número va a salir, redondo y sin advertencia.
3. Peor: `poblar_indice` **escribe**. Las filas saldrían rotuladas con
   la versión que nadie pidió, y como la escritura es un MERGE aditivo sobre
   el id de la fila, conviven con las viejas sin pisarlas: la tabla queda
   impecable y el delta no mide lo que dice medir.

La respuesta es hacerla obligatoria, no "mejorar el default": un valor que
hay que escribir en la línea de comandos **queda en el log de la corrida**,
que es lo que permite auditar después qué se calculó.

El productor es el caso contrario, y por eso va en la lista de exentos
------------------------------------------------------------------------
`scripts/poblar_menciones.py` **sí** puede defaultear: ahí la versión
*deriva la config* del matcher (`config_de_version`), así que correrlo sin
flag escribe la vigente con la config de la vigente — rótulo y
comportamiento no pueden divergir. No es la misma trampa, y forzarlo sería
ruido. La lista `PRODUCTORES` es el lugar donde esa distinción queda
escrita; agregar un script ahí tiene que ser una decisión, no un descuido.
"""
from __future__ import annotations

import ast
import importlib
import pathlib

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = RAIZ / "scripts"

#: Leen `menciones` (C10) para calcular o escribir Visibilidad (C11). Para
#: ellos la versión es **qué se está midiendo**, así que se exige explícita.
CONSUMIDORES = [
    "scripts.piso_ruido_alpha",
    "scripts.visibilidad_alpha",
    "scripts.sensibilidad_pesos",
]

#: Escriben `menciones`. Su `--matcher-version` DERIVA la config del matcher,
#: así que el default no puede producir una divergencia rótulo/comportamiento.
PRODUCTORES = {"poblar_menciones.py"}


@pytest.fixture(autouse=True)
def sin_bigquery(monkeypatch):
    """Nadie toca BigQuery en este archivo.

    No es higiene: es **parte de lo que se afirma**. La compuerta tiene que
    cerrar en argparse, antes de que exista un cliente. Y sin esto el test
    rojo de un escritor escribiría de verdad en BigQuery
    — el test que verifica que no se escribe sin querer, escribiendo sin
    querer.
    """
    from google.cloud import bigquery

    def prohibido(*a, **k):
        raise AssertionError(
            "el script llegó a construir un cliente de BigQuery sin que se "
            "le pasara --matcher-version: la compuerta no cerró")

    monkeypatch.setattr(bigquery, "Client", prohibido)


@pytest.mark.parametrize("modulo", CONSUMIDORES)
def test_sin_la_version_el_script_no_corre(modulo, capsys):
    """La compuerta es argparse, antes de tocar BigQuery.

    Se llama a `main` con una línea de comandos realista a la que solo le
    falta la versión: si el script arrancara, llegaría a consultar la tabla
    con una versión que nadie eligió.
    """
    mod = importlib.import_module(modulo)
    with pytest.raises(SystemExit) as e:
        mod.main(["--run-id", "alpha-v1-20260919"])
    assert e.value.code == 2
    assert "--matcher-version" in capsys.readouterr().err


@pytest.mark.parametrize("modulo", CONSUMIDORES)
def test_la_version_no_tiene_default(modulo):
    """Ni `MATCHER_VERSION` ni ningún otro: un default silencioso es el
    defecto que este test cierra, no solo *este* default."""
    mod = importlib.import_module(modulo)
    accion = _accion_matcher(pathlib.Path(mod.__file__))
    assert accion is not None, f"{modulo} no declara --matcher-version"
    assert accion["default"] is None
    assert accion["required"] is True


def test_ningun_script_de_lectura_le_pone_default_a_la_version():
    """Guarda para el script que todavía no existe.

    Los tests de arriba fijan los cuatro de hoy. Este fija la **regla**: un
    script nuevo que lea `menciones` y defaultee la versión falla acá, sin
    que nadie tenga que acordarse de agregarlo a una lista.
    """
    ofensores = []
    for py in sorted(SCRIPTS.glob("*.py")):
        if py.name in PRODUCTORES:
            continue
        accion = _accion_matcher(py)
        if accion is None:
            continue
        if accion["default"] is not None or accion["required"] is not True:
            ofensores.append(py.name)
    assert ofensores == [], (
        f"{ofensores} declaran --matcher-version con default o sin "
        f"required=True. Si es un productor que deriva su config de la "
        f"versión, agrégalo a PRODUCTORES con la razón escrita.")


def test_el_productor_sigue_exento_a_proposito():
    """Que `poblar_menciones` defaultee es una decisión, no un olvido.

    Si alguien se la saca, este test se cae y obliga a revisar la lista en
    vez de dejar la exención colgando sin dueño.
    """
    accion = _accion_matcher(SCRIPTS / "poblar_menciones.py")
    assert accion is not None
    assert accion["default"] == "MATCHER_VERSION"


# --------------------------------------------------------------------------

def _accion_matcher(py: pathlib.Path) -> dict | None:
    """Cómo declara `--matcher-version` un script, leyendo su fuente.

    Vía AST y no `import` + introspección del parser porque el parser se
    construye dentro de `main()` y no hay forma de alcanzarlo sin correrlo.
    Busca tanto la declaración directa como la delegación al helper
    compartido `agregar_matcher_version`.
    """
    arbol = ast.parse(py.read_text(encoding="utf-8"))
    delega = False
    for nodo in ast.walk(arbol):
        if not isinstance(nodo, ast.Call):
            continue
        f = nodo.func
        nombre = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if nombre == "agregar_matcher_version":
            delega = True
            continue
        if nombre != "add_argument" or not nodo.args:
            continue
        primero = nodo.args[0]
        if not (isinstance(primero, ast.Constant)
                and primero.value == "--matcher-version"):
            continue
        kw = {k.arg: k.value for k in nodo.keywords}
        default = kw.get("default")
        return {
            "default": (default.id if isinstance(default, ast.Name)
                        else getattr(default, "value", None)),
            "required": getattr(kw.get("required"), "value", False),
        }
    # La declaración directa gana sobre la delegación: el helper vive en
    # `visibilidad_alpha.py`, que además lo USA, y seguir la delegación antes
    # de mirar la declaración propia lo mandaría a recursión infinita sobre
    # sí mismo.
    if delega and py.name != "visibilidad_alpha.py":
        return _accion_matcher(SCRIPTS / "visibilidad_alpha.py")
    return None
