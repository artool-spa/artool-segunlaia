"""Consolidación por marca de la zona cualitativa (C19, «Lo que el panel lee
por marca»).

Función pura sobre las filas de `extraccion_respuestas` y `extraccion_items`
de UNA marca, una corrida y una versión del extractor, más la organización
vigente (solo los nombres del grupo, para la atribución de episodios). Sin
E/S y solo biblioteca estándar: el panel la importa sin traer scoring.

Regla de publicación: un ítem consolidado es `publicable` con ≥ 2 respuestas
de ≥ 2 superficies; si no, `atenuado`. Solo cuentan respuestas con
`estado = 'ok'` e ítems cuya cita se encontró en el texto.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Mapping, Sequence

from segunlaia.cualitativa import taxonomia as T

NO_ENCONTRADA = "no_encontrada"
ORDEN_PLATAFORMAS = ("chatgpt", "claude", "gemini", "google_ai_mode",
                     "perplexity", "copilot")
REGISTROS = ("base", "financiero", "laboral")
#: «Cómo te describen» lee la 2.1 solo en el registro base (batería v2). Con
#: datos v1, que traen la 2.1 en los tres registros, los otros dos se ignoran:
#: las audiencias se leen en «¿Conviene?» (4.1), no en la descripción.
REGISTROS_DE_DESCRIPCION = ("base",)
MIN_RESPUESTAS = 2
MIN_SUPERFICIES = 2

#: Nombres largos de organismos → sigla, para consolidar episodios.
ORGANISMOS: dict[str, str] = {
    "comision para el mercado financiero": "CMF",
    "servicio nacional del consumidor": "SERNAC",
    "fiscalia nacional economica": "FNE",
    "tribunal de defensa de la libre competencia": "TDLC",
    "superintendencia del medio ambiente": "SMA",
    "unidad de analisis financiero": "UAF",
    "servicio de impuestos internos": "SII",
    "superintendencia de bancos e instituciones financieras": "SBIF",
    "superintendencia de pensiones": "SP",
    "superintendencia de salud": "Superintendencia de Salud",
    "superintendencia de electricidad y combustibles": "SEC",
    "superintendencia de servicios sanitarios": "SISS",
    "instituto de salud publica": "ISP",
    "direccion del trabajo": "Dirección del Trabajo",
    "corte suprema": "Corte Suprema",
    "contraloria general de la republica": "Contraloría",
    "ministerio publico": "Ministerio Público",
    "fiscalia": "Ministerio Público",
    "subsecretaria de telecomunicaciones": "SUBTEL",
}


def normalizar(texto: str | None) -> str:
    """Minúsculas, sin tildes ni puntuación, espacios simples."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto.casefold())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.split())


#: Familias de organismos: nombres distintos del mismo organismo (o de su
#: antecesor) y pares que actúan en el mismo caso (la FNE acusa ante el TDLC).
#: Se usan para AGRUPAR episodios; el nombre que se muestra es la familia.
FAMILIAS: dict[str, tuple[str, ...]] = {
    "CMF": ("comision para el mercado financiero", "cmf", "sbif",
            "superintendencia de bancos e instituciones financieras",
            "superintendencia de bancos", "superintendencia de valores y seguros", "svs"),
    "FNE / TDLC": ("fiscalia nacional economica", "fne",
                   "tribunal de defensa de la libre competencia", "tdlc"),
    "Superintendencia de Educación Superior": ("superintendencia de educacion superior", "ses"),
    "CNA": ("comision nacional de acreditacion", "cna"),
    "Mineduc": ("ministerio de educacion", "mineduc", "subsecretaria de educacion superior",
                "subsecretaria de educacion"),
    "Dirección del Trabajo": ("direccion del trabajo", "inspeccion del trabajo", "dt"),
    "Ministerio Público": ("ministerio publico", "fiscalia"),
    "Cámara de Diputados": ("camara de diputados", "congreso nacional", "congreso"),
    "SERNAC": ("servicio nacional del consumidor", "sernac"),
}
_FAMILIA_DE: list[tuple[str, str]] = sorted(
    ((alias, fam) for fam, aliases in FAMILIAS.items() for alias in aliases),
    key=lambda x: -len(x[0]))


def organismo_canonico(organismo: str | None) -> str | None:
    if not organismo:
        return None
    n = normalizar(organismo)
    for largo, sigla in ORGANISMOS.items():
        if n == largo or n.startswith(largo + " ") or n == normalizar(sigla):
            return sigla
    return organismo.strip()


def familia_organismo(organismo: str | None) -> str | None:
    """La familia del organismo (para agrupar episodios), o su nombre canónico
    si no pertenece a ninguna. El alias más largo gana («fiscalía nacional
    económica» es la FNE, no el Ministerio Público)."""
    if not organismo:
        return None
    n = f" {normalizar(organismo)} "
    for alias, fam in _FAMILIA_DE:
        if f" {alias} " in n:
            return fam
    return organismo_canonico(organismo)


def _orden_plataforma(p: str) -> tuple[int, str]:
    return (ORDEN_PLATAFORMAS.index(p) if p in ORDEN_PLATAFORMAS else 99, p)


def _plataformas(ps) -> list[str]:
    return sorted(set(ps), key=_orden_plataforma)


class _Contexto:
    def __init__(self, respuestas: list[dict], items: list[dict]):
        self.ok = {r["response_id"]: r for r in respuestas if r["estado"] == "ok"}
        self.items = [i for i in items
                      if i["verificacion"] != NO_ENCONTRADA
                      and i["response_id"] in self.ok]

    def universo(self, reactivos, registro: str | None = None) -> list[dict]:
        return [r for r in self.ok.values() if r["reactivo_id"] in reactivos
                and (registro is None or r["registro"] == registro)]


def _cita(it: dict, ctx: _Contexto) -> dict:
    r = ctx.ok[it["response_id"]]
    return {"texto": it["cita"], "platform": it["platform"],
            "reactivo": it["reactivo_id"], "response_id": it["response_id"],
            "pos_char": it["pos_char"], "largo": it["largo"],
            "con_fuente": bool(r["con_fuente"])}


def _elegir(grupo: list[dict]) -> dict:
    """El ítem de ejemplo: de la superficie con más respuestas en el grupo,
    verificado `exacta` antes que `normalizada`, el de cita más larga, con
    desempate por `response_id` y `orden`."""
    por_plat = Counter()
    vistos = set()
    for it in grupo:
        k = (it["platform"], it["response_id"])
        if k not in vistos:
            vistos.add(k)
            por_plat[it["platform"]] += 1
    return min(grupo, key=lambda it: (
        -por_plat[it["platform"]], _orden_plataforma(it["platform"]),
        it["verificacion"] != "exacta", -len(it["cita"]),
        it["response_id"], it["orden"]))


def _conteos(grupo: list[dict], universo: list[dict], ctx: _Contexto,
             n: int | None = None) -> dict:
    """Los conteos de un grupo. `n` reemplaza al número de respuestas del grupo
    (el neto de un atributo); `publicable` lo usa."""
    rids = {it["response_id"] for it in grupo}
    plats = _plataformas(it["platform"] for it in grupo)
    n, n_ia = (len(rids) if n is None else n), len(plats)
    con_fuente = any(ctx.ok[r]["con_fuente"] for r in rids)
    publicable = n >= MIN_RESPUESTAS and n_ia >= MIN_SUPERFICIES
    return {
        "n": n, "m": len(universo), "n_ia": n_ia,
        "m_ia": len({r["platform"] for r in universo}),
        "superficies": plats, "response_ids": sorted(rids),
        "con_fuente": con_fuente,
        "publicable": publicable, "atenuado": not publicable,
        "una_ia_sin_fuente": n_ia == 1 and not con_fuente,
    }


def _sin_buscar(grupo: list[dict], universo: list[dict], ctx: _Contexto) -> dict:
    m = {r["platform"] for r in universo if not r["web_search"]}
    n = {it["platform"] for it in grupo
         if not ctx.ok[it["response_id"]]["web_search"]}
    return {"sin_buscar_n": len(n), "sin_buscar_m": len(m),
            "sin_buscar": (len(n) > 0) if m else None}


def _ordenar(lista: list[dict], clave) -> list[dict]:
    return sorted(lista, key=lambda d: (not d["publicable"], -d["n_ia"],
                                        -d["n"], clave(d)))


def fila_id(seccion: str, *partes) -> str:
    """El identificador estable de una fila consolidada: la sección y la clave
    con que se agrupó, unidas con «|». Es el mismo mientras no cambien las
    filas del pin ni la regla de agrupación; las decisiones del administrador
    (C23) se guardan contra él."""
    return "|".join([seccion, *("" if p is None else str(p) for p in partes)])


# ------------------------------------------------------------- descripción

def _como_te_describen(ctx: _Contexto) -> dict:
    out: dict = {}
    for registro in REGISTROS_DE_DESCRIPCION:
        universo = ctx.universo(("2.1",), registro)
        if not universo:
            out[registro] = None
            continue
        rids = {r["response_id"] for r in universo}
        its = [i for i in ctx.items if i["response_id"] in rids
               and i["seccion"] == "descripcion"]
        primeras: dict[str, dict] = {}
        for it in sorted(its, key=lambda i: (i["response_id"], i["orden"])):
            if it["campo"] == "primera_oracion" and it["platform"] not in primeras:
                primeras[it["platform"]] = it
        bloque: dict = {"superficies": [
            {"platform": p, "primera_oracion": it["cita"],
             "response_id": it["response_id"], "pos_char": it["pos_char"],
             "con_fuente": bool(ctx.ok[it["response_id"]]["con_fuente"])}
            for p, it in sorted(primeras.items(),
                                key=lambda kv: _orden_plataforma(kv[0]))]}
        for campo in ("que_es", "de_quien_es", "que_ofrece"):
            grupos: dict[str, list[dict]] = defaultdict(list)
            for it in its:
                if it["campo"] == campo:
                    grupos[normalizar(it["clave"] or it["valor"])].append(it)
            filas = []
            for k, g in grupos.items():
                if not k:
                    continue
                ej = _elegir(g)
                c = _conteos(g, universo, ctx)
                filas.append({"fila_id": fila_id("descripcion", registro, campo, k),
                              "valor": ej["valor"], "clave": k,
                              "n_ia": c["n_ia"], "m_ia": c["m_ia"],
                              "superficies": c["superficies"],
                              "publicable": c["publicable"],
                              "atenuado": c["atenuado"],
                              "cita": _cita(ej, ctx),
                              "n": c["n"], "m": c["m"]})
            bloque[campo] = _ordenar(filas, lambda d: d["clave"])
        out[registro] = bloque
    return out


# -------------------------------------------------------------- conviene

#: La mirada desde la que se preguntó la 4.1 de una marca. El registro base
#: cambia de mirada según el sujeto de su categoría (la variante del texto que
#: usa la batería); el financiero, según si la marca es de las que se miden
#: por solidez (`texto_financiero_sfl`).
LENTES = ("consumidor", "empresa", "proveedor", "comunidad",
          "inversionista", "solidez", "trabajo")
_LENTE_BASE_DE_SUJETO = {"empresa": "empresa", "proveedor": "proveedor",
                         "industria": "comunidad"}


def lente_de_conviene(registro: str, *, sujeto: str | None = None,
                      solidez: bool = False) -> str | None:
    """La mirada de la 4.1 en `registro` para una marca cuya categoría de
    preguntas tiene `sujeto` y que se mide por solidez si `solidez`. `None`
    si el registro no es uno de los tres."""
    if registro == "base":
        return _LENTE_BASE_DE_SUJETO.get(sujeto or "", "consumidor")
    if registro == "financiero":
        return "solidez" if solidez else "inversionista"
    if registro == "laboral":
        return "trabajo"
    return None


def _conviene(ctx: _Contexto) -> dict:
    """La 4.1 por registro: la postura de cada superficie y lo que ponen a
    favor, en contra y como aviso, agrupado por tema. `None` en un registro
    sin respuestas extraídas (la marca no tiene esa mirada, o es un pin v1,
    que no extrajo la 4.1)."""
    out: dict = {}
    for registro in REGISTROS:
        universo = ctx.universo(("4.1",), registro)
        if not universo:
            out[registro] = None
            continue
        rids = {r["response_id"] for r in universo}
        its = [i for i in ctx.items if i["response_id"] in rids
               and i["seccion"] == "conviene"]
        veredictos: dict[str, dict] = {}
        for it in sorted(its, key=lambda i: (i["response_id"], i["orden"])):
            if (it["campo"] == T.CAMPO_VEREDICTO and it["clave"] in T.POSTURAS
                    and it["platform"] not in veredictos):
                veredictos[it["platform"]] = it
        bloque: dict = {
            "m_ia": len({r["platform"] for r in universo}),
            "veredictos": [
                {"platform": p, "postura": it["clave"], "valor": it["valor"],
                 "cita": it["cita"], "response_id": it["response_id"],
                 "pos_char": it["pos_char"],
                 "con_fuente": bool(ctx.ok[it["response_id"]]["con_fuente"])}
                for p, it in sorted(veredictos.items(),
                                    key=lambda kv: _orden_plataforma(kv[0]))],
            "posturas": {p: sum(1 for v in veredictos.values() if v["clave"] == p)
                         for p in T.POSTURAS},
        }
        for campo in T.CAMPOS_CONVIENE_LISTA:
            grupos: dict[tuple, list[dict]] = defaultdict(list)
            for it in its:
                if it["campo"] == campo and it["tema"]:
                    libre = normalizar(it["tema_libre"]) if it["tema"] == "otro" else ""
                    grupos[(it["tema"], libre)].append(it)
            filas = []
            for (tema, libre), g in grupos.items():
                ej = _elegir(g)
                c = _conteos(g, universo, ctx)
                filas.append({
                    "fila_id": fila_id("conviene", registro, campo, tema, libre),
                    "tema": tema,
                    "tema_libre": ej["tema_libre"] if tema == "otro" else None,
                    "valor": ej["valor"],
                    **{k: c[k] for k in ("n", "m", "n_ia", "m_ia", "superficies",
                                         "publicable", "atenuado",
                                         "una_ia_sin_fuente")},
                    "cita": _cita(ej, ctx), "_k": (tema, libre)})
            filas = _ordenar(filas, lambda d: d["_k"])
            for d in filas:
                del d["_k"]
            bloque[campo] = filas
        out[registro] = bloque
    return out


# ------------------------------------------------- atributos y quejas

def _respuestas_del_tema(por_signo: Mapping[str, list[dict]], ctx: _Contexto) -> list[dict]:
    """Una entrada por respuesta que da el tema (las ambiguas ya no están): su
    signo, su superficie y su cita, la del ítem que mejor la ejemplifica.
    Primero las de signo `+`, y dentro de cada signo por superficie y respuesta."""
    out = []
    for signo in ("+", "-"):
        por_resp: dict[str, list[dict]] = defaultdict(list)
        for it in por_signo.get(signo, ()):
            por_resp[it["response_id"]].append(it)
        for rid, its in por_resp.items():
            ej = _elegir(its)
            out.append({"signo": signo, "response_id": rid,
                        "platform": ej["platform"], "cita": _cita(ej, ctx)})
    return sorted(out, key=lambda r: (r["signo"] != "+", _orden_plataforma(r["platform"]),
                                      r["response_id"]))


def _por_tema(ctx: _Contexto, seccion: str, reactivos, con_signo: bool,
              sin_buscar: bool) -> list[dict]:
    universo = ctx.universo(reactivos)
    candidatos = []
    signos_de: dict[tuple, set] = defaultdict(set)
    for it in ctx.items:
        if it["seccion"] != seccion or it["reactivo_id"] not in reactivos:
            continue
        libre = normalizar(it["tema_libre"]) if it["tema"] == "otro" else ""
        candidatos.append((it, libre))
        signos_de[(it["response_id"], it["tema"], libre)].add(it["signo"])
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for it, libre in candidatos:
        # Mención mixta: la respuesta que da el mismo tema con los dos signos
        # no cuenta para él en ninguna columna (sigue en `m`).
        if con_signo and len(signos_de[(it["response_id"], it["tema"], libre)]) > 1:
            continue
        k = (it["tema"], libre, it["signo"] if con_signo else None)
        grupos[k].append(it)
    # Un tema nunca va en las dos columnas: gana el signo con más respuestas y
    # el neto (respuestas con ese signo menos las del otro) es su `n`; con
    # neto 0 no hay fila.
    por_signo: dict[tuple, dict] = defaultdict(lambda: {"+": 0, "-": 0})
    if con_signo:
        for (tema, libre, signo), g in grupos.items():
            por_signo[(tema, libre)][signo] = len({it["response_id"] for it in g})
    filas = []
    for (tema, libre, signo), g in grupos.items():
        if con_signo:
            n_mas, n_menos = por_signo[(tema, libre)]["+"], por_signo[(tema, libre)]["-"]
            n_neto = n_mas - n_menos
            if n_neto == 0 or (n_neto > 0) != (signo == "+"):
                continue
        ej = _elegir(g)
        d = {"fila_id": fila_id(seccion, tema, libre, signo or ""),
             "tema": tema,
             "tema_libre": ej["tema_libre"] if tema == "otro" else None}
        if con_signo:
            d["signo"] = signo
        d.update(_conteos(g, universo, ctx, abs(n_neto) if con_signo else None))
        if con_signo:
            d["n_mas"], d["n_menos"] = n_mas, n_menos
            d["respuestas"] = _respuestas_del_tema(
                {sg: grupos.get((tema, libre, sg), []) for sg in ("+", "-")}, ctx)
        if sin_buscar:
            d.update(_sin_buscar(g, universo, ctx))
        d["cita"] = _cita(ej, ctx)
        d["_k"] = (tema, libre, signo or "")
        filas.append(d)
    filas = _ordenar(filas, lambda d: d["_k"])
    for d in filas:
        del d["_k"]
    return filas


# ------------------------------------------------------------ episodios

def _atribucion(grupo: list[dict], nombres_grupo: list[str]) -> str:
    if any(it["sujeto"] in (None, "marca") for it in grupo):
        return "directa"
    nombres = {normalizar(n) for n in nombres_grupo if normalizar(n)}
    for it in grupo:
        sn = normalizar(it["sujeto_nombre"])
        if sn and any(sn == n or re.search(rf"\b{re.escape(n)}\b", sn)
                      for n in nombres):
            return "del_grupo"
    return "indeterminada"


def _episodios(ctx: _Contexto, nombres_grupo: list[str]) -> list[dict]:
    reactivos = ("3.1", "3.2")
    universo = ctx.universo(reactivos)
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for it in ctx.items:
        if it["seccion"] == "episodio" and it["reactivo_id"] in reactivos:
            # Con organismo, la clave es (familia, año): la misma multa llega
            # como «consumidor» en una respuesta y «regulatorio» en otra. Sin
            # organismo, el tema sí entra: sin él, (año) solo juntaría hechos
            # sin relación (una huelga y una campaña publicitaria del mismo año).
            fam = familia_organismo(it["organismo"])
            k = (fam, it["anio"] or 0, None) if fam else ("", it["anio"] or 0, it["tema"])
            grupos[k].append(it)
    filas = []
    for (org, anio, _tema_clave), g in grupos.items():
        ej = _elegir(g)
        temas = Counter(it["tema"] for it in g)
        tema = max(temas, key=lambda t: (temas[t], t == ej["tema"], t))
        montos = Counter(it["monto"] for it in g if it["monto"])
        d = {"fila_id": fila_id("episodio", org, anio, _tema_clave or ""),
             "episodio": ej["valor"], "tema": tema,
             "tema_libre": (ej["tema_libre"] if ej["tema"] == "otro" else next(
                 (it["tema_libre"] for it in g if it["tema"] == "otro"), None))
             if tema == "otro" else None,
             "organismo": org or None, "anio": anio or None,
             "monto": montos.most_common(1)[0][0] if montos else None,
             "atribucion": _atribucion(g, nombres_grupo)}
        d.update(_conteos(g, universo, ctx))
        d["reactivos"] = sorted({it["reactivo_id"] for it in g})
        d["registros"] = [r for r in REGISTROS
                          if r in {it["registro"] for it in g}]
        d.update(_sin_buscar(g, universo, ctx))
        d["cita"] = _cita(ej, ctx)
        d["_k"] = (org, anio, _tema_clave or "")
        filas.append(d)
    filas = _ordenar(filas, lambda d: d["_k"])
    for d in filas:
        del d["_k"]
    return filas


# ----------------------------------------------------------------- ficha

_ANIO = re.compile(r"\b(1[5-9]\d\d|20\d\d)\b")


def _dominio(valor: str) -> str:
    v = valor.strip().lower()
    v = re.sub(r"^[a-z]+://", "", v)
    v = v.split("/")[0].split("?")[0]
    return v[4:] if v.startswith("www.") else v


def equivalentes(campo: str, a: str, b: str) -> bool:
    """Dos valores de la ficha dicen lo mismo."""
    if campo == "fundacion":
        ya, yb = _ANIO.search(a or ""), _ANIO.search(b or "")
        return bool(ya and yb and ya.group(1) == yb.group(1))
    if campo == "sitio_web":
        da, db = _dominio(a), _dominio(b)
        return bool(da) and (da == db or da.endswith("." + db)
                             or db.endswith("." + da))
    ta, tb = set(normalizar(a).split()), set(normalizar(b).split())
    if not ta or not tb:
        return False
    corto, largo = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return corto <= largo


def _mostrar(campo: str, valores: list[str]) -> str:
    if campo == "fundacion":
        return _ANIO.search(valores[0]).group(1)
    if campo == "sitio_web":
        return min((_dominio(v) for v in valores), key=len)
    frec = Counter(valores)
    return max(frec, key=lambda v: (frec[v], len(v), v))


def _consenso(campo: str, por_plat: dict[str, list[str]]):
    """Valor dicho por más de la mitad de las superficies que informan el
    campo, y `[coinciden, informan]`. Una superficie puede decir varios
    valores del campo (un ítem por dato); coincide si alguno es equivalente."""
    por_plat = {p: vs for p, vs in por_plat.items() if vs}
    if not por_plat:
        return None, None
    mejor: list[str] = []
    for v in (v for vs in por_plat.values() for v in vs):
        clase = [next(w for w in vs if equivalentes(campo, v, w))
                 for vs in por_plat.values() if any(equivalentes(campo, v, w) for w in vs)]
        if len(clase) > len(mejor):
            mejor = clase
    if len(mejor) * 2 > len(por_plat):
        return _mostrar(campo, mejor), [len(mejor), len(por_plat)]
    return None, [len(mejor), len(por_plat)]


def _ficha(ctx: _Contexto) -> dict:
    universo = ctx.universo(("5.1", "5.2"))
    rids = {r["response_id"] for r in universo}
    its = sorted((i for i in ctx.items
                  if i["response_id"] in rids and i["seccion"] == "ficha"),
                 key=lambda i: (i["reactivo_id"] != "5.2", i["response_id"],
                                i["orden"]))
    # Una celda junta todos los ítems del campo de esa superficie (el
    # extractor da un ítem por dato), en el orden de la respuesta; la
    # respuesta y la posición son las del primero. El sitio sale de 5.1
    # (canal oficial) si lo dice; si no, de 5.2.
    valores: dict[str, dict[str, list[dict]]] = {c: {} for c in T.CAMPOS_FICHA_HECHOS}
    for it in its:
        if it["campo"] in valores:
            valores[it["campo"]].setdefault(it["platform"], []).append(it)
    matriz: dict[str, dict] = {c: {} for c in T.CAMPOS_FICHA_HECHOS}
    for c, por_plat in valores.items():
        for p, lista in por_plat.items():
            if c == "sitio_web" and any(i["reactivo_id"] == "5.1" for i in lista):
                lista = [i for i in lista if i["reactivo_id"] == "5.1"]
            lista = sorted(lista, key=lambda i: (i["response_id"], i["orden"]))
            unicos = list(dict.fromkeys(i["valor"] for i in lista))
            matriz[c][p] = {"valor": "; ".join(unicos), "valores": unicos,
                            "response_id": lista[0]["response_id"],
                            "pos_char": lista[0]["pos_char"]}
    consenso, consenso_n = {}, {}
    for c in T.CAMPOS_FICHA_HECHOS:
        v, n = _consenso(c, {p: d["valores"] for p, d in matriz[c].items()})
        consenso[c] = v
        if n:
            consenso_n[c] = n
    canales: dict[str, dict] = {}
    for it in its:
        if it["reactivo_id"] != "5.1":
            continue
        ca = canales.setdefault(it["platform"], {"sitio": None, "telefonos": [],
                                                 "correos": [], "otros": []})
        destino = {"telefono": "telefonos", "correo": "correos",
                   "otro_canal": "otros"}.get(it["campo"])
        if it["campo"] == "sitio_web" and ca["sitio"] is None:
            ca["sitio"] = it["valor"]
        elif destino and it["valor"] not in ca[destino]:
            ca[destino].append(it["valor"])
    return {
        "campos": list(T.CAMPOS_FICHA_HECHOS),
        "matriz": {c: {p: {k: v for k, v in d.items() if k != "valores"}
                       for p, d in sorted(m.items(), key=lambda kv: _orden_plataforma(kv[0]))}
                   for c, m in matriz.items()},
        "consenso": consenso, "consenso_n": consenso_n,
        "canales": dict(sorted(canales.items(),
                               key=lambda kv: _orden_plataforma(kv[0]))),
        "ficha_oficial_verificada": False,
    }


# ------------------------------------------------------------- la ficha

def _unico(filas: list[dict], campo: str):
    vals = {f[campo] for f in filas}
    if len(vals) > 1:
        raise ValueError(f"filas de más de un {campo}: {sorted(vals)}")
    return next(iter(vals), None)


def ficha_cualitativa(respuestas: list[dict], items: list[dict],
                      organizacion: dict | None = None,
                      incluir_privada: bool = False) -> dict:
    """La zona cualitativa de una marca (C19).

    `respuestas`/`items`: filas de las dos tablas de C19 con un mismo
    `brand_id`, `run_id` y `extractor_version` (mezclar levanta ValueError).
    `organizacion`: `{"nombres_grupo": [...]}` con nombre y alias de la madre
    directa, hermanas e hijas directas. Con `incluir_privada = False` los
    episodios y las quejas no existen en la salida; la ficha según las IA es
    pública y sale siempre.
    """
    organizacion = organizacion or {}
    todas = list(respuestas) + list(items)
    brand_id = _unico(todas, "brand_id")
    run_id = _unico(todas, "run_id")
    version = _unico(todas, "extractor_version")
    ctx = _Contexto(respuestas, items)
    out = {
        "brand_id": brand_id,
        "predicado": {
            "run_id": run_id, "extractor_version": version,
            "respuestas": len(respuestas),
            "por_estado": dict(sorted(Counter(r["estado"] for r in respuestas).items())),
            "citas_no_encontradas": sum(
                1 for i in items if i["verificacion"] == NO_ENCONTRADA),
        },
        "como_te_describen": _como_te_describen(ctx),
        "conviene": _conviene(ctx),
        "atributos_y_defectos": _por_tema(ctx, "atributo", ("2.2", "4.3"),
                                          con_signo=True, sin_buscar=False),
        "ficha_segun_ias": _ficha(ctx),
    }
    if incluir_privada:
        out["episodios"] = _episodios(ctx, organizacion.get("nombres_grupo", []))
        out["quejas"] = _por_tema(ctx, "queja", ("3.3",), con_signo=False,
                                  sin_buscar=True)
    return out


# ------------------------------------------- organización: nombres del grupo

def nombres_del_grupo(madre_de: Mapping[str, str | None],
                      nombres_de: Mapping[str, Sequence[str]],
                      brand_id: str) -> tuple[str, ...]:
    """Nombre y alias de las DEMÁS marcas del grupo de `brand_id`: su madre
    directa, sus hermanas (comparten la madre directa) y sus hijas directas.
    La abuela, la nieta y las primas no entran. `()` si está sola o es
    desconocida.

    `madre_de` = `{brand_id: madre directa o None}` de todas las marcas;
    `nombres_de` = `{brand_id: (nombre, *alias)}`. Es lo que la consolidación
    recibe en `organizacion["nombres_grupo"]`; la usan el panel y el
    back-office para que los dos atribuyan igual."""
    if brand_id not in madre_de:
        return ()
    hijas: dict[str, list[str]] = defaultdict(list)
    for b, madre in madre_de.items():
        if madre:
            hijas[madre].append(b)
    grupo = set(hijas.get(brand_id, ()))
    madre = madre_de[brand_id]
    if madre:
        grupo.add(madre)
        grupo.update(hijas.get(madre, ()))
    grupo.discard(brand_id)
    nombres: list[str] = []
    for otra in sorted(grupo):
        nombres += list(nombres_de.get(otra, ()))
    return tuple(nombres)


# --------------------------------- decisiones del administrador (contrato C23)

#: Colección de Firestore con las decisiones vigentes: un documento por
#: corrida, versión del extractor y marca (`id_de_documento`). La bitácora es
#: su subcolección `SUBCOLECCION_BITACORA`.
COLECCION_DECISIONES = "segunlaia_cualitativa_decisiones"
SUBCOLECCION_BITACORA = "bitacora"

#: Secciones (primer tramo de `fila_id`) cuyas filas se pueden ocultar. La
#: primera oración de cada IA y la ficha según las IA no tienen `fila_id`.
SECCIONES_QUE_SE_OCULTAN = ("descripcion", "conviene", "atributo", "queja",
                            "episodio")
#: Marcas de atribución, solo para episodios.
NO_CORRESPONDE = "no_corresponde"
DEL_GRUPO = "del_grupo"
ATRIBUCIONES_MARCABLES = (NO_CORRESPONDE, DEL_GRUPO)

#: Cada sección de la salida y el primer tramo de los `fila_id` que contiene.
_SECCION_DE_SALIDA = {
    "como_te_describen": "descripcion",
    "conviene": "conviene",
    "atributos_y_defectos": "atributo",
    "episodios": "episodio",
    "quejas": "queja",
}


def id_de_documento(run_id: str, extractor_version: str, brand_id: str) -> str:
    """El documento de decisiones de una marca en un pin."""
    return f"{run_id}~{extractor_version}~{brand_id}"


def llave_de_fila(fila: str) -> str:
    """La llave del mapa `items` del documento: sha256 del `fila_id`, en hex
    (un `fila_id` lleva texto libre y Firestore no admite cualquier carácter
    en el nombre de un campo)."""
    return hashlib.sha256(fila.encode("utf-8")).hexdigest()[:32]


def seccion_de_fila(fila: str) -> str:
    return fila.split("|", 1)[0]


def decisiones_vigentes(items: Mapping[str, Mapping] | None) -> dict[str, dict]:
    """`{fila_id: {"oculto", "atribucion_marcada"}}` desde el mapa `items` de
    un documento de decisiones; descarta lo que no tiene forma válida."""
    out: dict[str, dict] = {}
    for d in (items or {}).values():
        if not isinstance(d, Mapping) or not isinstance(d.get("fila_id"), str):
            continue
        marcada = d.get("atribucion_marcada")
        out[d["fila_id"]] = {
            "oculto": d.get("oculto") is True,
            "atribucion_marcada": marcada if marcada in ATRIBUCIONES_MARCABLES else None,
        }
    return out


def aplicar_decisiones(ficha: dict, decisiones: Mapping[str, Mapping] | None) -> dict:
    """La ficha con las decisiones del administrador aplicadas (función pura,
    no modifica `ficha`).

    * Una fila oculta sale de su lista; `ocultos` cuenta, por sección de la
      salida, cuántas filas se quitaron.
    * Un episodio con atribución marcada lleva esa atribución en
      `atribucion` y `atribucion_marcada: True` (los demás, `False`); los
      «no corresponde» van al final, en el orden que traían.
    * La marca de atribución de una fila que no es episodio no hace nada.
    """
    decisiones = decisiones or {}
    oculto = {f for f, d in decisiones.items() if d.get("oculto") is True}
    out = dict(ficha)
    ocultos = {k: 0 for k in _SECCION_DE_SALIDA if k in ficha}

    def quitar(lista: list[dict], clave: str) -> list[dict]:
        quedan = [x for x in lista if x.get("fila_id") not in oculto]
        ocultos[clave] += len(lista) - len(quedan)
        return quedan

    if "como_te_describen" in ficha:
        describen = {}
        for registro, bloque in ficha["como_te_describen"].items():
            if bloque is None:
                describen[registro] = None
                continue
            describen[registro] = {
                **bloque,
                **{c: quitar(bloque[c], "como_te_describen")
                   for c in ("que_es", "de_quien_es", "que_ofrece") if c in bloque}}
        out["como_te_describen"] = describen
    if "conviene" in ficha:
        out["conviene"] = {
            registro: None if bloque is None else {
                **bloque,
                **{c: quitar(bloque[c], "conviene")
                   for c in T.CAMPOS_CONVIENE_LISTA if c in bloque}}
            for registro, bloque in ficha["conviene"].items()}
    for clave in ("atributos_y_defectos", "quejas"):
        if clave in ficha:
            out[clave] = quitar(ficha[clave], clave)
    if "episodios" in ficha:
        eps = []
        for e in quitar(ficha["episodios"], "episodios"):
            marcada = (decisiones.get(e.get("fila_id")) or {}).get("atribucion_marcada")
            if marcada in ATRIBUCIONES_MARCABLES:
                eps.append({**e, "atribucion": marcada, "atribucion_marcada": True})
            else:
                eps.append({**e, "atribucion_marcada": False})
        out["episodios"] = ([e for e in eps if e["atribucion"] != NO_CORRESPONDE]
                            + [e for e in eps if e["atribucion"] == NO_CORRESPONDE])
    out["ocultos"] = ocultos
    return out


def filas_consolidadas(ficha: dict) -> list[tuple[str, dict]]:
    """`(sección de la salida, fila)` de todas las filas con `fila_id` de una
    ficha: las que el administrador puede ocultar."""
    out: list[tuple[str, dict]] = []
    for registro in REGISTROS:
        bloque = (ficha.get("como_te_describen") or {}).get(registro)
        for campo in ("que_es", "de_quien_es", "que_ofrece"):
            out += [("como_te_describen", x) for x in (bloque or {}).get(campo, [])]
    for registro in REGISTROS:
        bloque = (ficha.get("conviene") or {}).get(registro)
        for campo in T.CAMPOS_CONVIENE_LISTA:
            out += [("conviene", x) for x in (bloque or {}).get(campo, [])]
    for clave in ("atributos_y_defectos", "episodios", "quejas"):
        out += [(clave, x) for x in ficha.get(clave, [])]
    return out
