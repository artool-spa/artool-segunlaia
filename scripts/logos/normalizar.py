"""Normaliza un logo suelto (SVG o raster) al formato de `assets/logos/`.

Uso (con Pillow, ver `requirements.txt`, y `rsvg-convert` en el PATH):

    python normalizar.py <origen.svg|png|webp> <destino.png>

El resultado es un PNG RGBA de 512x256 con fondo transparente: el logo se
recorta a su contenido (alfa > 0) y se encaja centrado dejando un margen
uniforme de MARGEN px. Es lo mismo que hace `pick.py`, más el recorte y el
margen, para las correcciones a mano que no pasan por todo el pipeline.

No arregla un activo opaco: si el origen trae un recuadro blanco, sale un
recuadro blanco. Eso se resuelve buscando otro origen, no aquí.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

from PIL import Image

CAJA = (512, 256)
MARGEN = 8
#: Ancho al que se rasteriza un SVG antes de reducir (calidad del remuestreo).
ANCHO_SVG = 2048
#: Cuánto se puede ampliar un raster chico antes de que se note.
AMPLIACION_MAXIMA = 3.0


def abrir(origen: str) -> Image.Image:
    if origen.lower().endswith(".svg"):
        with tempfile.TemporaryDirectory() as tmp:
            png = os.path.join(tmp, "r.png")
            subprocess.run(["rsvg-convert", "-w", str(ANCHO_SVG), "-a", "-f", "png",
                            "-o", png, origen], check=True)
            return Image.open(png).convert("RGBA")
    return Image.open(origen).convert("RGBA")


def normalizar(im: Image.Image) -> Image.Image:
    caja = im.getchannel("A").getbbox()
    if caja is None:
        raise ValueError("el origen es completamente transparente")
    im = im.crop(caja)
    w, h = im.size
    util = (CAJA[0] - 2 * MARGEN, CAJA[1] - 2 * MARGEN)
    escala = min(util[0] / w, util[1] / h, AMPLIACION_MAXIMA)
    nw, nh = max(1, round(w * escala)), max(1, round(h * escala))
    im = im.resize((nw, nh), Image.LANCZOS)
    lienzo = Image.new("RGBA", CAJA, (0, 0, 0, 0))
    lienzo.paste(im, ((CAJA[0] - nw) // 2, (CAJA[1] - nh) // 2), im)
    return lienzo


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    origen, destino = argv[1], argv[2]
    normalizar(abrir(origen)).save(destino, "PNG", optimize=True)
    print(f"{origen} -> {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
