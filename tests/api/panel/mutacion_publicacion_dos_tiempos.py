"""Arnés de mutación de «Pasar a producción» en dos tiempos (panel interno).

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en su
archivo; si no, se reporta «no aplicado» y el arnés falla. Restaura siempre el
archivo. Los de Python corren los tests del servidor; los del modal (JS),
también el test en Chrome (`PANEL_INTERNO_NAV=exigir`).

Uso: PYTHONPATH=. python tests/api/panel/mutacion_publicacion_dos_tiempos.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CAND = "segunlaia/api/panel/candidatos.py"
STORE = "segunlaia/api/panel/store.py"
APP = "segunlaia/api/panel/app.py"
JS = "segunlaia/api/panel/static/rubros.js"
SERVIDOR = ["tests/api/panel/test_publicacion_dos_tiempos.py", "tests/api/panel/test_candidatos_admin.py"]
NAVEGADOR = ["tests/api/panel/test_candidatos_admin_navegador.py"]

MUTANTES = [
    ("D1 dos trámites a la vez", CAND,
     "            if self.viva() is not None:\n                raise HayUnaEnCurso()\n        except HayUnaEnCurso:",
     "            pass\n        except HayUnaEnCurso:", SERVIDOR),
    ("D2 la solicitud nace en otro estado", CAND,
     '"estado": SECO_PEDIDO,\n                         "accion": PUBLICAR,',
     '"estado": CONFIRMADA,\n                         "accion": PUBLICAR,', SERVIDOR),
    ("D3 se confirma sin mirar la huella", CAND,
     '            if not huella or huella != plan.get("huella"):\n', "            if False:\n", SERVIDOR),
    ("D4 se confirma un plan con cortes", CAND,
     '            if d.get("estado") != SECO_LISTO or plan.get("listo") is not True:\n',
     '            if d.get("estado") != SECO_LISTO:\n', SERVIDOR),
    ("D5 se confirma antes de la revisión", CAND,
     '            if d.get("estado") != SECO_LISTO or plan.get("listo") is not True:\n',
     '            if plan.get("listo") is not True and d.get("estado") == SECO_LISTO:\n', SERVIDOR),
    ("D7 se quita lo que no está publicado", CAND,
     "        if category_id not in set(self._publicados()):\n", "        if False:\n", SERVIDOR),
    ("D8 seguir sin Administración", CAND,
     "    def ver_solicitud(sid: str, user: dict = Depends(require_user)) -> dict:\n        admin_o_403(user)\n",
     "    def ver_solicitud(sid: str, user: dict = Depends(require_user)) -> dict:\n", SERVIDOR),
    ("D9 confirmar sin Administración", CAND,
     "                  user: dict = Depends(require_user)) -> dict:\n        por = admin_o_403(user)\n"
     "        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get(\"huella\"), str):",
     "                  user: dict = Depends(require_user)) -> dict:\n        por = normalizar_correo(user.get(\"email\"))\n"
     "        if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get(\"huella\"), str):", SERVIDOR),
    ("D10 la vista lleva el plan entero", CAND,
     '        "plan": None if plan is None else {\n            "listo": plan.get("listo") is True,',
     '        "plan": None if plan is None else {**plan,\n            "listo": plan.get("listo") is True,', SERVIDOR),
    ("D11 la solicitud viva para todos", CAND,
     '            "solicitud_viva": viva_o_none() if admin else None,',
     '            "solicitud_viva": viva_o_none(),', SERVIDOR),
    ("D12 «publicado» vuelve a ser la constante", APP,
     "                marca = store_mod.publicacion_de(c[\"category_id\"], vigentes, publicados)",
     "                marca = store_mod.publicacion_de(c[\"category_id\"], vigentes)", SERVIDOR),
    ("D13 la copia del promotor no se lee", CAND,
     "                      publicados=produccion.ids)",
     "                      publicados=lambda: store_mod.CATEGORIAS_LISTADAS)", SERVIDOR),
    ("D14 Firestore caído sin copia deja la lista vacía", CAND,
     "                if self._copia is not None:\n                    return self._copia[1]\n"
     "                return tuple(sorted(set(self._semilla())))",
     "                if self._copia is not None:\n                    return self._copia[1]\n"
     "                return ()", SERVIDOR),
    ("D15 publicacion_de ignora la copia", STORE,
     "    if category_id in (CATEGORIAS_LISTADAS if publicados is None else publicados):",
     "    if category_id in CATEGORIAS_LISTADAS:", SERVIDOR),
    ("D16 despublicar nace sin confirmar", CAND,
     '"estado": CONFIRMADA,\n                     "accion": DESPUBLICAR,',
     '"estado": SECO_PEDIDO,\n                     "accion": DESPUBLICAR,', SERVIDOR),
    ("D17 se confirma con otros candidatos", CAND,
     '            if (d.get("accion") or PUBLICAR) == PUBLICAR and sorted(d.get("rubros") or []) != candidatos_hoy:\n',
     "            if False:\n", SERVIDOR),
    ("D18 sin latido igual se pide", CAND,
     "        if not self.promotor_activo():\n            raise PromotorInactivo()\n        try:\n            if self.viva()",
     "        try:\n            if self.viva()", SERVIDOR),
    ("D19 sin latido igual se despublica", CAND,
     "        if not self.promotor_activo():\n            raise PromotorInactivo()\n        if category_id not in",
     "        if category_id not in", SERVIDOR),
    ("D20 el latido no vence", CAND,
     "        return _dt.timedelta(0) <= edad < _dt.timedelta(minutes=MINUTOS_DE_LATIDO)",
     "        return True", SERVIDOR),
    ("D21 un latido del futuro vale", CAND,
     "        return _dt.timedelta(0) <= edad < _dt.timedelta(minutes=MINUTOS_DE_LATIDO)",
     "        return edad < _dt.timedelta(minutes=MINUTOS_DE_LATIDO)", SERVIDOR),
    ("D22 se descarta lo que el promotor ya tomó", CAND,
     "            if d.get(\"estado\") not in DESCARTABLES:\n", "            if False:\n", SERVIDOR),
    ("D23 una despublicación sin tomar no se puede descartar", CAND,
     "DESCARTABLES = (SECO_PEDIDO, SECO_LISTO, CONFIRMADA)", "DESCARTABLES = (SECO_PEDIDO, SECO_LISTO)",
     SERVIDOR),
    ("D24 promotor_activo para cualquiera", CAND,
     '            "promotor_activo": bool(admin and candidatos is not None',
     '            "promotor_activo": bool(candidatos is not None', SERVIDOR),
    # La pantalla (Chrome)
    ("J1 confirmar no manda la huella", JS,
     "            s = await admin.confirmar(pub.sid, (pub.plan || {}).huella);",
     "            s = await admin.confirmar(pub.sid, \"\");", SERVIDOR + NAVEGADOR),
    ("J2 el botón no vuelve a preguntar", JS,
     "        try { alLlegar(await admin.ver(sid)); }", "        try { /* nada */ }", SERVIDOR + NAVEGADOR),
    ("J3 la advertencia muestra los ceros", JS,
     "        if (n > 0) res.append(", "        if (n >= 0) res.append(", SERVIDOR + NAVEGADOR),
    ("J4 la tarjeta publicada no ofrece despublicar", JS,
     "      } else if (editable && activo) {\n        /* Un rubro publicado",
     "      } else if (false) {\n        /* Un rubro publicado", SERVIDOR + NAVEGADOR),
    ("J5 listo sin mirar si cambiaron los candidatos", JS,
     "        if (plan.listo && mismos(s.rubros, idsCandidatos())) {",
     "        if (plan.listo) {", SERVIDOR + NAVEGADOR),
    ("J6 preparando no deshabilita el botón", JS,
     '        aProduccion.replaceChildren(cargando(), "Preparando…");\n        aProduccion.disabled = true;',
     '        aProduccion.replaceChildren(cargando(), "Preparando…");\n        aProduccion.disabled = false;',
     SERVIDOR + NAVEGADOR),
    ("J7 listo sin el verde", JS,
     '      aProduccion.classList.toggle("cg-listo", pub.fase === "listo");',
     '      aProduccion.classList.toggle("cg-listo", false);', SERVIDOR + NAVEGADOR),
    ("J8 la advertencia de despublicar se salta", JS,
     "          confirmarDespublicar(f, chip);", "          admin.despublicar(f.c.category_id);",
     SERVIDOR + NAVEGADOR),
    ("J9 sin latido igual se ofrece el botón", JS,
     '      if (!activo) {\n        aProduccion.replaceChildren("Pasar a producción no está disponible todavía");',
     '      if (false) {\n        aProduccion.replaceChildren("Pasar a producción no está disponible todavía");',
     SERVIDOR + NAVEGADOR),
    ("J10 sin latido igual se ofrece despublicar", JS,
     "      } else if (editable && activo) {", "      } else if (editable) {", SERVIDOR + NAVEGADOR),
    ("J11 la pantalla espera para siempre", JS,
     "        if (Date.now() - desde > TOPE) { alAgotar(); return; }\n", "", SERVIDOR + NAVEGADOR),
    ("J12 rendirse no descarta", JS,
     "      if (pub.sid) admin.descartar(pub.sid).catch(() => {});\n      aInicial(NO_RESPONDIO, true);",
     "      aInicial(NO_RESPONDIO, true);", SERVIDOR + NAVEGADOR),
]


def main() -> int:
    vivos, no_aplicados = [], []
    env = {**os.environ, "PANEL_INTERNO_NAV": "exigir"}
    for nombre, ruta, viejo, nuevo, pruebas in MUTANTES:
        archivo = RAIZ / ruta
        original = archivo.read_text()
        if original.count(viejo) != 1:
            no_aplicados.append(nombre)
            print(f"NO APLICADO  {nombre} (aparece {original.count(viejo)} veces)")
            continue
        try:
            archivo.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", *pruebas], cwd=RAIZ, env=env,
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
