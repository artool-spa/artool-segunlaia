"""Levanta el panel con un paquete de datos, en esta máquina.

    python -m segunlaia.api.panel.paquete <carpeta-del-paquete> [--host H] [--puerto P]

No necesita Google Cloud: ni proyecto, ni credenciales, ni BigQuery,
Firestore o Storage. Se abre en `http://localhost:8080/panel` y se lee sin
iniciar sesión.

**Por qué se fija un proyecto ficticio.** `store.py` y `feedback.py` arman
los nombres de sus tablas y de su bucket al importarse, y en el repositorio
abierto no hay proyecto por omisión: sin `GCP_PROJECT`, importarlos falla.
Ninguna de esas tablas se consulta en este modo, así que el arranque pone
`PROYECTO_FICTICIO` en `GCP_PROJECT` y `BQ_PROJECT` **antes** de importarlos
(`aislar_de_google_cloud`), y lo pone aunque haya otro: si algo intentara
consultar, iría a un proyecto que no existe y no al de quien lo levanta.

**Los logos se buscan en el repositorio, no en el directorio de trabajo.**
El catálogo (`data/brand_logos.yaml`) y los archivos (`assets/logos/`) se
resuelven respecto de la raíz del repositorio (`rutas_del_repositorio`): el
panel muestra los mismos logos lo levante quien lo levante y desde la
carpeta que sea. `BRAND_LOGOS` y `LOGOS_DIR` siguen mandando si se definen.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

#: El proyecto que se fija en este modo. No existe en Google Cloud.
PROYECTO_FICTICIO = "sin-proyecto"

#: La raíz del repositorio (`<raíz>/segunlaia/api/panel/paquete/__main__.py`).
RAIZ = Path(__file__).resolve().parents[4]


def rutas_del_repositorio(env) -> None:
    """Fija el catálogo y la carpeta de logos en rutas absolutas dentro del
    repositorio, salvo que el entorno ya las defina."""
    env.setdefault("BRAND_LOGOS", str(RAIZ / "data" / "brand_logos.yaml"))
    env.setdefault("LOGOS_DIR", str(RAIZ / "assets" / "logos"))


def aislar_de_google_cloud(env) -> None:
    """Pone `PROYECTO_FICTICIO` en las variables de proyecto. Se llama antes
    de importar el panel."""
    env["GCP_PROJECT"] = PROYECTO_FICTICIO
    env["BQ_PROJECT"] = PROYECTO_FICTICIO


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m segunlaia.api.panel.paquete",
        description="Levanta el panel con un paquete de datos, sin Google Cloud.")
    parser.add_argument("carpeta", help="la carpeta del paquete (la que tiene manifiesto.json)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="dónde escucha (por omisión, solo esta máquina)")
    parser.add_argument("--puerto", type=int, default=8080)
    args = parser.parse_args(argv)

    aislar_de_google_cloud(os.environ)
    rutas_del_repositorio(os.environ)
    import uvicorn

    from segunlaia.api.auth import valores_del_modo_local
    from segunlaia.api.panel.__main__ import construir_desde_paquete
    from segunlaia.paquete_de_datos.esquema import PaqueteInvalido

    # El dominio y los correos de la portada: valores neutros donde falten.
    valores_del_modo_local(os.environ)
    try:
        app = construir_desde_paquete(args.carpeta)
    except PaqueteInvalido as e:
        print(f"El paquete no es válido:\n{e}", file=sys.stderr)
        return 2
    print(f"  Panel del paquete en http://localhost:{args.puerto}/panel", flush=True)
    uvicorn.run(app, host=args.host, port=args.puerto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
