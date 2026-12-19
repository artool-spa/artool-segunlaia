#!/usr/bin/env python
"""Qué marcas mencionó la 1.1 (Visibilidad) del paso A, por rubro — y la
lista de brand_id para el paso B (`MARCAS_INCLUIDAS` de `alpha_job`).

Regla: el paso B (preguntas de marca) corre SOLO para las
marcas con al menos una mención en la 1.1 de su rubro.

Solo lectura y gasto cero: un SELECT a `raw_responses` y, con
`--descubrimiento-version`, otro a `menciones`. Las menciones del universo
se calculan EN MEMORIA con el matcher vigente (`MatcherAlias`, la misma
config y el mismo universo con que `poblar_menciones` escribe la tabla que
lee el índice), así el paso B no espera a que se pueble `menciones`.

Por rubro entrega:
  (a) marcas del universo del rubro con ≥1 mención en su 1.1: respuestas,
      respuestas «firmes» (sin `dudosa_por`) y plataformas;
  (b) marcas del universo del rubro con 0 menciones (quedan fuera del paso
      B), con cuántas respuestas de OTROS rubros las nombran;
  (c) candidatos fuera del universo, si el run tiene descubrimiento
      (`metodo='descubrimiento'`, extractor pagado aparte:
      `scripts/descubrimiento_batch.py`). Sin él, la sección dice que no hay.

Rubros: `lanzamiento` = los 10 de la v2, donde Alimentos se pregunta SOLO
con la categoría `alimentos` y su universo son las marcas de alimentos,
carnes-avicola y lacteos (`Corrida.puntuadas_en` de la
beta). Cualquier otro id lee sus respuestas y evalúa sus marcas.

Una marca entra a la lista si tiene ≥1 mención en CUALQUIERA de sus rubros
pedidos (la pregunta de marca es por marca, no por rubro). Las menciones
dudosas cuentan: excluir es irreversible para el paso B, incluir de más
cuesta unas preguntas.

    python -m scripts.marcas_mencionadas_en_rubro \\
        --project mi-proyecto --dataset segunlaia --run-id <run> \\
        --salida /ruta/dir [--categorias lanzamiento] \\
        [--descubrimiento-version desc-gpt-6-luna-v1]

Escribe en `--salida`: `menciones_por_rubro.csv`, `resumen.txt` y
`marcas_incluidas.txt` (uno por línea, '#' comenta; sirve tal cual como
archivo de MARCAS_INCLUIDAS o con `paste -sd, -` como lista literal).
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path

from segunlaia.config import DATA_DIR
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring import corridas as CORR
from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring.formula import VIGENTE as FORMULA_VIGENTE
from segunlaia.scoring.menciones import (
    MATCHER_VERSION, MatcherAlias, config_de_version, plegar_acentos,
)
from segunlaia.universo_version import describir_universo

#: Reactivos de Visibilidad: los de la fórmula vigente (hoy ('1.1',)).
REACTIVOS = tuple(FORMULA_VIGENTE.reactivos)

#: Los 10 rubros de la v2: rubro -> (categorías cuyas respuestas se leen,
#: categorías cuyo universo de marcas se evalúa). Alimentos evalúa además
#: las categorías que la beta no pregunta y puntúa en él.
_BETA = "beta-v1-20261119"
_SIMPLES = ("afp", "banca", "clinicas", "farmacias", "mineria", "seguros",
            "supermercados", "telecomunicaciones", "tiendas-departamento")
LANZAMIENTO_V2: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    **{c: ((c,), (c,)) for c in _SIMPLES},
    "alimentos": (("alimentos",), ("alimentos", *(
        c for c, r in CORR.puntuadas_en(_BETA).items() if r == "alimentos"))),
}


def rubros_de(valor: str) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    if valor.strip().lower() == "lanzamiento":
        return dict(LANZAMIENTO_V2)
    out = {}
    for cid in (c.strip() for c in valor.split(",") if c.strip()):
        out[cid] = ((cid,), (cid,))
    if not out:
        raise SystemExit("--categorias vacío")
    return out


@dataclass
class Conteo:
    respuestas: set = field(default_factory=set)
    firmes: set = field(default_factory=set)
    plataformas: set = field(default_factory=set)


def agregar(respuestas: list[dict], rubros: dict, universo: dict[str, list[str]],
            ) -> dict:
    """Pura. `respuestas`: dicts con response_id, platform, category_id y
    `menciones` (lista de `Mencion`). `universo`: {category_id: [brand_id]}.

    Devuelve {rubro: {"universo": set, "respuestas": n, "menciona": {brand:
    Conteo}}} y, aparte, `otros[brand]` = respuestas de rubros pedidos cuyo
    universo no la incluye y que igual la nombran.
    """
    por_rubro = {}
    otros: dict[str, set] = collections.defaultdict(set)
    for rubro, (cats_resp, cats_univ) in rubros.items():
        faltan = [c for c in (*cats_resp, *cats_univ) if c not in universo]
        if faltan:
            raise SystemExit(f"rubro {rubro!r}: categorías sin marcas en el "
                             f"universo: {faltan}")
        univ = {b for c in cats_univ for b in universo[c]}
        menciona: dict[str, Conteo] = {}
        n = 0
        for r in respuestas:
            if r["category_id"] not in cats_resp:
                continue
            n += 1
            for m in r["menciones"]:
                if m.brand_id not in univ:
                    if m.brand_id:
                        otros[m.brand_id].add(r["response_id"])
                    continue
                c = menciona.setdefault(m.brand_id, Conteo())
                c.respuestas.add(r["response_id"])
                c.plataformas.add(r["platform"])
                if m.dudosa_por is None:
                    c.firmes.add(r["response_id"])
        por_rubro[rubro] = {"universo": univ, "respuestas": n,
                            "menciona": menciona}
    return {"rubros": por_rubro, "otros": {b: len(v) for b, v in otros.items()}}


def incluidas(agregado: dict) -> list[str]:
    return sorted({b for d in agregado["rubros"].values() for b in d["menciona"]})


def candidatos(filas_desc: list[dict], conocidas: set[str],
               matcheadas: dict[str, set[str]], rubro_de_resp: dict[str, str],
               plataforma_de: dict[str, str], contiene=None) -> dict:
    """Pura. Entidades del descubrimiento que NO son del universo actual.

    `filas_desc`: filas de `menciones` con response_id, mencion (brand_id
    NULL). Se descarta un nombre si su forma plegada es un nombre/alias del
    universo ACTUAL (el descubrimiento pudo correr con un universo más chico)
    o si el matcher de hoy encontró esa misma forma en esa respuesta.
    `contiene(nombre)` (opcional) da el brand_id del universo que el nombre
    contiene («Banco de Crédito e Inversiones (BCI)» → bci): no se descarta,
    se anota en `contiene` para que la revisión humana lo vea.
    Devuelve {rubro: {clave: {"nombre", "respuestas": set, "plataformas",
    "contiene"}}}.
    """
    out: dict[str, dict] = collections.defaultdict(dict)
    for f in filas_desc:
        rid = f["response_id"]
        rubro = rubro_de_resp.get(rid)
        if rubro is None:
            continue
        clave = plegar_acentos(f["mencion"]).lower().strip()
        if clave in conocidas or clave in matcheadas.get(rid, set()):
            continue
        d = out[rubro].setdefault(clave, {"nombre": f["mencion"],
                                          "respuestas": set(),
                                          "plataformas": set(),
                                          "contiene": (contiene(f["mencion"])
                                                       if contiene else None)})
        d["respuestas"].add(rid)
        d["plataformas"].add(plataforma_de[rid])
    return out


# --- BigQuery (solo lectura) -------------------------------------------------

def consulta_respuestas(project: str, dataset: str, con_crudo: bool) -> str:
    crudo = (", IF(platform = 'google_ai_mode', raw_item, NULL) AS raw_item"
             if con_crudo else "")
    return f"""
SELECT response_id, run_id, platform, sources, level, category_id, brand_id,
       answer_text{crudo}
FROM `{project}.{dataset}.raw_responses`
WHERE run_id = @run_id
  AND level = 'category'
  AND status = 'ok'
  AND reactivo_id IN UNNEST(@reactivos)
  AND category_id IN UNNEST(@categorias)
"""


def consulta_descubrimiento(project: str, dataset: str) -> str:
    return f"""
SELECT response_id, mencion
FROM `{project}.{dataset}.menciones`
WHERE run_id = @run_id
  AND matcher_version = @version
  AND metodo = 'descubrimiento'
  AND brand_id IS NULL
  AND response_id IN UNNEST(@ids)
"""


def _nombres_conocidos(brands) -> set[str]:
    out = set()
    for b in brands:
        for n in (b.name, *(b.aliases or ())):
            if n:
                out.add(plegar_acentos(n).lower().strip())
    return out


def escribir_salida(dirsalida: Path, agregado: dict, cands: dict | None,
                    nombres: dict[str, str], cabecera: list[str]) -> str:
    dirsalida.mkdir(parents=True, exist_ok=True)
    lineas = list(cabecera)
    with open(dirsalida / "menciones_por_rubro.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rubro", "estado", "brand_id", "nombre", "n_respuestas",
                    "n_respuestas_firmes", "plataformas",
                    "n_respuestas_otros_rubros"])
        for rubro, d in sorted(agregado["rubros"].items()):
            men = d["menciona"]
            fuera = sorted(d["universo"] - set(men))
            lineas.append(
                f"\n{rubro}: {d['respuestas']} respuestas · universo "
                f"{len(d['universo'])} · mencionadas {len(men)} · fuera "
                f"{len(fuera)}")
            for b, c in sorted(men.items(), key=lambda kv: -len(kv[1].respuestas)):
                w.writerow([rubro, "incluida", b, nombres.get(b, ""),
                            len(c.respuestas), len(c.firmes),
                            ";".join(sorted(c.plataformas)),
                            agregado["otros"].get(b, 0)])
            solo_dudosas = sorted(b for b, c in men.items() if not c.firmes)
            if solo_dudosas:
                lineas.append(f"  incluidas solo por menciones dudosas: "
                              f"{solo_dudosas}")
            for b in fuera:
                w.writerow([rubro, "fuera", b, nombres.get(b, ""), 0, 0, "",
                            agregado["otros"].get(b, 0)])
            if fuera:
                lineas.append("  fuera: " + ", ".join(
                    f"{b} ({agregado['otros'].get(b, 0)} en otros rubros)"
                    if agregado["otros"].get(b) else b for b in fuera))
            if cands is None:
                continue
            top = sorted(cands.get(rubro, {}).values(),
                         key=lambda x: (-len(x["respuestas"]), x["nombre"]))
            for x in top:
                w.writerow([rubro, "candidato_externo", x["contiene"] or "",
                            x["nombre"], len(x["respuestas"]), "",
                            ";".join(sorted(x["plataformas"])), ""])
            limpios = [x for x in top if not x["contiene"]]
            if top:
                lineas.append(
                    f"  candidatos: {len(top)} nombres ({len(top) - len(limpios)} "
                    f"contienen una marca del universo; ver CSV, columna "
                    f"brand_id)")
            if limpios:
                lineas.append("  candidatos fuera del universo (top 10): " +
                              ", ".join(f"{x['nombre']} ({len(x['respuestas'])})"
                                        for x in limpios[:10]))
    if cands is None:
        lineas.append("\n(c) candidatos fuera del universo: este run no tiene "
                      "descubrimiento (--descubrimiento-version); ver "
                      "scripts/descubrimiento_batch.py, que es pagado.")
    lista = incluidas(agregado)
    total_univ = set().union(*(d["universo"] for d in agregado["rubros"].values()))
    lineas.append(f"\nMARCAS_INCLUIDAS: {len(lista)} de {len(total_univ)} "
                  f"marcas del universo de estos rubros.")
    (dirsalida / "marcas_incluidas.txt").write_text(
        "".join(f"# {x}\n" for x in cabecera) + "".join(f"{b}\n" for b in lista))
    texto = "\n".join(lineas) + "\n"
    (dirsalida / "resumen.txt").write_text(texto)
    return texto


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--salida", required=True, type=Path)
    ap.add_argument("--categorias", default="lanzamiento")
    ap.add_argument("--descubrimiento-version", default=None,
                    help="p. ej. desc-gpt-6-luna-v1; sin ella no hay (c)")
    args = ap.parse_args(argv)

    from google.cloud import bigquery

    brands, categorias = CAT.cargar_universo(DATA_DIR)
    universo = CAT.marcas_por_categoria(brands, categorias)
    rubros = rubros_de(args.categorias)
    config = config_de_version(MATCHER_VERSION)
    matcher = MatcherAlias(brands, config=config)
    u = describir_universo(brands)
    cabecera = [f"run_id={args.run_id} · {args.project}.{args.dataset}",
                f"matcher {matcher.matcher_version} · universo {u['marcas']} "
                f"marcas · reactivos {','.join(REACTIVOS)}",
                "rubros: " + "; ".join(
                    f"{r}=resp[{','.join(a)}] univ[{','.join(b)}]"
                    for r, (a, b) in sorted(rubros.items()))]

    client = bigquery.Client(project=args.project)
    cats_resp = sorted({c for a, _ in rubros.values() for c in a})
    filas = client.query(
        consulta_respuestas(args.project, args.dataset, config.ai_mode_fuentes),
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run_id", "STRING", args.run_id),
            bigquery.ArrayQueryParameter("reactivos", "STRING", list(REACTIVOS)),
            bigquery.ArrayQueryParameter("categorias", "STRING", cats_resp),
        ])).result()
    respuestas = []
    for r in filas:
        respuestas.append({
            "response_id": r.response_id, "platform": r.platform,
            "category_id": r.category_id,
            "menciones": matcher.menciones(
                r.response_id, r.run_id, r.answer_text,
                **MBQ.argumentos_de_ruido(matcher.config, r),
                **MBQ.argumentos_de_categoria(matcher, r))})
    if not respuestas:
        raise SystemExit(f"{args.run_id}: 0 respuestas de {REACTIVOS} en "
                         f"{cats_resp}. ¿run_id o dataset equivocados?")
    agregado = agregar(respuestas, rubros, universo)

    cands = None
    if args.descubrimiento_version:
        rubro_de_resp = {}
        for r in respuestas:
            for rubro, (a, _) in rubros.items():
                if r["category_id"] in a:
                    rubro_de_resp[r["response_id"]] = rubro
        desc = client.query(
            consulta_descubrimiento(args.project, args.dataset),
            job_config=bigquery.QueryJobConfig(query_parameters=[
                bigquery.ScalarQueryParameter("run_id", "STRING", args.run_id),
                bigquery.ScalarQueryParameter(
                    "version", "STRING", args.descubrimiento_version),
                bigquery.ArrayQueryParameter(
                    "ids", "STRING", sorted(rubro_de_resp)),
            ])).result()
        matcheadas = {r["response_id"]: {plegar_acentos(m.mencion).lower().strip()
                                         for m in r["menciones"]}
                      for r in respuestas}
        cands = candidatos([dict(f) for f in desc], _nombres_conocidos(brands),
                           matcheadas, rubro_de_resp,
                           {r["response_id"]: r["platform"] for r in respuestas},
                           contiene=lambda n: next(
                               (m.brand_id for m in matcher.menciones(
                                   "-", args.run_id, n, plataforma="chatgpt",
                                   sources=[], raw_item=None)), None))
    print(escribir_salida(args.salida, agregado, cands,
                          {b.brand_id: b.name for b in brands}, cabecera))
    return 0


if __name__ == "__main__":
    sys.exit(main())
