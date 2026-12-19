"""Dónde viven los datos: proyecto GCP, dataset de BigQuery y buckets.

Un solo lugar para el `<proyecto>.<dataset>.<tabla>` que antes estaba escrito
en cada módulo. El panel y el backoffice leen estos
valores al importarse, así que tienen que estar en el entorno ANTES de que
arranque el proceso (en Cloud Run, en `env:` del servicio).

Los valores por omisión son los del proyecto anterior (`mi-proyecto`,
dataset `segunlaia`): un servicio que no declare nada se comporta como hasta
ahora. Los manifiestos de despliegue los declaran
explícitos, de modo que ninguno de los dos queda apuntando a un proyecto por
omisión.

- `BQ_PROJECT`: proyecto de BigQuery, Firestore y Storage. Si falta se usa
  `GCP_PROJECT` (lo que declara el backoffice) y, si tampoco está, el
  proyecto anterior.
- `BQ_DATASET`: dataset de BigQuery (`segunlaia` por omisión).
- `FIRESTORE_DATABASE`: base de Firestore de los DATOS (fuentes oficiales,
  cualitativa, solicitudes, cambios de madre, clasificación, propuestas).
  Vacía o ausente es `(default)`. Los ROLES no la leen: viven siempre en
  `(default)` (`segunlaia.api.roles.firestore_de_roles`).
- `MODO_INTERNO=1`: el panel sirve una medición interna (no es el público).
- `BUCKET_DE_FEEDBACK`: bucket privado de las imágenes del buzón del panel.

Los roles tienen su propia variable (`ROLES_GCP_PROJECT`, ver
`segunlaia/api/roles.py`) y el login su proyecto de Firebase
(`FIREBASE_PROJECT_ID`, ver `segunlaia/api/firebase.py`): pueden apuntar a
otro proyecto que los datos.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import os
from typing import Mapping

DATASET_POR_DEFECTO = "segunlaia"


# Los valores por omisión que nombran el proyecto son funciones y no
# constantes: se resuelven al pedirlos, nunca al importar el módulo. (En el
# árbol exportado no hay proyecto por omisión y resolverlo exige
# `GCP_PROJECT`; como constante, importar este módulo ya fallaría.)
def _proyecto_por_defecto() -> str:
    return proyecto_gcp()


def _bucket_feedback_por_defecto() -> str:
    return f"{proyecto_gcp()}-feedback"


def _leer(env: Mapping[str, str], *nombres: str) -> str | None:
    """El primer valor no vacío entre `nombres` (una variable declarada sin
    valor no es una configuración)."""
    for n in nombres:
        v = (env.get(n) or "").strip()
        if v:
            return v
    return None


def proyecto(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return _leer(env, "BQ_PROJECT", "GCP_PROJECT") or _proyecto_por_defecto()


def dataset(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return _leer(env, "BQ_DATASET") or DATASET_POR_DEFECTO


def tabla(nombre: str, env: Mapping[str, str] | None = None) -> str:
    """`<proyecto>.<dataset>.<nombre>`, listo para ir entre acentos graves."""
    return f"{proyecto(env)}.{dataset(env)}.{nombre}"


def bucket_de_feedback(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return _leer(env, "BUCKET_DE_FEEDBACK") or _bucket_feedback_por_defecto()


# --- Firestore de datos y guardia de proyecto --------------------------------

def base_firestore(env: Mapping[str, str] | None = None) -> str | None:
    """La base de Firestore de los datos, o `None` si es `(default)`."""
    env = os.environ if env is None else env
    return _leer(env, "FIRESTORE_DATABASE")


def firestore_de_datos(env: Mapping[str, str] | None = None):
    """EL cliente de Firestore de los DATOS (fábrica única; los roles tienen
    la suya en `segunlaia.api.roles`, siempre sobre `(default)`).

    Un `firestore.Client(...)` creado fuera de las fábricas lee `(default)`
    sin avisar: `tests/api/test_firestore_solo_en_fabricas.py` lo prohíbe.
    """
    from google.cloud import firestore

    base = base_firestore(env)
    if base is None:
        return firestore.Client(project=proyecto(env))
    return firestore.Client(project=proyecto(env), database=base)


def modo_interno(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return (env.get("MODO_INTERNO") or "").strip() == "1"


def prohibir_proyecto_publico(env: Mapping[str, str] | None = None, *,
                              interno: bool) -> None:
    """Aborta el arranque de un servicio INTERNO que no apunta al proyecto de
    la medición interna (`_proyecto_por_defecto()`), o sea que apunta al
    público.

    La guardia se escribe en positivo y sin nombrar el proyecto público: el
    exportador no deja ese identificador en el código publicado, y el proyecto
    de la medición interna es justamente el que ya se resuelve por omisión
    (en el árbol exportado pasa a `proyecto_gcp()`, así que allí la guardia
    solo exige que `BQ_PROJECT` y `GCP_PROJECT` coincidan).

    `interno` lo decide el llamador: el back-office siempre lo es; el panel
    lo es con `MODO_INTERNO=1`, y el panel público de producción no aborta.
    Se miran `BQ_PROJECT` y `GCP_PROJECT` por separado, no solo el que
    `proyecto()` resolvería: la precedencia no puede esconder el bloqueo.
    """
    if not interno:
        return
    env = os.environ if env is None else env
    esperado = _proyecto_por_defecto()
    for nombre in ("BQ_PROJECT", "GCP_PROJECT"):
        valor = (env.get(nombre) or "").strip()
        if valor and valor != esperado:
            raise SystemExit(
                f"{nombre}={valor} en un servicio interno. El back-office y "
                "el panel interno leen y escriben la medición en "
                f"{esperado}, nunca en el proyecto de producción pública. "
                "Se aborta el arranque a propósito.")
