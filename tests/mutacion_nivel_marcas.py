"""Arnés de mutación de NIVEL / MARCAS_INCLUIDAS (captura en dos pasos).

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en su
archivo; si no aparece así, se reporta «no aplicado» y el arnés falla (un
mutante no aplicado no es un sobreviviente). Restaura siempre el archivo.

Uso: python tests/mutacion_nivel_marcas.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
JOB = "segunlaia/alpha_job.py"
PRUEBAS = ["tests/test_alpha_nivel_marcas.py"]

MUTANTES = [
    ("N1 nivel inválido se acepta", JOB,
     "    if nivel not in NIVELES_VALIDOS:\n        raise SystemExit(",
     "    if False:\n        raise SystemExit("),
    ("N2 nivel sin normalizar", JOB,
     'nivel = (valor or "").strip().lower() or "todo"',
     'nivel = (valor or "todo")'),
    ("N3 rubro deja pasar marcas", JOB,
     "        if level is not None and tarea.level != level:\n            return False",
     "        if False:\n            return False"),
    ("N4 rubro y marca invertidos", JOB,
     '_LEVEL_DE_NIVEL = {"rubro": "category", "marca": "brand"}',
     '_LEVEL_DE_NIVEL = {"rubro": "brand", "marca": "category"}'),
    ("M1 el filtro de marcas no filtra", JOB,
     "            return tarea.brand_id in self.marcas", "            return True"),
    ("M2 el filtro de marcas toca las de rubro", JOB,
     '        if self.marcas is not None and tarea.level == "brand":',
     "        if self.marcas is not None:"),
    ("M3 lista vacía = sin filtro", JOB,
     "    if not ids:\n        raise SystemExit(", "    if not ids:\n        return None\n        raise SystemExit("),
    ("M4 id desconocido se acepta", JOB,
     "    if desconocidas:\n        raise SystemExit(", "    if False:\n        raise SystemExit("),
    ("M5 comentarios como ids", JOB,
     'for linea in texto.splitlines() if not linea.strip().startswith("#")',
     "for linea in texto.splitlines()"),
    ("M6 gs:// leído como ruta local", JOB,
     '    if crudo.startswith("gs://"):', '    if False:'),
    ("M7 ruta inexistente leída como id", JOB,
     "        if not ruta.is_file():\n            raise SystemExit(",
     "        if False:\n            raise SystemExit("),
    ("M8 MARCAS con NIVEL=rubro se acepta", JOB,
     '    if marcas is not None and nivel == "rubro":', '    if False:'),
    ("M9 variable ausente = vacía", JOB,
     '    if "MARCAS_INCLUIDAS" not in env:\n        return None',
     '    if not env.get("MARCAS_INCLUIDAS"):\n        return None'),
    ("A1 main no aplica el alcance", JOB,
     "    if alcance.activo:\n        con_busqueda = [t for t in con_busqueda if alcance.admite(t)]",
     "    if False:\n        con_busqueda = [t for t in con_busqueda if alcance.admite(t)]"),
    ("A2 sin aviso de marcas sin tareas", JOB,
     "            marcas_sin_tareas = sorted(alcance.marcas - con_tareas)",
     "            marcas_sin_tareas = []"),
    ("A3 sin escribir con alcance exige el universo", JOB,
     "    elif (etapa.activa or alcance.activo or cortes_por_cuota",
     "    elif (etapa.activa or cortes_por_cuota"),
    ("E1 la estimación ignora lo capturado", JOB,
     "        [t for t in despachables if t.response_id not in ya_capturadas],",
     "        list(despachables),"),
    ("E2 la estimación mira el universo", JOB,
     "        [t for t in despachables if t.response_id not in ya_capturadas],",
     "        [t for t in tasks if t.response_id not in ya_capturadas],"),
    ("E3 la estimación sin tarifa", JOB,
     '"costo_usd": costo_por_llamada(plataforma, metodo) * n if n else 0.0}',
     '"costo_usd": float(n)}'),
]


def main() -> int:
    vivos, no_aplicados = [], []
    for nombre, ruta, viejo, nuevo in MUTANTES:
        archivo = RAIZ / ruta
        original = archivo.read_text()
        if original.count(viejo) != 1:
            no_aplicados.append(nombre)
            print(f"NO APLICADO  {nombre} (aparece {original.count(viejo)} veces)")
            continue
        try:
            archivo.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", *PRUEBAS], cwd=RAIZ,
                               capture_output=True, text=True)
        finally:
            archivo.write_text(original)
        muerto = r.returncode != 0
        print(f"{'muerto' if muerto else 'VIVO  '}  {nombre}", flush=True)
        if not muerto:
            vivos.append(nombre)
    print(f"{len(MUTANTES) - len(vivos) - len(no_aplicados)}/{len(MUTANTES)} muertos")
    return 1 if vivos or no_aplicados else 0


if __name__ == "__main__":
    sys.exit(main())
