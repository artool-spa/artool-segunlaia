"""El maestro de marcas: instantáneas congeladas del universo y su carga
Este paquete no lee ni escribe Firestore
por su cuenta: recibe el cliente o el directorio de fixtures."""
from segunlaia.maestro.carga import (
    COLECCION,
    FuenteFirestore,
    FuenteFixture,
    InstantaneaNoDisponible,
    cargar_instantanea,
    escribir_fixture,
)
from segunlaia.maestro.instantanea import Instantanea, InstantaneaAlterada

__all__ = [
    "COLECCION", "FuenteFirestore", "FuenteFixture", "Instantanea",
    "InstantaneaAlterada", "InstantaneaNoDisponible", "cargar_instantanea",
    "escribir_fixture",
]
