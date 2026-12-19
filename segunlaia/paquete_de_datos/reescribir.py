"""Rehace un paquete de datos existente con la versión vigente del formato.

    python -m segunlaia.paquete_de_datos.reescribir <paquete> <carpeta-vacía>

No lee BigQuery: toma los datos del paquete tal como están y los vuelve a
escribir con `esquema.escribir_paquete`, que agrega los textos que acompañan
a todo paquete (`LEAME.md`, `LICENCIA.md`) y recalcula el manifiesto. El
percentil se publica con `esquema.DECIMALES_DEL_PERCENTIL` decimales. El
detalle de fuentes (`csv/fuentes_detalle.csv`) se copia byte a byte. Todo lo
demás sale igual: la misma `generado_at`, el mismo pin y las mismas
referencias de respuesta.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from segunlaia.paquete_de_datos import esquema as E

#: Lo que `escribir_paquete` calcula y no se copia del manifiesto de origen.
_CALCULADOS = ("archivos", "dimensiones", E.BANDERA_CON_RESPUESTAS)


def reescribir_paquete(origen: str | Path, destino: str | Path) -> dict:
    """Escribe en `destino` (vacía o inexistente) el paquete de `origen` con el
    formato vigente, y devuelve su manifiesto validado."""
    o = Path(origen)
    E.validar_paquete(o)
    leer = lambda ruta: json.loads((o / ruta).read_text(encoding="utf-8"))  # noqa: E731
    man = {k: v for k, v in leer("manifiesto.json").items() if k not in _CALCULADOS}
    dimensiones = {}
    for d in E.DIMENSIONES:
        if (o / f"{d}.json").is_file():
            obj = leer(f"{d}.json")
            for f in obj["puntajes"]:
                f["percentil_en_categoria"] = E.percentil_publicado(f["percentil_en_categoria"])
            dimensiones[d] = obj
    detalle_bytes = (o / E.DETALLE_CSV).read_bytes()
    detalle, errores = E.leer_csv_canonico(E.DETALLE_CSV, detalle_bytes)
    if errores:
        raise E.PaqueteInvalido(errores)
    comunes = {clave: leer(ruta) for ruta, (clave, _) in E.ARCHIVOS_COMUNES.items()}
    comunes["fuentes_detalle"] = detalle
    cualitativas = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                    for p in sorted((o / "cualitativa").glob("*.json"))}
    nuevo = E.escribir_paquete(destino, manifiesto=man, medicion=leer("medicion.json"),
                               dimensiones=dimensiones, comunes=comunes,
                               cualitativas=cualitativas)
    if (Path(destino) / E.DETALLE_CSV).read_bytes() != detalle_bytes:
        raise ValueError(f"{E.DETALLE_CSV} no salió igual al de origen")
    return nuevo


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("uso: python -m segunlaia.paquete_de_datos.reescribir <paquete> <carpeta-vacía>",
              file=sys.stderr)
        return 2
    man = reescribir_paquete(argv[0], argv[1])
    print(E.linea_de_paquete_valido(man))
    return 0


if __name__ == "__main__":
    sys.exit(main())
