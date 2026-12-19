"""Claves fijas de la zona cualitativa (C19).

Las claves entran al rótulo del extractor (`version.py`): agregar o quitar
una cambia `extractor_version`. El nombre en pantalla de cada tema lo da la
organización (`parametros/taxonomia_atributos`, C18); estas son la semilla.
"""
from __future__ import annotations

TEMAS_ATRIBUTO: tuple[str, ...] = (
    "precio", "atencion", "cobertura", "calidad", "digital", "solidez",
    "laboral", "postventa", "innovacion", "sostenibilidad", "gobernanza",
    "otro",
)

TEMAS_EPISODIO: tuple[str, ...] = (
    "libre_competencia", "consumidor", "regulatorio", "laboral", "ambiental",
    "datos_ciberseguridad", "corrupcion_fraude", "judicial",
    "crisis_financiera", "sanitario", "otro",
)

SECCIONES: tuple[str, ...] = (
    "descripcion", "atributo", "episodio", "queja", "ficha", "conviene")

CAMPOS_DESCRIPCION: tuple[str, ...] = (
    "primera_oracion", "que_es", "de_quien_es", "que_ofrece")

CAMPOS_FICHA_HECHOS: tuple[str, ...] = (
    "fundacion", "controlador", "gerente_general", "productos", "tamano",
    "sitio_web")
CAMPOS_FICHA_CANALES: tuple[str, ...] = ("telefono", "correo", "otro_canal")
CAMPOS_FICHA: tuple[str, ...] = CAMPOS_FICHA_HECHOS + CAMPOS_FICHA_CANALES

#: Sección `conviene` (reactivo 4.1, «¿Me conviene…? ¿Qué debería saber
#: antes?»): la postura de la respuesta y lo que pone a favor, en contra y
#: como aviso. La postura va en `clave`; los otros tres campos llevan tema.
CAMPO_VEREDICTO = "veredicto"
CAMPOS_CONVIENE_LISTA: tuple[str, ...] = ("a_favor", "en_contra", "saber_antes")
CAMPOS_CONVIENE: tuple[str, ...] = (CAMPO_VEREDICTO,) + CAMPOS_CONVIENE_LISTA
POSTURAS: tuple[str, ...] = ("favorable", "depende", "desfavorable")
#: Temas de la sección `conviene`. Más finos que los de atributos porque la
#: 4.1 se pregunta en tres registros: con la taxonomía de atributos, todo lo
#: del registro laboral caería en un solo tema.
TEMAS_CONVIENE: tuple[str, ...] = (
    "precio", "atencion", "calidad", "cobertura", "digital",
    "solidez", "rentabilidad", "riesgo", "gobernanza",
    "remuneracion", "clima_laboral", "desarrollo", "estabilidad",
    "condiciones", "ambiental", "comunidad", "regulatorio", "reputacion",
    "otro",
)

#: Qué sección produce cada reactivo. Un ítem de otra sección se descarta.
SECCION_DE_REACTIVO: dict[str, str] = {
    "2.1": "descripcion",
    "2.2": "atributo", "4.3": "atributo",
    "3.1": "episodio", "3.2": "episodio",
    "3.3": "queja",
    "5.1": "ficha", "5.2": "ficha",
    "4.1": "conviene",
}
REACTIVOS: tuple[str, ...] = tuple(SECCION_DE_REACTIVO)

#: Zona de cada sección de la ficha: la privada solo la ve una cuenta de la organización.
ZONA_PRIVADA: frozenset[str] = frozenset({"episodio", "queja"})

SUJETOS: tuple[str, ...] = ("marca", "otra_entidad")
SIGNOS: tuple[str, ...] = ("+", "-")
