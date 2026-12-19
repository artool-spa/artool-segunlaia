"""El botón de opinar del panel piloto (contrato C13).

**La regla central: lo que manda el cliente y lo que deriva el servidor.**
El navegador manda `tipo`, `comentario`, `cita`, `ruta`, el par
`viewport`/`user_agent` y —solo cuando opina sobre una mención concreta— el
par `response_id`/`pos_char`. Todo lo que identifica QUIÉN escribió y SOBRE
QUÉ MEDICIÓN lo escribió lo pone el servidor:

    autor_email        del token verificado
    autor_es_invitado  del dominio de ese correo
    run_id             de la configuración del store
    matcher_version    ídem
    escenario_pesos    ídem
    brand_id           parseado de `ruta` y VALIDADO contra las marcas que existen
    category_id        derivado de la marca, o parseado y validado
    plataforma         parseada y validada contra las superficies declaradas
    ancla_id           sha256(run_id|response_id|brand_id|pos_char), con
                       `run_id` y `brand_id` del servidor y el par del
                       cliente VALIDADO contra las respuestas de la celda

**El par de la mención no es una excepción a la regla: es la regla.** Cuál
de las menciones de la pantalla tiene delante la persona no está en el
token ni en la dirección, y nadie más que el navegador puede señalarlo.
Pero señalar no es declarar: `_ancla` busca ese `(response_id, pos_char)`
en las respuestas de esa celda y, si no está, **no escribe el ancla y deja
dicho por qué**. Los otros dos componentes del hash los sigue poniendo el
servidor, así que ni con un par válido se puede archivar un reporte contra
otra marca o contra otra corrida.

No es una precaución de estilo. Si el cliente pudiera declarar la corrida,
un comentario quedaría atribuido a una medición que nadie vio: alguien
escribiría «este número está mal» y la fila diría que habla de un `run_id`
que no es el que tenía en pantalla. Lo mismo con la marca — un comentario
sobre Falabella archivado contra otra marca es peor que un comentario
perdido, porque se lee como un hallazgo.

Por eso `_leer` toma SOLO las claves que acepta y las demás las ignora: un
`autor_email` o un `run_id` que venga en el cuerpo no es un error de
validación, es basura que no llega a ninguna parte. Hay un test adversario
que lo exige.

**La imagen la sube el SERVIDOR.** El navegador postea el PNG a este
endpoint; acá se valida tipo y tamaño y recién entonces se escribe en
`gs://mi-proyecto-feedback`. Nada de URLs firmadas al cliente: eso
sacaría del servidor la capacidad de escribir y con ella el único punto
donde se valida qué entra al bucket. En la fila de C13 va la RUTA del
objeto, nunca la imagen, y el nombre del objeto es derivado y no adivinable
—`feedback/AAAA/MM/DD/<32 hex>.png`— porque un `falabella-2026-10-01.png`
sería una pista de qué cliente hay adentro para cualquiera que viera un
listado.

**Si la imagen falla, el comentario se guarda igual.** La subida va
envuelta y su fracaso queda ANOTADA en la fila (`imagen_fallo`) y dicha en
la respuesta. Perder el texto por perder la foto sería absurdo. En local no
hay credenciales de escritura al bucket y está bien: ese es exactamente el
camino degradado, y ningún test escribe en GCS de verdad.

**Pero lo que se ANOTA no es lo que dijo la librería.** `imagen_fallo` y
`ancla_fallo` son las dos columnas que nacen de una excepción ajena, y el
`str()` de una excepción de `google-cloud-*` puede traer una URL firmada o
un encabezado de autorización. La regla es la de los cuatro equipos: si el
texto no lo escribimos nosotros, no se guarda. Lo que entra a esas dos
columnas es un motivo de una lista cerrada —ver «Por qué falló algo de
AFUERA» más abajo— más el tipo de la excepción. **La respuesta HTTP no
cambia por esto:** ya era un aviso fijo escrito acá, y lo sigue siendo.

**El texto es entrada no confiable.** Lo escriben personas de fuera de la
empresa. Este módulo no lo renderiza, no lo interpreta y **no importa
`markdown.py`** — ese renderer existe para las respuestas de los LLM, no
para lo que escribe un invitado. Quien lo muestre después lo escapa; hay un
test que exige que la dependencia no aparezca.

**Lo que este módulo NO puede hacer bien, declarado.** El límite de
frecuencia y la idempotencia viven en memoria del proceso. Con más de una
instancia de Cloud Run son por instancia: un doble clic cae en la misma
conexión y se frena, pero dos envíos repartidos entre dos instancias no se
ven. Para un botón de opinar de un piloto de pocas personas alcanza; la
alternativa es una pieza de infraestructura compartida para un botón. Está
reportado al operador.

**Y el código HTTP del límite de frecuencia es 422 y no 429**, porque el
enum de códigos del envelope C5 está cerrado y no incluye uno para esto. Agregarlo
es un cambio de C5 y no se hace desde acá.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from fastapi import Depends, Request
from starlette.concurrency import run_in_threadpool

from segunlaia import entorno as _entorno
from segunlaia.api.auth import dominio_permitido
from segunlaia.api.errors import ApiError
from segunlaia.api.panel import vocabulario

# ── Dónde cae ─────────────────────────────────────────────────────────────

TABLA_FEEDBACK = _entorno.tabla("feedback_panel")

# Creado y verificado a mano el 2026-10-01: mismo `location` que el dataset
# y que Cloud Run (SOUTHAMERICA-WEST1), `public_access_prevention` en
# `enforced`, acceso uniforme, soft delete de 7 días, y sin `allUsers` ni
# `allAuthenticatedUsers` en IAM. **Nunca público y nunca un link
# permanente:** para mostrar una imagen después la sirve el servidor o una
# URL firmada de vida corta, y eso no vive acá.
BUCKET_IMAGENES = _entorno.bucket_de_feedback()

# C13. Una fila por comentario. `imagen_objeto` es la RUTA del objeto.
FEEDBACK_SCHEMA = [
    {"name": "feedback_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "creado_at", "type": "TIMESTAMP", "mode": "REQUIRED"},
    {"name": "tipo", "type": "STRING", "mode": "REQUIRED"},
    {"name": "comentario", "type": "STRING", "mode": "REQUIRED"},
    {"name": "cita", "type": "STRING", "mode": "NULLABLE"},
    # La ruta TAL COMO la reportó el navegador, se haya podido interpretar o
    # no. Es lo único que queda de una pantalla que el servidor no reconoce,
    # y `ruta_reconocida` dice si los tres campos derivados valen algo o si
    # son nulos porque nadie pudo leer la dirección.
    {"name": "ruta", "type": "STRING", "mode": "REQUIRED"},
    {"name": "ruta_reconocida", "type": "BOOL", "mode": "REQUIRED"},
    {"name": "vista", "type": "STRING", "mode": "NULLABLE"},
    {"name": "brand_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "category_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "plataforma", "type": "STRING", "mode": "NULLABLE"},
    {"name": "autor_email", "type": "STRING", "mode": "REQUIRED"},
    {"name": "autor_es_invitado", "type": "BOOL", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "matcher_version", "type": "STRING", "mode": "NULLABLE"},
    {"name": "escenario_pesos", "type": "STRING", "mode": "NULLABLE"},
    {"name": "viewport", "type": "STRING", "mode": "NULLABLE"},
    {"name": "user_agent", "type": "STRING", "mode": "NULLABLE"},
    {"name": "imagen_objeto", "type": "STRING", "mode": "NULLABLE"},
    {"name": "imagen_bytes", "type": "INT64", "mode": "NULLABLE"},
    {"name": "imagen_fallo", "type": "STRING", "mode": "NULLABLE"},
    # La clave estable de la mención de la que habla el comentario, cuando
    # habla de una. Ver la sección «El ancla» más abajo: NO es `mencion_id`,
    # que lleva `matcher_version` adentro y se regenera con cada versión de
    # alias. `ancla_fallo` existe por la misma razón que `imagen_fallo` — sin
    # él, «este comentario no era sobre una mención» y «era sobre una mención
    # y no pude confirmar cuál» son el mismo NULL, y significan lo contrario.
    {"name": "ancla_id", "type": "STRING", "mode": "NULLABLE"},
    {"name": "ancla_fallo", "type": "STRING", "mode": "NULLABLE"},
]

# ── Los topes ─────────────────────────────────────────────────────────────
#
# Todos se RECHAZAN con un mensaje que dice cuánto entró y cuánto cabe.
# Ninguno recorta: un comentario truncado en silencio se lee como un
# comentario que la persona dejó a medias.

TOPE_COMENTARIO = 4_000
TOPE_CITA = 2_000
TOPE_RUTA = 500
TOPE_VIEWPORT = 40
TOPE_USER_AGENT = 400
TOPE_RESPONSE_ID = 200
TOPE_IMAGEN = 2_000_000
# El cuerpo entero. El PNG viaja en base64 —+33 %— y no hay multipart en
# este intérprete; este tope corta ANTES de parsear, para que un cuerpo
# enorme no se convierta en memoria antes de que nadie lo mire.
TOPE_CUERPO = 4_000_000

# Frecuencia por persona: una ráfaga razonable de un piloto, no un canal.
VENTANA_SEGUNDOS = 600
ENVIOS_POR_VENTANA = 12
# Cuánto vale una reserva de idempotencia. Cubre de sobra el doble clic y
# el reintento de quien cree que no se envió, y deja pasar un comentario
# genuinamente repetido más tarde.
IDEMPOTENCIA_SEGUNDOS = 600

TIPOS = ("texto", "clasificacion", "dato", "otro")

PNG_MAGICO = b"\x89PNG\r\n\x1a\n"


# ── El ancla: la clave que sobrevive al repoblado ─────────────────────────
#
# **El reporte más valioso que puede llegar por acá es «esta mención no es
# la marca»**, porque viene de alguien mirando la pantalla. Y es justo el
# que se pierde si se archiva contra la clave equivocada.
#
# `mencion_id` —`sha256(response_id|brand_id|mencion|matcher_version)`, C10—
# **no sirve para esto**: lleva `matcher_version` adentro a propósito, así
# que se regenera entero con cada versión de alias. Un reporte colgado de él
# apunta a nada al día siguiente, sin error y sin fila huérfana visible.
#
# `ancla_id` es la clave que usa la revisión humana de scoring y que
# sobrevive al repoblado. Sus cuatro componentes son todos ANTERIORES al
# matcher: `run_id` y `response_id` son de la captura, `brand_id` es del
# universo y `pos_char` es un offset sobre `answer_text`, que es inmutable.
#
# **Un hash que coincide «casi» no coincide.** Si el separador, el orden, la
# codificación o el formato de `pos_char` difieren en un carácter, sale un
# sha256 perfectamente válido que no se une con nada, y el síntoma es
# idéntico al de no haber guardado nada: cero filas al cruzar. Por eso esta
# definición no se escribió de memoria: se derivó de
# `segunlaia/scoring/polaridad.py::ancla_id` (rama `t2/alpha-scoring`), y
# `tests/api/panel/test_ancla_estable.py` compara las DOS implementaciones
# sobre los mismos valores, trayendo la de ellos de su fuente y no de una
# copia. Un test que compara dos fuentes es lo único que caza una
# divergencia de separador.


def ancla_id(run_id: str, response_id: str, brand_id: str,
             pos_char: int) -> str:
    """`sha256(run_id|response_id|brand_id|pos_char)`, hex de 64.

    **`pos_char` es 1-based** y entra al hash como su decimal, sin relleno.
    Es la misma convención que mide C10 y que exige
    `juez_desambiguacion.ventana`; un 0-based produciría hashes válidos que
    no unen con ninguna fila de scoring.

    No incluye la forma literal de la mención a propósito: si una versión de
    alias cambia la forma matcheada en el MISMO offset para la MISMA marca,
    el reporte sigue hablando de lo mismo y la etiqueta debe conservarse.
    """
    if pos_char < 1:
        raise ValueError(f"pos_char es 1-based; llegó {pos_char}")
    crudo = f"{run_id}|{response_id}|{brand_id}|{pos_char}"
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


# ── La ruta: de un fragmento a un contexto validado ───────────────────────


@dataclass(frozen=True)
class Contexto:
    """De qué pantalla habla un comentario, según el SERVIDOR.

    `reconocida` es false cuando el fragmento no nombra ninguna vista del
    panel **o** cuando nombra una marca, categoría o plataforma que no
    existe en esta corrida. Los dos casos dejan los campos derivados en
    nulo y el comentario se guarda igual: el texto vale aunque la dirección
    no se entienda, y un `brand_id` inventado en la fila sería peor que un
    nulo — se leería como un hallazgo sobre esa marca.
    """

    vista: str | None = None
    brand_id: str | None = None
    category_id: str | None = None
    plataforma: str | None = None
    reconocida: bool = False


def _partes(ruta: str) -> list[str] | None:
    """El fragmento partido, o `None` si no se puede ni deletrear.

    Gemela de `hashARuta` de `app.js`. **La duplicación es a propósito y
    tiene un costo conocido:** la gramática de las direcciones vive en el
    front, que es su dueño, y acá vive una lectura de esa gramática. No se
    puede evitar — el cliente no puede ser quien declare la marca— y lo que
    la sostiene es un test que fija las cuatro formas canónicas, las mismas
    que fija `test_rutas_del_panel.py` del lado del navegador.
    """
    try:
        crudo = str(ruta or "").lstrip("#").lstrip("/")
        camino = crudo.split("?", 1)[0]
        return [unquote(p) for p in camino.split("/") if p]
    except Exception:
        return None


def _categoria_de_la_ruta(ruta: str) -> str | None:
    """El `?categoria=` de una ficha de marca o de una celda, si lo trae.
    Se valida contra el dato antes de usarse (ver `_marca`)."""
    try:
        consulta = parse_qs(urlsplit("x://h/" + str(ruta or "").lstrip("#")
                                     .lstrip("/")).query)
        return (consulta.get("categoria") or [None])[0]
    except Exception:
        return None


def ruta_a_contexto(ruta: str, store: Any) -> Contexto:
    """El fragmento → qué marca, categoría y plataforma nombra, VALIDADAS.

    Validar contra el dato es la mitad que importa. Sin eso, `brand_id`
    seguiría viniendo del cliente: en vez de mandarlo en un campo lo
    mandaría escrito en la URL, que es el mismo agujero con otra forma.
    """
    partes = _partes(ruta)
    if not partes:
        return Contexto()

    if len(partes) == 1 and partes[0] in ("categorias", "ranking"):
        return Contexto(vista="grilla", reconocida=True)

    if len(partes) == 2 and partes[0] == "categoria":
        if not _categoria_existe(store, partes[1]):
            return Contexto()
        return Contexto(vista="categoria", category_id=partes[1], reconocida=True)

    if len(partes) == 2 and partes[0] == "marca":
        fila = _marca(store, partes[1], _categoria_de_la_ruta(ruta))
        if not fila:
            return Contexto()
        return Contexto(
            vista="marca", brand_id=partes[1],
            # La categoría sale de la FILA de la marca y no de la URL: es
            # un dato de la corrida, no algo que haya que creerle a nadie.
            category_id=fila.get("category_id"), reconocida=True,
        )

    if len(partes) == 4 and partes[0] == "marca" and partes[2] == "superficie":
        fila = _marca(store, partes[1], _categoria_de_la_ruta(ruta))
        if not fila or not _plataforma_declarada(partes[3]):
            return Contexto()
        return Contexto(
            vista="celda", brand_id=partes[1],
            category_id=fila.get("category_id"), plataforma=partes[3],
            reconocida=True,
        )

    return Contexto()


def _marca(store: Any, brand_id: str,
           category_id: str | None = None) -> dict | None:
    """La fila de la marca, o `None` — también si el store se cae.

    Una consulta caída no puede tirar abajo el envío: lo que se pierde es
    la atribución, no el comentario.
    """
    try:
        return store.marca(brand_id, category_id)
    except Exception:
        return None


def _categoria_existe(store: Any, category_id: str) -> bool:
    try:
        return any(c.get("category_id") == category_id for c in store.categorias())
    except Exception:
        return False


def _plataforma_declarada(plataforma: str) -> bool:
    """Contra las superficies DECLARADAS, por el mismo camino que el nombre.

    `vocabulario` ya sabe cuáles existen —las deriva de `SURFACES`— así que
    acá no se escribe una segunda lista que pueda quedarse atrás cuando
    entre la séptima plataforma.
    """
    return not vocabulario.plataformas_sin_nombre([plataforma])


# ── Lo que llega del navegador ────────────────────────────────────────────


@dataclass(frozen=True)
class Opinion:
    tipo: str
    comentario: str
    cita: str | None
    ruta: str
    viewport: str | None
    user_agent: str | None
    imagen: bytes | None
    # De QUÉ MENCIÓN habla, cuando habla de una. Son las dos únicas cosas
    # del dato que el navegador puede señalar, y las señala porque nadie
    # más puede: cuál de las menciones de la pantalla tiene delante no está
    # en la dirección ni en el token. **Se validan contra el store antes de
    # usarse** —igual que `ruta`— así que el cliente no declara nada: nombra
    # algo y el servidor comprueba que exista. Los otros dos componentes del
    # ancla (`run_id`, `brand_id`) los sigue poniendo el servidor.
    response_id: str | None = None
    pos_char: int | None = None


def _texto(cuerpo: dict, clave: str) -> str:
    v = cuerpo.get(clave)
    return v.strip() if isinstance(v, str) else ""


def _mal(mensaje: str) -> ApiError:
    return ApiError("invalid_request", mensaje)


def _tope(nombre: str, valor: str, tope: int) -> None:
    if len(valor) > tope:
        raise _mal(
            f"{nombre} tiene {len(valor)} caracteres y el máximo es {tope}. "
            "No se recortó nada: vuelve a mandarlo más corto."
        )


def leer_opinion(cuerpo: Any) -> Opinion:
    """El cuerpo crudo → una opinión validada, o un 422 que dice qué pasó.

    **Solo se leen las claves que se aceptan.** Un `autor_email`, un
    `run_id` o un `brand_id` en el cuerpo no dan error: se ignoran y nunca
    llegan a la fila. Fallar con «campo no permitido» sería más ruidoso y
    menos robusto —cualquier cliente viejo o nuevo rompería— y la propiedad
    que importa no es que el cliente no lo mande, es que el servidor no lo
    use.
    """
    if not isinstance(cuerpo, dict):
        raise _mal("El cuerpo tiene que ser un objeto JSON.")

    tipo = _texto(cuerpo, "tipo")
    if tipo not in TIPOS:
        raise _mal(
            f"«de qué habla» tiene que ser uno de {', '.join(TIPOS)} y llegó "
            f"{tipo or '(vacío)'!r}."
        )

    comentario = _texto(cuerpo, "comentario")
    if not comentario:
        raise _mal("El comentario está vacío: escribe qué viste.")
    _tope("El comentario", comentario, TOPE_COMENTARIO)

    cita = _texto(cuerpo, "cita")
    _tope("La cita", cita, TOPE_CITA)

    ruta = _texto(cuerpo, "ruta")
    if not ruta:
        raise _mal("Falta la dirección de la pantalla desde la que se opina.")
    _tope("La dirección de la pantalla", ruta, TOPE_RUTA)

    viewport = _texto(cuerpo, "viewport")
    _tope("El viewport", viewport, TOPE_VIEWPORT)
    user_agent = _texto(cuerpo, "user_agent")
    _tope("El user-agent", user_agent, TOPE_USER_AGENT)

    response_id, pos_char = _leer_mencion(cuerpo)

    return Opinion(
        tipo=tipo,
        comentario=comentario,
        cita=cita or None,
        ruta=ruta,
        viewport=viewport or None,
        user_agent=user_agent or None,
        imagen=_leer_imagen(cuerpo.get("imagen_png")),
        response_id=response_id,
        pos_char=pos_char,
    )


def _leer_mencion(cuerpo: dict) -> tuple[str | None, int | None]:
    """Qué mención señala el comentario: `(response_id, pos_char)` o nada.

    **Los dos o ninguno, y se rechaza el medio.** Una mitad no alcanza para
    armar el ancla, y aceptarla en silencio sería guardar un comentario que
    dice ser sobre una mención con la columna en nulo — el modo de falla
    invisible que este campo vino a cerrar.

    `pos_char` tiene que ser un entero ≥ 1 **y no un `bool`**: en Python
    `isinstance(True, int)` es cierto, y un `true` de JSON se convertiría en
    el offset 1 sin que nadie se entere.
    """
    crudo_id = cuerpo.get("response_id")
    crudo_pos = cuerpo.get("pos_char")
    if crudo_id is None and crudo_pos is None:
        return None, None

    response_id = crudo_id.strip() if isinstance(crudo_id, str) else ""
    if not response_id:
        raise _mal(
            "`response_id` tiene que ser una cadena no vacía y llegó "
            f"{crudo_id!r}: con la mitad del par no se puede saber de qué "
            "mención hablas.")
    _tope("El `response_id`", response_id, TOPE_RESPONSE_ID)

    if isinstance(crudo_pos, bool) or not isinstance(crudo_pos, int):
        raise _mal(
            f"`pos_char` tiene que ser un entero y llegó {crudo_pos!r}.")
    if crudo_pos < 1:
        raise _mal(
            f"`pos_char` es 1-based y llegó {crudo_pos}: el primer carácter "
            "de la respuesta es el 1, no el 0.")
    return response_id, crudo_pos


def _leer_imagen(crudo: Any) -> bytes | None:
    """El PNG en base64 → bytes, validado por su firma y por su tamaño.

    **El tipo se comprueba por los bytes y no por lo que diga el cliente.**
    Un `content_type` declarado es una afirmación de quien sube; los ocho
    bytes del encabezado PNG son el archivo.

    Pasarse del tope es un RECHAZO con mensaje, no un recorte: una imagen
    recortada en silencio es una captura que miente sobre lo que había en
    pantalla. La persona puede mandar el comentario sin foto — el front
    deja el texto puesto y se lo ofrece.
    """
    if crudo in (None, ""):
        return None
    if not isinstance(crudo, str):
        raise _mal("El pantallazo tiene que venir como PNG en base64.")
    try:
        datos = base64.b64decode(crudo, validate=True)
    except (binascii.Error, ValueError):
        raise _mal("El pantallazo no se pudo decodificar: no es base64 válido.")
    if not datos.startswith(PNG_MAGICO):
        raise _mal(
            "El pantallazo no es un PNG. El panel lo toma del propio "
            "navegador y lo escribe en un canvas, así que esto solo pasa si "
            "lo armó otra cosa."
        )
    if len(datos) > TOPE_IMAGEN:
        raise _mal(
            f"El pantallazo pesa {len(datos)} bytes y el máximo es "
            f"{TOPE_IMAGEN}. No se recortó nada: manda el comentario sin "
            "foto, o achica la ventana y vuelve a capturar."
        )
    return datos


# ── Dónde se guarda ───────────────────────────────────────────────────────


class Destino(Protocol):
    """Dónde cae la fila de C13."""

    def guardar(self, fila: dict) -> None: ...


class Almacen(Protocol):
    """Dónde cae la imagen. Devuelve la ruta del objeto escrito."""

    def subir(self, nombre: str, png: bytes) -> str: ...


class DestinoBigQuery:
    """`insert_rows_json` con `feedback_id` como `insertId`.

    El `insertId` le da a BigQuery una segunda red contra el duplicado: si
    la reserva de idempotencia de este proceso no alcanzara —otra instancia,
    un reinicio— dos inserts con el mismo id en la ventana de streaming
    colapsan en una fila. No reemplaza a la reserva, la respalda.
    """

    def __init__(self, cliente: Any, tabla: str = TABLA_FEEDBACK) -> None:
        self._c = cliente
        self._tabla = tabla

    def guardar(self, fila: dict) -> None:
        errores = self._c.insert_rows_json(
            self._tabla, [fila], row_ids=[fila["feedback_id"]])
        if errores:
            raise RuntimeError(f"BigQuery rechazó la fila de feedback: {errores}")


class AlmacenGCS:
    """La subida al bucket privado. El cliente se construye perezosamente.

    Perezoso a propósito: en local no hay credenciales de escritura y eso
    **no puede** impedir que el panel arranque ni que el comentario se
    guarde. El fracaso aparece donde corresponde —en la subida de una
    imagen concreta— y de ahí lo toma `_subir_imagen`, que lo anota en la
    fila y sigue.
    """

    def __init__(self, bucket: str = BUCKET_IMAGENES, cliente: Any = None) -> None:
        self._bucket = bucket
        self._cliente = cliente

    def _cli(self) -> Any:
        if self._cliente is None:
            from google.cloud import storage

            self._cliente = storage.Client(
                project=_entorno.proyecto())
        return self._cliente

    def subir(self, nombre: str, png: bytes) -> str:
        blob = self._cli().bucket(self._bucket).blob(nombre)
        blob.upload_from_string(png, content_type="image/png")
        return f"gs://{self._bucket}/{nombre}"


# ── Por qué falló algo de AFUERA: la lista cerrada de motivos ─────────────
#
# **Si el texto no lo escribimos nosotros, no se guarda.** El `str()` de una
# excepción de `google-cloud-*` puede traer una URL firmada, un encabezado
# `Authorization` o un token de refresco, y de los dos sitios que la
# capturan sale una COLUMNA de `feedback_panel` —la que lee el back-office
# para el triage, en un dataset sobre el que `panel-sa` tiene lectura
# entera. Recortar a 500 caracteres no contiene nada: 500 alcanzan de sobra
# para un `Bearer ya29…`.
#
# Lo que se guarda en su lugar es un MOTIVO de esta lista más el TIPO de la
# excepción. El tipo es un nombre de clase —sale del código de la librería y
# no de lo que contestó el servidor— y es lo que deja extender la lista
# después sin haber tenido que guardar el detalle.
#
# **Por qué tan pocos motivos.** El criterio para que un motivo exista no es
# que la causa sea distinta: es que quien lee la fila HAGA algo distinto. Si
# dos motivos llevan a la misma acción, sobra uno. Una lista demasiado fina
# devuelve el problema que la lista cerrada vino a resolver —mil strings
# distintos para la misma causa, ahora sin el detalle— y pierde lo único que
# la lista cerrada tiene de más: que se puede AGRUPAR y contar.
#
#   permiso    no se pudo entrar: falta el grant o no hay credencial válida.
#              → alguien revisa el acceso de la cuenta de servicio.
#   no_existe  el destino no está donde el panel lo busca.
#              → se revisa la configuración; reintentar no lo arregla.
#   cuota      del otro lado hay un límite: cuota, frecuencia o tamaño.
#              → se pide más cupo o se achica lo que se manda.
#   espera     no contestó a tiempo, o no estaba.
#              → es pasajero: se mira si se repite, y si no, no hay nada
#                que arreglar.
#   rechazo    recibió el pedido y dijo que está MAL FORMADO.
#              → es un defecto NUESTRO y se arregla en el código.
#   otro       todavía no lo sabemos clasificar.
#              → se lee el tipo que viene adjunto y se decide si merece un
#                motivo propio.
#
# **`otro` es un motivo como cualquier otro, y eso es a propósito.** Lleva el
# mismo tipo adjunto que los demás, se cuenta junto a ellos y NUNCA es nulo:
# un cajón que no se puede contar es exactamente cómo esta lista se degrada
# a texto libre en seis meses, y peor, porque para entonces el detalle
# tampoco está. Si `otro` empieza a crecer, la lista no cubre lo que pasa de
# verdad y le falta un motivo — con su acción, o no es un motivo.

MOTIVO_PERMISO = "permiso"
MOTIVO_NO_EXISTE = "no_existe"
MOTIVO_CUOTA = "cuota"
MOTIVO_ESPERA = "espera"
MOTIVO_RECHAZO = "rechazo"
MOTIVO_OTRO = "otro"

MOTIVOS = (MOTIVO_PERMISO, MOTIVO_NO_EXISTE, MOTIVO_CUOTA, MOTIVO_ESPERA,
           MOTIVO_RECHAZO, MOTIVO_OTRO)

#: Lo que queda escrito en `ancla_fallo` cuando la consulta de las
#: respuestas de la celda levanta. Cada frase trae su sujeto a propósito:
#: esta columna se lee sola, en un listado, sin la de al lado.
FALLO_DE_LA_CONSULTA = {
    MOTIVO_PERMISO:
        "no se pudieron leer las respuestas de la celda: la cuenta del "
        "panel no tiene acceso a la tabla",
    MOTIVO_NO_EXISTE:
        "no se pudieron leer las respuestas de la celda: la tabla no está "
        "donde el panel la busca",
    MOTIVO_CUOTA:
        "no se pudieron leer las respuestas de la celda: BigQuery frenó la "
        "consulta por un límite de cuota o de frecuencia",
    MOTIVO_ESPERA:
        "no se pudieron leer las respuestas de la celda: la consulta no "
        "alcanzó a contestar",
    MOTIVO_RECHAZO:
        "no se pudieron leer las respuestas de la celda: BigQuery rechazó "
        "la consulta por mal formada",
    MOTIVO_OTRO:
        "no se pudieron leer las respuestas de la celda, y todavía no "
        "sabemos clasificar por qué",
}

#: Lo mismo para `imagen_fallo`, con el verbo de la otra operación. Las dos
#: tablas tienen las MISMAS claves: la lista de motivos es una sola, y lo
#: que cambia es de qué se está hablando.
FALLO_DE_LA_SUBIDA = {
    MOTIVO_PERMISO:
        "la captura no se subió: la cuenta del panel no tiene acceso de "
        "escritura al bucket",
    MOTIVO_NO_EXISTE:
        "la captura no se subió: el bucket no está donde el panel lo busca",
    MOTIVO_CUOTA:
        "la captura no se subió: el bucket la frenó por un límite de cuota, "
        "de frecuencia o de tamaño",
    MOTIVO_ESPERA:
        "la captura no se subió: la subida no alcanzó a terminar",
    MOTIVO_RECHAZO:
        "la captura no se subió: el bucket rechazó el objeto por mal "
        "formado",
    MOTIVO_OTRO:
        "la captura no se subió, y todavía no sabemos clasificar por qué",
}

#: Los nombres de clase que sabemos ubicar. Se mira el MRO entero —así una
#: subclase que todavía no existe cae donde su base— y manda el PRIMER
#: renglón que coincida, que por eso va de lo específico a lo general:
#: `TimeoutError` es un `OSError` en este Python y `PermissionDenied` es un
#: `Forbidden`, y los dos tienen que caer en el motivo de arriba.
_POR_TIPO: tuple[tuple[str, frozenset[str]], ...] = (
    (MOTIVO_PERMISO, frozenset({
        "Forbidden", "PermissionDenied", "Unauthorized", "Unauthenticated",
        "DefaultCredentialsError", "RefreshError", "GoogleAuthError",
        "PermissionError",
    })),
    (MOTIVO_NO_EXISTE, frozenset({
        "NotFound", "FileNotFoundError",
    })),
    (MOTIVO_CUOTA, frozenset({
        "TooManyRequests", "ResourceExhausted", "RequestEntityTooLarge",
        "PayloadTooLarge", "RequestRangeNotSatisfiable",
    })),
    (MOTIVO_ESPERA, frozenset({
        "DeadlineExceeded", "GatewayTimeout", "RetryError", "TimeoutError",
        "Timeout", "ConnectTimeout", "ReadTimeout", "ServiceUnavailable",
        "InternalServerError", "BadGateway", "ServerError",
        "TransportError", "ConnectionError", "RemoteDisconnected",
        "OSError",
    })),
    (MOTIVO_RECHAZO, frozenset({
        "BadRequest", "InvalidArgument", "FailedPrecondition",
        "PreconditionFailed", "Conflict", "ClientError",
        "GoogleAPICallError",
    })),
)


def motivo_de(e: BaseException) -> str:
    """Cuál de los motivos es este fallo. **Siempre devuelve uno de la
    lista**, y el que sobra es `otro` — nunca nulo, nunca vacío."""
    nombres = {c.__name__ for c in type(e).__mro__}
    for motivo, marcas in _POR_TIPO:
        if nombres & marcas:
            return motivo
    return MOTIVO_OTRO


def _tipo_de(e: BaseException) -> str:
    """El nombre de la clase, y solo si parece un nombre de clase.

    El tipo sale del código de la librería y no de la respuesta del
    servidor, así que no es «texto ajeno» en el sentido de la regla. La
    comprobación igual se hace: cuesta una línea y deja que la propiedad
    —acá no entra nada que no sea una frase nuestra o un identificador— se
    pueda sostener leyendo esta función, en vez de confiando en que nadie
    levante una excepción de una clase fabricada.
    """
    n = type(e).__name__
    return n if n.isascii() and n.isidentifier() and len(n) <= 60 else "?"


#: El motivo va PRIMERO y con un separador fijo, para que agrupar sea
#: `SPLIT(ancla_fallo, ' · ')[OFFSET(0)]` y no una expresión regular sobre
#: prosa. Es la mitad de lo que esta lista tiene de más contra el texto
#: libre: si el tipo fuera lo primero —o lo único estable— cada motivo se
#: partiría en un grupo por clase de excepción y habríamos vuelto a tener
#: mil strings para la misma causa. Al final va el tipo, entre corchetes,
#: que es lo que deja decidir si a `otro` le falta un motivo.
SEPARADOR_DEL_MOTIVO = " · "


def por_que_fallo(tabla: dict[str, str], e: BaseException) -> str:
    """El texto que SÍ se guarda: el motivo, una frase NUESTRA y el tipo.

    **Es el único camino de una excepción ajena a una columna.** Por eso
    `str(e)` no aparece en ninguna parte de esta función: si alguien lo
    vuelve a meter, lo mete acá, y acá es donde miran los tests.

    Los mensajes que escribimos nosotros —«la respuesta X no está en la
    celda Y/Z»— NO pasan por acá y se guardan tal cual, sin motivo y sin
    tipo. Esa es justamente la marca que distingue una frase nuestra de un
    fallo clasificado, y por eso no se les pone prefijo: reducirlas a un
    código perdería diagnóstico sin ganar nada, porque no hay nada que
    contener en un texto que escribimos nosotros.
    """
    motivo = motivo_de(e)
    return f"{motivo}{SEPARADOR_DEL_MOTIVO}{tabla[motivo]} [{_tipo_de(e)}]"


# ── El servicio ───────────────────────────────────────────────────────────


@dataclass
class _Reserva:
    """Un envío en curso o ya hecho, con su acuse si alcanzó a terminar."""

    feedback_id: str
    cuando: float
    respuesta: dict | None = None


class ServicioDeFeedback:
    """Deriva, limita, desduplica, sube y guarda. En ese orden.

    El orden importa: la reserva de idempotencia se toma ANTES de la subida
    y del insert, que son lo lento. Un doble clic manda dos peticiones que
    se cruzan en vuelo, y si la reserva se tomara después del trabajo las
    dos lo harían entero antes de descubrir que son la misma.
    """

    def __init__(
        self,
        store: Any,
        destino: Destino,
        almacen: Almacen | None = None,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._destino = destino
        self._almacen = almacen
        self._reloj = reloj
        self._cerrojo = threading.Lock()
        self._envios: dict[str, list[float]] = {}
        self._reservas: dict[str, _Reserva] = {}

    # ── idempotencia y frecuencia ────────────────────────────────────────

    def _clave(self, email: str, op: Opinion) -> str:
        """Qué hace que dos envíos sean EL MISMO envío.

        Se deriva de lo que la persona escribió y de dónde lo escribió. **No
        hay una llave de idempotencia mandada por el cliente** porque el
        navegador manda cinco cosas y ninguna más: meter una sexta para esto
        abriría justo la puerta que este módulo cierra, y además sería una
        llave que el cliente puede variar para duplicar igual.

        La contrapartida, declarada: dos comentarios idénticos del mismo
        autor en la misma pantalla dentro de la ventana son UNO. Es el
        intercambio correcto — el caso real es el doble clic, y un
        comentario repetido letra por letra a los segundos es casi siempre
        el mismo.
        """
        crudo = "\x1f".join(
            [email, op.tipo, op.ruta, op.cita or "", op.comentario])
        return hashlib.sha256(crudo.encode("utf-8")).hexdigest()

    def _podar(self, ahora: float) -> None:
        for correo, marcas in list(self._envios.items()):
            vivas = [t for t in marcas if ahora - t < VENTANA_SEGUNDOS]
            if vivas:
                self._envios[correo] = vivas
            else:
                del self._envios[correo]
        for clave, r in list(self._reservas.items()):
            if ahora - r.cuando >= IDEMPOTENCIA_SEGUNDOS:
                del self._reservas[clave]

    # ── el camino entero ─────────────────────────────────────────────────

    def recibir(self, cuerpo: Any, claims: dict) -> dict:
        op = leer_opinion(cuerpo)
        email = (claims.get("email") or "").strip().lower()
        if not email:  # pragma: no cover - require_user ya lo exige
            raise ApiError("forbidden", "La credencial no trae correo.")

        clave = self._clave(email, op)
        with self._cerrojo:
            ahora = self._reloj()
            self._podar(ahora)

            previa = self._reservas.get(clave)
            if previa is not None:
                # Ya está, o está en camino. En los dos casos no se escribe
                # nada nuevo. Si el primero alcanzó a terminar se devuelve SU
                # acuse —con el estado real de la imagen, que el segundo no
                # tiene cómo saber—; si sigue en vuelo, el acuse mínimo.
                if previa.respuesta is not None:
                    return {**previa.respuesta, "duplicado": True}
                return {
                    "feedback_id": previa.feedback_id,
                    "guardado": True,
                    "duplicado": True,
                    "imagen": "en_curso",
                    "aviso": "Ese comentario ya se está enviando.",
                }

            marcas = self._envios.setdefault(email, [])
            if len(marcas) >= ENVIOS_POR_VENTANA:
                raise _mal(
                    f"Llevas {len(marcas)} comentarios en los últimos "
                    f"{VENTANA_SEGUNDOS // 60} minutos, que es el máximo. "
                    "Espera un rato y manda el que falta."
                )
            marcas.append(ahora)
            reserva = _Reserva(secrets.token_hex(16), ahora)
            self._reservas[clave] = reserva

        try:
            respuesta = self._escribir(reserva.feedback_id, op, email)
        except Exception:
            # La reserva se SUELTA si no se llegó a guardar: si no, un
            # BigQuery caído dejaría a la persona sin poder reintentar
            # durante diez minutos, y contestándole que ya lo había enviado.
            with self._cerrojo:
                if self._reservas.get(clave) is reserva:
                    del self._reservas[clave]
                marcas = self._envios.get(email)
                if marcas and reserva.cuando in marcas:
                    marcas.remove(reserva.cuando)
            raise
        with self._cerrojo:
            reserva.respuesta = respuesta
        return respuesta

    def _ancla(self, op: Opinion, ctx: Contexto) -> tuple[str | None,
                                                          str | None]:
        """`(ancla_id, motivo de que no esté)`. **Nunca levanta.**

        Tres propiedades, y las tres importan:

        1. **Sin mención señalada no hay ancla, y eso es una decisión, no un
           descuido.** Un comentario sobre un texto de la interfaz no habla
           de ninguna mención; forzarle un valor sería mentir. Devuelve
           `(None, None)` — nulo y sin motivo, porque no falló nada.

        2. **Lo que el cliente nombra, el servidor lo comprueba.** El par
           `(response_id, pos_char)` se busca en las respuestas de ESTA
           celda: la respuesta tiene que estar en la celda que dice la
           dirección, y el offset tiene que ser el de una mención real de
           esa marca en esa respuesta. Un par inventado —o uno de una
           pestaña abierta antes de un repoblado, que es el caso realista—
           produciría un sha256 impecable que no une con nada, y el síntoma
           sería idéntico al de no haberlo guardado.

        3. **Un ancla que no se pudo confirmar deja dicho por qué.** Esa es
           toda la diferencia entre `ancla_id` nulo porque no venía al caso
           y nulo porque se perdió, que es la clase de cosa que nadie va a
           ir a revisar si no está escrita en la fila. Y la diferencia se
           lee en ESTA columna sola: `ancla_fallo` nulo es «no era sobre una
           mención», `ancla_fallo` con texto es «era sobre una mención y no
           pude confirmar cuál». No hay que cruzarla con `ancla_id` para
           distinguirlas, que es lo que permite dibujarlas como dos cosas
           distintas en el triage.

           Cuando el que falla es el dato de afuera —la consulta levantó— el
           motivo sale de `FALLO_DE_LA_CONSULTA` y nunca del texto de la
           excepción. Los motivos de los otros dos casos los escribimos acá
           y se guardan tal cual: ya son nuestros.

        El comentario se guarda igual en los tres casos: lo que se pierde es
        la atribución, nunca el texto. Misma regla que `_marca` y que
        `_subir_imagen`.
        """
        if op.response_id is None:
            return None, None

        if not (ctx.reconocida and ctx.vista == "celda"
                and ctx.brand_id and ctx.plataforma):
            desde = ctx.vista if ctx.reconocida and ctx.vista else (
                "una pantalla que no se reconoce")
            return None, (
                f"señaló una mención desde {desde}, y las menciones solo "
                "se ven en la celda de una marca en una superficie")

        run_id = getattr(self._store, "run_id", None)
        if not run_id:
            return None, "el store no declara `run_id`"

        try:
            filas = self._store.respuestas_de_celda(
                ctx.brand_id, ctx.plataforma, ctx.category_id)
        except Exception as e:
            return None, por_que_fallo(FALLO_DE_LA_CONSULTA, e)

        fila = next(
            (r for r in (filas or [])
             if r.get("response_id") == op.response_id), None)
        if fila is None:
            return None, (
                f"la respuesta {op.response_id!r} no está en la celda "
                f"{ctx.brand_id}/{ctx.plataforma}")

        if not any(m.get("pos_char") == op.pos_char
                   for m in (fila.get("menciones") or [])):
            return None, (
                f"en {op.response_id!r} no hay ninguna mención de "
                f"{ctx.brand_id} en el carácter {op.pos_char}")

        return ancla_id(run_id, op.response_id, ctx.brand_id,
                        op.pos_char), None

    def _escribir(self, feedback_id: str, op: Opinion, email: str) -> dict:
        ctx = ruta_a_contexto(op.ruta, self._store)
        objeto, bytes_imagen, fallo = self._subir_imagen(feedback_id, op.imagen)
        ancla, ancla_fallo = self._ancla(op, ctx)

        fila = {
            "feedback_id": feedback_id,
            "creado_at": datetime.now(timezone.utc).isoformat(),
            "tipo": op.tipo,
            "comentario": op.comentario,
            "cita": op.cita,
            "ruta": op.ruta,
            "ruta_reconocida": ctx.reconocida,
            "vista": ctx.vista,
            "brand_id": ctx.brand_id,
            "category_id": ctx.category_id,
            "plataforma": ctx.plataforma,
            # ── Lo que el cliente NO puede tocar ──
            "autor_email": email,
            "autor_es_invitado": email.rsplit("@", 1)[-1] != dominio_permitido(),
            "run_id": getattr(self._store, "run_id", None),
            "matcher_version": getattr(self._store, "matcher_version", None),
            "escenario_pesos": getattr(self._store, "escenario_pesos", None),
            "viewport": op.viewport,
            "user_agent": op.user_agent,
            "imagen_objeto": objeto,
            "imagen_bytes": bytes_imagen,
            "imagen_fallo": fallo,
            # Siempre presentes, aunque valgan nulo: la columna está en la
            # fila porque la ausencia del ancla es una decisión tomada en
            # `_ancla`, y no el resultado de que nadie se acordara de
            # ponerla.
            "ancla_id": ancla,
            "ancla_fallo": ancla_fallo,
        }
        try:
            self._destino.guardar(fila)
        except Exception as e:
            raise ApiError(
                "internal",
                "No se pudo guardar el comentario. No se perdió nada de lo "
                "que escribiste: presiona Enviar otra vez.",
            ) from e

        if op.imagen is None:
            estado, aviso = "sin_imagen", None
        elif objeto:
            estado, aviso = "guardada", None
        else:
            estado = "no_guardada"
            aviso = (
                "El comentario quedó guardado, pero el pantallazo no se pudo "
                "subir. Lo que escribiste no se perdió."
            )
        return {
            "feedback_id": feedback_id,
            "guardado": True,
            "duplicado": False,
            "imagen": estado,
            "aviso": aviso,
        }

    def _subir_imagen(
        self, feedback_id: str, png: bytes | None
    ) -> tuple[str | None, int | None, str | None]:
        """`(ruta del objeto, bytes, motivo del fallo)`.

        **Nunca levanta.** Un bucket caído, unas credenciales que no están
        —el caso de local, y está bien— o un permiso que falta no pueden
        costar el comentario. El motivo queda en la fila para que quien
        lea C13 sepa por qué esa captura no está, en vez de creer que la
        persona no la tomó.

        El motivo sale de `FALLO_DE_LA_SUBIDA` y nunca del `str()` de la
        excepción: la librería de GCS cuenta el fallo con la URL firmada
        adentro, y esto es una columna de una tabla que lee el back-office.
        """
        if png is None:
            return None, None, None
        if self._almacen is None:
            return None, len(png), "no hay almacén de imágenes configurado"
        hoy = datetime.now(timezone.utc)
        nombre = (
            f"feedback/{hoy:%Y/%m/%d}/{feedback_id}.png"
        )
        try:
            return self._almacen.subir(nombre, png), len(png), None
        except Exception as e:
            return None, len(png), por_que_fallo(FALLO_DE_LA_SUBIDA, e)


# ── El cableado ───────────────────────────────────────────────────────────


def servicio_por_defecto(store: Any) -> ServicioDeFeedback:
    """El servicio de producción: BigQuery y el bucket, los dos perezosos.

    Los clientes de Google se construyen en el primer uso y no al montar la
    app, para que arrancar el panel no dependa de tener credenciales de
    escritura. En local el panel levanta igual; lo que falla, si falla, es
    un envío concreto y con su mensaje.
    """
    return ServicioDeFeedback(
        store, destino=_DestinoPerezoso(), almacen=AlmacenGCS())


class _DestinoPerezoso:
    """`DestinoBigQuery` construido en el primer `guardar`."""

    def __init__(self) -> None:
        self._real: Destino | None = None

    def guardar(self, fila: dict) -> None:
        if self._real is None:
            from google.cloud import bigquery

            self._real = DestinoBigQuery(
                bigquery.Client(
                    project=_entorno.proyecto()))
        self._real.guardar(fila)


# La costura por la que los tests ponen un servicio de mentira. Es una
# variable de módulo y no un parámetro de `create_panel_app` a propósito:
# esa firma es territorio de otro frente, y el cableado de la app tiene que
# seguir viviendo en un solo lugar.
FABRICA: Callable[[Any], ServicioDeFeedback] = servicio_por_defecto


def montar(router: Any, store: Any, require_user: Any) -> None:
    """Cuelga `POST /api/feedback` del router protegido.

    **Es la PRIMERA ruta de escritura del panel**, y la van a usar personas
    de fuera de la empresa. Va detrás de la misma dependencia que todo lo
    demás de `/api/*` —el router ya la trae, y acá se repite para tener los
    claims en la mano: FastAPI resuelve la dependencia una sola vez por
    petición, así que no cuesta una segunda verificación.
    """
    # `Depends` y `Request` se importan ARRIBA y no acá: con
    # `from __future__ import annotations` las anotaciones son cadenas, y
    # FastAPI las resuelve contra los globales del MÓDULO. Un `Request`
    # importado dentro de esta función no está ahí, y el handler termina
    # pidiendo un parámetro de query llamado `request` — un 422 en cada
    # envío. Pasó al montarlo.
    servicio = FABRICA(store)

    @router.post("/feedback")
    async def feedback(request: Request, user: dict = Depends(require_user)) -> dict:
        """Recibe una opinión del piloto. Devuelve un acuse, nunca el texto.

        La respuesta no repite el comentario ni la cita. No hace falta —el
        navegador ya los tiene— y devolver entrada no confiable es la forma
        más fácil de que alguien la pinte sin escapar en la pantalla de al
        lado.
        """
        largo = request.headers.get("content-length")
        if largo and largo.isdigit() and int(largo) > TOPE_CUERPO:
            raise _mal(
                f"El envío pesa {largo} bytes y el máximo es {TOPE_CUERPO}. "
                "Casi siempre es el pantallazo: manda el comentario sin foto."
            )
        # Se lee por trozos y se corta apenas pasa el tope: un envío sin
        # `content-length` (chunked) no puede hacer que el proceso guarde
        # en memoria más de un trozo por encima de `TOPE_CUERPO`.
        datos = bytearray()
        async for trozo in request.stream():
            datos += trozo
            if len(datos) > TOPE_CUERPO:
                raise _mal(
                    f"El envío pesa más de {TOPE_CUERPO} bytes, que es el "
                    "máximo. Casi siempre es el pantallazo: manda el "
                    "comentario sin foto."
                )
        crudo = bytes(datos)
        try:
            cuerpo = json.loads(crudo or b"null")
        except ValueError:
            raise _mal("El cuerpo no es JSON válido.") from None
        # `recibir` es síncrono (sube el pantallazo y escribe en BigQuery):
        # en el hilo del bucle de eventos bloquearía todas las peticiones
        # del proceso mientras dura. Va al threadpool de Starlette.
        return await run_in_threadpool(servicio.recibir, cuerpo, user)
