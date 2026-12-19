#!/usr/bin/env python3
"""Guarda contra fugas de estrato en sets de etiquetado humano a ciegas.

QUÉ PROBLEMA RESUELVE
=====================
Cuando se arma un set para que una persona etiquete **a ciegas**, el archivo que
ella ve no puede permitirle deducir lo que los jueces automáticos ya contestaron.
El modo de falla real, medido sobre las 180 menciones de polaridad, fue que el
archivo ciego traía columnas que delataban el estrato:

  - `motivo_muestra`            — trae el consenso en el propio nombre.
  - `senal_riesgo`              — su sola presencia marca la fila.
  - `menciones_que_representa`  — un peso de reponderación, nombre perfectamente
                                  inocente, que toma EXACTAMENTE 8 valores, uno
                                  por estrato. Ordenando por él se agrupan las
                                  180 filas por lo que el juez dijo.

La tercera es la lección central: **una lista de nombres prohibidos no sirve**.
No habría atajado a `menciones_que_representa` y no va a atajar la próxima,
porque la próxima va a tener otro nombre inocente. Esta guarda no mira nombres:
mide **comportamiento** — qué puede reconstruir alguien que tenga el archivo
ciego en la mano.

CÓMO MIDE
=========
Entradas: el archivo **ciego** (lo que ve la persona), el de **estratos** (la
verdad que no debe ver) y la columna de identidad que los une.

Para cada columna del ciego se calculan dos estadísticos, ambos corregidos por
azar — sin corrección, una columna de identificadores únicos parece la fuga más
grave del archivo, cuando en realidad no agrupa nada:

1. PUREZA (el estadístico principal, el que se reproduce a mano).
   Filas que quedarían agrupadas por estrato si alguien ordenara por la columna,
   contando solo los valores compartidos por DOS O MÁS filas — un valor único no
   agrupa nada. Un grupo cuenta cuando todas sus filas son del mismo estrato.
   Responde: «¿puede alguien ordenar por esta columna y leer bloques de un solo
   estrato?». Es la forma explotable a ojo, sin herramientas.

2. INFORMACIÓN (estadístico secundario, para el punto ciego del primero).
   Información mutua entre la columna y el estrato, contrastada contra su propia
   distribución bajo permutación de las etiquetas. Responde: «¿esta columna
   carga la respuesta del juez por ALGUNA vía?» — incluida la de presencia o
   ausencia, que la pureza no ve.

   Existe porque la pureza, aplicada literalmente, tiene un punto ciego medido:
   sobre el archivo real `senal_riesgo` da 4 filas agrupadas de 180 (z = 3.8),
   prácticamente limpia, porque sus 24 valores de texto libre son casi todos
   únicos y su grupo vacío mezcla estratos. Pero su presencia excluye los cinco
   estratos `polaridad_*` por completo: si `senal_riesgo` viene con contenido, la
   fila NO es de polaridad. Por información eso salta a z = 18.6. Un estadístico
   de pureza solo habría dado por limpia a una de las tres fugas que esta guarda
   nació para atajar.

Ambos se reportan como z: cuántas desviaciones estándar por encima de lo que
daría el azar con esa misma forma de partición.

VEREDICTOS
==========
  FUGA      — la fracción de filas en grupos puros alcanza UMBRAL_FUGA. La
              columna reconstruye la partición: ordenar por ella entrega los
              estratos. No se puede acusar de recibo (ver abajo). Sale con 1.
  SOSPECHA  — alguno de los dos z supera UMBRAL_Z: la columna está por encima
              del azar, pero no reconstruye nada. Exige un acuse de recibo
              explícito; sin él, sale con 2.
  LIMPIA    — ambos estadísticos dentro del azar.

EL RESIDUO DE `marca` Y `aparece_como`: NO ES UN DEFECTO
=========================================================
Sobre el archivo real, `marca` deja 27 filas agrupadas y `aparece_como` 31
(de 180). Eso es real, tiene causa, y NO se puede quitar. Quien algún día quiera
«limpiar» esa correlación necesita saber estas tres cosas:

1. POR QUÉ EXISTE. El muestreo de recall selecciona marcas **porque** tienen un
   alias riesgoso, así que esas marcas tienden a aparecer solo en ese estrato.
   No es un error del muestreo: es su consecuencia. Quitar la correlación
   significaría muestrear peor — elegir marcas sin mirar su alias, que es
   justamente lo que el estrato de recall existe para evitar.

2. POR QUÉ NO ES EXPLOTABLE. Con 122 valores distintos sobre 180 filas no hay
   bloques visibles: ordenar por `marca` da ~122 bloques de una fila y media,
   no ocho bloques de veintidós. Y leer la correlación exige conocer los
   estratos — que están en el archivo que la persona no tiene.

3. LA CONDICIÓN QUE LO MANTIENE TEÓRICO. Los dos archivos **no pueden publicarse
   juntos nunca**. El punto 2 depende enteramente de eso: si se juntan, el
   residuo deja de ser teórico y pasa a ser real, porque entonces sí se puede
   cruzar marca contra estrato. Esta es la premisa que sostiene al resto.

CÓMO SE ACUSA UN RESIDUO SIN QUE SE VUELVA UNA LISTA QUE CRECE SOLA
====================================================================
El riesgo obvio de tolerar residuos es la lista de excepciones por comodidad:
alguien agrega un nombre, la guarda se calla, y la próxima fuga entra por ahí.
Un acuse aquí **no es un nombre de columna: es una medición**, y por eso no se
agrega por comodidad:

  - Lleva el número exacto. Si `marca` pasa de 27 a 90 filas agrupadas, el acuse
    deja de calzar y la guarda vuelve a fallar. Un nombre tolera cualquier
    deriva; una medición no tolera ninguna.
  - Tiene techo. Un acuse NUNCA cubre un veredicto FUGA. No se puede acusar de
    recibo `menciones_que_representa`: el intento es en sí mismo un error.
  - Caduca. Un acuse sobre una columna que ya no está sospechosa, o que ya no
    existe, es un error — no se ignora en silencio. La lista no puede acumular
    entradas muertas que después cubran algo nuevo.
  - Exige motivo escrito. Un acuse sin justificación sustantiva se rechaza.

USO
===
    guarda_fugas.py CIEGO.csv ESTRATOS.csv --identidad ancla_id \\
        [--columna-estrato motivo_muestra] [--acuses acuses.toml] [--json]

Sale 0 si está limpio, 1 si hay fuga, 2 si hay sospecha sin acusar o un acuse
inválido. Pensado para que el generador de exports lo llame y corte: la salida
sirve a una persona (tabla) y a un `if` (código de salida, o `--json`).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# Fracción de filas en grupos de estrato puro a partir de la cual la columna
# reconstruye la partición. A la mitad de las filas agrupadas limpiamente, quien
# ordene por esa columna ya está leyendo las respuestas del juez.
UMBRAL_FUGA = 0.50

# Desviaciones estándar sobre el azar a partir de las cuales una columna deja de
# ser explicable por la forma de su partición. 6 sigma: no es una elección fina,
# es un corte deliberadamente holgado para que el residuo estructural quede
# señalado (marca da 6.3, aparece_como 7.6) y el ruido no (categoria da 0.7).
UMBRAL_Z = 6.0

# Permutaciones para el nulo de información. Estimamos media y desviación —no una
# cola—, así que converge rápido y no hace falta subirlo. Semilla fija: la guarda
# tiene que dar el mismo veredicto dos veces seguidas o no sirve para cortar un
# pipeline.
PERMUTACIONES = 1000
SEMILLA = 20261006

# Largo mínimo de un motivo de acuse. Un acuse barato es el mecanismo exacto por
# el que una lista de excepciones crece sola.
MOTIVO_MINIMO = 30

FUGA = "FUGA"
SOSPECHA = "SOSPECHA"
LIMPIA = "LIMPIA"


class ErrorDeEntrada(Exception):
    """Los archivos no se pueden cruzar: no es un veredicto, es un error de uso."""


@dataclass
class Medicion:
    """Lo medido para una columna del archivo ciego."""

    columna: str
    valores: int
    filas_agrupadas: int
    total: int
    pureza_esperada: float
    pureza_z: float
    info: float
    info_esperada: float
    info_z: float
    veredicto: str = LIMPIA
    acusada: bool = False
    notas: list[str] = field(default_factory=list)

    @property
    def fraccion(self) -> float:
        return self.filas_agrupadas / self.total if self.total else 0.0


# --------------------------------------------------------------------------- #
# Estadístico 1 — pureza
# --------------------------------------------------------------------------- #


def filas_en_grupos_puros(grupos: list[list[str]]) -> int:
    """Filas que quedarían agrupadas por estrato al ordenar por la columna.

    `grupos` son las listas de estratos de las filas que comparten cada valor.
    Cuenta solo los grupos de DOS O MÁS filas —un valor único no agrupa nada— y
    solo los que son de un único estrato.
    """
    return sum(len(g) for g in grupos if len(g) >= 2 and len(set(g)) == 1)


def _prob_grupo_puro(tam: int, conteos: list[int], total: int) -> float:
    """P(un grupo de `tam` filas caiga todo en un mismo estrato) bajo azar.

    Muestreo sin reemplazo del multiconjunto de estratos. Se usa el producto en
    vez de combinatorias para no construir enteros gigantes en archivos grandes.
    """
    if tam < 2 or tam > total:
        return 0.0
    acc = 0.0
    for n in conteos:
        if n < tam:
            continue
        p = 1.0
        for i in range(tam):
            p *= (n - i) / (total - i)
            if p == 0.0:
                break
        acc += p
    return acc


def _nulo_pureza(tamanos: list[int], conteos: list[int], total: int) -> tuple[float, float]:
    """Media y desviación del estadístico de pureza bajo azar (exacto en media).

    Los grupos se tratan como independientes para la varianza; con grupos chicos
    frente al total la dependencia del muestreo sin reemplazo es despreciable, y
    el contraste verificado contra permutación coincide.
    """
    mu = 0.0
    var = 0.0
    for tam in tamanos:
        p = _prob_grupo_puro(tam, conteos, total)
        mu += tam * p
        var += tam * tam * p * (1.0 - p)
    return mu, math.sqrt(var)


# --------------------------------------------------------------------------- #
# Estadístico 2 — información
# --------------------------------------------------------------------------- #


def _info_mutua(particion: list[list[int]], etiquetas: list[str], total: int) -> float:
    """Información mutua entre la partición de la columna y los estratos (nats)."""
    globales = Counter(etiquetas)
    acc = 0.0
    for idxs in particion:
        n = len(idxs)
        if not n:
            continue
        for estrato, k in Counter(etiquetas[i] for i in idxs).items():
            acc += (k / total) * math.log((k / n) / (globales[estrato] / total))
    return acc


def _nulo_info(
    particion: list[list[int]],
    etiquetas: list[str],
    total: int,
    permutaciones: int,
    rnd: random.Random,
) -> tuple[float, float]:
    """Media y desviación de la información mutua permutando los estratos.

    Permutar las etiquetas conserva la forma de la partición y la distribución de
    estratos, y rompe solo la asociación entre ambas: es exactamente la hipótesis
    nula que interesa. Sin esto, una columna de identificadores únicos marca la
    información máxima posible y parecería la peor fuga del archivo.
    """
    if permutaciones <= 0:
        return 0.0, 0.0
    barajadas = list(etiquetas)
    muestras = []
    for _ in range(permutaciones):
        rnd.shuffle(barajadas)
        muestras.append(_info_mutua(particion, barajadas, total))
    mu = sum(muestras) / len(muestras)
    var = sum((x - mu) ** 2 for x in muestras) / len(muestras)
    return mu, math.sqrt(var)


def _z(observado: float, mu: float, sd: float) -> float:
    if sd > 1e-12:
        return (observado - mu) / sd
    # Sin dispersión bajo el nulo, cualquier exceso es infinitamente improbable.
    return 0.0 if observado <= mu + 1e-12 else math.inf


# --------------------------------------------------------------------------- #
# Medición
# --------------------------------------------------------------------------- #


def medir(
    ciego: list[dict[str, str]],
    estrato_por_id: dict[str, str],
    identidad: str,
    *,
    permutaciones: int = PERMUTACIONES,
    semilla: int = SEMILLA,
) -> list[Medicion]:
    """Mide cada columna del archivo ciego contra los estratos.

    Se miden TODAS las columnas, incluida la de identidad: una columna no queda
    fuera de la medición por lo que se llame ni por el rol que se le suponga.
    """
    if not ciego:
        raise ErrorDeEntrada("el archivo ciego no tiene filas")
    if identidad not in ciego[0]:
        raise ErrorDeEntrada(f"el archivo ciego no tiene la columna de identidad {identidad!r}")

    faltantes = [f[identidad] for f in ciego if f[identidad] not in estrato_por_id]
    if faltantes:
        raise ErrorDeEntrada(
            f"{len(faltantes)} filas del ciego no tienen estrato "
            f"(primera: {faltantes[0]!r}); los archivos no se cruzan por {identidad!r}"
        )

    etiquetas = [estrato_por_id[f[identidad]] for f in ciego]
    total = len(etiquetas)
    conteos = list(Counter(etiquetas).values())
    if len(conteos) < 2:
        raise ErrorDeEntrada("hay un solo estrato: no hay nada que una columna pueda delatar")

    rnd = random.Random(semilla)
    mediciones = []
    for columna in ciego[0]:
        particion: dict[str, list[int]] = defaultdict(list)
        for i, fila in enumerate(ciego):
            particion[fila[columna]].append(i)
        grupos_idx = list(particion.values())

        agrupadas = filas_en_grupos_puros([[etiquetas[i] for i in g] for g in grupos_idx])
        mu_p, sd_p = _nulo_pureza([len(g) for g in grupos_idx], conteos, total)

        info = _info_mutua(grupos_idx, etiquetas, total)
        mu_i, sd_i = _nulo_info(grupos_idx, etiquetas, total, permutaciones, rnd)

        mediciones.append(
            Medicion(
                columna=columna,
                valores=len(grupos_idx),
                filas_agrupadas=agrupadas,
                total=total,
                pureza_esperada=mu_p,
                pureza_z=_z(agrupadas, mu_p, sd_p),
                info=info,
                info_esperada=mu_i,
                info_z=_z(info, mu_i, sd_i),
            )
        )
    return mediciones


def dictaminar(
    mediciones: list[Medicion],
    *,
    umbral_fuga: float = UMBRAL_FUGA,
    umbral_z: float = UMBRAL_Z,
) -> None:
    """Asigna el veredicto de cada medición, en sitio.

    El veredicto sale de los números, no del nombre de la columna: en ningún
    punto de esta función se consulta `medicion.columna`.
    """
    for m in mediciones:
        if m.fraccion >= umbral_fuga:
            m.veredicto = FUGA
        elif m.pureza_z >= umbral_z or m.info_z >= umbral_z:
            m.veredicto = SOSPECHA
        else:
            m.veredicto = LIMPIA


# --------------------------------------------------------------------------- #
# Acuses de residuo
# --------------------------------------------------------------------------- #


def cargar_acuses(ruta: Path) -> list[dict]:
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    acuses = datos.get("residuo", [])
    if not isinstance(acuses, list):
        raise ErrorDeEntrada("el archivo de acuses debe tener bloques [[residuo]]")
    return acuses


def aplicar_acuses(mediciones: list[Medicion], acuses: list[dict]) -> list[str]:
    """Aplica los acuses de residuo y devuelve los problemas encontrados.

    Un acuse es una MEDICIÓN, no un nombre. Se honra solo si la columna existe,
    sigue sospechosa, no es una fuga, el número calza exacto y trae motivo
    escrito. Cualquier otra cosa es un problema, nunca un silencio.
    """
    problemas: list[str] = []
    por_columna = {m.columna: m for m in mediciones}
    vistas: set[str] = set()

    for acuse in acuses:
        columna = acuse.get("columna")
        if not columna:
            problemas.append("hay un bloque [[residuo]] sin `columna`")
            continue
        if columna in vistas:
            problemas.append(f"acuse duplicado para {columna!r}")
            continue
        vistas.add(columna)

        m = por_columna.get(columna)
        if m is None:
            problemas.append(
                f"acuse caduco: la columna {columna!r} ya no está en el archivo ciego; "
                "bórralo en vez de dejarlo cubriendo nada"
            )
            continue
        if m.veredicto == FUGA:
            problemas.append(
                f"acuse inadmisible sobre {columna!r}: es una FUGA "
                f"({m.filas_agrupadas}/{m.total} filas agrupadas, "
                f"{m.fraccion:.0%}). Un residuo se acusa; una fuga se saca del archivo"
            )
            continue
        if m.veredicto != SOSPECHA:
            problemas.append(
                f"acuse caduco: {columna!r} ya no está sospechosa "
                f"(pureza z={m.pureza_z:.1f}, info z={m.info_z:.1f}); bórralo"
            )
            continue

        esperado = acuse.get("filas_agrupadas")
        if esperado is None:
            problemas.append(
                f"el acuse de {columna!r} no trae `filas_agrupadas`: un acuse es una "
                "medición, no un nombre"
            )
            continue
        if esperado != m.filas_agrupadas:
            problemas.append(
                f"el acuse de {columna!r} quedó desactualizado: acusa {esperado} filas "
                f"agrupadas y hoy son {m.filas_agrupadas}. El residuo se movió: hay que "
                "volver a mirarlo, no reajustar el número"
            )
            continue

        motivo = (acuse.get("motivo") or "").strip()
        if len(motivo) < MOTIVO_MINIMO:
            problemas.append(
                f"el acuse de {columna!r} no explica por qué el residuo es aceptable "
                f"(motivo de {len(motivo)} caracteres, mínimo {MOTIVO_MINIMO})"
            )
            continue

        m.acusada = True
        m.notas.append(motivo)

    return problemas


def evaluar(mediciones: list[Medicion], acuses: list[dict] | None = None) -> tuple[int, list[str]]:
    """Devuelve (código de salida, problemas) a partir de las mediciones."""
    problemas = aplicar_acuses(mediciones, acuses or [])

    fugas = [m for m in mediciones if m.veredicto == FUGA]
    for m in fugas:
        problemas.append(
            f"FUGA en {m.columna!r}: {m.filas_agrupadas}/{m.total} filas ({m.fraccion:.0%}) "
            f"quedan en grupos de un solo estrato, repartidas en {m.valores} valores. "
            "Ordenando por esta columna se leen las respuestas del juez"
        )

    sin_acusar = [m for m in mediciones if m.veredicto == SOSPECHA and not m.acusada]
    for m in sin_acusar:
        problemas.append(
            f"SOSPECHA en {m.columna!r} sin acusar: pureza z={m.pureza_z:.1f}, "
            f"info z={m.info_z:.1f} ({m.filas_agrupadas}/{m.total} filas agrupadas). "
            "Sácala del archivo, o acúsala con su número exacto y el motivo"
        )

    if fugas:
        return 1, problemas
    if sin_acusar or problemas:
        return 2, problemas
    return 0, problemas


# --------------------------------------------------------------------------- #
# Salida
# --------------------------------------------------------------------------- #


def _fmt_z(z: float) -> str:
    # Una columna que calza exacto con el estrato da un z astronómico: el nulo no
    # tiene dispersión. El número exacto no dice nada que ">999" no diga, y
    # desalinear la tabla por él sí estorba.
    if math.isinf(z) or z > 999:
        return "  >999"
    if z < -999:
        return " <-999"
    return f"{z:6.1f}"


def formatear_tabla(mediciones: list[Medicion]) -> str:
    ancho = max([len(m.columna) for m in mediciones] + [8])
    total = mediciones[0].total if mediciones else 0
    lineas = [
        f"{'columna':{ancho}}  {'valores':>7}  {'agrupadas':>9}  {'z-pur':>6}  {'z-info':>6}  veredicto",
        "-" * (ancho + 48),
    ]
    for m in sorted(mediciones, key=lambda x: (-x.fraccion, -max(x.pureza_z, x.info_z))):
        marca = m.veredicto
        if m.veredicto == SOSPECHA and m.acusada:
            marca = "SOSPECHA (acusada)"
        lineas.append(
            f"{m.columna:{ancho}}  {m.valores:>7}  {m.filas_agrupadas:>9}  "
            f"{_fmt_z(m.pureza_z)}  {_fmt_z(m.info_z)}  {marca}"
        )
    lineas.append("-" * (ancho + 48))
    lineas.append(f"{len(mediciones)} columnas sobre {total} filas")
    return "\n".join(lineas)


def a_json(mediciones: list[Medicion], codigo: int, problemas: list[str]) -> str:
    return json.dumps(
        {
            "codigo": codigo,
            "problemas": problemas,
            "columnas": [
                {
                    "columna": m.columna,
                    "valores": m.valores,
                    "filas_agrupadas": m.filas_agrupadas,
                    "total": m.total,
                    "fraccion": round(m.fraccion, 6),
                    "pureza_esperada": round(m.pureza_esperada, 4),
                    "pureza_z": None if math.isinf(m.pureza_z) else round(m.pureza_z, 3),
                    "info_z": None if math.isinf(m.info_z) else round(m.info_z, 3),
                    "veredicto": m.veredicto,
                    "acusada": m.acusada,
                }
                for m in mediciones
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _leer_csv(ruta: Path) -> list[dict[str, str]]:
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Verifica que un archivo de etiquetado ciego no delate el estrato.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("ciego", type=Path, help="CSV que ve quien etiqueta")
    p.add_argument("estratos", type=Path, help="CSV con la verdad que no debe ver")
    p.add_argument("--identidad", required=True, help="columna que une ambos archivos")
    p.add_argument(
        "--columna-estrato",
        default="motivo_muestra",
        help="columna del archivo de estratos que define el estrato (def: motivo_muestra)",
    )
    p.add_argument("--acuses", type=Path, help="TOML con bloques [[residuo]] ya aceptados")
    p.add_argument("--umbral-fuga", type=float, default=UMBRAL_FUGA)
    p.add_argument("--umbral-z", type=float, default=UMBRAL_Z)
    p.add_argument("--permutaciones", type=int, default=PERMUTACIONES)
    p.add_argument("--semilla", type=int, default=SEMILLA)
    p.add_argument("--json", action="store_true", help="salida para consumo de un programa")
    args = p.parse_args(argv)

    try:
        ciego = _leer_csv(args.ciego)
        estratos = _leer_csv(args.estratos)
        if not estratos:
            raise ErrorDeEntrada("el archivo de estratos no tiene filas")
        for necesaria in (args.identidad, args.columna_estrato):
            if necesaria not in estratos[0]:
                raise ErrorDeEntrada(
                    f"el archivo de estratos no tiene la columna {necesaria!r}"
                )
        estrato_por_id = {f[args.identidad]: f[args.columna_estrato] for f in estratos}

        mediciones = medir(
            ciego,
            estrato_por_id,
            args.identidad,
            permutaciones=args.permutaciones,
            semilla=args.semilla,
        )
        dictaminar(mediciones, umbral_fuga=args.umbral_fuga, umbral_z=args.umbral_z)
        acuses = cargar_acuses(args.acuses) if args.acuses else []
        codigo, problemas = evaluar(mediciones, acuses)
    except ErrorDeEntrada as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 3

    if args.json:
        print(a_json(mediciones, codigo, problemas))
        return codigo

    print(formatear_tabla(mediciones))
    if problemas:
        print()
        for prob in problemas:
            print(f"  ✗ {prob}")
        print()
        print(
            "Recordatorio: el residuo aceptable sigue siendo aceptable SOLO mientras el\n"
            "archivo ciego y el de estratos no se publiquen juntos."
        )
    else:
        print("\nSin fugas: ninguna columna permite reconstruir el estrato.")
    return codigo


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
