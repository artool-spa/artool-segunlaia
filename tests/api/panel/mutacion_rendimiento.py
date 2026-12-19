"""Mutación del rendimiento del panel: caché del store, cabeceras de los
estáticos, precalentado de logos y la portada en paralelo.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rendimiento.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rendimiento.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rendimiento.py --seco

Aplica cada mutante sobre el archivo real, corre los tests del frente y
restaura el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un
mutante cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida.
Modifica el árbol: no correr en un checkout compartido. En serie y en primer
plano.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
CACHE, LB, APP, MAIN, JS = (P + "cache.py", P + "logos_bucket.py", P + "app.py",
                            P + "__main__.py", P + "static/app.js")
TESTS = ["tests/api/panel/test_cache_del_store.py",
         "tests/api/panel/test_rendimiento_del_panel.py"]

_VIGENTE = "if hay is not None and ahora - hay[0] < self._segundos:"
_CLAVE = "clave = (self._pin(), nombre, a, tuple(sorted(k.items())))"
_SOLO_SI = "            vigente = v is not None and v == version_de_estatico(archivo)"
_PRECARGA = ('    if (ir && (ir.vista === "grilla" || ir.vista === "categoria")) '
             "precargarGrilla();")
_REVELAR = "    if (esta) revelarLogos(dorso);"

MUTANTES = [
    # ── la caché ──
    ("caché: nunca expira", CACHE, _VIGENTE, "if hay is not None:"),
    ("caché: siempre expira", CACHE, _VIGENTE, "if False:"),
    ("caché: la clave ignora el pin", CACHE, _CLAVE,
     "clave = (nombre, a, tuple(sorted(k.items())))"),
    ("caché: la clave ignora los argumentos", CACHE, _CLAVE,
     "clave = (self._pin(), nombre)"),
    ("caché: la clave ignora extractor y lista", CACHE,
     '_ATRIBUTOS_DEL_PIN = (\n    "extractor_version", "categorias_listadas",',
     "_ATRIBUTOS_DEL_PIN = ()"),
    ("caché: la huella no entra en el pin", CACHE,
     'huella = getattr(self._store, "huella", {}) or {}', "huella = {}"),
    ("caché: guarda el error", CACHE,
     "            vuelo.error = exc\n            with self._candado:\n",
     "            vuelo.error = exc\n            with self._candado:\n"
     "                self._guardado[clave] = (self._reloj(), None)\n"),
    ("caché: sin consulta única en vuelo", CACHE,
     "            vuelo = self._en_vuelo.get(clave)\n"
     "            soy_quien_consulta = vuelo is None",
     "            vuelo = None\n            soy_quien_consulta = True"),
    ("caché: el que espera no recibe el error", CACHE,
     "            if vuelo.error is not None:\n                raise vuelo.error",
     "            if vuelo.error is not None:\n                return None"),
    ("caché: sin tope de entradas", CACHE,
     "            while len(self._guardado) > self._maximo:", "            while False:"),
    ("caché: el tope saca la más nueva", CACHE,
     "self._guardado.popitem(last=False)", "self._guardado.popitem(last=True)"),
    ("caché: un acierto no renueva el uso", CACHE,
     "                self._guardado.move_to_end(clave)\n", ""),
    ("caché: entrega lo guardado en el acierto", CACHE,
     "                return copy.deepcopy(hay[1])", "                return hay[1]"),
    ("caché: entrega lo guardado en la primera", CACHE,
     "        vuelo.listo.set()\n        return copy.deepcopy(valor)",
     "        vuelo.listo.set()\n        return valor"),
    ("caché: el ranking no se guarda", CACHE,
     '    "ranking", "categorias", "marca",', '    "categorias", "marca",'),
    ("caché: la validación no se guarda", CACHE,
     '    "validar_escenario", "validar_invariante_de_menciones",\n', ""),
    ("caché: el TTL por defecto es otro", CACHE,
     "SEGUNDOS_DE_CACHE = 300.0", "SEGUNDOS_DE_CACHE = 5.0"),
    ("caché: un valor negativo del entorno se acepta", CACHE,
     "    return valor if valor >= 0 else SEGUNDOS_DE_CACHE", "    return valor"),
    ("caché: cero segundos no la apaga", CACHE,
     "if nombre in METODOS_EN_CACHE and self._segundos > 0:",
     "if nombre in METODOS_EN_CACHE:"),
    ("arranque: no envuelve el store", MAIN,
     "cache_mod.PanelStoreEnCache(x, segundos=segundos) if x is not None else None",
     "x"),
    ("arranque: no lee los segundos del entorno", MAIN,
     "    segundos = cache_mod.segundos_del_entorno(os.environ)",
     "    segundos = cache_mod.SEGUNDOS_DE_CACHE"),
    # ── cabeceras de los estáticos ──
    ("estáticos: la entrada se guarda un año", APP,
     'headers={"Cache-Control": "no-cache"})',
     'headers={"Cache-Control": "public, max-age=31536000"})'),
    ("estáticos: la entrada no declara caché", APP,
     '            return HTMLResponse(index_renderizado(),\n'
     '                                headers={"Cache-Control": "no-cache"})',
     "            return HTMLResponse(index_renderizado())"),
    ("estáticos: con versión no es inmutable", APP,
     '"public, max-age=31536000, immutable" if vigente\n                else "no-cache")})',
     '"no-cache" if vigente\n                else "no-cache")})'),
    ("estáticos: sin versión también es inmutable", APP, _SOLO_SI,
     "            vigente = True"),
    ("estáticos: cualquier versión vale", APP, _SOLO_SI,
     "            vigente = v is not None"),
    ("estáticos: la entrada no lleva versión", APP,
     "    for archivo in ARCHIVOS_VERSIONADOS:", "    for archivo in ():"),
    ("estáticos: no se versionan los estilos", APP,
     'ARCHIVOS_VERSIONADOS = ("app.js", "styles.css")',
     'ARCHIVOS_VERSIONADOS = ("app.js",)'),
    ("estáticos: la versión no es del contenido", APP,
     "        huella = hashlib.sha256(ruta.read_bytes()).hexdigest()[:12]",
     '        huella = "000000000000"'),
    ("estáticos: la versión no se recalcula al cambiar", APP,
     "        if hay and hay[0] == marca:", "        if hay:"),
    # ── precalentado ──
    ("precalentado: no baja ningún logo", LB,
     "                guardados = sum(1 for r in pool.map(self.bytes, nombres)\n"
     "                                if r is not None)",
     "                guardados = 0"),
    ("precalentado: un fallo se propaga", LB,
     "        except Exception as exc:  # noqa: BLE001 - es una optimización",
     "        except ZeroDivisionError as exc:  # noqa: BLE001 - es una optimización"),
    ("precalentado: corre en el hilo del llamador", LB,
     "        hilo.start()\n        return hilo", "        hilo.run()\n        return hilo"),
    ("arranque: no lanza el precalentado", MAIN,
     "        lector.precalentar_en_segundo_plano()\n", ""),
    ("arranque: precalienta de forma bloqueante", MAIN,
     "        lector.precalentar_en_segundo_plano()", "        lector.precalentar()"),
    # ── la pantalla ──
    ("pantalla: la grilla no se precarga", JS, _PRECARGA, ""),
    ("pantalla: la grilla se precarga siempre", JS, _PRECARGA,
     "    precargarGrilla();"),
    ("pantalla: la grilla previa no se usa", JS,
     "  const previa = GRILLA_PREVIA;\n  GRILLA_PREVIA = null;\n  if (previa) {",
     "  const previa = null;\n  if (previa) {"),
    ("pantalla: la grilla previa fallida no se reintenta", JS,
     '    if (d) return d;\n  }\n  return pedir("/api/grilla");',
     '    return d;\n  }\n  return pedir("/api/grilla");'),
    ("pantalla: los logos del dorso no se difieren", JS,
     "  DIFERIR_LOGOS = true;\n  try {", "  DIFERIR_LOGOS = false;\n  try {"),
    ("pantalla: los logos del frente se difieren", JS,
     "    if (DIFERIR_LOGOS) img.dataset.src = direccion;",
     "    if (true) img.dataset.src = direccion;"),
    ("pantalla: dar vuelta la tarjeta no revela los logos", JS, _REVELAR, ""),
    ("pantalla: se revelan los de todas las tarjetas", JS, _REVELAR,
     "    revelarLogos(dorso);"),
    ("pantalla: revelar no pone la dirección", JS,
     "    img.src = img.dataset.src;\n", ""),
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
