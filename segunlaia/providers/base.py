"""Interfaz común de proveedores:
la capa de proveedores va detrás de `HarvestProvider` para no quedar
amarrados a Apify."""
from __future__ import annotations

from abc import ABC, abstractmethod

from segunlaia.models import HarvestOutcome, HarvestTask


class ProviderError(Exception):
    """Fallo del proveedor para una tarea o un batch. Es REINTENTABLE por el
    runner (backoff ×3); si agota reintentos, la tarea se registra con
    status='error', nunca se descarta en silencio."""


def validar_particion(grupos: list[list[int]], n: int) -> None:
    """Exige que `grupos` sea una PARTICIÓN exacta de `range(n)`.

    POR QUÉ ES RUIDOSO Y NO TOLERANTE. Un agrupamiento que pierde una
    posición deja una fila sin outcome, y el runner exige un outcome por
    tarea: la tarea se caería con un `KeyError`/`None` a mitad de un trozo
    ya pagado. Uno que la duplica escribe dos veces la misma respuesta y el
    checkpoint ve 'sobran filas' y aborta un barrido sano. Las dos fallas
    son baratas de detectar acá y carísimas de diagnosticar allá.
    """
    vistas: set[int] = set()
    for grupo in grupos:
        for i in grupo:
            if not isinstance(i, int) or not 0 <= i < n:
                raise ValueError(
                    f"agrupamiento inválido: la posición {i!r} no es una "
                    f"posición válida de {n} tareas (no es una partición)")
            if i in vistas:
                raise ValueError(
                    f"agrupamiento inválido: la posición {i} aparece en más "
                    f"de un grupo (no es una partición)")
            vistas.add(i)
    if len(vistas) != n:
        faltan = sorted(set(range(n)) - vistas)
        raise ValueError(
            f"agrupamiento inválido: quedaron {len(faltan)} de {n} tareas "
            f"fuera de todo grupo (no es una partición): {faltan[:10]}")


class HarvestProvider(ABC):
    """Un proveedor cosecha respuestas para UNA plataforma con UN método."""

    #: plataforma C1 que cubre ('chatgpt', 'gemini', ...)
    platform: str
    #: método C1 ('scraped' | 'api')
    method: str

    @abstractmethod
    def harvest(self, tasks: list[HarvestTask]) -> list[HarvestOutcome]:
        """Ejecuta el batch de tareas y devuelve un outcome POR TAREA, en el
        mismo orden. Nunca devuelve menos elementos que tareas: una consulta
        sin respuesta se representa con status='empty' o 'error'."""

    def agrupar(self, tasks: list[HarvestTask]) -> list[list[int]]:
        """Cuántas de estas tareas caben en UNA llamada a `harvest`, y
        cuáles — devuelto como una partición de las POSICIONES de `tasks`.

        EXISTE PORQUE EL AGRUPAMIENTO SE ROMPÍA EN SILENCIO. `ApifyProvider`
        sabía partir en lotes de 25, pero quien lo llama en producción es el
        envoltorio de concurrencia, que le pasaba las tareas de a UNA: cada
        pregunta se convertía en una corrida completa del actor y pagaba
        arranque y apagado. Medido contra Apify el 2026-09-21: 220 preguntas
        ⇒ 220 corridas donde debían ser 9, mediana 95 s cada una. Nada
        fallaba; solo tardaba diez veces más.

        Declararlo en la interfaz hace el mecanismo explícito: el envoltorio
        PREGUNTA en vez de suponer, y `validar_particion` convierte en error
        ruidoso lo que antes era una corrida cara.

        POR QUÉ POSICIONES Y NO SUBLISTAS DE TAREAS. El pareo entrada↔salida
        pasa a ser estructural. Con sublistas hay que volver a encontrar
        cada tarea en la entrada (`tasks.index(task)`), que devuelve la
        PRIMERA igual: dos tareas idénticas colapsan al mismo índice y el
        outcome de una se pierde. Con posiciones eso no puede ocurrir.

        POR QUÉ NO ALCANZA CON DECLARAR UN TAMAÑO. La regla de Apify no es
        solo "≤ 25": es también "ningún `prompt_text` repetido en un mismo
        lote", porque los items del actor vuelven keyed por texto de query.
        Un envoltorio que solo supiera el tamaño juntaría dos veces la misma
        pregunta y una de las dos recibiría la respuesta de la otra — el
        desfase silencioso que este módulo existe para evitar. La regla vive
        con el provider que la conoce.

        Default: una tarea por llamada, que es lo correcto para los 5
        providers `api` (una llamada HTTP por pregunta) y es exactamente el
        comportamiento de hoy.
        """
        return [[i] for i in range(len(tasks))]

    def validate_tasks(self, tasks: list[HarvestTask]) -> None:
        for t in tasks:
            if t.platform != self.platform or t.method != self.method:
                raise ValueError(
                    f"Tarea {t.prompt_id}/{t.platform}/{t.method} no corresponde "
                    f"al provider {self.platform}/{self.method}"
                )
