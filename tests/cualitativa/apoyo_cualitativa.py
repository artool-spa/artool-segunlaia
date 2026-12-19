"""Fixtures y constructores para los tests de C19.

Respuestas: de ejemplo, escritas a mano (`tests/fixtures/cualitativa/banco_de_chile.ejemplo.json`).
Salidas del modelo y filas: armadas en cada test; cada cita que debe
encontrarse se toma del texto de la respuesta.

No es un `conftest.py` a propósito: otros tests hacen `from conftest import`,
y un conftest más en la suite les cambia qué módulo reciben según el orden.
Los tests importan de acá las fixtures que usan.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from segunlaia.cualitativa.filas import Respuesta

FIXTURE = (Path(__file__).resolve().parents[1] / "fixtures" / "cualitativa"
           / "banco_de_chile.ejemplo.json")


def _cargar() -> list[Respuesta]:
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [Respuesta(**r) for r in d["respuestas"]]


#: Cuántas respuestas trae el ejemplo: lo que el extractor debe procesar.
N_RESPUESTAS = len(_cargar())


@pytest.fixture(scope="session")
def respuestas_de_ejemplo() -> list[Respuesta]:
    return _cargar()


@pytest.fixture
def una(respuestas_de_ejemplo):
    def _una(reactivo: str, platform: str | None = None) -> Respuesta:
        return next(r for r in respuestas_de_ejemplo if r.reactivo_id == reactivo
                    and (platform is None or r.platform == platform))
    return _una

CLAVES = ["seccion", "campo", "tema", "tema_libre", "signo", "valor", "clave",
          "organismo", "anio", "monto", "sujeto", "sujeto_nombre", "cita"]


def item_modelo(**k) -> dict:
    """Un ítem como lo devolvería el modelo (todas las claves del esquema)."""
    d = {c: None for c in CLAVES}
    d.update(k)
    return d


def salida(*items) -> str:
    return json.dumps({"items": list(items)}, ensure_ascii=False)


def fila_respuesta(response_id, platform, reactivo, *, registro="base",
                   web=True, estado="ok", con_fuente=True, brand="marca-x",
                   run="run-1", version="xc1-000000000000") -> dict:
    return {"response_id": response_id, "run_id": run, "extractor_version": version,
            "brand_id": brand, "platform": platform, "reactivo_id": reactivo,
            "registro": registro, "web_search": web, "estado": estado,
            "con_fuente": con_fuente}


def fila_item(response_id, platform, reactivo, seccion, *, orden=0, registro="base",
              web=True, verificacion="exacta", cita="cita", brand="marca-x",
              run="run-1", version="xc1-000000000000", **k) -> dict:
    d = {"response_id": response_id, "run_id": run, "extractor_version": version,
         "brand_id": brand, "platform": platform, "reactivo_id": reactivo,
         "registro": registro, "web_search": web, "orden": orden,
         "seccion": seccion, "verificacion": verificacion, "cita": cita,
         "pos_char": 1 if verificacion != "no_encontrada" else None,
         "largo": len(cita) if verificacion != "no_encontrada" else None}
    for c in ["campo", "tema", "tema_libre", "signo", "valor", "clave", "organismo",
              "anio", "monto", "sujeto", "sujeto_nombre"]:
        d[c] = k.get(c)
    if d["valor"] is None:
        d["valor"] = "v"
    return d
