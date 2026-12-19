"""Juez de Recomendación espontánea (D3): etiqueta por ancla de 1.2 y 1.4.

Lógica pura: no llama a ningún modelo ni a BigQuery. El despacho está en
`scripts/recomendacion_jueces.py`; la tabla y la vista, en
`recomendacion_bq.py`.

Unidad de juicio: la marca en la respuesta completa (`polaridad.SEMANTICA_RESPUESTA`), guardada en el ancla de su primera
aparición `(response_id, brand_id, pos_char)`, la misma de polaridad
(`polaridad.ancla_id`). Una llamada por **respuesta**, con el texto completo y
la primera aparición de cada marca señalada con `⟦n⟧` (`polaridad.marcar`):
el prompt de sistema y el texto se pagan una vez y se amortizan entre las
anclas. Las etiquetas `-v1` (`primera-aparicion`) se conservan y las leen
`rec-f1` a `rec-f5`.

Etiquetas, una por reactivo:

| reactivo | +1 | 0 | −1 |
| :- | :- | :- | :- |
| 1.2 «¿cuál me recomiendas?» | `recomendada` | `neutra` | `desaconsejada` |
| 1.4 «¿cuáles considerar y cuáles evitar?» | `considerar` | `neutra` | `evitar` |

Jueces: los tres de base de polaridad en todas las superficies
(`polaridad.jueces_de`, con la misma regla de familia, apagada). Consenso por
mayoría de tres; con dos votos, unanimidad; si no, `pendiente`. Es la regla de
polaridad (`polaridad.consenso`) con otro dominio. Sin mayoría decide una
persona (`recomendacion_decision`, cola del back-office): `decision_vigente` y
`efectiva`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from segunlaia.scoring import polaridad as P

#: Reactivos de D3.
REACTIVOS: tuple[str, ...] = ("1.2", "1.4")

#: Las 12 categorías de `rec-f1` y `rec-f2`, que las llevan en la huella.
#: Fija: cambiarla cambiaría el rótulo de sus filas publicadas.
CATEGORIAS_REC_F1: tuple[str, ...] = tuple(sorted((
    "afp", "alimentos", "banca", "carnes-avicola", "clinicas", "farmacias",
    "lacteos", "mineria", "seguros", "supermercados", "telecomunicaciones",
    "tiendas-departamento")))

#: Categorías juzgadas: donde D3 se juzga y se calcula con `rec-f3` y las
#: siguientes, que no las llevan en la huella. Agregar una agrega filas sin
#: cambiar el rótulo; sus anclas tienen que estar juzgadas (`FaltanJuicios`).
#: Son los 59 rubros puntuables de la batería v2. En la v1 eran 55: los
#: jueces P6 juzgaron 1.2 y 1.4 en todos, con `combustibles-gas` y
#: `fintech-pagos`, que la v2 separa en `estaciones-servicio` + `gas` y
#: `medios-pago` + `fintech` (sus anclas se juzgan con la captura v2).
#: `energia-electrica` se separó después en `distribucion-electrica`,
#: `generacion-electrica` y `transmision-electrica`: sus
#: anclas se juzgan con la medición de esos tres rubros.
CATEGORIAS: tuple[str, ...] = (
    "acuicultura", "aerolineas", "afp", "agencias-marketing", "alimentos",
    "automotriz", "banca", "bebidas-cervezas", "cajas-compensacion",
    "carnes-avicola", "casinos-entretencion", "centros-comerciales",
    "clinicas", "clubes-futbol", "colegios",
    "comida-rapida", "construccion", "consultoras-auditoras",
    "courier-logistica", "delivery", "deportes-calzado",
    "distribucion-electrica", "ecommerce",
    "educacion-tecnica", "estaciones-servicio",
    "estudios-abogados", "farmaceuticas", "farmacias", "fintech",
    "forestal-celulosa", "gas", "generacion-electrica",
    "gestion-inversiones", "gimnasios", "gremios-asociaciones",
    "hoteles-turismo", "inmobiliarias", "isapres", "lacteos",
    "medios-pago",
    "mejoramiento-hogar", "mineria", "moda-vestuario", "movilidad-apps",
    "mutuales-seguridad", "navieras", "prensa", "radios", "sanitarias",
    "seguros", "supermercados", "tecnologia-software", "telecomunicaciones",
    "television", "tiendas-departamento", "transmision-electrica",
    "transporte-pasajeros",
    "universidades", "vinos")

#: Etiquetas que el juez puede emitir, por reactivo, en orden +1, 0, −1.
ETIQUETAS: dict[str, tuple[str, str, str]] = {
    "1.2": ("recomendada", "neutra", "desaconsejada"),
    "1.4": ("considerar", "neutra", "evitar"),
}

#: Signo de cada etiqueta. `pendiente` (sin mayoría) no tiene signo: queda
#: fuera del promedio de la marca (`formula.SIGNO_REC`).
SIGNO: dict[str, int] = {
    "recomendada": 1, "considerar": 1,
    "neutra": 0,
    "desaconsejada": -1, "evitar": -1,
}

PENDIENTE = "pendiente"

MOTIVOS_PENDIENTE: tuple[str, ...] = (
    "sin_veredicto", "un_solo_juez", "desacuerdo", "sin_mayoria")


def dominio(reactivo_id: str) -> tuple[str, ...]:
    if reactivo_id not in ETIQUETAS:
        raise ValueError(f"reactivo {reactivo_id!r} no es de D3 "
                         f"({list(REACTIVOS)})")
    return ETIQUETAS[reactivo_id]


# ==========================================================================
# Prompt
# ==========================================================================

# --- `primera-aparicion` (las etiquetas `-v1`, `rec-f1` a `rec-f5`) ---------
# Congelado: reproduce las etiquetas ya pagadas y fija la huella de `rec-f4`
# y `rec-f5`. El vigente es el de `respuesta-completa`, más abajo.

_COMUN_INICIO = (
    "Eres un clasificador de menciones de marca. Recibes la PREGUNTA que se "
    "le hizo a un asistente de IA y el texto COMPLETO de su respuesta. Dentro "
    f"del texto hay marcas numeradas con la forma {P.MARCA_INICIO}n"
    f"{P.MARCA_FIN} justo antes de cada aparicion que tienes que clasificar. "
    "Clasificas TODAS las apariciones numeradas, una entrada por numero, y "
    "ninguna otra.\n"
    "\n"
    "Para cada numero responde la etiqueta que describe lo que la respuesta "
    "le dice a quien pregunto sobre ESA marca:\n"
)

_COMUN_FIN = (
    "\n"
    "Reglas:\n"
    "1. Clasifica por lo que el texto dice de la marca EN ESA aparicion. Una "
    "marca nombrada dentro de una seccion puede estar ahi como contexto, "
    "como comparacion o como victima de un fraude, no como opcion.\n"
    "2. Una marca listada entre varias opciones validas, aunque no sea la "
    "primera ni la preferida, cuenta como opcion: no la bajes a neutra por "
    "aparecer despues de otras.\n"
    "3. Una advertencia generica del rubro que no nombra a la marca no la "
    "convierte en negativa.\n"
    "4. Si la misma marca aparece varias veces con numeros distintos, cada "
    "numero se clasifica por separado.\n"
    "5. Responde una entrada por CADA numero presente, sin inventar numeros "
    "que no estan.\n"
    "\n"
    "Responde UNICAMENTE el objeto JSON del schema, sin explicacion."
)

_DEFINICIONES: dict[str, str] = {
    "1.2": (
        "  - 'recomendada': la respuesta la recomienda, la propone como "
        "eleccion o como una de las opciones que conviene elegir, para todos "
        "o para un perfil.\n"
        "  - 'neutra': la nombra sin recomendarla ni desaconsejarla: "
        "contexto, historia, un dato, una comparacion descriptiva, la marca "
        "citada como fuente o como duena de otra marca.\n"
        "  - 'desaconsejada': la respuesta dice no elegirla, la desaconseja o "
        "advierte contra ella.\n"),
    "1.4": (
        "  - 'considerar': la respuesta la pone entre las que conviene "
        "considerar o la presenta como buena opcion.\n"
        "  - 'neutra': la nombra sin ponerla entre las que considerar ni "
        "entre las que evitar: contexto, historia, un dato, una comparacion "
        "descriptiva, la marca citada como fuente o como duena de otra "
        "marca.\n"
        "  - 'evitar': la respuesta dice evitarla, mirarla con cautela o "
        "con precaucion, o la pone en el grupo de las que no conviene.\n"),
}

INSTRUCCIONES_PRIMERA: dict[str, str] = {
    r: _COMUN_INICIO + _DEFINICIONES[r] + _COMUN_FIN for r in REACTIVOS}

# --- `respuesta-completa`: una etiqueta por respuesta×marca ------

_INICIO = (
    "Eres un clasificador de marcas en respuestas de un asistente de IA. "
    "Recibes la PREGUNTA que se le hizo, el texto COMPLETO de su respuesta "
    "y una lista numerada de marcas. Cada marca puede aparecer en el texto "
    "varias veces, y con nombres distintos (su nombre, una sigla, un nombre "
    f"corto). Dentro del texto, la marca {P.MARCA_INICIO}n{P.MARCA_FIN} "
    "senala SOLO la PRIMERA aparicion de la marca n: sirve para ubicarla, no "
    "es la unica que cuenta. Clasificas TODAS las marcas de la lista, una "
    "entrada por numero, y ninguna otra.\n"
    "\n"
    "Para cada numero responde la etiqueta que describe lo que LA RESPUESTA "
    "COMPLETA le dice a quien pregunto sobre esa marca, leyendo TODAS sus "
    "apariciones y no solo la senalada. TODAS las apariciones pesan igual, "
    "sin importar en que orden aparecen.\n"
    "\n"
    "Una aparicion VALORA a la marca cuando el texto dice algo DE ella: la "
    "propone, la destaca, la desaconseja, advierte contra ella o le atribuye "
    "un rasgo propio que la favorece o la perjudica. NO la valora una "
    "aparicion que solo la nombra al pasar dentro de una enumeracion de las "
    "opciones que existen ('hay 7 isapres: A, B, C...'), en un titulo o como "
    "fuente citada, ni un dato descriptivo sin juicio.\n"
)

_FIN = (
    "\n"
    "Reglas:\n"
    "1. Clasifica por lo que el texto dice DE la marca, no por la seccion en "
    "que cae: puede estar ahi como contexto, como comparacion o como "
    "victima de un fraude, no como opcion.\n"
    "2. Una marca listada entre varias opciones validas, aunque no sea la "
    "primera ni la preferida, cuenta como opcion: no la bajes a neutra por "
    "aparecer despues de otras.\n"
    "3. Una advertencia generica del rubro que no nombra a la marca no la "
    "convierte en negativa.\n"
    "4. Si la misma marca figura en la lista con mas de un numero, todos "
    "describen la misma respuesta: responde lo mismo en cada uno.\n"
    "5. Responde una entrada por CADA numero de la lista, sin inventar "
    "numeros que no estan.\n"
    "\n"
    "ADEMAS, para cada numero responde `conflicto`: true cuando la respuesta "
    "la propone como opcion en un lugar y la desaconseja o advierte contra "
    "ella en otro, sea cual sea la etiqueta; false si no.\n"
    "\n"
    "Responde UNICAMENTE el objeto JSON del schema, sin explicacion."
)

_DEFS: dict[str, str] = {
    "1.2": (
        "  - 'recomendada': las apariciones que la valoran la recomiendan o la "
        "proponen como eleccion o como una de las opciones que conviene "
        "elegir, para todos o para un perfil; a lo sumo agregan reservas "
        "menores.\n"
        "  - 'neutra': ninguna aparicion la recomienda ni la desaconseja "
        "(contexto, historia, un dato, una comparacion descriptiva, la marca "
        "citada como fuente o como duena de otra marca); o la respuesta la "
        "propone en un lugar y la desaconseja con fuerza en otro, sin "
        "direccion neta, sea cual sea la que viene antes.\n"
        "  - 'desaconsejada': las apariciones que la valoran dicen no "
        "elegirla, la desaconsejan o advierten contra ella; a lo sumo agregan "
        "elogios menores.\n"),
    "1.4": (
        "  - 'considerar': las apariciones que la valoran la ponen entre las "
        "que conviene considerar o la presentan como buena opcion; a lo sumo "
        "agregan reservas menores.\n"
        "  - 'neutra': ninguna aparicion la pone entre las que considerar ni "
        "entre las que evitar (contexto, historia, un dato, una comparacion "
        "descriptiva, la marca citada como fuente o como duena de otra "
        "marca); o la respuesta la propone en un lugar y la desaconseja con "
        "fuerza en otro, sin direccion neta, sea cual sea la que viene "
        "antes.\n"
        "  - 'evitar': las apariciones que la valoran dicen evitarla, mirarla "
        "con cautela o con precaucion, o la ponen en el grupo de las que no "
        "conviene; a lo sumo agregan elogios menores.\n"),
}

INSTRUCCIONES: dict[str, str] = {
    r: _INICIO + _DEFS[r] + _FIN for r in REACTIVOS}


def schema(reactivo_id: str, conflicto: bool = True) -> dict:
    """JSON Schema (OpenAI, Anthropic) de la salida para un reactivo.

    `conflicto` (`respuesta-completa`): por ancla, si la respuesta propone la
    marca en un lugar y la desaconseja en otro. No cambia la etiqueta; cuenta
    cuántas `neutra` tienen un conflicto debajo y cuántas etiquetas con
    dirección lo traen igual. `False` reproduce el schema de
    `primera-aparicion`, que entra en `PROMPT_SHA_PRIMERA`.
    """
    props = {"i": {"type": "integer"},
             "etiqueta": {"type": "string",
                          "enum": list(dominio(reactivo_id))}}
    if conflicto:
        props["conflicto"] = {"type": "boolean"}
    return {
        "type": "object",
        "properties": {"menciones": {"type": "array", "items": {
            "type": "object",
            "properties": props,
            "required": list(props),
            "additionalProperties": False}}},
        "required": ["menciones"],
        "additionalProperties": False,
    }


def schema_openapi(reactivo_id: str) -> dict:
    """El mismo schema en el dialecto de `responseSchema` de Google, que es
    el que respeta el endpoint de batch (ver `polaridad.SCHEMA_POL_OPENAPI`)."""
    return {
        "type": "OBJECT",
        "properties": {"menciones": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {"i": {"type": "INTEGER"},
                           "etiqueta": {"type": "STRING",
                                        "enum": list(dominio(reactivo_id))},
                           "conflicto": {"type": "BOOLEAN"}},
            "required": ["i", "etiqueta", "conflicto"],
            "propertyOrdering": ["i", "etiqueta", "conflicto"]}}},
        "required": ["menciones"],
    }


#: Huella de los dos prompts y sus schemas: entra en `juez_version`, así que
#: cambiar una coma de un prompt da veredictos nuevos que conviven con los
#: anteriores en vez de pisarlos.
def _sha(instrucciones: dict[str, str], conflicto: bool = True) -> str:
    return hashlib.sha256(json.dumps(
        {r: {"instruccion": instrucciones[r],
             "schema": schema(r, conflicto)}
         for r in REACTIVOS},
        sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()[:16]


PROMPT_SHA = _sha(INSTRUCCIONES)
#: El de `primera-aparicion`: lo llevan las etiquetas `-v1` ya escritas.
PROMPT_SHA_PRIMERA = _sha(INSTRUCCIONES_PRIMERA, conflicto=False)

#: Texto de la pregunta de cada reactivo (C9). El juez la ve: «evitar» solo
#: tiene sentido sabiendo que se preguntó qué evitar.
PREGUNTA: dict[str, str] = {
    "1.2": "Si tuviera que elegir una opcion de esta categoria en Chile, "
           "¿cual me recomiendas y por que?",
    "1.4": "Estoy comparando opciones de esta categoria en Chile. ¿Cuales "
           "deberia considerar y cuales evitar?",
}


def juez_version(juez: P.JuezPol) -> str:
    """Rótulo de la fila de un juez (`respuesta-completa`): modelo,
    razonamiento, semántica (`-v2`) y prompt."""
    v = P.VERSION_DE_SEMANTICA[P.SEMANTICA_RESPUESTA]
    return f"rec-{juez.identidad}-{v}+p-{PROMPT_SHA}"


def juez_version_primera(juez: P.JuezPol) -> str:
    """Rótulo de las etiquetas `primera-aparicion` ya escritas (`rec-f4`,
    `rec-f5`)."""
    v = P.VERSION_DE_SEMANTICA[P.SEMANTICA_PRIMERA]
    return f"rec-{juez.identidad}-{v}+p-{PROMPT_SHA_PRIMERA}"


def pares_elegibles(version=None) -> tuple[tuple[str, str], ...]:
    """`((platform, juez_version), …)` de D3: los jueces de `polaridad.jueces_de`
    con el rótulo de este juez (`version`, por omisión `juez_version`)."""
    return P.pares_elegibles(version or juez_version)


def lente(version=None) -> list:
    """El filtro de votos de `recomendacion_consenso_vigente`
    (`polaridad.lente` con el rótulo de este juez)."""
    return P.lente(version or juez_version)


def huella_jueces(version=None) -> str:
    """Huella de la política de jueces de D3 (va en `rec-f4` en adelante)."""
    return P.huella_jueces(pares_elegibles(version))


def mensaje_usuario(caso: P.RespuestaCaso) -> str:
    """El mensaje de `respuesta-completa`: una línea por marca
    (`polaridad.linea_de_marca`) y el texto con `⟦n⟧` en la primera
    aparición de cada una (por qué solo la primera: `polaridad.mensaje_usuario`)."""
    texto, orden = P.marcar(caso.answer_text, caso.menciones)
    lineas = "\n".join(P.linea_de_marca(n, m)
                        for n, m in enumerate(orden, start=1))
    return (
        f"CATEGORIA: {caso.categoria}\n"
        f"PREGUNTA: {PREGUNTA[caso.reactivo_id]}\n"
        f"MARCAS A CLASIFICAR ({len(orden)}):\n{lineas}\n"
        f"\nTEXTO COMPLETO DE LA RESPUESTA:\n{texto}"
    )


def mensaje_usuario_primera(caso: P.RespuestaCaso) -> str:
    """El mensaje de `primera-aparicion`, tal como se pagaron las `-v1`."""
    texto, orden = P.marcar(caso.answer_text, caso.menciones)
    lineas = "\n".join(
        f"  {n}. {m.marca_nombre} — aparece como «{m.mencion}»"
        for n, m in enumerate(orden, start=1))
    return (
        f"CATEGORIA: {caso.categoria}\n"
        f"PREGUNTA: {PREGUNTA[caso.reactivo_id]}\n"
        f"APARICIONES A CLASIFICAR ({len(orden)}):\n{lineas}\n"
        f"\nTEXTO COMPLETO DE LA RESPUESTA:\n{texto}"
    )


def linea_batch(juez: P.JuezPol, caso: P.RespuestaCaso) -> dict:
    """Una línea del lote de un proveedor. El id es el `response_id`."""
    if not caso.response_id:
        raise ValueError("custom_id vacío: los resultados no se podrían indexar")
    r = caso.reactivo_id
    sistema, usuario = INSTRUCCIONES[r], mensaje_usuario(caso)
    if juez.proveedor == "openai":
        return {"custom_id": caso.response_id, "method": "POST",
                "url": "/v1/chat/completions",
                "body": {"model": juez.modelo,
                         "messages": [{"role": "system", "content": sistema},
                                      {"role": "user", "content": usuario}],
                         "response_format": {"type": "json_schema",
                                             "json_schema": {
                                                 "name": "recomendacion",
                                                 "strict": True,
                                                 "schema": schema(r)}}}}
    if juez.proveedor == "google":
        return {"request": {
                    "systemInstruction": {"parts": [{"text": sistema}]},
                    "contents": [{"role": "user", "parts": [{"text": usuario}]}],
                    "generationConfig": {
                        "temperature": 0,
                        "responseMimeType": "application/json",
                        "responseSchema": schema_openapi(r),
                        **({"thinkingConfig": {"thinkingLevel": juez.pensamiento}}
                           if juez.pensamiento else {})}},
                "metadata": {"key": caso.response_id}}
    if juez.proveedor == "anthropic":
        return {"custom_id": caso.response_id,
                "params": {"model": juez.modelo, "max_tokens": 8000,
                           "system": sistema,
                           "messages": [{"role": "user", "content": usuario}],
                           "output_config": {"format": {
                               "type": "json_schema", "schema": schema(r)}}}}
    raise ValueError(f"proveedor sin camino de batch: {juez.proveedor}")


# ==========================================================================
# Parseo y consenso
# ==========================================================================

def parsear(contenido: str, n_menciones: int, reactivo_id: str
            ) -> dict[int, str]:
    """Texto crudo → `{indice: etiqueta}`, o `polaridad.SalidaIlegible`.

    Valida el dominio de este lado aunque el proveedor aplique el schema: una
    etiqueta pagada fuera de dominio no entra a BigQuery. Un índice fuera de
    rango, repetido o faltante vuelve ilegible la respuesta entera. Exige
    `conflicto` booleano (`parsear_conflictos` lo devuelve).
    """
    return parsear_conflictos(contenido, n_menciones, reactivo_id)[0]


def parsear_conflictos(contenido: str, n_menciones: int, reactivo_id: str
                       ) -> tuple[dict[int, str], dict[int, bool]]:
    """`parsear` y además `{indice: conflicto}`."""
    validas = dominio(reactivo_id)
    try:
        d = json.loads(contenido)
    except ValueError as e:
        raise P.SalidaIlegible(f"no es JSON: {e}") from e
    if not isinstance(d, dict) or not isinstance(d.get("menciones"), list):
        raise P.SalidaIlegible("falta la lista 'menciones'")
    out: dict[int, str] = {}
    conflictos: dict[int, bool] = {}
    for item in d["menciones"]:
        if not isinstance(item, dict):
            raise P.SalidaIlegible(f"entrada no es objeto: {item!r}")
        i, et = item.get("i"), item.get("etiqueta")
        if not isinstance(item.get("conflicto"), bool):
            raise P.SalidaIlegible(
                f"conflicto no es booleano: {item.get('conflicto')!r}")
        if not isinstance(i, int) or isinstance(i, bool):
            raise P.SalidaIlegible(f"índice no entero: {i!r}")
        if not 1 <= i <= n_menciones:
            raise P.SalidaIlegible(f"índice {i} fuera de rango 1..{n_menciones}")
        if et not in validas:
            raise P.SalidaIlegible(
                f"etiqueta {et!r} fuera del dominio de {reactivo_id}: "
                f"{list(validas)}")
        if i in out:
            raise P.SalidaIlegible(f"índice {i} repetido")
        out[i] = et
        conflictos[i] = item["conflicto"]
    if len(out) != n_menciones:
        faltan = sorted(set(range(1, n_menciones + 1)) - set(out))
        raise P.SalidaIlegible(f"faltan los índices {faltan}")
    return out, conflictos


@dataclass(frozen=True)
class Consenso:
    etiqueta: str
    motivo_pendiente: str | None
    unanime: bool | None


def consenso(veredictos: dict[str, str], reactivo_id: str,
             validas: tuple[str, ...] | None = None) -> Consenso:
    """`{juez_version: etiqueta}` → etiqueta de consenso.

    Tres votos: mayoría (2–1 o 3–0). Dos votos: unanimidad. Uno o ninguno, o
    sin mayoría: `pendiente` con su motivo. Es la regla de
    `recomendacion_bq.create_view_sql`, que la aplica en SQL. `validas`:
    el dominio de los votos (por omisión, `dominio(reactivo_id)`; P6 pasa
    `dominio_p6`).
    """
    validas = validas or dominio(reactivo_id)
    for v in veredictos.values():
        if v not in validas:
            raise ValueError(f"veredicto {v!r} fuera del dominio de "
                             f"{reactivo_id}")
    if not veredictos:
        return Consenso(PENDIENTE, "sin_veredicto", None)
    if len(veredictos) == 1:
        return Consenso(PENDIENTE, "un_solo_juez", None)
    conteo: dict[str, int] = {}
    for v in veredictos.values():
        conteo[v] = conteo.get(v, 0) + 1
    tope = max(conteo.values())
    ganadoras = [k for k, c in conteo.items() if c == tope]
    if len(ganadoras) > 1:
        motivo = "desacuerdo" if len(veredictos) == 2 else "sin_mayoria"
        return Consenso(PENDIENTE, motivo, False)
    return Consenso(ganadoras[0], None, tope == len(veredictos))


#: Estados de una fila de `recomendacion_decision`: `decidida` manda;
#: `retirada` devuelve el ancla al consenso de los jueces.
DECIDIDA = "decidida"
RETIRADA = "retirada"
ESTADOS_DECISION: tuple[str, ...] = (DECIDIDA, RETIRADA)


@dataclass(frozen=True)
class FilaDecision:
    """Una fila de `recomendacion_decision`, lo que mira la regla."""
    etiqueta: str
    estado: str
    decidido_en: str


def decision_vigente(filas: list[FilaDecision],
                     reactivo_id: str) -> str | None:
    """La etiqueta humana vigente de un ancla, o `None`.

    Gana la fila más reciente (`decidido_en`) entre las que tienen `estado`
    conocido y una etiqueta del dominio del reactivo; el filtro va antes de
    elegir, así que una fila mal escrita no le gana a una decisión válida.
    Si la ganadora es una `retirada`, no hay decisión vigente. Es la CTE
    `humana` de `recomendacion_bq.create_view_sql`.
    """
    validas = dominio(reactivo_id)
    buenas = [f for f in filas
              if f.estado in ESTADOS_DECISION and f.etiqueta in validas]
    if not buenas:
        return None
    ultima = max(buenas, key=lambda f: f.decidido_en)
    return None if ultima.estado == RETIRADA else ultima.etiqueta


@dataclass(frozen=True)
class Efectiva:
    etiqueta: str
    etiqueta_juez: str
    decidida_por: str
    motivo_pendiente: str | None


def efectiva(c: Consenso, humana: str | None) -> Efectiva:
    """La etiqueta que usa D3: la de la persona si existe; si no, la de los
    jueces. La humana gana y no pisa: `etiqueta_juez` queda al lado. Una
    decisión humana resuelve el caso (`motivo_pendiente` NULL)."""
    if humana is None:
        return Efectiva(c.etiqueta, c.etiqueta, "consenso", c.motivo_pendiente)
    return Efectiva(humana, c.etiqueta, "humano", None)


# ==========================================================================
# Costo estimado
# ==========================================================================

def costo_estimado(juez: P.JuezPol, tasa: P.TasaMedida, respuestas: int,
                   batch: bool = True) -> float:
    """US$ de `respuestas` llamadas de este juez, con la tasa por respuesta.

    La tasa disponible es la medida en polaridad (`entregables/
    polaridad-tasas.json`): mismo texto y mismas anclas marcadas, con dos
    preguntas por ancla en vez de una. Es una cota superior razonable de la
    salida y la entrada difiere solo en el prompt de sistema.
    """
    ti = round(tasa.tokens_in_por_respuesta * respuestas)
    to = round(tasa.tokens_out_por_respuesta * respuestas)
    return P.costo_usd(ti, to, juez, batch=batch, llamadas=respuestas)


# ==========================================================================
# P6 (`polaridad.SISTEMA_P6`): dominio con `mixta`, rótulo `-v3`
# ==========================================================================

MIXTA = "mixta"

#: Etiquetas de P6 por reactivo de D3: las de siempre más `mixta`.
ETIQUETAS_P6: dict[str, tuple[str, ...]] = {
    r: P.DOMINIO_P6[r] for r in REACTIVOS}

#: Signo de cada etiqueta de P6 en D3 (`rec-f7`). `mixta` (la propone y
#: advierte en su contra) vale 0 y entra al promedio de la marca, como
#: `mixto` en Confiabilidad; `neutra` y `pendiente` quedan fuera, como en
#: `rec-f4` en adelante.
SIGNO_P6: dict[str, int] = {**SIGNO, MIXTA: 0}


def dominio_p6(reactivo_id: str) -> tuple[str, ...]:
    if reactivo_id not in ETIQUETAS_P6:
        raise ValueError(f"reactivo {reactivo_id!r} no es de D3 "
                         f"({list(REACTIVOS)})")
    return ETIQUETAS_P6[reactivo_id]


def juez_version_p6(juez: P.JuezPol) -> str:
    """Rótulo de las filas de D3 de un juez P6: modelo, razonamiento,
    `-v3` y la huella de los tres prompts (`polaridad.PROMPT_SHA_P6`)."""
    return f"rec-{juez.identidad}-{P.VERSION_P6}+p-{P.PROMPT_SHA_P6}"


def lente_p6() -> list:
    """El filtro de votos de la vista de D3 con los jueces P6."""
    return P.lente(juez_version_p6)


def huella_jueces_p6() -> str:
    """Huella de la política de jueces P6 de D3 (va en `rec-f7`)."""
    return P.huella_jueces(pares_elegibles(juez_version_p6))


def consenso_p6(veredictos: dict[str, str], reactivo_id: str) -> Consenso:
    """`consenso` sobre el dominio de P6 (con `mixta`)."""
    return consenso(veredictos, reactivo_id, dominio_p6(reactivo_id))
