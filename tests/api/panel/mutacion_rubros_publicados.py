"""Arnés de mutación de la lista editable de rubros publicados.

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en su
archivo; si no, se reporta «no aplicado» y el arnés falla. Restaura siempre
el archivo. Sin red.

Uso: PYTHONPATH=. python tests/api/panel/mutacion_rubros_publicados.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
PUB, STO, CAC, APP, MAIN = (P + n for n in ("publicados.py", "store.py", "cache.py", "app.py",
                                             "__main__.py"))
PRUEBAS = ["tests/api/panel/test_rubros_publicados_dinamicos.py"]

MUTANTES = [
    ("L1 la copia no vence", PUB,
     "            if self._copia is not None and self._reloj() - self._desde < self._segundos:\n",
     "            if self._copia is not None:\n"),
    ("L2 sin copia y sin Firestore, error", PUB,
     "                if self._copia is None:\n                    self._copia = self._de_semilla()\n",
     "                if self._copia is None:\n                    raise\n"),
    ("L3 tras una falla se reintenta en cada petición", PUB,
     "                self._desde = self._reloj()\n                return self._copia\n",
     "                return self._copia\n"),
    ("L4 sin documento no se publica nada", PUB,
     "nueva = self._de_semilla() if datos is None else",
     "nueva = Publicacion((), 0) if datos is None else"),
    ("L5 la versión no se lee", PUB,
     '                           int(datos.get("version") or 0))', "                           0)"),
    ("L6 orden por id y no por nombre", PUB,
     'return tuple(sorted(set(ids), key=lambda i: (nombre(i) or "", i)))',
     "return tuple(sorted(set(ids)))"),
    ("L7 un id sin nombre se descarta", PUB,
     "        return Publicacion(en_orden_de_la_grilla(ids, self._nombre),",
     "        return Publicacion(en_orden_de_la_grilla([i for i in ids if i not in sin_nombre], "
     "self._nombre),"),
    ("L8 una versión que no sube se ignora", PUB,
     "            self._copia = nueva\n            self._desde = self._reloj()\n",
     "            if self._copia is None or nueva.version > self._copia.version:\n"
     "                self._copia = nueva\n            self._desde = self._reloj()\n"),
    ("S1 el store ignora la lista", STO,
     "        if self._lista is None:\n            return self._listadas_fijas\n"
     "        return self._lista.vigente().ids\n",
     "        return self._listadas_fijas\n"),
    ("S2 la versión siempre 0", STO,
     "        return 0 if self._lista is None else self._lista.vigente().version\n",
     "        return 0\n"),
    ("C1 la versión no va en la clave de la caché", CAC,
     '"categorias_publicadas", "publicacion_version")', '"categorias_publicadas")'),
    ("A1 la app fija la lista al construirse", APP,
     '    def _orden_de_lista() -> tuple[str, ...] | None:\n'
     '        return getattr(store, "categorias_listadas", None)\n',
     '    _FIJA = getattr(store, "categorias_listadas", None)\n\n'
     '    def _orden_de_lista() -> tuple[str, ...] | None:\n        return _FIJA\n'),
    ("A2 la app fija lo publicado al construirse", APP,
     '    def _publicadas() -> frozenset | None:\n'
     '        crudas = getattr(store, "categorias_publicadas", None)\n',
     '    _CRUDAS = getattr(store, "categorias_publicadas", None)\n\n'
     '    def _publicadas() -> frozenset | None:\n        crudas = _CRUDAS\n'),
    ("A3 el universo no se entera de la publicación", APP,
     "        if valor[2] != _publicacion_de(self._store):\n", "        if False:\n"),
    ("M1 los hosts con login también leen la lista", MAIN,
     "    internos = _stores(cli, pin, None)\n",
     "    internos = _stores(cli, pin, None, lista=lista)\n"),
    ("M2 el sitio público no lee la lista", MAIN,
     "    publicos = _stores(cli, pin, store_mod.CATEGORIAS_LISTADAS, lista=lista)\n",
     "    publicos = _stores(cli, pin, store_mod.CATEGORIAS_LISTADAS)\n"),
    ("M3 la recomendación sin la lista", MAIN,
     "    store_rec = store_de_recomendacion(cli, store, lista=lista,\n",
     "    store_rec = store_de_recomendacion(cli, store, lista=None,\n"),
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
