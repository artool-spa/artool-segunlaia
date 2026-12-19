"""Mutación de `test_seguridad_enlaces_y_limites.py` (C1, C2, C3, C6).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_enlaces_y_limites.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_enlaces_y_limites.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_enlaces_y_limites.py --solo 3

Un mutante, un cambio. Muta en sitio y restaura SIEMPRE; no abre navegador.
En serie y en primer plano.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
VIS, VAM, FB, FOT, APP, JS = (P + "vistas.py", P + "vista_ai_mode.py", P + "feedback.py",
                              P + "fotos_lugares.py", P + "app.py", P + "static/app.js")
TESTS = ["tests/api/panel/test_seguridad_enlaces_y_limites.py"]

MUTANTES = [
    ("C1 la fuente acepta cualquier esquema", VIS,
     '    return partes.scheme.lower() in ("http", "https") and bool(partes.netloc)',
     "    return True"),
    ("C1 la fuente no mira el esquema", VIS, "            or not es_url_web(url)):", "            ):"),
    ("C1 el front pone cualquier href", JS,
     '    if (typeof s.url === "string" && /^https?:\\/\\//i.test(s.url)) {', "    if (s.url) {"),
    ("C2 Maps acepta http", VAM,
     '    if not url or not url.startswith("https://") or not _es_de_google(url):',
     "    if not url or not _es_de_google(url):"),
    ("C2 Maps acepta cualquier host", VAM,
     '    if not url or not url.startswith("https://") or not _es_de_google(url):',
     '    if not url or not url.startswith("https://"):'),
    ("C2 Maps acepta cualquier ruta", VAM,
     '    return ruta == "/maps" or ruta.startswith("/maps/")', '    return "/maps" in url'),
    ("C2 vuelve el predicado viejo", VAM,
     "        if texto == AM.TEXTO_COMO_LLEGAR and _es_enlace_de_maps(url):",
     '        if texto == AM.TEXTO_COMO_LLEGAR and _host(url) and "/maps" in url:'),
    ("C3 se lee el cuerpo entero", FB,
     "            if len(datos) > TOPE_CUERPO:\n                raise _mal(",
     "            if False:\n                raise _mal("),
    ("C3 recibir en el bucle", FB,
     "        return await run_in_threadpool(servicio.recibir, cuerpo, user)",
     "        return servicio.recibir(cuerpo, user)"),
    ("C6 sin tope por cuenta", FOT,
     "        if usuario:\n            topes.append(", "        if False:\n            topes.append("),
    ("C6 sin tope del día", FOT,
     "        topes += [(clave_del_dia(self.reloj()), self.tope_dia), (mes, self.tope)]",
     "        topes += [(mes, self.tope)]"),
    ("C6 sin tope del mes", FOT,
     "        topes += [(clave_del_dia(self.reloj()), self.tope_dia), (mes, self.tope)]",
     "        topes += [(clave_del_dia(self.reloj()), self.tope_dia)]"),
    ("C6 sin cuenta no hay foto (lo viejo)", FOT,
     "        hechas: list[str] = []\n", "        if not usuario:\n            return None\n        hechas: list[str] = []\n"),
    ("C6 la clave no normaliza el correo", FOT,
     'hashlib.sha256(usuario.strip().lower().encode("utf-8"))',
     'hashlib.sha256(usuario.encode("utf-8"))'),
    ("C6 la clave de la cuenta no cambia de día", FOT,
     '    return f"usuario-{dia_de_facturacion(ahora)}-{h}"', '    return f"usuario-{h}"'),
    ("C6 la clave del día no cambia de día", FOT,
     '    return f"dia-{dia_de_facturacion(ahora)}"', '    return "dia"'),
    ("C6 un tope que no alcanza no deshace", FOT,
     "            if not self.contador.reservar(clave, self.precio, tope):\n                deshacer()\n",
     "            if not self.contador.reservar(clave, self.precio, tope):\n"),
    ("C6 un error de Google no deshace", FOT,
     "            deshacer()\n            log.warning", "            log.warning"),
    ("C6 el día por omisión es el mes entero", FOT,
     "        self.tope_dia = micro(tope_usd / DIVISOR_DEL_TOPE_DIARIO\n",
     "        self.tope_dia = micro(tope_usd\n"),
    ("C6 el entorno del día no se lee", FOT,
     "                              tope_dia_usd=tope_diario_del_entorno(env, tope_del_entorno(env)))",
     "                              )"),
    ("C6 la ruta no pasa el correo", APP,
     '        foto = (fotos.foto(data_cid, usuario=str(user.get("email") or ""))',
     '        foto = (fotos.foto(data_cid, usuario="alguien")'),
    ("C6 sin caché de negativos", FOT,
     "        if self._es_negativo(cid):\n            return None\n", ""),
    ("C6 sin foto se recuerda poco", FOT,
     "            self._recordar_negativo(cid, self.ttl_negativo)\n",
     "            self._recordar_negativo(cid, self.ttl_negativo_por_falla)\n"),
    ("C6 la falla se recuerda una hora", FOT,
     "            log.warning(\"Places Details %s: HTTP %s\", cid, r.status_code)\n            self._recordar_negativo(cid, self.ttl_negativo_por_falla)",
     "            log.warning(\"Places Details %s: HTTP %s\", cid, r.status_code)\n            self._recordar_negativo(cid, self.ttl_negativo)"),
    ("C6 el entorno de la cuenta no se lee", FOT,
     "                              fotos_por_usuario_dia=fotos_por_usuario_del_entorno(env),\n",
     "                              \n"),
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
