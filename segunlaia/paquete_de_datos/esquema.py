"""Esquema y validador del paquete de datos publicados (versión 1.0).

El documento que describe el paquete es `docs/PAQUETE_DE_DATOS.md`. Este
módulo es su versión ejecutable: la lista blanca de claves y columnas, las
claves prohibidas, el espejo CSV y las comprobaciones del manifiesto.

Solo usa la biblioteca estándar: lo importan tanto quien escribe el paquete
como quien lo carga, y se puede correr sobre un paquete descargado:

    python -m segunlaia.paquete_de_datos.esquema <carpeta-del-paquete>

`validar_paquete` levanta `PaqueteInvalido` con TODOS los errores que
encontró, no solo el primero.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

# --------------------------------------------------------------- constantes

ESQUEMA_VERSION = "1.0"

#: La bandera que dice si el panel sirve respuestas completas. Con un paquete
#: es siempre falsa: la lee la API (`create_panel_app(con_respuestas=...)` y
#: `GET /api/auth/config`) y el front.
BANDERA_CON_RESPUESTAS = "con_respuestas"

#: Umbral de la guardia de cobertura por omisión: 1, o sea que la guardia
#: solo informa. Bloquea únicamente si quien exporta fija un umbral menor.
UMBRAL_COBERTURA_POR_OMISION = 1.0
#: La cobertura que el manifiesto cuenta siempre, como cifra (sin ids).
COBERTURA_DE_REFERENCIA = 0.75

#: Decimales con que se publica el puntaje; con ellos se deciden los puestos
#: (la misma regla que el panel: `sin_menciones.DECIMALES_DEL_PUESTO`).
DECIMALES_DEL_PUESTO = 4

PLATAFORMAS = ("chatgpt", "claude", "gemini", "google_ai_mode", "perplexity",
               "copilot")

#: Archivo de cada dimensión → valor de la columna `dimension` de sus filas.
DIMENSIONES = {
    "visibilidad": "visibilidad",
    "confiabilidad": "confiabilidad",
    "recomendacion": "recomendacion_espontanea",
}
#: El conteo de polaridad que lleva cada dimensión (Visibilidad no lleva).
CONTEO_DE_DIMENSION = {"confiabilidad": "conteo_confiabilidad",
                       "recomendacion": "conteo_recomendacion"}
CLAVES_DE_CONTEO = ("a_favor", "neutras", "mixtas", "en_contra", "pendientes")

#: Las del panel publicado, en su orden de presentación.
CATEGORIAS_DE_FUENTE = ("corp_propia", "corp_terceros", "main", "esp", "gob",
                        "acad", "wiki", "dir", "ugc", "otro")
TIPOS_OFICIALES = ("sitio", "red")

REGISTROS = ("base", "financiero", "laboral")
LENTES = ("consumidor", "empresa", "proveedor", "comunidad", "inversionista",
          "solidez", "trabajo")
POSTURAS = ("favorable", "depende", "desfavorable")
COLUMNAS_CONVIENE = ("a_favor", "en_contra", "saber_antes")
CAMPOS_DESCRIPCION = ("que_es", "de_quien_es", "que_ofrece")
CAMPOS_FICHA = ("fundacion", "controlador", "gerente_general", "productos",
                "tamano", "sitio_web")
SIGNOS = ("+", "-")

#: Ítems de la ficha según las IA que nunca entran al paquete: se identifican
#: por su `campo` (sección `ficha`). En la salida consolidada son las listas
#: `telefonos` y `correos` de `canales`.
CAMPOS_DE_CONTACTO_EXCLUIDOS = ("telefono", "correo")

#: Claves que no pueden aparecer en NINGÚN nivel de ningún archivo JSON ni
#: como columna de ningún CSV, con el motivo que se informa.
CLAVES_PROHIBIDAS = {
    "response_id": "identificador de respuesta",
    "response_ids": "identificador de respuesta",
    "respuesta_ref": "identificador de respuesta del paquete (solo en el detalle de fuentes)",
    "pos_char": "posición dentro de la respuesta",
    "largo": "largo de la cita dentro de la respuesta",
    "answer_text": "respuesta completa",
    "raw_item": "respuesta cruda",
    "respuestas_crudas": "respuestas completas",
    "respuesta_por_id": "respuestas completas",
    "extraccion": "tabla de ítems sin consolidar",
    "url_final": "URL completa citada",
    "url": "URL completa citada (solo en el detalle de fuentes)",
    "url_original": "URL completa citada",
    "title": "título de una página citada",
    "sujeto_nombre": "nombre de persona de un episodio",
    "organismo": "dato de episodio",
    "monto": "dato de episodio",
    "place_id": "identificador de lugar",
    "data_cid": "identificador de lugar",
    "privada": "sección privada",
    "episodios": "sección de episodios",
    "quejas": "sección de quejas",
    "ocultos": "aviso interno de filas ocultas",
    "predicado": "diagnóstico interno de la extracción",
    "telefonos": "teléfono de contacto",
    "correos": "correo de contacto",
}

#: Las únicas excepciones a `CLAVES_PROHIBIDAS`: la URL final de cada fuente
#: citada y el identificador opaco de su respuesta van en el detalle de
#: fuentes y en ningún otro archivo.
DETALLE_CSV = "csv/fuentes_detalle.csv"
PERMITIDAS_EN = {DETALLE_CSV: frozenset({"url", "respuesta_ref"})}

#: Los CSV que son la forma canónica de su tabla (no tienen JSON). Los demás
#: son espejo de un JSON. Columnas enteras de cada uno; las demás son texto.
CSV_CANONICOS = {DETALLE_CSV: frozenset({"repeticion", "orden"})}

NIVELES = ("marca", "categoria")
ESTADOS_URL = ("no_requeria", "resuelta", "pendiente")
_REF = r"^r[0-9a-f]{16}$"

_SLUG = r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$"
_SHA256 = r"^[0-9a-f]{64}$"
_ISO = r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?$"
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TELEFONO = re.compile(r"\+?\d[\d\s().-]{6,}\d")


def _parece_telefono(texto: str) -> bool:
    return any(len(re.sub(r"\D", "", m.group())) >= 8
               for m in _TELEFONO.finditer(texto))


# ------------------------------------------------------------ tipos de valor

class PaqueteInvalido(Exception):
    """El paquete no cumple el contrato. `errores` trae todos los hallazgos."""

    def __init__(self, errores: list[str]):
        self.errores = list(errores)
        super().__init__("paquete inválido:\n- " + "\n- ".join(self.errores))


@dataclass
class _Ctx:
    archivo: str
    errores: list[str]

    def error(self, ruta: str, msg: str) -> None:
        self.errores.append(f"{self.archivo}:{ruta or '/'}: {msg}")


class Spec:
    def validar(self, v: Any, ruta: str, ctx: _Ctx) -> None:  # pragma: no cover
        raise NotImplementedError


@dataclass
class Texto(Spec):
    patron: str | None = None
    opciones: tuple[str, ...] | None = None
    vacio: bool = True

    def validar(self, v, ruta, ctx):
        if not isinstance(v, str):
            return ctx.error(ruta, f"se esperaba texto, llegó {type(v).__name__}")
        if not self.vacio and not v.strip():
            return ctx.error(ruta, "texto vacío")
        if self.opciones is not None and v not in self.opciones:
            return ctx.error(ruta, f"valor {v!r} fuera de {list(self.opciones)}")
        if self.patron and not re.match(self.patron, v):
            ctx.error(ruta, f"valor {v!r} no calza con {self.patron}")


@dataclass
class Entero(Spec):
    minimo: int | None = 0

    def validar(self, v, ruta, ctx):
        if isinstance(v, bool) or not isinstance(v, int):
            return ctx.error(ruta, f"se esperaba entero, llegó {type(v).__name__}")
        if self.minimo is not None and v < self.minimo:
            ctx.error(ruta, f"{v} es menor que {self.minimo}")


@dataclass
class Numero(Spec):
    minimo: float | None = None
    maximo: float | None = None

    def validar(self, v, ruta, ctx):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return ctx.error(ruta, f"se esperaba número, llegó {type(v).__name__}")
        if self.minimo is not None and v < self.minimo:
            ctx.error(ruta, f"{v} es menor que {self.minimo}")
        if self.maximo is not None and v > self.maximo:
            ctx.error(ruta, f"{v} es mayor que {self.maximo}")


class Booleano(Spec):
    def validar(self, v, ruta, ctx):
        if not isinstance(v, bool):
            ctx.error(ruta, f"se esperaba booleano, llegó {type(v).__name__}")


@dataclass
class Nulable(Spec):
    spec: Spec

    def validar(self, v, ruta, ctx):
        if v is not None:
            self.spec.validar(v, ruta, ctx)


@dataclass
class Lista(Spec):
    spec: Spec
    largo: int | None = None

    def validar(self, v, ruta, ctx):
        if not isinstance(v, list):
            return ctx.error(ruta, f"se esperaba lista, llegó {type(v).__name__}")
        if self.largo is not None and len(v) != self.largo:
            ctx.error(ruta, f"se esperaban {self.largo} elementos, hay {len(v)}")
        for i, x in enumerate(v):
            self.spec.validar(x, f"{ruta}[{i}]", ctx)


@dataclass
class Objeto(Spec):
    """Claves fijas. `opcionales` puede faltar; cualquier otra es un error."""
    campos: Mapping[str, Spec]
    opcionales: Mapping[str, Spec] = field(default_factory=dict)

    def validar(self, v, ruta, ctx):
        if not isinstance(v, dict):
            return ctx.error(ruta, f"se esperaba objeto, llegó {type(v).__name__}")
        for k in v:
            if k not in self.campos and k not in self.opcionales:
                if k not in CLAVES_PROHIBIDAS:  # esas ya se informaron
                    ctx.error(f"{ruta}.{k}", "clave fuera de la lista blanca")
        for k, s in self.campos.items():
            if k not in v:
                ctx.error(ruta, f"falta la clave {k!r}")
            else:
                s.validar(v[k], f"{ruta}.{k}", ctx)
        for k, s in self.opcionales.items():
            if k in v:
                s.validar(v[k], f"{ruta}.{k}", ctx)


@dataclass
class Mapa(Spec):
    """Claves variables (`clave` las valida) con valores de un mismo tipo."""
    clave: Texto
    valor: Spec

    def validar(self, v, ruta, ctx):
        if not isinstance(v, dict):
            return ctx.error(ruta, f"se esperaba objeto, llegó {type(v).__name__}")
        for k, x in v.items():
            if k in CLAVES_PROHIBIDAS:
                continue
            self.clave.validar(k, f"{ruta}<{k}>", ctx)
            self.valor.validar(x, f"{ruta}.{k}", ctx)


SLUG = Texto(patron=_SLUG)
PLAT = Texto(opciones=PLATAFORMAS)
TXT = Texto()
TXT_LLENO = Texto(vacio=False)
INT = Entero()
NUM = Numero()
PCT = Numero(0, 100)
BOOL = Booleano()
FECHA = Texto(patron=_ISO)
FRACCION = Numero(0, 1)
CLAVE_MARCA_CATEGORIA = Texto(patron=r"^[a-z0-9_-]+\|[a-z0-9_-]+$")

# ---------------------------------------------------------- tablas del panel

FILA_PUNTAJE = Objeto({
    "dimension": Texto(opciones=tuple(DIMENSIONES.values())),
    "brand_id": SLUG, "nombre": TXT_LLENO, "category_id": SLUG,
    "categoria_marcas": Entero(1), "dimensiones_del_indice": INT,
    "puntaje": Nulable(Numero(-100, 100)), "posicion_categoria": Nulable(Entero(1)),
    "empatada_con": Lista(SLUG), "percentil_en_categoria": Nulable(PCT),
    "respuestas": INT, "presencia": Nulable(PCT), "prominencia": Nulable(NUM),
    "calculado_at": Nulable(FECHA),
})
FILA_SUPERFICIE = Objeto({
    "plataforma": PLAT, "peso": Numero(0), "peso_es_juicio": BOOL,
    "puntaje": Nulable(Numero(-100, 100)), "respuestas": INT,
    "presencia": Nulable(PCT), "prominencia": Nulable(NUM),
})
FILA_APERTURA = Objeto({
    "plataforma": PLAT, "reactivo_id": TXT_LLENO, "respuestas": INT,
    "apariciones": INT,
})
CONTEO = Objeto({k: INT for k in CLAVES_DE_CONTEO})


def esquema_de_dimension(archivo: str) -> Objeto:
    campos: dict[str, Spec] = {
        "puntajes": Lista(FILA_PUNTAJE),
        "superficies": Mapa(CLAVE_MARCA_CATEGORIA, Lista(FILA_SUPERFICIE)),
        "sin_menciones": Lista(Lista(SLUG, largo=2)),
    }
    if archivo == "visibilidad":
        campos["apertura"] = Mapa(CLAVE_MARCA_CATEGORIA, Lista(FILA_APERTURA))
    if archivo in CONTEO_DE_DIMENSION:
        campos[CONTEO_DE_DIMENSION[archivo]] = Mapa(CLAVE_MARCA_CATEGORIA, CONTEO)
    return Objeto(campos)


FILA_FUENTE = Objeto({
    "plataforma": PLAT, "dominio": Nulable(TXT_LLENO),
    "categoria": Texto(opciones=CATEGORIAS_DE_FUENTE),
    "oficial_marca": Nulable(SLUG),
    "oficial_tipo": Nulable(Texto(opciones=TIPOS_OFICIALES)),
    "oficial_clave": Nulable(TXT_LLENO),
    "citas": Entero(1),
})
FUENTES = Mapa(SLUG, Lista(FILA_FUENTE))
FILA_FUENTE_DETALLE = Objeto({
    "respuesta_ref": Texto(patron=_REF),
    "nivel": Texto(opciones=NIVELES),
    "brand_id": Nulable(SLUG), "category_id": Nulable(SLUG),
    "plataforma": PLAT, "reactivo_id": TXT_LLENO,
    "registro": Texto(opciones=REGISTROS), "pregunta_id": TXT_LLENO,
    "repeticion": Entero(1), "orden": Nulable(Entero(0)),
    "url": Nulable(Texto(patron=r"^https?://")),
    "estado_url": Texto(opciones=ESTADOS_URL),
    "dominio": Nulable(TXT_LLENO),
    "categoria": Texto(opciones=CATEGORIAS_DE_FUENTE),
    "oficial_marca": Nulable(SLUG),
    "oficial_tipo": Nulable(Texto(opciones=TIPOS_OFICIALES)),
    "oficial_clave": Nulable(TXT_LLENO),
})
FUENTES_DETALLE = Lista(FILA_FUENTE_DETALLE)
PREGUNTAS = Lista(Objeto({
    "pregunta_id": TXT_LLENO, "nivel": Texto(opciones=NIVELES),
    "brand_id": Nulable(SLUG), "category_id": Nulable(SLUG),
    "reactivo_id": TXT_LLENO, "registro": Texto(opciones=REGISTROS),
    "texto": TXT_LLENO,
}))
OFICIALES = Lista(Objeto({"brand_id": SLUG,
                          "tipo": Texto(opciones=TIPOS_OFICIALES),
                          "clave": TXT_LLENO}))
PREGUNTAS_CONVIENE = Mapa(SLUG, Mapa(Texto(opciones=REGISTROS), Lista(TXT_LLENO)))
GRUPOS = Objeto({
    "del_grupo": Mapa(SLUG, Lista(SLUG)),
    "nombres": Mapa(SLUG, TXT_LLENO),
    "sin_oficiales": Lista(SLUG),
})
REDIRECCIONES = Mapa(SLUG, SLUG)

MEDICION = Objeto({
    "formula_version": Mapa(Texto(opciones=tuple(DIMENSIONES.values())), TXT_LLENO),
    "calculado_at": Nulable(FECHA),
    "captura_desde": FECHA, "captura_hasta": FECHA,
    "plataformas": Lista(Objeto({"plataforma": PLAT, "nombre": TXT_LLENO,
                                 "modelo": Nulable(TXT_LLENO)})),
})

# ------------------------------------------------------- zona cualitativa

CITA = Objeto({"texto": TXT_LLENO, "platform": PLAT, "superficie": TXT_LLENO,
               "reactivo": TXT_LLENO, "con_fuente": BOOL})
_CONTEOS = {"n": INT, "m": INT, "n_ia": INT, "m_ia": INT,
            "superficies": Lista(PLAT), "publicable": BOOL, "atenuado": BOOL}
FILA_DESCRIPCION = Objeto({"fila_id": TXT_LLENO, "valor": TXT_LLENO,
                           "clave": TXT_LLENO, **_CONTEOS, "cita": Nulable(CITA)})
BLOQUE_DESCRIPCION = Objeto({
    "superficies": Lista(Objeto({"platform": PLAT, "superficie": TXT_LLENO,
                                 "primera_oracion": TXT_LLENO, "con_fuente": BOOL})),
    **{c: Lista(FILA_DESCRIPCION) for c in CAMPOS_DESCRIPCION},
})
FILA_CONVIENE = Objeto({
    "fila_id": TXT_LLENO, "tema": SLUG, "tema_libre": Nulable(TXT_LLENO),
    "tema_nombre": TXT_LLENO, "valor": TXT_LLENO, **_CONTEOS,
    "una_ia_sin_fuente": BOOL, "cita": Nulable(CITA),
})
LENTE = Objeto({
    "id": Texto(opciones=REGISTROS), "lente": Texto(opciones=LENTES),
    "pregunta": Nulable(TXT_LLENO), "nombre": TXT_LLENO, "definicion": TXT_LLENO,
    "m_ia": INT,
    "veredictos": Lista(Objeto({
        "platform": PLAT, "superficie": TXT_LLENO,
        "postura": Texto(opciones=POSTURAS), "postura_nombre": TXT_LLENO,
        "valor": TXT_LLENO, "cita": TXT_LLENO, "con_fuente": BOOL})),
    "posturas": Lista(Objeto({"postura": Texto(opciones=POSTURAS),
                              "nombre": TXT_LLENO, "n": INT})),
    "columnas": Lista(Objeto({"clave": Texto(opciones=COLUMNAS_CONVIENE),
                              "nombre": TXT_LLENO,
                              "filas": Lista(FILA_CONVIENE)})),
})
FILA_ATRIBUTO = Objeto({
    "fila_id": TXT_LLENO, "tema": SLUG, "tema_libre": Nulable(TXT_LLENO),
    "tema_nombre": TXT_LLENO, "signo": Texto(opciones=SIGNOS), **_CONTEOS,
    "con_fuente": BOOL, "una_ia_sin_fuente": BOOL, "n_mas": INT, "n_menos": INT,
    "cita": Nulable(CITA),
    "respuestas": Lista(Objeto({"signo": Texto(opciones=SIGNOS), "platform": PLAT,
                                "superficie": TXT_LLENO, "cita": CITA})),
})
CAMPO_FICHA = Texto(opciones=CAMPOS_FICHA)
FICHA_SEGUN_IAS = Objeto({
    "campos": Lista(CAMPO_FICHA),
    "matriz": Mapa(CAMPO_FICHA, Mapa(PLAT, Objeto({"valor": TXT_LLENO}))),
    "consenso": Mapa(CAMPO_FICHA, Nulable(TXT_LLENO)),
    "consenso_n": Mapa(CAMPO_FICHA, Lista(INT, largo=2)),
    "canales": Mapa(PLAT, Objeto({"sitio": Nulable(TXT_LLENO),
                                  "otros": Lista(TXT_LLENO)})),
    "ficha_oficial_verificada": BOOL,
    "nombres_de_campo": Mapa(CAMPO_FICHA, TXT_LLENO),
})
CUALITATIVA = Objeto({
    "brand_id": SLUG,
    "publica": Objeto({
        "como_te_describen": Mapa(Texto(opciones=REGISTROS),
                                  Nulable(BLOQUE_DESCRIPCION)),
        "conviene": Nulable(Objeto({"texto": TXT_LLENO, "lentes": Lista(LENTE)})),
        "atributos_y_defectos_bajada": TXT_LLENO,
        "atributos_y_defectos": Lista(FILA_ATRIBUTO),
        "atributos_y_defectos_vacios": Objeto({"fortalezas": Nulable(TXT_LLENO),
                                               "defectos": Nulable(TXT_LLENO)}),
        "ficha_segun_ias": FICHA_SEGUN_IAS,
    }),
    "nombres_de_superficie": Mapa(PLAT, TXT_LLENO),
    "nombres_de_perfil": Mapa(Texto(opciones=REGISTROS), TXT_LLENO),
})

# ---------------------------------------------------------------- manifiesto

GUARDIA_COBERTURA = Objeto({
    "umbral_bloqueo": Numero(0, 1), "respuestas_medidas": INT,
    "promedio": FRACCION, "p95": FRACCION, "maximo": FRACCION,
    "respuestas_sobre_umbral": INT, "respuestas_sobre_75": INT,
    "resultado": Texto(opciones=("ok",)),
})
MANIFIESTO = Objeto({
    "esquema_version": Texto(opciones=(ESQUEMA_VERSION,)),
    "generado_at": FECHA,
    "pin": Objeto({k: TXT_LLENO for k in (
        "run_id", "matcher_version", "escenario_pesos", "supresiones_version",
        "confianza_umbral", "extractor_version")}),
    "rubros": Lista(Objeto({"category_id": SLUG, "nombre": TXT_LLENO,
                            "puntaje_medio": NUM, "puntaje_max": NUM,
                            "marcas_en_cero": INT})),
    "moderacion": Objeto({"decisiones": BOOL, "oficiales": BOOL}),
    "universo": Objeto({"marcas": Entero(0), "rubros": Entero(0)}),
    "dimensiones": Lista(Texto(opciones=tuple(DIMENSIONES))),
    BANDERA_CON_RESPUESTAS: BOOL,
    "archivos": Mapa(Texto(patron=r"^(?:[a-z0-9_./-]+\.(json|csv)|LEAME\.md|LICENCIA\.md)$"),
                     Objeto({"sha256": Texto(patron=_SHA256), "bytes": INT})),
    "guardia_cobertura": GUARDIA_COBERTURA,
})

# ------------------------------------------------------------------ espejo CSV

#: Cada CSV, sus columnas en orden. Ninguna otra columna es válida.
COLUMNAS_CSV: dict[str, tuple[str, ...]] = {
    "csv/puntajes.csv": ("dimension", "brand_id", "nombre", "category_id",
                         "categoria_marcas", "dimensiones_del_indice", "puntaje",
                         "posicion_categoria", "empatada_con",
                         "percentil_en_categoria", "respuestas", "presencia",
                         "prominencia", "calculado_at"),
    "csv/superficies.csv": ("dimension", "brand_id", "category_id", "plataforma",
                            "peso", "peso_es_juicio", "puntaje", "respuestas",
                            "presencia", "prominencia"),
    "csv/apertura.csv": ("brand_id", "category_id", "plataforma", "reactivo_id",
                         "respuestas", "apariciones"),
    "csv/sin_menciones.csv": ("dimension", "category_id", "brand_id"),
    "csv/conteos.csv": ("dimension", "brand_id", "category_id", *CLAVES_DE_CONTEO),
    "csv/fuentes.csv": ("brand_id", "plataforma", "dominio", "categoria",
                        "oficial_marca", "oficial_tipo", "oficial_clave", "citas"),
    "csv/oficiales.csv": ("brand_id", "tipo", "clave"),
    "csv/preguntas_conviene.csv": ("brand_id", "registro", "texto"),
    "csv/preguntas.csv": ("pregunta_id", "nivel", "brand_id", "category_id",
                          "reactivo_id", "registro", "texto"),
    "csv/fuentes_detalle.csv": ("respuesta_ref", "nivel", "brand_id",
                                "category_id", "plataforma", "reactivo_id",
                                "registro", "pregunta_id", "repeticion", "orden",
                                "url", "estado_url", "dominio", "categoria",
                                "oficial_marca", "oficial_tipo", "oficial_clave"),
    "csv/temas.csv": ("brand_id", "seccion", "registro", "campo", "fila_id",
                      "tema", "tema_libre", "tema_nombre", "signo", "valor", "n",
                      "m", "n_ia", "m_ia", "superficies", "publicable",
                      "atenuado", "una_ia_sin_fuente", "n_mas", "n_menos"),
    "csv/citas.csv": ("cita_id", "brand_id", "seccion", "registro", "campo",
                      "fila_id", "signo", "postura", "plataforma", "superficie",
                      "reactivo", "con_fuente", "texto"),
    "csv/ficha.csv": ("brand_id", "origen", "campo", "plataforma", "valor"),
}


def celda(v: Any) -> str:
    """Cómo se escribe un valor en CSV: nulo vacío, booleano `true`/`false`,
    lista unida con `;`, número con `repr` de Python, texto tal cual."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return ";".join(celda(x) for x in v)
    if isinstance(v, float):
        return repr(v)
    return str(v)


def texto_csv(columnas: Iterable[str], filas: Iterable[Mapping[str, Any]]) -> bytes:
    """El contenido exacto de un CSV del paquete: UTF-8 sin BOM, coma, comillas
    mínimas, fin de línea `\\n`, encabezado en la primera fila."""
    columnas = list(columnas)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columnas)
    for f in filas:
        w.writerow([celda(f.get(c)) for c in columnas])
    return buf.getvalue().encode("utf-8")


def _sep(clave: str) -> tuple[str, str]:
    b, c = clave.split("|", 1)
    return b, c


def _filas_cualitativas(cualis: Mapping[str, dict]) -> tuple[list, list, list]:
    temas: list[dict] = []
    citas: list[dict] = []
    ficha: list[dict] = []
    for bid in sorted(cualis):
        pub = cualis[bid]["publica"]
        n = 0

        def cita(seccion, texto, plataforma, superficie, *, registro=None,
                 campo=None, fila_id=None, signo=None, postura=None,
                 reactivo=None, con_fuente=None):
            nonlocal n
            n += 1
            citas.append({"cita_id": f"{bid}:{n}", "brand_id": bid,
                          "seccion": seccion, "registro": registro,
                          "campo": campo, "fila_id": fila_id, "signo": signo,
                          "postura": postura, "plataforma": plataforma,
                          "superficie": superficie, "reactivo": reactivo,
                          "con_fuente": con_fuente, "texto": texto})

        def de_grupo(seccion, fila, *, registro=None, campo=None):
            c = fila.get("cita")
            if c:
                cita(seccion, c["texto"], c["platform"], c["superficie"],
                     registro=registro, campo=campo, fila_id=fila["fila_id"],
                     signo=fila.get("signo"), reactivo=c["reactivo"],
                     con_fuente=c["con_fuente"])

        def tema(seccion, fila, *, registro=None, campo=None):
            temas.append({"brand_id": bid, "seccion": seccion,
                          "registro": registro, "campo": campo,
                          **{k: fila.get(k) for k in COLUMNAS_CSV["csv/temas.csv"][5:]}})
            temas[-1]["fila_id"] = fila["fila_id"]

        for registro in REGISTROS:
            bloque = (pub["como_te_describen"] or {}).get(registro)
            if not bloque:
                continue
            for s in bloque["superficies"]:
                cita("primera_oracion", s["primera_oracion"], s["platform"],
                     s["superficie"], registro=registro, con_fuente=s["con_fuente"])
            for campo in CAMPOS_DESCRIPCION:
                for f in bloque[campo]:
                    tema("descripcion", f, registro=registro, campo=campo)
                    de_grupo("descripcion", f, registro=registro, campo=campo)
        for lente in (pub["conviene"] or {}).get("lentes", []):
            for v in lente["veredictos"]:
                cita("veredicto", v["cita"], v["platform"], v["superficie"],
                     registro=lente["id"], postura=v["postura"],
                     con_fuente=v["con_fuente"])
            for col in lente["columnas"]:
                for f in col["filas"]:
                    tema("conviene", f, registro=lente["id"], campo=col["clave"])
                    de_grupo("conviene", f, registro=lente["id"], campo=col["clave"])
        for f in pub["atributos_y_defectos"]:
            tema("atributo", f)
            de_grupo("atributo", f)
            for r in f["respuestas"]:
                c = r["cita"]
                cita("atributo_respuesta", c["texto"], r["platform"],
                     r["superficie"], fila_id=f["fila_id"], signo=r["signo"],
                     reactivo=c["reactivo"], con_fuente=c["con_fuente"])
        fi = pub["ficha_segun_ias"]
        for campo in CAMPOS_FICHA:
            for plat, celda_ in (fi["matriz"].get(campo) or {}).items():
                ficha.append({"brand_id": bid, "origen": "matriz", "campo": campo,
                              "plataforma": plat, "valor": celda_["valor"]})
        for plat, canal in fi["canales"].items():
            if canal.get("sitio"):
                ficha.append({"brand_id": bid, "origen": "canal",
                              "campo": "sitio_web", "plataforma": plat,
                              "valor": canal["sitio"]})
            for o in canal["otros"]:
                ficha.append({"brand_id": bid, "origen": "canal",
                              "campo": "otro_canal", "plataforma": plat,
                              "valor": o})
    return temas, citas, ficha


def tablas_csv(dimensiones: Mapping[str, dict], comunes: Mapping[str, Any],
               cualitativas: Mapping[str, dict]) -> dict[str, list[dict]]:
    """Las filas de cada CSV, derivadas de los JSON. Es la ÚNICA definición del
    espejo: quien escribe el paquete la usa con `texto_csv`, y el validador
    compara cada CSV con lo que esto produce."""
    out: dict[str, list[dict]] = {k: [] for k in COLUMNAS_CSV}
    for archivo in DIMENSIONES:
        d = dimensiones.get(archivo)
        if d is None:
            continue
        dim = DIMENSIONES[archivo]
        out["csv/puntajes.csv"] += [dict(f) for f in d["puntajes"]]
        for clave in sorted(d["superficies"]):
            b, c = _sep(clave)
            out["csv/superficies.csv"] += [
                {"dimension": dim, "brand_id": b, "category_id": c, **s}
                for s in d["superficies"][clave]]
        for clave in sorted(d.get("apertura", {})):
            b, c = _sep(clave)
            out["csv/apertura.csv"] += [
                {"brand_id": b, "category_id": c, **a} for a in d["apertura"][clave]]
        out["csv/sin_menciones.csv"] += [
            {"dimension": dim, "category_id": c, "brand_id": b}
            for c, b in d["sin_menciones"]]
        conteos = d.get(CONTEO_DE_DIMENSION.get(archivo, ""), {})
        for clave in sorted(conteos):
            b, c = _sep(clave)
            out["csv/conteos.csv"].append(
                {"dimension": dim, "brand_id": b, "category_id": c, **conteos[clave]})
    for bid in sorted(comunes.get("fuentes", {})):
        out["csv/fuentes.csv"] += [{"brand_id": bid, **f}
                                   for f in comunes["fuentes"][bid]]
    out["csv/oficiales.csv"] = [dict(o) for o in comunes.get("oficiales", [])]
    for bid in sorted(comunes.get("preguntas_conviene", {})):
        for registro, textos in comunes["preguntas_conviene"][bid].items():
            out["csv/preguntas_conviene.csv"] += [
                {"brand_id": bid, "registro": registro, "texto": t} for t in textos]
    out["csv/preguntas.csv"] = [dict(p) for p in comunes.get("preguntas", [])]
    temas, citas, ficha = _filas_cualitativas(cualitativas)
    out["csv/temas.csv"], out["csv/citas.csv"], out["csv/ficha.csv"] = temas, citas, ficha
    return out


# ------------------------------------------- de la salida del panel al paquete

#: Lo que se borra en cualquier nivel de la zona cualitativa.
_BORRAR_EN_CUALITATIVA = ("response_id", "response_ids", "pos_char", "largo")
_RAIZ_CUALITATIVA = ("brand_id", "publica", "nombres_de_superficie",
                     "nombres_de_perfil")


def _sin_claves(nodo: Any, claves: tuple[str, ...]) -> Any:
    if isinstance(nodo, dict):
        return {k: _sin_claves(v, claves) for k, v in nodo.items() if k not in claves}
    if isinstance(nodo, list):
        return [_sin_claves(v, claves) for v in nodo]
    return nodo


def depurar_cualitativa(salida: Mapping[str, Any]) -> dict[str, Any]:
    """La zona cualitativa de una marca tal como va al paquete, a partir de la
    salida PÚBLICA del panel (`ficha_para_pantalla(..., es_de_la_organizacion=False,
    decisiones=<las vigentes>)`). Función pura:

    * deja solo `brand_id`, `publica`, `nombres_de_superficie` y
      `nombres_de_perfil` (fuera `predicado`; `privada` y `ocultos` no
      existen en la salida pública, y si llegaran también se van);
    * borra `response_id`, `response_ids`, `pos_char` y `largo` en todo nivel;
    * quita `telefonos` y `correos` de cada canal de la ficha según las IA, y
      de `otros` los valores que parecen un teléfono o un correo.
    """
    out = _sin_claves({k: salida[k] for k in _RAIZ_CUALITATIVA if k in salida},
                      _BORRAR_EN_CUALITATIVA)
    fi = out.get("publica", {}).get("ficha_segun_ias") or {}
    for canal in (fi.get("canales") or {}).values():
        canal.pop("telefonos", None)
        canal.pop("correos", None)
        canal["otros"] = [o for o in canal.get("otros", [])
                          if not (_CORREO.search(o) or _parece_telefono(o))]
    return out


# ------------------------------------------------------------------- reglas

#: Decimales del percentil publicado: el panel lo muestra entero, y más
#: decimales solo serían ruido de la división.
DECIMALES_DEL_PERCENTIL = 2


def percentil_publicado(p: float | None) -> float | None:
    return None if p is None else round(p, DECIMALES_DEL_PERCENTIL)


#: Los dos textos que acompañan a todo paquete, para quien lo recibe sin el
#: repositorio. Son fijos: dos exportaciones de los mismos datos dan los
#: mismos bytes.
LEAME = "LEAME.md"
LICENCIA = "LICENCIA.md"
URL_DEL_FORMATO = ("https://github.com/artool-spa/artool-segunlaia/blob/main/"
                   "docs/PAQUETE_DE_DATOS.md")
ATRIBUCION = "Según la IA, de Artool (https://segunlaia.artool.cl)"
URL_LICENCIA = "https://creativecommons.org/licenses/by-nc/4.0/deed.es"
TEXTOS_DEL_PAQUETE: dict[str, str] = {
    LEAME: f"""# Paquete de datos de Según la IA

Una medición de Según la IA en archivos: cómo describen las plataformas de IA
generativa a marcas chilenas, con los puntajes por marca y por plataforma, las
fuentes que cada IA citó y el análisis cualitativo, con las respuestas de las
IA en fragmentos citados. Los JSON los lee el panel; los CSV de `csv/` son las
mismas tablas para abrir en una planilla, R o pandas. `manifiesto.json` dice
qué medición es y trae la sha256 de cada archivo.

Licencia: CC BY-NC 4.0 (atribución, sin uso comercial); ver `LICENCIA.md`.
Atribución sugerida: «{ATRIBUCION}».

El formato, archivo por archivo y columna por columna:
<{URL_DEL_FORMATO}>
""",
    LICENCIA: f"""# Licencia de los datos

Los datos de este paquete están bajo la licencia Creative Commons
Atribución-NoComercial 4.0 Internacional (CC BY-NC 4.0):
<{URL_LICENCIA}>.

Se pueden copiar, redistribuir y adaptar con fines no comerciales, dando la
atribución. Atribución sugerida:

> {ATRIBUCION}

La licencia cubre la compilación: los puntajes, las clasificaciones y la
estructura de los datos. Los fragmentos de respuestas de IA y las URL citadas
se incluyen como cita y siguen sujetos a sus propias condiciones.

Copyright (c) 2026 Artool SpA.
""",
}

ARCHIVOS_COMUNES = {
    "comunes/fuentes.json": ("fuentes", FUENTES),
    "comunes/oficiales.json": ("oficiales", OFICIALES),
    "comunes/preguntas_conviene.json": ("preguntas_conviene", PREGUNTAS_CONVIENE),
    "comunes/preguntas.json": ("preguntas", PREGUNTAS),
    "comunes/grupos.json": ("grupos", GRUPOS),
    "comunes/redirecciones.json": ("redirecciones", REDIRECCIONES),
}

#: Las columnas por las que la tabla de fuentes del panel agrupa el detalle.
CLAVE_DE_FUENTE = ("plataforma", "dominio", "categoria", "oficial_marca",
                   "oficial_tipo", "oficial_clave")


def reconstruir_fuentes(detalle: Iterable[Mapping[str, Any]]) -> dict[str, list[dict]]:
    """La tabla de fuentes del panel (`comunes/fuentes.json`) a partir del
    detalle: las filas de nivel `marca`, agrupadas por marca y por
    `CLAVE_DE_FUENTE`, con `citas` = número de filas. Orden: `citas`
    descendente y luego la clave, con los nulos primero."""
    cuenta: dict[str, dict[tuple, int]] = {}
    for f in detalle:
        if f["nivel"] != "marca":
            continue
        k = tuple(f[c] for c in CLAVE_DE_FUENTE)
        por = cuenta.setdefault(f["brand_id"], {})
        por[k] = por.get(k, 0) + 1
    return {bid: [dict(zip(CLAVE_DE_FUENTE, k), citas=n) for k, n in sorted(
                por.items(), key=lambda kv: (-kv[1], [("" if x is None else "~" + x)
                                                      for x in kv[0]]))]
            for bid, por in sorted(cuenta.items())}


def puestos_publicados(puntajes: Mapping[str, float],
                       decimales: int = DECIMALES_DEL_PUESTO
                       ) -> dict[str, tuple[int, list[str], float]]:
    """`{brand_id: (posicion_categoria, empatada_con, percentil_en_categoria)}`
    de las marcas CON menciones de un rubro, con la regla del panel
    (`sin_menciones.puestos_por_puntaje`): puesto estricto sobre el puntaje
    redondeado a `decimales` (solo los idénticos comparten puesto y el
    siguiente salta: 1, 1, 3) y percentil de Hazen con el rango medio de los
    idénticos. Un test exige que coincida con la del panel."""
    redondo = {b: round(p, decimales) for b, p in puntajes.items()}
    n = len(redondo)
    out = {}
    for b, p in redondo.items():
        mejores = sum(1 for q in redondo.values() if q > p)
        iguales = sorted(x for x, q in redondo.items() if q == p and x != b)
        rango = mejores + 1 + len(iguales) / 2.0
        out[b] = (mejores + 1, iguales, (n - rango + 0.5) / n * 100.0)
    return out


def _puestos(nombre: str, obj: Mapping, errores: list[str]) -> None:
    """Puesto, empate y percentil de cada fila son los publicados: nulos (y
    sin empate) para las marcas sin menciones; para las demás, los de
    `puestos_publicados` entre las marcas con menciones de su rubro. El
    puntaje va vacío exactamente en las marcas sin menciones, también en su
    desglose por plataforma: el 0 de la escala es balance o tono neutro."""
    sin = {(c, b) for c, b in obj.get("sin_menciones") or []}
    for i, f in enumerate(obj["puntajes"]):
        vacio = f["puntaje"] is None
        if vacio != ((f["category_id"], f["brand_id"]) in sin):
            errores.append(f"{nombre}:.puntajes[{i}]: el puntaje va vacío si y solo si "
                           "la marca no tiene menciones")
    for c, b in sorted(sin):
        for j, s in enumerate((obj.get("superficies") or {}).get(f"{b}|{c}") or []):
            if s.get("puntaje") is not None:
                errores.append(f"{nombre}:.superficies.{b}|{c}[{j}]: una marca sin "
                               "menciones no tiene puntaje por plataforma")
    por_rubro: dict[str, dict[str, float]] = {}
    for f in obj["puntajes"]:
        if (f["category_id"], f["brand_id"]) not in sin and f["puntaje"] is not None:
            por_rubro.setdefault(f["category_id"], {})[f["brand_id"]] = f["puntaje"]
    esperado = {c: puestos_publicados(pts) for c, pts in por_rubro.items()}
    for i, f in enumerate(obj["puntajes"]):
        ruta = f"{nombre}:.puntajes[{i}]"
        if (f["category_id"], f["brand_id"]) in sin:
            if (f["posicion_categoria"] is not None or f["empatada_con"]
                    or f["percentil_en_categoria"] is not None):
                errores.append(f"{ruta}: una marca sin menciones no tiene puesto, "
                               "empate ni percentil")
            continue
        if f["puntaje"] is None:
            continue  # ya informado arriba
        pos, emp, pct = esperado[f["category_id"]][f["brand_id"]]
        if f["posicion_categoria"] != pos or sorted(f["empatada_con"]) != emp:
            errores.append(f"{ruta}: puesto {f['posicion_categoria']} y empate "
                           f"{f['empatada_con']}; el publicado es {pos} y {emp}")
        # Publicado con `DECIMALES_DEL_PERCENTIL`; un paquete anterior lo trae
        # sin redondear, y también vale.
        pc = f["percentil_en_categoria"]
        if pc is None or abs(pc - pct) > 0.5 * 10 ** -DECIMALES_DEL_PERCENTIL + 1e-9:
            errores.append(f"{ruta}: percentil {pc}; el publicado es {pct}")


def id_de_pregunta(nivel: str, sujeto: str, reactivo_id: str, registro: str) -> str:
    """`<nivel>:<brand_id o category_id>:<reactivo_id>-<registro>`. Cada uno
    tiene un solo texto en una medición."""
    return f"{nivel}:{sujeto}:{reactivo_id}-{registro}"


def respuesta_ref(sal: bytes, response_id: str) -> str:
    """El identificador opaco de una respuesta dentro de un paquete: HMAC-SHA256
    del identificador real con una sal secreta, nueva para cada paquete y que
    no se publica. Sin la sal no se puede derivar ni invertir."""
    if len(sal) < 16:
        raise ValueError("la sal debe tener al menos 16 bytes")
    return "r" + hmac.new(sal, response_id.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def _claves_prohibidas(nodo: Any, ruta: str, ctx: _Ctx,
                       permitidas: frozenset = frozenset()) -> None:
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            if k in CLAVES_PROHIBIDAS and k not in permitidas:
                ctx.error(f"{ruta}.{k}", f"clave prohibida ({CLAVES_PROHIBIDAS[k]})")
            _claves_prohibidas(v, f"{ruta}.{k}", ctx, permitidas)
    elif isinstance(nodo, list):
        for i, v in enumerate(nodo):
            _claves_prohibidas(v, f"{ruta}[{i}]", ctx, permitidas)


def _detalle(filas: Any, ctx: _Ctx) -> None:
    """Las reglas de fila del detalle de fuentes que el esquema no expresa."""
    if not isinstance(filas, list):
        return
    for i, f in enumerate(filas):
        if not isinstance(f, dict):
            continue
        r = f"[{i}]"
        if f.get("nivel") == "marca" and not (f.get("brand_id") and f.get("category_id") is None):
            ctx.error(r, "una fila de nivel marca lleva brand_id y category_id nulo")
        if f.get("nivel") == "categoria" and not (f.get("category_id") and f.get("brand_id") is None):
            ctx.error(r, "una fila de nivel categoria lleva category_id y brand_id nulo")
        if (f.get("url") is None) != (f.get("estado_url") == "pendiente"):
            ctx.error(r, "url es nula si y solo si estado_url es pendiente")
        _oficial(f, r, ctx)
        if f.get("nivel") == "categoria" and f.get("oficial_marca") is not None:
            ctx.error(r, "una fila de nivel categoria no tiene fuente oficial")


def _oficial(f: Mapping, ruta: str, ctx: _Ctx) -> None:
    ofi = [f.get(c) is None for c in ("oficial_marca", "oficial_tipo", "oficial_clave")]
    if len(set(ofi)) > 1:
        ctx.error(ruta, "oficial_marca, oficial_tipo y oficial_clave van juntos")
    if not ofi[0] and f.get("categoria") != "corp_propia":
        ctx.error(ruta, "solo una fuente corp_propia tiene fuente oficial")


def _contacto(cuali: dict, ctx: _Ctx) -> None:
    """Ni correos en la ficha según las IA ni teléfonos en sus canales."""
    fi = cuali.get("publica", {}).get("ficha_segun_ias") or {}

    def textos(n, ruta):
        if isinstance(n, str):
            yield ruta, n
        elif isinstance(n, dict):
            for k, v in n.items():
                yield from textos(v, f"{ruta}.{k}")
        elif isinstance(n, list):
            for i, v in enumerate(n):
                yield from textos(v, f"{ruta}[{i}]")

    for ruta, t in textos(fi, ".publica.ficha_segun_ias"):
        if _CORREO.search(t):
            ctx.error(ruta, "correo de contacto")
    for ruta, t in textos(fi.get("canales", {}), ".publica.ficha_segun_ias.canales"):
        if _parece_telefono(t):
            ctx.error(ruta, "teléfono de contacto")


def validar_documento(nombre: str, obj: Any) -> list[str]:
    """Los errores de UN archivo JSON del paquete, por su ruta dentro del
    paquete (`visibilidad.json`, `cualitativa/<marca>.json`, …). Sirve para
    validar antes de escribir."""
    ctx = _Ctx(nombre, [])
    _claves_prohibidas(obj, "", ctx, PERMITIDAS_EN.get(nombre, frozenset()))
    base = nombre.removesuffix(".json")
    if base in DIMENSIONES:
        esquema_de_dimension(base).validar(obj, "", ctx)
        if isinstance(obj, dict):
            for i, f in enumerate(obj.get("puntajes") or []):
                if isinstance(f, dict) and f.get("dimension") != DIMENSIONES[base]:
                    ctx.error(f".puntajes[{i}].dimension",
                              f"debe ser {DIMENSIONES[base]!r} en {nombre}")
    elif nombre in ARCHIVOS_COMUNES:
        ARCHIVOS_COMUNES[nombre][1].validar(obj, "", ctx)
        if nombre == "comunes/fuentes.json" and isinstance(obj, dict):
            for bid, filas in obj.items():
                for i, f in enumerate(filas if isinstance(filas, list) else []):
                    if isinstance(f, dict):
                        _oficial(f, f".{bid}[{i}]", ctx)
    elif nombre == "medicion.json":
        MEDICION.validar(obj, "", ctx)
    elif nombre == "manifiesto.json":
        MANIFIESTO.validar(obj, "", ctx)
    elif re.fullmatch(r"cualitativa/[a-z0-9_-]+\.json", nombre):
        CUALITATIVA.validar(obj, "", ctx)
        if isinstance(obj, dict):
            _contacto(obj, ctx)
            if obj.get("brand_id") != base.split("/", 1)[1]:
                ctx.error(".brand_id", "no coincide con el nombre del archivo")
    else:
        ctx.error("", "archivo fuera de la estructura del paquete")
    return ctx.errores


def _grupos_y_ocultas(comunes: Mapping, marcas: set, rubros: set,
                      errores: list[str]) -> None:
    """La pertenencia a grupos, los oficiales y las redirecciones.

    * Las claves de `del_grupo` son marcas del paquete; sus miembros pueden
      no serlo (se publica de ellos solo nombre y oficiales).
    * Toda marca del paquete y todo miembro de un grupo tiene nombre (el de
      la configuración de marcas: el sitio lo muestra en las fuentes).
    * `oficiales.json` trae solo marcas del paquete o miembros de un grupo, y
      todo miembro tiene oficiales o figura en `sin_oficiales`.
    * Una redirección es de una marca que no está en el paquete, hacia un
      rubro del manifiesto. De ella no va nada más, salvo que sea miembro del grupo
      de una marca del paquete: el sitio muestra su nombre y sus oficiales
      en las fuentes de esa marca."""
    g = comunes["grupos"]
    miembros = {m for ms in g["del_grupo"].values() for m in ms}
    for b in g["del_grupo"]:
        if b not in marcas:
            errores.append(f"comunes/grupos.json:.del_grupo.{b}: marca sin fila en visibilidad.json")
    for b, ms in g["del_grupo"].items():
        if b in ms:
            errores.append(f"comunes/grupos.json:.del_grupo.{b}: una marca no es de su propio grupo")
    for b in sorted((marcas | miembros) - set(g["nombres"])):
        errores.append(f"comunes/grupos.json:.nombres: falta el nombre de {b!r}")
    for b in sorted(set(g["nombres"]) - marcas - miembros):
        errores.append(f"comunes/grupos.json:.nombres.{b}: ni del paquete ni de un grupo")
    con_oficiales = {o["brand_id"] for o in comunes["oficiales"]}
    for b in sorted(con_oficiales - marcas - miembros):
        errores.append(f"comunes/oficiales.json: marca {b!r} fuera del paquete y de sus grupos")
    sin = set(g["sin_oficiales"])
    for b in sorted(miembros - con_oficiales - sin):
        errores.append(f"comunes/grupos.json: {b!r} no tiene oficiales ni figura en sin_oficiales")
    for b in sorted(sin - miembros):
        errores.append(f"comunes/grupos.json:.sin_oficiales: {b!r} no es miembro de un grupo")
    for b in sorted(sin & con_oficiales):
        errores.append(f"comunes/grupos.json:.sin_oficiales: {b!r} sí tiene oficiales")
    for b, c in comunes["redirecciones"].items():
        if b in marcas:
            errores.append(f"comunes/redirecciones.json:.{b}: la marca está en el paquete")
        if c not in rubros:
            errores.append(f"comunes/redirecciones.json:.{b}: {c!r} no es un rubro del manifiesto")
        if (b in g["nombres"] or b in con_oficiales) and b not in miembros:
            errores.append(f"comunes/redirecciones.json:.{b}: de una marca oculta solo va el "
                           "rubro, salvo si es miembro de un grupo")


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _guardia(g: Mapping, umbral: float | None, ctx: _Ctx) -> None:
    try:
        tope = g["umbral_bloqueo"] if umbral is None else umbral
        if g["maximo"] > tope:
            ctx.error(".guardia_cobertura.maximo",
                      f"{g['maximo']} supera el umbral de bloqueo {tope}")
        if g["respuestas_sobre_umbral"]:
            ctx.error(".guardia_cobertura.respuestas_sobre_umbral",
                      "hay respuestas sobre el umbral")
        if g["respuestas_sobre_75"] > g["respuestas_medidas"]:
            ctx.error(".guardia_cobertura.respuestas_sobre_75",
                      "no puede superar las respuestas medidas")
        if not g["promedio"] <= g["maximo"] or not g["p95"] <= g["maximo"]:
            ctx.error(".guardia_cobertura", "el promedio y el p95 no pueden superar el máximo")
    except (KeyError, TypeError):
        pass  # la forma ya se informó


def validar_paquete(carpeta: str | Path, *,
                    umbral_cobertura: float | None = None) -> dict:
    """Valida un paquete completo y devuelve su manifiesto. Levanta
    `PaqueteInvalido` con todos los errores. `umbral_cobertura` reemplaza al
    umbral declarado en el manifiesto (nunca lo afloja: se usa el menor)."""
    raiz = Path(carpeta)
    errores: list[str] = []
    ctx = _Ctx("manifiesto.json", errores)
    p_man = raiz / "manifiesto.json"
    if not p_man.is_file():
        raise PaqueteInvalido(["falta manifiesto.json"])
    try:
        man = json.loads(p_man.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise PaqueteInvalido([f"manifiesto.json: no es JSON válido ({e})"]) from None
    errores += validar_documento("manifiesto.json", man)
    if not isinstance(man, dict):
        raise PaqueteInvalido(errores)
    if man.get(BANDERA_CON_RESPUESTAS) is not False:
        ctx.error(f".{BANDERA_CON_RESPUESTAS}", "un paquete de datos nunca trae respuestas")
    g = man.get("guardia_cobertura") or {}
    tope = umbral_cobertura
    if tope is not None and isinstance(g.get("umbral_bloqueo"), (int, float)):
        tope = min(tope, g["umbral_bloqueo"])
    _guardia(g, tope, ctx)

    # Integridad: todo archivo presente está declarado, y al revés.
    declarados = man.get("archivos") if isinstance(man.get("archivos"), dict) else {}
    presentes = {p.relative_to(raiz).as_posix() for p in raiz.rglob("*")
                 if p.is_file() and p.name != "manifiesto.json"}
    for ruta in sorted(presentes - set(declarados)):
        errores.append(f"{ruta}: archivo sin sha256 en el manifiesto")
    for ruta in sorted(set(declarados) - presentes):
        errores.append(f"{ruta}: declarado en el manifiesto y no está")
    for ruta in sorted(presentes & set(declarados)):
        d = declarados[ruta]
        if not isinstance(d, dict) or "sha256" not in d:
            continue  # ya informado por el esquema
        if _sha256(raiz / ruta) != d["sha256"]:
            errores.append(f"{ruta}: sha256 no calza con el manifiesto")
        if (raiz / ruta).stat().st_size != d.get("bytes"):
            errores.append(f"{ruta}: tamaño no calza con el manifiesto")

    # Los JSON, uno por uno.
    datos: dict[str, Any] = {}
    for ruta in sorted(p for p in presentes if p.endswith(".json")):
        try:
            datos[ruta] = json.loads((raiz / ruta).read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            errores.append(f"{ruta}: no es JSON válido ({e})")
            continue
        errores += validar_documento(ruta, datos[ruta])
    for ruta in sorted(p for p in presentes if not p.endswith(".json")
                       and p not in COLUMNAS_CSV and p not in TEXTOS_DEL_PAQUETE):
        errores.append(f"{ruta}: archivo fuera de la estructura del paquete")

    # El detalle de fuentes: su forma canónica es el CSV.
    detalle: list[dict] = []
    if DETALLE_CSV in presentes:
        detalle, errs = leer_csv_canonico(DETALLE_CSV, (raiz / DETALLE_CSV).read_bytes())
        errores += errs or validar_detalle(detalle)

    # Lo obligatorio.
    dims = man.get("dimensiones") or []
    for ruta in ("medicion.json", *ARCHIVOS_COMUNES, *COLUMNAS_CSV,
                 *(f"{d}.json" for d in dims)):
        if ruta not in presentes:
            errores.append(f"{ruta}: falta")
    if "visibilidad" not in dims:
        ctx.error(".dimensiones", "visibilidad es obligatoria")
    for d in DIMENSIONES:
        if d not in dims and f"{d}.json" in presentes:
            errores.append(f"{d}.json: presente y no declarada en dimensiones")

    if errores:
        raise PaqueteInvalido(errores)

    # Coherencia entre archivos.
    dimensiones = {d: datos[f"{d}.json"] for d in dims}
    vis = dimensiones["visibilidad"]
    rubros = {r["category_id"] for r in man["rubros"]}
    if len(rubros) != len(man["rubros"]):
        errores.append("manifiesto.json:.rubros: category_id repetido")
    marcas = {f["brand_id"] for f in vis["puntajes"]}
    for d, obj in dimensiones.items():
        _puestos(f"{d}.json", obj, errores)
        filas = {(f["brand_id"], f["category_id"]) for f in obj["puntajes"]}
        cats = {c for _, c in filas}
        if not cats <= rubros:
            errores.append(f"{d}.json: rubros fuera del manifiesto {sorted(cats - rubros)}")
        for clave in ("superficies", "apertura", CONTEO_DE_DIMENSION.get(d)):
            for k in (obj.get(clave) or {}) if clave else {}:
                if tuple(k.split("|", 1)) not in filas:
                    errores.append(f"{d}.json:.{clave}.{k}: sin fila en puntajes")
    if {f["category_id"] for f in vis["puntajes"]} != rubros:
        errores.append("manifiesto.json:.rubros: no coincide con los rubros de visibilidad.json")
    for ruta in presentes:
        m = re.fullmatch(r"cualitativa/(.+)\.json", ruta)
        if m and m.group(1) not in marcas:
            errores.append(f"{ruta}: marca sin fila en visibilidad.json")
    comunes = {clave: datos[ruta] for ruta, (clave, _) in ARCHIVOS_COMUNES.items()}
    preguntas = {p["pregunta_id"]: p for p in comunes["preguntas"]}
    if len(preguntas) != len(comunes["preguntas"]):
        errores.append("comunes/preguntas.json: pregunta_id repetido")
    for bid in (set(comunes["fuentes"]) | set(comunes["preguntas_conviene"])
                | {f["brand_id"] for f in detalle if f["brand_id"]}
                | {p["brand_id"] for p in preguntas.values() if p["brand_id"]}):
        if bid not in marcas:
            errores.append(f"comunes: marca {bid!r} sin fila en visibilidad.json")
    for cid in ({f["category_id"] for f in detalle if f["category_id"]}
                | {p["category_id"] for p in preguntas.values() if p["category_id"]}):
        if cid not in rubros:
            errores.append(f"comunes: rubro {cid!r} fuera del manifiesto")
    for pid, p in preguntas.items():
        if pid != id_de_pregunta(p["nivel"], p["brand_id"] or p["category_id"] or "",
                                 p["reactivo_id"], p["registro"]):
            errores.append(f"comunes/preguntas.json: {pid!r} no es id_de_pregunta de su fila")
    campos_p = ("nivel", "brand_id", "category_id", "reactivo_id", "registro")
    por_ref: dict[str, tuple] = {}
    for i, f in enumerate(detalle):
        p = preguntas.get(f["pregunta_id"])
        if p is None:
            errores.append(f"csv/fuentes_detalle.csv:[{i}]: pregunta_id sin fila en preguntas.json")
        elif any(p[c] != f[c] for c in campos_p):
            errores.append(f"csv/fuentes_detalle.csv:[{i}]: no coincide con su pregunta")
        sello = (f["pregunta_id"], f["plataforma"], f["repeticion"])
        if por_ref.setdefault(f["respuesta_ref"], sello) != sello:
            errores.append(f"csv/fuentes_detalle.csv:[{i}]: respuesta_ref con dos preguntas, "
                           "plataformas o repeticiones")
    _grupos_y_ocultas(comunes, marcas, rubros, errores)
    if reconstruir_fuentes(detalle) != comunes["fuentes"]:
        errores.append("comunes/fuentes.json: no es la agregación de csv/fuentes_detalle.csv")

    # El espejo CSV, byte a byte contra lo que derivan los JSON.
    cualis = {re.fullmatch(r"cualitativa/(.+)\.json", r).group(1): v
              for r, v in datos.items() if r.startswith("cualitativa/")}
    esperado = tablas_csv(dimensiones, comunes, cualis)
    for ruta, columnas in COLUMNAS_CSV.items():
        contenido = (raiz / ruta).read_bytes()
        try:
            cab = next(csv.reader(io.StringIO(contenido.decode("utf-8"))), [])
        except UnicodeDecodeError:
            errores.append(f"{ruta}: no es UTF-8")
            continue
        for c in cab:
            if c in CLAVES_PROHIBIDAS and c not in PERMITIDAS_EN.get(ruta, ()):
                errores.append(f"{ruta}: columna prohibida {c!r} ({CLAVES_PROHIBIDAS[c]})")
            elif c not in columnas:
                errores.append(f"{ruta}: columna {c!r} fuera de la lista blanca")
        if tuple(cab) != columnas:
            errores.append(f"{ruta}: las columnas deben ser {list(columnas)}")
        elif ruta in CSV_CANONICOS:
            continue  # ya leído y validado como tabla canónica
        elif contenido != texto_csv(columnas, esperado[ruta]):
            errores.append(f"{ruta}: no es el espejo de los JSON")
    if errores:
        raise PaqueteInvalido(errores)
    return man


def leer_csv_canonico(ruta: str, contenido: bytes) -> tuple[list[dict], list[str]]:
    """Las filas tipadas de un CSV canónico (`CSV_CANONICOS`) y los errores de
    forma. Convención inversa de `celda`: campo vacío = `null`; columnas
    enteras = dígitos; el resto, texto. No hay texto vacío en estas tablas, así
    que el vacío no es ambiguo. Exige además que el archivo esté escrito
    exactamente como lo escribe `texto_csv`."""
    columnas = COLUMNAS_CSV[ruta]
    enteros = CSV_CANONICOS[ruta]
    try:
        lector = csv.reader(io.StringIO(contenido.decode("utf-8"), newline=""))
        cab = next(lector, [])
        filas_crudas = list(lector)
    except (UnicodeDecodeError, csv.Error) as e:
        return [], [f"{ruta}: no se puede leer ({e})"]
    if tuple(cab) != columnas:
        return [], []  # lo informa la revisión de columnas
    errores: list[str] = []
    filas = []
    for i, cruda in enumerate(filas_crudas):
        if len(cruda) != len(columnas):
            errores.append(f"{ruta}:[{i}]: {len(cruda)} campos, se esperaban {len(columnas)}")
            continue
        fila: dict[str, Any] = {}
        for c, v in zip(columnas, cruda):
            if v == "":
                fila[c] = None
            elif c in enteros:
                if not re.fullmatch(r"-?\d+", v):
                    errores.append(f"{ruta}:[{i}].{c}: {v!r} no es un entero")
                fila[c] = int(v) if re.fullmatch(r"-?\d+", v) else v
            else:
                fila[c] = v
        filas.append(fila)
    if not errores and texto_csv(columnas, filas) != contenido:
        errores.append(f"{ruta}: no está escrito en la forma canónica")
    return filas, errores


def validar_detalle(filas: list[dict]) -> list[str]:
    """Los errores de las filas del detalle de fuentes, una por una (sin la
    coherencia con el resto del paquete, que hace `validar_paquete`)."""
    ctx = _Ctx(DETALLE_CSV, [])
    FUENTES_DETALLE.validar(filas, "", ctx)
    _detalle(filas, ctx)
    return ctx.errores


def json_canonico(obj: Any) -> bytes:
    """Cómo se escribe cada JSON del paquete: UTF-8 sin escapar acentos,
    claves ordenadas, sangría de 1 y salto de línea final. Dos exportaciones
    de los mismos datos dan los mismos bytes (y la misma sha256)."""
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1)
            + "\n").encode("utf-8")


def escribir_paquete(carpeta: str | Path, *, manifiesto: Mapping[str, Any],
                     medicion: Mapping[str, Any], dimensiones: Mapping[str, dict],
                     comunes: Mapping[str, Any],
                     cualitativas: Mapping[str, dict]) -> dict:
    """Escribe un paquete en `carpeta` (que debe estar vacía o no existir) y lo
    valida. `manifiesto` trae todo menos `archivos`, `dimensiones` y la
    bandera, que se calculan aquí. `comunes` es `{"fuentes", "oficiales", "grupos", "redirecciones",
    "preguntas_conviene", "preguntas", "fuentes_detalle"}`; `fuentes_detalle`
    son las filas del detalle, que se escriben solo como CSV. Devuelve el
    manifiesto."""
    raiz = Path(carpeta)
    if raiz.exists() and any(raiz.iterdir()):
        raise ValueError(f"{raiz} no está vacía")
    # Los objetos, tal como se leerán del disco (claves ordenadas): el espejo
    # CSV se deriva de ellos y el validador lo deriva de los JSON leídos; un
    # dict en otro orden daría otro orden de filas en el CSV.
    canon = lambda o: json.loads(json_canonico(o))  # noqa: E731
    medicion = canon(medicion)
    dimensiones = {d: canon(o) for d, o in dimensiones.items()}
    comunes = {**{k: canon(v) for k, v in comunes.items() if k != "fuentes_detalle"},
               "fuentes_detalle": comunes["fuentes_detalle"]}
    cualitativas = {b: canon(o) for b, o in cualitativas.items()}
    contenidos: dict[str, bytes] = {"medicion.json": json_canonico(medicion)}
    for d, obj in dimensiones.items():
        contenidos[f"{d}.json"] = json_canonico(obj)
    for ruta, (clave, _) in ARCHIVOS_COMUNES.items():
        contenidos[ruta] = json_canonico(comunes[clave])
    for bid, obj in cualitativas.items():
        contenidos[f"cualitativa/{bid}.json"] = json_canonico(obj)
    for ruta, filas in tablas_csv(dimensiones, comunes, cualitativas).items():
        if ruta not in CSV_CANONICOS:
            contenidos[ruta] = texto_csv(COLUMNAS_CSV[ruta], filas)
    contenidos[DETALLE_CSV] = texto_csv(COLUMNAS_CSV[DETALLE_CSV], comunes["fuentes_detalle"])
    for ruta, texto in TEXTOS_DEL_PAQUETE.items():
        contenidos[ruta] = texto.encode("utf-8")
    man = {**manifiesto,
           "dimensiones": [d for d in DIMENSIONES if d in dimensiones],
           BANDERA_CON_RESPUESTAS: False,
           "archivos": {r: {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
                        for r, b in sorted(contenidos.items())}}
    contenidos["manifiesto.json"] = json_canonico(man)
    for ruta, b in contenidos.items():
        (raiz / ruta).parent.mkdir(parents=True, exist_ok=True)
        (raiz / ruta).write_bytes(b)
    return validar_paquete(raiz)


def linea_de_paquete_valido(man: dict) -> str:
    """La línea con que termina una validación exitosa.

    Con el umbral por omisión (1) la cobertura es un dato; con un umbral
    menor, la línea lo muestra."""
    g = man["guardia_cobertura"]
    nota = ("dato informativo" if g["umbral_bloqueo"] >= 1
            else f"umbral de bloqueo: {g['umbral_bloqueo']:.0%}")
    return (f"paquete válido: esquema {man['esquema_version']}, "
            f"{len(man['rubros'])} rubros, {len(man['archivos'])} archivos; "
            f"cobertura máxima de las citas sobre una respuesta: {g['maximo']:.1%} ({nota})")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("uso: python -m segunlaia.paquete_de_datos.esquema <carpeta>", file=sys.stderr)
        return 2
    try:
        man = validar_paquete(argv[0])
    except PaqueteInvalido as e:
        print(e, file=sys.stderr)
        return 1
    print(linea_de_paquete_valido(man))
    return 0


if __name__ == "__main__":
    sys.exit(main())
