"""`despliegue/Dockerfile.panel` copia SOLO lo que el panel importa.

Antes copiaba `segunlaia/` entero, y el control de imagen desactualizada (que deriva los
insumos de la imagen de los `COPY`) se ponía rojo por cambios del back-office,
del scoring o del extractor que el panel nunca ejecuta. Con el `COPY`
selectivo esos cambios dejan de contar. El costo es que la lista puede
quedarse corta: alguien agrega un `import` en el panel y la imagen arranca
rota en producción, no en la suite. Este archivo cierra ese hueco.

**Cómo calcula la clausura.** Recorre el AST desde `segunlaia.api.panel.
__main__` siguiendo TODOS los `import` del módulo, también los que están
dentro de funciones (p. ej. `panel.feedback`, que se importa perezosamente en
`app.py`): un `sys.modules` tras arrancar no los vería. Suma los paquetes
padres, que Python importa siempre. Es una sobreaproximación (un import
dentro de un `if TYPE_CHECKING` también cuenta), que es el lado seguro: falla
de más, nunca de menos.

**Qué NO prueba:** que el módulo funcione, ni los archivos de datos que lee
en runtime (eso lo prueba arrancar la imagen). Sí prueba que cada módulo
alcanzable llega a la imagen.
"""
from __future__ import annotations

import ast
from pathlib import Path

import json

#: `COPY . .` (el contexto entero): el insumo es el repo completo.
CONTEXTO_COMPLETO = "."


def _insumos_de_los_copy(dockerfile: str) -> list[str]:
    """Las rutas del repo que los `COPY` meten en la imagen, sin repetir.
    `COPY --from=…` se ignora (viene de otra etapa); `COPY . .` devuelve
    `CONTEXTO_COMPLETO`. Un `COPY` que no se sabe leer es un error, no una
    lista más corta."""
    lineas, acumulado = [], ""
    for cruda in dockerfile.splitlines():
        if not acumulado and cruda.lstrip().startswith("#"):
            continue
        acumulado += cruda
        if acumulado.rstrip().endswith("\\"):
            acumulado = acumulado.rstrip()[:-1] + " "
            continue
        lineas.append(acumulado)
        acumulado = ""
    if acumulado:
        lineas.append(acumulado)
    rutas: list[str] = []
    for linea in lineas:
        partes = linea.strip().split(None, 1)
        if len(partes) != 2 or partes[0].upper() != "COPY":
            continue
        resto, de_otra_etapa = partes[1].strip(), False
        while resto.startswith("--"):
            trozos = resto.split(None, 1)
            de_otra_etapa |= trozos[0].lower().startswith("--from=")
            resto = trozos[1].strip() if len(trozos) > 1 else ""
        if de_otra_etapa:
            continue
        operandos = ([str(x) for x in json.loads(resto)] if resto.startswith("[")
                     else resto.split())
        assert len(operandos) >= 2, f"COPY sin origen y destino: {linea.strip()!r}"
        for origen in operandos[:-1]:
            limpio = origen.strip('"').strip("'")
            assert not limpio.startswith("<<"), f"COPY con heredoc: {linea.strip()!r}"
            limpio = limpio[2:] if limpio.startswith("./") else limpio
            if limpio in ("", ".", "/"):
                return [CONTEXTO_COMPLETO]
            if limpio not in rutas:
                rutas.append(limpio)
    assert rutas, "ningún COPY con rutas del repo"
    return rutas

RAIZ = Path(__file__).resolve().parents[3]
DOCKERFILE = RAIZ / "despliegue/Dockerfile.panel"
ENTRADA = "segunlaia.api.panel.__main__"


def _archivo(modulo: str, raiz: Path) -> Path | None:
    base = raiz / modulo.replace(".", "/")
    if (base / "__init__.py").exists():
        return base / "__init__.py"
    if base.with_suffix(".py").exists():
        return base.with_suffix(".py")
    return None


def clausura_de_imports(entrada: str = ENTRADA, raiz: Path = RAIZ) -> dict[str, Path]:
    """Módulos `segunlaia.*` alcanzables desde `entrada` → su archivo."""
    vistos: dict[str, Path] = {}
    pendientes = [entrada]
    while pendientes:
        mod = pendientes.pop()
        if mod in vistos:
            continue
        f = _archivo(mod, raiz)
        if f is None:
            continue   # no es un módulo del repo (p. ej. un nombre importado)
        vistos[mod] = f
        partes = mod.split(".")
        pendientes += [".".join(partes[:i]) for i in range(1, len(partes))]
        paquete = mod if f.name == "__init__.py" else mod.rsplit(".", 1)[0]
        for nodo in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Import):
                candidatos = [a.name for a in nodo.names]
            elif isinstance(nodo, ast.ImportFrom):
                base = nodo.module or ""
                if nodo.level:
                    pk = paquete.split(".")
                    pk = pk[: len(pk) - (nodo.level - 1)]
                    base = ".".join(pk + ([nodo.module] if nodo.module else []))
                candidatos = [base] + [f"{base}.{a.name}" for a in nodo.names]
            else:
                continue
            pendientes += [c for c in candidatos if c.startswith("segunlaia")]
    return vistos


def _cubierto(ruta: str, copiados: list[str]) -> bool:
    """¿Algún origen de `COPY` es esa ruta, o una carpeta que la contiene?"""
    if copiados == [CONTEXTO_COMPLETO]:
        return True
    return any(ruta == c or ruta.startswith(c.rstrip("/") + "/") for c in copiados)


def faltantes(clausura: dict[str, Path], copiados: list[str], raiz: Path = RAIZ) -> list[str]:
    return sorted(
        str(f.relative_to(raiz))
        for f in clausura.values()
        if not _cubierto(str(f.relative_to(raiz)), copiados)
    )


def test_el_dockerfile_copia_todo_modulo_que_el_panel_importa():
    clausura = clausura_de_imports()
    assert len(clausura) > 20, (
        f"la clausura salió de {len(clausura)} módulos: el recorrido dejó de "
        "encontrar los imports y el test daría verde sin probar nada")
    copiados = _insumos_de_los_copy(DOCKERFILE.read_text(encoding="utf-8"))
    falta = faltantes(clausura, copiados)
    assert not falta, (
        "el panel importa módulos que `despliegue/Dockerfile.panel` no copia; la imagen "
        "arrancaría con ModuleNotFoundError. Agrégalos a un `COPY`:\n  "
        + "\n  ".join(falta))


def test_el_dockerfile_no_copia_segunlaia_entero():
    """Si alguien vuelve a `COPY segunlaia/`, el test de arriba pasa por
    verde se deshace sin ruido."""
    copiados = _insumos_de_los_copy(DOCKERFILE.read_text(encoding="utf-8"))
    assert "segunlaia" not in [c.rstrip("/") for c in copiados], (
        "`despliegue/Dockerfile.panel` volvió a copiar `segunlaia/` completo: cada "
        "cambio del back-office vuelve a poner rojo el control de imagen desactualizada")
    assert copiados != [CONTEXTO_COMPLETO]


def test_el_back_office_no_entra_a_la_imagen():
    clausura = clausura_de_imports()
    assert not [m for m in clausura if m.startswith("segunlaia.api.backoffice")], (
        "el panel ahora importa el back-office: o es un import por error, o "
        "la copia selectiva hay que revisarla (el back-office pasaría a ser insumo)")


def test_el_detector_ve_un_import_perezoso_y_uno_faltante(tmp_path):
    """El detector mismo: un import dentro de una función cuenta, y una
    lista de COPY sin ese módulo lo reporta."""
    pkg = tmp_path / "segunlaia" / "api" / "panel"
    pkg.mkdir(parents=True)
    for d in (tmp_path / "segunlaia", tmp_path / "segunlaia" / "api", pkg):
        (d / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text(
        "def f():\n    from segunlaia.api.panel import perezoso\n")
    (pkg / "perezoso.py").write_text("")
    cl = clausura_de_imports(ENTRADA, tmp_path)
    assert "segunlaia.api.panel.perezoso" in cl
    assert set(faltantes(cl, ["segunlaia/api/panel/__main__.py"], tmp_path)) == {
        "segunlaia/__init__.py", "segunlaia/api/__init__.py",
        "segunlaia/api/panel/__init__.py", "segunlaia/api/panel/perezoso.py"}


def test_la_imagen_trae_los_nombres_de_maps_de_las_tarjetas():
    """`tarjetas.py` importa `segunlaia.lugares_ai_mode` de forma tolerante:
    si la imagen no lo trajera, las tarjetas saldrían sin el nombre de Maps
    en producción sin que nada falle. Por eso se exige por nombre, con su
    archivo de datos."""
    clausura = clausura_de_imports()
    assert "segunlaia.lugares_ai_mode" in clausura, (
        "el panel dejó de importar `segunlaia.lugares_ai_mode`")
    copiados = _insumos_de_los_copy(DOCKERFILE.read_text(encoding="utf-8"))
    for ruta in ("segunlaia/lugares_ai_mode.py", "data/lugares_ai_mode.alpha.yaml"):
        assert _cubierto(ruta, copiados), (
            f"`despliegue/Dockerfile.panel` no copia {ruta}: los nombres de Maps de las "
            "tarjetas no saldrían en producción")
