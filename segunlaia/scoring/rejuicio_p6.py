"""Re-juicio de 1.2, 1.3 y 1.4 con los jueces P6, por lotes (lógica).

No llama a ningún proveedor ni a BigQuery: recibe las filas y las funciones
de red como argumentos. Los scripts son `scripts/rejuicio_p6.py` (armar,
enviar, sondear, recoger) y `scripts/escribir_rejuicio_p6.py` (BigQuery).

**El estado vive en archivos locales append-only** (`CARPETA`), y todo lo
pagado se escribe ahí antes de cualquier escritura en BigQuery:

    meta.json          predicado del armado (run_id, matcher_version, sha)
    casos.jsonl        una respuesta por línea, con todas las apariciones
    lotes.jsonl        eventos de cada lote: intento, enviado, fallo_envio,
                       recogido
    resultados.jsonl   una línea por (juez, respuesta) recogida: crudo, uso,
                       costo real, etiquetas o error

Reanudar es releer esos archivos: lo hecho no se vuelve a pedir, lo que está
en vuelo se espera, y lo que volvió con error se vuelve a pedir. Un
`intento` sin `enviado` ni `fallo_envio` (corte entre el envío y el
registro) bloquea el siguiente envío hasta que alguien mire el proveedor:
reenviarlo a ciegas podría pagar dos veces.

**Tope por costo real.** Gastado = costo de cada resultado recogido (uso
devuelto × precio de lote). Comprometido = estimación de los lotes en
vuelo. Un lote se envía solo si `gastado + comprometido + su estimación`
no supera el tope.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import pathlib
import uuid
from dataclasses import dataclass, field

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_juez as RJ

CARPETA = pathlib.Path("archivo/"
                       "rejuicio-p6-2026-11")
TOPE_USD = 55.0
JUECES: tuple[P.JuezPol, ...] = P.JUECES_PILOTO
REACTIVOS: tuple[str, ...] = P.REACTIVOS_P6
#: Reintentos por (juez, respuesta) que volvieron con error o sin resultado.
MAX_INTENTOS = 3
#: Gemini acepta lotes en línea de hasta 20 MB; se corta antes.
MAX_BYTES_LOTE = 15_000_000


class EstadoInconsistente(RuntimeError):
    """Los archivos locales no permiten decidir sin riesgo de pagar dos
    veces (un intento sin registro de envío) o no corresponden al código."""


# ==========================================================================
# Armado: las respuestas con todas las apariciones, verificadas
# ==========================================================================

@dataclass
class Armado:
    casos: list[P.RespuestaCaso]
    #: `[{response_id, problemas: [...]}]`: no cuadran con `menciones`.
    no_cuadran: list[dict] = field(default_factory=list)
    #: `{response_id: [brand_id]}` que el matcher ve y no tienen fila.
    sin_fila: dict[str, list[str]] = field(default_factory=dict)


def armar(filas, fuentes: dict, matcher, nombres: dict[str, str],
          run_id: str, matcher_version: str,
          crudos: dict | None = None) -> Armado:
    """Arma un `RespuestaCaso` por respuesta.

    `filas`: una por respuesta (`response_id`, `platform`, `category_id`,
    `reactivo_id`, `answer_text`, `menciones`: lista de `brand_id`,
    `mencion`, `pos_char`, `veces`, `origen`, `mencion_id`), como las de
    `atribucion.apariciones_sql`. `fuentes`: `{response_id: sources}` (las
    de Copilot enmascaran ruido). `matcher`: el `MatcherAlias` que escribió
    las menciones; tiene que llevar exactamente `matcher_version`.
    `crudos`: `{response_id: raw_item}` de las respuestas de Google AI Mode,
    que un matcher con `ai_mode_fuentes` (`alias-v10`) necesita para las
    tarjetas de lugar; una respuesta ausente se trata como sin crudo.

    Las apariciones del matcher salen de `matcher.apariciones` y se
    verifican contra la fila (`polaridad.verificar_apariciones`); una
    respuesta con alguna marca que no cuadra va a `no_cuadran` y no se
    juzga. Una aparición asignada por una persona se marca solo en su
    `pos_char`, como hasta ahora.
    """
    from segunlaia.scoring.atribucion import ORIGEN_MATCHER
    if matcher.matcher_version != matcher_version:
        raise ValueError(
            f"el matcher es {matcher.matcher_version!r} y las menciones son "
            f"{matcher_version!r}: las apariciones no serían las contadas")
    out = Armado([])
    for f in filas:
        rid, texto = f["response_id"], f["answer_text"]
        extra = ({"raw_item": (crudos or {}).get(rid)}
                 if matcher.config.ai_mode_fuentes else {})
        ap = matcher.apariciones(texto, plataforma=f["platform"],
                                 sources=fuentes.get(rid),
                                 categoria_id=f["category_id"], **extra)
        ms, problemas = [], []
        for m in f["menciones"]:
            del_matcher = m["origen"] == ORIGEN_MATCHER
            mc = P.MencionCaso(
                brand_id=m["brand_id"],
                marca_nombre=nombres.get(m["brand_id"], m["brand_id"]),
                mencion=m["mencion"], pos_char=m["pos_char"],
                mencion_id=m["mencion_id"],
                veces=m["veces"] if del_matcher else None,
                apariciones=(tuple(tuple(x) for x in ap.get(m["brand_id"], ()))
                             if del_matcher else None))
            if del_matcher:
                try:
                    P.verificar_apariciones(texto, mc)
                except P.AparicionesNoCuadran as e:
                    problemas.append(str(e))
            ms.append(mc)
        caso = P.RespuestaCaso(
            response_id=rid, run_id=run_id, reactivo_id=f["reactivo_id"],
            platform=f["platform"], categoria=f["category_id"],
            answer_text=texto, menciones=tuple(ms),
            matcher_version=matcher_version)
        if not problemas:
            try:
                P.marcar_todas(texto, caso.menciones)
            except ValueError as e:
                problemas.append(str(e))
        con_fila = {m["brand_id"] for m in f["menciones"]}
        extra = sorted(set(ap) - con_fila)
        if extra:
            out.sin_fila[rid] = extra
        if problemas:
            out.no_cuadran.append({"response_id": rid,
                                   "problemas": problemas})
        else:
            out.casos.append(caso)
    out.casos.sort(key=lambda c: c.response_id)
    return out


def caso_a_dict(c: P.RespuestaCaso) -> dict:
    return {"response_id": c.response_id, "run_id": c.run_id,
            "reactivo_id": c.reactivo_id, "platform": c.platform,
            "categoria": c.categoria, "answer_text": c.answer_text,
            "matcher_version": c.matcher_version,
            "menciones": [{"brand_id": m.brand_id,
                           "marca_nombre": m.marca_nombre,
                           "mencion": m.mencion, "pos_char": m.pos_char,
                           "mencion_id": m.mencion_id, "veces": m.veces,
                           "apariciones": (None if m.apariciones is None
                                           else [list(x)
                                                 for x in m.apariciones])}
                          for m in c.menciones]}


def caso_de_dict(d: dict) -> P.RespuestaCaso:
    return P.RespuestaCaso(
        response_id=d["response_id"], run_id=d["run_id"],
        reactivo_id=d["reactivo_id"], platform=d["platform"],
        categoria=d["categoria"], answer_text=d["answer_text"],
        matcher_version=d["matcher_version"],
        menciones=tuple(P.MencionCaso(
            brand_id=m["brand_id"], marca_nombre=m["marca_nombre"],
            mencion=m["mencion"], pos_char=m["pos_char"],
            mencion_id=m["mencion_id"], veces=m["veces"],
            apariciones=(None if m["apariciones"] is None
                         else tuple(tuple(x) for x in m["apariciones"])))
            for m in d["menciones"]))


def orden(caso: P.RespuestaCaso) -> list[P.MencionCaso]:
    """Las marcas en el orden en que el prompt las numera."""
    return P.marcar(caso.answer_text, caso.menciones)[1]


def muestra(casos: list[P.RespuestaCaso], n: int) -> list[P.RespuestaCaso]:
    """Las `n` respuestas del lote de prueba: orden fijo por
    sha256(response_id), así que repetir `--muestra 50` pide las mismas."""
    return sorted(casos, key=lambda c: hashlib.sha256(
        c.response_id.encode()).hexdigest())[:n]


def acotar_a_anclas(filas, exigidas) -> list:
    """Las filas (las de `armar`) de las respuestas con alguna ancla de
    `exigidas` (`{(response_id, brand_id, pos_char)}`). La respuesta va
    entera: el juez numera todas sus marcas y la unidad de cobro es la
    respuesta, no el ancla."""
    rids = {a[0] for a in exigidas}
    return [f for f in filas if f["response_id"] in rids]


def anclas_no_cubiertas(casos, exigidas) -> set:
    """Las anclas de `exigidas` que ningún caso armado trae: si hay alguna,
    el predicado de la guardia y el del armado no son el mismo."""
    vistas = {(c.response_id, m.brand_id, m.pos_char)
              for c in casos for m in c.menciones}
    return set(exigidas) - vistas


# ==========================================================================
# Costo
# ==========================================================================

#: Calibrado con la batería P6 (63 respuestas, uso devuelto por cada API):
#: tokens de entrada por carácter de (sistema + usuario) medidos opus 0,53,
#: flash 0,28, luna 0,30; salida (razonamiento incluido) por marca opus 84,
#: flash 59, luna 105. Acá, ~1,25 veces lo medido: la estimación decide si
#: un lote cabe bajo el tope; el gasto que cuenta es el real.
TOKENS_POR_CARACTER = {"anthropic": 0.66, "google": 0.36, "openai": 0.38}
SALIDA_POR_MARCA = {"anthropic": 105, "google": 75, "openai": 130}
SALIDA_FIJA = 50


def costo_estimado(juez: P.JuezPol, caso: P.RespuestaCaso) -> float:
    """US$ de una respuesta de este juez por lote, ANTES de pedirla. Cota
    pesimista: sirve para decidir si un lote cabe bajo el tope, no para
    reportar gasto."""
    largo = (len(P.SISTEMA_P6[caso.reactivo_id])
             + len(P.mensaje_usuario_p6(caso)))
    tin = math.ceil(largo * TOKENS_POR_CARACTER[juez.proveedor])
    tout = SALIDA_FIJA + SALIDA_POR_MARCA[juez.proveedor] * len(caso.menciones)
    return P.costo_usd(tin, tout, juez, batch=True, llamadas=1)


def costo_real(juez: P.JuezPol, uso: dict) -> float:
    """US$ de una respuesta recogida: uso devuelto × precio de lote. La
    salida es la mayor entre `out` y `razonamiento` (cuando el proveedor
    los desglosa, `out` ya incluye el razonamiento)."""
    return P.costo_usd(uso.get("in", 0) or 0,
                       max(uso.get("out", 0) or 0,
                           uso.get("razonamiento", 0) or 0),
                       juez, batch=True, llamadas=1)


# ==========================================================================
# Estado local
# ==========================================================================

def leer_jsonl(ruta: pathlib.Path) -> list[dict]:
    if not ruta.exists():
        return []
    with open(ruta, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def agregar_jsonl(ruta: pathlib.Path, filas: list[dict]) -> None:
    """Append + flush + fsync: lo pagado no puede quedar solo en memoria."""
    import os
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "a", encoding="utf-8") as fh:
        for f in filas:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def ahora() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


@dataclass
class Estado:
    """Lo que dicen los archivos locales."""
    #: `{(juez, response_id)}` con resultado legible.
    hechos: set
    #: `{lote: evento intento}` de los lotes enviados y no recogidos.
    en_vuelo: dict
    #: `{lote: evento intento}` sin `enviado` ni `fallo_envio`.
    huerfanos: dict
    #: `{(juez, response_id): n}` resultados con error.
    errores: dict
    gastado: float
    comprometido: float

    def pedidos(self) -> set:
        """`{(juez, response_id)}` en vuelo."""
        return {(i["juez"], r) for i in self.en_vuelo.values()
                for r in i["response_ids"]}


def estado(carpeta: pathlib.Path) -> Estado:
    eventos = leer_jsonl(carpeta / "lotes.jsonl")
    intentos = {e["lote"]: e for e in eventos if e["evento"] == "intento"}
    enviados = {e["lote"] for e in eventos if e["evento"] == "enviado"}
    fallidos = {e["lote"] for e in eventos if e["evento"] == "fallo_envio"}
    recogidos = {e["lote"] for e in eventos if e["evento"] == "recogido"}
    en_vuelo = {k: v for k, v in intentos.items()
                if k in enviados and k not in recogidos}
    huerfanos = {k: v for k, v in intentos.items()
                 if k not in enviados and k not in fallidos}
    hechos, errores, gastado = set(), {}, 0.0
    # Un lote bajado dos veces (corte entre resultados y `recogido`) deja
    # líneas repetidas: cuentan una vez.
    unicos = {(r["lote"], r["juez"], r["response_id"]): r
              for r in leer_jsonl(carpeta / "resultados.jsonl")}
    for r in unicos.values():
        gastado += r["costo_usd"]
        k = (r["juez"], r["response_id"])
        if r["error"] is None:
            hechos.add(k)
        else:
            errores[k] = errores.get(k, 0) + 1
    return Estado(hechos, en_vuelo, huerfanos, errores, gastado,
                  sum(v["estimado_usd"] for v in en_vuelo.values()))


def lotes_id() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + \
        "-" + uuid.uuid4().hex[:6]


@dataclass(frozen=True)
class Lote:
    juez: P.JuezPol
    casos: tuple[P.RespuestaCaso, ...]
    estimado_usd: float


def pendientes(casos, est: Estado, jueces=JUECES,
               max_intentos: int = MAX_INTENTOS) -> dict:
    """`{juez.nombre: [casos]}` que faltan: sin resultado legible, no en
    vuelo y con menos de `max_intentos` errores."""
    pedidos = est.pedidos()
    out = {}
    for j in jueces:
        out[j.nombre] = [c for c in casos
                         if (j.nombre, c.response_id) not in est.hechos
                         and (j.nombre, c.response_id) not in pedidos
                         and est.errores.get((j.nombre, c.response_id), 0)
                         < max_intentos]
    return out


def armar_lotes(casos, est: Estado, tamano: int, jueces=JUECES,
                max_bytes: int = MAX_BYTES_LOTE) -> list[Lote]:
    """Los lotes que faltan, intercalados por juez (lote 1 de cada juez,
    después el 2…), para que el tope corte a los tres jueces parejos y no
    deje respuestas con un solo voto. Cada lote: hasta `tamano`
    respuestas y `max_bytes` de líneas."""
    por_juez = pendientes(casos, est, jueces)
    trozos = {}
    for j in jueces:
        lista, actual, bytes_ = [], [], 0
        for c in por_juez[j.nombre]:
            b = len(json.dumps(P.linea_batch_p6(j, c),
                               ensure_ascii=False).encode())
            if actual and (len(actual) >= tamano or bytes_ + b > max_bytes):
                lista.append(actual)
                actual, bytes_ = [], 0
            actual.append(c)
            bytes_ += b
        if actual:
            lista.append(actual)
        trozos[j.nombre] = lista
    lotes = []
    for i in range(max((len(v) for v in trozos.values()), default=0)):
        for j in jueces:
            if i < len(trozos[j.nombre]):
                cs = tuple(trozos[j.nombre][i])
                lotes.append(Lote(j, cs, sum(costo_estimado(j, c)
                                             for c in cs)))
    return lotes


@dataclass
class ResultadoEnvio:
    enviados: list[str] = field(default_factory=list)
    retenido: Lote | None = None
    error: str | None = None
    #: `serial`: hay un lote en vuelo; se envía el siguiente al recogerlo.
    esperando: bool = False


def enviar(carpeta: pathlib.Path, lotes: list[Lote], tope_usd: float,
           despachar, etiqueta: str, serial: bool = False) -> ResultadoEnvio:
    """Envía los lotes en orden mientras quepan bajo el tope. `despachar`
    = `(juez, lineas, etiqueta) -> (batch_id, estado)`.

    Antes de cada lote: si `gastado real + comprometido + su estimación >
    tope`, NO se envía y se detiene (los siguientes tampoco). Se registra
    `intento` antes de llamar y `enviado` con el id apenas vuelve; un error
    del proveedor queda como `fallo_envio` y detiene.

    `serial`: un lote por llamada y solo si no hay ninguno en vuelo, así que
    lo comprometido es cero y cada lote se decide con el gasto REAL de los
    anteriores más su propia estimación (lo único que no se conoce antes de
    pedirlo)."""
    est = estado(carpeta)
    if est.huerfanos:
        raise EstadoInconsistente(
            f"lotes con intento y sin registro de envío: "
            f"{sorted(est.huerfanos)}. Revisar en el proveedor si se "
            f"crearon y registrarlos (o marcar fallo_envio) antes de enviar "
            f"más: reenviarlos a ciegas puede pagar dos veces.")
    gastado, comprometido = est.gastado, est.comprometido
    out = ResultadoEnvio()
    if serial:
        if est.en_vuelo:
            out.esperando = True
            return out
        lotes = lotes[:1]
    ruta = carpeta / "lotes.jsonl"
    for lote in lotes:
        if gastado + comprometido + lote.estimado_usd > tope_usd:
            out.retenido = lote
            return out
        lid = lotes_id()
        agregar_jsonl(ruta, [{
            "evento": "intento", "lote": lid, "juez": lote.juez.nombre,
            "proveedor": lote.juez.proveedor, "modelo": lote.juez.modelo,
            "prompt_sha": P.PROMPT_SHA_P6,
            "response_ids": [c.response_id for c in lote.casos],
            "estimado_usd": round(lote.estimado_usd, 6), "en": ahora()}])
        try:
            bid, st = despachar(lote.juez,
                                [P.linea_batch_p6(lote.juez, c)
                                 for c in lote.casos], etiqueta)
        except (Exception, SystemExit) as e:  # noqa: BLE001
            # El mensaje de SystemExit de `polaridad_batch` trae el código
            # HTTP y el cuerpo, nunca la URL (la de Google lleva la llave).
            msg = (str(e) if isinstance(e, SystemExit)
                   else type(e).__name__)[:500]
            agregar_jsonl(ruta, [{"evento": "fallo_envio", "lote": lid,
                                  "error": msg, "en": ahora()}])
            out.error = msg
            return out
        agregar_jsonl(ruta, [{"evento": "enviado", "lote": lid,
                              "batch_id": bid, "estado": st, "en": ahora()}])
        comprometido += lote.estimado_usd
        out.enviados.append(lid)
    return out


def recoger(carpeta: pathlib.Path, casos: dict, consultar, bajar) -> dict:
    """Sondea los lotes en vuelo y persiste lo terminado.

    `consultar(juez, batch_id) -> (estado, listo, info)`;
    `bajar(juez, info) -> {response_id: (contenido, uso, modelo_efectivo)}`
    (las de `polaridad_batch`). `casos`: `{response_id: RespuestaCaso}`.

    Por cada respuesta del lote: una línea en `resultados.jsonl` con el
    crudo, el uso, el costo real y las etiquetas o el error (`ilegible:` o
    `sin_resultado`, que se vuelven a pedir). El evento `recogido` va
    después de los resultados: un corte entre los dos vuelve a bajar el
    lote, y los resultados repetidos se ignoran al leer (gana el último).

    Devuelve `{"pendientes": [...], "recogidos": [...], "rotos": [...]}`."""
    est = estado(carpeta)
    eventos = leer_jsonl(carpeta / "lotes.jsonl")
    bid = {e["lote"]: e["batch_id"] for e in eventos
           if e["evento"] == "enviado"}
    por_nombre = {j.nombre: j for j in JUECES}
    out = {"pendientes": [], "recogidos": [], "rotos": []}
    for lid, intento in sorted(est.en_vuelo.items()):
        juez = por_nombre[intento["juez"]]
        try:
            st, listo, info = consultar(juez, bid[lid])
        except (Exception, SystemExit) as e:  # noqa: BLE001
            out["rotos"].append((lid, type(e).__name__))
            continue
        if not listo:
            out["pendientes"].append((lid, juez.nombre, st))
            continue
        salidas = bajar(juez, info)
        filas = []
        for rid in intento["response_ids"]:
            caso = casos[rid]
            base = {"lote": lid, "batch_id": bid[lid], "juez": juez.nombre,
                    "juez_version": juez_version(juez, caso.reactivo_id),
                    "response_id": rid, "reactivo_id": caso.reactivo_id,
                    "en": ahora()}
            if rid not in salidas:
                filas.append({**base, "crudo": None, "uso": {},
                              "costo_usd": 0.0, "modelo_efectivo": None,
                              "error": "sin_resultado", "etiquetas": None,
                              "orden": None})
                continue
            contenido, uso, efectivo = salidas[rid]
            ms = orden(caso)
            try:
                d = P.parsear_p6(contenido, len(ms), caso.reactivo_id)
                etq, err = {str(i): {
                    "etiqueta": x.etiqueta, "no_es_la_marca": x.no_es_la_marca,
                    "aspectos_positivos": list(x.aspectos_positivos),
                    "aspectos_negativos": list(x.aspectos_negativos)}
                    for i, x in d.items()}, None
            except P.SalidaIlegible as e:
                etq, err = None, f"ilegible: {e}"
            filas.append({**base, "crudo": contenido, "uso": uso,
                          "costo_usd": round(costo_real(juez, uso), 8),
                          "modelo_efectivo": efectivo, "error": err,
                          "etiquetas": etq,
                          "orden": [m.brand_id for m in ms]})
        agregar_jsonl(carpeta / "resultados.jsonl", filas)
        agregar_jsonl(carpeta / "lotes.jsonl", [{
            "evento": "recogido", "lote": lid, "estado": st,
            "con_resultado": sum(1 for f in filas
                                 if f["error"] != "sin_resultado"),
            "en": ahora()}])
        out["recogidos"].append((lid, juez.nombre, st, len(filas)))
    return out


def juez_version(juez: P.JuezPol, reactivo_id: str) -> str:
    """El rótulo P6 de la fila: `pol-…` en 1.3, `rec-…` en 1.2 y 1.4."""
    return (P.juez_version_p6(juez) if reactivo_id == "1.3"
            else RJ.juez_version_p6(juez))


# ==========================================================================
# Decisiones: votos por ancla y consenso
# ==========================================================================

def ultimos(resultados: list[dict]) -> dict:
    """`{(juez, response_id): resultado}` legible más reciente."""
    out = {}
    for r in resultados:
        if r["error"] is None:
            out[(r["juez"], r["response_id"])] = r
    return out


@dataclass(frozen=True)
class Decision:
    ancla_id: str
    response_id: str
    brand_id: str
    pos_char: int
    reactivo_id: str
    categoria: str
    platform: str
    votos: dict          # {juez_version: etiqueta}
    no_es_la_marca: dict  # {juez_version: bool} (solo 1.3)
    etiqueta: str        # consenso o 'pendiente'
    motivo_pendiente: str | None
    unanime: bool | None


def decisiones(casos: list[P.RespuestaCaso],
               resultados: list[dict]) -> list[Decision]:
    """Una decisión por ancla de cada respuesta con al menos un voto:
    mayoría de 3 (`polaridad.consenso` en 1.3, `recomendacion_juez.
    consenso_p6` en 1.2 y 1.4)."""
    ult = ultimos(resultados)
    out = []
    for c in casos:
        ms = orden(c)
        votos = [ult[(j.nombre, c.response_id)] for j in JUECES
                 if (j.nombre, c.response_id) in ult]
        if not votos:
            continue
        for i, m in enumerate(ms, start=1):
            v, nem = {}, {}
            for r in votos:
                if r["orden"][i - 1] != m.brand_id:
                    raise EstadoInconsistente(
                        f"{c.response_id}: el orden del resultado de "
                        f"{r['juez']} no es el del caso armado")
                e = r["etiquetas"][str(i)]
                v[r["juez_version"]] = e["etiqueta"]
                if e.get("no_es_la_marca") is not None:
                    nem[r["juez_version"]] = e["no_es_la_marca"]
            if c.reactivo_id == "1.3":
                k = P.consenso(v)
                etq, mot, un = k.polaridad, k.motivo_pendiente, k.unanime
            else:
                k = RJ.consenso_p6(v, c.reactivo_id)
                etq, mot, un = k.etiqueta, k.motivo_pendiente, k.unanime
            out.append(Decision(
                P.ancla_id(c.run_id, c.response_id, m.brand_id, m.pos_char),
                c.response_id, m.brand_id, m.pos_char, c.reactivo_id,
                c.categoria, c.platform, v, nem, etq, mot, un))
    return out


# ==========================================================================
# Filas de BigQuery
# ==========================================================================

def filas_bq(casos: list[P.RespuestaCaso], resultados: list[dict],
             lote: str, creado_en: str | None = None,
             anclas: set | None = None) -> tuple[list[dict], list[dict]]:
    """`(filas de polaridad_menciones, filas de recomendacion_veredictos)`:
    una por (ancla, juez) de cada resultado legible, con el rótulo P6.

    `anclas` (`{ancla_id}`): solo esas. Es el juicio de las anclas sin
    veredicto: la respuesta se juzga entera, pero las anclas que ya tenían
    veredicto lo conservan."""
    pol, rec = _filas_bq(casos, resultados, lote, creado_en)
    if anclas is None:
        return pol, rec
    return ([f for f in pol if f["ancla_id"] in anclas],
            [f for f in rec if f["ancla_id"] in anclas])


def _filas_bq(casos, resultados, lote, creado_en):
    from segunlaia.scoring import recomendacion_bq as RB
    creado_en = creado_en or ahora()
    ult = ultimos(resultados)
    por_nombre = {j.nombre: j for j in JUECES}
    pol, rec = [], []
    corte_sha = P.huella_corte()
    for c in casos:
        ms = orden(c)
        heads = P.encabezados(c.answer_text) if c.reactivo_id == "1.3" else None
        for j in JUECES:
            r = ult.get((j.nombre, c.response_id))
            if r is None:
                continue
            juez = por_nombre[r["juez"]]
            for i, m in enumerate(ms, start=1):
                if r["orden"][i - 1] != m.brand_id:
                    raise EstadoInconsistente(
                        f"{c.response_id}: orden distinto al del caso")
                e = r["etiquetas"][str(i)]
                if c.reactivo_id != "1.3":
                    rec.append(RB.fila_p6(c, m, e["etiqueta"], juez,
                                          r["modelo_efectivo"],
                                          r["batch_id"], lote, creado_en))
                    continue
                a = P.ancla_id(c.run_id, c.response_id, m.brand_id,
                               m.pos_char)
                jv = P.juez_version_p6(juez)
                pol.append({
                    "veredicto_id": P.veredicto_id(a, jv), "ancla_id": a,
                    "run_id": c.run_id, "response_id": c.response_id,
                    "brand_id": m.brand_id, "pos_char": m.pos_char,
                    "mencion": m.mencion,
                    "matcher_version": c.matcher_version,
                    "reactivo_id": c.reactivo_id, "platform": c.platform,
                    "categoria": c.categoria, "polaridad": e["etiqueta"],
                    "no_es_la_marca": e["no_es_la_marca"], "rol": "base",
                    "regla_corte": P.corte(c.answer_text, m.pos_char, heads),
                    "juez_version": jv, "modelo": juez.modelo,
                    "modelo_efectivo": r["modelo_efectivo"],
                    "familia_juez": juez.familia, "politica_version": None,
                    "prompt_sha": P.PROMPT_SHA_P6, "corte_sha": corte_sha,
                    "batch_id": r["batch_id"], "etiqueta": lote,
                    "creado_en": creado_en})
    return pol, rec
