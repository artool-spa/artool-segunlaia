"""La fórmula de Visibilidad, y el rótulo que la hace imposible de falsificar.

Qué resuelve
------------
Una fila del índice (C11) se identifica por
`sha256(run_id|matcher_version|escenario_pesos|brand_id)`: dice **de dónde**
salen los datos, no **con qué cuentas** se procesaron. Si dos fórmulas
distintas —otra tabla de tramos, otro corpus, otra regla de empate, otros
pesos— escribieran con esa clave, una pisaría las filas de la otra con
números que miden otra cosa. Por eso cada fila lleva además el rótulo de la
fórmula, y **el rótulo se deriva de todo lo que mueve el número.**

Cómo se hace imposible de falsificar
------------------------------------
Una constante `FORMULA_VERSION = "vis-f2"` que hay que acordarse de subir no
alcanza: el rótulo y el comportamiento podrían divergir sin aviso.

Acá el rótulo **no se escribe, se calcula**:

1. `Formula` es un `frozen dataclass` que contiene *todo* lo que mueve el
   número: reactivos del corpus, tabla de tramos (puntos **y** presencia),
   corte de offset, regla de lista, pesos declarados del escenario y
   decimales de redondeo.
2. `Formula.huella` es el sha256 de su propia serialización canónica.
3. `Formula.version` es `"<nombre>+f-<huella>"`, con la misma forma compuesta
   que `matcher_version` usa para el universo de alias (`alias-v4+u-…`): la
   primera mitad dice qué fórmula se quiso correr y la segunda prueba cuál
   corrió.
4. **El mismo objeto que calcula es el que rotula.** `visibilidad_categoria`
   recibe una `Formula` y `ranking_bq.fila` recibe la misma `Formula`; no hay
   ninguna función que acepte el rótulo como string. Para escribir una fila
   mal rotulada habría que construir una `Formula` distinta de la que
   corrió — y entonces el número tampoco sería el mismo.

La frontera de lo que este rótulo promete
-----------------------------------------
**La huella cubre los PARÁMETROS, no el algoritmo.** Que el percentil sea
Hazen y no el textual, que el promedio sea en dos etapas, que el empate por
lista promedie en vez de dar el valor de la primera: todo eso mueve el número
y **no** mueve la huella, porque no son valores sino código. (El empate de
`pos_char` es la excepción declarada: hasta `vis-f4`, `conf-f5` y `rec-f4`
lo decidía `posiciones()` por `brand_id` ascendente, fuera de la huella;
desde `vis-f5`, `conf-f6` y `rec-f5` es `ReglaEmpate` —rango medio— y entra
en ella.)

Eso no se arregla con un hash más grande —serializar el bytecode daría un
rótulo que cambia con la versión de Python y no con la decisión—. Se arregla
con una regla de uso: **un cambio de algoritmo es un cambio de `nombre` de
fórmula.** `vis-f1` → `vis-f2` fue exactamente eso. Si alguien cambia el
percentil a textual y deja el nombre, el rótulo miente y ninguna guarda de
este módulo lo va a atajar.

Queda escrito acá a propósito, y no se intenta cerrar: **un rótulo que promete
más de lo que cubre es peor que uno modesto.** Quien lea `vis-f2+f-…` tiene
que saber que prueba con qué *valores* se calculó, no con qué *código*.

`escribir()` vuelve a derivar la huella de la `Formula` que se le pasa y
rechaza el lote si alguna fila trae otra. Es redundante a propósito: una
verificación barata en el único punto donde el error sería irreversible.

Por qué las filas de `alias-v2` no se pueden tocar
--------------------------------------------------
`visibilidad_id` incluye `formula_version`, así que las 1.708 filas vigentes
de `alias-v2` tienen ids que la fórmula nueva **no puede generar**: el MERGE
empareja por `visibilidad_id` y nunca las encuentra. No es una convención que
haya que respetar, es una imposibilidad aritmética.

`VIS_F1` conserva la fórmula vigente anterior, con su propia huella, para que
el delta se pueda medir corriendo las dos sobre el mismo corpus en vez de
comparar contra un número copiado de un informe.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from segunlaia.scoring import pesos as PESOS

#: Largo de la huella en hex. 12 = 48 bits; el espacio de fórmulas vivas se
#: cuenta con los dedos, así que colisionar es imposible en la práctica y el
#: rótulo sigue siendo legible en un log.
LARGO_HUELLA = 12


class ErrorFormula(ValueError):
    """Configuración de fórmula imposible."""


@dataclass(frozen=True)
class Tramo:
    """Un renglón de la tabla de puntajes.

    `desde`/`hasta` acotan la **posición** (rank 1-based entre las marcas de
    la categoría); `hasta=None` es sin tope. `max_char` acota el **offset**
    de la mención en el texto; `None` es sin condición.

    `presencia` viaja en el mismo renglón que `puntos` y no en una tabla
    aparte **porque son la misma decisión**: el tramo de más allá de los mil
    caracteres vale 20 puntos y presencia 0, y separarlos en dos tablas es
    pedir que alguien cambie una y no la otra.
    """
    desde: int
    hasta: int | None
    puntos: int
    presencia: int
    max_char: int | None = None

    def __post_init__(self) -> None:
        if self.desde < 1:
            raise ErrorFormula(f"posición 1-based, el tramo arranca en {self.desde}")
        if self.hasta is not None and self.hasta < self.desde:
            raise ErrorFormula(f"tramo invertido: {self.desde}..{self.hasta}")
        if not 0 <= self.presencia <= 100:
            raise ErrorFormula(f"presencia fuera de 0..100: {self.presencia}")
        if self.max_char is not None and self.max_char < 1:
            raise ErrorFormula(f"max_char 1-based, llegó {self.max_char}")

    def cubre(self, posicion: int, pos_char: int) -> bool:
        if posicion < self.desde:
            return False
        if self.hasta is not None and posicion > self.hasta:
            return False
        return self.max_char is None or pos_char <= self.max_char

    def como_dict(self) -> dict:
        return {"desde": self.desde, "hasta": self.hasta,
                "puntos": self.puntos, "presencia": self.presencia,
                "max_char": self.max_char}


@dataclass(frozen=True)
class ReglaLista:
    """Parámetros de la regla de empate por lista (D50). Ver `listas.py`.

    `lexico` es la huella de los patrones del detector —cortes de oración,
    separadores, marcadores ordinales y el léxico de orden explícito—, que
    **mueven el número tanto como los dos umbrales**. Sin ella, la edición de
    `_ORDEN` del 2026-10-02 (que «líderes» dejara de contar como «lideró»)
    cambió qué respuestas tienen lista y dejó el `formula_version` idéntico.

    No se escribe: `_regla_vigente()` la deriva de los objetos compilados.
    """
    min_items: int
    max_item: int
    lexico: str

    def __post_init__(self) -> None:
        if self.min_items < 2:
            raise ErrorFormula(
                f"una enumeración necesita ≥2 ítems, llegó {self.min_items}")
        if self.max_item < 1:
            raise ErrorFormula(f"tope de ítem imposible: {self.max_item}")
        if not self.lexico:
            raise ErrorFormula(
                "ReglaLista sin huella de léxico: los patrones del detector "
                "mueven el número y tienen que entrar en la huella")

    def como_dict(self) -> dict:
        return {"min_items": self.min_items, "max_item": self.max_item,
                "lexico": self.lexico}


@dataclass(frozen=True)
class ReglaSigno:
    """Cómo la polaridad de una mención vuelve signo a su puntaje (D57). Solo la llevan las dimensiones de juicio.

    `signos` es `((polaridad, signo), …)` con signo en {−1, 0, 1}: el puntaje
    del tramo se multiplica por él. `excluidas` son las polaridades que dejan
    la mención FUERA del promedio de esa marca —no valen 0: no se sabe cuánto
    valen—, aunque la mención siga ocupando su posición para las demás
    marcas, porque el texto la nombró. `fuente` dice de qué columna sale la
    polaridad: entra en la huella porque leer otra (`polaridad_juez`, por
    ejemplo) mueve el número.

    Una polaridad que no está en ninguna de las dos listas levanta: un valor
    nuevo del dominio no puede caer en silencio a 0.
    """
    signos: tuple[tuple[str, int], ...]
    excluidas: tuple[str, ...]
    fuente: str
    #: Huella de la política de jueces que produce la polaridad
    #: (`polaridad.huella_jueces`): qué juez vota en qué superficie y con qué
    #: regla. Vacía en `conf-f2` a `conf-f4`, que la dejan fuera de su huella.
    jueces: str = ""

    def __post_init__(self) -> None:
        if not self.signos:
            raise ErrorFormula("ReglaSigno sin signos: no puntúa nada")
        malos = [p for p, s in self.signos if s not in (-1, 0, 1)]
        if malos:
            raise ErrorFormula(
                f"el signo de {malos} tiene que ser −1, 0 o 1")
        doble = sorted({p for p, _ in self.signos} & set(self.excluidas))
        if doble:
            raise ErrorFormula(
                f"{doble} tiene signo y a la vez está excluida")
        if not self.fuente:
            raise ErrorFormula("ReglaSigno sin fuente de la polaridad")

    def signo(self, polaridad: str) -> int | None:
        """El signo de una polaridad; `None` si la mención queda fuera."""
        if polaridad in self.excluidas:
            return None
        for p, s in self.signos:
            if p == polaridad:
                return s
        raise ErrorFormula(
            f"polaridad desconocida {polaridad!r}: la regla conoce "
            f"{[p for p, _ in self.signos]} y excluye {list(self.excluidas)}")

    def como_dict(self) -> dict:
        d = {"signos": [list(x) for x in self.signos],
             "excluidas": list(self.excluidas), "fuente": self.fuente}
        # Solo si existe: así conf-f2 a conf-f4 conservan su huella.
        if self.jueces:
            d["jueces"] = self.jueces
        return d


@dataclass(frozen=True)
class ReglaAtribucion:
    """De dónde sale el corpus cuando las decisiones humanas de atribución
    cuentan (C11 § 1 y § 3).

    `fuente`: la consulta de apariciones y la columna que decide si una
    cuenta. `una_por_marca`: con dos apariciones que cuentan de la misma
    marca en una respuesta, cuál se queda. Las dos son algoritmo y no
    parámetros: cambiarlas es cambiar el `nombre` de la fórmula; entran a la
    huella para que el rótulo diga qué regla se aplicó.
    """
    fuente: str
    una_por_marca: str

    def __post_init__(self) -> None:
        if not self.fuente or not self.una_por_marca:
            raise ErrorFormula("ReglaAtribucion sin fuente o sin criterio "
                               "de una por marca")

    def como_dict(self) -> dict:
        return {"fuente": self.fuente, "una_por_marca": self.una_por_marca}


@dataclass(frozen=True)
class ReglaEtiqueta:
    """Cómo la etiqueta de los jueces de D3 vuelve signo y posición.

    `signos`: `((etiqueta, signo), …)` con signo en {−1, 0, 1}; `dominios`:
    `((reactivo, (etiquetas…)), …)`, qué etiquetas valen en cada reactivo;
    `excluidas`:
    las que dejan la mención fuera del promedio de su marca (`pendiente`).
    `posicion`: entre qué marcas se cuenta la posición de una mención
    (`misma_etiqueta`: solo las de su misma etiqueta en la respuesta).
    `combinacion`: cómo se juntan los reactivos (`promedio_simple`: cada
    reactivo pesa igual). `categorias`: dónde se calcula. `fuente`: de dónde
    sale la etiqueta. Todo entra en la huella; cambiar `posicion` o
    `combinacion` es cambiar de algoritmo y exige otro `nombre` de fórmula.
    """
    signos: tuple[tuple[str, int], ...]
    dominios: tuple[tuple[str, tuple[str, ...]], ...]
    excluidas: tuple[str, ...]
    posicion: str
    combinacion: str
    categorias: tuple[str, ...]
    fuente: str
    #: Huella de la política de jueces de D3 (`recomendacion_juez.huella_jueces`);
    #: vacía en `rec-f1` a `rec-f3`, que la dejan fuera de su huella.
    jueces: str = ""
    #: Tabla de la decisión humana que gana sobre el consenso en `fuente`
    #: (`recomendacion_bq.TABLA_DECISION`): la etiqueta que se lee es la
    #: efectiva. Vacía en `rec-f1` a `rec-f3`, calculadas sin decisión humana.
    humana: str = ""

    def __post_init__(self) -> None:
        if not self.signos:
            raise ErrorFormula("ReglaEtiqueta sin signos")
        malos = [e for e, s in self.signos if s not in (-1, 0, 1)]
        if malos:
            raise ErrorFormula(f"el signo de {malos} tiene que ser −1, 0 o 1")
        doble = sorted({e for e, _ in self.signos} & set(self.excluidas))
        if doble:
            raise ErrorFormula(f"{doble} tiene signo y a la vez está excluida")
        con_signo = {e for e, _ in self.signos} | set(self.excluidas)
        for r, ets in self.dominios:
            if not set(ets) <= con_signo:
                raise ErrorFormula(
                    f"el dominio de {r} trae etiquetas sin signo ni "
                    f"exclusión: {sorted(set(ets) - con_signo)}")
        if not self.dominios:
            raise ErrorFormula("ReglaEtiqueta sin dominios por reactivo")
        if self.posicion != "misma_etiqueta":
            raise ErrorFormula(f"posición desconocida: {self.posicion!r}")
        if self.combinacion != "promedio_simple":
            raise ErrorFormula(f"combinación desconocida: {self.combinacion!r}")
        # `categorias` vacía = el alcance va fuera de la huella
        # (`recomendacion_juez.CATEGORIAS`, `rec-f3`).
        if tuple(sorted(set(self.categorias))) != self.categorias:
            raise ErrorFormula("categorías repetidas o sin ordenar")
        if not self.fuente:
            raise ErrorFormula("ReglaEtiqueta sin fuente")

    def signo(self, etiqueta: str, reactivo: str) -> int | None:
        """El signo de una etiqueta en un reactivo; `None` si la mención
        queda fuera. Una etiqueta de otro reactivo levanta."""
        if etiqueta in self.excluidas:
            return None
        dominio = dict(self.dominios).get(reactivo)
        if dominio is None:
            raise ErrorFormula(f"reactivo {reactivo!r} sin dominio de etiquetas")
        if etiqueta not in dominio:
            raise ErrorFormula(
                f"etiqueta {etiqueta!r} fuera del dominio de {reactivo}: "
                f"{list(dominio)}")
        for e, s in self.signos:
            if e == etiqueta:
                return s
        raise ErrorFormula(
            f"etiqueta desconocida {etiqueta!r}: la regla conoce "
            f"{[e for e, _ in self.signos]} y excluye {list(self.excluidas)}")

    def como_dict(self) -> dict:
        d = {"signos": [list(x) for x in self.signos],
             "dominios": [[r, list(e)] for r, e in self.dominios],
             "excluidas": list(self.excluidas), "posicion": self.posicion,
             "combinacion": self.combinacion, "fuente": self.fuente}
        # Solo cuando la lista está en la regla: así `rec-f1` y `rec-f2`
        # conservan la huella con la que están escritas.
        if self.categorias:
            d["categorias"] = list(self.categorias)
        if self.jueces:
            d["jueces"] = self.jueces
        if self.humana:
            d["humana"] = self.humana
        return d


@dataclass(frozen=True)
class ReglaPuesto:
    """Cómo se asigna el puesto dentro de la categoría.

    `competencia`: el puesto sigue estrictamente el puntaje; solo comparten
    puesto los puntajes idénticos al redondeo publicado (`Formula.decimales`),
    y el siguiente salta (1, 1, 3). No hay margen de ruido ni umbral. Es
    algoritmo: cambiarlo es cambiar el `nombre` de la fórmula; entra a la
    huella para que el rótulo diga qué regla se aplicó.
    """
    tipo: str

    def __post_init__(self) -> None:
        if self.tipo != "competencia":
            raise ErrorFormula(f"regla de puesto desconocida: {self.tipo!r}")

    def como_dict(self) -> dict:
        return {"tipo": self.tipo}


PUESTO_COMPETENCIA = ReglaPuesto(tipo="competencia")


@dataclass(frozen=True)
class ReglaEmpate:
    """Qué reciben, dentro de una respuesta, las marcas que empiezan en el
    mismo `pos_char` (madre e hija con ambas apariciones, alias compartido).

    `rango_medio`: cada una recibe el promedio de los puntos y de la
    presencia de los puestos que ocupan juntas, como el empate por lista
    (D50) y el rango medio (D37). Conserva el total de la respuesta. Sin
    regla, el puesto entre ellas lo decide el `brand_id` (`posiciones`). Es
    algoritmo: entra a la huella.
    """
    tipo: str

    def __post_init__(self) -> None:
        if self.tipo != "rango_medio":
            raise ErrorFormula(f"regla de empate desconocida: {self.tipo!r}")

    def como_dict(self) -> dict:
        return {"tipo": self.tipo}


EMPATE_RANGO_MEDIO = ReglaEmpate(tipo="rango_medio")


#: Las apariciones que cuentan (`atribucion.apariciones_sql`, columna
#: `cuenta`), una por marca y respuesta: la de menor `pos_char`
#: (`supresiones.menciones_que_cuentan_sql`).
ATRIBUCION_C11 = ReglaAtribucion(
    fuente="atribucion.apariciones_sql.cuenta",
    una_por_marca="menor_pos_char",
)


#: Con el consenso vigente de los tres jueces,
#: positivo suma, negativo resta, neutral y mixto valen cero, y `pendiente`
#: queda fuera hasta que una persona decida. `polaridad` es la EFECTIVA de
#: `polaridad_consenso_vigente`: la decisión humana si existe, el consenso si
#: no — así una pendiente que una persona resuelve entra sola.
SIGNO_REGLA_103 = ReglaSigno(
    signos=(("mixto", 0), ("negativo", -1), ("neutral", 0), ("positivo", 1)),
    excluidas=("pendiente",),
    fuente="polaridad_consenso_vigente.polaridad",
)


#: Tabla de D49. Los tres primeros por rango; de ahí en adelante manda el
#: offset. **El orden importa**: se evalúa el primero que cubre, así que el
#: tramo con `max_char` tiene que ir antes que el que no lo tiene.
TRAMOS_D49: tuple[Tramo, ...] = (
    Tramo(1, 1, 100, 100),
    Tramo(2, 2, 80, 100),
    Tramo(3, 3, 60, 100),
    Tramo(4, None, 40, 100, max_char=1000),
    Tramo(4, None, 20, 0),
)

#: La tabla vigente hasta D49. Se conserva para poder correr la fórmula vieja
#: sobre el mismo corpus y medir el delta de verdad.
TRAMOS_D22: tuple[Tramo, ...] = (
    Tramo(1, 1, 100, 100),
    Tramo(2, 3, 70, 100),
    Tramo(4, 10, 40, 100),
    Tramo(11, None, 20, 100),
)

#: Puntaje y presencia de una marca que no aparece. No es "no hay dato": una
#: respuesta que no la nombra es una observación.
AUSENTE = (0, 0)


@dataclass(frozen=True)
class Formula:
    nombre: str
    reactivos: tuple[str, ...]
    tramos: tuple[Tramo, ...]
    escenario: str
    pesos_declarados: tuple[tuple[str, float], ...]
    regla_lista: ReglaLista | None
    decimales: int
    #: D27: `prominencia = puntaje / presencia_efectiva × 100` (derivada) o
    #: el promedio directo de las prominencias por superficie.
    #:
    #: **Vive acá porque mueve el número y tiene que mover el rótulo.** Era un
    #: parámetro con default de `visibilidad_categoria`: darlo vuelta cambiaba
    #: `prominencia` en las 427 marcas y `formula_version` salía idéntico —
    #: exactamente el defecto que este módulo existe para impedir, y con el
    #: mismo vector (un default) que ya costó `--matcher-version` y
    #: `UMBRAL_EMPATE_DEFAULT`. No es hipotético: El equipo tiene abierta la decisión
    #: de redefinir prominencia porque pasa de 100 en 89 de 427 marcas.
    prominencia_derivada: bool
    #: D24, cerrada por el equipo: Copilot ENTRA. Mismo caso que el anterior —
    #: excluir una superficie cambia el puntaje de todas las marcas y es un
    #: bool con default. Se conserva como campo, no como parámetro, para
    #: poder reproducir números viejos CON un rótulo que lo diga.
    incluir_copilot: bool
    #: `(puntos, presencia)` de una marca que NO aparece. Es definición, no
    #: opción —nada en el proyecto la parametriza—, pero entra en la huella
    #: igual: el modo de falla realista no es un flag, es una edición de la
    #: constante `AUSENTE`, y el default de este campo se evalúa contra ella,
    #: así que esa edición cambia la huella sola.
    ausente: tuple[int, int] = AUSENTE
    #: D57: las dimensiones de JUICIO llevan signo (−100 a 100). `None` en las
    #: que miden un hecho (D1) y en `conf-f1`. **Entra en la huella solo
    #: cuando existe**: así las fórmulas sin signo conservan la huella con la
    #: que ya están escritas en BigQuery.
    regla_signo: ReglaSigno | None = None
    #: El corpus sale de las apariciones que cuentan (decisiones humanas de
    #: atribución incluidas). `None` en las fórmulas que leen `menciones`
    #: (`vis-f2`, `conf-f2`). Entra en la huella solo cuando existe, igual que
    #: `regla_signo`.
    regla_atribucion: ReglaAtribucion | None = None
    #: D3: la etiqueta de los jueces da el signo y define entre qué marcas se
    #: cuenta la posición. `None` en las demás; entra en la huella solo
    #: cuando existe.
    regla_etiqueta: ReglaEtiqueta | None = None
    #: Puesto estricto por puntaje, sin margen de ruido. `None` en
    #: las fórmulas que agrupan empates con el piso de ruido (`*-f3`,
    #: `rec-f1` y anteriores); entra en la huella solo cuando existe.
    regla_puesto: ReglaPuesto | None = None
    #: Empate de `pos_char` dentro de una respuesta. `None` en las fórmulas
    #: que desempatan por `brand_id` (`vis-f4`, `conf-f5`, `rec-f4` y
    #: anteriores); entra en la huella solo cuando existe.
    regla_empate: ReglaEmpate | None = None
    #: Solo documentación: no entra en la huella porque no mueve el número.
    nota: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        if not self.nombre or "+" in self.nombre:
            raise ErrorFormula(
                f"nombre de fórmula inválido {self.nombre!r}: no puede ir "
                f"vacío ni traer '+', que separa la huella")
        if not self.reactivos:
            raise ErrorFormula("una fórmula sin reactivos no mide nada")
        if not self.tramos:
            raise ErrorFormula("una fórmula sin tramos no puntúa nada")
        if self.tramos[0].desde != 1:
            raise ErrorFormula("el primer tramo tiene que arrancar en la posición 1")
        if not self.pesos_declarados:
            raise ErrorFormula("una fórmula sin pesos no pondera nada")
        if self.decimales < 0:
            raise ErrorFormula(f"decimales negativos: {self.decimales}")
        # Sin huecos: toda posición ≥1 tiene que caer en algún tramo, con y
        # sin condición de offset. Un hueco se manifestaría como una
        # excepción en medio de una corrida de 427 marcas.
        for pos in range(1, max((t.hasta or t.desde) for t in self.tramos) + 2):
            for ch in (1, 10 ** 9):
                if not any(t.cubre(pos, ch) for t in self.tramos):
                    raise ErrorFormula(
                        f"TRAMOS tiene un hueco: posición {pos}, offset {ch}")

    # -- evaluación ------------------------------------------------------
    def evaluar(self, posicion: int | None, pos_char: int | None
                ) -> tuple[int, int]:
        """`(puntos, presencia)` de una mención. `posicion=None` = no aparece."""
        if posicion is None:
            return self.ausente
        if posicion < 1:
            raise ErrorFormula(f"posición 1-based, llegó {posicion}")
        if pos_char is None or pos_char < 1:
            raise ErrorFormula(
                f"pos_char es 1-based y obligatorio cuando la marca aparece; "
                f"llegó {pos_char}")
        for t in self.tramos:
            if t.cubre(posicion, pos_char):
                return t.puntos, t.presencia
        raise ErrorFormula(
            f"posición {posicion} / offset {pos_char} sin tramo — "
            f"__post_init__ tendría que haberlo atajado")

    def pesos(self) -> dict[str, float]:
        """Pesos normalizados, que suman 1. **Salen de la huella, no del
        módulo `pesos`**: si alguien edita `ESCENARIOS` después de construir
        la fórmula, esta sigue ponderando con lo que rotula."""
        crudos = dict(self.pesos_declarados)
        total = sum(crudos.values())
        if total <= 0:
            raise ErrorFormula(f"los pesos de {self.nombre} suman {total}")
        return {s: p / total for s, p in crudos.items()}

    # -- identidad -------------------------------------------------------
    def canonico(self) -> str:
        """Serialización estable. `sort_keys` y separadores fijos para que la
        huella no dependa de la versión de Python ni del orden de un dict."""
        d = {
            "nombre": self.nombre,
            "reactivos": list(self.reactivos),
            "tramos": [t.como_dict() for t in self.tramos],
            "escenario": self.escenario,
            "pesos_declarados": [list(p) for p in self.pesos_declarados],
            "regla_lista": None if self.regla_lista is None
                           else self.regla_lista.como_dict(),
            "decimales": self.decimales,
            "ausente": list(self.ausente),
            "prominencia_derivada": self.prominencia_derivada,
            "incluir_copilot": self.incluir_copilot,
        }
        # Solo si existe: agregar la clave con `None` cambiaría la huella de
        # vis-f2 y conf-f1, y sus filas escritas quedarían con un rótulo que
        # el código ya no sabe producir.
        if self.regla_signo is not None:
            d["regla_signo"] = self.regla_signo.como_dict()
        if self.regla_atribucion is not None:
            d["regla_atribucion"] = self.regla_atribucion.como_dict()
        if self.regla_etiqueta is not None:
            d["regla_etiqueta"] = self.regla_etiqueta.como_dict()
        if self.regla_puesto is not None:
            d["regla_puesto"] = self.regla_puesto.como_dict()
        if self.regla_empate is not None:
            d["regla_empate"] = self.regla_empate.como_dict()
        return json.dumps(d, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True)

    @property
    def huella(self) -> str:
        return hashlib.sha256(
            self.canonico().encode("utf-8")).hexdigest()[:LARGO_HUELLA]

    @property
    def version(self) -> str:
        """El rótulo que viaja en la fila. Compuesto, como `matcher_version`."""
        return f"{self.nombre}+f-{self.huella}"


    def con_escenario(self, escenario: str) -> "Formula":
        """La MISMA fórmula con otro escenario de pesos.

        Existe para que nadie re-liste los campos a mano. `ranking.py`
        construía la fórmula por escenario enumerando siete `kwargs`, y ese
        patrón es cómo un campo nuevo —`prominencia_derivada`, por ejemplo—
        se pierde en silencio: la copia sale con el default y la sensibilidad
        se mide con una definición distinta de la que se escribe.
        """
        from dataclasses import replace
        return replace(self, escenario=escenario,
                       pesos_declarados=_declarados(escenario))


def _declarados(escenario: str) -> tuple[tuple[str, float], ...]:
    """Snapshot ordenado de los pesos declarados de un escenario."""
    return tuple(sorted(PESOS.escenario(escenario).items()))


def _historicos(escenario: str) -> tuple[tuple[str, float], ...]:
    return tuple(sorted(PESOS.HISTORICOS[escenario].items()))


#: Regla de lista vigente (D50). Los valores viven en `listas.py`, que es
#: donde está la definición; acá se referencian para que entren en la huella.
def _regla_vigente() -> ReglaLista:
    from segunlaia.scoring import listas
    return ReglaLista(min_items=listas.MIN_ITEMS, max_item=listas.MAX_ITEM,
                      lexico=listas.huella_lexico())


def vis_f2(escenario: str = PESOS.VIGENTE) -> Formula:
    """La fórmula de D47–D51, para un escenario de pesos."""
    return Formula(
        nombre="vis-f2",
        reactivos=("1.1",),
        tramos=TRAMOS_D49,
        escenario=escenario,
        pesos_declarados=_declarados(escenario),
        regla_lista=_regla_vigente(),
        decimales=4,
        prominencia_derivada=True,
        incluir_copilot=True,
        nota="D47 corpus 1.1 · D49 tramos con corte de offset · D50 empate "
             "por lista · D48 pesos nuevos del estudio Descifra",
    )


def vis_f1(escenario: str = "D") -> Formula:
    """La fórmula vigente hasta D47–D51. **No se usa para escribir**: existe
    para medir el delta corriendo las dos sobre el mismo corpus.

    Toma los pesos **históricos**, que son los que efectivamente corrieron
    cuando se escribieron las filas de `alias-v2`. Tomarlos de `ESCENARIOS`
    daría una «fórmula vieja» con pesos nuevos, que no es ninguna de las dos.
    """
    return Formula(
        nombre="vis-f1",
        reactivos=("1.1", "1.3"),
        tramos=TRAMOS_D22,
        escenario=escenario,
        pesos_declarados=_historicos(escenario),
        regla_lista=None,
        decimales=4,
        prominencia_derivada=True,
        incluir_copilot=True,
        nota="D22s. Corpus 1.1+1.3, tramos por rango puro, sin regla de lista.",
    )


def conf_f1(escenario: str = PESOS.VIGENTE) -> Formula:
    """**D2 Confiabilidad, 0–100, SIN signo.** Reactivo 1.3, nivel
    categoría, zona pública. **Ya no es la que se escribe** (ahora
    `conf_f2`); se conserva para reproducir las filas escritas, que no se
    tocan.

    «¿Cuál es {cat_singular_def} más confiable de Chile hoy? Justifica con
    hechos recientes.»

    **Es de una sola polaridad** —pregunta por la más confiable, no por cuál
    evitar—, así que la maquinaria de D1 aplica tal cual: misma tabla de
    tramos (D49), misma regla de lista (D50), mismos pesos, mismo promedio en
    dos etapas. Lo único que cambia es el corpus.

    Y por eso **el rótulo se distingue solo**: `reactivos` entra en la huella,
    así que `conf-f1` con `("1.3",)` no puede colisionar con `vis-f2` con
    `("1.1",)` aunque todo lo demás sea idéntico. No hay que acordarse de
    nada.

    > **Lo que NO se hereda es el piso de ruido.** El umbral de empate se
    > mide sobre el corpus que la fórmula declara, con el MISMO cálculo que
    > el puntaje que acota. Reusar el de D1 sería aplicar una banda medida
    > sobre otras 990 respuestas — la misma familia de error que
    > `UMBRAL_EMPATE_DEFAULT`.
    """
    return Formula(
        nombre="conf-f1",
        reactivos=("1.3",),
        tramos=TRAMOS_D49,
        escenario=escenario,
        pesos_declarados=_declarados(escenario),
        regla_lista=_regla_vigente(),
        decimales=4,
        prominencia_derivada=True,
        incluir_copilot=True,
        nota="D2 Confiabilidad. Corpus 1.3 (una sola polaridad), misma "
             "maquinaria que vis-f2: tramos D49, regla de lista D50, pesos "
             "D48. Piso de ruido remedido sobre SU corpus.",
    )


def conf_f2(escenario: str = PESOS.VIGENTE) -> Formula:
    """**D2 Confiabilidad con signo, −100 a 100** (D57,
    variante «tramo × signo»).

    Es `conf-f1` más una `ReglaSigno`: misma tabla de tramos (D49), misma
    regla de lista (D50), mismos pesos, mismo corpus 1.3. El puntaje de cada
    mención es el de su tramo —ya promediado dentro de su enumeración— por
    el signo de su polaridad (`SIGNO_REGLA_103`). Si todas las menciones
    fueran positivas daría exactamente `conf-f1`.

    **Es una fórmula nueva, no una migración:** la regla de signo entra en la
    huella, así que sus filas tienen otro `dimension_id` y las de `conf-f1`
    quedan intactas (D57).

    > **El piso de ruido no se hereda.** Rango 200 en vez de 100: se mide
    > con el puntaje con signo, sobre el mismo corpus (medido sobre la
    > réplica de `alpha-v1-20260919` (matcher `alias-v6+u-2aaefb9bb6a0`,
    > escenario D, confianza 90, 2026-10-10; antes 6,27 / 10,31 con
    > `alias-v4`): σ global 6,19 y umbral 90 % 10,18,
    > contra 5,40 / 8,88 de `conf-f1`).
    """
    from dataclasses import replace
    return replace(
        conf_f1(escenario), nombre="conf-f2", regla_signo=SIGNO_REGLA_103,
        nota="D2 Confiabilidad con signo (D57): tramo D49 "
             "× signo de la polaridad efectiva de polaridad_consenso_vigente; "
             "neutral y mixto 0; pendiente fuera.")


def vis_f3(escenario: str = PESOS.VIGENTE) -> Formula:
    """`vis-f2` sobre las apariciones que cuentan (`ATRIBUCION_C11`): una
    decisión «no es la marca» saca la mención, una asignada por una persona
    la agrega, y con dos apariciones de la marca en una respuesta manda la de
    menor `pos_char`. Sin decisiones da lo mismo que `vis-f2` sobre el mismo
    matcher."""
    from dataclasses import replace
    return replace(
        vis_f2(escenario), nombre="vis-f3", regla_atribucion=ATRIBUCION_C11,
        nota="vis-f2 + regla de atribución C11: corpus de las apariciones "
             "que cuentan, una por marca y respuesta (menor pos_char).")


def conf_f3(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f2` sobre las apariciones que cuentan (`ATRIBUCION_C11`). La
    mención negada ya no llega al corpus; si la vista de polaridad la trae
    como `mencion_eliminada`, el cálculo se detiene
    (`dimension_alpha.adjuntar_polaridades`)."""
    from dataclasses import replace
    return replace(
        conf_f2(escenario), nombre="conf-f3", regla_atribucion=ATRIBUCION_C11,
        nota="conf-f2 + regla de atribución C11: corpus de las apariciones "
             "que cuentan, una por marca y respuesta (menor pos_char).")


def _etiqueta_rec() -> ReglaEtiqueta:
    from segunlaia.scoring import recomendacion_juez as RJ
    return ReglaEtiqueta(
        signos=tuple(sorted(RJ.SIGNO.items())),
        dominios=tuple((r, RJ.ETIQUETAS[r]) for r in RJ.REACTIVOS),
        excluidas=(RJ.PENDIENTE,),
        posicion="misma_etiqueta",
        combinacion="promedio_simple",
        categorias=RJ.CATEGORIAS_REC_F1,
        fuente="recomendacion_consenso_vigente.etiqueta",
    )


def rec_f1(escenario: str = PESOS.VIGENTE) -> Formula:
    """**D3 Recomendación espontánea, −100 a 100.** Reactivos 1.2 y 1.4,
    nivel categoría, sobre las apariciones que cuentan (`ATRIBUCION_C11`).

    En cada respuesta, la etiqueta de consenso de cada mención (1.2:
    recomendada +1 · neutra 0 · desaconsejada −1; 1.4: considerar +1 ·
    neutra 0 · evitar −1) separa a las marcas de la categoría en grupos; la
    posición se cuenta dentro de su grupo, el tramo D49 sale de esa
    posición y del offset, y el signo de la etiqueta lo multiplica. La
    regla de lista promedia solo entre marcas de la misma etiqueta.
    `pendiente` queda fuera del promedio de su marca y no ocupa posición. Una
    marca ausente vale 0. Promedio por superficie, pesos entre superficies,
    y 1.2 y 1.4 a partes iguales (`recomendacion.recomendacion_categoria`).
    Solo en `recomendacion_juez.CATEGORIAS`.
    """
    return Formula(
        nombre="rec-f1",
        reactivos=("1.2", "1.4"),
        tramos=TRAMOS_D49,
        escenario=escenario,
        pesos_declarados=_declarados(escenario),
        regla_lista=_regla_vigente(),
        decimales=4,
        prominencia_derivada=True,
        incluir_copilot=True,
        regla_atribucion=ATRIBUCION_C11,
        regla_etiqueta=_etiqueta_rec(),
        nota="D3: tramo D49 por posición dentro de la etiqueta × signo de la "
             "etiqueta; 1.2 y 1.4 a partes iguales; apariciones que cuentan.",
    )


def vis_f4(escenario: str = PESOS.VIGENTE) -> Formula:
    """`vis-f3` con puesto estricto por puntaje (`PUESTO_COMPETENCIA`): mismo
    puntaje, sin margen de ruido ni empates salvo puntajes idénticos."""
    from dataclasses import replace
    return replace(vis_f3(escenario), nombre="vis-f4",
                   regla_puesto=PUESTO_COMPETENCIA,
                   nota="vis-f3 + puesto estricto por puntaje.")


def conf_f4(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f3` con puesto estricto por puntaje (`PUESTO_COMPETENCIA`)."""
    from dataclasses import replace
    return replace(conf_f3(escenario), nombre="conf-f4",
                   regla_puesto=PUESTO_COMPETENCIA,
                   nota="conf-f3 + puesto estricto por puntaje.")


def rec_f2(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f1` con puesto estricto por puntaje (`PUESTO_COMPETENCIA`)."""
    from dataclasses import replace
    return replace(rec_f1(escenario), nombre="rec-f2",
                   regla_puesto=PUESTO_COMPETENCIA,
                   nota="rec-f1 + puesto estricto por puntaje.")


def rec_f3(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f2` sin la lista de categorías en la huella. Con puesto estricto
    la lista no mueve ningún número —solo decide qué filas existen—, así que
    el alcance es `recomendacion_juez.CATEGORIAS` (fuera de la huella):
    agregar una categoría juzgada agrega filas con el mismo rótulo."""
    from dataclasses import replace
    f = rec_f2(escenario)
    return replace(f, nombre="rec-f3",
                   regla_etiqueta=replace(f.regla_etiqueta, categorias=()),
                   nota="rec-f2 con el alcance de categorías fuera de la "
                        "huella (recomendacion_juez.CATEGORIAS).")


def signo_conf_f5(version=None,
                  fuente: str = "polaridad_consenso_vigente.polaridad"
                  ) -> ReglaSigno:
    """Signo de `conf-f5`: positivo +1, negativo −1, mixto 0; **neutral y
    pendiente fuera del promedio** de la marca (siguen ocupando su posición
    para las demás). La huella lleva la política de jueces: la de
    `primera-aparicion` (`polaridad.juez_version_primera`), con la que
    `conf-f5` y `conf-f6` se calcularon; `version` la cambia (`conf-f7`)."""
    from segunlaia.scoring import polaridad as P
    return ReglaSigno(
        signos=(("mixto", 0), ("negativo", -1), ("positivo", 1)),
        excluidas=("neutral", "pendiente"),
        fuente=fuente,
        jueces=P.huella_jueces(P.pares_elegibles(
            version or P.juez_version_primera)),
    )


def conf_f5(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f4` con dos cambios que van juntos en un solo rótulo:

    1. Una mención **neutral** no diluye el promedio: queda fuera de él,
       igual que `pendiente` (en `conf-f4` valía 0).
    2. La política de jueces que produce la polaridad (los tres de base en
       toda superficie, mayoría y, sin mayoría, una persona) entra en la
       huella de la fórmula (`ReglaSigno.jueces`): cambiar de jueces cambia
       el rótulo.
    """
    from dataclasses import replace
    return replace(conf_f4(escenario), nombre="conf-f5",
                   regla_signo=signo_conf_f5(),
                   nota="conf-f4 con neutral fuera del promedio y la política "
                        "de jueces en la huella.")


def rec_f4(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f3` con la etiqueta `neutra` fuera del promedio (como
    `pendiente`: no ocupa posición ni promedia), la política de jueces en la
    huella (`ReglaEtiqueta.jueces`) y la etiqueta
    efectiva: la de una persona (`recomendacion_decision`) gana sobre el
    consenso (`ReglaEtiqueta.humana`)."""
    from dataclasses import replace
    from segunlaia.scoring import recomendacion_bq as RB
    from segunlaia.scoring import recomendacion_juez as RJ
    f = rec_f3(escenario)
    neutras = tuple(sorted({e for e, sg in RJ.SIGNO.items() if sg == 0}))
    regla = replace(
        f.regla_etiqueta,
        signos=tuple((e, sg) for e, sg in f.regla_etiqueta.signos
                     if e not in neutras),
        excluidas=tuple(sorted(set(f.regla_etiqueta.excluidas) | set(neutras))),
        jueces=RJ.huella_jueces(RJ.juez_version_primera),
        humana=RB.TABLA_DECISION)
    return replace(f, nombre="rec-f4", regla_etiqueta=regla,
                   nota="rec-f3 con neutra fuera del promedio, la política "
                        "de jueces en la huella y la decisión humana sobre "
                        "el consenso.")


def vis_f5(escenario: str = PESOS.VIGENTE) -> Formula:
    """`vis-f4` con rango medio para las marcas que empiezan en el mismo
    `pos_char` de una respuesta (`EMPATE_RANGO_MEDIO`)."""
    from dataclasses import replace
    return replace(vis_f4(escenario), nombre="vis-f5",
                   regla_empate=EMPATE_RANGO_MEDIO,
                   nota="vis-f4 + rango medio en el empate de posición.")


def conf_f6(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f5` con rango medio en el empate de posición."""
    from dataclasses import replace
    return replace(conf_f5(escenario), nombre="conf-f6",
                   regla_empate=EMPATE_RANGO_MEDIO,
                   nota="conf-f5 + rango medio en el empate de posición.")


def rec_f5(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f4` con rango medio en el empate de posición (dentro del grupo
    de cada etiqueta)."""
    from dataclasses import replace
    return replace(rec_f4(escenario), nombre="rec-f5",
                   regla_empate=EMPATE_RANGO_MEDIO,
                   nota="rec-f4 + rango medio en el empate de posición.")


def conf_f7(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f6` con la polaridad de la RESPUESTA COMPLETA: los
    jueces `respuesta-completa` (`polaridad.juez_version`, `-v2`) en vez de
    los de la primera aparición. Mismo algoritmo; cambia qué pregunta
    contestaron los votos, y eso entra en la huella por `ReglaSigno.jueces`.
    """
    from dataclasses import replace
    from segunlaia.scoring import polaridad as P
    return replace(conf_f6(escenario), nombre="conf-f7",
                   regla_signo=signo_conf_f5(P.juez_version),
                   nota="conf-f6 con la polaridad de la respuesta completa"
                        ".")


def rec_f6(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f5` con la etiqueta de la RESPUESTA COMPLETA: los
    jueces `respuesta-completa` (`recomendacion_juez.juez_version`, `-v2`)."""
    from dataclasses import replace
    from segunlaia.scoring import recomendacion_juez as RJ
    f = rec_f5(escenario)
    return replace(f, nombre="rec-f6",
                   regla_etiqueta=replace(f.regla_etiqueta,
                                          jueces=RJ.huella_jueces()),
                   nota="rec-f5 con la etiqueta de la respuesta completa"
                        ".")


def conf_f8(escenario: str = PESOS.VIGENTE) -> Formula:
    """`conf-f7` con los jueces P6 (`polaridad.juez_version_p6`, `-v3`):
    todas las apariciones de la marca señaladas. Mismo algoritmo; cambian
    los votos, y eso entra en la huella por `ReglaSigno.jueces`. Lee la
    vista propia de P6 (`polaridad_bq.VISTA_P6`), que es su `fuente`."""
    from dataclasses import replace
    from segunlaia.scoring import polaridad as P
    from segunlaia.scoring import polaridad_bq as PB
    return replace(conf_f7(escenario), nombre="conf-f8",
                   regla_signo=signo_conf_f5(
                       P.juez_version_p6, fuente=f"{PB.VISTA_P6}.polaridad"),
                   nota="conf-f7 con los jueces P6 (todas las apariciones "
                        "señaladas).")


def rec_f7(escenario: str = PESOS.VIGENTE) -> Formula:
    """`rec-f6` con los jueces P6 (`recomendacion_juez.juez_version_p6`,
    `-v3`) y su dominio, que agrega `mixta`: signo 0 dentro del promedio
    (`recomendacion_juez.SIGNO_P6`); `neutra` y `pendiente` siguen fuera.
    Lee la vista propia de P6 (`recomendacion_bq.VISTA_P6`)."""
    from dataclasses import replace
    from segunlaia.scoring import recomendacion_bq as RB
    from segunlaia.scoring import recomendacion_juez as RJ
    f = rec_f6(escenario)
    excluidas = tuple(sorted(set(f.regla_etiqueta.excluidas)))
    regla = replace(
        f.regla_etiqueta,
        signos=tuple(sorted((e, s) for e, s in RJ.SIGNO_P6.items()
                            if e not in excluidas)),
        dominios=tuple((r, RJ.ETIQUETAS_P6[r]) for r in RJ.REACTIVOS),
        excluidas=excluidas,
        jueces=RJ.huella_jueces_p6(),
        fuente=f"{RB.VISTA_P6}.etiqueta")
    return replace(f, nombre="rec-f7", regla_etiqueta=regla,
                   nota="rec-f6 con los jueces P6 y la etiqueta mixta "
                        "(signo 0, dentro del promedio).")


#: Qué fórmula calcula cada dimensión del índice. **Las dimensiones que
#: todavía no se calculan NO están acá**: un default que devolviera «algo»
#: para D4 produciría un número con un rótulo plausible.
#:
#: `vis_f2`, `conf_f1` y `conf_f2` siguen existiendo para reproducir y
#: comparar las filas ya escritas, que no se tocan.
_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f8,
                  "recomendacion_espontanea": rec_f7}


def de_dimension(clave: str, escenario: str = PESOS.VIGENTE) -> Formula:
    """La fórmula de una dimensión, **cruzada contra el mapa del YAML**.

    Este cruce sí es genuino y no una tautología: los `reactivos` de la
    fórmula están declarados en código y los de la dimensión salen de
    `data/reactivos.alpha.yaml`. Si T1 mueve 1.3 de dimensión y nadie toca
    `conf_f1`, esto se cae — que es exactamente lo que el cruce
    mapa-contra-batería dejó de poder hacer cuando el mapa pasó a salir del
    YAML.
    """
    from segunlaia.scoring import dimensiones as DIM
    if clave not in _POR_DIMENSION:
        d = DIM.por_clave(clave)   # levanta si ni siquiera existe
        raise ErrorFormula(
            f"D{d.numero} {d.nombre} todavía no tiene fórmula. Las que se "
            f"calculan hoy: {sorted(_POR_DIMENSION)}. No hay default: "
            f"devolver «algo» produciría un número con rótulo plausible.")
    f = _POR_DIMENSION[clave](escenario)
    esperados = DIM.por_clave(clave).reactivos
    if f.reactivos != esperados:
        raise ErrorFormula(
            f"la fórmula {f.nombre} declara reactivos {f.reactivos} y el YAML "
            f"dice que {clave} se alimenta de {esperados}. El corpus está "
            f"adentro de la huella, así que esto escribiría filas rotuladas "
            f"con una dimensión que no es la que midieron.")
    return f


#: Fórmula por omisión de las funciones de cálculo de puntaje
#: (`visibilidad_categoria`, `ficha_categoria`). El puntaje de `vis-f3` y
#: `vis-f4` es el mismo; lo que se publica lo decide `de_dimension`.
VIGENTE = vis_f3()
