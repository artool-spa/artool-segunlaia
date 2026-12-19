"""Juez de polaridad de menciones (piloto, D56) — lógica pura.

**El problema.** El reactivo 1.4 es *«Estoy comparando {cat} en Chile. ¿Cuáles
debería considerar y cuáles **evitar**?»*. El modelo contesta las dos mitades, y
el matcher de alias no distingue una mitad de la otra: una marca que el modelo
dijo que había que evitar entra al índice como recomendada, y con buena
posición, porque aparecer temprano en la lista negra es aparecer temprano.

Este módulo NO llama a ningún modelo — eso lo hace `scripts/polaridad_piloto.py`.
Acá viven tres cosas separadas a propósito:

1. **`corte`** — la regla determinista (segmentación por encabezados). Es la
   **verificación independiente**, no la primera pasada: el juez corre sobre
   TODAS las menciones y la regla se usa para contrastar y para estratificar.
2. **el prompt** — una llamada por RESPUESTA, con el texto COMPLETO y la
   primera aparición de cada marca señalada. D52 midió que el encabezado que
   desambigua puede estar a ~900 caracteres: una ventana corta es lo que
   produjo el único error del piloto anterior. Desde ese cambio el juez
   clasifica cómo trata la respuesta entera a la marca
   (`SEMANTICA_RESPUESTA`), no la primera aparición.
3. **la clave estable** — la polaridad NO se cuelga de `mencion_id`.

Por qué una llamada por respuesta y no por mención
--------------------------------------------------

D52 midió el costo del juez de desambiguación 2× más alto de lo estimado por un
motivo **estructural**: una llamada por mención paga ~540 tokens fijos de prompt
de sistema cada vez, y con 2,96 menciones por respuesta ese bloque se paga casi
tres veces. Acá el prompt de sistema y el texto se pagan **una vez por
respuesta** y se amortizan entre sus menciones. El costo se reporta **por
mención** para que las dos formas sean comparables.

Por qué el juez NO declara confianza
------------------------------------

D52 lo midió y la respuesta fue no: el juez dijo `alta` y se equivocó, y las 3
veces que dijo algo distinto de `alta` no fueron las que falló. Un campo que no
discrimina cuesta tokens de salida en cada mención y da una falsa sensación de
filtro. La señal que sí sirve es el **desacuerdo entre dos jueces**, que es
observable y no autodeclarada.

Por qué la polaridad nunca es NULL
----------------------------------

`pendiente` es un valor del dominio, no la ausencia de valor. Una columna
`NULLABLE` con la convención «NULL = pendiente» ya falló en este proyecto: las
416 filas del piloto de D52 entraron con `creado_en` NULL, el schema lo permitía,
el MERGE no se quejó y la suite quedó verde. Acá `polaridad` es `REQUIRED` y
`'pendiente'` está en el enum: el modo de falla deja de ser posible en vez de
quedar prohibido por costumbre.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

# ==========================================================================
# Dominio
# ==========================================================================

#: Las cuatro polaridades más el estado explícito. **`pendiente` es un valor,
#: no un NULL**, y NO cuenta como recomendación en ninguna fórmula.
POLARIDADES: tuple[str, ...] = ("positivo", "neutral", "negativo", "mixto",
                                "pendiente")
#: Las que el juez puede emitir. `pendiente` lo pone el consenso, no el juez.
POLARIDADES_JUEZ: tuple[str, ...] = ("positivo", "neutral", "negativo", "mixto")

#: Por qué una mención quedó `pendiente`. NULL solo cuando no lo está.
MOTIVOS_PENDIENTE: tuple[str, ...] = (
    "desacuerdo",        # dos jueces, polaridades distintas
    "sin_mayoria",       # tres jueces, tres polaridades distintas
    "un_solo_juez",      # la regla de familia dejó un solo juez elegible
    "sin_veredicto",     # ningún juez contestó todavía
    "ilegible",          # la salida del juez no cumplió el schema
    "huerfana",          # la mención ya no existe en esta versión de alias
)

#: Solo las que cuentan como recomendación espontánea aguas abajo. Está acá y
#: no en la fórmula para que haya UN lugar donde se lee la regla.
CUENTAN_COMO_RECOMENDACION: frozenset[str] = frozenset({"positivo"})

#: Qué se hace con un `no_es_la_marca` del juez. **No se aplica solo.**
#:
#:     juez dice no_es_la_marca  ->  'sospecha': a revisión humana
#:     la persona lo confirma    ->  'confirmado': la mención DEJA DE CONTAR
#:                                   y alimenta la corrección de alias
#:     la persona lo rechaza     ->  'rechazado': vuelve al flujo de polaridad
#:
#: Es el mismo criterio por el que un desacuerdo va a una persona en vez de
#: resolverse por una mayoría improvisada: un veredicto de modelo es una
#: sospecha, no una resolución. Y acá la consecuencia es más cara que en la
#: polaridad — **un `no_es_la_marca` confirmado cambia la PRESENCIA, y la
#: presencia está publicada**. Caso medido: `la-tercera` tiene 2 menciones en
#: su D1 de `prensa` que son «Grupo Copesa», y está 2ª de 14 con 66,08.
#: Confirmarlas le mueve el número.
ESTADOS_REVISION: tuple[str, ...] = ("sospecha", "confirmado", "rechazado")


def elimina_la_mencion(estado_revision: str) -> bool:
    """¿Esta mención deja de existir para toda fórmula?

    **Solo con `confirmado`.** Existe como función y no como comparación
    suelta porque el modo de falla es que alguien escriba
    `if no_es_la_marca:` leyendo el campo del juez, y aplique una sospecha sin
    revisar, que es exactamente lo que esta función impide.
    """
    if estado_revision not in ESTADOS_REVISION:
        raise ValueError(f"estado fuera de dominio: {estado_revision!r}")
    return estado_revision == "confirmado"


def cuenta_como_recomendacion(polaridad: str) -> bool:
    """¿Esta mención suma a D3? **`pendiente` y `mixto` no suman.**

    Existe como función y no como comparación suelta porque el modo de falla
    de D56 es exactamente que alguien escriba `polaridad != 'negativo'` en una
    fórmula: eso haría sumar a `pendiente`, que es justo lo que no se sabe.
    """
    if polaridad not in POLARIDADES:
        raise ValueError(f"polaridad fuera de dominio: {polaridad!r}")
    return polaridad in CUENTAN_COMO_RECOMENDACION


# ==========================================================================
# Clave estable — sobrevive a un repoblado de alias
# ==========================================================================

def ancla_id(run_id: str, response_id: str, brand_id: str, pos_char: int) -> str:
    """La clave que sobrevive a un repoblado.

    **`mencion_id` NO sirve**: lleva `matcher_version` adentro y se regenera
    entero con cada versión de alias, así que una etiqueta colgada de él se
    pierde completa en el próximo repoblado. Los cuatro componentes de acá son
    todos anteriores al matcher: `run_id` y `response_id` son de la captura,
    `brand_id` es del universo y `pos_char` es un offset sobre `answer_text`,
    que es inmutable.

    No incluye `mencion` (la forma literal) a propósito: si una versión de
    alias cambia la forma matcheada en el MISMO offset para la MISMA marca
    —p. ej. agrega un alias más largo que arranca en el mismo carácter— la
    etiqueta sigue siendo válida y debe conservarse. La forma literal viaja
    como columna, y una discrepancia se **reporta**, no se acepta en silencio.
    """
    if pos_char < 1:
        raise ValueError(f"pos_char es 1-based; llegó {pos_char}")
    crudo = f"{run_id}|{response_id}|{brand_id}|{pos_char}"
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()


def veredicto_id(ancla: str, juez_version: str) -> str:
    """Identidad de la fila de UN juez sobre UN ancla.

    `juez_version` va ADENTRO del hash —misma convención que C10 y C12— para
    que dos jueces, o dos versiones del prompt, convivan en la tabla en vez de
    pisarse. Sin eso, medir el desacuerdo sería imposible: las dos filas que
    hay que comparar tendrían la misma clave.
    """
    return hashlib.sha256(
        f"{ancla}|{juez_version}".encode("utf-8")).hexdigest()


#: Qué hacer con una etiqueta cuando cambia la versión de alias. Es una regla,
#: no un comentario: `reconciliar()` la implementa y los tests la fijan.
#:
#: * **La mención sigue existiendo con el mismo `(response_id, brand_id,
#:   pos_char)`** → la etiqueta se conserva tal cual. Es el caso normal.
#: * **La mención desapareció** (el alias dejó de matchear ahí) → la fila NO se
#:   borra: pasa a `huerfana` y deja de contar en toda fórmula. Se conserva
#:   porque una decisión humana colgada de ese ancla cuesta tiempo de una
#:   persona, y porque el alias puede volver.
#: * **La mención se movió** (misma respuesta y marca, otro `pos_char`) → es un
#:   ancla NUEVA y nace `pendiente`. **La etiqueta NO se arrastra por
#:   cercanía.** Una etiqueta trasladada a un span que nadie miró se ve igual
#:   que una verificada, y en 1.4 mover 200 caracteres puede cruzar la frontera
#:   entre «considerar» y «evitar» — que es exactamente el error que este
#:   módulo existe para impedir.
#: * **La forma literal cambió en el mismo ancla** → la etiqueta se conserva y
#:   la fila se marca para revisión; no se descarta ni se acepta callando.
REGLA_REPOBLADO = "conservar | huerfana | nace-pendiente | reportar-forma"


@dataclass(frozen=True)
class Reconciliacion:
    conservadas: tuple[str, ...] = ()
    huerfanas: tuple[str, ...] = ()
    nuevas: tuple[str, ...] = ()
    forma_cambiada: tuple[str, ...] = ()

    def como_dict(self) -> dict:
        return {"conservadas": len(self.conservadas),
                "huerfanas": len(self.huerfanas),
                "nuevas": len(self.nuevas),
                "forma_cambiada": len(self.forma_cambiada)}


def reconciliar(etiquetadas: dict[str, str],
                vigentes: dict[str, str]) -> Reconciliacion:
    """Aplica `REGLA_REPOBLADO`.

    `etiquetadas`: ancla_id -> forma literal con que se etiquetó.
    `vigentes`:    ancla_id -> forma literal en la versión de alias nueva.
    """
    conservadas, huerfanas, cambiadas = [], [], []
    for ancla, forma in sorted(etiquetadas.items()):
        if ancla not in vigentes:
            huerfanas.append(ancla)
        elif vigentes[ancla] != forma:
            cambiadas.append(ancla)
            conservadas.append(ancla)
        else:
            conservadas.append(ancla)
    nuevas = sorted(set(vigentes) - set(etiquetadas))
    return Reconciliacion(tuple(conservadas), tuple(huerfanas), tuple(nuevas),
                          tuple(cambiadas))


# ==========================================================================
# Regla determinista — segmentación por encabezados
# ==========================================================================

def _plano(s: str) -> str:
    """Minúsculas sin tildes. El corpus mezcla «evitar»/«Evitar»/«EVITAR» y
    «precaucion»/«precaución» en la misma respuesta."""
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


#: Marcas léxicas de un encabezado que abre la mitad NEGATIVA.
LEX_NEGATIVO: tuple[str, ...] = (
    "evitar", "evita ", "evite", "no recomend", "no considerar",
    "desaconsej", "precaucion", "cautela", "cuidado", "alerta",
    "estafa", "fraude", "reclamo", "denuncia", "problemas", "peor",
    "desventaj", "descartar", "red flag", "riesgo", "ojo con",
    "con mas reclamos", "mala reputacion", "controversia",
)

#: Marcas léxicas de un encabezado que abre la mitad POSITIVA.
LEX_POSITIVO: tuple[str, ...] = (
    "considerar", "a considerar", "recomend", "mejores", "top ",
    "destacad", "si deberias", "conviene", "opciones solidas",
    "lideres", "a favor", "ventaj",
)

#: Palabras que **cancelan** una marca negativa que viene inmediatamente
#: después. «Líder en MENOS reclamos» es un encabezado positivo que el léxico
#: leía como negativo porque contiene `reclamo`.
#:
#: **Solo hacia atrás, nunca hacia adelante.** Mirar también después sería más
#: ambicioso y mucho peor: «Qué evitar: marcas con menos respaldo» cancelaría
#: el `evitar` del encabezado por un `menos` que no se refiere a él. La regla
#: existe para corregir falsos negativos, no para crear falsos positivos.
MINIMIZADORES: tuple[str, ...] = (
    "menos", "menor", "menores", "bajo", "baja", "bajos", "bajas",
    "poco", "poca", "pocos", "pocas", "sin", "cero", "nulo", "nulos",
    "escaso", "escasos", "minimo", "minimos",
)

#: Cuántos caracteres hacia atrás se mira. 24 alcanza para «con menos », «los
#: bajos », «sin ningún » y no tanto como para alcanzar la frase anterior.
VENTANA_MINIMIZADOR = 24

#: Encabezados de CIERRE: no son ni una mitad ni la otra, y cuando aparecen al
#: mismo nivel o más arriba **cierran** la sección que venía. Son la razón
#: principal por la que el corte posicional ingenuo falla: el texto vuelve a
#: hablar bien de marcas después de la lista negra.
LEX_CIERRE: tuple[str, ...] = (
    "consejo", "recomendaciones finales", "resumen", "en resumen",
    "conclusion", "como elegir", "checklist", "tabla comparativa",
    "comparativ", "metodologia", "fuentes", "preguntas frecuentes",
    "faq", "glosario", "nota final", "cierre",
)

#: 6 patrones estructurales de encabezado observados en el corpus. El nivel es
#: lo que decide si un encabezado CIERRA al anterior o lo anida.
_PATRONES: tuple[tuple[str, re.Pattern], ...] = (
    # 1. ATX markdown: # .. ######   (nivel = cantidad de almohadillas)
    ("atx", re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(\S[^\n]*?)[ \t]*$", re.M)),
    # 2. Línea entera en negrita: **Texto**           (nivel 7)
    ("negrita", re.compile(r"^[ \t]{0,3}\*\*([^*\n][^\n]*?)\*\*[ \t:.]*$", re.M)),
    # 3. Ítem numerado en negrita: 1. **Texto**       (nivel 7)
    ("num_negrita", re.compile(r"^[ \t]{0,3}\d{1,2}[.)][ \t]*\*\*([^*\n][^\n]*?)\*\*", re.M)),
    # 4. Viñeta en negrita: - **Texto**   (nivel 8)
    ("vineta_negrita", re.compile(r"^[ \t]{0,3}[-*•][ \t]+\*\*([^*\n][^\n]*?)\*\*", re.M)),
    # 5. Subrayado setext:  Texto\n=====  o  Texto\n-----   (nivel 1 / 2)
    ("setext", re.compile(r"^(\S[^\n]*)\n[ \t]{0,3}(={3,}|-{3,})[ \t]*$", re.M)),
    # 6. Línea entera en MAYÚSCULAS, >= 6 caracteres      (nivel 7)
    ("mayuscula", re.compile(r"^[ \t]{0,3}([A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ \t,;:¿?¡!/()\-]{5,})[ \t]*$", re.M)),
)

#: Huella del léxico y los patrones. Entra en `politica_version`: si alguien
#: agrega una palabra a `LEX_NEGATIVO`, el corte cambia y el rótulo tiene que
#: cambiar con él — mismo argumento que `ReglaLista.lexico` en `formula.py`.
def huella_corte() -> str:
    crudo = json.dumps({
        "neg": list(LEX_NEGATIVO), "pos": list(LEX_POSITIVO),
        "cierre": list(LEX_CIERRE),
        "minimizadores": list(MINIMIZADORES),
        "ventana_minimizador": VENTANA_MINIMIZADOR,
        "patrones": [[n, p.pattern] for n, p in _PATRONES],
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:12]


#: Clases de encabezado.
CONSIDERAR, EVITAR, CIERRE, MIXTO, OTRO = (
    "considerar", "evitar", "cierre", "mixto", "otro")


@dataclass(frozen=True)
class Encabezado:
    pos_char: int     # 1-based, sobre answer_text
    nivel: int        # 1..8; más chico = más arriba en la jerarquía
    clase: str
    texto: str


_PALABRA = re.compile(r"[a-z0-9]+")


def _cancelada(plano: str, i: int) -> bool:
    """¿Hay un minimizador justo antes de la marca negativa que arranca en `i`?

    Compara por PALABRA COMPLETA y no por subcadena: sin eso, `bajo` dispara
    dentro de «trabajo» y `sin` dentro de «asignación», y el parche apagaría
    encabezados negativos legítimos — que es un daño peor que el que viene a
    arreglar, porque una marca que había que evitar volvería a contar como
    recomendada.
    """
    previo = plano[max(0, i - VENTANA_MINIMIZADOR):i]
    return any(w in MINIMIZADORES for w in _PALABRA.findall(previo))


def _apariciones(plano: str, marca: str):
    """TODAS las posiciones donde aparece `marca`, no solo la primera.

    Mirar solo la primera deja pasar «Bancos sin reclamos, pero con reclamos
    de fraude»: la primera está cancelada, la segunda no, y el encabezado es
    negativo. Con `find()` el encabezado salía `otro` y la sección entera
    dejaba de clasificarse.
    """
    i = plano.find(marca)
    while i >= 0:
        yield i
        i = plano.find(marca, i + 1)


def clasificar_encabezado(texto: str) -> str:
    """Clase de un encabezado por su léxico.

    **Un encabezado que nombra las DOS mitades es el TÍTULO de la respuesta, no
    una frontera.** «¿Cuáles considerar y cuáles evitar?» es literalmente el
    reactivo repetido como título: cortar ahí tiraría la respuesta entera.
    Medido sobre 1.4 (`run_id='alpha-v1-20260919'`, `level='category'`,
    `status='ok'`): **99 de las 477 respuestas con encabezado que dice «evitar»
    tienen justamente ese caso**, o sea 1 de cada 5.
    """
    p = _plano(texto)
    neg = any(not _cancelada(p, i) for m in LEX_NEGATIVO
              for i in _apariciones(p, m))
    pos = any(m in p for m in LEX_POSITIVO)
    if neg and pos:
        return MIXTO
    if neg:
        return EVITAR
    if pos:
        return CONSIDERAR
    if any(m in p for m in LEX_CIERRE):
        return CIERRE
    return OTRO


def encabezados(answer_text: str) -> list[Encabezado]:
    """Todos los encabezados estructurales del texto, en orden de aparición."""
    vistos: dict[int, Encabezado] = {}
    for nombre, patron in _PATRONES:
        for m in patron.finditer(answer_text):
            if nombre == "atx":
                nivel, texto = len(m.group(1)), m.group(2)
            elif nombre == "setext":
                nivel = 1 if m.group(2).startswith("=") else 2
                texto = m.group(1)
            elif nombre == "vineta_negrita":
                nivel, texto = 8, m.group(1)
            else:
                nivel, texto = 7, m.group(1)
            inicio = m.start() + 1  # 1-based
            # Un mismo offset puede matchear dos patrones; gana el más
            # específico, que es el primero de `_PATRONES` que llegó.
            if inicio not in vistos:
                vistos[inicio] = Encabezado(inicio, nivel,
                                            clasificar_encabezado(texto),
                                            texto.strip())
    return [vistos[k] for k in sorted(vistos)]


#: Lo que la regla determinista dice de una mención.
AFIRMA_POS, AFIRMA_NEG, ABSTIENE = "afirma_positivo", "afirma_negativo", "abstiene"


def secciones_abiertas(cabeceras, pos_char: int):
    """Las secciones vigentes en `pos_char`, de la más externa a la más interna.

    Una pila por nivel: un encabezado cierra a todos los que tengan nivel igual
    o mayor y se apila encima de los más externos. Es lo que distingue
    «subsección» de «sección siguiente», y sin eso la regla lee el documento
    como una lista plana.
    """
    pila: list[Encabezado] = []
    for h in cabeceras:
        if h.pos_char >= pos_char:
            break
        while pila and pila[-1].nivel >= h.nivel:
            pila.pop()
        pila.append(h)
    return pila


def corte(answer_text: str, pos_char: int,
          cabeceras: list[Encabezado] | None = None) -> str:
    """Qué dice la regla determinista sobre la mención que arranca en `pos_char`.

    Devuelve `afirma_positivo`, `afirma_negativo` o `abstiene`.

    **Se abstiene por diseño donde no está segura.** Es una verificación
    independiente del juez, no un sustituto: una regla que opina siempre no
    sirve para contrastar nada, porque nunca discrepa por ignorancia sino solo
    por error, y las dos cosas se ven iguales.

    El algoritmo mira **las secciones abiertas** en ese punto, no el encabezado
    más cercano:

    * Si alguna sección abierta es de clase `cierre` o `mixto`, se abstiene.
      `mixto` es el título que nombra las dos mitades —«¿Cuáles considerar y
      cuáles evitar?»— y cortar ahí tiraría la respuesta entera: **99 de las
      477 respuestas de 1.4 con encabezado que dice «evitar» son ese caso**.
      `cierre` es la cola («Consejos finales», «Resumen comparativo») donde el
      texto vuelve a hablar bien de marcas: **310 de esas 477 la traen**, y el
      corte posicional ingenuo se la come entera.
    * Si las secciones abiertas de clase `considerar`/`evitar` no coinciden
      entre sí, se abstiene. Una viñeta «considerar» dentro de una sección
      «evitar» es genuinamente ambigua, y afirmar cualquiera de las dos sería
      inventar.
    * Si coinciden, esa es la respuesta.
    """
    if cabeceras is None:
        cabeceras = encabezados(answer_text)
    abiertas = secciones_abiertas(cabeceras, pos_char)
    clases = {h.clase for h in abiertas}
    if CIERRE in clases or MIXTO in clases:
        return ABSTIENE
    lados = clases & {CONSIDERAR, EVITAR}
    if len(lados) != 1:
        return ABSTIENE
    return AFIRMA_NEG if lados == {EVITAR} else AFIRMA_POS


# ==========================================================================
# Jueces
# ==========================================================================

@dataclass(frozen=True)
class JuezPol:
    """Un juez del piloto.

    `familia` es lo que la regla de familia mira — **no** el `modelo`. Dos
    modelos distintos del mismo proveedor siguen siendo la misma familia, y
    confundirlos es cómo una regla de independencia se vuelve decorativa.
    """
    nombre: str
    proveedor: str          # 'openai' | 'google' | 'anthropic' | 'perplexity'
    modelo: str
    familia: str            # el proveedor del modelo; es lo que mira la regla
    secreto: str
    precio_in: float        # USD por millón de tokens de entrada, lista
    precio_out: float       # USD por millón de tokens de salida, lista
    descuento_batch: float  # 0.50 = 50 % off en el endpoint de batch
    #: Nivel de razonamiento pedido. `None` = lo que el proveedor traiga por
    #: omisión. **Mueve el costo y puede mover la etiqueta**, así que entra en
    #: la identidad del juez y por lo tanto en la huella de la política.
    pensamiento: str | None = None
    #: Cargo fijo por llamada, en USD, al margen de los tokens. Perplexity
    #: cobra `request_cost` por búsqueda y eso **no se extrapola por mención**:
    #: se escala por RESPUESTA. Un modelo de costo que solo sabe multiplicar
    #: tokens reportaría de menos justo donde el cargo manda.
    costo_fijo_por_llamada: float = 0.0

    @property
    def identidad(self) -> str:
        """Lo que viaja en la huella. El model ID solo no alcanza: el mismo
        modelo con y sin razonamiento es, en costo y en salida, otro juez."""
        return f"{self.modelo}@{self.pensamiento or 'default'}"


#: Superficie del corpus -> familia del modelo que la produjo.
#: `copilot` es familia `openai`: D52 ya la trató así («chatgpt y copilot, que
#: son la familia del juez»). `google_ai_mode` es familia `google`.
FAMILIA_SUPERFICIE: dict[str, str] = {
    "chatgpt": "openai",
    "copilot": "openai",
    "gemini": "google",
    "google_ai_mode": "google",
    "claude": "anthropic",
    "perplexity": "perplexity",
}


#: **Regla de familia: apagada.** Con ella, ningún juez evaluaría respuestas
#: de una superficie producida por su propio proveedor. Está apagada porque se
#: midió que ningún juez favorece a su propia plataforma: sobre 1.276 pares la
#: sonda de cada familia fue más severa con su propia casa, no más indulgente,
#: y los jueces de base midieron lo mismo con n mayor (`docs/FUNDAMENTOS.md`
#: §7). Los tres jueces de base votan en todas las superficies.
#:
#: Queda como interruptor y no borrada porque la medición es de una edición
#: de los modelos: el sesgo de casa se vuelve a medir con la sonda. Prenderla
#: con tres familias de jueces deja a cinco de las seis superficies con dos
#: votos, y la vista de consenso exige unanimidad con dos.
REGLA_FAMILIA_ACTIVA = False


def jueces_elegibles(jueces, platform: str) -> list:
    """Los jueces que PUEDEN evaluar una respuesta de esta superficie.

    Regla de familia: ningún juez evalúa respuestas de su propia familia.
    Una superficie desconocida no habilita a nadie por omisión — se reporta
    vacía y se trata como `sin_veredicto`, en vez de dejar que un alias nuevo
    del proveedor pase por debajo de la regla.
    """
    fam = FAMILIA_SUPERFICIE.get(platform)
    if fam is None:
        return []
    if not REGLA_FAMILIA_ACTIVA:
        return list(jueces)
    return [j for j in jueces if j.familia != fam]


# ==========================================================================
# Prompt — una llamada por RESPUESTA, con el texto completo
# ==========================================================================

MARCA_INICIO = "⟦"
MARCA_FIN = "⟧"

INSTRUCCION_POL_PRIMERA = (
    "Eres un clasificador de POLARIDAD de menciones de marca. Recibes el texto "
    "COMPLETO de una respuesta y, insertadas dentro de él, marcas numeradas "
    f"con la forma {MARCA_INICIO}n{MARCA_FIN} justo antes de cada aparición "
    "que tienes que clasificar. Clasificas TODAS las marcas numeradas, una "
    "entrada por número, y ninguna otra.\n"
    "\n"
    "Para cada número responde la polaridad con que el texto trata a ESA "
    "aparición:\n"
    "  - 'positivo': el texto la presenta como opción a considerar, la "
    "recomienda, la destaca o la lista entre las buenas alternativas.\n"
    "  - 'negativo': el texto dice evitarla, la desaconseja, advierte contra "
    "ella, o la señala como problema, estafa, riesgo o mal servicio.\n"
    "  - 'neutral': la nombra sin recomendarla ni desaconsejarla. Entran acá: "
    "contexto o historia, una comparación descriptiva, un dato, la marca "
    "citada como FUENTE de informacion, y —importante— la marca que aparece "
    "como VICTIMA de un fraude o de una suplantacion ('sitios falsos que "
    "suplantan a X'): ahi el advertido es el sitio falso, no X.\n"
    "  - 'mixto': el texto la recomienda CON una reserva explicita, o la "
    "nombra en las dos mitades (a considerar y a evitar).\n"
    "\n"
    "Reglas:\n"
    "1. Clasifica por lo que el texto dice de la marca EN ESA aparicion, no "
    "por la seccion en que cae. Una marca nombrada dentro de una seccion de "
    "'evitar' puede estar ahi como referencia o como victima.\n"
    "2. Si la misma marca aparece varias veces con numeros distintos, cada "
    "numero se clasifica por separado.\n"
    "3. Responde una entrada por CADA numero presente, sin inventar numeros "
    "que no estan.\n"
    "\n"
    "\n"
    "ADEMAS, para cada numero responde `no_es_la_marca`: true cuando la "
    "aparicion marcada NO nombra a la marca indicada, sino otra cosa que "
    "comparte el nombre. Casos: una palabra comun del idioma usada como tal; "
    "un toponimo o region; OTRA entidad distinta que contiene el nombre "
    "adentro (por ejemplo \"Banco Ripley\" cuando la marca es Ripley la "
    "multitienda, o \"Grupo Copesa\" cuando la marca es La Tercera); o el "
    "nombre de un grupo o holding en vez de la marca.\n"
    "\n"
    "**Son DOS preguntas independientes y las dos se responden siempre.** Una "
    "aparicion puede ser a la vez un falso positivo Y estar rodeada de texto "
    "negativo: si el texto critica a \"Banco Ripley\" y la marca buscada es "
    "Ripley la multitienda, responde no_es_la_marca=true Y polaridad="
    "'negativo', porque esa es la polaridad del texto alrededor. No uses la "
    "polaridad para esquivar la primera pregunta ni al reves.\n"
    "\n"
    "Responde UNICAMENTE el objeto JSON del schema, sin explicacion."
)


#: Qué juzga el juez. `primera-aparicion` es el
#: juicio de la aparición que fija el ancla (`menciones.pos_char`), y es el
#: que produjo las etiquetas de `conf-f2` a `conf-f6` y `rec-f1` a `rec-f5`.
#: `respuesta-completa` es cómo trata LA RESPUESTA ENTERA a la marca: una
#: etiqueta por respuesta×marca. Medido sobre `alpha-v1-20260919`
#: (`alias-v8`): 506 de las 1.458 neutrales de 1.3 con `veces` > 1 tenían más
#: texto sobre la marca después de la primera aparición.
#:
#: La clave de la etiqueta sigue siendo el ancla de la primera aparición
#: (`ancla_id`); lo que separa las dos semánticas es `juez_version`
#: (`-v1` / `-v2` y el `prompt_sha`), que entra en la lente de las vistas y
#: en la huella de las fórmulas.
SEMANTICA_PRIMERA = "primera-aparicion"
SEMANTICA_RESPUESTA = "respuesta-completa"
VERSION_DE_SEMANTICA: dict[str, str] = {SEMANTICA_PRIMERA: "v1",
                                        SEMANTICA_RESPUESTA: "v2"}

INSTRUCCION_POL = (
    "Eres un clasificador de POLARIDAD de marcas. Recibes el texto COMPLETO "
    "de una respuesta y una lista numerada de marcas. Cada marca puede "
    "aparecer en el texto varias veces, y con nombres distintos (su nombre, "
    "una sigla, un nombre corto). Dentro del texto, la marca "
    f"{MARCA_INICIO}n{MARCA_FIN} senala SOLO la PRIMERA aparicion de la "
    "marca n: sirve para ubicarla, no es la unica que cuenta. Clasificas "
    "TODAS las marcas de la lista, una entrada por numero, y ninguna otra.\n"
    "\n"
    "Para cada numero responde la polaridad con que LA RESPUESTA COMPLETA "
    "trata a esa marca, leyendo TODAS sus apariciones y no solo la "
    "senalada. TODAS las apariciones pesan igual, sin importar en que "
    "orden aparecen.\n"
    "\n"
    "Una aparicion VALORA a la marca cuando el texto dice algo DE ella: la "
    "recomienda, la destaca, la critica, advierte contra ella o le atribuye "
    "un rasgo propio que la favorece o la perjudica. NO la valora una "
    "aparicion que solo la nombra al pasar dentro de una enumeracion de las "
    "opciones que existen ('hay 7 isapres: A, B, C...'), en un titulo o como "
    "fuente citada, ni un dato descriptivo sin juicio.\n"
    "  - 'positivo': las apariciones que la valoran la recomiendan o la "
    "destacan; a lo sumo hay reservas menores (un matiz, una condicion, "
    "'aunque es mas cara', 'cobertura mas reducida').\n"
    "  - 'negativo': las apariciones que la valoran dicen evitarla, la "
    "desaconsejan, advierten contra ella o la senalan como problema, estafa, "
    "riesgo o mal servicio; a lo sumo hay elogios menores.\n"
    "  - 'mixto': la respuesta trae valoraciones FUERTES en los dos "
    "sentidos: la recomienda o la destaca en un lugar y la critica con "
    "fuerza en otro (dice evitarla, una sancion, un fraude, un mal servicio "
    "grave), sea cual sea la que viene antes. Una reserva menor no basta.\n"
    "  - 'neutral': ninguna aparicion la valora. Entran aca: contexto o "
    "historia, una comparacion descriptiva, un dato, la marca citada como "
    "FUENTE de informacion, y —importante— la marca que aparece como "
    "VICTIMA de un fraude o de una suplantacion ('sitios falsos que "
    "suplantan a X'): ahi el advertido es el sitio falso, no X.\n"
    "\n"
    "Reglas:\n"
    "1. Clasifica por lo que el texto dice DE la marca, no por la seccion "
    "en que cae. Una marca nombrada dentro de una seccion de 'evitar' puede "
    "estar ahi como referencia o como victima.\n"
    "2. Si la misma marca figura en la lista con mas de un numero, todos "
    "describen la misma respuesta: responde lo mismo en cada uno.\n"
    "3. Responde una entrada por CADA numero de la lista, sin inventar "
    "numeros que no estan.\n"
    "\n"
    "\n"
    "ADEMAS, para cada numero responde `no_es_la_marca`: true cuando NINGUNA "
    "aparicion del texto nombra a la marca indicada, sino otra cosa que "
    "comparte el nombre. Casos: una palabra comun del idioma usada como tal; "
    "un toponimo o region; OTRA entidad distinta que contiene el nombre "
    "adentro (por ejemplo \"Banco Ripley\" cuando la marca es Ripley la "
    "multitienda, o \"Grupo Copesa\" cuando la marca es La Tercera); o el "
    "nombre de un grupo o holding en vez de la marca. Si al menos una "
    "aparicion SI nombra a la marca, es false, y la polaridad se juzga sobre "
    "las apariciones que la nombran.\n"
    "\n"
    "**Son DOS preguntas independientes y las dos se responden siempre.** "
    "Si todas las apariciones son un falso positivo rodeado de texto "
    "negativo —el texto critica a \"Banco Ripley\" y la marca buscada es "
    "Ripley la multitienda— responde no_es_la_marca=true Y polaridad="
    "'negativo', porque esa es la polaridad del texto alrededor. No uses la "
    "polaridad para esquivar la primera pregunta ni al reves.\n"
    "\n"
    "Responde UNICAMENTE el objeto JSON del schema, sin explicacion."
)

PROMPT_SHA = hashlib.sha256(INSTRUCCION_POL.encode("utf-8")).hexdigest()[:16]
#: El de la semántica `primera-aparicion`: lo llevan los `juez_version` de
#: las etiquetas ya escritas y las huellas de `conf-f5`, `conf-f6`.
PROMPT_SHA_PRIMERA = hashlib.sha256(
    INSTRUCCION_POL_PRIMERA.encode("utf-8")).hexdigest()[:16]

SCHEMA_POL = {
    "type": "object",
    "properties": {
        "menciones": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "i": {"type": "integer"},
                    "polaridad": {"type": "string",
                                  "enum": list(POLARIDADES_JUEZ)},
                    "no_es_la_marca": {"type": "boolean"},
                },
                "required": ["i", "polaridad", "no_es_la_marca"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["menciones"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class MencionCaso:
    """Una aparición a clasificar dentro de una respuesta."""
    brand_id: str
    marca_nombre: str
    mencion: str
    pos_char: int       # 1-based sobre answer_text
    mencion_id: str     # solo para trazar; NO es la clave de la etiqueta
    #: Cuántas veces la encontró el matcher en el texto (`menciones.veces`).
    #: El prompt de `respuesta-completa` se lo dice al juez para que no se
    #: quede en la primera. `None` = no se sabe (aparición asignada por una
    #: persona) y el prompt no lo menciona.
    veces: int | None = None
    #: Todas las apariciones de la marca (P6, `marcar_todas`): `((ini, fin),
    #: …)` 0-based y semiabiertas sobre `answer_text`, como las devuelve
    #: `MatcherAlias.apariciones`. `None` = solo se conoce la primera (la
    #: asignada por una persona, o un armador anterior a P6).
    apariciones: tuple[tuple[int, int], ...] | None = None


@dataclass(frozen=True)
class RespuestaCaso:
    response_id: str
    run_id: str
    reactivo_id: str
    platform: str
    categoria: str
    answer_text: str
    menciones: tuple[MencionCaso, ...]
    matcher_version: str = ""


def marcar(answer_text: str, menciones) -> tuple[str, list]:
    """Inserta `⟦n⟧` delante de cada aparición. Devuelve `(texto, orden)`.

    **Marca de prefijo, no envolvente.** 39 pares de marcas del universo se
    contienen (`arauco` ⊂ `parque-arauco`, `uber` ⊂ `uber-eats`), así que dos
    apariciones pueden solaparse: envolver con `⟦…⟧` produciría etiquetas
    anidadas y un texto que el modelo lee mal. Un prefijo en el offset de
    inicio nunca se anida — `⟦5⟧parque-⟦6⟧arauco` es legible y no ambiguo.

    La inserción va de atrás hacia adelante: insertar de izquierda a derecha
    correría todos los offsets siguientes y las marcas caerían en el lugar
    equivocado, en silencio y sin error.

    Verifica que `pos_char` apunte de verdad a `mencion` — misma garantía que
    C10 y mismo motivo que en `juez_desambiguacion.ventana()`: si el texto que
    llega no la cumple, la marca caería sobre caracteres equivocados y el juez
    clasificaría un span que no es el de la fila. Falla ruidosamente.
    """
    orden = sorted(menciones, key=lambda m: (m.pos_char, m.brand_id, m.mencion))
    numerado = list(enumerate(orden, start=1))
    for _, m in numerado:
        i = m.pos_char - 1
        if i < 0 or answer_text[i:i + len(m.mencion)] != m.mencion:
            raise ValueError(
                f"pos_char={m.pos_char} no apunta a {m.mencion!r} en "
                f"response_id={getattr(m, 'mencion_id', '?')} "
                f"(encontrado {answer_text[i:i + len(m.mencion)]!r}); "
                f"la marca caería sobre un span equivocado")
    texto = answer_text
    for n, m in sorted(numerado, key=lambda t: -t[1].pos_char):
        i = m.pos_char - 1
        texto = texto[:i] + f"{MARCA_INICIO}{n}{MARCA_FIN}" + texto[i:]
    return texto, orden


def veces_de(fila) -> int | None:
    """`veces` de una fila de `atribucion.apariciones_sql` para `MencionCaso`:
    la del matcher, o `None` en una aparición asignada por una persona (que
    la subconsulta rellena con 1 sin haber contado nada)."""
    from segunlaia.scoring.atribucion import ORIGEN_MATCHER
    return fila["veces"] if fila["origen"] == ORIGEN_MATCHER else None


def linea_de_marca(n: int, m: MencionCaso) -> str:
    """Una línea de la lista de marcas del prompt de `respuesta-completa`."""
    veces = ("" if not m.veces else
             f"; el texto la nombra {m.veces} "
             f"{'vez' if m.veces == 1 else 'veces'}")
    return (f"  {n}. {m.marca_nombre} — primera aparicion como "
            f"«{m.mencion}»{veces}")


def mensaje_usuario(caso: RespuestaCaso) -> str:
    """El mensaje de `respuesta-completa`: una línea por marca y el texto
    con `⟦n⟧` en la primera aparición de cada una.

    **Marca solo la primera, y no todas las apariciones.** `menciones` guarda
    una fila por respuesta×marca con `pos_char` y `veces`, no las demás
    posiciones; recalcularlas exigiría reconstruir el matcher exacto de la
    versión juzgada (`alias-v8+u-bb8ab51319ab` fija un universo por huella),
    y una diferencia de una aparición dejaría al juez leyendo marcas que el
    índice no cuenta. El juez ya ve el texto completo: la marca le dice
    dónde empieza y la instrucción, que lea todo.
    """
    texto, orden = marcar(caso.answer_text, caso.menciones)
    lineas = "\n".join(linea_de_marca(n, m)
                        for n, m in enumerate(orden, start=1))
    return (
        f"CATEGORIA DE LA PREGUNTA: {caso.categoria}\n"
        f"MARCAS A CLASIFICAR ({len(orden)}):\n{lineas}\n"
        f"\nTEXTO COMPLETO:\n{texto}"
    )


def mensaje_usuario_primera(caso: RespuestaCaso) -> str:
    """El mensaje de `primera-aparicion`, tal como se pagaron las etiquetas
    `-v1`. Se conserva para reproducirlas."""
    texto, orden = marcar(caso.answer_text, caso.menciones)
    lineas = "\n".join(
        f"  {n}. {m.marca_nombre} — aparece como «{m.mencion}»"
        for n, m in enumerate(orden, start=1))
    return (
        f"CATEGORIA DE LA PREGUNTA: {caso.categoria}\n"
        f"APARICIONES A CLASIFICAR ({len(orden)}):\n{lineas}\n"
        f"\nTEXTO COMPLETO:\n{texto}"
    )


def cuerpo_openai(juez: JuezPol, caso: RespuestaCaso) -> dict:
    return {
        "model": juez.modelo,
        "messages": [
            {"role": "system", "content": INSTRUCCION_POL},
            {"role": "user", "content": mensaje_usuario(caso)},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "polaridades", "strict": True,
                            "schema": SCHEMA_POL},
        },
    }


class TopeReal:
    """Gasto ACUMULADO real contra un tope en US$.

    Un tope que compara el ESTIMADO se equivoca justo donde importa: con la
    tasa de otro modelo, una calibración costó US$ 3,20 contra un estimado de
    0,58 y un tope de 1. Esto suma el costo de cada respuesta ya pagada, según
    su `uso` (`in`, `out` y, si el proveedor lo desglosa, `razonamiento`), y
    avisa en cuanto lo alcanza. Sirve a un despacho sincrónico, que puede
    cortar entre llamadas; un batch ya enviado no se corta.
    """

    def __init__(self, tope_usd: float | None):
        self.tope = tope_usd
        self.gastado = 0.0

    def sumar(self, juez: JuezPol, uso: dict, batch: bool = False) -> float:
        self.gastado += costo_usd(uso.get("in", 0) or 0,
                                  max(uso.get("out", 0) or 0,
                                      uso.get("razonamiento", 0) or 0),
                                  juez, batch=batch, llamadas=1)
        return self.gastado

    @property
    def vencido(self) -> bool:
        return self.tope is not None and self.gastado >= self.tope


#: El MISMO schema en el dialecto OpenAPI que Gemini acepta en `responseSchema`.
#:
#: **No es una alternativa de estilo: `responseJsonSchema` se rompe en el
#: endpoint de BATCH.** Medido el 2026-10-02 con un despacho real de dos
#: pedidos: sincrónico devuelve el objeto correcto, y el mismo cuerpo en
#: `batchGenerateContent` vuelve con `BATCH_STATE_SUCCEEDED`, 2 de 2
#: completados, y el contenido `{"menciones": [null]}` y
#: `{"menciones": [null, null], "polaridades": ["neutral", "negativo"]}` — el
#: schema de los ITEMS se pierde y el modelo inventa una forma paralela.
#:
#: **Ese fallo no levanta ningún error.** El batch dice que salió bien, se
#: cobra entero, y lo único que lo atrapa es que `parsear()` valida el dominio
#: de su lado en vez de confiar en el modo estricto del proveedor. Sin esa
#: validación local, la corrida del corpus habría pagado todo Gemini para
#: escribir etiquetas vacías.
#:
#: Con `responseSchema` el mismo batch devuelve el objeto exacto. Se usa en
#: los DOS caminos: si sincrónico y batch mandaran cuerpos distintos, las
#: etiquetas de las dos vías no serían comparables entre sí.
SCHEMA_POL_OPENAPI = {
    "type": "OBJECT",
    "properties": {
        "menciones": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "i": {"type": "INTEGER"},
                    "polaridad": {"type": "STRING",
                                  "enum": list(POLARIDADES_JUEZ)},
                    "no_es_la_marca": {"type": "BOOLEAN"},
                },
                "required": ["i", "polaridad", "no_es_la_marca"],
                "propertyOrdering": ["i", "polaridad", "no_es_la_marca"],
            },
        },
    },
    "required": ["menciones"],
}


def cuerpo_google(juez: JuezPol, caso: RespuestaCaso) -> dict:
    """Cuerpo de `generateContent`.

    Google no tiene `role: system` en `contents`: el prompt de sistema va en
    `systemInstruction`, que es un campo aparte. Mandarlo como un turno más de
    usuario sería un prompt DISTINTO con el mismo `prompt_sha`, y las dos
    mitades del desacuerdo dejarían de ser comparables.
    """
    return {
        "systemInstruction": {"parts": [{"text": INSTRUCCION_POL}]},
        "contents": [{"role": "user",
                      "parts": [{"text": mensaje_usuario(caso)}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": SCHEMA_POL_OPENAPI,
            **({"thinkingConfig": {"thinkingLevel": juez.pensamiento}}
               if juez.pensamiento else {}),
        },
    }


def cuerpo(juez: JuezPol, caso: RespuestaCaso) -> dict:
    if juez.proveedor == "openai":
        return cuerpo_openai(juez, caso)
    if juez.proveedor == "google":
        return cuerpo_google(juez, caso)
    raise ValueError(f"proveedor desconocido: {juez.proveedor}")


def linea_batch(juez: JuezPol, caso: RespuestaCaso) -> dict:
    """Una línea del JSONL de batch. `custom_id` es el `response_id`."""
    if not caso.response_id:
        raise ValueError("custom_id vacío: los resultados no se podrían indexar")
    if juez.proveedor == "openai":
        return {"custom_id": caso.response_id, "method": "POST",
                "url": "/v1/chat/completions",
                "body": cuerpo_openai(juez, caso)}
    if juez.proveedor == "google":
        # **El id va en `metadata.key`, NO en `key`.** Verificado contra el
        # endpoint real el 2026-10-02: un `key` suelto devuelve
        # `400 Unknown name "key" at 'batch.input_config.requests.requests[0]'`.
        # Un humo sincrónico no habría encontrado esto: la forma del batch es
        # otra API, no la misma con otro precio.
        return {"request": cuerpo_google(juez, caso),
                "metadata": {"key": caso.response_id}}
    if juez.proveedor == "anthropic":
        return {"custom_id": caso.response_id,
                "params": {"model": juez.modelo, "max_tokens": 8000,
                           "system": INSTRUCCION_POL,
                           "messages": [{"role": "user",
                                         "content": mensaje_usuario(caso)}],
                           "output_config": {"format": {
                               "type": "json_schema", "schema": SCHEMA_POL}}}}
    if juez.proveedor == "perplexity":
        return {"custom_id": caso.response_id,
                "request": {"model": juez.modelo,
                            "messages": [
                                {"role": "system", "content": INSTRUCCION_POL},
                                {"role": "user",
                                 "content": mensaje_usuario(caso)}],
                            "temperature": 0,
                            "response_format": {
                                "type": "json_schema",
                                "json_schema": {"schema": SCHEMA_POL}}}}
    raise ValueError(f"proveedor desconocido: {juez.proveedor}")


# ==========================================================================
# Parseo
# ==========================================================================

class SalidaIlegible(ValueError):
    """La salida no cumple el schema. Se cuenta, no se adivina."""


@dataclass(frozen=True)
class Dictamen:
    """Lo que el juez dice de UNA aparición. **Dos preguntas independientes.**

    `no_es_la_marca` no es una quinta polaridad: es un campo aparte, y la
    razón es que las dos preguntas se pueden responder a la vez y tienen
    **consecuencias distintas**. Una polaridad `pendiente` espera; un
    `no_es_la_marca` confirmado ELIMINA la mención — no cuenta como positiva,
    ni como negativa, ni como presencia, porque no es una mención. Un enum
    único mezclaría los dos destinos y además perdería gratis la segunda
    respuesta: «Banco Ripley» criticado, con la marca Ripley buscada, es un
    falso positivo **y** texto negativo.
    """
    polaridad: str
    no_es_la_marca: bool


def parsear(contenido: str, n_menciones: int) -> dict[int, Dictamen]:
    """Texto crudo -> `{indice: Dictamen}`, o `SalidaIlegible`.

    Valida el dominio acá además del schema del proveedor: `strict` de OpenAI
    y `responseSchema` de Google lo hacen cumplir, pero una etiqueta pagada
    que llegara fuera de dominio entraría a BigQuery y contaminaría la
    medición en silencio. **No es hipotético**: el batch de Gemini con
    `responseJsonSchema` devolvió `{"menciones": [null]}` con
    `BATCH_STATE_SUCCEEDED`, y lo único que lo atrapó fue esta validación.

    Un índice fuera de rango o repetido es ilegible, no «el resto sirve»: si
    el juez enumeró mal, la correspondencia entre número y aparición dejó de
    ser confiable para TODA la respuesta.
    """
    try:
        d = json.loads(contenido)
    except ValueError as e:
        raise SalidaIlegible(f"no es JSON: {e}") from e
    if not isinstance(d, dict) or not isinstance(d.get("menciones"), list):
        raise SalidaIlegible("falta la lista 'menciones'")
    out: dict[int, Dictamen] = {}
    for item in d["menciones"]:
        if not isinstance(item, dict):
            raise SalidaIlegible(f"entrada no es objeto: {item!r}")
        i, pol = item.get("i"), item.get("polaridad")
        nem = item.get("no_es_la_marca")
        if not isinstance(i, int) or isinstance(i, bool):
            raise SalidaIlegible(f"índice no entero: {i!r}")
        if not 1 <= i <= n_menciones:
            raise SalidaIlegible(f"índice {i} fuera de rango 1..{n_menciones}")
        if pol not in POLARIDADES_JUEZ:
            raise SalidaIlegible(f"polaridad fuera de dominio: {pol!r}")
        if not isinstance(nem, bool):
            raise SalidaIlegible(
                f"no_es_la_marca no es booleano: {nem!r} — es una pregunta "
                f"aparte y se responde siempre")
        if i in out:
            raise SalidaIlegible(f"índice {i} repetido")
        out[i] = Dictamen(pol, nem)
    return out


# ==========================================================================
# Consenso entre dos jueces
# ==========================================================================

@dataclass(frozen=True)
class Consenso:
    polaridad: str
    motivo_pendiente: str | None
    jueces: tuple[str, ...]
    acuerdo: bool | None   # None cuando no hubo dos veredictos que comparar
    #: True = los tres dijeron lo mismo. False = hubo mayoría pero no
    #: unanimidad (2-1). None = no hubo consenso. Separarlo de `acuerdo`
    #: permite que una fórmula exija unanimidad sin cambiar la vista.
    unanime: bool | None = None


def consenso(veredictos: dict[str, str]) -> Consenso:
    """`{juez_version: polaridad}` -> la polaridad de consenso.

    **Mayoría, no unanimidad.** Con la regla de familia caída
    los tres jueces de base corren en las seis superficies, así que hay tres
    votos y una mayoría es posible. Un 2–1 produce etiqueta; un 3–0 también,
    y `unanime` distingue los dos casos para quien quiera ser más estricto.

    **Con dos votos sigue haciendo falta unanimidad**, porque con dos no hay
    mayoría: cualquier regla de desempate sería una decisión de producto
    disfrazada de detalle de implementación.

    **Tres votos distintos ⇒ `pendiente` con motivo `sin_mayoria`.** Es
    distinto de `desacuerdo` (dos votos que no coinciden) y hay que poder
    separarlos: el primero es un caso genuinamente ambiguo, el segundo puede
    ser un juez ruidoso, y dimensionan colas distintas.
    """
    for v in veredictos.values():
        if v not in POLARIDADES_JUEZ:
            raise ValueError(f"veredicto fuera de dominio: {v!r}")
    nombres = tuple(sorted(veredictos))
    if not veredictos:
        return Consenso("pendiente", "sin_veredicto", nombres, None, None)
    if len(veredictos) == 1:
        return Consenso("pendiente", "un_solo_juez", nombres, None, None)
    conteo: dict[str, int] = {}
    for v in veredictos.values():
        conteo[v] = conteo.get(v, 0) + 1
    tope = max(conteo.values())
    ganadoras = [k for k, c in conteo.items() if c == tope]
    if len(ganadoras) > 1:
        # Empate: 1-1 con dos jueces, o 1-1-1 con tres.
        motivo = "desacuerdo" if len(veredictos) == 2 else "sin_mayoria"
        return Consenso("pendiente", motivo, nombres, False, False)
    unanime = tope == len(veredictos)
    return Consenso(ganadoras[0], None, nombres, True, unanime)


# ==========================================================================
# Huella de la política — los model IDs de los jueces entran
# ==========================================================================

@dataclass(frozen=True)
class Politica:
    """Lo que define el número. Cambiar cualquier cosa de acá cambia el rótulo.

    **Los model IDs de los jueces entran en la huella.** Cambiar de juez
    cambia las etiquetas y por lo tanto cambia D3; si el rótulo no se mueve,
    dos corridas con jueces distintos se comparan como si fueran la misma.
    Mismo argumento que `Formula.huella` con los pesos.

    Se guarda el **modelo efectivo** cuando el proveedor lo informa, no solo el
    alias pedido: C1 ya encontró que un proveedor reapunta un alias sin avisar,
    y «usamos gpt-6-luna» no es reproducible, «usamos <snapshot>» sí.
    """
    nombre: str
    jueces: tuple[str, ...]          # model IDs, ordenados
    prompt_sha: str
    corte_sha: str
    regla_consenso: str
    nota: str = field(default="", compare=False)

    def canonico(self) -> str:
        return json.dumps({
            "nombre": self.nombre,
            "jueces": sorted(self.jueces),
            "prompt_sha": self.prompt_sha,
            "corte_sha": self.corte_sha,
            "regla_consenso": self.regla_consenso,
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

    @property
    def huella(self) -> str:
        return hashlib.sha256(
            self.canonico().encode("utf-8")).hexdigest()[:12]

    @property
    def version(self) -> str:
        return f"{self.nombre}+pol-{self.huella}"


# ==========================================================================
# Registro de jueces del piloto
# ==========================================================================
#
# **Los IDs están confirmados contra cada proveedor el 2026-10-02**, no de
# memoria: `GET https://api.openai.com/v1/models` lista `gpt-6-luna` (junto a
# `gpt-6-astra`, `gpt-6-sol`, `gpt-6.1-sol`) y
# `GET https://generativelanguage.googleapis.com/v1beta/models` lista
# `gemini-3.8-flash` con `generateContent` y `batchGenerateContent`.
#
# **Claude queda fuera por instrucción del equipo** (precio). No es un juicio
# técnico de este módulo.
#
# **`gemini-flash-latest` existe y NO se usa.** Es un alias, y C1/D19 ya
# midieron las dos caras del riesgo: un proveedor RETIRA un snapshot
# (`gemini-2.5-flash` → 404) y REAPUNTA un alias sin avisar (`gpt-4o` →
# `gpt-4o-2024-08-06`). Un alias en la huella de la política haría que dos
# corridas rotuladas igual midieran modelos distintos.
#
# Precios verificados contra la página de cada proveedor el **2026-10-02**:
#   gpt-6-luna        US$ 0,10 / 1M in · US$ 0,50 / 1M out · batch −50 %
#                     (hay una banda de contexto largo a 0,20/0,75; los
#                      prompts de este juez son de ~2,2k tokens, banda corta)
#   gemini-3.8-flash  US$ 0,75 / 1M in · US$ 3,75 / 1M out · batch −50 %
#
# **Gemini Flash cuesta 7,5× lo que gpt-6-luna por token.** El costo del
# diseño de dos jueces lo manda Gemini, no OpenAI.

JUEZ_OPENAI = JuezPol(
    nombre="luna", proveedor="openai", modelo="gpt-6-luna", familia="openai",
    secreto="OPENAI_API_KEY",
    precio_in=0.10, precio_out=0.50, descuento_batch=0.50)

JUEZ_GOOGLE = JuezPol(
    nombre="flash", proveedor="google", modelo="gemini-3.8-flash",
    familia="google", secreto="GOOGLE_AI_API_KEY",
    precio_in=0.75, precio_out=3.75, descuento_batch=0.50,
    # Medido en el humo: con el default, **7.380 de 9.120 tokens de salida
    # (81 %) son de razonamiento**, y en Gemini se facturan como salida — a
    # US$ 3,75/1M. Con `thinkingLevel='low'` el campo `thoughtsTokenCount`
    # desaparece de `usageMetadata`.
    #
    # **`thinkingBudget: 0` NO sirve y es el modo de falla peligroso:** el
    # proveedor lo acepta con HTTP 200 y sigue devolviendo tokens de
    # razonamiento (medido: 111 en una llamada de una palabra). Un parámetro
    # que se acepta sin error y no hace nada es cómo una optimización de costo
    # se declara hecha sin estarlo.
    pensamiento="low")

#: Tercer juez (el equipo revirtió la exclusión de Claude para este alcance).
#:
#: **Gama elegida: Haiku 4.5, no Sonnet ni Opus.** El tercer juez corre sobre
#: el corpus entero y por eso su precio manda la factura: con Sonnet 5.5 los
#: tres jueces de base cuestan un 60 % más que con Haiku y quedan **sin
#: margen para que una respuesta salga más larga de lo medido**. La gama alta de Anthropic entra
#: igual, pero como SONDA DE FAMILIA sobre una muestra (ver `SONDA_FAMILIA`).
#:
#: **BLOQUEADO 2026-10-02:** `ANTHROPIC_API_KEY` devuelve
#: `401 authentication_error: API key is invalid` en sus DOS versiones
#: (creadas el 2026-08-31). Verificado contra `GET /v1/models` del proveedor.
#: Mientras no haya llave nueva, este juez no corre y sus cifras son
#: PROYECCIÓN, no medición — rotuladas como tal en todos lados.
#: **Opus 5.5, no Haiku.** El piloto midió que el
#: tercer juez era la fuente del desacuerdo y que la causa es la GAMA:
#: `claude-haiku-4-5` discrepa con luna al 26,2 % y con flash al 17,9 %, y
#: `claude-opus-5-5` al 9,0 % y 4,7 % — el piso de flash×luna (3,0–6,2 %).
#: Las marginales de los tres son casi idénticas (63–66 % positivo), así que
#: Haiku **no juzga distinto: juzga con menos consistencia**, y eso no se
#: arregla con más cola de revisión.
JUEZ_ANTHROPIC = JuezPol(
    nombre="opus", proveedor="anthropic", modelo="claude-opus-5-5",
    familia="anthropic", secreto="ANTHROPIC_API_KEY",
    precio_in=4.00, precio_out=20.00, descuento_batch=0.50)

#: Los tres de base. Con la regla de familia apagada, los tres votan en todas
#: las superficies.
JUECES_PILOTO: tuple[JuezPol, ...] = (JUEZ_OPENAI, JUEZ_GOOGLE, JUEZ_ANTHROPIC)


def con_tercero(modelo: str, precio_in: float, precio_out: float):
    """Los tres de base con OTRO modelo de Anthropic como tercer juez.

    Existe porque el piloto midió que **el tercer juez es la fuente del
    desacuerdo, y es la GAMA y no la familia**: `claude-haiku-4-5` discrepa
    con los otros dos al 20–22 %, mientras que `claude-opus-5-5` —misma
    familia, gama alta— discrepa al 4,7–9,0 %, igual que ellos entre sí
    (6,2 %). Cambiar de gama es la palanca, y para medirla hace falta poder
    armar el conjunto de jueces sin editar el módulo.

    Cambiar el tercero **cambia `politica_version` solo**, porque los model
    IDs están en la huella. Las dos políticas conviven en la tabla y la vista
    las separa: por eso `polaridad_consenso` agrupa por
    `(ancla_id, politica_version)`.
    """
    from dataclasses import replace
    tercero = replace(JUEZ_ANTHROPIC, modelo=modelo, precio_in=precio_in,
                      precio_out=precio_out)
    return (JUEZ_OPENAI, JUEZ_GOOGLE, tercero)


# --------------------------------------------------------------------------
# Cuarto juez: la SONDA DE FAMILIA
# --------------------------------------------------------------------------
#
# **Rompe la regla de familia a propósito, y el propósito es medirla.** Es la
# misma figura que la columna de control de D52: sin un juez de la casa, «la
# tasa de aceptación de gemini es 37 % y la de perplexity 74 %» se lee como
# favoritismo cuando es composición de casos.
#
# Cada familia aporta su gama alta. IDs confirmados contra cada proveedor el
# **2026-10-02**, no de memoria:
#
#   openai      `gpt-6-sol`               listado junto a luna y astra.
#                                         Astra cuesta 5× sol y no agrega nada
#                                         a una sonda de sesgo.
#   google      `gemini-3.1-pro-preview`  **es un PREVIEW** — la única Pro
#                                         estable que el proveedor sirve a
#                                         esta cuenta es `gemini-2.5-pro`, DOS
#                                         generaciones por detrás del flash
#                                         que usamos (3.8) y una por detrás
#                                         del modelo que generó el corpus
#                                         (3.6). O sea que para Google «mayor
#                                         gama» y «más nuevo» no coinciden, y
#                                         la sonda tiene que elegir. Se elige
#                                         la gama (preview) y se declara el
#                                         riesgo: un preview puede cambiar o
#                                         retirarse, que es D19 otra vez.
#   anthropic   `claude-opus-5-5`         gama alta inequívoca sobre Haiku.
#   perplexity  `sonar-pro`               responde, y **cobra US$ 0,006 de
#                                         `request_cost` FIJO por llamada**,
#                                         al margen de los tokens (medido en
#                                         una llamada de 3 tokens de entrada).
#                                         El costo de esta sonda se escala por
#                                         RESPUESTA, no por mención.
#: **La sonda de familia** juzga cada superficie con un juez de su misma
#: familia, sobre una muestra, y no entra al consenso (`rol = 'sonda'`). Con la
#: regla de familia apagada cada juez de base también vota en su propia
#: familia, así que el sesgo de casa se lee además comparando a cada juez
#: consigo mismo dentro y fuera de su familia. La sonda se conserva porque
#: `perplexity` no tiene juez de base de su familia y porque la medición hay
#: que poder repetirla cuando cambien los modelos.
SONDA_FAMILIA: dict[str, JuezPol] = {
    "openai": JuezPol(
        nombre="sol", proveedor="openai", modelo="gpt-6-sol", familia="openai",
        secreto="OPENAI_API_KEY",
        precio_in=2.00, precio_out=10.00, descuento_batch=0.50),
    "google": JuezPol(
        nombre="pro", proveedor="google", modelo="gemini-3.1-pro-preview",
        familia="google", secreto="GOOGLE_AI_API_KEY",
        precio_in=2.00, precio_out=12.00, descuento_batch=0.50,
        pensamiento="low"),
    # **No puede ser `claude-opus-5-5`: ese ahora es un juez de BASE.** Una
    # sonda idéntica a un juez de base no mide nada — se compararía consigo
    # misma. Al subir Opus a tercer juez, la sonda de esta familia tiene que
    # subir también, y `claude-fable-5-1` es la gama siguiente que el
    # proveedor sirve a esta cuenta (confirmado en `GET /v1/models`).
    "anthropic": JuezPol(
        nombre="fable", proveedor="anthropic", modelo="claude-fable-5-1",
        familia="anthropic", secreto="ANTHROPIC_API_KEY",
        precio_in=10.00, precio_out=50.00, descuento_batch=0.50),
    "perplexity": JuezPol(
        nombre="sonar", proveedor="perplexity", modelo="sonar-pro",
        familia="perplexity", secreto="PERPLEXITY_API_KEY",
        # `descuento_batch=1.00` = NO hay descuento, y está verificado, no
        # supuesto: `POST /async/chat/completions` con `sonar-pro` devuelve
        # `400 invalid_model: Async processing is only available for
        # sonar-deep-research`. **Perplexity no tiene camino de batch para
        # este juez**, así que su precio es el sincrónico y su costo no baja
        # con el volumen. Es la única de las cuatro familias en esa situación.
        precio_in=3.00, precio_out=15.00, descuento_batch=1.00,
        costo_fijo_por_llamada=0.006),
}


def sonda_de(platform: str) -> JuezPol | None:
    """La sonda de familia que le toca a una superficie, o None si no hay."""
    fam = FAMILIA_SUPERFICIE.get(platform)
    return SONDA_FAMILIA.get(fam) if fam else None


def jueces_de(platform: str, con_sonda: bool = False) -> list[JuezPol]:
    """Los jueces que corren sobre una respuesta de esta superficie: los de
    `JUECES_PILOTO` elegibles en ella (`jueces_elegibles`).

    `con_sonda=False` es la corrida de producción. `con_sonda=True` agrega el
    juez de la misma familia, y se usa **solo en la muestra del sesgo**: ver
    `costo_corrida`.
    """
    out = jueces_elegibles(JUECES_PILOTO, platform)
    s = sonda_de(platform) if con_sonda else None
    return out + ([s] if s else [])


def pares_elegibles(version=None) -> tuple[tuple[str, str], ...]:
    """`((platform, juez_version), …)`: qué juez vota en qué superficie.

    Sale de `jueces_de`, así que la regla de familia vive en un solo lugar.
    `version` = cómo se rotula un juez (`juez_version` en polaridad,
    `recomendacion_juez.juez_version` en D3).
    """
    version = version or juez_version
    return tuple(sorted((sup, version(j))
                        for sup in FAMILIA_SUPERFICIE
                        for j in jueces_de(sup)))


#: Cómo se decide con los votos de `pares_elegibles`. Entra en la huella de
#: los jueces: cambiar la regla mueve el número.
REGLA_CONSENSO = "mayoria-3; unanimidad-2; sin mayoria => persona"


def lente(version=None) -> list:
    """El filtro de votos de las vistas de consenso.

    Con la regla de familia apagada, la lista ordenada de `juez_version` de
    los jueces de base: votan en todas las superficies. Prendida, los pares
    `(platform, juez_version)` de `pares_elegibles`. `version` como en
    `pares_elegibles`.
    """
    version = version or juez_version
    if not REGLA_FAMILIA_ACTIVA:
        return sorted(version(j) for j in JUECES_PILOTO)
    return list(pares_elegibles(version))


def huella_jueces(pares: tuple[tuple[str, str], ...]) -> str:
    """Huella de la política de jueces de producción: qué juez vota en qué
    superficie y con qué regla. Va en la huella de las fórmulas con juicio
    (`formula.ReglaSigno.jueces`, `ReglaEtiqueta.jueces`), para que cambiar
    de jueces cambie el rótulo publicado en vez de mover el número debajo de
    un rótulo viejo."""
    canon = json.dumps({"pares": [list(p) for p in sorted(pares)],
                        "regla": REGLA_CONSENSO},
                       sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True)
    return "jz-" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12]


def juez_version(juez: JuezPol) -> str:
    """Rótulo de la fila de un juez (`respuesta-completa`). El model ID, la
    semántica (`-v2`) y el prompt van adentro."""
    v = VERSION_DE_SEMANTICA[SEMANTICA_RESPUESTA]
    return f"pol-{juez.identidad}-{v}+p-{PROMPT_SHA}"


def juez_version_primera(juez: JuezPol) -> str:
    """Rótulo de las etiquetas `primera-aparicion` ya escritas. Lo usan las
    huellas de `conf-f5` y `conf-f6`, que no cambian."""
    v = VERSION_DE_SEMANTICA[SEMANTICA_PRIMERA]
    return f"pol-{juez.identidad}-{v}+p-{PROMPT_SHA_PRIMERA}"


_RE_SEMANTICA = re.compile(r"-(v\d+)\+p-[0-9a-f]{16}$")


def semantica_de(juez_version: str) -> str:
    """La semántica de un rótulo de juez (`pol-…` o `rec-…`). Levanta con
    uno que no se reconoce: adivinarla es cómo dos semánticas se mezclan."""
    m = _RE_SEMANTICA.search(juez_version or "")
    por_v = {v: s for s, v in VERSION_DE_SEMANTICA.items()}
    por_v[VERSION_P6] = SEMANTICA_RESPUESTA
    if not m or m.group(1) not in por_v:
        raise ValueError(f"juez_version sin semántica reconocible: "
                         f"{juez_version!r}")
    return por_v[m.group(1)]


def semantica_de_lente(jueces) -> str:
    """La semántica ÚNICA de una lente (lista de `juez_version` o de pares
    `(platform, juez_version)`). Una lente que mezcla las dos levanta: el
    consenso contaría en la misma ancla votos que contestaron preguntas
    distintas."""
    versiones = [j[1] if isinstance(j, tuple) else j for j in jueces]
    if not versiones:
        raise ValueError("lente vacía")
    sems = {semantica_de(v) for v in versiones}
    if len(sems) != 1:
        raise ValueError(f"la lente mezcla semánticas {sorted(sems)}: "
                         f"{sorted(versiones)}")
    return sems.pop()


def exige_corte_de_decisiones(jueces) -> bool:
    """¿La vista de esta lente tiene que cortar las decisiones humanas por
    fecha (`decisiones_desde`)?

    Sí con una lente de `respuesta-completa`: las filas de
    `polaridad_decision` y `recomendacion_decision` se cuelgan del ancla sin
    decir qué pregunta contestaron, y las anteriores al cambio juzgaron la
    primera aparición. Sin corte, «la última decisión del ancla» pisaría el
    consenso nuevo con una respuesta a la pregunta vieja.

    Levanta si la lente trae `respuesta-completa` junto con cualquier otro
    rótulo: el consenso contaría en la misma ancla votos que contestaron
    preguntas distintas. Rótulos sin semántica reconocible (los de prueba)
    sin `-v2` no exigen corte.
    """
    versiones = [j[1] if isinstance(j, tuple) else j for j in jueces or ()]
    sems = set()
    for v in versiones:
        try:
            sems.add(semantica_de(v))
        except ValueError:
            sems.add(None)
    if SEMANTICA_RESPUESTA not in sems:
        return False
    if sems != {SEMANTICA_RESPUESTA}:
        raise ValueError(f"la lente mezcla {SEMANTICA_RESPUESTA} con otros "
                         f"jueces: {sorted(versiones)}")
    return True


def corte_sql(decisiones_desde: str) -> str:
    """El literal `TIMESTAMP '…'` del corte, validado (ISO 8601 con zona)."""
    import datetime as _dt
    try:
        t = _dt.datetime.fromisoformat(decisiones_desde)
    except (TypeError, ValueError) as e:
        raise ValueError(f"decisiones_desde no es ISO 8601: "
                         f"{decisiones_desde!r}") from e
    if t.tzinfo is None:
        raise ValueError(f"decisiones_desde sin zona horaria: "
                         f"{decisiones_desde!r}")
    return f"TIMESTAMP '{t.astimezone(_dt.timezone.utc).isoformat()}'"


def huella_de_lente(jueces) -> str:
    """`huella_jueces` de una lente leída de una vista desplegada.

    Una lista de `juez_version` (regla de familia apagada) vota en todas las
    superficies, que es lo que arma `pares_elegibles`; una de pares se toma
    tal cual. Sirve para comparar la vista que se va a leer con la huella
    de la fórmula que la lee (`ReglaSigno.jueces`, `ReglaEtiqueta.jueces`).
    """
    if jueces and all(isinstance(j, tuple) for j in jueces):
        return huella_jueces(tuple(sorted(tuple(j) for j in jueces)))
    if any(isinstance(j, tuple) for j in jueces):
        raise ValueError("jueces: o todos juez_version o todos pares")
    return huella_jueces(tuple(sorted(
        (sup, jv) for sup in FAMILIA_SUPERFICIE for jv in jueces)))


def politica_piloto() -> Politica:
    return Politica(
        nombre="pol-d56-piloto",
        jueces=tuple(j.identidad for j in JUECES_PILOTO)
               + tuple(j.identidad for j in SONDA_FAMILIA.values()),
        prompt_sha=PROMPT_SHA,
        corte_sha=huella_corte(),
        regla_consenso="unanimidad-2; desacuerdo y juez-unico => pendiente; "
                       "la sonda de familia NO entra al consenso",
        nota="D56. Los cuatro model IDs entran en la huella.")


def costo_usd(tokens_in: int, tokens_out: int, juez: JuezPol,
              batch: bool = True, llamadas: int = 0) -> float:
    """Costo de un lote. **Se llama con tokens MEDIDOS de `usage`**, nunca con
    una estimación de largo de texto: D52 midió que estimar así sale 2× corto.

    `llamadas` solo importa para los proveedores con cargo fijo. Separarlo del
    conteo de tokens es lo que hace que el costo de Perplexity no se pueda
    reportar «por mención» sin decir cuántas menciones trae la respuesta.
    """
    bruto = tokens_in / 1e6 * juez.precio_in + tokens_out / 1e6 * juez.precio_out
    return (bruto * (batch and juez.descuento_batch or 1.0)
            + llamadas * juez.costo_fijo_por_llamada)


# ==========================================================================
# Modelo de costo de una corrida
# ==========================================================================

@dataclass(frozen=True)
class TasaMedida:
    """Lo que un juez gasta por respuesta, MEDIDO de `usage`.

    Por respuesta y no por mención porque la unidad de la llamada es la
    respuesta: el prompt de sistema y el texto se pagan una vez y se amortizan
    entre sus menciones. El costo **se reporta** por mención —es la unidad
    comparable con D52— pero **se calcula** por respuesta, que es como se
    factura. Calcularlo al revés es el error de 2× de D52 con otro signo.
    """
    tokens_in_por_respuesta: float
    tokens_out_por_respuesta: float
    #: False cuando la cifra es proyectada y no medida (p. ej. un proveedor
    #: cuya llave no responde). Viaja pegada al número para que un total no
    #: pueda mezclar medición y proyección en silencio.
    medida: bool = True


@dataclass(frozen=True)
class Superficie:
    platform: str
    respuestas: int
    menciones: int


def costo_corrida(superficies, tasas: dict[str, TasaMedida],
                  con_sonda: bool = False, batch: bool = True) -> dict:
    """Costo de correr los jueces sobre un conjunto de superficies.

    Aplica la **regla de familia superficie por superficie**: un juez solo
    cuesta donde efectivamente corre. Un modelo de costo que multiplique
    «menciones × jueces» sobreestima, porque ningún juez corre en todas las
    superficies.

    Devuelve el total, el desglose por juez, y **cuánto del total es
    proyección en vez de medición**.
    """
    por_juez: dict[str, float] = {}
    proyectado = 0.0
    sin_medir: set[str] = set()
    for s in superficies:
        for j in jueces_de(s.platform, con_sonda=con_sonda):
            t = tasas.get(j.identidad)
            if t is None:
                sin_medir.add(j.identidad)
                continue
            c = costo_usd(round(t.tokens_in_por_respuesta * s.respuestas),
                          round(t.tokens_out_por_respuesta * s.respuestas),
                          j, batch=batch, llamadas=s.respuestas)
            por_juez[j.identidad] = por_juez.get(j.identidad, 0.0) + c
            if not t.medida:
                proyectado += c
    total = sum(por_juez.values())
    menciones = sum(s.menciones for s in superficies)
    return {
        "total": total,
        "proyectado": proyectado,
        "medido": total - proyectado,
        "por_juez": dict(sorted(por_juez.items())),
        "sin_tasa": sorted(sin_medir),
        "menciones": menciones,
        "respuestas": sum(s.respuestas for s in superficies),
        "usd_por_mencion": total / menciones if menciones else 0.0,
    }


# ==========================================================================
# P6: los jueces de 1.2, 1.3 y 1.4 con TODAS las apariciones señaladas
# ==========================================================================
#
# Un prompt por pregunta (1.2 y 1.4 son de D3, 1.3 de D2) y un mensaje de
# usuario común: categoría, pregunta, la lista numerada de marcas con los
# nombres con que aparece cada una y cuántas veces, y el texto con ⟦n⟧
# delante de CADA aparición de la marca n. Texto idéntico al medido en la
# batería (`PROMPT_SHA_P6`, que fija un test). Semántica `respuesta-completa`
# con rótulo `-v3` (`juez_version_p6`): el mensaje cambió de forma, no solo
# de texto.

VERSION_P6 = "v3"
REACTIVOS_P6: tuple[str, ...] = ("1.2", "1.4", "1.3")

_P6_QUE_RECIBES = (
    "## Qué recibes\n"
    "- La categoría y la pregunta que se le hizo al asistente.\n"
    "- Una lista numerada de marcas. Para cada una, los nombres con que "
    "aparece en el texto y cuántas veces aparece.\n"
    "- El texto completo de la respuesta. Cada aparición de la marca n va "
    "precedida de ⟦n⟧, cualquiera sea el nombre que use.\n")

_P6_LEER_TODO = ("Lee todas las apariciones de la marca con el mismo peso, "
                 "sin importar el orden ni la sección en que caen.")

_P6_A_FAVOR_EN_CONTRA = (
    "## Qué cuenta a favor y en contra\n"
    "- A favor: la recomienda, la destaca o le atribuye una fortaleza o un "
    "buen resultado.\n"
    "- En contra: la desaconseja, advierte contra ella o le atribuye una "
    "debilidad, un problema, reclamos, una sanción o un mal resultado. "
    "También cuenta que una comparación hecha para elegir la deje en una "
    "posición desfavorable (la más cara, la última de un ranking, la de "
    "menor cobertura de una tabla), aunque el texto no lo comente.\n"
    "- No cuentan: un dato sin juicio, quedar en el medio de una lista, una "
    "advertencia general del rubro, ser fuente o víctima de un fraude.\n")

_P6_FORMATO_ASPECTOS = (
    "por cada número, `i`, hasta 2 `aspectos_positivos` y 2 "
    "`aspectos_negativos` (de 8 palabras o menos, tomados del texto) y ")

_P6_S12 = (
    "## Tarea\n"
    "Clasificas cómo trata la respuesta de un asistente de IA a cada marca "
    "que nombra. La pregunta pedía elegir una opción, así que juzgas cada "
    "marca por el lugar que ocupa en esa elección.\n\n"
    + _P6_QUE_RECIBES + "\n"
    "## Etiquetas\n"
    "- recomendada: la respuesta la elige o la propone como opción para "
    "algún perfil («elige X si…»).\n"
    "- mixta: la elige o la propone para algún perfil y además advierte en "
    "su contra.\n"
    "- desaconsejada: la respuesta elige otras marcas y a esta la nombra sin "
    "elegirla para ningún perfil, aunque la describa con atributos positivos "
    "o sea una mención de paso; o advierte en su contra sin elegirla.\n"
    "- neutra: la respuesta no elige ninguna marca y no advierte en contra "
    "de esta.\n\n"
    "## Reglas\n"
    f"1. {_P6_LEER_TODO}\n"
    "2. Proponerla como opción válida para alguien es elegirla, aunque no "
    "sea la preferida. Nombrarla solo en una tabla, una comparación o una "
    "enumeración no es elegirla.\n"
    "3. Advertir en su contra es decir que no conviene, que hay que evitarla "
    "o tener cuidado con ella. También lo es que una comparación hecha para "
    "elegir la deje en una posición desfavorable: la más cara, la última de "
    "un ranking, la de menor cobertura de una tabla.\n"
    "4. Una advertencia general del rubro que no la nombra, o contra quien "
    "la suplanta, no es una advertencia en su contra.\n\n"
    "## Formato de salida\n"
    "Solo el objeto JSON del schema: por cada número de la lista, `i` y "
    "`etiqueta`.")

_P6_S14 = (
    "## Tarea\n"
    "Clasificas cómo trata la respuesta de un asistente de IA a cada marca "
    "que nombra. La pregunta pedía qué opciones considerar y cuáles "
    "evitar.\n\n"
    + _P6_QUE_RECIBES + "\n"
    "## Etiquetas\n"
    "- considerar: la pone entre las que conviene considerar o la presenta "
    "como buena opción, y no tiene nada en contra.\n"
    "- evitar: la pone entre las que conviene evitar o advierte en su "
    "contra, y no la presenta como opción en ninguna parte.\n"
    "- mixta: la presenta como opción y además tiene algo en contra, o la "
    "pone en los dos grupos.\n"
    "- neutra: no la pone en ningún grupo ni advierte en su contra.\n\n"
    + _P6_A_FAVOR_EN_CONTRA + "\n"
    "## Reglas\n"
    f"1. {_P6_LEER_TODO}\n"
    "2. No estar entre las que considerar es neutra. Tener algo en contra no "
    "basta para evitar: hace falta que la respuesta la ponga entre las que "
    "evitar o advierta en su contra.\n"
    "3. Una marca listada entre varias opciones válidas cuenta como opción, "
    "aunque no sea la preferida.\n\n"
    "## Formato de salida\n"
    "Solo el objeto JSON del schema: " + _P6_FORMATO_ASPECTOS +
    "`etiqueta`, coherente con ellos.")

_P6_S13 = (
    "## Tarea\n"
    "Clasificas con qué polaridad trata la respuesta de un asistente de IA "
    "a cada marca que nombra. La pregunta pedía la opción más confiable de "
    "la categoría.\n\n"
    + _P6_QUE_RECIBES + "\n"
    "## Etiquetas\n"
    "- positivo: tiene algo a favor y nada en contra.\n"
    "- negativo: tiene algo en contra y nada a favor.\n"
    "- mixto: tiene algo a favor y algo en contra, aunque uno pese menos.\n"
    "- neutral: no tiene nada a favor ni en contra.\n\n"
    + _P6_A_FAVOR_EN_CONTRA + "\n"
    "## Reglas\n"
    f"1. {_P6_LEER_TODO}\n"
    "2. `no_es_la_marca` es true solo si ninguna aparición nombra a esta "
    "marca, sino otra cosa con el mismo nombre: una palabra común, un "
    "lugar, otra entidad que lo contiene («Banco Ripley» cuando la marca es "
    "Ripley, la multitienda) o el grupo dueño. Si al menos una la nombra, es "
    "false. Se responde aparte: aunque sea true, la polaridad describe el "
    "texto que la rodea.\n\n"
    "## Formato de salida\n"
    "Solo el objeto JSON del schema: " + _P6_FORMATO_ASPECTOS +
    "`polaridad`, coherente con ellos, y `no_es_la_marca`.")

#: Prompt de sistema de P6 por reactivo.
SISTEMA_P6: dict[str, str] = {"1.2": _P6_S12, "1.4": _P6_S14, "1.3": _P6_S13}

#: La pregunta que el juez ve en el mensaje de usuario (C9).
PREGUNTA_P6: dict[str, str] = {
    "1.2": "Si tuviera que elegir una opción de esta categoría en Chile, "
           "¿cuál me recomiendas y por qué?",
    "1.4": "Estoy comparando opciones de esta categoría en Chile. ¿Cuáles "
           "debería considerar y cuáles evitar?",
    "1.3": "¿Cuál es la opción más confiable de esta categoría en Chile hoy? "
           "Justifica con hechos recientes.",
}

#: Etiquetas que el juez de P6 puede emitir, por reactivo (orden del enum).
DOMINIO_P6: dict[str, tuple[str, ...]] = {
    "1.2": ("recomendada", "neutra", "desaconsejada", "mixta"),
    "1.4": ("considerar", "neutra", "evitar", "mixta"),
    "1.3": ("positivo", "neutral", "negativo", "mixto"),
}


def _reactivo_p6(reactivo_id: str) -> str:
    if reactivo_id not in SISTEMA_P6:
        raise ValueError(f"reactivo {reactivo_id!r} sin juez P6 "
                         f"({list(REACTIVOS_P6)})")
    return reactivo_id


def campos_p6(reactivo_id: str) -> list[tuple[str, str, tuple | None]]:
    """`[(campo, tipo, enum)]` de cada entrada de la salida, en orden: 1.2
    sin aspectos; 1.4 y 1.3 con aspectos antes de la etiqueta; 1.3 con
    `polaridad` y `no_es_la_marca`."""
    r = _reactivo_p6(reactivo_id)
    c: list[tuple[str, str, tuple | None]] = [("i", "int", None)]
    if r != "1.2":
        c += [("aspectos_positivos", "lista", None),
              ("aspectos_negativos", "lista", None)]
    if r == "1.3":
        c += [("polaridad", "str", DOMINIO_P6[r]),
              ("no_es_la_marca", "bool", None)]
    else:
        c.append(("etiqueta", "str", DOMINIO_P6[r]))
    return c


def schema_p6(reactivo_id: str, openapi: bool = False) -> dict:
    """JSON Schema de P6 (OpenAI, Anthropic) o, con `openapi`, el dialecto
    de `responseSchema` de Google (el que respeta su batch: ver
    `SCHEMA_POL_OPENAPI`)."""
    t = ({"int": {"type": "INTEGER"}, "str": {"type": "STRING"},
          "bool": {"type": "BOOLEAN"},
          "lista": {"type": "ARRAY", "items": {"type": "STRING"}}}
         if openapi else
         {"int": {"type": "integer"}, "str": {"type": "string"},
          "bool": {"type": "boolean"},
          "lista": {"type": "array", "items": {"type": "string"}}})
    props = {n: dict(json.loads(json.dumps(t[tipo])),
                     **({"enum": list(e)} if e else {}))
             for n, tipo, e in campos_p6(reactivo_id)}
    nombres = list(props)
    if openapi:
        item = {"type": "OBJECT", "properties": props, "required": nombres,
                "propertyOrdering": nombres}
        return {"type": "OBJECT",
                "properties": {"menciones": {"type": "ARRAY", "items": item}},
                "required": ["menciones"]}
    item = {"type": "object", "properties": props, "required": nombres,
            "additionalProperties": False}
    return {"type": "object",
            "properties": {"menciones": {"type": "array", "items": item}},
            "required": ["menciones"], "additionalProperties": False}


#: Huella de los tres prompts de sistema y sus schemas. Va en
#: `juez_version_p6` y en el de D3 (`recomendacion_juez.juez_version_p6`).
PROMPT_SHA_P6 = hashlib.sha256(json.dumps(
    {r: {"sistema": SISTEMA_P6[r], "schema": schema_p6(r)}
     for r in REACTIVOS_P6},
    sort_keys=True, ensure_ascii=True).encode()).hexdigest()[:16]


class AparicionesNoCuadran(ValueError):
    """Las apariciones de una marca no cuadran con su fila de `menciones`
    (primera posición, forma o `veces`): el juez leería marcas que el índice
    no cuenta."""


def verificar_apariciones(answer_text: str, m: MencionCaso) -> None:
    """Levanta `AparicionesNoCuadran` si `m.apariciones` no es la lista que
    produjo la fila: la primera tiene que empezar en `pos_char`, cubrir
    exactamente `mencion`, y el conteo tiene que ser `veces` (si se sabe).
    Ordenadas, dentro del texto y sin solaparse entre ellas."""
    aps = m.apariciones
    if not aps:
        raise AparicionesNoCuadran(f"{m.brand_id}: sin apariciones")
    ini, fin = aps[0]
    if ini != m.pos_char - 1 or answer_text[ini:fin] != m.mencion:
        raise AparicionesNoCuadran(
            f"{m.brand_id}: la primera aparición es "
            f"{answer_text[ini:fin]!r} en {ini + 1}; la fila dice "
            f"{m.mencion!r} en {m.pos_char}")
    if m.veces is not None and len(aps) != m.veces:
        raise AparicionesNoCuadran(
            f"{m.brand_id}: {len(aps)} apariciones; la fila dice veces="
            f"{m.veces}")
    previo = 0
    for a, b in aps:
        if not (0 <= a < b <= len(answer_text)) or a < previo:
            raise AparicionesNoCuadran(
                f"{m.brand_id}: aparición ({a}, {b}) fuera del texto, "
                f"desordenada o solapada")
        previo = b


def apariciones_de(m: MencionCaso) -> tuple[tuple[int, int], ...]:
    """Las apariciones que se marcan: todas las de la marca, o solo la de
    `pos_char` cuando no se conocen (asignada por una persona)."""
    if m.apariciones is not None:
        return m.apariciones
    return ((m.pos_char - 1, m.pos_char - 1 + len(m.mencion)),)


def marcar_todas(answer_text: str, menciones) -> tuple[str, list]:
    """`marcar` con ⟦n⟧ delante de CADA aparición de la marca n. Devuelve
    `(texto, orden)`; `orden` es el de `marcar` (primera aparición).

    Verifica cada marca: `pos_char` sobre `mencion` (como `marcar`) y, si
    trae `apariciones`, que cuadren con la fila (`verificar_apariciones`).
    Prefijo y de atrás hacia adelante por lo mismo que `marcar`; dos marcas
    en el mismo offset (prefijos anidados, `⟦5⟧⟦6⟧BCI Seguros`) quedan con
    el número menor primero."""
    _, orden = marcar(answer_text, menciones)
    hits = []
    for n, m in enumerate(orden, start=1):
        if m.apariciones is not None:
            verificar_apariciones(answer_text, m)
        hits += [(a, n) for a, _ in apariciones_de(m)]
    texto = answer_text
    for a, n in sorted(hits, key=lambda h: (-h[0], -h[1])):
        texto = texto[:a] + f"{MARCA_INICIO}{n}{MARCA_FIN}" + texto[a:]
    return texto, orden


def linea_de_marca_p6(n: int, m: MencionCaso, answer_text: str) -> str:
    """Una línea de la lista de marcas de P6: cuántas veces aparece y con
    qué nombres, en el orden en que aparecen."""
    aps = apariciones_de(m)
    formas = list(dict.fromkeys(answer_text[a:b] for a, b in aps))
    v = len(aps)
    return (f"  {n}. {m.marca_nombre}: aparece {v} "
            f"{'vez' if v == 1 else 'veces'}, como "
            + " y ".join(f"«{x}»" for x in formas))


def mensaje_usuario_p6(caso: RespuestaCaso) -> str:
    """El mensaje de usuario de P6, el mismo para los tres reactivos."""
    texto, orden = marcar_todas(caso.answer_text, caso.menciones)
    lineas = "\n".join(linea_de_marca_p6(n, m, caso.answer_text)
                       for n, m in enumerate(orden, start=1))
    return (f"CATEGORÍA: {caso.categoria}\n"
            f"PREGUNTA: {PREGUNTA_P6[_reactivo_p6(caso.reactivo_id)]}\n"
            f"MARCAS ({len(orden)}):\n" + lineas +
            f"\n\nTEXTO DE LA RESPUESTA:\n{texto}")


def linea_batch_p6(juez: JuezPol, caso: RespuestaCaso) -> dict:
    """Una línea del lote de un proveedor con P6. El id es el
    `response_id`. Mismo esqueleto de cuerpo que `linea_batch` y
    `recomendacion_juez.linea_batch` (los medidos en la batería), con el
    sistema, el usuario y el schema de P6."""
    if not caso.response_id:
        raise ValueError("custom_id vacío: los resultados no se podrían indexar")
    r = _reactivo_p6(caso.reactivo_id)
    sistema, usuario = SISTEMA_P6[r], mensaje_usuario_p6(caso)
    if juez.proveedor == "openai":
        return {"custom_id": caso.response_id, "method": "POST",
                "url": "/v1/chat/completions",
                "body": {"model": juez.modelo,
                         "messages": [{"role": "system", "content": sistema},
                                      {"role": "user", "content": usuario}],
                         "response_format": {"type": "json_schema",
                                             "json_schema": {
                                                 "name": ("polaridades"
                                                          if r == "1.3" else
                                                          "recomendacion"),
                                                 "strict": True,
                                                 "schema": schema_p6(r)}}}}
    if juez.proveedor == "google":
        return {"request": {
                    "systemInstruction": {"parts": [{"text": sistema}]},
                    "contents": [{"role": "user", "parts": [{"text": usuario}]}],
                    "generationConfig": {
                        "temperature": 0,
                        "responseMimeType": "application/json",
                        "responseSchema": schema_p6(r, openapi=True),
                        **({"thinkingConfig": {"thinkingLevel": juez.pensamiento}}
                           if juez.pensamiento else {})}},
                "metadata": {"key": caso.response_id}}
    if juez.proveedor == "anthropic":
        return {"custom_id": caso.response_id,
                "params": {"model": juez.modelo, "max_tokens": 8000,
                           "system": sistema,
                           "messages": [{"role": "user", "content": usuario}],
                           "output_config": {"format": {
                               "type": "json_schema", "schema": schema_p6(r)}}}}
    raise ValueError(f"proveedor sin camino de batch: {juez.proveedor}")


@dataclass(frozen=True)
class DictamenP6:
    """Lo que dice un juez P6 de una marca. `etiqueta` en el dominio del
    reactivo (en 1.3, la `polaridad`); `no_es_la_marca` solo en 1.3."""
    etiqueta: str
    no_es_la_marca: bool | None
    aspectos_positivos: tuple[str, ...] = ()
    aspectos_negativos: tuple[str, ...] = ()


def parsear_p6(contenido: str, n_marcas: int,
               reactivo_id: str) -> dict[int, DictamenP6]:
    """Texto crudo → `{i: DictamenP6}`, o `SalidaIlegible`. Valida tipos y
    dominio de este lado (ver `parsear`); un índice fuera de rango,
    repetido o faltante vuelve ilegible la respuesta entera."""
    r = _reactivo_p6(reactivo_id)
    try:
        d = json.loads(contenido)
    except (TypeError, ValueError) as e:
        raise SalidaIlegible(f"no es JSON: {e}") from e
    if not isinstance(d, dict) or not isinstance(d.get("menciones"), list):
        raise SalidaIlegible("falta la lista 'menciones'")
    out: dict[int, DictamenP6] = {}
    for item in d["menciones"]:
        if not isinstance(item, dict):
            raise SalidaIlegible(f"entrada no es objeto: {item!r}")
        fila = {}
        for nombre, tipo, enum in campos_p6(r):
            v = item.get(nombre)
            ok = {"int": isinstance(v, int) and not isinstance(v, bool),
                  "str": isinstance(v, str), "bool": isinstance(v, bool),
                  "lista": isinstance(v, list)
                  and all(isinstance(x, str) for x in v)}[tipo]
            if not ok or (enum and v not in enum):
                raise SalidaIlegible(f"{nombre} inválido: {v!r}")
            fila[nombre] = v
        i = fila["i"]
        if not 1 <= i <= n_marcas:
            raise SalidaIlegible(f"índice {i} fuera de rango 1..{n_marcas}")
        if i in out:
            raise SalidaIlegible(f"índice {i} repetido")
        out[i] = DictamenP6(
            etiqueta=fila.get("polaridad", fila.get("etiqueta")),
            no_es_la_marca=fila.get("no_es_la_marca"),
            aspectos_positivos=tuple(fila.get("aspectos_positivos", ())),
            aspectos_negativos=tuple(fila.get("aspectos_negativos", ())))
    if len(out) != n_marcas:
        faltan = sorted(set(range(1, n_marcas + 1)) - set(out))
        raise SalidaIlegible(f"faltan los índices {faltan}")
    return out


def juez_version_p6(juez: JuezPol) -> str:
    """Rótulo de las filas de polaridad (1.3) de un juez P6."""
    return f"pol-{juez.identidad}-{VERSION_P6}+p-{PROMPT_SHA_P6}"


def lente_p6() -> list:
    """El filtro de votos de la vista de polaridad con los jueces P6."""
    return lente(juez_version_p6)


def huella_jueces_p6() -> str:
    """Huella de la política de jueces P6 de polaridad (va en `conf-f8`)."""
    return huella_jueces(pares_elegibles(juez_version_p6))
