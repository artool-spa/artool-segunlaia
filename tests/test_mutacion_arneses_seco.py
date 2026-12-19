"""Los arneses de mutación respetan `--seco` (estático: no importa ni ejecuta ninguno).

`mutacion_animaciones.py` tenía `--contar` como único modo de solo lectura e
ignoraba `--seco`: quien lo pasaba lanzaba Chromium y mutaba `app.js`. Hay dos
reglas, ambas leídas del código fuente:

1. un arnés con modo de solo lectura (`--contar` o `--seco`) lo acepta con los
   dos nombres;
2. en ese modo retorna ANTES de la primera línea con efecto (correr pytest,
   escribir archivos) de `main()`.

Los arneses de estilo script (sin `main()`) y los que no tienen modo de solo
lectura quedan fuera: ver el reporte de la rama.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
EFECTOS = re.compile(r"(_correr\(|subprocess\.|\.write_text\(|\.write_bytes\(|shutil\.|os\.replace)")
SECO = re.compile(r'"--(seco|contar)"\s+in\s+argv')


def _arneses():
    salida = subprocess.run(["git", "ls-files", "tests/**/mutacion_*.py", "tests/mutacion_*.py"],
                            cwd=RAIZ, capture_output=True, text=True, check=True).stdout
    return sorted({Path(r) for r in salida.split()})


def _con_modo_seco():
    """(ruta, líneas, línea del chequeo de solo lectura, línea de `def main`)."""
    for ruta in _arneses():
        lineas = (RAIZ / ruta).read_text(encoding="utf-8").split("\n")
        main = next((i for i, l in enumerate(lineas, 1) if l.startswith("def main")), None)
        chequeo = next((i for i, l in enumerate(lineas, 1)
                        if main and i > main and SECO.search(l)), None)
        if chequeo:
            yield ruta, lineas, chequeo, main


def test_hay_arneses_con_modo_de_solo_lectura():
    assert len(list(_con_modo_seco())) >= 20, "el análisis no encuentra los arneses: revisar el patrón"


def test_los_arneses_de_solo_lectura_aceptan_seco_y_contar():
    mal = [str(r) for r, lineas, i, _ in _con_modo_seco()
           if not ('"--seco" in argv' in lineas[i - 1] and '"--contar" in argv' in lineas[i - 1])
           and '"--contar" in argv' in lineas[i - 1]]
    assert not mal, f"aceptan --contar pero ignoran --seco (lanzarían el navegador): {mal}"


def test_el_modo_de_solo_lectura_retorna_antes_de_cualquier_efecto():
    mal = []
    for ruta, lineas, chequeo, main in _con_modo_seco():
        efectos = [i for i, l in enumerate(lineas, 1)
                   if i > main and EFECTOS.search(l) and not l.lstrip().startswith("#")]
        if not efectos:
            continue
        primero = efectos[0]
        retorna = any("return" in lineas[j - 1] for j in range(chequeo, primero))
        if not (chequeo < primero and retorna):
            mal.append(f"{ruta}: chequeo en la línea {chequeo}, primer efecto en la {primero}")
    assert not mal, "el solo-lectura toca algo antes de retornar:\n" + "\n".join(mal)
