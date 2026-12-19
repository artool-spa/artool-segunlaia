"""Mutación de la seguridad del panel frente a BigQuery (`test_seguridad_consultas.py`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_consultas.py          # corre todo
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_consultas.py --seco   # solo cuenta cuántos se aplican
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_seguridad_consultas.py --solo 3

Un mutante, un cambio: cada uno abre UNA compuerta (tope de bytes, límite de
tiempo, validación de un identificador, filtro de citas privadas, mensaje del
500). Muta en sitio `store.py`, `app.py` y `cache.py`, corre el test y
restaura SIEMPRE. En serie y en primer plano.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
STO, APP, CAC = P + "store.py", P + "app.py", P + "cache.py"
TESTS = ["tests/api/panel/test_seguridad_consultas.py",
         "tests/api/panel/test_topes_del_panel.py"]

MUTANTES = [
    ("sin maximum_bytes_billed", STO, "        maximum_bytes_billed=tope_bytes,\n", ""),
    ("crudos con el tope general", STO, "            tope_bytes=TOPE_BYTES_CRUDOS_DE_TARJETAS)", ")"),
    ("AI Mode con el tope general", STO,
     "tope_bytes=(TOPE_BYTES_CRUDO_DE_AI_MODE if crudo", "tope_bytes=(TOPE_BYTES_POR_CONSULTA if crudo"),
    ("todas con el tope del crudo", STO,
     "                                   else TOPE_BYTES_POR_CONSULTA))",
     "                                   else TOPE_BYTES_CRUDO_DE_AI_MODE))"),
    ("sin job_timeout_ms", STO, "        job_timeout_ms=int(SEGUNDOS_POR_CONSULTA * 1000))", ")"),
    ("result() sin timeout", STO, "job.result(timeout=SEGUNDOS_POR_CONSULTA)", "job.result()"),
    ("la caché espera sin límite", CAC, "if not vuelo.listo.wait(self._espera):", "if not vuelo.listo.wait():"),
    ("la marca no se valida", APP, "        if not (universo.tiene_marca(brand_id)\n",
     "        if False and not (universo.tiene_marca(brand_id)\n"),
    ("la categoría no se valida", APP,
     "        if categoria is not None and not universo.tiene_categoria(categoria):", "        if False:"),
    ("la plataforma no se valida", APP, "        if plataforma not in _PLATAFORMAS:", "        if False:"),
    ("el universo se lee en cada petición", APP,
     "if self._valor is not None and self._reloj() < self._vence:", "if False:"),
    ("la consulta de citas vuelve a recortar reactivos", STO,
     "          AND f.brand_id = @brand_id\n        GROUP BY 1, 2, 3",
     "          AND f.brand_id = @brand_id AND f.reactivo_id NOT LIKE '3.%'\n        GROUP BY 1, 2, 3"),
    ("SeleccionVacia publica la tabla y el pin", STO,
     "        super().__init__(\"internal\", self.TEXTO_PUBLICO)",
     "        super().__init__(\"internal\", f\"{TABLA_DIMENSION}: {detalle}\")"),
    ("el 500 no deja el detalle en el log", APP,
     "            log.error(\"%s %s → %s: %s\", request.method, request.url.path,\n"
     "                      exc.status_code, exc)", "            pass"),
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
