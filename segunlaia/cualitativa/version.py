"""Parámetros de la llamada y rótulo `extractor_version` (C19).

El rótulo se deriva de todo lo que puede cambiar una salida: el prompt de
sistema, la plantilla del mensaje, el esquema, las taxonomías, el modelo y
los parámetros. Nunca se escribe a mano: si algo de eso cambia, el rótulo
cambia y la reanudación no mezcla generaciones.
"""
from __future__ import annotations

import hashlib
import inspect
import json

from segunlaia.cualitativa import esquema, prompt, taxonomia as T

MODELO = "claude-sonnet-5-5"

#: Parámetros de la petición que afectan la salida. Sin razonamiento: la
#: tarea es copiar y clasificar, y el razonamiento se cobra como salida.
PARAMETROS: dict = {
    "max_tokens": 8192,
    "thinking": {"type": "between_tools"},
    "output_config_effort": "medium",
}

#: Duración del prefijo en caché. No entra al rótulo: cambia el costo, no la
#: salida. Cinco minutos por omisión: escribir cuesta 1,25× (contra 2× con
#: una hora), así que con pocos aciertos pierde menos. El piloto mide los
#: aciertos reales (`tokens_cache_lectura`) y el script acepta `--cache-ttl`.
CACHE_TTL = "5m"


def _insumos() -> dict:
    return {
        "reglas": prompt.REGLAS_VERSION,
        "sistema": prompt.SISTEMA,
        "mensaje": inspect.getsource(prompt.mensaje_usuario),
        "esquema": esquema.ESQUEMA,
        "taxonomias": {
            "atributo": T.TEMAS_ATRIBUTO, "episodio": T.TEMAS_EPISODIO,
            "conviene": T.TEMAS_CONVIENE, "posturas": T.POSTURAS,
            "secciones": T.SECCION_DE_REACTIVO,
            "campos": T.CAMPOS_DESCRIPCION + T.CAMPOS_FICHA + T.CAMPOS_CONVIENE,
        },
        "modelo": MODELO,
        "parametros": PARAMETROS,
    }


def huella() -> str:
    crudo = json.dumps(_insumos(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:12]


def extractor_version() -> str:
    return f"xc{prompt.REGLAS_VERSION}-{huella()}"
