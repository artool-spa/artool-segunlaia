"""La ficha de una marca de banca, completa: el universo de prueba de la pantalla.

**De dónde salen los números.** `ficha_banca.fixture.json` conserva, de la
maqueta de la ficha, lo que describe a Banco de Chile en la categoría Banca:
las once marcas con su puntaje y su puesto en Visibilidad y en Confiabilidad,
las seis plataformas con peso, puntaje y presencia, las fuentes citadas, la
zona cualitativa y ocho respuestas. Son VALORES DE EJEMPLO: las respuestas y
las citas están escritas a mano para los tests (no son respuestas de una IA),
y las cifras no se actualizan con cada medición.

**Lo que NO está en la maqueta y se arma aquí, declarado.** Las plataformas de
las otras diez marcas (`_superficies_de_otras`: el puntaje de la marca por una
proporción fija por plataforma), la Recomendación de las otras marcas (80 % de
su Confiabilidad), el conteo de menciones y las citas por sitio (repartidas
entre plataformas en proporción a las de la maqueta). El promedio de la
categoría y todo lo demás lo calcula el servidor REAL del panel con el store
estático: aquí no hay ninguna capa que se parezca a él.
"""
from __future__ import annotations

import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path

from fastapi import FastAPI

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.config import Brand
from tests.api.panel.datos_panel import RESPUESTAS_POR_SUPERFICIE, _fila
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

FX = json.loads((Path(__file__).parent / "ficha_banca.fixture.json").read_text(encoding="utf-8"))
#: Una segunda marca, de una categoría con muchas marcas y puntajes bajos (UNAB).
UX = json.loads((Path(__file__).parent / "ficha_unab.fixture.json").read_text(encoding="utf-8"))
UID, UCID = UX["marca"], UX["categoria"]["id"]

BID = FX["marca"]
CID = FX["categoria"]["id"]
GRUPOS = "grupos-o-holdings"
INVERSIONES = "administradoras-de-inversion"
MADRE = "quinenco"
HIJA = "banchile-inversiones"
DIMENSION_REC = "recomendacion_espontanea"
#: Cuánto de su puntaje logra una marca cualquiera en cada plataforma.
PROPORCION = {"chatgpt": 1.15, "google_ai_mode": 1.0, "gemini": 0.8,
              "claude": 0.55, "copilot": 0.9, "perplexity": 0.95}
#: Conteo de menciones juzgadas de la Recomendación: de ejemplo.
CONTEO = {"a_favor": 31, "neutras": 2, "mixtas": 3, "en_contra": 1, "pendientes": 2}
#: Conteo de menciones juzgadas de la Confiabilidad: de ejemplo, con mixtas.
CONTEO_CONF = {"a_favor": 11, "neutras": 4, "mixtas": 5, "en_contra": 8, "pendientes": 0}
PLATAFORMA_DE = {"ChatGPT": "chatgpt", "Google AI Mode": "google_ai_mode", "Gemini": "gemini",
                 "Claude": "claude", "Copilot": "copilot", "Perplexity": "perplexity"}
UMBRAL = FX["visibilidad"]["umbral"]


def puesto_estricto(puntaje: float, todos: list[float]) -> int:
    """RANK() sobre el puntaje redondeado a 4 decimales: comparten puesto solo
    los puntajes idénticos y no hay margen."""
    return 1 + sum(1 for o in todos if round(o, 4) > round(puntaje, 4))


def _marca(bid, nombre, cats, madre=None):
    return Brand(brand_id=bid, name=nombre, aliases=[], category_id=cats[0],
                 categorias_extra=tuple(cats[1:]), marca_madre=madre)


def jerarquia() -> Jerarquia:
    """Quiñenco (madre pura) → Banco de Chile → Banchile Inversiones."""
    marcas = (
        _marca(MADRE, "Quiñenco", [GRUPOS]),
        _marca(BID, FX["nombre"], [CID], MADRE),
        _marca(HIJA, "Banchile Inversiones", [INVERSIONES], BID),
        _marca(UID, UX["nombre"], [UCID]),
    )
    return Jerarquia(marcas, {MADRE: (), BID: (CID,), HIJA: (INVERSIONES,), UID: (UCID,)})


def _ranking(dimension: str) -> list[dict]:
    """Las once marcas de Banca en una dimensión: id, nombre, puntaje, puesto."""
    if dimension != DIMENSION_REC:
        return FX[dimension]["ranking"]
    base = FX["confiabilidad"]["ranking"]
    pts = {r["id"]: (FX["recomendacion"]["puntaje_estimado"] if r["id"] == BID else round(r["puntaje"] * 0.8, 4))
           for r in base}
    orden = sorted(base, key=lambda r: -pts[r["id"]])
    return [{"id": r["id"], "nombre": r["nombre"], "puntaje": pts[r["id"]],
             "puesto": puesto_estricto(pts[r["id"]], list(pts.values()))} for r in orden]


def _empates(ranking: list[dict]) -> dict[str, list[str]]:
    por_puesto: dict[int, list[str]] = {}
    for r in ranking:
        por_puesto.setdefault(r["puesto"], []).append(r["id"])
    return {r["id"]: [x for x in por_puesto[r["puesto"]] if x != r["id"]] for r in ranking}


def _filas(dimension: str) -> list[dict]:
    """Las once marcas de Banca en una dimensión, con la forma de C11."""
    ranking = _ranking(dimension)
    empates = _empates(ranking)
    propia = FX["visibilidad" if dimension == DIMENSION_REC else dimension]
    filas = []
    for r in ranking:
        es = r["id"] == BID
        f = _fila(r["id"], r["nombre"], CID, r["puntaje"],
                  propia["presencia"] if es else min(100.0, abs(r["puntaje"])),
                  propia["prominencia"] if es else (None if r["puntaje"] == 0 else min(100.0, max(abs(r["puntaje"]), 1.0))),
                  r["puesto"], len(ranking), tuple(empates[r["id"]]), umbral=UMBRAL)
        f["dimension"] = dimension
        filas.append(f)
    return filas


def _superficies_de_la_marca(dimension: str) -> list[dict]:
    if dimension == DIMENSION_REC:
        por_nombre = FX["recomendacion"]["puntaje_por_plataforma"]
        pesos = {s["id"]: s for s in FX["visibilidad"]["superficies"]}
        return [{"plataforma": PLATAFORMA_DE[n], "peso": pesos[PLATAFORMA_DE[n]]["peso"],
                 "peso_es_juicio": PLATAFORMA_DE[n] == "google_ai_mode", "puntaje": v,
                 "presencia": pesos[PLATAFORMA_DE[n]]["presencia"], "prominencia": 100.0,
                 "respuestas": RESPUESTAS_POR_SUPERFICIE} for n, v in por_nombre.items()]
    return [{"plataforma": s["id"], "peso": s["peso"], "peso_es_juicio": s["id"] == "google_ai_mode",
             "puntaje": s["puntaje"], "presencia": s["presencia"],
             "prominencia": None if s["puntaje"] == 0 else s["puntaje"],
             "respuestas": RESPUESTAS_POR_SUPERFICIE} for s in FX[dimension]["superficies"]]


def _superficies_de_otras(dimension: str, puntaje: float) -> list[dict]:
    return [{**s, "puntaje": max(-100.0, min(100.0, round(puntaje * PROPORCION[s["plataforma"]], 4))),
             "presencia": min(100.0, abs(puntaje)), "prominencia": 100.0}
            for s in _superficies_de_la_marca(dimension)]


def _superficies(dimension: str) -> dict:
    out = {BID: _superficies_de_la_marca(dimension)}
    for r in _ranking(dimension):
        if r["id"] != BID:
            out[r["id"]] = _superficies_de_otras(dimension, r["puntaje"])
    return out


def _texto_de(html: str) -> str:
    """El texto de un HTML de la maqueta, con los párrafos separados."""
    class P(HTMLParser):
        def __init__(self):
            super().__init__()
            self.t: list[str] = []

        def handle_data(self, d):
            self.t.append(d)

        def handle_endtag(self, tag):
            if tag in ("p", "li", "h1", "h2", "h3", "h4", "ul", "ol"):
                self.t.append("\n\n")

    p = P()
    p.feed(html)
    return "".join(p.t).strip()


def _respuesta_por_id() -> dict:
    """Las respuestas del fixture con la forma de la fila que lee el store."""
    out = {}
    for rid, r in FX["respuestas"].items():
        texto = _texto_de(r["html"])
        pos = texto.find(FX["nombre"])
        out[rid] = {
            "response_id": rid, "level": "brand", "brand_id": BID, "category_id": None,
            "plataforma": PLATAFORMA_DE[r["plataforma_nombre"]], "reactivo_id": r["reactivo_id"],
            "registro": "base", "run_index": r["run_index"], "web_search": r["web_search"],
            "captured_at": None, "prompt_text": _texto_de(r["prompt"]), "answer_text": texto,
            "fuentes": [{"title": f["etiqueta"], "position": i + 1, "url_final": f["url"],
                         "dominio_real": f["etiqueta"], "estado_resolucion": "no_requeria"}
                        for i, f in enumerate(r["fuentes"])],
            "menciones": [{"mencion": FX["nombre"], "pos_char": pos + 1, "orden": 1, "veces": 1,
                           "confianza": None}] if pos >= 0 else [],
        }
    return out


def _respuestas_de_celda() -> dict:
    """Las respuestas de Banco de Chile en ChatGPT (vista de celda)."""
    filas = [r for r in _respuesta_por_id().values() if r["plataforma"] == "chatgpt"]
    return {f"{BID}|chatgpt|{CID}": filas} if filas else {}


#: La marca de Banca que también tiene citas: la que el comparador compara.
CON_CITAS = "bci"


def _citas(cada: int = 1) -> list[dict]:
    """Las citas por sitio de la maqueta, repartidas entre las plataformas.
    `cada`: solo uno de cada `cada` sitios (otra marca, otro reparto)."""
    F = FX["fuentes"]
    total = sum(s["citas"] for s in F["superficies"]) or 1
    filas = []
    for d in F["dominios"][::cada]:
        for s in F["superficies"]:
            n = round(d["citas"] * s["citas"] / total)
            if n:
                filas.append({"plataforma": s["id"], "url_final": f"https://{d['dominio']}/",
                              "dominio_real": d["dominio"], "citas": n})
    return filas


def _doc(marca, tipo, clave):
    return {"brand_id": marca, "tipo": tipo, "clave": clave}


class Oficiales:
    """Los sitios y cuentas oficiales (C16) de la marca y de su grupo."""

    def documentos(self):
        return [_doc(BID, "sitio", "bancochile.cl"), _doc(BID, "red", "linkedin:company/banco-de-chile"),
                _doc(MADRE, "sitio", "quinenco.cl"), _doc(HIJA, "sitio", "banchile.cl"),
                _doc(HIJA, "red", "instagram:banchile")]


def _filas_de_unab(dimension: str) -> list[dict]:
    d = UX[dimension]
    empates = _empates(d["ranking"])
    filas = []
    for r in d["ranking"]:
        es = r["id"] == UID
        f = _fila(r["id"], r["nombre"], UCID, r["puntaje"], d["presencia"] if es else min(100.0, abs(r["puntaje"])),
                  d["prominencia"] if es else (None if r["puntaje"] == 0 else min(100.0, max(abs(r["puntaje"]), 1.0))),
                  r["puesto"], len(d["ranking"]), tuple(empates[r["id"]]), umbral=d["umbral"])
        f["dimension"] = dimension
        filas.append(f)
    return filas


def _superficies_de_unab(dimension: str) -> dict:
    def sups(puntajes):
        return [{"plataforma": s["id"], "peso": s["peso"], "peso_es_juicio": s["id"] == "google_ai_mode",
                 "puntaje": p, "presencia": s["presencia"], "prominencia": None if p == 0 else 100.0,
                 "respuestas": RESPUESTAS_POR_SUPERFICIE}
                for s, p in puntajes]
    base = UX[dimension]["superficies"]
    out = {UID: sups([(s, s["puntaje"]) for s in base])}
    for r in UX[dimension]["ranking"]:
        if r["id"] != UID:
            out[r["id"]] = sups([(s, max(-100.0, min(100.0, round(r["puntaje"] * PROPORCION[s["id"]], 4)))) for s in base])
    return out


def _extraccion() -> tuple[list[dict], list[dict], dict]:
    """Las filas de extracción (C19) de Banco de Chile, armadas con lo que dice
    la zona cualitativa de la maqueta, y las respuestas que abre el modal.

    Devuelve `(respuestas, ítems, respuesta_por_id)`. El servidor real las
    consolida (`ficha_para_pantalla`): la forma que llega a la pantalla es la
    de C22 §4, no la de la maqueta. Son valores de ejemplo, repartidos entre
    las cinco plataformas que contestan las preguntas de marca."""
    q = FX["cualitativa"]
    run, ver = "alpha-v1-20260919", "xc1-2bc42aaf102f"
    resp: dict[str, dict] = {}
    items: list[dict] = []
    por_id: dict[str, dict] = {}
    base = list(FX["respuestas"].values())

    def respuesta(plat: str, reactivo: str, registro: str = "base", k: int = 0, fuente: bool = True) -> str:
        rid = hashlib.sha256(f"{plat}|{reactivo}|{registro}|{k}".encode()).hexdigest()
        if rid not in resp:
            resp[rid] = {"response_id": rid, "run_id": run, "extractor_version": ver, "brand_id": BID,
                         "platform": plat, "reactivo_id": reactivo, "registro": registro,
                         "web_search": True, "estado": "ok", "con_fuente": fuente}
            modelo = next((r for r in _respuesta_por_id().values() if r["plataforma"] == plat), None) \
                or next(iter(_respuesta_por_id().values()))
            por_id[rid] = {**modelo, "response_id": rid, "plataforma": plat, "reactivo_id": reactivo,
                           "registro": registro}
        return rid

    def item(rid: str, seccion: str, cita: str, orden: int = 0, **k) -> None:
        r = resp[rid]
        d = {"response_id": rid, "run_id": run, "extractor_version": ver, "brand_id": BID,
             "platform": r["platform"], "reactivo_id": r["reactivo_id"], "registro": r["registro"],
             "web_search": True, "con_fuente": r["con_fuente"], "orden": orden, "seccion": seccion,
             "verificacion": "exacta", "cita": cita, "pos_char": 1, "largo": len(cita), "valor": k.pop("valor", cita)}
        for c in ("campo", "tema", "tema_libre", "signo", "clave", "organismo", "anio", "monto", "sujeto", "sujeto_nombre"):
            d[c] = k.pop(c, None)
        items.append(d)

    plats = list(PLATAFORMA_DE.values())[:0] or ["chatgpt", "claude", "gemini", "google_ai_mode", "perplexity"]
    # Cómo describen a la marca, por perfil.
    for perfil, bloque in q["publica"]["como_te_describen"].items():
        if not bloque:
            continue
        for s_ in bloque["superficies"]:
            rid = respuesta(PLATAFORMA_DE[s_["superficie"]], "2.1", perfil, fuente=bool(s_["con_fuente"]))
            item(rid, "descripcion", s_["primera_oracion"], campo="primera_oracion")
        for campo in ("que_es", "de_quien_es", "que_ofrece"):
            for x in bloque[campo]:
                for i, nombre in enumerate(x["superficies"]):
                    rid = respuesta(PLATAFORMA_DE[nombre], "2.1", perfil)
                    item(rid, "descripcion", x["valor"], orden=1 + i, campo=campo, valor=x["valor"])
    # ¿Conviene? (4.1): la maqueta no la trae; filas de ejemplo en los tres
    # registros, con una conclusión por plataforma (una no concluye) y temas
    # que repiten dos o más IA. La 2.1 financiera y laboral de arriba es la
    # forma de un pin v1: la descripción las ignora.
    posturas = ("favorable", "depende", "depende", "desfavorable", None)
    temas = {"base": (("a_favor", "digital", "Una aplicación bien evaluada"),
                      ("en_contra", "precio", "Comisiones de mantención altas"),
                      ("saber_antes", "precio", "Revisar el costo del plan antes de abrir la cuenta")),
             "financiero": (("a_favor", "solidez", "Clasificación de riesgo alta"),
                            ("en_contra", "riesgo", "Valorización exigente de la acción"),
                            ("saber_antes", "rentabilidad", "Mirar la evolución de sus utilidades")),
             "laboral": (("a_favor", "remuneracion", "Sueldos sobre el mercado"),
                         ("en_contra", "clima_laboral", "Jefaturas con estilos dispares"),
                         ("saber_antes", "condiciones", "Preguntar por la modalidad híbrida"))}
    for perfil, filas_ in temas.items():
        for k, plat in enumerate(plats):
            rid = respuesta(plat, "4.1", perfil)
            if posturas[k]:
                item(rid, "conviene", f"En resumen, la respuesta {k + 1} es {posturas[k]} para este perfil.",
                     campo="veredicto", clave=posturas[k], valor=posturas[k])
            for j, (campo, tema, valor) in enumerate(filas_):
                if (k + j) % 3 != 2:
                    item(rid, "conviene", f"{valor}, dice la respuesta {k + 1}.", orden=1 + j,
                         campo=campo, tema=tema, valor=valor)
    # Atributos y defectos: diez respuestas (dos preguntas por plataforma).
    todas = [respuesta(p, r) for r in ("2.2", "4.3") for p in plats]

    def repartir(n: int, nombres: list[str]) -> list[str]:
        ids = {PLATAFORMA_DE[x] for x in nombres}
        pref = [r for r in todas if resp[r]["platform"] in ids] + [r for r in todas if resp[r]["platform"] not in ids]
        return pref[:n]

    for a in q["publica"]["atributos_y_defectos"]:
        for rid in repartir(a["n"], a["superficies"]):
            item(rid, "atributo", a["cita"]["texto"], tema=a["tema"], tema_libre=a.get("tema_libre"), signo=a["signo"])
    # Episodios, quejas y ficha (zona privada).
    todas = [respuesta(p, r) for r in ("3.1", "3.2") for p in plats]
    for e in q["privada"]["episodios"]:
        for rid in repartir(e["n_ia"], e["superficies"]):
            item(rid, "episodio", e["cita"]["texto"], valor=e["episodio"], tema="regulatorio", organismo=e.get("organismo"),
                 anio=e.get("anio"), monto=e.get("monto"), sujeto="marca" if e["atribucion"] == "directa" else "grupo")
    todas = [respuesta(p, "3.3", "base", k) for k in (0, 1) for p in plats][:8]
    for qj in q["privada"]["quejas"]:
        for rid in repartir(qj["n"], qj["superficies"]):
            item(rid, "queja", qj["cita"]["texto"], tema=qj["tema"], tema_libre=qj.get("tema_libre"), signo="-")
    fi = q["privada"]["ficha_segun_ias"]
    for campo, mm in fi["matriz"].items():
        for nombre, celda in mm.items():
            rid = respuesta(PLATAFORMA_DE[nombre], "5.2")
            item(rid, "ficha", celda["valor"], campo=campo)
    for nombre, c in fi["canales"].items():
        rid = respuesta(PLATAFORMA_DE[nombre], "5.1")
        if c.get("sitio"):
            item(rid, "ficha", c["sitio"], campo="sitio_web")
        for t in c.get("telefonos", []):
            item(rid, "ficha", t, campo="telefono")
        for t in c.get("correos", []):
            item(rid, "ficha", t, campo="correo")
        for t in c.get("otros", []):
            item(rid, "ficha", t, campo="otro_canal")
    return list(resp.values()), items, por_id


def datos() -> dict:
    """El store de Visibilidad: Banca más Banchile Inversiones, la hija del grupo."""
    filas = _filas("visibilidad")
    filas.append(_fila(HIJA, "Banchile Inversiones", INVERSIONES, 81.4533, 90.0, 90.0, 1, 1))
    filas += _filas_de_unab("visibilidad")
    ext_resp, ext_items, ext_por_id = _extraccion()
    return {
        "extraccion": {BID: (ext_resp, ext_items)},
        "puntajes": filas, "superficies": {**_superficies("visibilidad"), **_superficies_de_unab("visibilidad")},
        "apertura": {}, "respuestas": _respuestas_de_celda(), "citas": {BID: _citas(), CON_CITAS: _citas(2)},
        "respuesta_por_id": {**_respuesta_por_id(), **ext_por_id},
        "validacion": {"filas": len(filas), "marcas": len(filas), "categorias": 2,
                       "filas_comparables": len(filas), "cardinalidad_intacta": True},
        "invariante": {"cada_offset_apunta_a_su_mencion": True},
    }


def datos_de_confiabilidad() -> dict:
    filas = _filas("confiabilidad")
    h = _fila(HIJA, "Banchile Inversiones", INVERSIONES, 47.1333, 90.0, 90.0, 1, 1)
    h["dimension"] = "confiabilidad"
    filas.append(h)
    filas += _filas_de_unab("confiabilidad")
    return {"puntajes": filas, "superficies": {**_superficies("confiabilidad"), **_superficies_de_unab("confiabilidad")},
            "conteo_confiabilidad": {f"{BID}|{CID}": dict(CONTEO_CONF)}}


def datos_de_recomendacion() -> dict:
    return {"puntajes": _filas(DIMENSION_REC), "superficies": _superficies(DIMENSION_REC),
            "conteo_recomendacion": {f"{BID}|{CID}": dict(CONTEO)}}


def cualitativa() -> dict:
    return FX["cualitativa"]


def servidor_de_ficha(con_recomendacion: bool = True, invitado: bool = False) -> FastAPI:
    """La app REAL del panel con el store estático; sin Recomendación publicada
    (`con_recomendacion=False`) es lo que habrá en producción por ahora."""
    return create_panel_app(
        PanelStoreEstatico(datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "cliente@ejemplo.com" if invitado else "local@ejemplo.org", "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas(
            ("cliente@ejemplo.com",) if invitado else ()),
        servir_front=True, jerarquia=jerarquia(), oficiales=Oficiales(),
        store_confiabilidad=PanelStoreEstatico(datos_de_confiabilidad()),
        store_recomendacion=PanelStoreEstatico(datos_de_recomendacion()) if con_recomendacion else None,
    )
