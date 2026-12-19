"""Indicador de Visibilidad (dimensión 1 del índice Alpha).

Lee de `segunlaia.menciones` (C10), **nunca del texto crudo**: el matching ya
está materializado y auditado, y recalcularlo desde `answer_text` acá sería
tener dos verdades. La regla de lista (D50) sí mira el texto, pero **no para
encontrar marcas**: los grupos llegan ya armados desde `listas.py` y viajan en
`Respuesta.grupos_lista`. Esta capa sigue siendo pura.

Mecánica (las razones de cada regla están en `docs/FUNDAMENTOS.md` §4):

1. Posición de la marca en cada respuesta = orden de primera aparición en el
   texto, **re-rankeado entre las marcas de la categoría** (§3.5).
2. Puntos y presencia por tramo: los tres primeros por rango, de ahí en
   adelante según el **offset** de la mención (D49). La tabla vive en
   `formula.Formula`, no acá, porque el rótulo de la fila se deriva de ella.
3. **Empate por lista (D50)**: si el texto enumera, las marcas de esa lista
   reciben todas el promedio de lo que les habría tocado por separado.
4. Promedio DENTRO de cada superficie primero, y después entre superficies.

El paso 4 no se puede colapsar: `copilot` aporta 3 respuestas por categoría y
cada una de las otras cinco superficies aporta 3 también hoy — pero el
promedio por superficie es lo que protege el índice de una superficie que
corra un número distinto de veces, y esa asimetría ya existió.

Presencia efectiva, y por qué cambió de nombre
----------------------------------------------
Con la tabla de D49 **una marca puede aparecer y tener presencia 0**: más allá
de los mil caracteres suma 20 puntos de visibilidad y cero de presencia. La
columna `presencia` pasaría a afirmar algo falso, así que se llama
`presencia_efectiva`. Es la cuarta vez en este proyecto (`percentil_global`,
`confianza`, `alias-v4`), y la convivencia tiene fecha absoluta igual que D38.
`Puntaje.presencia` sigue existiendo como alias deprecado.

> **Consecuencia medida, no supuesta:** con presencia efectiva, la identidad
> de D27 —`presencia × prominencia / 100 = visibilidad`— obliga a que
> `prominencia` pueda pasar de 100. Una marca que aparece una sola vez dentro
> de los mil caracteres y cuatro veces más allá tiene visibilidad > presencia.
> Se conserva la identidad (D27 es decisión cerrada) y el rango documentado de
> `prominencia` deja de ser 0–100. Está reportado con el conteo exacto.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from segunlaia.scoring.formula import AUSENTE, Formula
from segunlaia.scoring.formula import VIGENTE as FORMULA_VIGENTE

#: Puntaje de una marca que no aparece. No es lo mismo que "no hay dato":
#: una respuesta que no la nombra es una observación, y vale 0.
PUNTOS_AUSENTE = AUSENTE[0]


class ErrorVisibilidad(ValueError):
    """Estado imposible de los datos de entrada."""


@dataclass(frozen=True)
class Respuesta:
    """Una respuesta de nivel categoría con sus menciones ya matcheadas.

    `menciones` es `{brand_id: pos_char}` (1-based) — solo las marcas
    detectadas. El filtro por categoría y por `status='ok'` es
    responsabilidad del llamador (la consulta a BigQuery), para que esta capa
    sea pura.

    `grupos_lista` son los grupos de marcas que el TEXTO enumera sin
    ordenarlas (D50), ya calculados por `listas.grupos_de_lista`. Vienen de
    afuera a propósito: así este módulo no abre `answer_text` y los tests
    corren sin red ni fixtures de texto.

    `polaridades` es `{brand_id: polaridad}` de las menciones, solo para las
    fórmulas con signo (`formula.regla_signo`, D2 `conf-f2`); las demás no
    lo miran. También viene de afuera (`polaridad_consenso_vigente`).
    """
    response_id: str
    platform: str
    menciones: dict[str, int]
    grupos_lista: tuple[frozenset[str], ...] = field(default=())
    polaridades: dict[str, str] = field(default_factory=dict)
    #: Reactivo de la respuesta. Lo usa D3 (`formula.regla_etiqueta`), que
    #: promedia sus dos reactivos a partes iguales; las demás no lo miran.
    reactivo_id: str = ""


@dataclass(frozen=True)
class Puntaje:
    brand_id: str
    visibilidad: float
    presencia_efectiva: float
    prominencia: float | None      # None cuando presencia_efectiva == 0
    superficies: int
    respuestas: int

    @property
    def presencia(self) -> float:
        """DEPRECADO — alias de `presencia_efectiva`, mismo valor.
        Se elimina el 2026-11-01 (D51, misma convivencia con fecha absoluta
        que D38). El nombre viejo afirma «aparece», y con D49 una marca puede
        aparecer y valer 0."""
        return self.presencia_efectiva


def posiciones(respuesta: Respuesta, universo: set[str]) -> dict[str, int]:
    """Rank 1-based por `pos_char` entre las marcas de `universo`.

    Desempate determinista por `brand_id` ascendente: dos variantes pueden
    empezar en el mismo offset.
    """
    presentes = sorted(
        ((bid, pos) for bid, pos in respuesta.menciones.items() if bid in universo),
        key=lambda kv: (kv[1], kv[0]),
    )
    return {bid: rank for rank, (bid, _) in enumerate(presentes, start=1)}


def evaluar_respuesta(respuesta: Respuesta, universo: set[str],
                      formula: Formula) -> dict[str, tuple[float, float]]:
    """`{brand_id: (puntos, presencia)}` de UNA respuesta, con D50 aplicado.

    Con `formula.regla_empate` (`vis-f5`, `conf-f6`, `rec-f5`), las marcas que
    empiezan en el mismo `pos_char` reciben el promedio de los puestos que
    ocupan juntas (rango medio), antes del empate por lista.

    **El empate por lista promedia dentro del grupo** (D50). Las marcas que el
    texto enumeró juntas reciben todas la media de lo que les habría tocado
    por separado, y no el valor de la primera.

    El promedio es la elección que **conserva el total** de la respuesta: la
    suma de puntos repartidos no cambia al aplicar la regla. Es la misma
    propiedad —y el mismo argumento— por el que D37 eligió el rango medio
    sobre la mejor posición del grupo. Darles a todas el valor de la primera
    inventaría puntos que el texto no respalda, y darles el de la última se
    los sacaría; las dos cosas mueven el promedio de la categoría.
    """
    rank = posiciones(respuesta, universo)
    base = {b: formula.evaluar(rank.get(b), respuesta.menciones.get(b))
            for b in universo}
    if formula.regla_empate is not None:
        # Rango medio: las marcas que empiezan en el mismo `pos_char` ocupan
        # juntas sus puestos y cada una recibe el promedio. Va antes de la
        # lista porque es de posición; las dos reglas conservan el total.
        mismo_caracter: dict[int, list[str]] = {}
        for b in rank:
            mismo_caracter.setdefault(respuesta.menciones[b], []).append(b)
        for empatadas in mismo_caracter.values():
            if len(empatadas) < 2:
                continue
            pts = sum(base[b][0] for b in empatadas) / len(empatadas)
            pres = sum(base[b][1] for b in empatadas) / len(empatadas)
            for b in empatadas:
                base[b] = (pts, pres)
    for grupo in respuesta.grupos_lista:
        miembros = sorted(b for b in grupo if b in universo and b in rank)
        if len(miembros) < 2:
            continue
        pts = sum(base[b][0] for b in miembros) / len(miembros)
        pres = sum(base[b][1] for b in miembros) / len(miembros)
        for b in miembros:
            base[b] = (pts, pres)
    return base


def visibilidad_categoria(
    respuestas: list[Respuesta],
    marcas: list[str],
    *,
    pesos: dict[str, float] | None = None,
    formula: Formula = FORMULA_VIGENTE,
    sin_dato: bool = False,
) -> dict[str, Puntaje | None]:
    """Visibilidad de todas las marcas de una categoría.

    `pesos` — peso por superficie para el promedio ENTRE superficies
    (`None` = promedio simple, todas iguales). El peso **no toca la mecánica
    dentro de cada superficie**: ahí se sigue promediando sobre las respuestas
    de esa superficie, tal cual. Una superficie entra al promedio ponderado
    solo si tiene dato **y** su peso es > 0; con peso 0 o ausente del dict
    queda fuera del denominador, que no es lo mismo que pesar 0 sobre un
    denominador de 6.

    Presencia se pondera con los MISMOS pesos, para que D27 siga cerrando
    exacto.

    `formula.incluir_copilot` — D24, **cerrada por el equipo: Copilot ENTRA**. La
    premisa original —que Copilot había corrido con n=1— era falsa: a nivel
    categoría las seis superficies tienen 660 filas con `run_index` 1, 2 y 3.
    Con D47 el corpus es solo 1.1, y las seis superficies aportan 3
    respuestas cada una: la simetría se mantiene. Se conserva para poder
    reproducir números viejos, **no como opción de análisis**.

    `formula.prominencia_derivada` — D27, **cerrada por el equipo: sí**.
    `prominencia = visibilidad / presencia_efectiva × 100`, de modo que la
    ficha multiplique exacto. `False` la calcula directo y entonces la
    descomposición es aproximada (hasta 1,1 puntos de diferencia).

    > **Los dos eran parámetros con default y ahora viven en la `Formula`.**
    > Mueven el número, así que tienen que mover el rótulo: darlos vuelta
    > cambiaba `prominencia` o el puntaje de las 427 marcas y
    > `formula_version` salía idéntico. No hay forma de pasarlos sueltos, por
    > la misma razón por la que `visibilidad_id` no acepta el rótulo como
    > string.

    > Con D49 **la derivada puede pasar de 100**, porque visibilidad cuenta
    > los 20 puntos del tramo de más allá de los mil caracteres y presencia
    > efectiva no los cuenta. Se conserva la identidad porque D27 está
    > cerrada; lo que cambia es el rango documentado de `prominencia`.

    `sin_dato` — una marca sin ninguna observación que cuente en las
    superficies con peso (con signo: todas sus menciones excluidas) sale
    `None` en vez de levantar. Lo usa la apertura por superficie, donde esa
    superficie no tiene número; el total no lo usa: sin observaciones en
    ninguna superficie, la marca no tiene número.

    `formula` — la tabla de tramos, el corpus y la regla de lista con las que
    se calcula. **Es el mismo objeto del que sale el rótulo de la fila**
    (`formula.version`), así que no hay forma de escribir un número calculado
    con una fórmula y rotulado con otra.
    """
    if formula.regla_etiqueta is not None:
        # D3: posición dentro de la etiqueta y reactivos a partes iguales.
        from segunlaia.scoring.recomendacion import recomendacion_categoria
        return recomendacion_categoria(respuestas, marcas, pesos=pesos,
                                       formula=formula, sin_dato=sin_dato)
    if not marcas:
        raise ErrorVisibilidad("la categoría no tiene marcas")
    universo = set(marcas)
    if len(universo) != len(marcas):
        raise ErrorVisibilidad("marcas repetidas en el universo de la categoría")
    if pesos is not None:
        if any(w < 0 for w in pesos.values()):
            raise ErrorVisibilidad(f"peso negativo en {pesos}")
        if not any(w > 0 for w in pesos.values()):
            raise ErrorVisibilidad("todos los pesos son cero")

    usables = [r for r in respuestas
               if formula.incluir_copilot or r.platform != "copilot"]
    if not usables:
        raise ErrorVisibilidad("no quedan respuestas después de filtrar")

    # superficie -> brand_id -> [(puntos, presencia)]
    por_superficie: dict[str, dict[str, list[tuple[float, float]]]] = {}
    regla = formula.regla_signo
    for r in usables:
        evaluada = evaluar_respuesta(r, universo, formula)
        destino = por_superficie.setdefault(r.platform, {b: [] for b in marcas})
        for bid in marcas:
            obs = evaluada[bid]
            if regla is not None and bid in r.menciones:
                # D57: el signo va DESPUÉS del tramo y del empate por
                # lista, que son de posición; la polaridad es de cada marca.
                if bid not in r.polaridades:
                    raise ErrorVisibilidad(
                        f"{bid} en {r.response_id}: mención sin polaridad. "
                        f"{formula.nombre} lleva signo y una mención sin "
                        f"juzgar no vale 0 — vale «no sé».")
                s = regla.signo(r.polaridades[bid])
                if s is None:
                    # Fuera del promedio de ESTA marca (pendiente); sigue
                    # ocupando su posición para las demás.
                    continue
                obs = (obs[0] * s, obs[1])
            destino[bid].append(obs)

    def peso(s: str) -> float:
        return 1.0 if pesos is None else float(pesos.get(s, 0.0))

    con_peso = [s for s in por_superficie if peso(s) > 0]
    if not con_peso:
        raise ErrorVisibilidad(
            f"ninguna superficie con dato tiene peso: {sorted(por_superficie)}")

    salida: dict[str, Puntaje | None] = {}
    for bid in marcas:
        num_v = num_p = denom = 0.0
        prominencias: list[float] = []
        usadas = 0
        for s in con_peso:
            valores = por_superficie[s][bid]
            if not valores:
                continue
            w = peso(s)
            media = sum(p for p, _ in valores) / len(valores)
            # La presencia sale del TRAMO, no de "el puntaje es > 0": con
            # D49 una mención más allá de los mil caracteres puntúa 20 y
            # presencia 0, y deducirla del puntaje la daría por presente.
            pres_s = sum(q for _, q in valores) / len(valores)
            aciertos = [p for p, q in valores if q > 0]
            num_v += w * media
            num_p += w * pres_s
            denom += w
            usadas += 1
            if aciertos:
                prominencias.append(sum(aciertos) / len(aciertos))
        if denom == 0 and sin_dato:
            salida[bid] = None
            continue
        if denom == 0:
            extra = ("" if regla is None else
                     f" (con {formula.nombre}: todas sus observaciones son "
                     f"menciones excluidas, p. ej. pendiente; hasta que una "
                     f"persona decida no hay número)")
            raise ErrorVisibilidad(
                f"{bid} sin superficies con peso y dato{extra}")
        vis = num_v / denom
        pres = num_p / denom
        if pres == 0:
            prom = None
        elif formula.prominencia_derivada:
            prom = vis / pres * 100.0
        else:
            prom = sum(prominencias) / len(prominencias)
        salida[bid] = Puntaje(
            brand_id=bid, visibilidad=vis, presencia_efectiva=pres,
            prominencia=prom, superficies=usadas, respuestas=len(usables),
        )
    return salida


# --------------------------------------------------------------------------
# Piso de ruido y empates
# --------------------------------------------------------------------------

#: Umbral de empate en puntos de Visibilidad, por nivel de confianza.
#:
#: σ global de la diferencia = **3,52 pts**, medida sobre `alpha-v1-20260919`
#: con el matcher `alias-v2` y las **seis** superficies, como la raíz del
#: promedio de las varianzas por categoría (no el promedio de las σ). La
#: distinción no es cosmética: el promedio de desviaciones estándar
#: subestima por dos motivos que se suman —Jensen, y el sesgo de muestra
#: chica de `s` con 3 observaciones (E[s] ≈ 0,886·σ)—.
#:
#: Historia de este número, porque los tres valores circularon:
#:
#: | | σ | umbral 90 % |
#: | :- | -: | -: |
#: | promedio de σ, `alias-v1`, 5 superficies *(mal)* | 3,23 | 5,31 |
#: | RMS entre categorías, `alias-v1`, 5 superficies | 3,92 | 6,44 |
#: | **RMS entre categorías, `alias-v2`, 6 superficies** | **3,52** | **5,80** |
#: | RMS entre categorías, `alias-v4`, 6 superficies | 3,54 | 5,82 |
#:
#: La constante de abajo sigue en los valores de `alias-v2`, que es la versión
#: que el panel sirve. **El piso de `alias-v4` es el mismo piso**: σ se mueve
#: 0,02 y el umbral por categoría 0,07 en promedio (máximo 0,49, en
#: `clubes-futbol`), así que ninguna conclusión cambia de signo. Quien calcule
#: sobre `v4` igual debe usar el umbral **por categoría** que devuelve
#: `piso_ruido.piso_por_categoria` sobre `v4`, no esta constante: esto es el
#: respaldo global, no la vara que viaja en C11.
#:
#: **Este es el piso GLOBAL, que sirve de respaldo.** El piso real depende de
#: la categoría y va de 3,56 a 9,54 en `alias-v2` y de 3,62 a 9,52 en
#: `alias-v4` (`piso_ruido.piso_por_categoria`), una diferencia entre
#: categorías que NO se explica por ruido de estimación (p < 0,001 en las
#: dos).
UMBRAL_EMPATE: dict[str, float] = {"68": 3.52, "90": 5.80, "95": 6.91}

#: **NO HAY `UMBRAL_EMPATE_DEFAULT`, y la ausencia es la feature.**
#:
#: Lo había, y valía 5,80 — una cifra medida sobre el corpus de 1.1 **y** 1.3.
#: Con D47 el corpus de Visibilidad es la mitad, σ sube de 3,52 a 4,97 y el
#: umbral global de 5,80 a 8,18. Un default con la cifra vieja es el modo de
#: falla que este proyecto ya pagó varias veces: el número bien calculado y
#: mal rotulado. La ruta que cayera en él compararía puntajes nuevos contra
#: una banda vieja —más angosta que la incertidumbre real— y sacaría
#: ordenadas marcas que deberían empatar, sin que nada se ponga rojo.
#:
#: Por eso `umbral` es **obligatorio** en las cuatro funciones de abajo, por
#: la misma razón por la que `visibilidad_id` exige una `Formula` y no acepta
#: el rótulo como string: un valor que hay que escribir queda en el log y se
#: puede auditar; un default se hereda en silencio.
#:
#: El umbral correcto es el **por categoría** que devuelve
#: `piso_ruido.piso_por_categoria` medido sobre el MISMO corpus que la
#: fórmula declara en `reactivos`. El dict de arriba se conserva como
#: respaldo global documentado —sirve para razonar sobre órdenes de
#: magnitud— y lleva los valores de `alias-v2` con el corpus VIEJO, que es
#: lo que hay que saber antes de citarlo.
UMBRAL_HISTORICO_1_1_Y_1_3 = UMBRAL_EMPATE["90"]


def agrupar_empates(puntajes: list[Puntaje], umbral: float
                    ) -> list[list[Puntaje]]:
    """Ordena de mayor a menor y agrupa lo que no se distingue del ruido.

    `|A − B| < umbral` **no es transitivo**, así que la regla se aplica sobre
    la lista ordenada encadenando adyacentes: un grupo se cierra cuando la
    marca entrante difiere del **primero del grupo** en `umbral` o más. Sin
    esa ancla, una cadena de casi-empates funde una categoría entera en un
    solo bloque.
    """
    if umbral < 0:
        raise ErrorVisibilidad(f"umbral negativo: {umbral}")
    ordenados = sorted(puntajes, key=lambda p: (-p.visibilidad, p.brand_id))
    grupos: list[list[Puntaje]] = []
    for p in ordenados:
        if grupos and (grupos[-1][0].visibilidad - p.visibilidad) < umbral:
            grupos[-1].append(p)
        else:
            grupos.append([p])
    return grupos


def posiciones_con_empate(puntajes: list[Puntaje], umbral: float
                          ) -> dict[str, int]:
    """Posición 1-based en la categoría, estilo deportivo: las empatadas
    comparten posición y la siguiente salta (1, 1, 3, …)."""
    salida: dict[str, int] = {}
    siguiente = 1
    for grupo in agrupar_empates(puntajes, umbral):
        for p in grupo:
            salida[p.brand_id] = siguiente
        siguiente += len(grupo)
    return salida


def percentil_hazen(rango: float, n: int) -> float:
    """Percentil dentro de categoría (D29): `(n − rango + 0,5) / n × 100`.

    Por qué Hazen y no el textual `(n − r)/(n − 1)`: el textual da
    solo 3 valores posibles en las 5 categorías de 3 marcas (100, 50, 0), y
    hace valer lo mismo ser primero sobre 2 rivales que sobre 17 — lo que
    dejaba al ranking arrancando con un empate de 55 marcas en percentil 100.

    `rango` admite medios porque con empates es un **rango medio** (D37), que
    puede ser 1,5 o 3,5. No es la posición que se muestra.
    """
    if n < 1:
        raise ErrorVisibilidad(f"categoría de tamaño {n}")
    if not 1 <= rango <= n:
        raise ErrorVisibilidad(f"rango {rango} fuera de 1..{n}")
    return (n - rango + 0.5) / n * 100.0


def rangos_medios(puntajes: list[Puntaje], umbral: float
                  ) -> dict[str, float]:
    """Rango medio de cada marca dentro de su categoría (D37).

    Un grupo de empate que ocupa las posiciones `p … p+t−1` recibe el centro
    de ese tramo, `p + (t−1)/2`, y no su mejor posición.

    **Es la convención estándar para empates** —la que usa Spearman y
    cualquier paquete estadístico— y la razón es que **conserva la suma**: la
    suma de rangos de una categoría es `n(n+1)/2` pase lo que pase con los
    empates. De ahí sale que el percentil promedio dé 0,5 exacto para
    cualquier `n` y cualquier patrón de empates, que es una identidad
    algebraica y no una propiedad de estos datos.

    Con la mejor posición del grupo esa suma NO se conserva: el percentil
    promediaba 56,4 en vez de 50, y «percentil 56» se leía como «sobre el
    promedio» cuando 56 era el promedio.
    """
    salida: dict[str, float] = {}
    inicio = 1
    for grupo in agrupar_empates(puntajes, umbral):
        medio = inicio + (len(grupo) - 1) / 2.0
        for q in grupo:
            salida[q.brand_id] = medio
        inicio += len(grupo)
    return salida


def percentiles_categoria(puntajes: list[Puntaje], umbral: float
                          ) -> dict[str, float]:
    """Percentil de cada marca dentro de su categoría, con rango medio (D37).

    Hereda el empate: las marcas de un grupo comparten percentil. Sin eso, el
    piso de ruido se respetaría dentro de la categoría y se violaría en el
    ranking, que es donde más se mira.
    """
    n = len(puntajes)
    return {bid: percentil_hazen(r, n)
            for bid, r in rangos_medios(puntajes, umbral).items()}
