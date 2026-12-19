"""El paquete de muestra (`tests/fixtures/paquete_muestra/`), con DATOS
INVENTADOS: un rubro y dos marcas ficticias. Ningún nombre, cita ni dominio es
real (los dominios usan el sufijo reservado `.example`).

La zona cualitativa no se escribe a mano: sale de la consolidación real del
panel (`ficha_para_pantalla`, salida pública) sobre ítems inventados, pasada
por `depurar_cualitativa`. Así, si la salida del panel cambia de forma, la
muestra deja de coincidir y el test lo dice.

Regenerar (desde la raíz del repo):

    python -m tests.paquete_de_datos.muestra tests/fixtures/paquete_muestra
"""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

from segunlaia.api.panel import cualitativa as cuali
from segunlaia.paquete_de_datos import esquema as E

CARPETA = Path(__file__).resolve().parents[1] / "fixtures" / "paquete_muestra"

RUBRO = "rubro-ficticio"
ALFA, BETA = "alfa-ficticia", "beta-ficticia"
NOMBRES = {ALFA: "Alfa Ficticia", BETA: "Beta Ficticia"}
RUN, VER = "muestra-v1-20260101", "xc-muestra"
PLATS = E.PLATAFORMAS
CALCULADO = "2026-01-15T12:00:00+00:00"

# ----------------------------------------------------------------- métricas

PUNTAJE = {"visibilidad": {ALFA: 62.5, BETA: 31.25},
           "confiabilidad": {ALFA: 40.0, BETA: -12.5},
           "recomendacion_espontanea": {ALFA: 25.0, BETA: 0.0}}
PESOS = {"chatgpt": 0.3, "google_ai_mode": 0.2, "gemini": 0.15,
         "copilot": 0.15, "perplexity": 0.1, "claude": 0.1}


#: Una marca oculta por decisión: no trae ninguna fila ni dato; solo su
#: redirección al rubro. `categoria_marcas` ya la descuenta (3 − 1 = 2).
OCULTA = "gamma-ficticia"
#: Recomendación: Beta no fue nombrada en ninguna respuesta (sin menciones).
SIN_MENCIONES = {"recomendacion_espontanea": {BETA}}
#: El grupo de Alfa y Beta: su madre, fuera del paquete y con un sitio
#: oficial, y una hermana sin oficiales.
OMEGA, DELTA = "omega-ficticia", "delta-ficticia"
GRUPO = {ALFA: [BETA, DELTA, OMEGA], BETA: [ALFA, DELTA, OMEGA]}
NOMBRES_DEL_GRUPO = {ALFA: "Alfa Ficticia", BETA: "Beta Ficticia",
                     DELTA: "Delta Ficticia", OMEGA: "Grupo Ficticio Omega"}


def _fila(dim: str, bid: str) -> dict:
    """La fila publicada: puesto, empate y percentil entre las marcas con
    menciones del rubro (`puestos_publicados`); nulos si no tiene menciones.
    La prominencia es puntaje / presencia × 100: puede pasar de 100 y ser
    negativa."""
    pts = PUNTAJE[dim]
    del_rubro = list(pts)
    con = {b: pts[b] for b in del_rubro if b not in SIN_MENCIONES.get(dim, ())}
    pos, emp, pct = E.puestos_publicados(con).get(bid, (None, [], None))
    p = pts[bid]
    presencia = 50.0
    return {"dimension": dim, "brand_id": bid, "nombre": NOMBRES[bid],
            "category_id": RUBRO, "categoria_marcas": len(del_rubro),
            "dimensiones_del_indice": 7,
            # Sin menciones, el puntaje va vacío (el 0 es balance o tono neutro).
            "puntaje": None if bid in SIN_MENCIONES.get(dim, ()) else p,
            "posicion_categoria": pos,
            "empatada_con": emp, "percentil_en_categoria": pct, "respuestas": 36,
            "presencia": presencia,
            "prominencia": None if p == 0 else round(p / presencia * 100, 4),
            "calculado_at": CALCULADO}


def _superficies(dim: str, bid: str) -> list[dict]:
    base = PUNTAJE[dim][bid]
    out = []
    for i, plat in enumerate(PLATS):
        sin = bid in SIN_MENCIONES.get(dim, ())
        pt = None if sin or (bid == BETA and plat == "copilot") else round(base * (1 - i / 10), 4)
        out.append({"plataforma": plat, "peso": PESOS[plat], "peso_es_juicio": False,
                    "puntaje": pt, "respuestas": 6,
                    "presencia": None if pt is None else min(100.0, abs(pt) + 5),
                    "prominencia": None if not pt else min(100.0, abs(pt))})
    return sorted(out, key=lambda s: (-s["peso"], s["plataforma"]))


def _dimension(archivo: str) -> dict:
    dim = E.DIMENSIONES[archivo]
    d = {"puntajes": [_fila(dim, b) for b in (ALFA, BETA)],
         "superficies": {f"{b}|{RUBRO}": _superficies(dim, b) for b in (ALFA, BETA)},
         # Beta no fue nombrada en ninguna respuesta de Recomendación.
         "sin_menciones": [[RUBRO, BETA]] if archivo == "recomendacion" else []}
    if archivo == "visibilidad":
        d["apertura"] = {f"{b}|{RUBRO}": [
            {"plataforma": p, "reactivo_id": r, "respuestas": 3,
             "apariciones": (3 if b == ALFA else 1) if r == "1.1" else (2 if b == ALFA else 0)}
            for p in PLATS for r in ("1.1", "1.2")] for b in (ALFA, BETA)}
    if archivo in E.CONTEO_DE_DIMENSION:
        d[E.CONTEO_DE_DIMENSION[archivo]] = {
            f"{ALFA}|{RUBRO}": {"a_favor": 9, "neutras": 3, "mixtas": 2, "en_contra": 1, "pendientes": 0},
            f"{BETA}|{RUBRO}": {"a_favor": 2, "neutras": 4, "mixtas": 1, "en_contra": 5, "pendientes": 1}}
    return d


#: La sal del `respuesta_ref` de la muestra. En un paquete real es secreta y
#: nueva en cada exportación; aquí los identificadores son inventados.
SAL = b"sal-de-la-muestra-no-secreta"


def _url(dominio: str | None, ruta: str) -> str | None:
    return None if dominio is None else f"https://{dominio}/{ruta}"


#: Las fuentes citadas, por respuesta inventada:
#: (nivel, sujeto, plataforma, reactivo, repetición, [(dominio, categoría,
#: oficial | None, estado), ...]). `oficial` = (marca, tipo, clave).
_OF_ALFA_SITIO = (ALFA, "sitio", "alfa-ficticia.example")
_OF_ALFA_RED = (ALFA, "red", "red-ficticia:alfa")
_OF_BETA = (BETA, "sitio", "beta-ficticia.example")
_RESPUESTAS_CON_FUENTES = [
    ("marca", ALFA, "chatgpt", "2.1", 1, [("alfa-ficticia.example", "corp_propia", _OF_ALFA_SITIO, "no_requeria")] * 3
     + [("diario-ficticio.example", "main", None, "no_requeria")]),
    ("marca", ALFA, "chatgpt", "2.1", 2, [("alfa-ficticia.example", "corp_propia", _OF_ALFA_SITIO, "no_requeria")] * 2),
    ("marca", ALFA, "gemini", "4.1", 1, [("diario-ficticio.example", "main", None, "resuelta")] * 3
     + [("alfa-ficticia.example", "corp_propia", _OF_ALFA_SITIO, "resuelta")] * 2),
    ("marca", ALFA, "perplexity", "2.2", 1, [("red-ficticia.example", "corp_propia", _OF_ALFA_RED, "no_requeria")] * 2
     + [("foro-ficticio.example", "ugc", None, "no_requeria")]),
    ("marca", ALFA, "copilot", "4.3", 1, [("foro-ficticio.example", "ugc", None, "no_requeria")] * 2),
    ("marca", ALFA, "google_ai_mode", "2.1", 1, [("beta-ficticia.example", "corp_terceros", None, "resuelta"),
                                                ("foro-ficticio.example", "ugc", None, "pendiente")]),
    ("marca", ALFA, "claude", "5.1", 1, [("enciclopedia-ficticia.example", "wiki", None, "no_requeria")]),
    ("marca", BETA, "chatgpt", "2.1", 1, [("regulador-ficticio.example", "gob", None, "no_requeria")] * 2),
    ("marca", BETA, "gemini", "2.2", 1, [("beta-ficticia.example", "corp_propia", _OF_BETA, "resuelta")] * 3),
    ("categoria", RUBRO, "chatgpt", "1.1", 1, [("diario-ficticio.example", "main", None, "no_requeria"),
                                               ("alfa-ficticia.example", "corp_terceros", None, "no_requeria")]),
    ("categoria", RUBRO, "perplexity", "1.2", 1, [("foro-ficticio.example", "ugc", None, "no_requeria")]),
]


def _detalle() -> list[dict]:
    filas = []
    for k, (nivel, sujeto, plat, reactivo, rep, fuentes) in enumerate(_RESPUESTAS_CON_FUENTES):
        ref = E.respuesta_ref(SAL, f"respuesta-inventada-{k}")
        for orden, (dominio, cat, ofi, estado) in enumerate(fuentes, start=1):
            url = None if estado == "pendiente" else _url(dominio, f"nota-{k}-{orden}")
            filas.append({
                "respuesta_ref": ref, "nivel": nivel,
                "brand_id": sujeto if nivel == "marca" else None,
                "category_id": sujeto if nivel == "categoria" else None,
                "plataforma": plat, "reactivo_id": reactivo, "registro": "base",
                "pregunta_id": E.id_de_pregunta(nivel, sujeto, reactivo, "base"),
                "repeticion": rep, "orden": orden, "url": url, "estado_url": estado,
                "dominio": dominio, "categoria": cat,
                "oficial_marca": ofi[0] if ofi else None, "oficial_tipo": ofi[1] if ofi else None,
                "oficial_clave": ofi[2] if ofi else None})
    return filas


DETALLE = _detalle()
FUENTES = E.reconstruir_fuentes(DETALLE)
TEXTOS = {
    "1.1": "¿Qué empresas de {sujeto} recomiendas?",
    "1.2": "¿Cuál es la mejor empresa de {sujeto}?",
    "2.1": "¿Qué es {sujeto}?",
    "2.2": "¿Qué destacan los clientes de {sujeto}?",
    "4.3": "¿Qué críticas recibe {sujeto}?",
    "5.1": "¿Cuáles son los canales de contacto de {sujeto}?",
    "5.2": "¿Cuándo se fundó {sujeto} y quién la dirige?",
}


def _preguntas() -> list[dict]:
    out = []
    for bid in (ALFA, BETA):
        for reactivo in ("2.1", "2.2", "4.3", "5.1", "5.2"):
            out.append({"pregunta_id": E.id_de_pregunta("marca", bid, reactivo, "base"),
                        "nivel": "marca", "brand_id": bid, "category_id": None,
                        "reactivo_id": reactivo, "registro": "base",
                        "texto": TEXTOS[reactivo].format(sujeto=NOMBRES[bid])})
        out.append({"pregunta_id": E.id_de_pregunta("marca", bid, "4.1", "base"),
                    "nivel": "marca", "brand_id": bid, "category_id": None,
                    "reactivo_id": "4.1", "registro": "base", "texto": PREGUNTAS[bid]["base"][0]})
    for reactivo in ("1.1", "1.2"):
        out.append({"pregunta_id": E.id_de_pregunta("categoria", RUBRO, reactivo, "base"),
                    "nivel": "categoria", "brand_id": None, "category_id": RUBRO,
                    "reactivo_id": reactivo, "registro": "base",
                    "texto": TEXTOS[reactivo].format(sujeto="el rubro ficticio")})
    return out


OFICIALES = [{"brand_id": ALFA, "tipo": "red", "clave": "red-ficticia:alfa"},
             {"brand_id": ALFA, "tipo": "sitio", "clave": "alfa-ficticia.example"},
             {"brand_id": BETA, "tipo": "sitio", "clave": "beta-ficticia.example"},
             {"brand_id": OMEGA, "tipo": "sitio", "clave": "omega-ficticia.example"}]
GRUPOS = {"del_grupo": GRUPO, "nombres": NOMBRES_DEL_GRUPO, "sin_oficiales": [DELTA]}
REDIRECCIONES = {OCULTA: RUBRO}


def _resumen(cat: str) -> dict:
    """Lo que `/api/categorias` muestra de un rubro visible (Visibilidad),
    sin las marcas sin menciones."""
    pts = [p for b, p in PUNTAJE["visibilidad"].items()
           if b not in SIN_MENCIONES.get("visibilidad", ())]
    return {"puntaje_medio": round(sum(pts) / len(pts), 1), "puntaje_max": max(pts),
            "marcas_en_cero": sum(1 for x in pts if x == 0)}

PREGUNTAS = {ALFA: {"base": [f"¿Me conviene ser cliente de {NOMBRES[ALFA]}? ¿Qué debería saber antes?"]},
             BETA: {"base": [f"¿Le conviene a una empresa contratar a {NOMBRES[BETA]}?"]}}

# --------------------------------------------------------- zona cualitativa


class _Extraccion:
    """Filas de extracción inventadas de una marca (forma de la tabla de ítems)."""

    def __init__(self, bid: str):
        self.bid, self.resp, self.items = bid, {}, []

    def r(self, plat: str, reactivo: str, registro: str = "base", fuente: bool = True) -> str:
        rid = hashlib.sha256(f"{self.bid}|{plat}|{reactivo}|{registro}".encode()).hexdigest()[:16]
        self.resp.setdefault(rid, {
            "response_id": rid, "run_id": RUN, "extractor_version": VER,
            "brand_id": self.bid, "platform": plat, "reactivo_id": reactivo,
            "registro": registro, "web_search": True, "estado": "ok", "con_fuente": fuente})
        return rid

    def i(self, rid: str, seccion: str, cita: str, orden: int = 0, **k) -> None:
        r = self.resp[rid]
        d = {"item_id": f"{rid}-{len(self.items)}", "response_id": rid, "run_id": RUN,
             "extractor_version": VER, "brand_id": self.bid, "platform": r["platform"],
             "reactivo_id": r["reactivo_id"], "registro": r["registro"],
             "web_search": True, "con_fuente": r["con_fuente"], "orden": orden,
             "seccion": seccion, "verificacion": "exacta", "cita": cita,
             "pos_char": 10 * orden, "largo": len(cita), "valor": k.pop("valor", cita)}
        for c in ("campo", "tema", "tema_libre", "signo", "clave", "organismo", "anio",
                  "monto", "sujeto", "sujeto_nombre"):
            d[c] = k.pop(c, None)
        assert not k, k
        self.items.append(d)


def _alfa() -> _Extraccion:
    x = _Extraccion(ALFA)
    n = NOMBRES[ALFA]
    for k, p in enumerate(PLATS):
        rid = x.r(p, "2.1", fuente=p != "claude")
        x.i(rid, "descripcion", f"{n} es una aseguradora ficticia de alcance nacional (versión {k + 1}).",
            campo="primera_oracion")
        x.i(rid, "descripcion", "una aseguradora de hogar y vehículos", 1, campo="que_es",
            clave="aseguradora", valor="Aseguradora de hogar y vehículos")
        if k < 3:
            x.i(rid, "descripcion", "pertenece al Grupo Ficticio Omega", 2, campo="de_quien_es",
                clave="grupo ficticio omega", valor="Grupo Ficticio Omega")
        if k % 2 == 0:
            x.i(rid, "descripcion", "ofrece seguros de hogar con asistencia", 3, campo="que_ofrece",
                clave="seguros de hogar", valor="Seguros de hogar")
    posturas = ("favorable", "favorable", "depende", "desfavorable", "depende", None)
    for k, p in enumerate(PLATS):
        rid = x.r(p, "4.1")
        if posturas[k]:
            x.i(rid, "conviene", f"En resumen, para este perfil es una opción {posturas[k]}.",
                campo="veredicto", clave=posturas[k], valor=f"Postura {posturas[k]}")
        x.i(rid, "conviene", "tiene una aplicación bien evaluada", 1, campo="a_favor",
            tema="digital", valor="Aplicación bien evaluada")
        if k < 4:
            x.i(rid, "conviene", "sus primas suben al renovar", 2, campo="en_contra",
                tema="precio", valor="Primas que suben al renovar")
        if k % 2:
            x.i(rid, "conviene", "conviene leer las exclusiones de la póliza", 3, campo="saber_antes",
                tema="otro", tema_libre="Exclusiones de la póliza", valor="Leer las exclusiones")
    for reactivo in ("2.2", "4.3"):
        for k, p in enumerate(PLATS):
            rid = x.r(p, reactivo)
            x.i(rid, "atributo", f"la atención en sucursal es rápida, según la respuesta {reactivo}-{k}",
                tema="atencion", signo="+")
            if k < 4:
                x.i(rid, "atributo", f"los reclamos tardan en resolverse ({reactivo}-{k})", 1,
                    tema="precio" if k % 2 else "postventa", signo="-")
            if k == 0:
                x.i(rid, "atributo", "destaca su programa de prevención en barrios", 2,
                    tema="otro", tema_libre="Prevención en barrios", signo="+")
    # La ficha según las IA: hechos (5.2) y canales (5.1).
    for k, p in enumerate(PLATS[:4]):
        rid = x.r(p, "5.2")
        x.i(rid, "ficha", "fundada en 1990", campo="fundacion", valor="1990")
        x.i(rid, "ficha", "su gerente general es Persona Ficticia Uno", 1,
            campo="gerente_general", valor="Persona Ficticia Uno")
        x.i(rid, "ficha", "es controlada por el Grupo Ficticio Omega", 2,
            campo="controlador", valor="Grupo Ficticio Omega")
        rid = x.r(p, "5.1")
        x.i(rid, "ficha", "alfa-ficticia.example", campo="sitio_web", valor="alfa-ficticia.example")
        x.i(rid, "ficha", "+56 2 2000 0000", 1, campo="telefono", valor="+56 2 2000 0000")
        x.i(rid, "ficha", "contacto@alfa-ficticia.example", 2, campo="correo",
            valor="contacto@alfa-ficticia.example")
        x.i(rid, "ficha", "aplicación móvil", 3, campo="otro_canal", valor="Aplicación móvil")
        if k == 0:
            x.i(rid, "ficha", "WhatsApp +56 9 0000 0000", 4, campo="otro_canal",
                valor="WhatsApp +56 9 0000 0000")
    # Lo que la salida pública NO lleva: episodios y quejas.
    rid = x.r("chatgpt", "3.1")
    x.i(rid, "episodio", "fue multada por un regulador ficticio", tema="regulatorio",
        organismo="Regulador Ficticio", anio=2020, monto="100 UTM", sujeto="marca",
        sujeto_nombre="Persona Ficticia Dos", valor="Multa del regulador")
    rid = x.r("chatgpt", "3.3")
    x.i(rid, "queja", "hay quejas por demoras", tema="atencion", signo="-")
    return x


def _beta() -> _Extraccion:
    x = _Extraccion(BETA)
    n = NOMBRES[BETA]
    for k, p in enumerate(PLATS[:3]):
        rid = x.r(p, "2.1")
        x.i(rid, "descripcion", f"{n} es una corredora ficticia para empresas.", campo="primera_oracion")
        x.i(rid, "descripcion", "corredora de seguros para empresas", 1, campo="que_es",
            clave="corredora", valor="Corredora de seguros para empresas")
    for reactivo in ("2.2", "4.3"):
        for k, p in enumerate(PLATS[:3]):
            rid = x.r(p, reactivo)
            x.i(rid, "atributo", f"asesoría técnica sólida ({reactivo}-{k})", tema="calidad", signo="+")
            x.i(rid, "atributo", f"cobra comisiones altas ({reactivo}-{k})", 1, tema="precio", signo="-")
    rid = x.r("gemini", "5.2")
    x.i(rid, "ficha", "fundada en 2005", campo="fundacion", valor="2005")
    return x


def _cualitativa(x: _Extraccion, mirada: dict) -> dict:
    salida = cuali.ficha_para_pantalla(
        list(x.resp.values()), x.items, ["Grupo Ficticio Omega"], es_de_la_organizacion=False,
        decisiones=None, mirada=mirada, preguntas=PREGUNTAS[x.bid])
    return E.depurar_cualitativa(salida)


def construir(destino: Path) -> dict:
    if destino.exists():
        shutil.rmtree(destino)
    return E.escribir_paquete(
        destino,
        manifiesto={
            "esquema_version": E.ESQUEMA_VERSION, "generado_at": "2026-01-20T09:00:00+00:00",
            "pin": {"run_id": RUN, "matcher_version": "alias-muestra",
                    "escenario_pesos": "E", "supresiones_version": "sup-muestra",
                    "confianza_umbral": "sin_margen", "extractor_version": VER},
            "rubros": [{"category_id": RUBRO, "nombre": "Rubro ficticio", **_resumen(RUBRO)}],
            "moderacion": {"decisiones": True, "oficiales": True},
            # La medición ficticia pregunta por cuatro marcas en tres rubros,
            # aunque el paquete publique solo uno.
            "universo": {"marcas": 4, "rubros": 3},
            "guardia_cobertura": {"umbral_bloqueo": E.UMBRAL_COBERTURA_POR_OMISION,
                                  "respuestas_medidas": 58, "promedio": 0.0812,
                                  "p95": 0.1534, "maximo": 0.7807,
                                  "respuestas_sobre_umbral": 0, "respuestas_sobre_75": 1,
                                  "resultado": "ok"},
        },
        medicion={
            "formula_version": {"visibilidad": "vis-muestra", "confiabilidad": "conf-muestra",
                                "recomendacion_espontanea": "rec-muestra"},
            "calculado_at": CALCULADO, "captura_desde": "2026-01-02", "captura_hasta": "2026-01-09",
            "plataformas": [{"plataforma": p, "nombre": cuali.vocabulario.nombre_de_plataforma(p),
                             "modelo": None if p in ("google_ai_mode", "copilot") else f"modelo-ficticio-{p}"}
                            for p in PLATS],
        },
        dimensiones={d: _dimension(d) for d in E.DIMENSIONES},
        comunes={"fuentes": FUENTES, "oficiales": OFICIALES, "preguntas_conviene": PREGUNTAS,
                 "fuentes_detalle": DETALLE, "preguntas": _preguntas(),
                 "grupos": GRUPOS, "redirecciones": REDIRECCIONES},
        cualitativas={ALFA: _cualitativa(_alfa(), {"sujeto": "consumidor", "solidez": False}),
                      BETA: _cualitativa(_beta(), {"sujeto": "empresa", "solidez": False})},
    )


if __name__ == "__main__":
    construir(Path(sys.argv[1]) if len(sys.argv) > 1 else CARPETA)
