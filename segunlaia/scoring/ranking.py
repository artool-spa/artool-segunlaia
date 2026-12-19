"""Ranking y ficha técnica de **Visibilidad** — contrato C11.

⚠️ **Esto NO es el índice Según la IA.** Es **una** de sus SIETE dimensiones.
El mapa completo —y cuál reactivo alimenta a cada una— vive en
`segunlaia/scoring/dimensiones.py`, que es su única fuente. Acá no se repite:
era una de las tres copias desincronizadas que el mapa tenía.

Por eso todo se llama `visibilidad_*` y no `score_*` ni `ranking_*`: un
nombre neutro invita a graficar esta tabla como si fuera el índice completo, y
el error sería de quien la nombró, no de quien la leyó. Cada fila lleva además
`dimension='visibilidad'` y `dimensiones_del_indice=7`, para que una consulta
suelta sea auto-descriptiva sin abrir la documentación.

Dos cosas que el consumidor tiene que saber antes de diseñar nada
----------------------------------------------------------------
**1 · El puesto NO sirve para comparar dos mediciones.** Medido entre dos
escenarios de pesos: 105 de 427 marcas cambian de puesto moviéndose **menos**
que el umbral de su categoría, y 47 de ellas con menos de un punto. El
mecanismo es cruzar la frontera de un grupo de empate, no moverse. Para una
vista de evolución hay que comparar `visibilidad` contra
`umbral_empate_categoria`, nunca `posicion_categoria`.

**2 · Hay marcas cuyo número depende mucho de los pesos.** Las concentradas en
pocas superficies. Viaja como dato (`sensibilidad_pesos`,
`sensibilidad_alta`), no como nota al pie.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.formula import Formula
from segunlaia.scoring.formula import VIGENTE as FORMULA_VIGENTE
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Puntaje, Respuesta, agrupar_empates, percentil_hazen,
    posiciones_con_empate, rangos_medios, visibilidad_categoria,
)

DIMENSION = DIM.VIGENTE.clave
#: **Derivado del mapa, no un literal.** Decía 5 mientras la lista de nombres
#: de al lado decía otra cosa; ahora no pueden divergir.
DIMENSIONES_DEL_INDICE = DIM.DIMENSIONES_DEL_INDICE

#: Cuántas veces el umbral de su categoría tiene que moverse una marca entre
#: los escenarios de `PESOS.SENSIBILIDAD` para marcarla como sensible.
#:
#: El criterio es **relativo a la categoría** a propósito: 10 puntos de rango
#: pesan distinto donde el piso de ruido es 3,6 que donde es 9,5.
#:
#: El factor 2 sale de mirar la distribución, no de elegir un número redondo.
#: Sobre las 427 marcas, el rango entre escenarios tiene mediana 4,4 y p90
#: 10,3, y estos son los cortes:
#:
#: | Criterio | Marcas marcadas | % del universo |
#: | :- | -: | -: |
#: | rango > 1× umbral | 159 | 37 % |
#: | rango > 1,5× umbral | 74 | 17 % |
#: | **rango > 2× umbral** | **36** | **8 %** |
#: | rango > 3× umbral | 11 | 3 % |
#:
#: **Una bandera que se enciende en el 37 % de las filas no es una
#: advertencia, es fondo**: el lector la ignora y deja de servir justo cuando
#: importa. A 2× quedan 36 marcas —Metro de Santiago 5,5×, CCU 4,6×,
#: Monticello y Red Movilidad 3,5×—, que son las que efectivamente hay que
#: mirar con reserva.
#:
#: La señal continua es `sensibilidad_pesos`; la bandera es una comodidad
#: para filtrar. Quien quiera otro corte tiene el número.
FACTOR_SENSIBILIDAD = 2.0


def es_sensible(rango: float, umbral: float,
                factor: float = FACTOR_SENSIBILIDAD) -> bool:
    return rango > factor * umbral


@dataclass(frozen=True)
class PorSuperficie:
    plataforma: str
    peso: float                  # el del escenario vigente, normalizado
    peso_es_juicio: bool
    #: `None` (con `presencia_efectiva` y `prominencia`) cuando la marca no
    #: tiene ninguna observación que cuente en esta superficie: con signo,
    #: todas sus menciones excluidas (neutral, pendiente). No es un 0.
    visibilidad: float | None
    presencia_efectiva: float | None
    prominencia: float | None
    respuestas: int

    @property
    def presencia(self) -> float:
        """DEPRECADO — alias de `presencia_efectiva`. Se elimina el
        2026-11-01 (D51)."""
        return self.presencia_efectiva


@dataclass(frozen=True)
class FichaMarca:
    brand_id: str
    category_id: str
    categoria_marcas: int
    visibilidad: float
    presencia_efectiva: float
    prominencia: float | None
    posicion_categoria: int
    empatada_con: list[str]
    percentil_en_categoria: float
    #: `None` con puesto estricto por puntaje (`formula.regla_puesto`).
    umbral_empate_categoria: float | None
    respuestas: int
    superficies: list[PorSuperficie] = field(default_factory=list)
    sensibilidad_pesos: float = 0.0
    #: `None` sin umbral: la bandera se definía contra él.
    sensibilidad_alta: bool | None = False

    @property
    def presencia(self) -> float:
        """DEPRECADO — alias de `presencia_efectiva`. Se elimina el
        2026-11-01 (D51, convivencia con fecha absoluta como D38)."""
        return self.presencia_efectiva


def _por_superficie(respuestas: list[Respuesta], marcas: list[str],
                    vigentes: dict[str, float], formula: Formula
                    ) -> dict[str, list[PorSuperficie]]:
    """Apertura por superficie: el puntaje que cada una da por su cuenta.

    Se calcula pesando esa superficie con 1 y las demás con 0, que es
    exactamente su media interna. Reusa `visibilidad_categoria` en vez de
    reimplementar la mecánica — si los tramos cambian, cambian en los dos
    lados a la vez.

    Una marca sin observaciones que cuenten en una superficie sale con esa
    superficie sin puntaje (`None`): en el total esa superficie no aporta,
    y acá no hay número que mostrar.
    """
    presentes = sorted({r.platform for r in respuestas})
    juicio = PESOS.superficies_por_juicio(formula.escenario)
    salida: dict[str, list[PorSuperficie]] = {b: [] for b in marcas}
    for s in presentes:
        n = sum(1 for r in respuestas if r.platform == s)
        q = visibilidad_categoria(respuestas, marcas, pesos={s: 1.0},
                                  formula=formula, sin_dato=True)
        for b in marcas:
            p = q[b]
            salida[b].append(PorSuperficie(
                plataforma=s, peso=vigentes.get(s, 0.0),
                peso_es_juicio=s in juicio,
                visibilidad=None if p is None else p.visibilidad,
                presencia_efectiva=None if p is None else p.presencia_efectiva,
                prominencia=None if p is None else p.prominencia,
                respuestas=n))
    return salida


def puestos_por_puntaje(puntajes: dict[str, float], decimales: int
                        ) -> tuple[dict[str, int], dict[str, list[str]],
                                   dict[str, float]]:
    """Puesto de competencia: `(posicion, empatada_con,
    percentil)`.

    Comparten puesto solo los puntajes idénticos al redondeo con que se
    publican (`decimales`); el siguiente salta (1, 1, 3). El percentil es
    Hazen con el rango medio de los idénticos, igual que con empates por
    ruido.
    """
    redondo = {b: round(p, decimales) for b, p in puntajes.items()}
    n = len(redondo)
    posicion, companeros, percentil = {}, {}, {}
    for b, p in redondo.items():
        mejores = sum(1 for q in redondo.values() if q > p)
        iguales = sorted(x for x, q in redondo.items() if q == p and x != b)
        posicion[b] = mejores + 1
        companeros[b] = iguales
        percentil[b] = percentil_hazen(mejores + 1 + len(iguales) / 2.0, n)
    return posicion, companeros, percentil


def ficha_categoria(
    respuestas: list[Respuesta],
    marcas: list[str],
    umbral: float | None,
    *,
    escenario: str | None = None,
    formula: Formula = FORMULA_VIGENTE,
) -> dict[str, FichaMarca]:
    """Ficha completa de una categoría: puntaje, puesto, percentil y apertura.

    `umbral` es el de **esta** categoría (piso de ruido con encogimiento,
    D31). El agrupamiento de empates se resuelve acá y viaja en el dato: si
    el consumidor tuviera que aplicar el umbral por su cuenta, alguien se va
    a olvidar. Con `formula.regla_puesto` no hay umbral: el puesto
    sigue el puntaje (`puestos_por_puntaje`) y `umbral` tiene que ser `None`.
    """
    if not marcas:
        raise ErrorVisibilidad("la categoría no tiene marcas")
    if (umbral is None) != (formula.regla_puesto is not None):
        raise ErrorVisibilidad(
            f"{formula.nombre}: umbral {umbral!r}. Con regla de puesto no hay "
            f"umbral; sin ella, el umbral es obligatorio")
    if umbral is not None and umbral < 0:
        # Guarda propia y con mensaje propio: `agrupar_empates` también lo
        # valida, pero acá se falla ANTES de calcular la categoría entera y
        # el mensaje dice de dónde vino el umbral.
        raise ErrorVisibilidad(
            f"el umbral de la categoría no puede ser negativo: {umbral}")

    # El escenario sale de la FÓRMULA, no de un parámetro suelto: los pesos
    # están adentro de la huella que rotula la fila, así que pedir un
    # escenario distinto del que la fórmula declara es pedir una fila mal
    # rotulada. Se acepta el argumento solo para poder exigir que coincida.
    if escenario is not None and escenario != formula.escenario:
        raise ErrorVisibilidad(
            f"la fórmula {formula.version} declara el escenario "
            f"{formula.escenario!r} y se pidió {escenario!r}: el peso viaja "
            f"adentro del rótulo, así que no pueden diferir")
    escenario = formula.escenario
    vigentes = formula.pesos()
    puntajes = visibilidad_categoria(respuestas, marcas, pesos=vigentes,
                                     formula=formula)
    lista = list(puntajes.values())
    n = len(marcas)
    if formula.regla_puesto is not None:
        posicion, companeros, percentil = puestos_por_puntaje(
            {b: q.visibilidad for b, q in puntajes.items()},
            formula.decimales)
    else:
        posicion = posiciones_con_empate(lista, umbral)
        companeros = {}
        for g in agrupar_empates(lista, umbral):
            ids = sorted(q.brand_id for q in g)
            for q in g:
                companeros[q.brand_id] = [x for x in ids if x != q.brand_id]
        # **El percentil sale del RANGO MEDIO del grupo, no de `posicion`**
        # (D37). `posicion_categoria` sigue siendo la mejor del grupo porque
        # es lo que se muestra; el percentil usa el centro del tramo que el
        # grupo ocupa, que es lo que hace que promedie 50,00 exacto.
        rango = rangos_medios(lista, umbral)
        percentil = {b: percentil_hazen(r, n) for b, r in rango.items()}
    aperturas = _por_superficie(respuestas, marcas, vigentes, formula)

    # sensibilidad: rango del puntaje entre los escenarios de
    # `PESOS.SENSIBILIDAD` (A–D, no todos los de `ESCENARIOS`), con la MISMA
    # fórmula. Mezclar fórmulas acá haría pasar por "sensibilidad al
    # ponderador" una diferencia de tramos.
    # `con_escenario` y NO re-listar los campos: la versión anterior
    # enumeraba siete `kwargs`, y por eso `prominencia_derivada` e
    # `incluir_copilot` habrían caído al default acá aunque la fórmula que se
    # escribe los declare al revés — la sensibilidad se habría medido con una
    # definición distinta de la del puntaje, y el rótulo habría salido igual.
    por_escenario = {
        e: visibilidad_categoria(respuestas, marcas,
                                 pesos=PESOS.normalizados(e),
                                 formula=formula.con_escenario(e))
        for e in PESOS.SENSIBILIDAD
    }

    salida = {}
    for b in marcas:
        q = puntajes[b]
        vals = [por_escenario[e][b].visibilidad for e in PESOS.SENSIBILIDAD]
        rango = max(vals) - min(vals)
        salida[b] = FichaMarca(
            brand_id=b, category_id="", categoria_marcas=n,
            visibilidad=q.visibilidad,
            presencia_efectiva=q.presencia_efectiva,
            prominencia=q.prominencia,
            posicion_categoria=posicion[b], empatada_con=companeros[b],
            percentil_en_categoria=percentil[b], umbral_empate_categoria=umbral,
            respuestas=q.respuestas, superficies=aperturas[b],
            sensibilidad_pesos=rango,
            sensibilidad_alta=(None if umbral is None
                               else es_sensible(rango, umbral)),
        )
    return salida


def verificar(fichas: list[FichaMarca], universo: set[str]) -> None:
    """Invariantes propias del ranking. Levanta con el detalle.

    No duplican las de C10: aquellas verifican que lo que está, está bien;
    estas verifican que **el universo está entero y una sola vez**.
    """
    ids = [f.brand_id for f in fichas]
    if len(ids) != len(set(ids)):
        repes = sorted({i for i in ids if ids.count(i) > 1})
        raise ErrorVisibilidad(f"marcas repetidas en el ranking: {repes}")
    if set(ids) != universo:
        faltan = sorted(universo - set(ids))
        sobran = sorted(set(ids) - universo)
        raise ErrorVisibilidad(
            f"el ranking no cubre el universo — faltan {faltan[:5]}, "
            f"sobran {sobran[:5]}")
    por_cat: dict[str, list[FichaMarca]] = {}
    for f in fichas:
        por_cat.setdefault(f.category_id, []).append(f)
    for cat, fs in por_cat.items():
        for f in fs:
            if not 0.0 < f.percentil_en_categoria < 100.0:
                raise ErrorVisibilidad(
                    f"{f.brand_id}: percentil {f.percentil_en_categoria} "
                    f"fuera del intervalo abierto (0,100)")
            for otro in f.empatada_con:
                par = next((x for x in fs if x.brand_id == otro), None)
                if par is None:
                    raise ErrorVisibilidad(
                        f"{f.brand_id} empatada con {otro}, que no está en "
                        f"su categoría {cat}")
                if f.posicion_categoria != par.posicion_categoria:
                    raise ErrorVisibilidad(
                        f"{f.brand_id} y {otro} se declaran empatadas pero "
                        f"tienen posiciones {f.posicion_categoria} y "
                        f"{par.posicion_categoria}")
