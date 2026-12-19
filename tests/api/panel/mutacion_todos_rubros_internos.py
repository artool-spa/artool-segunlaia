"""Mutación de «los hosts con login ven todas las categorías» (`por_host.py`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_todos_rubros_internos.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_todos_rubros_internos.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_todos_rubros_internos.py --seco

Aplica cada mutante sobre el archivo real, corre los tests de abajo y restaura
el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un mutante
cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida. No lanza
navegador. Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
APP, MAIN, POR_HOST = P + "app.py", P + "__main__.py", P + "por_host.py"
TESTS = ["tests/api/panel/test_todos_rubros_internos.py"]

MUTANTES = [
    ("despachador: invertido", POR_HOST,
     "        if portada_mod.es_host_publico(host, self.hosts_publicos):",
     "        if not portada_mod.es_host_publico(host, self.hosts_publicos):"),
    ("despachador: todo a la pública", POR_HOST,
     "            return self.publica\n        return self.interna",
     "            return self.publica\n        return self.publica"),
    ("despachador: todo a la interna", POR_HOST,
     "            return self.publica\n        return self.interna",
     "            return self.interna\n        return self.interna"),
    ("arranque: el sitio público sin lista (None siempre)", MAIN,
     "    publicos = _stores(cli, pin, store_mod.CATEGORIAS_LISTADAS)",
     "    publicos = _stores(cli, pin, None)"),
    ("arranque: los hosts con login con la lista", MAIN,
     "    internos = _stores(cli, pin, None)",
     "    internos = _stores(cli, pin, store_mod.CATEGORIAS_LISTADAS)"),
    ("arranque: las dos comparten stores y caché", MAIN,
     "    internos = _stores(cli, pin, None)",
     "    internos = publicos"),
    ("arranque: la Confiabilidad ignora la lista", MAIN,
     "        supresiones_version=store.supresiones_version,\n        categorias_listadas=categorias_listadas,",
     "        supresiones_version=store.supresiones_version,"),
    ("arranque: la Recomendación ignora la lista", MAIN,
     "        supresiones_version=base.supresiones_version,\n        categorias_listadas=base.categorias_listadas,",
     "        supresiones_version=base.supresiones_version,"),
    ("app: _es_publica invertido", APP,
     "        return portada_mod.es_host_publico(\n            request.headers.get(\"host\"), _hosts_publicos)",
     "        return not portada_mod.es_host_publico(\n            request.headers.get(\"host\"), _hosts_publicos)"),
    ("app: la interna atiende el host público", APP,
     "        if solo_hosts_internos and _es_publica(request):",
     "        if False:"),
    ("app: sin Cache-Control private", APP,
     '            resp.headers["Cache-Control"] = "private"',
     "            pass"),
    ("app: la lectura con login va a caché compartida", APP,
     "                and _es_lectura_abierta(request)):",
     "                and ruta.startswith(\"/api/\")):"),
    ("app: sin grupos en ningún host", APP,
     "    _GRUPOS = _PUBLICADAS is None\n",
     "    _GRUPOS = False\n"),
    ("app: grupos en todo host", APP,
     "    _GRUPOS = _PUBLICADAS is None\n",
     "    _GRUPOS = True\n"),
    ("app: la de fuera ve la zona privada", APP,
     "    return (bool(claims.get(\"email_verified\"))\n            and email.rsplit",
     "    return True or (bool(claims.get(\"email_verified\"))\n            and email.rsplit"),
    ("app: con login, sin sesión entra", APP,
     "        if _es_lectura_abierta(request):\n            return {}",
     "        if _es_lectura_abierta(request) or not authorization:\n            return {}"),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = None
    if "--solo" in argv:
        solo = int(argv[argv.index("--solo") + 1])
        if not 1 <= solo <= len(MUTANTES):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    for nombre, archivo, original, _ in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único.")
        return 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                veces = nuevo.count(mutado) if mutado else int(nuevo != texto)
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces en {archivo}")
            codigo, fallados, _ = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
            for t in sorted(fallados):
                print(f"          {t.split('::', 1)[-1]}")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    verdes = sorted(todos - vistos)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}; "
          f"nacidos verdes {len(verdes)}")
    for t in verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
