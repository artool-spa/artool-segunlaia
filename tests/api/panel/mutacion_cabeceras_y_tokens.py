"""Mutación de las cabeceras de seguridad del panel y del verificador de
Firebase sin red (`test_cabeceras_de_seguridad_del_panel.py`, `test_firebase_sin_red.py`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cabeceras_y_tokens.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cabeceras_y_tokens.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cabeceras_y_tokens.py --solo 3

Un mutante, un cambio. Muta en sitio `panel/app.py` y `firebase.py`, corre
los tests y restaura SIEMPRE. En serie y en primer plano.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
APP, FB = "segunlaia/api/panel/app.py", "segunlaia/api/firebase.py"
TESTS = ["tests/api/panel/test_cabeceras_de_seguridad_del_panel.py",
         "tests/api/test_firebase_sin_red.py", "tests/api/test_firebase_auth.py"]

MUTANTES = [
    ("sin nosniff", APP, '    "X-Content-Type-Options": "nosniff",\n', ""),
    ("sin HSTS", APP, '    "Strict-Transport-Security": "max-age=31536000",\n', ""),
    ("sin X-Frame-Options", APP, '    "X-Frame-Options": "DENY",\n', ""),
    ("la CSP restringe scripts", APP,
     "        \"object-src 'none'; base-uri 'none'; frame-ancestors 'none'; \"\n",
     "        \"default-src 'self'; object-src 'none'; base-uri 'none'; "
     "frame-ancestors 'none'; \"\n"),
    ("las cabeceras no se ponen", APP,
     "        if not es_del_proxy_de_login(ruta):\n            for nombre",
     "        if False:\n            for nombre"),
    ("el proxy también recibe las nuestras", APP,
     "        if not es_del_proxy_de_login(ruta):\n", "        if True:\n"),
    ("las nuestras pisan las de la ruta", APP,
     "                if nombre not in resp.headers:\n"
     "                    resp.headers[nombre] = valor",
     "                resp.headers[nombre] = valor"),
    ("la excepción toma cualquier prefijo parecido", APP,
     '    return ruta.startswith(PREFIJO_LOGIN) or ruta == PREFIJO_LOGIN.rstrip("/")',
     '    return ruta.startswith(PREFIJO_LOGIN.rstrip("/"))'),
    ("sin chequeo de forma", FB, "        exigir_forma_de_jwt(token)\n", ""),
    ("la forma acepta cualquier carácter", FB,
     r'_FORMA_DE_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")',
     r'_FORMA_DE_JWT = re.compile(r"[^.]+\.[^.]+\.[^.]+")'),
    ("sin tope de largo", FB, "    if len(token) > LARGO_MAXIMO_DE_TOKEN:", "    if False:"),
    ("la cabecera no se mira", FB,
     '    if (not isinstance(datos, dict) or datos.get("alg") != "RS256"',
     '    if False and (not isinstance(datos, dict) or datos.get("alg") != "RS256"'),
    ("un transporte nuevo por llamada", FB, "            token, TRANSPORTE, audience=pid)",
     "            token, TransporteConCache(), audience=pid)"),
    ("la caché no se consulta", FB,
     "            if hay is not None and self._reloj() < hay[0]:", "            if False:"),
    ("sin tope de una hora", FB,
     "            vida = min(dice if dice is not None else SEGUNDOS_MAXIMOS_DE_CERTIFICADOS,\n"
     "                       SEGUNDOS_MAXIMOS_DE_CERTIFICADOS)",
     "            vida = dice if dice is not None else SEGUNDOS_MAXIMOS_DE_CERTIFICADOS"),
    ("se guarda una falla", FB, '        if getattr(r, "status", None) == 200:', "        if True:"),
    ("la descarga sin timeout", FB, "timeout=timeout or SEGUNDOS_DE_DESCARGA,", "timeout=timeout,"),
]


def _correr() -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *TESTS],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
    solo = int(argv[argv.index("--solo") + 1]) if "--solo" in argv else None
    ceros = []
    for i, (nombre, archivo, original, _m) in enumerate(MUTANTES, 1):
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            ceros.append((i, nombre, n))
    print(f"{len(MUTANTES)} mutantes: {len(MUTANTES) - len(ceros)} aplican, "
          f"{len(ceros)} aplicados 0 veces (o más de una)")
    for i, nombre, n in ceros:
        print(f"APLICADO 0 VECES [{i}] {nombre}: el texto aparece {n} veces")
    if "--seco" in argv or ceros:
        return 1 if ceros else 0
    codigo, fallados, todos = _correr()
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos: set[str] = set()
    vivos, muertos = [], []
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
                print(f"[{i}] el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces")
            codigo, fallados, _ = _correr()
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    nacidos = sorted(todos - vistos)
    print(f"\nAPLICADOS {len(muertos) + len(vivos)} · MUERTOS {len(muertos)} · "
          f"SOBREVIVIENTES {len(vivos)} · APLICADOS 0 VECES {len(ceros)}")
    print(f"tests: {len(todos)}; vistos fallar {len(todos & vistos)}; nacidos verdes {len(nacidos)}")
    for t in nacidos:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
