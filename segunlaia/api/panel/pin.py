"""El pin de la medición que se sirve, leído del entorno.

Lo usan el panel y el back-office: los dos tienen que apuntar a la misma
corrida, y una sola función lo garantiza. Cada variable cae en el default de
`store.py` (el pin v1) cuando el entorno no la trae; así un despliegue sin
estas variables sirve lo mismo que antes y uno que las declara (p. ej.
`service.*.yaml` desde `valores.*.env`) apunta a su propia corrida.

Los defaults se leen de `store.py` al llamar, no al importar.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from segunlaia.api.panel import store as store_mod

#: Cómo se escribe «la versión NULL» en una variable de entorno.
#:
#: Las otras tres variables de la medición son cadenas y basta con leerlas. Ésta
#: no: su valor de hoy es `NULL`, y una variable de entorno **no tiene forma
#: de ser NULL** —en Cloud Run, en `despliegue/service.panel.yaml` y en un
#: `--set-env-vars`, todo valor es una cadena—. Sin un acuerdo explícito,
#: `SUPRESIONES_VERSION: ""` en el YAML llegaría como `""`, el predicado
#: pediría la versión «cadena vacía», y **la selección saldría sin filas**:
#: el mismo apagón silencioso que el `=` en vez del `IS NOT DISTINCT FROM`,
#: por la otra punta.
#:
#: Por eso hay un token, y es la cadena `NULL`. No es el `str(None)` de
#: Python: es cómo se llama ese valor en SQL, que es donde quien configure
#: el despliegue lo va a haber visto.
TOKEN_NULL = "NULL"


def supresiones_del_entorno(env) -> str | None:
    """`SUPRESIONES_VERSION` del entorno, o el default de `store.py`.

    Tres caminos y los tres tienen que poder decirse:

    * **sin la variable** → el default de `store.py`, que hoy es `None`. Es
      lo que corre mientras no se fije un valor.
    * **`NULL` o vacío** → `None`, o sea la versión de las filas calculadas
      antes de que existiera la revisión humana. Es la única forma de
      pedirla explícitamente desde una configuración de despliegue.
    * **cualquier otra cosa** → esa versión exacta, tal cual.

    Vacío cuenta como `NULL` a propósito: una variable declarada y sin valor
    en el YAML es, en la práctica, una variable que nadie fijó, y hacerla
    pedir la versión «cadena vacía» dejaría el panel sin filas.
    """
    crudo = env.get("SUPRESIONES_VERSION")
    if crudo is None:
        return store_mod.SUPRESIONES_VERSION
    if crudo.strip() == "" or crudo.strip().upper() == TOKEN_NULL:
        return None
    return crudo


@dataclass(frozen=True)
class Pin:
    run_id: str
    matcher_version: str
    escenario_pesos: str
    supresiones_version: str | None
    #: Con qué versión del extractor se lee la zona cualitativa (C19).
    extractor_version: str = store_mod.EXTRACTOR_VERSION

    @property
    def config_del_matcher(self) -> str:
        """La mitad de config del rótulo del matcher (`alias-v11` de
        `alias-v11+u-<huella>`); la huella la deriva el matcher de las marcas."""
        return self.matcher_version.split("+", 1)[0]


def extractor_del_entorno(env: Mapping[str, str], run_id: str) -> str:
    """`EXTRACTOR_VERSION` del entorno; sin ella, la de la corrida
    (`store.EXTRACTOR_POR_CORRIDA`) y, si la corrida no figura, la constante."""
    return (env.get("EXTRACTOR_VERSION") or "").strip() or (
        store_mod.EXTRACTOR_POR_CORRIDA.get(run_id, store_mod.EXTRACTOR_VERSION))


def pin_del_entorno(env: Mapping[str, str]) -> Pin:
    """`RUN_ID`, `MATCHER_VERSION`, `ESCENARIO_PESOS` y `SUPRESIONES_VERSION`
    del entorno, con los defaults de `store.py`, y la versión del extractor
    que corresponde a la corrida (`extractor_del_entorno`)."""
    run_id = env.get("RUN_ID") or store_mod.RUN_ID
    return Pin(
        run_id=run_id,
        matcher_version=env.get("MATCHER_VERSION", store_mod.MATCHER_VERSION),
        escenario_pesos=env.get("ESCENARIO_PESOS", store_mod.ESCENARIO_PESOS),
        supresiones_version=supresiones_del_entorno(env),
        extractor_version=extractor_del_entorno(env, run_id),
    )
