"""Altas de `segunlaia_roles` para los tests del panel, sin tocar la red.

Se usa el `ResolutorDeRoles` REAL (`segunlaia/api/roles.py`) sobre un
Firestore falso de un solo método (`collection().document().get()`), y no un
doble del resolutor: así los tests del panel pasan por la misma lectura,
caché y denegación ante fallas que corre en producción. Un doble con
`roles_de` inventado dejaría fuera justo lo que tiene que fallar cerrado.

La forma del documento es la que escribe el back-office
(`segunlaia/api/backoffice/usuarios.py`): id = correo normalizado, con
`roles` (lista) y `activo` (bool).
"""
from __future__ import annotations

from typing import Iterable, Mapping

from segunlaia.api.roles import ROL_PANEL, ResolutorDeRoles


class _Snap:
    def __init__(self, datos):
        self._datos = datos

    @property
    def exists(self) -> bool:
        return self._datos is not None

    def to_dict(self):
        return self._datos


class FirestoreDeAltas:
    """`caido=True` hace que cada lectura lance, como Firestore sin
    contestar. `lecturas` cuenta los `get` para los tests de caché."""

    def __init__(self, docs: Mapping[str, dict], *, caido: bool = False,
                 excepcion: type[BaseException] = RuntimeError):
        self.docs = dict(docs)
        self.caido = caido
        self.excepcion = excepcion
        self.lecturas: list[str] = []

    def collection(self, _nombre: str):
        cliente = self

        class _Col:
            def document(self, doc_id: str):
                class _Doc:
                    def get(self):
                        cliente.lecturas.append(doc_id)
                        if cliente.caido:
                            raise cliente.excepcion("Firestore no contestó (simulado)")
                        return _Snap(cliente.docs.get(doc_id))
                return _Doc()
        return _Col()


def fila(*roles: str, activo: bool = True) -> dict:
    return {"roles": list(roles), "activo": activo}


def resolutor_con_altas(
    altas: Iterable[str] | Mapping[str, dict] = (),
    *,
    caido: bool = False,
    reloj=None,
) -> ResolutorDeRoles:
    """Un resolutor con estas altas.

    `altas` es una lista de correos (cada uno queda activo con el rol
    `panel`) o un mapa `correo -> fila(...)` para casos con otros roles o
    revocados. Los correos se guardan como los guarda el back-office:
    normalizados.
    """
    if isinstance(altas, Mapping):
        docs = {c.strip().lower(): d for c, d in altas.items()}
    else:
        docs = {c.strip().lower(): fila(ROL_PANEL) for c in altas}
    kw = {"reloj": reloj} if reloj is not None else {}
    return ResolutorDeRoles(FirestoreDeAltas(docs, caido=caido),
                            avisar=lambda _e: None, **kw)


class _EquipoConPanel:
    """Todo @ejemplo.org tiene el rol `panel`; el resto, lo que diga `altas`.

    Para los tests que hablan de OTRA cosa que la puerta (el buzón, la zona
    cualitativa…) y firman con una cuenta del equipo: el panel exige el rol
    también a @ejemplo.org, y cada uno de esos tests no tiene por qué dar de
    alta a su firmante. Los tests de la puerta NO usan esto.
    """

    def __init__(self, altas):
        self._altas = altas

    def roles_de(self, correo):
        from segunlaia.api.auth import es_del_dominio, normalizar_correo

        if es_del_dominio(normalizar_correo(correo)):
            return frozenset({ROL_PANEL})
        return self._altas.roles_de(correo)


def resolutor_del_equipo_y_altas(altas: Iterable[str] | Mapping[str, dict] = ()):
    return _EquipoConPanel(resolutor_con_altas(altas))
