"""Mutación de las fotos de las fichas de lugar (`fotos_lugares.py`), su
cableado y `scripts/place_id_lugares.py`.

Uso: python tests/api/panel/mutacion_fotos_lugares.py [--solo N]
(muta en sitio y revierte siempre el archivo). Un mutante, un cambio. Cada
uno debe ser matado por al menos un test; imprime el primer test que lo mata.
Si alguno sobrevive o no aplica, sale 1. Modifica el árbol: correr solo en
un worktree propio y con todo commiteado.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
TESTS = ["tests/api/panel/test_fotos_lugares.py", "tests/scripts/test_place_id_lugares.py"]
F = "segunlaia/api/panel/fotos_lugares.py"
V = "segunlaia/api/panel/vista_ai_mode.py"
A = "segunlaia/api/panel/app.py"
P = "scripts/place_id_lugares.py"
J = "segunlaia/api/panel/static/respuestas.js"

MUTANTES = [
    # El tope
    ("T1 la foto se pide sin reservar", F,
     "        if not self.contador.reservar(mes, self.precio, self.tope):",
     "        if False:"),
    ("T2 el borde del tope no admite la última foto", F,
     "    return gastado + monto <= tope", "    return gastado + monto < tope"),
    ("T3 la reserva no suma", F,
     "            self.por_mes[mes] = actual + monto", "            self.por_mes[mes] = actual"),
    ("T4 un error de Google no se devuelve", F,
     "            self.contador.devolver(mes, self.precio)", "            pass"),
    ("T5 un tope ilegible abre las fotos", F,
     "        return 0.0\n    return v", "        return TOPE_POR_OMISION_USD\n    return v"),
    ("T6 el mes en UTC", F,
     "_PACIFICO = timezone(timedelta(hours=-8))", "_PACIFICO = timezone.utc"),
    ("T7 mostrable ignora el tope", F,
     "        return not self._agotado_en(mes_de_facturacion(self.reloj()))",
     "        return True"),
    ("T8 mostrable ignora el place_id", F,
     "        if self.mapa.place_id(cid) is None:\n            return False\n        return not",
     "        if False:\n            return False\n        return not"),
    ("T9 un fallo del mapa se recuerda una hora", F,
     "                    self._vence = self.reloj() + self.ttl_fallo",
     "                    self._vence = self.reloj() + self.ttl"),
    # La petición
    ("G1 la máscara pide más campos (SKU pagado)", F,
     'headers=self._cabeceras("photos")', 'headers=self._cabeceras("photos,displayName")'),
    ("G2 la llave viaja en la URL", F,
     'params={"maxWidthPx": LADO_PX,', 'params={"key": self._llave, "maxWidthPx": LADO_PX,'),
    ("G3 la foto se pide con redirección", F,
     '"skipHttpRedirect": "true"', '"skipHttpRedirect": "false"'),
    ("G4 sin autores", F,
     '                autores.append({"nombre": a["displayName"], "uri": _https(a.get("uri"))})',
     "                pass"),
    ("G5 sin enlace a Maps", F,
     '"maps_uri": _https(f.get("googleMapsUri"))', '"maps_uri": None'),
    ("G6 sin validar el data_cid", F,
     "        if not data_cid_valido(cid):\n            return None\n        pid",
     "        if False:\n            return None\n        pid"),
    ("G7 un detalle fallido sigue a la foto", F,
     "        if not fotos:\n            return None", "        if False:\n            return None"),
    # La ficha
    ("V1 el hueco sin su lugar", V,
     'data-lugar="{_esc(cid)}"', 'data-lugar=""'),
    ("V2 un fallo al preguntar rompe la ficha", V,
     "    except Exception:  # noqa: BLE001 - sin foto, la ficha de siempre",
     "    except ZeroDivisionError:"),
    ("V3 el hueco en toda ficha", V,
     "    if _hay_foto(p, cid):", "    if cid:"),
    # El cableado
    ("A1 la ruta no pasa con_foto", A,
     "                    r, fotos.mostrable if fotos is not None else None)",
     "                    r, None)"),
    ("A2 la ruta de la foto sin no-store", A,
     '                            headers={"Cache-Control": "no-store"})',
     "                            headers={})"),
    ("A3 la ruta de la foto fuera de la puerta", A,
     '    @api.get("/foto-lugar/{data_cid}")', '    @app.get("/api/foto-lugar/{data_cid}")'),
    # La pantalla
    ("J1 la foto no es perezosa", J, '  img.loading = "lazy";\n', ""),
    ("J2 sin atribución a Google Maps", J,
     '      enlaceExterno("Google Maps", foto.maps_uri)]);', "      null]);"),
    # El script
    ("P1 consultar en seco gasta", P,
     "    if not ejecutar:\n        print(\"--seco: no se consultó",
     "    if False:\n        print(\"--seco: no se consultó"),
    ("P2 se paga lo que ya está en el YAML", P,
     "    return [c for c in cids if c not in conocidos and not",
     "    return [c for c in cids if not"),
    ("P3 el YAML no entra en la carga", P,
     "        if c in conocidos:\n            out.append", "        if False:\n            out.append"),
]


def main() -> int:
    solo = None
    if "--solo" in sys.argv:
        solo = sys.argv[sys.argv.index("--solo") + 1]
    vivos = []
    for nombre, rel, a, b in MUTANTES:
        if solo and not nombre.startswith(solo + " "):
            continue
        ruta = RAIZ / rel
        original = ruta.read_text(encoding="utf-8")
        if original.count(a) != 1:
            print(f"NO APLICA {nombre}: el original aparece {original.count(a)} veces")
            vivos.append(nombre)
            continue
        try:
            ruta.write_text(original.replace(a, b), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x",
                                "-p", "no:cacheprovider", *TESTS],
                               cwd=RAIZ, capture_output=True, text=True)
        finally:
            ruta.write_text(original, encoding="utf-8")
        if r.returncode != 0:
            m = re.search(r"^(?:FAILED|ERROR) (\S+)", r.stdout, re.M)
            print(f"MATADO  {nombre}  ← {m.group(1) if m else r.stdout[-200:]}")
        else:
            print(f"VIVO    {nombre}")
            vivos.append(nombre)
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
