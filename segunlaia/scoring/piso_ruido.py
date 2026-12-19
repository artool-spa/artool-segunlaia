"""Piso de ruido de Visibilidad — global y por categoría.

Las preguntas de categoría (1.1–1.4) se corrieron **tres veces** en las cinco
superficies. Eso permite construir tres mediciones independientes del índice y
medir cuánto se mueve la misma marca sin que cambie nada del mundo. Por debajo
de esa diferencia, dos marcas se reportan empatadas en vez de rankeadas.

Qué se mide, y por qué la diferencia y no la marca sola
------------------------------------------------------
Lo que se reporta es un ranking, así que lo que hay que declarar empatado es
una **diferencia**. Además, dentro de una categoría los puntajes compiten: si
una marca sube de posición, otra baja, así que σ de la diferencia **no** se
deduce de σ individual. Se mide directamente sobre los pares.

El piso NO es uniforme entre categorías — y no es por el tamaño
--------------------------------------------------------------
Medido sobre `alpha-v1-20260919` con el matcher `alias-v1` y 5 superficies. **Los números de abajo son de esa
medición y se conservan porque es donde se estableció la forma del
resultado**; las cifras vigentes son σ global 3,52 (`alias-v2`, 6 superficies,
umbral 5,80, rango 3,56–9,54) y σ global 3,54 (`alias-v4`, umbral 5,82, rango
3,62–9,52). Lo que no cambió en ninguna de las tres es la conclusión: el piso
por categoría es real y no un artefacto de estimación.

* σ global de la diferencia, con las tres corridas: **3,23 pts**.
* Por categoría va de **0,89** (`mutuales-seguridad`) a **8,39** (`navieras`),
  un factor de 9,4.
* Esa dispersión **no** se explica por el ruido de estimación: bajo un piso
  uniforme, la desviación entre las 55 estimaciones sería 0,79 (p5–p95
  0,66–0,92) y la observada es 1,43 (p < 0,001, 400 simulaciones).
* **No la manda el tamaño de la categoría** (r = −0,27): la media va 3,83 ·
  3,82 · 3,61 · 2,71 para categorías de 3–5, 6–8, 9–12 y 13–18 marcas. Si
  algo, las chicas son *apenas* más ruidosas, y la mayor parte de su rango es
  ruido de estimación.
* Lo que más correlaciona es cuántas marcas están **en el borde de ser
  nombradas**: la fracción con presencia entre 10 % y 90 % da r = +0,41. Una
  marca que aparece siempre o nunca no puede oscilar; una que aparece la mitad
  de las veces es la que mueve el ranking.

Por qué hay que encoger las estimaciones por categoría
------------------------------------------------------
Con 3 corridas, la estimación por categoría tiene pocos grados de libertad
—2·(k−1)— así que una categoría de 3 marcas la estima con 4 df y su intervalo
es enorme. Usar `σ̂` cruda le daría a `navieras` un umbral de 13,8 pts que
probablemente no merece, y a `mutuales-seguridad` uno de 1,5 que casi
seguro es demasiado exigente.

`piso_por_categoria` aplica **encogimiento empírico de Bayes** hacia el piso
global, con peso proporcional a la información de cada categoría. Una
categoría grande y consistente conserva casi toda su estimación; una chica y
ruidosa se acerca al global. No es una elección de gusto: es la respuesta
estándar a estimar 55 varianzas con pocos datos cada una.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

#: Multiplicadores del umbral según la confianza con que se afirma un orden.
#: 90 % es la recomendación de T2 (D28): al 95 % queda empatado el 58 % de los
#: pares adyacentes y el ranking deja de decir nada; al 68 % se afirma orden
#: con 1 de cada 3 de probabilidad de equivocarse.
Z = {"68": 1.0, "90": 1.645, "95": 1.96}
#: **NO ES UN DEFAULT DE LÍNEA DE COMANDOS.** Es la recomendación de T2
#: (D28) y el valor que hay que escribir, no heredar: desde que
#: `confianza_umbral` entra en el `dimension_id`, correr sin decirlo
#: produciría filas cuya vara de ranking nadie declaró. `--confianza` es
#: obligatoria en los cinco scripts que la usan, por la misma razón que
#: `--umbral` y `--matcher-version`.
CONFIANZA_RECOMENDADA = "90"
CONFIANZA_DEFAULT = CONFIANZA_RECOMENDADA   # deprecado: usar la de arriba


class ErrorPisoRuido(ValueError):
    """Entrada insuficiente para estimar el piso."""


@dataclass(frozen=True)
class PisoCategoria:
    category_id: str
    marcas: int
    pares: int
    sigma_cruda: float      # σ de la diferencia, tal como se midió
    sigma: float            # σ después del encogimiento — la que se usa
    df: int
    peso: float             # cuánto se le hizo caso a la estimación propia

    def umbral(self, confianza: str) -> float:
        return Z[confianza] * self.sigma


def sigma_diferencia(series_por_marca: dict[str, list[float]],
                     corridas: int) -> tuple[float, int]:
    """σ de la diferencia entre pares, y sus grados de libertad.

    `series_por_marca` es `{brand_id: [V_corrida1, V_corrida2, ...]}`, donde
    cada `V` se calculó con **una** corrida. El resultado se divide por
    `sqrt(corridas)` porque la medición real promedia esas corridas.

    Los df son `2·(k−1)` y no `2·pares`: los pares no son independientes —
    k marcas dan k−1 contrastes independientes, y cada uno aporta
    `corridas−1` df.
    """
    marcas = sorted(series_por_marca)
    if len(marcas) < 2:
        raise ErrorPisoRuido("hacen falta al menos 2 marcas para medir una diferencia")
    largos = {len(v) for v in series_por_marca.values()}
    if largos != {corridas} or corridas < 2:
        raise ErrorPisoRuido(
            f"cada marca necesita exactamente {corridas} corridas (≥2), llegaron {largos}")

    sds = []
    for i in range(len(marcas)):
        for j in range(i + 1, len(marcas)):
            a, b = series_por_marca[marcas[i]], series_por_marca[marcas[j]]
            sds.append(statistics.stdev([x - y for x, y in zip(a, b)]))
    sigma_1 = statistics.mean(sds)
    df = (corridas - 1) * (len(marcas) - 1)
    return sigma_1 / math.sqrt(corridas), df


def _encoger(sigmas: dict[str, float], dfs: dict[str, int]
             ) -> tuple[dict[str, float], dict[str, float], float]:
    """Encogimiento empírico de Bayes en escala de varianza.

    `Var(σ̂²) ≈ 2σ⁴/df` para una varianza muestral. La varianza real entre
    categorías se estima por momentos: lo observado menos lo que el propio
    error de estimación explica. Si no sobra nada, el peso es 0 y todas las
    categorías usan el piso global — que es la respuesta correcta cuando el
    dato no distingue.
    """
    cats = sorted(sigmas)
    v2 = {c: sigmas[c] ** 2 for c in cats}
    global2 = statistics.mean(v2.values())
    ruido = {c: 2 * global2 ** 2 / max(dfs[c], 1) for c in cats}
    observada = statistics.pvariance(list(v2.values()))
    tau2 = max(0.0, observada - statistics.mean(ruido.values()))

    encogidas, pesos = {}, {}
    for c in cats:
        w = tau2 / (tau2 + ruido[c]) if (tau2 + ruido[c]) > 0 else 0.0
        pesos[c] = w
        encogidas[c] = math.sqrt(max(w * v2[c] + (1 - w) * global2, 0.0))
    return encogidas, pesos, math.sqrt(global2)


def piso_global(sigmas: dict[str, float]) -> float:
    """σ de la diferencia agregando todas las categorías."""
    if not sigmas:
        raise ErrorPisoRuido("sin categorías")
    return math.sqrt(statistics.mean(s ** 2 for s in sigmas.values()))


def piso_por_categoria(
    series: dict[str, dict[str, list[float]]], corridas: int = 3,
) -> tuple[dict[str, PisoCategoria], float]:
    """Piso por categoría (encogido) y piso global.

    `series` es `{category_id: {brand_id: [V_corrida1, …]}}`.
    """
    if not series:
        raise ErrorPisoRuido("sin categorías")
    crudas, dfs, pares = {}, {}, {}
    for cat, marcas in series.items():
        s, df = sigma_diferencia(marcas, corridas)
        crudas[cat], dfs[cat] = s, df
        k = len(marcas)
        pares[cat] = k * (k - 1) // 2
    encogidas, pesos, glob = _encoger(crudas, dfs)
    salida = {
        cat: PisoCategoria(category_id=cat, marcas=len(series[cat]),
                           pares=pares[cat], sigma_cruda=crudas[cat],
                           sigma=encogidas[cat], df=dfs[cat], peso=pesos[cat])
        for cat in series
    }
    return salida, glob


def dispersion_es_real(sigmas: dict[str, float], dfs: dict[str, int],
                       simulaciones: int = 400, semilla: int = 20260923
                       ) -> tuple[float, float, float]:
    """¿La dispersión entre categorías supera al ruido de estimación?

    Devuelve `(dispersión observada, dispersión esperada bajo piso uniforme,
    p)`. Con `p < 0,05`, el piso por categoría es una diferencia real y no un
    artefacto de estimar 55 varianzas con pocos datos cada una.
    """
    import random
    rnd = random.Random(semilla)
    cats = sorted(sigmas)
    if len(cats) < 2:
        raise ErrorPisoRuido("hacen falta al menos 2 categorías")
    observada = statistics.stdev([sigmas[c] for c in cats])
    glob = piso_global(sigmas)
    sims = []
    for _ in range(simulaciones):
        est = []
        for c in cats:
            df = max(dfs[c], 1)
            chi = sum(rnd.gauss(0, 1) ** 2 for _ in range(df))
            est.append(glob * math.sqrt(chi / df))
        sims.append(statistics.stdev(est))
    p = sum(1 for s in sims if s >= observada) / len(sims)
    return observada, statistics.mean(sims), p
