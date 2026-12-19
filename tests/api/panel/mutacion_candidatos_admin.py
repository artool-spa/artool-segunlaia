"""Mutación de los candidatos editables por Administración (`candidatos.py`,
la grilla de `rubros.js` y su enganche en `app.js`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_candidatos_admin.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_candidatos_admin.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_candidatos_admin.py --seco

Aplica cada mutante sobre el archivo real, corre los tests de abajo y restaura
el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un mutante
cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida. Lanza
Chrome (el test de navegador, con `PANEL_INTERNO_NAV=exigir`): el arnés lo
cierra al terminar cada corrida. Modifica el árbol: no correr en un checkout
compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
CAND, APP, STORE = P + "candidatos.py", P + "app.py", P + "store.py"
RUBROS, APPJS, CSS = P + "static/rubros.js", P + "static/app.js", P + "static/rubros.css"
TESTS = ["tests/api/panel/test_candidatos_admin.py",
         "tests/api/panel/test_candidatos_admin_navegador.py",
         "tests/api/panel/test_rubros_marcados.py"]

MUTANTES = [
    # ── Quién ──
    ("admin: no exige el dominio", CAND,
     "    if resolutor is None or not es_del_dominio(claims):",
     "    if resolutor is None:"),
    ("admin: no mira el rol", CAND,
     '        return ROL_ADMIN in resolutor.roles_de(claims.get("email"))',
     "        return True"),
    ("ruta de marcar: sin guarda", CAND,
     '        por = admin_o_403(user)\n        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("candidato")',
     '        por = normalizar_correo(user.get("email"))\n        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("candidato")'),
    ("ruta de solicitar: sin guarda", CAND,
     "        por = admin_o_403(user)\n        if candidatos is None:\n"
     '            raise ApiError("internal", MSG_NO_SE_GUARDO)\n        try:\n            solicitud',
     '        por = normalizar_correo(user.get("email"))\n        if candidatos is None:\n'
     '            raise ApiError("internal", MSG_NO_SE_GUARDO)\n        try:\n            solicitud'),
    # ── Qué ──
    ("ruta: no rechaza un publicado", CAND,
     '        if quiere and category_id in set(publicados()):\n'
     '            raise ApiError("invalid_request", MSG_PUBLICADO)\n', ""),
    ("almacén: no rechaza un publicado", CAND,
     "        if candidato and category_id in set(self._publicados()):\n"
     "            raise RubroPublicado(category_id)\n", ""),
    ("ruta: no exige que el rubro exista", CAND,
     "        if not tiene_categoria(category_id):\n"
     '            raise ApiError("not_found", MSG_NO_EXISTE)\n', ""),
    ("ruta: acepta un candidato que no es booleano", CAND,
     'not isinstance(cuerpo.get("candidato"), bool)',
     '"candidato" not in cuerpo'),
    ("lista: no saca los publicados", CAND,
     "if isinstance(i, str) and i and i not in fuera}",
     "if isinstance(i, str) and i}"),
    # ── Persistencia, siembra y respaldo ──
    ("siembra: sin documento la lista es vacía", CAND,
     "        base = self._semilla() if datos is None else",
     "        base = () if datos is None else"),
    ("respaldo: sin copia y sin Firestore, lista vacía", CAND,
     '                return {"ids": _limpia(self._semilla(), self._publicados()),\n'
     '                        "ultima_solicitud": None}',
     '                return {"ids": (), "ultima_solicitud": None}'),
    ("respaldo: no usa la copia vieja", CAND,
     "                if copia is not None:\n                    return copia[1]\n", ""),
    ("copia: no vence", CAND,
     "self._reloj() - copia[0] < self._segundos:",
     'self._reloj() - copia[0] < float("inf"):'),
    ("historial: no se escribe", CAND,
     "            if nuevos != antes:\n                tx.set(historial.document()",
     "            if False:\n                tx.set(historial.document()"),
    ("documento: sin quién", CAND,
     '"actualizado_por": por, "actualizado_en": cuando',
     '"actualizado_en": cuando'),
    ("escritura: la copia en memoria no se actualiza", CAND,
     '        self._guardar_copia(leido)\n        return leido["ids"]',
     '        return leido["ids"]'),
    # ── Solicitud ──
    ("solicitud: sin candidatos igual se registra", CAND,
     "            if not ids:\n                raise SinCandidatos()\n", ""),
    ("solicitud: otro estado", CAND,
     '"estado": SECO_PEDIDO,\n                         "accion": PUBLICAR,',
     '"estado": "aprobada",\n                         "accion": PUBLICAR,'),
    ("solicitud: sin quién", CAND,
     '            solicitud = {"rubros": list(ids), "solicitado_por": por,',
     '            solicitud = {"rubros": list(ids), "solicitado_por": None,'),
    # ── Enganche en el servidor ──
    ("grilla: usa la constante y no la lista vigente", APP,
     "            vigentes = candidatos.vigentes() if candidatos is not None else None",
     "            vigentes = None"),
    ("rutas: también fuera del panel interno", APP,
     "    if modo_interno:\n        from segunlaia.api.panel import candidatos as candidatos_mod",
     "    if True:\n        from segunlaia.api.panel import candidatos as candidatos_mod"),
    ("marca: la lista vigente no se mira", STORE,
     "(CATEGORIAS_CANDIDATAS if candidatas is None else candidatas)",
     "CATEGORIAS_CANDIDATAS"),
    # ── Pantalla ──
    ("pantalla: botones sin Administración", RUBROS,
     "    const editable = interno() && !!admin;",
     "    const editable = interno();"),
    ("pantalla: botón en la tarjeta publicada", RUBROS,
     '      if (editable && c.publicacion !== "publicado") {',
     "      if (editable) {"),
    ("pantalla: elegir no muestra el botón", RUBROS,
     '        f.li.classList.toggle("marcada", f.c.category_id === marcada);\n', ""),
    ("resincronizar: solo la tarjeta tocada", RUBROS,
     "        sincronizar(r && r.candidatos);\n", ""),
    ("resincronizar: también toca lo publicado", RUBROS,
     '      if (f.c.publicacion === "publicado") return;\n', ""),
    ("resincronizar: el botón de la otra tarjeta no cambia", RUBROS,
     "      if (f.chip && !f.chip.disabled) textoDelChip(f, f.chip);\n", ""),
    ("soltar: Escape no suelta", RUBROS,
     "        if (e.key !== \"Escape\" || !raiz.isConnected) return;\n        soltar();\n",
     "        if (e.key !== \"Escape\" || !raiz.isConnected) return;\n"),
    ("soltar: tras Escape el botón sigue a la vista", RUBROS,
     '        lista.classList.add("cg-soltada");\n', ""),
    ("soltar: un clic fuera no suelta", RUBROS,
     '        if (!(e.target && e.target.closest && e.target.closest(".cg-item, dialog"))) soltar();',
     "        void e;"),
    ("soltar: el clic en su botón también suelta", RUBROS,
     'e.target.closest(".cg-item, dialog")', 'e.target.closest("dialog")'),
    ("soltar: el clic fuera entra al rubro", RUBROS,
     "    const soltar = () => { if (marcada !== null && raiz.isConnected) marcar(null); };",
     "    const soltar = () => { if (marcada !== null && raiz.isConnected) alElegir(marcada); };"),
    ("pantalla: la barra no se refresca tras marcar", RUBROS,
     "        refrescarBarra();\n      } catch", "      } catch"),
    ("pantalla: con cero candidatos el botón sigue activo", RUBROS,
     "      aProduccion.disabled = n === 0;", "      aProduccion.disabled = false;"),
    ("modal: se salta la confirmación", RUBROS,
     '        if (pub.fase === "listo") confirmarProduccion();',
     '        if (pub.fase === "listo") admin.confirmar(pub.sid, (pub.plan || {}).huella);'),
    ("modal: cancelar también pide", RUBROS,
     'cancelar.addEventListener("click", cerrar);',
     'cancelar.addEventListener("click", () => ok.click());'),
    ("pantalla: el quitar no limpia la tarjeta", RUBROS,
     "      else delete f.c.publicacion;\n", "\n"),
    ("app.js: no mira si puede editar", APPJS,
     "  if (!PUBLICACION || PUBLICACION.puede_editar !== true) return null;",
     "  if (!PUBLICACION) return null;"),
    ("css: el botón de la tarjeta siempre visible", CSS,
     "  display: none; position: absolute; top: -11px; right: 12px; z-index: 2;",
     "  display: inline-flex; position: absolute; top: -11px; right: 12px; z-index: 2;"),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_INTERNO_NAV": "exigir", "PANEL_INTERNO_CAPTURAS": "",
             "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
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
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} en rojo: "
                  f"{', '.join(sorted(t.split('::')[-1] for t in fallados))[:300]})")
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
