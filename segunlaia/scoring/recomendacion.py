"""Cálculo de D3, Recomendación espontánea (`formula.rec_f1`).

Se entra por `visibilidad.visibilidad_categoria`, que delega acá cuando la
fórmula trae `regla_etiqueta`. Así la ficha, la apertura por superficie, la
sensibilidad a los pesos y el piso de ruido (`ranking.ficha_categoria`,
`scripts/dimension_alpha.py`) usan este cálculo sin saberlo.

Mecánica, por reactivo (1.2 y 1.4 por separado):

1. En cada respuesta, las marcas de la categoría que aparecen se separan por
   la etiqueta de consenso de su mención (`Respuesta.polaridades`, que en D3
   trae la etiqueta). `pendiente` no entra a ningún grupo: no ocupa posición
   ni se promedia.
2. Dentro de cada grupo, posición por `pos_char` y tramo D49
   (`formula.evaluar`, con la regla de lista restringida al grupo:
   `visibilidad.evaluar_respuesta` sobre el grupo como universo). El puntaje
   del tramo se multiplica por el signo de la etiqueta; la presencia es la
   del tramo.
3. Una marca que la respuesta no nombra aporta `formula.ausente` (0).
4. Promedio por superficie y después entre superficies con los pesos.

D3 = promedio simple de los dos reactivos, en puntaje y en presencia;
prominencia = puntaje / presencia × 100.
"""
from __future__ import annotations

from segunlaia.scoring.formula import Formula
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Puntaje, Respuesta, evaluar_respuesta)


def evaluar_por_etiqueta(respuesta: Respuesta, universo: set[str],
                         formula: Formula
                         ) -> dict[str, tuple[float, float] | None]:
    """`{brand_id: (puntos con signo, presencia)}` de una respuesta; `None`
    para una marca cuya mención quedó fuera (`pendiente`)."""
    regla = formula.regla_etiqueta
    grupos: dict[str, set[str]] = {}
    salida: dict[str, tuple[float, float] | None] = {}
    for b in universo:
        if b not in respuesta.menciones:
            salida[b] = formula.ausente
            continue
        if b not in respuesta.polaridades:
            raise ErrorVisibilidad(
                f"{b} en {respuesta.response_id}: mención sin etiqueta. "
                f"{formula.nombre} necesita la etiqueta de cada mención de "
                f"la categoría.")
        etq = respuesta.polaridades[b]
        try:
            signo = regla.signo(etq, respuesta.reactivo_id)
        except ValueError as e:
            raise ErrorVisibilidad(
                f"{b} en {respuesta.response_id}: {e}") from e
        if signo is None:
            salida[b] = None
            continue
        grupos.setdefault(etq, set()).add(b)
    for etq, miembros in grupos.items():
        # Con el grupo como universo, `evaluar_respuesta` solo ve a las
        # marcas de esta etiqueta: posición y lista quedan dentro del grupo.
        signo = regla.signo(etq, respuesta.reactivo_id)
        for b, (pts, pres) in evaluar_respuesta(respuesta, miembros,
                                                formula).items():
            salida[b] = (pts * signo, pres)
    return salida


def _por_reactivo(respuestas: list[Respuesta], marcas: list[str],
                  pesos: dict[str, float] | None, formula: Formula,
                  sin_dato: bool = False) -> dict[str, Puntaje | None]:
    universo = set(marcas)
    por_superficie: dict[str, dict[str, list[tuple[float, float]]]] = {}
    for r in respuestas:
        destino = por_superficie.setdefault(r.platform, {b: [] for b in marcas})
        for b, obs in evaluar_por_etiqueta(r, universo, formula).items():
            if obs is not None:
                destino[b].append(obs)

    def peso(s: str) -> float:
        return 1.0 if pesos is None else float(pesos.get(s, 0.0))

    con_peso = [s for s in por_superficie if peso(s) > 0]
    if not con_peso:
        raise ErrorVisibilidad(
            f"ninguna superficie con dato tiene peso: {sorted(por_superficie)}")
    salida: dict[str, Puntaje | None] = {}
    for b in marcas:
        num_v = num_p = denom = 0.0
        usadas = 0
        for s in con_peso:
            valores = por_superficie[s][b]
            if not valores:
                continue
            w = peso(s)
            num_v += w * sum(p for p, _ in valores) / len(valores)
            num_p += w * sum(q for _, q in valores) / len(valores)
            denom += w
            usadas += 1
        if denom == 0 and sin_dato:
            salida[b] = None
            continue
        if denom == 0:
            raise ErrorVisibilidad(
                f"{b}: todas sus observaciones quedaron fuera (pendiente); "
                f"hasta que alguien decida no hay número")
        salida[b] = Puntaje(brand_id=b, visibilidad=num_v / denom,
                            presencia_efectiva=num_p / denom,
                            prominencia=None, superficies=usadas,
                            respuestas=len(respuestas))
    return salida


def recomendacion_categoria(respuestas: list[Respuesta], marcas: list[str],
                            *, pesos: dict[str, float] | None,
                            formula: Formula, sin_dato: bool = False
                            ) -> dict[str, Puntaje | None]:
    """D3 de las marcas de una categoría. Misma firma y salida que
    `visibilidad.visibilidad_categoria`; `Puntaje.visibilidad` es el puntaje
    de D3. Con `sin_dato`, una marca sin dato en CUALQUIERA de los reactivos
    sale `None`: los reactivos van a partes iguales y con uno vacío no hay
    media, igual que en el total."""
    if formula.regla_etiqueta is None:
        raise ErrorVisibilidad(f"{formula.nombre} no trae regla de etiqueta")
    if not formula.prominencia_derivada:
        raise ErrorVisibilidad("D3 solo define la prominencia derivada")
    if not marcas:
        raise ErrorVisibilidad("la categoría no tiene marcas")
    if len(set(marcas)) != len(marcas):
        raise ErrorVisibilidad("marcas repetidas en el universo de la categoría")
    if pesos is not None:
        if any(w < 0 for w in pesos.values()):
            raise ErrorVisibilidad(f"peso negativo en {pesos}")
        if not any(w > 0 for w in pesos.values()):
            raise ErrorVisibilidad("todos los pesos son cero")
    usables = [r for r in respuestas
               if formula.incluir_copilot or r.platform != "copilot"]
    ajenos = sorted({r.reactivo_id for r in usables} - set(formula.reactivos))
    if ajenos:
        raise ErrorVisibilidad(
            f"respuestas de reactivos {ajenos}: {formula.nombre} lee "
            f"{list(formula.reactivos)}")
    partes = []
    for reactivo in formula.reactivos:
        rs = [r for r in usables if r.reactivo_id == reactivo]
        if not rs:
            raise ErrorVisibilidad(
                f"sin respuestas de {reactivo}: {formula.nombre} promedia "
                f"{list(formula.reactivos)} a partes iguales")
        partes.append(_por_reactivo(rs, marcas, pesos, formula, sin_dato))
    n = len(partes)
    salida: dict[str, Puntaje | None] = {}
    for b in marcas:
        if any(p[b] is None for p in partes):
            salida[b] = None
            continue
        vis = sum(p[b].visibilidad for p in partes) / n
        pres = sum(p[b].presencia_efectiva for p in partes) / n
        salida[b] = Puntaje(
            brand_id=b, visibilidad=vis, presencia_efectiva=pres,
            prominencia=None if pres == 0 else vis / pres * 100.0,
            superficies=max(p[b].superficies for p in partes),
            respuestas=len(usables))
    return salida
