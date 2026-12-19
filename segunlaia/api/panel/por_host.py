"""Un panel para el sitio público y otro para los hosts con login.

El mismo servicio atiende el sitio público (`PORTADA_PUBLICA_HOSTS`) y los
hosts que exigen sesión (la vista previa, `*.run.app`). Los dos sirven
cosas distintas:

* **Host público:** solo las categorías de `store.CATEGORIAS_LISTADAS`, sin
  grupos, y siempre como anónimo.
* **Host con login:** todas las categorías medidas y los grupos, para toda
  sesión que entra (de la organización o de fuera con el rol `panel`). La zona
  privada de cada marca sigue siendo solo de la organización (`es_de_la_organizacion`).

**Por qué dos aplicaciones y no un filtro por petición.** El recorte vive en
el store (cada consulta lleva `categorias_publicadas`) y en lo que la
aplicación deriva de él al construirse (el universo de marcas, la jerarquía
publicada, las marcas ocultas, la caché). Decidirlo por petición obligaría
a que cada uno de esos estados distinga el host, y uno que se olvide sirve
lo interno en el sitio público. Con dos aplicaciones, cada una con sus
propios stores y su propia caché, la del sitio público no tiene en memoria
nada que no pueda servir.

`PanelPorHost` elige la aplicación por el `Host`, con la misma regla que
usa el panel para abrir la portada (`portada.es_host_publico`). La interna
se construye con `solo_hosts_internos=True`: si por un error le llegara una
petición del host público, contesta 421 en vez de servirla.
"""
from __future__ import annotations

from typing import Any

from segunlaia.api.panel import portada as portada_mod


def host_de_scope(scope: dict) -> str | None:
    """El `Host` de la petición ASGI, o `None` si no viene."""
    for nombre, valor in scope.get("headers") or ():
        if nombre == b"host":
            return valor.decode("latin-1")
    return None


class PanelPorHost:
    """Aplicación ASGI que manda cada petición a `publica` o a `interna`
    según el `Host`. `hosts_publicos` es la lista de `PORTADA_PUBLICA_HOSTS`;
    vacía, todo va a la interna (todo host exige login)."""

    def __init__(self, publica: Any, interna: Any,
                 hosts_publicos: frozenset[str]) -> None:
        self.publica = publica
        self.interna = interna
        self.hosts_publicos = frozenset(hosts_publicos)

    def aplicacion_para(self, host: str | None) -> Any:
        if portada_mod.es_host_publico(host, self.hosts_publicos):
            return self.publica
        return self.interna

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            # Ninguna de las dos registra tareas de arranque ni de cierre
            # (hay un test que lo exige): basta con contestar.
            while True:
                mensaje = await receive()
                if mensaje["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif mensaje["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        await self.aplicacion_para(host_de_scope(scope))(scope, receive, send)
