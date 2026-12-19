"""`MatcherAlias.menciones` comparte su recorrido con `apariciones`
(`_aciertos`): las filas que produce no pueden cambiar por eso.

La huella de abajo se calculó con `segunlaia/scoring/menciones.py` de
6cb2162 (antes de `apariciones`) sobre este universo y este corpus, que
pasan por R1 y R2, solapes (regla 8), dudas (regla 9), alias compartido por
categoría (regla 10) y parientes (`alias-v9`), con y sin categoría.
"""
from __future__ import annotations

import hashlib
import json

from segunlaia.config import Brand
from segunlaia.scoring import menciones as MEN


def marca(bid, nombre, alias=(), cat="c", madre=None):
    return Brand(brand_id=bid, name=nombre, aliases=list(alias),
                 category_id=cat, segmento="B2C", riesgo_matching="bajo",
                 marca_madre=madre)


UNIVERSO = [
    marca("bchile", "Banco de Chile", ["Banchile", "BCh"]),
    marca("uber", "Uber"), marca("uber-eats", "Uber Eats"),
    marca("bhp", "BHP"),
    marca("escondida", "Escondida", ["BHP Escondida"], madre="bhp"),
    marca("ripley", "Ripley", cat="retail"),
    marca("banco-ripley", "Banco Ripley", cat="banca"),
    marca("cruz-verde", "Cruz Verde", ["Cruz"], cat="farmacias"),
    marca("cruz-blanca", "Cruz Blanca", ["Cruz"], cat="isapres"),
    marca("tres-montes", "Tres Montes", ["3M"], cat="alimentos"),
    marca("lider", "Líder", ["lider"], cat="retail"),
]

CORPUS = [
    ("a", "Banco de Chile y Banchile; BCh también. Uber Eats o Uber.", "c"),
    ("b", "BHP Escondida y BHP. Escondida produce cobre.", "c"),
    ("c", "Banco Ripley cobra caro; Ripley vende ropa. Banco Ripley otra vez.",
     "banca"),
    ("d", "Banco Ripley cobra caro; Ripley vende ropa.", "retail"),
    ("e", "En Cruz compras remedios; Cruz Verde y Cruz Blanca existen.",
     "farmacias"),
    ("f", "Cruz atiende. Cruz otra vez.", None),
    ("g", "Tres Montes y 3M; el líder es Líder. lider en minúscula.",
     "alimentos"),
    ("h", "Nada que ver con marcas.", "c"),
    ("i", "**Uber** y Uber\\-Eats; Uber Eats.", "c"),
]

HUELLA_6CB2162 = "904f2a232069674d"


def filas(m):
    out = []
    for rid, texto, cat in CORPUS:
        for x in m.menciones(rid, "run", texto, plataforma="claude",
                             categoria_id=cat):
            out.append([rid, x.brand_id, x.mencion, x.pos_char, x.veces,
                        x.dudosa_por, x.dudosa_tipo, x.mencion_id])
        for x in m.menciones(rid, "run", texto, plataforma="claude"):
            out.append(["sin-cat", rid, x.brand_id, x.pos_char, x.veces,
                        x.dudosa_por])
    return out


def huella(m) -> str:
    return hashlib.sha256(json.dumps(filas(m), ensure_ascii=False)
                          .encode()).hexdigest()[:16]


def test_las_filas_del_matcher_son_las_de_antes_de_apariciones():
    m = MEN.MatcherAlias(UNIVERSO, "alias-v9")
    assert m.config == MEN.CONFIGS["alias-v9"]
    assert huella(m) == HUELLA_6CB2162, (
        "MatcherAlias.menciones produce otras filas que el de 6cb2162 "
        "sobre el mismo corpus: cambió lo que se escribe en menciones")


def test_apariciones_cuadran_con_las_filas_en_todo_el_corpus():
    m = MEN.MatcherAlias(UNIVERSO)
    for rid, texto, cat in CORPUS:
        for kw in ({"categoria_id": cat}, {}):
            ap = m.apariciones(texto, plataforma="claude", **kw)
            ms = m.menciones(rid, "run", texto, plataforma="claude", **kw)
            assert {x.brand_id for x in ms} == set(ap), rid
            for x in ms:
                a = ap[x.brand_id]
                assert (a[0][0] + 1, texto[a[0][0]:a[0][1]], len(a)) == \
                    (x.pos_char, x.mencion, x.veces), (rid, x.brand_id)
