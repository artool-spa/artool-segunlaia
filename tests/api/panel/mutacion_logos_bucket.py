"""Mutación de los logos del bucket (orden bucket → repositorio → monograma).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_bucket.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_bucket.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_bucket.py --seco

Aplica cada mutante sobre el archivo real, corre `test_logos_bucket.py` y
restaura el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un
mutante cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida.
Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
LB, LOGOS, APP, MAIN = (P + "logos_bucket.py", P + "logos.py", P + "app.py",
                        P + "__main__.py")
TESTS = ["tests/api/panel/test_logos_bucket.py",
         "tests/api/panel/test_rendimiento_del_panel.py"]

MUTANTES = [
    # ── el índice y su caché ──
    ("caché: el TTL vale una hora", LB, "SEGUNDOS_DE_CACHE = 120", "SEGUNDOS_DE_CACHE = 3600"),
    ("caché: nunca se renueva", LB,
     "                       and ahora - self._desde < self._segundos)",
     "                       and True)"),
    ("caché: se vuelve a listar siempre", LB,
     "                       and ahora - self._desde < self._segundos)",
     "                       and False)"),
    ("caché: sin espera tras un fallo", LB,
     "                    self._no_antes_de = ahora + self._reintento",
     "                    self._no_antes_de = 0.0"),
    ("caché: un fallo borra la copia vieja", LB,
     "                except Exception as exc:  # permiso, red, bucket inexistente\n",
     "                except Exception as exc:  # permiso, red, bucket inexistente\n                    self._copia = None\n"),
    ("índice: cuentan objetos que no son PNG de logos", LB,
     "                        if NOMBRE_VALIDO.match(nombre):",
     "                        if nombre:"),
    ("índice: la generación no se registra", LB,
     'nombre, str(getattr(b, "generation", "") or ""),',
     'nombre, "",'),
    ("bytes: no se guardan por generación", LB,
     "        clave = (nombre, obj.generacion)\n        with self._candado:\n            if clave in self._bytes:",
     "        clave = (nombre, obj.generacion)\n        with self._candado:\n            if False:"),
    ("bytes: un fallo de lectura se propaga", LB,
     "        except Exception as exc:  # permiso, red: no tumba la petición\n            with self._candado:",
     "        except ZeroDivisionError as exc:  # permiso, red: no tumba la petición\n            with self._candado:"),
    ("bytes: un fallo de lectura se reintenta cada vez", LB,
     "                self._fallos[clave] = self._reloj() + self._reintento",
     "                self._fallos[clave] = 0.0"),
    ("papel: el que no se puede medir va a papel oscuro", LB,
     "        medida = self._medir(obj)\n        return T.CLARO if medida is None else T.fondo_de(medida)",
     "        medida = self._medir(obj)\n        return T.OSCURO if medida is None else T.fondo_de(medida)"),
    ("papel: se vuelve a medir siempre", LB,
     "            if clave in self._medidas:\n                return self._medidas[clave]",
     "            if False:\n                return self._medidas[clave]"),
    ("nombre: cualquier nombre llega al bucket", LB,
     'NOMBRE_VALIDO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\\.png$")',
     'NOMBRE_VALIDO = re.compile(r".*")'),
    # ── el catálogo ──
    ("orden: el repositorio gana sobre el bucket", LOGOS,
     "        obj = self._bucket.objeto(f\"{brand_id}.png\") if self._bucket else None",
     "        obj = None if (lg and lg.hay_imagen) else (\n            self._bucket.objeto(f\"{brand_id}.png\") if self._bucket else None)"),
    ("orden: el YAML sin imagen anula el bucket", LOGOS,
     "        obj = self._bucket.objeto(f\"{brand_id}.png\") if self._bucket else None",
     "        obj = (self._bucket.objeto(f\"{brand_id}.png\") if self._bucket and lg and lg.hay_imagen else None)"),
    ("orden: nunca se usa el bucket", LOGOS,
     "        obj = self._bucket.objeto(f\"{brand_id}.png\") if self._bucket else None",
     "        obj = None"),
    ("logo del bucket: la url pierde la generación", LOGOS,
     '                "url": f"/static/logos/{obj.nombre}?v={obj.generacion}",',
     '                "url": f"/static/logos/{obj.nombre}",'),
    ("logo del bucket: la url sale del bucket", LOGOS,
     '                "url": f"/static/logos/{obj.nombre}?v={obj.generacion}",',
     '                "url": f"https://storage.googleapis.com/mi-proyecto-recursos/logos/{obj.nombre}?v={obj.generacion}",'),
    ("logo del bucket: queda provisorio", LOGOS,
     '                "provisorio": False,\n                "motivo": None,',
     '                "provisorio": bool(lg and lg.provisorio),\n                "motivo": None,'),
    ("logo del bucket: el nivel es el del YAML", LOGOS,
     '                "nivel": "alta",\n                "provisorio": False,',
     '                "nivel": lg.confianza if lg else "ninguna",\n                "provisorio": False,'),
    ("papel: siempre se mide aunque sea idéntico al repo", LOGOS,
     "        if self._md5_del_repo(obj.nombre) == obj.md5:\n            return self._fondos.fondo(obj.nombre)",
     "        if False:\n            return self._fondos.fondo(obj.nombre)"),
    ("papel: un objeto distinto reutiliza la medida del repo", LOGOS,
     "        if self._md5_del_repo(obj.nombre) == obj.md5:\n            return self._fondos.fondo(obj.nombre)",
     "        if True:\n            return self._fondos.fondo(obj.nombre)"),
    ("repo: el logo del repo ya no lleva url nula", LOGOS,
     '            "url": None,', '            "url": "",'),
    ("catálogo: devuelve la generación equivocada", LOGOS,
     "        return None if datos is None else (datos, obj.generacion)",
     "        return None if datos is None else (datos, \"0\")"),
    # ── la ruta ──
    ("ruta: la caché larga se da siempre", APP,
     '                inmutable = v == generacion',
     "                inmutable = True"),
    ("ruta: nunca hay caché larga", APP,
     '                inmutable = v == generacion',
     "                inmutable = False"),
    ("ruta: el tipo de contenido es otro", APP,
     '                    datos, media_type="image/png",',
     '                    datos, media_type="application/octet-stream",'),
    ("ruta: no consulta el bucket", APP,
     "            del_bucket = cat_logos.del_bucket(nombre)",
     "            del_bucket = None"),
    ("ruta: un nombre con nulo da 500", APP,
     "            except (ValueError, OSError):    # un nombre con un nulo, por ejemplo",
     "            except ZeroDivisionError:    # un nombre con un nulo, por ejemplo"),
    # ── el arranque ──
    ("arranque: ignora la variable del bucket", MAIN,
     '    bucket = (env.get("BUCKET_DE_LOGOS") or "").strip()\n    if not bucket:\n        return None',
     "    bucket = ''\n    if not bucket:\n        return None"),
    ("arranque: un fallo de Storage tumba el arranque", MAIN,
     "    except Exception as e:  # noqa: BLE001 - los logos no tumban el arranque",
     "    except ZeroDivisionError as e:  # noqa: BLE001 - los logos no tumban el arranque"),
    ("arranque: no calienta el listado", MAIN,
     "        lector.cantidad()          # calienta el listado\n", ""),
    ("arranque: el catálogo no recibe el bucket", MAIN,
     "        bucket=logos_del_bucket_del_entorno(env, cliente=cliente),", ""),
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
