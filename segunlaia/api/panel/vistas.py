"""Arma lo que cada vista muestra. Acá viven los anclajes de las ocho reglas.

La idea de este módulo es que las restricciones no queden como notas de
diseño en el front, donde se pierden en la próxima edición, sino como forma
del payload: si el dato dijera otra cosa, el rótulo cambia solo; si una
celda no tiene mención, sale declarada como cero medido y no como hueco; y
el 50 % viaja siempre con su apertura por reactivo al lado.

── DÓNDE VIVE CADA TEXTO ───────────────────────────────────────────────────

Este módulo escribe, además del payload, las frases que EXPLICAN una cifra.
La regla, que vale también para `static/app.js`:

    Si la frase contiene una cifra del dato —o diría otra cosa si el dato
    cambiara— la escribe el SERVIDOR, acá, derivada de esa misma cifra. Si
    solo nombra una parte de la pantalla (un encabezado, un botón, el
    rótulo de un campo) la escribe el FRONT.

El motivo es el mismo que el del rótulo y el del encabezado de corrida, y
está escrito en `app.js`: una frase a mano al lado de un número envejece en
silencio. Nada se pone rojo, la frase sigue sonando bien, y afirma algo que
dejó de ser cierto. Derivada, o es correcta o desaparece.

Dos consecuencias prácticas:

1. **Cada etiqueta derivada viaja en dos tamaños**: `texto`, que es lo que
   entra en una pastilla, y `detalle`, que es la frase entera. Los dos se
   arman acá. El front elige cuál dibuja según el espacio que tenga, pero
   no compone ninguno de los dos: si los compusiera, el día que el cálculo
   cambie habría que acordarse de dos archivos.
2. **El formato de la cifra también vive acá** (`_cifra`), porque la frase
   y su número son una sola cosa. Es la única duplicación que queda con el
   `num()` del front, y es de FORMATO y no de prosa: el front sigue
   formateando las cifras que muestra desnudas, en su columna.

La excepción, declarada: las frases cuyo insumo no es una fila sino el
CONJUNTO que quedó en pantalla —hoy solo la bajada del drill-down— siguen
en el front, porque el servidor no conoce ese conjunto. Eran tres: las
otras dos contaban lo que el ranking unificado tenía a la vista, y se
fueron con esa pantalla.

── UN SOLO NOMBRE POR IDENTIFICADOR ────────────────────────────────────────

Los nombres legibles de plataformas y categorías NO se escriben acá: salen
de `vocabulario.py`, que es el único sitio del panel donde un identificador
se vuelve nombre. Acá solo se los pide y se los pone en el payload, para
que el front no tenga que traducir nada.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

# Importado como MÓDULO, no `from … import NOMBRE_DEL_PANEL`: la lectura
# tardía es lo que permite comprobar en un test que mover ese valor mueve
# todo lo que el usuario ve.
from segunlaia.api import rotulo_del_indice
from segunlaia.api.panel import nombre as nombre_mod
from segunlaia.api.panel import preguntas
from segunlaia.api.panel import respuestas as respuestas_mod
from segunlaia.api.panel import sin_menciones as SM
from segunlaia.api.panel import vocabulario

# Los nombres de las otras dimensiones NO se escriben acá. Salen del único
# mapa del índice (`segunlaia/scoring/dimensiones.py`), presentado por
# `segunlaia/api/rotulo_del_indice.py` — la misma regla que `vocabulario.py`
# tiene para las plataformas, y por el mismo motivo: estaban escritos a mano
# acá y otra vez en `maqueta/visibilidad.yaml`, y dos copias se arreglan de a
# una. El panel llegó a tener ADEMÁS su propio mapa, derivado del campo
# `dimension` de los reactivos —que numera bloques de la batería, no
# dimensiones del índice—: decía cinco donde hay siete y se borró.

# Cuántas respuestas aporta cada superficie, y por lo tanto cuántos valores
# puede tomar `presencia`: hoy **3 respuestas → 4 valores** (1 reactivo × 3
# repeticiones). Dibujarlo como continuo sugiere una precisión que no existe.
#
# Eran 6 mientras la dimensión se calculaba sobre dos reactivos. Cambió con
# el corpus, y por eso es lo ÚLTIMO que se usa: en todas las pantallas el
# número sale de `respuestas` de la propia fila, y esto solo tapa el hueco
# cuando el dato no lo trae. Una constante que se usara primero volvería a
# desincronizarse con el próximo cambio de corpus.
RESPUESTAS_POR_SUPERFICIE = 3

# Los meses escritos a mano, y no con `locale`. Un `es_CL` instalado o no
# instalado cambiaría el texto según la máquina: eso no es derivar del dato,
# es derivar del entorno, y el mismo panel diría cosas distintas en el
# portátil y en Cloud Run.
_MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

# Quien mira este panel está en Chile. `calculado_at` llega en UTC y
# mostrarlo crudo corre la hora —y cerca de medianoche, el día— sin avisar.
_ZONA = "America/Santiago"


def _fecha_legible(cuando: Any) -> str | None:
    """`calculado_at` en castellano y en la hora de Chile, o `None`.

    Tolera basura a propósito: la columna la escribe el pipeline de scoring,
    no este módulo. Si llegara algo que no es una fecha —o una fecha que
    `zoneinfo` no puede mover— el encabezado se calla, que es un resultado
    válido; lo que no puede pasar es que el endpoint que arma el selector de
    categorías se caiga por una etiqueta.
    """
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    if cuando is None:
        return None
    if isinstance(cuando, str):
        try:
            cuando = datetime.fromisoformat(cuando.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(cuando, datetime):
        return None
    try:
        # Un naive se lee como UTC y NO como hora local: BigQuery entrega
        # TIMESTAMP en UTC, y asumir la hora de la máquina movería el
        # encabezado según dónde corra el servidor.
        if cuando.tzinfo is None:
            cuando = cuando.replace(tzinfo=timezone.utc)
        local = cuando.astimezone(ZoneInfo(_ZONA))
    except Exception:
        return None
    return (
        f"{local.day} de {_MESES[local.month - 1]} de {local.year} "
        f"a las {local:%H:%M}"
    )


def corrida(run_id: Any, calculado_at: Any) -> dict[str, Any]:
    """De qué corrida son estas cifras y cuándo se calcularon — DERIVADO.

    El encabezado del panel decía `"batería Alpha · dimensión Visibilidad"`
    escrito a mano en el JS: sin fecha, sin identificador, y en el único
    elemento que se llama `corrida`. Es el string fijo que ese archivo tiene
    prohibido, y por la misma razón que las cifras de sus frases derivadas:
    **estas cifras ya cambiaron dos veces en un día** —por el recálculo del
    percentil y por la repoblación de la tabla— y viene una tercera por la
    corrección del matcher. Una etiqueta escrita en prosa envejece en
    silencio: nada se pone rojo y la frase sigue sonando bien.

    El `texto` se arma acá y no en el navegador por lo mismo que el rótulo:
    cómo se dice vive una sola vez, del lado del servidor. El dato crudo
    viaja al lado para quien automatice, así nadie tiene que volver a
    parsear la frase para saber de cuándo son las cifras.

    Degrada por partes: con corrida y sin fecha todavía hay algo verdadero
    que decir, y sin ninguna de las dos el texto es `None` — el encabezado
    desaparece en vez de quedar como un hueco que parece estar cargando.
    """
    fecha = _fecha_legible(calculado_at)
    partes = []
    if run_id:
        partes.append(f"corrida {run_id}")
    if fecha:
        partes.append(f"calculada el {fecha}")
    crudo = calculado_at
    if crudo is not None and not isinstance(crudo, str):
        crudo = getattr(crudo, "isoformat", lambda: None)()
    return {
        "run_id": run_id or None,
        # El ISO solo si de verdad era una fecha: publicar la basura cruda
        # sería mandarla a la pantalla por la puerta de atrás.
        "calculado_at": crudo if fecha else None,
        "texto": " · ".join(partes) if partes else None,
    }


# Más allá de esto un identificador deja de leerse de un vistazo y empieza a
# empujar al resto del encabezado. **No es un corte de información**: el
# valor ENTERO viaja igual en `valor`, y el front lo deja a un hover. Un
# rótulo truncado sin salida al valor completo es decorativo — dice que hay
# una versión sin dejar comprobar cuál.
LARGO_LEGIBLE = 28


def _abreviado(valor: str) -> str:
    """Un identificador largo, acortado por el MEDIO.

    Por el medio y no por la cola a propósito: estos identificadores se
    distinguen entre sí por las dos puntas —el prefijo dice de qué familia
    es (`alias-v4+u-`) y la cola es el hash que cambia—, así que cortar la
    cola dejaría dos versiones distintas viéndose idénticas en pantalla.
    Eso es exactamente el falso verde que este rótulo viene a evitar: quien
    mira el encabezado para comprobar qué se desplegó vería el valor que
    esperaba sobre el valor equivocado.
    """
    if len(valor) <= LARGO_LEGIBLE:
        return valor
    return f"{valor[:LARGO_LEGIBLE - 10]}\u2026{valor[-8:]}"


class _Ausente:
    """«El store no sabe declarar este campo», que **no** es «el campo vale
    `None`».

    Existe por `supresiones_version` y por nada más. Para los otros dos
    campos `None` es ausencia y basta con mirarlo; para éste `None` es un
    VALOR —la versión de las filas calculadas antes de que existiera la
    revisión humana— y colapsarlo con la ausencia tendría una consecuencia
    concreta: el store estático del modo demo, que nunca consultó nada,
    diría «sin revisar» sobre una tabla que no miró. Eso es afirmar de más
    en la línea del encabezado que existe justamente para no afirmar de más.
    """

    def __repr__(self) -> str:  # pragma: no cover - solo para diagnósticos
        return "AUSENTE"

    def __bool__(self) -> bool:  # pragma: no cover
        return False


#: El centinela, para que `app.py` pueda pasarlo en el `getattr`.
AUSENTE = _Ausente()

#: Lo que se dibuja cuando la tabla **no declara** versión de supresiones.
#:
#: `NULL` y `sup-0+…` son OPUESTOS y no sinónimos: `NULL` dice «nadie
#: revisó» y `sup-0+…` dice «alguien revisó y no había nada que suprimir».
#: Numéricamente coinciden, así que nada en la pantalla los distingue salvo
#: este rótulo — y la diferencia es información real sobre cuánta confianza
#: merece la cifra de al lado. Quedarse en blanco sería borrarla.
SIN_REVISAR = "sin revisar"

#: Y lo que se dice al lado, para que el rótulo no afirme de más. `NULL` no
#: dice que haya menciones mal atribuidas: dice que **nadie miró**. Las dos
#: lecturas son distintas y sólo una es cierta.
DETALLE_SIN_REVISAR = (
    "La tabla no declara versión de supresiones: estas cifras se calcularon "
    "sin que nadie confirmara a mano qué menciones no son la marca. No dice "
    "que las haya; dice que no se revisó. «Revisado y sin nada que suprimir» "
    "se vería como sup-0+…"
)

#: Y cuando sí hay versión. Dice qué ES el identificador, no qué tan bueno
#: es el dato: cuántas supresiones trae está en el propio rótulo (`sup-N+…`)
#: y el panel no lo reinterpreta.
DETALLE_CON_VERSION = (
    "Conjunto de supresiones humanas vigente al calcular estas cifras: "
    "menciones que una persona confirmó que no son la marca y que por eso "
    "no cuentan."
)

# Los campos de la identidad de la medición que el encabezado de corrida NO
# declara ya. `run_id` no se repite acá: va en `corrida`, en la línea de
# arriba del mismo encabezado y leído del mismo store. Un identificador
# escrito en dos sitios de la misma pantalla es un identificador que algún
# día va a decir dos cosas.
#
# `supresiones_version` está por por C11: determina la medición
# —una supresión mueve la presencia, que está publicada— exactamente igual
# que las otras dos, así que una cifra sin ella a la vista es una cifra sin
# predicado.
_ROTULOS = (
    ("matcher_version", "matcher"),
    ("escenario_pesos", "pesos"),
    ("supresiones_version", "supresiones"),
)


def medicion(
    matcher_version: Any,
    escenario_pesos: Any,
    supresiones_version: Any = AUSENTE,
) -> dict[str, Any]:
    """Con qué matcher, qué escenario de pesos y qué supresiones está
    midiendo ESTE panel.

    **Por qué va en pantalla y no solo en la configuración del despliegue**
   . Fijar las tres variables en configuración versionada
    *impide* que un despliegue salga apuntando a una medición distinta de la
    que alguien cree. Mostrarlas permite *detectar* que igual pasó: por un
    `--set-env-vars` a mano, por un rollback a una revisión vieja, por una
    variable cambiada en la consola. Las dos son necesarias y ninguna
    reemplaza a la otra — la primera no avisa cuando se la saltan, la
    segunda no evita nada.

    De ahí sale la única regla dura de esta función: **lo que recibe es el
    valor EFECTIVO del store**, el que se usó para consultar, no la
    constante de `store.py`. Un rótulo que reimporta la constante muestra
    siempre lo que el código cree y nunca lo que el servicio hace, que es
    el falso verde en su forma más pura: se ve un rótulo verde justo cuando
    hay algo que detectar.

    Degrada por partes, igual que `corrida`: lo que el store no sabe
    declarar sale en `faltan` y no se dibuja. Un hueco con forma de
    identificador se lee como «esto es la versión» y sería peor que nada.

    **`supresiones_version` tiene una regla propia, y es la razón de
    `AUSENTE`.** Para los otros dos campos `None` significa «el store no
    sabe»: se callan. Para éste `None` es un VALOR —ninguna supresión
    aplicada, porque la fila es anterior a la revisión humana— y callarse
    sería borrar la única señal que separa «nadie revisó» de «se revisó y no
    había nada». Por eso el que no sabe se marca con `AUSENTE` y el que vale
    `None` se dibuja, diciendo `sin revisar`.
    """
    campos: list[dict[str, Any]] = []
    faltan: list[str] = []
    brutos = {
        "matcher_version": matcher_version,
        "escenario_pesos": escenario_pesos,
        "supresiones_version": supresiones_version,
    }
    for clave, rot in _ROTULOS:
        bruto = brutos[clave]
        es_supresiones = clave == "supresiones_version"
        if isinstance(bruto, _Ausente):
            faltan.append(clave)
            continue
        if es_supresiones and bruto is None:
            # El caso de HOY. No es un identificador, así que no se dibuja
            # como tal: `literal` le dice al front que no lo ponga en
            # monoespaciado, para que nadie lo lea como una versión llamada
            # «sin revisar» ni lo compare carácter a carácter contra el YAML
            # de despliegue.
            campos.append({
                "clave": clave,
                "rotulo": rot,
                "valor": SIN_REVISAR,
                "breve": SIN_REVISAR,
                "abreviado": False,
                "literal": True,
                "detalle": DETALLE_SIN_REVISAR,
            })
            continue
        if bruto is None or str(bruto) == "":
            faltan.append(clave)
            continue
        valor = str(bruto)
        breve = _abreviado(valor)
        campos.append({
            "clave": clave,
            "rotulo": rot,
            # El valor COMPLETO viaja siempre, abreviado o no: es lo que el
            # front pone a un hover y lo que lee quien automatice.
            "valor": valor,
            "breve": breve,
            "abreviado": breve != valor,
            "literal": False,
            "detalle": DETALLE_CON_VERSION if es_supresiones else None,
        })
    return {
        "campos": campos,
        "faltan": faltan,
        # La frase entera, sin abreviar: es la que se compara contra lo que
        # dice la configuración del despliegue.
        "texto": " \u00b7 ".join(
            f"{c['rotulo']} {c['valor']}" for c in campos) or None,
    }


# ── El veredicto del offset ──────────────────────────────────────────────

#: Lo que el chip del veredicto comprueba, y lo que NO. Va al `title` y al
#: `aria-label`, pegado al rótulo, porque un chip que afirma algo sin decir
#: sobre qué corpus y con qué predicado lo afirma invita a leerlo más ancho
#: de lo que es — que es exactamente el modo de falla que este chip vino a
#: evitar.
ALCANCE_DEL_VEREDICTO = (
    "Comprueba UNA cosa: que `SUBSTR(answer_text, pos_char, LENGTH(mencion))` "
    "sea la propia mención, sobre el corpus que el drill-down renderiza. "
    "NO dice que el render emita cada mención de una pieza —eso se mide "
    "pasándolas por el renderer, en "
    "`test_el_render_emite_cada_mencion_viva_de_una_pieza`— ni que el tramo "
    "que guardó el matcher sea de verdad la marca."
)

#: Y lo que se dice cuando la medición no permite concluir. Son dos
#: respuestas distintas y se escriben distinto a propósito: «no se cumple»
#: es un hallazgo sobre el dato, «no se pudo comprobar» es un hallazgo sobre
#: la medición, y confundirlos es publicar un verde falso o un rojo falso.
_NO_SE_PUDO = "el pos_char no se pudo comprobar"


def veredicto_del_offset(fila: dict) -> dict[str, Any] | None:
    """El chip que el panel publica sobre la medición de la invariante.

    **El rótulo y el veredicto dicen lo MISMO, y ese mismo es lo que se
    midió.** El bool lo calcula `store.resumir_invariante` y viaja en la
    fila como `cada_offset_apunta_a_su_mencion`; acá no se recalcula el
    criterio —eso sería una segunda copia del criterio en otro archivo— sino
    que se le pone en palabras lo que la consulta comprobó, con las cifras
    DERIVADAS de la misma fila.

    Tres textos y no dos, porque hay tres estados y uno de ellos se suele
    perder:

    * **se comprobó y da cero** — «las N menciones caen donde dice su
      offset»;
    * **se comprobó y NO da cero** — «M de N menciones no caen donde dice su
      offset». Es un hallazgo sobre el DATO;
    * **no se pudo comprobar** — la medición no miró ninguna mención, o un
      control de la consulta no se detectó. Es un hallazgo sobre la
      MEDICIÓN, y decirlo como «no se cumple» sería publicar un rojo que
      señala al lugar equivocado.

    Ninguna cifra está escrita acá: todas salen de la fila medida. Si la
    fila no trae la medición, devuelve `None` y el chip no se dibuja — un
    chip vacío se lee como «verificado».
    """
    if not fila:
        return None
    menciones = fila.get("menciones")
    malas = fila.get("offset_que_no_apunta_a_la_mencion")
    ok = bool(fila.get("cada_offset_apunta_a_su_mencion"))
    if menciones is None or malas is None:
        return None
    if ok:
        # **Se nombra la COLUMNA, no «la invariante».** El rótulo tiene que
        # poder comprobarse leyendo la consulta que lo calcula, y lo que la
        # consulta compara es `SUBSTR(answer_text, pos_char, LENGTH(mencion))`
        # contra `mencion`. «La invariante se cumple» no se puede comprobar
        # leyendo nada.
        texto = (
            f"el pos_char de "
            f"{_plural(menciones, 'mención cae', 'menciones cae')} sobre su "
            "propia mención"
        )
    elif menciones > 0 and malas > 0:
        texto = (
            f"el pos_char de {malas} de {menciones} menciones NO cae sobre "
            "su mención"
        )
    else:
        # Ni cumplida ni violada: la medición no concluye. Se nombra el
        # motivo, que es lo que decide a quién le toca el trabajo.
        texto = f"{_NO_SE_PUDO}: {_por_que_no_concluye(fila)}"
    return {
        "ok": ok,
        "texto": texto,
        "detalle": ALCANCE_DEL_VEREDICTO,
    }


def _por_que_no_concluye(fila: dict) -> str:
    """Por qué la medición no alcanza para concluir. Nombra, no cuenta.

    Las condiciones viven en `store.resumir_invariante`; acá se las nombra
    para poder decir CUÁL cayó. Si un día el criterio suma una condición que
    esta lista no tiene, el texto lo dice en vez de callarse.
    """
    if not fila.get("menciones", 0) > 0:
        return "no se miró ninguna mención"
    for clase in ("markdown", "offset"):
        puestos = fila.get(f"controles_{clase}")
        if not puestos:
            return f"la consulta no puso ningún control de {clase}"
        if fila.get(f"control_{clase}_detectado") != puestos:
            return (
                f"un control de {clase} no se detectó, así que el cero de al "
                "lado no prueba nada"
            )
    return (
        "el criterio de `store.resumir_invariante` exige algo que este "
        "rótulo no sabe nombrar"
    )


def _dimensiones_con_pin() -> list[str]:
    """Las dimensiones que la medición publicada tiene (pin de fórmula): las
    de `store.FORMULA_VERSION` y la Recomendación cuando su pin tenga valor."""
    from segunlaia.api.panel import store as store_mod

    claves = list(store_mod.FORMULA_VERSION)
    if store_mod.FORMULA_VERSION_RECOMENDACION:
        claves.append(store_mod.DIMENSION_RECOMENDACION)
    return claves


def rotulo(filas: list[dict], tambien: Sequence[str] = ()) -> dict[str, Any]:
    """El rótulo de «1 de N dimensiones», DERIVADO de las filas mostradas.

    No es un string fijo: sale de `dimension` y `dimensiones_del_indice`,
    que C11 pone en cada fila justamente para que una consulta suelta sea
    auto-descriptiva. Si el dato cambiara, el rótulo lo sigue solo — esa es
    la diferencia entre un rótulo y un ancla.

    Si las filas no coinciden entre sí, se declara el desacuerdo en vez de
    elegir una: un panel que muestra «1 de 5» sobre datos que dicen otra
    cosa es peor que uno que dice que no sabe.

    `tambien` son las otras dimensiones que ESTA pantalla muestra (la ficha
    de marca muestra Confiabilidad y, si hay datos, Recomendación): se dicen
    aparte. Aparte de eso, **ninguna dimensión con pin publicado se cuenta
    como «no medida»** en ninguna pantalla, la muestre o no.
    """
    dims = {f.get("dimension") for f in filas if f.get("dimension") is not None}
    totales = {
        f.get("dimensiones_del_indice")
        for f in filas
        if f.get("dimensiones_del_indice") is not None
    }
    if len(dims) != 1 or len(totales) != 1:
        return {
            "coherente": False,
            "dimension": None,
            "total": None,
            "faltan": None,
            "otras": [],
            "texto": "No se puede declarar qué parte del índice es esto: "
            "las filas no coinciden en su dimensión.",
        }
    dim = next(iter(dims))
    total = next(iter(totales))
    faltan = max(int(total) - 1, 0)
    # El mapa decide si se puede enumerar, y se calla en los dos casos en
    # que nombrarlas sería mentir: un total que el mapa no cubre o una
    # dimensión medida que el mapa no conoce (la lista incluiría a la que se
    # está mirando). Las dos salen en `[]`, y entonces el rótulo dice el
    # número y no enumera.
    #
    # HOY SE ESTÁ DISPARANDO EL PRIMER CASO, y es correcto: C11 declara
    # `dimensiones_del_indice = 5` porque se calculó con el modelo viejo, y
    # el mapa del índice tiene 7. El rótulo dice el total que trae el dato y
    # no nombra ninguna. Vuelve a enumerar solo el día que C11 escriba 7 —
    # sin tocar este archivo.
    otras = rotulo_del_indice.otras_dimensiones(dim, total)
    nombre = str(dim).capitalize()
    actual = rotulo_del_indice.dimension_de(dim)

    def _nombres(claves) -> list[str]:
        """Los nombres de esas dimensiones, sin repetir y sin la que se mira."""
        out: list[str] = []
        for t in claves:
            d = rotulo_del_indice.dimension_de(t)
            if d is not None and d.nombre not in out and (
                    actual is None or d.clave != actual.clave):
                out.append(d.nombre)
        return out

    # Si el mapa no conoce la dimensión que se mira, no se puede saber cuál de
    # las demás excluir: no se descuenta nada (misma guarda que `otras`).
    vistas_aqui = _nombres(tambien) if actual is not None else []
    # Una dimensión con pin publicado ESTÁ medida, la muestre o no esta
    # pantalla: no puede figurar entre las «no medidas».
    medidas = _nombres(_dimensiones_con_pin()) if actual is not None else []
    descontadas = vistas_aqui + [n for n in medidas if n not in vistas_aqui]
    faltan = max(faltan - len(descontadas), 0)
    otras = [o for o in otras if o not in descontadas]
    aparte = (" Esta ficha muestra además "
              + rotulo_del_indice.enumeradas(vistas_aqui, minuscula=True) + "."
              if vistas_aqui else "")
    if faltan == 0:
        cola = ""
    elif otras:
        cola = "Las otras " + _numero(faltan) + " no están medidas: " + ", ".join(otras) + "."
    else:
        # El número en PALABRAS, igual que en la primera mitad de la frase:
        # «1 de las cinco dimensiones del índice. Las otras 4 no están
        # medidas» mezcla palabra y cifra en una sola oración. Esta rama
        # dejó de ser teórica el día que el mapa pasó a 7, así que la frase
        # que un cliente lee hoy es esta.
        cola = f"Las otras {_numero(faltan)} no están medidas."
    return {
        "coherente": True,
        "dimension": dim,
        "total": int(total),
        "faltan": faltan,
        "otras": otras,
        "tambien": vistas_aqui,
        # El nombre del panel sale de `nombre.py`, igual que el de la
        # plantilla: está en prueba y tiene que moverse de un solo lugar. Lo
        # que NO cambia es la derivación —`dimension` y
        # `dimensiones_del_indice` siguen saliendo de las filas mostradas—:
        # esto es una palabra del texto, no una pieza del cálculo.
        "texto": f"{nombre} — 1 de las {_numero(int(total))} dimensiones "
        f"del índice {nombre_mod.NOMBRE_DEL_PANEL}.{aparte}"
        + (f" {cola}" if cola else ""),
    }


def _numero(n: int) -> str:
    """Los números en palabras viven en `rotulo_del_indice.py`: la
    no-promesa de la maqueta cuenta lo mismo que este rótulo y contaba con su
    propia tabla."""
    return rotulo_del_indice.palabra(n)


def _cifra(v: Any, decimales: int = 1) -> str:
    """Una cifra como se lee en Chile: coma decimal, sin separador de miles.

    Espeja al `num()` del front a propósito. La duplicación es de FORMATO y
    no de prosa: acá se formatea la cifra que va DENTRO de una frase, y una
    frase con su número son una sola cosa — partirlas obligaría al front a
    volver a componer la frase, que es justo lo que este módulo vino a
    evitar.
    """
    if v is None:
        return "—"
    try:
        return f"{float(v):.{decimales}f}".replace(".", ",")
    except (TypeError, ValueError):
        return "—"


def _plural(n: int, singular: str, plural: str) -> str:
    """«1 marca» / «2 marcas», para que la concordancia salga del dato.

    No es cosmética: la pantalla decía «Las otras 1 también están acá» y
    «las 1 marcas que encabezan su categoría». Una frase mal concordada se
    lee como un error del panel, y quien la lee deja de confiar en la cifra
    que la acompaña.
    """
    return f"{n} {singular if n == 1 else plural}"


def medida(fila: dict) -> dict[str, Any]:
    """Un puntaje, con lo que hace falta para NO leerlo mal.

    `cero_medido` es la pieza: un 0 significa que ninguna de las respuestas
    de su categoría nombró a la marca. Es una observación, no un hueco.
    Viaja declarado para que el front pueda dibujarlos distinto en vez de
    mandar los dos a la misma celda vacía. **Cuántas respuestas eran viaja
    al lado**, en `respuestas`, y no escrito en esta frase: ya cambió de 36
    a 18 cuando el corpus pasó a un reactivo.
    """
    vis = fila.get("puntaje")
    resp = fila.get("respuestas")
    return {
        "valor": vis,
        "respuestas": resp,
        "cero_medido": vis == 0 and bool(resp),
        "sin_dato": vis is None,
    }


def posicion(fila: dict) -> dict[str, Any]:
    """El puesto, SIEMPRE con el tamaño de su categoría y su grupo de empate.

    «1º» solo no dice nada; «1º de 11» sí. El puesto sigue el puntaje: solo
    comparten puesto las marcas con exactamente el mismo puntaje (`empatada_con`
    son esas marcas), y el siguiente puesto salta (1, 1, 3). No hay margen.

    El puesto sirve para mostrar UNA medición, nunca para seguir un cambio: por
    eso acá no hay ni delta, ni flecha, ni posición anterior.
    """
    if fila.get("sin_menciones"):
        return {
            "puesto": None,
            "de": None,
            "de_texto": None,
            "sin_menciones": True,
            "empatada_con": [],
            "hay_empate": False,
            "texto": SM.ROTULO,
            "detalle": (
                "Ninguna respuesta de la IA nombró a esta marca en las "
                "preguntas de esta dimensión, así que no tiene puesto."),
            "texto_empate": None,
            "detalle_empate": None,
        }
    empatadas = list(fila.get("empatada_con") or [])
    puesto = fila.get("posicion_categoria")
    de = SM.de_del_puesto(fila)
    return {
        "puesto": puesto,
        "de": de,
        "sin_menciones": False,
        "empatada_con": empatadas,
        "hay_empate": bool(empatadas),
        "de_texto": SM.de_texto(de) if de else None,
        "texto": SM.texto_del_puesto(puesto, de) if puesto and de else None,
        "detalle": (
            f"Puesto {puesto} entre las {de} marcas de su categoría que las "
            "respuestas nombran. Muestra esta medición, no un cambio."
            if SM.DE_CUENTA_SOLO_CON_MENCIONES else
            f"Puesto {puesto} entre las {de} marcas de su categoría. Muestra "
            "esta medición, no un cambio."
        ) if puesto and de else None,
        # El empate, dicho con un sustantivo y con la concordancia sacada
        # del dato: «empatada con 1» no dice con 1 qué.
        "texto_empate": (
            "empatada con " + _plural(len(empatadas), "marca", "marcas")
        ) if empatadas else None,
        "detalle_empate": _detalle_de_empate(puesto, empatadas)
        if empatadas else None,
    }


def _detalle_de_empate(puesto: Any, empatadas: list) -> str:
    con = (
        "otra marca" if len(empatadas) == 1
        else f"otras {len(empatadas)} marcas"
    )
    return (
        f"Comparte el puesto {puesto} con {con}: tienen exactamente el mismo "
        "puntaje."
    )


def cabecera_de_categoria(filas: list[dict]) -> str | None:
    """La bajada de la ficha de categoría — DERIVADA: lleva el tamaño de la
    categoría y dice cómo se ordena. El front no compone ninguna cifra."""
    if not filas:
        return None
    if filas[0].get("categoria_marcas") is None:
        return None
    # Las que se muestran: una marca que ninguna respuesta nombró en las tres
    # dimensiones ya no viene en `filas`.
    de = len(filas)
    sin = sum(1 for f in filas if f.get("sin_menciones"))
    texto = (
        f"{_plural(int(de), 'marca', 'marcas')}. Se ordenan por puntaje; solo "
        "comparten puesto las que tienen exactamente el mismo.")
    if sin:
        texto += (
            f" {_plural(sin, 'marca', 'marcas')} sin menciones "
            f"{'va' if sin == 1 else 'van'} al final, sin puesto.")
    return texto


def percentil(fila: dict) -> dict[str, Any]:
    """El percentil, dicho sin la palabra «percentil» y con su base al lado.

    En pantalla era `pct 96,9`: abreviado y sin decir de qué. Y el número
    engaña por una razón que no se ve en él — se calcula sobre las marcas
    de SU categoría, que en varias son tres. Con tres marcas el percentil
    solo puede tomar tres valores, y un puesto de diferencia son 33,3
    puntos: la precisión que sugiere el decimal no existe.

    Por eso el salto por puesto se DERIVA del tamaño de la categoría en vez
    de advertirse en general: con 16 marcas la advertencia sobra, con 3 es
    la mitad de lo que hay que saber.
    """
    valor = fila.get("percentil_en_categoria")
    # La base es la del cálculo: con la regla de las marcas sin menciones, el
    # percentil se mide entre las nombradas.
    de = fila.get("marcas_con_menciones", fila.get("categoria_marcas"))
    if valor is None:
        return {"valor": None, "de": de, "texto": None, "detalle": None}
    salto = round(100 / de, 1) if de else None
    detalle = (
        f"Le gana al {_cifra(valor)} % de las {de} marcas de su categoría."
        if de else f"Le gana al {_cifra(valor)} % de su categoría."
    )
    if salto is not None and de and de <= 8:
        detalle += (
            f" Ojo con el tamaño: con {de} marcas el percentil solo puede "
            f"tomar {de} valores, así que un puesto de diferencia son "
            f"{_cifra(salto)} puntos."
        )
    detalle += (
        " Dice cuánto de su categoría le ganó, no cuánto la nombran: para eso "
        "está el puntaje, que va siempre al lado."
    )
    return {
        "valor": valor,
        "de": de,
        "texto": f"le gana al {_cifra(valor)}%",
        "detalle": detalle,
    }


def _peso(peso: Any, es_juicio: bool) -> dict[str, Any]:
    """La etiqueta del peso de una superficie — DERIVADA de `peso_es_juicio`.

    Un peso de juicio no dice «decidido», que en castellano se lee como
    *confirmado*, o sea lo contrario de lo que el campo dice: que ese peso
    **no se midió**. La etiqueta dice las dos cosas que hacen falta —de
    dónde sale y de dónde NO— y conserva el número, porque cuánto vale esa
    decisión es lo que el lector tiene que poder juzgar.

    Un peso medido dice que sale de la Encuesta Descifra. Hoy los seis de
    D y de E son medidos, así que la rama de juicio no se usa.

    El caso normal no lleva etiqueta de origen, por lo mismo que las
    fuentes `no_requeria`: marcar los cinco medidos convertiría la señal en
    ruido y dejaría al sexto sin destacar. El origen de los cinco está en
    su `detalle`, a un hover.
    """
    cifra = _cifra((peso or 0) * 100)
    if es_juicio:
        return {
            "peso_texto": f"peso {cifra}% · a criterio, no medido",
            "peso_detalle": (
                f"Este {cifra} % no sale de una medición: lo fijó alguien a "
                "criterio. La Encuesta Descifra de uso de plataformas —de donde salen "
                "los otros cinco pesos— le habría dado cero por construcción, "
                "porque pregunta qué herramienta usa uno y esta superficie es "
                "pasiva: aparece dentro de la búsqueda y nadie la elige. Darle "
                "cero habría sido tan discutible como darle esto, y por eso "
                "la decisión se declara en vez de disimularse."
            ),
        }
    return {
        "peso_texto": f"peso {cifra}%",
        "peso_detalle": (
            f"Este {cifra} % sale de la Encuesta Descifra de uso de plataformas: cuánta "
            "gente declara usar cada una. Es una medición, no una decisión."
        ),
    }


def superficie(s: dict, apertura: list[dict] | None = None) -> dict[str, Any]:
    """Una superficie, con la presencia como CONTEO y su apertura.

    Dos cosas que no se pueden dibujar de otra manera:

    1. `presencia` toma pocos valores, porque cada superficie aporta un
       puñado de respuestas. Por eso viaja `apariciones` sobre `respuestas`
       y no un porcentaje suelto: un 1 de 3 es un conteo, y una barra
       continua al 33 % promete una precisión que no existe. **Cuántas son
       sale del dato**, no de esta docstring: con los dos reactivos de antes
       eran 6 y hoy son 3.

    2. Un valor a media asta casi nunca significa que el modelo dude. En las
       celdas que están en la mitad, las apariciones suelen estar
       concentradas en un solo reactivo: el modelo es perfectamente
       consistente y lo que pasa es que las preguntas convocan marcas
       distintas. Por eso la apertura por reactivo va al lado, y por eso
       `concentrada` se calcula acá y no se deja librado al que dibuja.

       **Con un solo reactivo la concentración no existe** y `concentrada`
       sale `False` sola: no hay otra pregunta en la que no aparecer. La
       frase que la explica también se deriva, con el conteo del dato
       adentro, en vez de decir «las dos preguntas» desde el front.
    """
    resp = s.get("respuestas") or RESPUESTAS_POR_SUPERFICIE
    pres = s.get("presencia") or 0.0
    apariciones = round(pres * resp / 100)
    por_reactivo = sorted(
        (
            {
                "reactivo_id": a["reactivo_id"],
                "numero": respuestas_mod.numero_de(a["reactivo_id"]),
                "apariciones": a["apariciones"],
                "respuestas": a["respuestas"],
            }
            for a in (apertura or [])
            if a.get("plataforma") == s.get("plataforma")
        ),
        key=lambda a: a["numero"],
    )
    concentrada = None
    if por_reactivo and apariciones > 0:
        con_algo = [a for a in por_reactivo if a["apariciones"] > 0]
        concentrada = len(con_algo) == 1 and len(por_reactivo) > 1
    juicio = bool(s.get("peso_es_juicio"))
    return {
        "plataforma": s.get("plataforma"),
        # El nombre de producto, pedido a `vocabulario`: la pantalla no
        # tiene por qué decir `google_ai_mode`. Sin nombre declarado vuelve
        # el identificador, que es feo pero verdadero.
        "nombre": vocabulario.nombre_de_plataforma(s.get("plataforma")),
        "peso": s.get("peso"),
        "peso_es_juicio": juicio,
        **_peso(s.get("peso"), juicio),
        "puntaje": s.get("puntaje"),
        "apariciones": apariciones,
        "respuestas": resp,
        "presencia": s.get("presencia"),
        "prominencia": s.get("prominencia"),
        # `prominencia` es NULL cuando la marca no apareció en ninguna de
        # las respuestas de la celda. No es un 0: es que la pregunta «qué tan
        # arriba sale cuando sale» no tiene respuesta porque no salió.
        "prominencia_no_aplica": s.get("prominencia") is None,
        "por_reactivo": por_reactivo,
        "concentrada_en_un_reactivo": concentrada,
        # La frase entera, derivada, con el conteo de reactivos adentro. El
        # front la pide; no la compone. Era un texto fijo que decía «las dos
        # preguntas» y con un solo reactivo habría quedado mintiendo en una
        # rama que ya no se dibuja.
        "texto_concentrada": "concentrada en una pregunta" if concentrada else None,
        "detalle_concentrada": _detalle_de_concentracion(por_reactivo)
        if concentrada else None,
    }


def _detalle_de_concentracion(por_reactivo: list[dict]) -> str:
    """Por qué un valor a media asta no es duda del modelo.

    Lleva el conteo de reactivos adentro, así que la escribe el servidor
    como el resto de las frases con cifras de este módulo.
    """
    cuantos = len(por_reactivo)
    return (
        f"Las apariciones están todas en {_plural(1, 'pregunta', 'preguntas')} "
        f"de las {_numero(cuantos)} y ninguna en las otras. El modelo no "
        "duda: es consistente, y lo que pasa es que las preguntas convocan "
        "marcas distintas. No se lee como «la nombra la mitad de las veces»."
    )


def corpus(fila: dict, superficies: list[dict],
           apertura: list[dict]) -> dict[str, Any]:
    """Sobre cuántas respuestas se calculó esto, y de dónde salen — DERIVADO.

    La frase de la ficha era **mitad derivada y mitad escrita a mano**: el
    conteo salía del dato y el «2 reactivos» estaba en el JS. Mientras el
    corpus fue de dos reactivos nadie lo notó, porque los dos lados decían lo
    mismo. Con el corpus de uno, la pantalla habría dicho «Sobre 18
    respuestas: 6 superficies × 2 reactivos × 3 repeticiones» —una
    multiplicación que da 36— **con la aritmética rota a la vista del
    cliente**.

    Los tres factores salen del dato:

    * **superficies**, de cuántas trae la ficha;
    * **reactivos**, de cuántos distintos aparecen en la apertura, que es la
      consulta que pide los reactivos que la fórmula declara;
    * **repeticiones**, de cuántas respuestas tiene cada reactivo en cada
      superficie.

    **Y la multiplicación se comprueba contra `respuestas`.** Si no cuadra,
    la frase NO se publica: se dice el total, que es lo único que sigue
    siendo cierto, y `cuadra` viaja en `False` para que no se pueda
    confundir con «no había desglose». Una aritmética rota en pantalla es
    peor que un desglose ausente: la primera se lee como un error de
    cálculo del panel, y entonces el número de al lado tampoco se cree.
    """
    total = fila.get("respuestas")
    n_sup = len(superficies)
    reactivos = sorted({
        a.get("reactivo_id") for a in (apertura or [])
        if a.get("reactivo_id") is not None
    })
    # Las repeticiones solo se pueden declarar si TODOS los reactivos de
    # todas las superficies tienen las mismas. Con dos cifras distintas no
    # hay un «× N» que escribir, y promediarlas sería inventarlo.
    repes = {a.get("respuestas") for a in (apertura or [])}
    repeticiones = repes.pop() if len(repes) == 1 else None
    cuadra = bool(
        total and n_sup and reactivos and repeticiones
        and n_sup * len(reactivos) * repeticiones == total
    )
    comun = "Todas las marcas del rubro se miden sobre las mismas respuestas."
    if cuadra:
        texto = (
            f"Sobre {total} respuestas: "
            f"{_plural(n_sup, 'superficie', 'superficies')} × "
            f"{_plural(len(reactivos), 'pregunta', 'preguntas')} × "
            f"{_plural(repeticiones, 'repetición', 'repeticiones')}. {comun}"
        )
    elif total:
        texto = f"Sobre {_plural(int(total), 'respuesta', 'respuestas')}. {comun}"
    else:
        texto = None
    return {
        "respuestas": total,
        "superficies": n_sup or None,
        "reactivos": len(reactivos) or None,
        "repeticiones": repeticiones,
        "cuadra": cuadra,
        "texto": texto,
        "por_superficie": _nota_por_superficie(superficies),
    }


def _nota_por_superficie(superficies: list[dict]) -> str | None:
    """«Cada superficie aporta exactamente 3 respuestas…» — DERIVADA.

    Decía 6 escrito a mano en el JS, al lado de unas pastillas que el
    servidor ya contaba desde el dato. Con el corpus nuevo son 3 y la frase
    habría quedado contradiciendo a las pastillas que tiene debajo.

    Se calla si las superficies no coinciden entre sí: ahí no hay un «cada
    superficie aporta N» que sea cierto, y decir el de la primera sería
    afirmarlo de las otras cinco.
    """
    cuantas = {s.get("respuestas") for s in superficies if s.get("respuestas")}
    if len(cuantas) != 1:
        return None
    n = cuantas.pop()
    return (
        f"Cada superficie aporta exactamente "
        f"{_plural(n, 'respuesta', 'respuestas')}, así que la presencia es un "
        f"conteo sobre {n} y no un porcentaje continuo."
    )


def fila_de_ranking(f: dict) -> dict[str, Any]:
    return {
        "brand_id": f.get("brand_id"),
        "nombre": f.get("nombre"),
        "category_id": f.get("category_id"),
        # La categoría con su nombre legible al lado del identificador. El
        # identificador NO se va: es lo que viaja en la URL y lo que hay que
        # citar para pedir esa categoría. Lo que cambia es cuál de los dos
        # se muestra.
        "categoria": categoria_nombrada(f.get("category_id")),
        "puntaje": medida(f),
        "presencia": f.get("presencia"),
        "prominencia": f.get("prominencia"),
        "prominencia_no_aplica": f.get("prominencia") is None,
        "posicion": posicion(f),
        "percentil_en_categoria": f.get("percentil_en_categoria"),
        "percentil": percentil(f),
    }


def categoria_nombrada(category_id: Any) -> dict[str, Any]:
    """`{id, nombre}` de una categoría — el par que viaja a todas las vistas.

    Van juntos a propósito. El identificador es lo que la URL nombra y lo
    que hay que escribir para pedir esa categoría; el nombre es lo que el
    lector entiende. Mandar solo uno obliga al otro extremo a inventar el
    que falte, que es como `combustibles-gas` llegó a la pantalla.
    """
    return {
        "id": category_id,
        "nombre": vocabulario.nombre_de_categoria(category_id),
    }


def bandas_de_empate(filas: list[dict]) -> list[dict[str, Any]]:
    """Agrupa la categoría en bandas de marcas con el mismo puntaje.

    El puesto ya viene resuelto en C11 (puesto estricto: solo comparten puesto
    los puntajes idénticos), así que agrupar por `posicion_categoria`
    reproduce exactamente los grupos que el productor declaró: no se vuelve a
    decidir quién empata aguas abajo. Una banda de más de una marca es un
    empate de puntajes idénticos.
    """
    por_puesto: dict[Any, list[dict]] = {}
    for f in filas:
        por_puesto.setdefault(f.get("posicion_categoria"), []).append(f)
    out = []
    for puesto in sorted(por_puesto, key=lambda p: (p is None, p)):
        if puesto is None and all(f.get("sin_menciones")
                                  for f in por_puesto[puesto]):
            # Las marcas que ninguna respuesta nombró: una banda al final,
            # sin puesto ni empate, en el orden en que llegaron (alfabético).
            grupo = por_puesto[puesto]
            out.append({
                "puesto": None,
                "de": None,
                "sin_menciones": True,
                "hay_empate": False,
                "texto": SM.ROTULO,
                "texto_empate": None,
                "detalle": (
                    "Ninguna respuesta de la IA nombró a estas marcas en las "
                    "preguntas de esta dimensión."),
                "marcas": [fila_de_ranking(f) for f in grupo],
            })
            continue
        grupo = sorted(por_puesto[puesto], key=lambda f: -(f.get("puntaje") or 0))
        de_del_grupo = SM.de_del_puesto(grupo[0])
        out.append(
            {
                "puesto": puesto,
                "de": de_del_grupo,
                "sin_menciones": False,
                "hay_empate": len(grupo) > 1,
                # La cabecera de la banda y su explicación, derivadas acá por
                # la misma razón que el resto: las dos llevan cifras del dato.
                "de_texto": SM.de_texto(de_del_grupo),
                "texto": SM.texto_del_puesto(puesto, de_del_grupo),
                "texto_empate": (
                    f"{len(grupo)} marcas con el mismo puntaje"
                    if len(grupo) > 1 else None
                ),
                "detalle": (
                    f"Estas {len(grupo)} marcas tienen exactamente el mismo "
                    "puntaje, por eso comparten puesto."
                ) if len(grupo) > 1 else None,
                "marcas": [fila_de_ranking(f) for f in grupo],
            }
        )
    return out


# `menciones.confianza` NO es confianza: lleva `riesgo_matching` del YAML del
# universo, verbatim. Verificado contra el dato: el YAML tiene 58 marcas en
# `alto` y 233 en `bajo`, y la columna tiene exactamente 58 y 233. Los
# ejemplos lo confirman solos — en `alto` están «24 Horas», «ABC» y «Metro»,
# que son palabras corrientes del español; en `bajo`, «ABIF» y «Accenture».
#
# O sea que `confianza = 'alto'` significa **riesgo alto de coincidencia**,
# es decir confianza BAJA. Mostrar «confianza: alta» junto a una mención de
# «Metro» le diría al lector exactamente lo contrario de lo que pasa.
#
# Por eso el panel traduce en la frontera y la palabra «confianza» no
# aparece en ninguna pantalla.
#
# La etiqueta decía «nombre corriente · leer con reserva». La primera mitad
# era exacta; la segunda no decía QUÉ hay que poner en duda, y «leer con
# reserva» se puede entender como que la respuesta entera es sospechosa. Lo
# que está en duda es una sola cosa, bien acotada: que este texto esté
# hablando de la marca y no de la palabra.
RIESGO_DE_COINCIDENCIA = {
    "alto": {
        "nivel": "alto",
        "texto": "nombre corriente · puede no ser la marca",
        "detalle": "El nombre de esta marca es una palabra corriente del "
        "español, así que el texto puede estar usándola sin hablar de la "
        "marca. La mención se muestra igual, pero conviene leer la respuesta "
        "antes de contarla.",
    },
    "medio": {
        "nivel": "medio",
        "texto": "nombre poco distintivo · conviene revisar",
        "detalle": "El nombre puede aparecer en otros contextos, así que esta "
        "coincidencia puede no estar hablando de la marca.",
    },
    "bajo": {"nivel": "bajo", "texto": None, "detalle":
             "El nombre es distintivo: una coincidencia es la marca."},
}


def riesgo_de_coincidencia(confianza: str | None) -> dict[str, Any]:
    """Traduce el campo `confianza` de C10 a lo que de verdad significa."""
    return RIESGO_DE_COINCIDENCIA.get(
        confianza or "", {"nivel": None, "texto": None, "detalle": None}
    )


# ── Cuando el resaltado no se puede ubicar, no se resalta ────────────────
#
# **El argumento, acá y no en un documento aparte, porque acá es donde se
# toma la decisión.** El drill-down marca la mención con un `<mark>` sobre
# `pos_char`. Un resaltado es una afirmación sobre la EXTENSIÓN: dice «esto,
# exactamente, es la mención». Cuando el tramo marcado no es la mención, esa
# afirmación es falsa — y una afirmación falsa con una nota al pie al lado
# sigue siendo información falsa. No resaltar no afirma nada. Para quien
# lee, encontrar un nombre a ojo en una respuesta es trivial; decidir si
# creerle a una marca amarilla que viene con una advertencia, no.
#
# **Dónde está el corte, y por qué no está en los caracteres.** La tentación
# es cortar por «la mención trae un `*`» o «trae un `\`», y eso describe los
# 16 casos de hoy, no la propiedad. La propiedad es **si el tramo marcado
# coincide con la mención**, y se comprueba en dos mitades que fallan por
# causas distintas:
#
# 1. **Que el tramo de origen SEA la mención** — `answer_text[pos_char…]`
#    tiene que contener el texto guardado en `mencion`. El renderer no puede
#    ver esto: recibe un `inicio` y un `largo`, no el texto. Es la mitad que
#    se rompe si `pos_char` viene corrido, y entonces el amarillo cae sobre
#    palabras que no son la mención.
# 2. **Que haya salido de una pieza y entero** — un solo `<mark>` que cubra
#    el tramo completo. Es lo que mide el `Diagnostico` de `markdown.py`.
#
# **Por qué la segunda mitad también corta, aunque las letras sean las
# correctas.** `markdown._texto` recorta cada `<mark>` al tramo de la propia
# mención, así que el amarillo nunca cae FUERA de ella; lo que se rompe no
# es qué letras se marcan sino que la mención deje de ser UN resaltado.
# Mirado en Chrome: `Colo\-Colo` sale como tres pastillas —`Colo`, `-`,
# `Colo`—, cada una con su borde redondeado, y se leen como tres hallazgos
# distintos; `la **Segunda` sale como dos —`la `, `Segunda`— pegadas a
# `Fuerza Exportadora` en negrita y sin marcar, así que el ojo lee que la
# mención termina en «Segunda». El lector no puede distinguir «tres
# pastillas porque el renderer se comió una barra invertida» de «tres
# pastillas porque el matcher encontró tres cosas». Un resaltado que acierta
# las letras y miente sobre la extensión sigue siendo algo que hay que ir a
# verificar, y verificarlo cuesta más que leer el nombre.
#
# Medido contra la tabla (`alias-v4+u-5c8d9a914c33`, corpus del drill-down):
# **16 de 7.816 menciones** fallan la segunda mitad y **0** la primera. Las
# 16 se reparten 11 con barra invertida y 5 con asterisco, y las dos clases
# se cortan igual porque el criterio no las mira: mira si el tramo marcado
# es la mención.
MOTIVOS_DE_OMISION = {
    # El texto guardado en `mencion` no es el que está en `pos_char`. El
    # `<mark>` caería sobre otras palabras.
    "desalineado": "no está en la posición que la medición le anotó",
    # El render la parte, la recorta o no la emite: sintaxis de markdown
    # adentro del tramo, que el renderer consume.
    "partido": "trae sintaxis de markdown adentro",
}


def _motivo_de_omision(o: dict) -> str:
    return MOTIVOS_DE_OMISION.get(o.get("motivo") or "", MOTIVOS_DE_OMISION["partido"])


def resaltado_omitido(omitidas: list[dict]) -> dict[str, Any] | None:
    """Qué menciones se dejaron SIN resaltar en esta respuesta, y por qué.

    **Derivado, no escrito a mano.** El rótulo cuenta las menciones que de
    verdad se omitieron y el detalle las nombra: si mañana no se omite
    ninguna, no hay frase que quede diciendo algo que dejó de ser cierto —
    la función devuelve `None` y el chip no se dibuja.

    **No dice «incierto».** La etiqueta anterior —«resaltado incierto»—
    describía un resaltado dudoso que estaba en pantalla. Ya no hay ninguno:
    lo que hay es su ausencia, y nombrarla «incierta» describiría lo que
    había antes.
    """
    if not omitidas:
        return None
    nombres = " · ".join(f"«{o['mencion']}»" for o in omitidas[:3])
    if len(omitidas) > 3:
        nombres += f" y {_plural(len(omitidas) - 3, 'otra', 'otras')}"
    # Un solo motivo en juego se nombra; varios distintos, no se resumen en
    # uno que valdría para ninguno.
    motivos = {_motivo_de_omision(o) for o in omitidas}
    porque = motivos.pop() if len(motivos) == 1 else "no se pudo ubicar con exactitud"
    return {
        "menciones": len(omitidas),
        "texto": f"{_plural(len(omitidas), 'mención', 'menciones')} sin resaltar",
        "detalle": (
            f"{nombres}: {porque}, así que el tramo que se marcaría no sería "
            "la mención. Se prefiere no resaltar — un resaltado corrido "
            "señala el texto equivocado; no resaltar no señala nada. La "
            "respuesta se muestra entera."
        ),
    }


# ── Fuentes citadas ──────────────────────────────────────────────────────

# Los tres estados que declara C12. **Se usan sus palabras y no unas
# propias**: dos vocabularios para un concepto es la misma enfermedad que
# dos joins para una regla.
FUENTE_NO_REQUERIA = "no_requeria"  # la URL ya era final
FUENTE_RESUELTA = "resuelta"        # venía envuelta y se resolvió
FUENTE_PENDIENTE = "pendiente"      # envuelta y todavía sin resolver

# Qué se le dice al lector en cada caso.
#
# `no_requeria` NO lleva etiqueta, y es deliberado: son el 84 % de las
# fuentes (319.243 de 379.408 en Alpha) y son las cinco superficies cuyas
# URLs ya son finales. Etiquetarlas sería marcar como novedad el caso
# normal, y además ahogaría la única etiqueta que importa.
_ETIQUETA_DE_RESOLUCION = {
    FUENTE_NO_REQUERIA: None,
    FUENTE_RESUELTA: "destino resuelto",
    FUENTE_PENDIENTE: "enlace sin resolver",
}

# Un título que es solo un dominio no es un título.
_PARECE_UN_DOMINIO = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9-]+)+$",
                                re.IGNORECASE)


def _etiqueta_de_fuente(titulo: str | None, dominio: str | None) -> tuple[str, bool]:
    """Qué texto lleva el enlace, y si ese texto es un dominio.

    **`title` no siempre es un título**, y lo dice el propio contrato C12:
    en Gemini la superficie pone ahí el dominio. Medido en Alpha, 60.161 de
    sus 60.165 fuentes traen un dominio pelado en `title` contra 88 de las
    173.552 de perplexity. Por eso el drill-down mostraba enlaces que
    decían `blogspot.com`.

    Cuando el título es un dominio se prefiere `dominio_real`, que es **más
    preciso**: la vista entrega el host sin `www.`, así que donde el título
    dice `wikipedia.org` el dominio dice `es.wikipedia.org`, y donde dice
    `google.com` dice `play.google.com`.

    La regla mira la FORMA del título, no la plataforma. Un título vacío
    —610 en chatgpt— cae en el mismo camino.
    """
    t = (titulo or "").strip()
    if t and not _PARECE_UN_DOMINIO.match(t):
        return t, False
    return (dominio or t or "—"), True


def es_url_web(url: object) -> bool:
    """¿`url` es un enlace http o https con host? Lo único que el panel pone
    en un `href`."""
    if not isinstance(url, str):
        return False
    try:
        partes = urlsplit(url.strip())
    except ValueError:
        return False
    return partes.scheme.lower() in ("http", "https") and bool(partes.netloc)


def fuente(s: dict) -> dict:
    """Una fuente citada, con el enlace que de verdad se puede abrir.

    **El defecto que esto cierra.** Gemini no entrega la URL de sus
    fuentes: entrega un redirector efímero. Medido sobre Alpha, sus 60.165
    fuentes tenían **un solo** dominio en `sources[].domain`
    —`vertexaisearch.cloud.google.com`— contra 10.866 de perplexity. El
    panel las pintaba como enlaces, o sea ofrecía sesenta mil links
    muertos.

    **Y era invisible porque el campo no estaba vacío.** `domain` tenía un
    valor, así que pasaba cualquier chequeo de presencia; un análisis de
    fuentes habría reportado «gemini cita un dominio sesenta mil veces»
    como un hallazgo sobre el medio en vez de un artefacto del transporte.
    De ahí que acá se distinga «resuelto a un dominio real» de «tiene algo
    en el campo», y que los tests pregunten lo mismo.

    **La resolución no se hace acá.** Vive en la vista `segunlaia.fuentes`
    (C12), del lado del dato, porque el panel no es su único consumidor.
    Esta función solo traduce los tres estados de C12 a lo que la pantalla
    puede dibujar.

    **`pendiente` no cae a ninguna URL.** `url` queda en `None` a
    propósito: no hay destino que ofrecer, y la vista tampoco publica el
    redirector. Se declara el estado y el front lo dibuja como texto. Lo
    que NO pasa nunca es que desaparezca de la lista: una fuente que no se
    puede abrir sigue siendo una fuente que el modelo citó.
    """
    estado = s.get("estado_resolucion")
    url = s.get("url_final")
    dominio = s.get("dominio_real")
    # Sin destino no hay enlace, diga lo que diga el estado. Y un estado que
    # nadie previó cae del lado seguro: se declara pendiente en vez de
    # ofrecer algo que quizá no se pueda abrir.
    # Y una URL que no es http(s) —`javascript:`, `data:`, un esquema
    # cualquiera— no es un destino: el front la pondría en un `href`.
    if (not url or estado not in (FUENTE_NO_REQUERIA, FUENTE_RESUELTA)
            or not es_url_web(url)):
        estado, url, dominio = FUENTE_PENDIENTE, None, None
    etiqueta, es_dominio = _etiqueta_de_fuente(s.get("title"), dominio)
    return {
        "titulo": s.get("title"),
        "etiqueta": etiqueta,
        # El front lo necesita para no presentar un dominio como si fuera
        # el título de un artículo.
        "etiqueta_es_dominio": es_dominio,
        "url": url,
        "dominio": dominio,
        "resolucion": estado,
        "etiqueta_resolucion": _ETIQUETA_DE_RESOLUCION[estado],
    }


# ── La araña por superficie ─────────────────────────────────────────────
#
# El encargo, en las palabras del equipo: «En la ficha por marca, incorporemos
# gráficos de araña para poder ver el puntaje que logra la marca por
# superficie. Pon como segunda serie más tenue detrás el puntaje logrado por
# la marca líder de la categoría.»
#
# La serie principal NO necesita nada nuevo: sale de `superficies[]`, que ya
# viajaba con `puntaje` por plataforma. Lo que falta —y es la única
# razón de que esto toque el servidor— es la SEGUNDA serie:
# `/api/categoria/{id}` no trae `superficies` por marca, así que desde el
# cliente no hay de dónde sacarla.
#
# Se agrega al payload de la ficha y NO en una ruta nueva. Cada ruta nueva
# es una ruta más que puede quedar fuera del auth-gate, que es exactamente
# lo que costó caro en la POC 1.1: el hueco no fue «la app no tenía auth»
# sino «esa ruta no pasaba por la auth que la app sí tenía».
#
# ── Tres decisiones del equipo que este módulo NO revisita ───────────────────
#
# 1. **Los ejes van iguales y el peso no se menciona.** Las seis superficies
#    pesan muy distinto —`chatgpt` 0,309 contra `perplexity` 0,058, más de
#    cinco veces— y una araña de ejes equiespaciados dice visualmente que
#    cuentan lo mismo. Se le planteó con alternativas y eligió ejes iguales
#    sin mencionar el peso. No es un olvido: no se agrega el peso al rótulo
#    del eje ni una nota al pie sobre ponderación.
# 2. **Cuando la marca ES la cabeza de su categoría**, la serie de atrás es
#    la SEGUNDA, no un hueco.
# 3. **La serie de atrás lleva siempre el nombre de la marca que es**, nunca
#    «la líder» en abstracto. Eso además resuelve las categorías cuya cabeza
#    está empatada: si la serie se identifica por su nombre, no hay que
#    elegir una líder abstracta que no existe.


def marca_de_comparacion(brand_id: Any, filas_categoria: list[dict]) -> dict | None:
    """La fila contra la que se dibuja la segunda serie, o `None`.

    Es **la primera fila de la categoría que no es esta marca**. Como
    `ranking()` llega ordenado por puntaje descendente, esa es la cabeza
    de la categoría — y es la segunda justo cuando la cabeza es la marca de
    la ficha. Una sola regla para los dos casos, que es lo que impide que
    haya dos caminos capaces de divergir.

    No se elige «la líder» como concepto: se elige una FILA, que tiene
    nombre. En las categorías con la cabeza empatada no hay una líder única
    y la pregunta no tiene respuesta; «cuál fila va atrás» sí la tiene, y el
    rótulo dice el nombre que esa fila trae.

    `None` cuando la categoría tiene una sola marca: no hay segunda serie
    que dibujar, y eso se declara en vez de inventarse.
    """
    for f in filas_categoria:
        # Una marca que ninguna respuesta nombró no se dibuja en ninguna escala.
        if f.get("brand_id") != brand_id and not f.get("sin_menciones"):
            return f
    return None


def _serie_de_comparacion(
    superficies_marca: list[dict], superficies_comparacion: list[dict]
) -> list[dict[str, Any]]:
    """Los valores de la otra marca, ALINEADOS a los ejes de esta.

    El orden importa y no es cosmético: las dos series comparten los ejes,
    así que el eje `i` de una tiene que ser el eje `i` de la otra. Si el
    front tuviera que cruzarlas por `plataforma`, el día que una marca
    tuviera una superficie de más las dos series quedarían rotadas una
    respecto de la otra y el gráfico seguiría dibujándose, sin que nada se
    pusiera rojo. Acá se alinea una vez, del lado que conoce las dos listas.

    Una plataforma que la otra marca no tiene sale con `puntaje: None`, no
    con un 0: un 0 es una medición y un hueco no lo es.
    """
    por_plataforma = {
        s.get("plataforma"): s for s in superficies_comparacion if s.get("plataforma")
    }
    return [
        {
            "plataforma": s.get("plataforma"),
            "nombre": vocabulario.nombre_de_plataforma(s.get("plataforma")),
            "puntaje": (
                por_plataforma.get(s.get("plataforma"), {}).get("puntaje")
            ),
        }
        for s in superficies_marca
    ]


def _completa(serie: list[dict]) -> bool:
    """¿Hay un valor por cada eje? Una serie vacía NO está completa.

    El `all()` de una lista vacía es `True`, y con eso una ficha sin
    superficies declararía una serie completa de cero puntos. El front no
    la dibujaría igual —necesita tres ejes—, pero el payload estaría
    afirmando algo falso y el próximo consumidor no tiene por qué saberlo.
    """
    return bool(serie) and all(s["puntaje"] is not None for s in serie)


def _detalle_de_comparacion(
    fila: dict, comp: dict, la_marca_encabeza: bool, completa: bool
) -> str:
    """Quién es la serie de atrás, dicho con el dato de las dos filas.

    Lleva cifras adentro —el puesto y el tamaño de la categoría— así que la
    escribe el servidor, como el resto de las frases de este módulo.

    Cuando la serie no está completa la frase lo DICE y no se calla: el
    gráfico no la va a dibujar, y un rótulo que nombra una marca que no
    está en el dibujo es peor que no tener rótulo.
    """
    nombre_c = comp.get("nombre")
    cat = vocabulario.nombre_de_categoria(comp.get("category_id"))
    puesto = comp.get("posicion_categoria")
    de = SM.de_del_puesto(comp)
    quien = (f"{nombre_c}, {SM.texto_del_puesto(puesto, de)} en {cat}"
             if puesto and de else nombre_c)
    if not completa:
        return (
            f"No hay serie de atrás: a {quien} le falta medición en alguna de "
            "las superficies de esta ficha, y media serie se dibujaría igual "
            "de terminada que una entera."
        )
    frase = f"La serie tenue de atrás es {quien}."
    if (la_marca_encabeza and puesto is not None
            and puesto == fila.get("posicion_categoria")):
        return (
            f"{frase} Comparte el puesto con {fila.get('nombre')}: tienen el "
            "mismo puntaje."
        )
    if la_marca_encabeza:
        return (
            f"{frase} {fila.get('nombre')} encabeza su categoría, así que "
            "atrás va la que le sigue."
        )
    empatadas = list(comp.get("empatada_con") or [])
    if empatadas:
        return (
            f"{frase} Comparte ese puesto con "
            f"{_plural(len(empatadas), 'marca', 'marcas')}: tienen el mismo "
            "puntaje."
        )
    return frase


def arana(
    fila: dict,
    superficies: list[dict],
    comp: dict | None,
    superficies_comparacion: list[dict],
    la_marca_encabeza: bool,
) -> dict[str, Any]:
    """Lo que la araña necesita y `superficies[]` no puede dar.

    Dos cosas, y ninguna se puede componer en el cliente:

    1. **La segunda serie**, con su nombre y alineada a los mismos ejes.
    2. **Las frases que explican el gráfico cuando no hay nada que ver**:
       la marca que no apareció en ninguna superficie, y la categoría sin
       una segunda marca. Las dos llevan cifras del dato adentro.

    `colapsada` es el caso de las marcas en cero: la araña queda en un
    punto en el centro, que es exactamente igual a un gráfico que no cargó.
    Viaja declarado para que el front pueda decir cuál de las dos cosas es,
    en vez de dejar al lector adivinando.
    """
    valores = [s.get("puntaje") for s in superficies]
    medidos = [v for v in valores if v is not None]
    colapsada = bool(medidos) and all(v == 0 for v in medidos)
    resp = fila.get("respuestas")
    serie = _serie_de_comparacion(superficies, superficies_comparacion) if comp else []
    return {
        "ejes": len(superficies),
        "colapsada": colapsada,
        # La pastilla y la frase entera, como el resto de las etiquetas
        # derivadas de este módulo: el front elige cuál entra.
        "texto": "no apareció en ninguna respuesta" if colapsada else None,
        "detalle": (
            f"Ninguna de las {resp} respuestas de su categoría la nombró, en "
            f"ninguna de las {_plural(len(superficies), 'superficie', 'superficies')}. "
            "La araña queda en un punto en el centro: es un cero medido, no "
            "un gráfico que no cargó."
        ) if colapsada and resp else None,
        "comparacion": {
            "brand_id": comp.get("brand_id"),
            "nombre": comp.get("nombre"),
            # Que la de atrás sea la SEGUNDA —y no la cabeza— pasa justo
            # cuando la marca de la ficha es la cabeza. Viaja declarado
            # porque es lo que decide si el gráfico está contestando
            # «contra quién voy» o «quién me sigue».
            "es_la_segunda": la_marca_encabeza,
            "detalle": _detalle_de_comparacion(
                fila, comp, la_marca_encabeza, _completa(serie)),
            # Sin un valor por cada eje la serie no se puede cerrar sin
            # inventar el que falta. Se declara y el front no la dibuja.
            "completa": _completa(serie),
            "superficies": serie,
        } if comp else None,
        "sin_comparacion": (
            f"{vocabulario.nombre_de_categoria(fila.get('category_id'))} tiene "
            "una sola marca medida, así que no hay una segunda serie contra "
            "la que leer este perfil."
        ) if comp is None else None,
    }


# ── La grilla de categorías y su podio ────────────────────────────────────
#
# La pantalla inicial dejó de ser un ranking unificado de las 427 marcas y
# pasó a ser una tarjeta por categoría con su podio. El cambio no es de
# forma: el ranking unificado INVITABA a una comparación inválida —el
# puntaje crudo está confundido con el tamaño de la categoría— y traía un
# aviso para desactivarla. Sacar la pantalla elimina el problema; poner 55
# puntajes crudos en la grilla lo reintroduciría intacto, así que **la cara
# de la tarjeta no lleva ninguna cifra de puntaje**.
#
# Lo que sí lleva es el tamaño de la categoría, que no es un puntaje: dice
# cuántas marcas hay detrás del podio.

# Cuántos lugares tiene el podio de una tarjeta. Es una constante de la
# PANTALLA —tres logos, uno arriba y dos abajo— y no del dato, así que vive
# acá y no se deduce de ninguna fila.
CASILLAS_DEL_PODIO = 3


def podio(filas: list[dict], casillas: int = CASILLAS_DEL_PODIO) -> dict[str, Any]:
    """Los tres lugares del podio, llenados BANDA POR BANDA.

    No se toman las tres primeras filas. Se recorren las bandas de empate
    —los grupos que C11 ya declaró en `posicion_categoria`— y cada una entra
    entera o no entra:

    * **Si la banda cabe**, sus marcas ocupan sus casilleros. Dos marcas que
      comparten el puesto 1 van las DOS arriba y del mismo tamaño, y abajo
      va una sola: afirmar que una de las dos es «la líder» es afirmar un
      orden que la medición niega, y en 7 de las 55 categorías la cabeza
      está empatada.
    * **Si la banda NO cabe** —el podio la partiría— sus casilleros se
      funden en UNO que no lleva logo: lleva el ícono de empate y cuántas
      marcas están empatadas ahí. En `supermercados` son cuatro separadas
      por menos de 4,92 puntos; nombrar tercera a una de ellas es elegirla
      al azar.

    Que la banda partida ocupe TODOS los casilleros que le tocaban —y no
    solo el último— es lo que impide la contradicción: en las categorías
    donde la banda arranca en el segundo lugar, dejar el segundo casillero
    con logo diría «esta es la segunda» de una marca que la medición no
    distingue de las que el ícono representa. Medido contra la corrida:
    el podio parte una banda en 16 de las 55 categorías, y en 4 de esas 16
    la banda arranca en el segundo lugar.

    `arriba` es el primer casillero —el protagónico— y `abajo` los que
    siguen. Las dos partes viajan separadas porque se dibujan distinto, no
    porque sean cosas distintas.
    """
    # Una marca sin menciones no sube al podio, aunque falten marcas.
    bandas = [b for b in bandas_de_empate(filas) if not b.get("sin_menciones")]
    libres = max(int(casillas), 0)
    casilleros: list[dict[str, Any]] = []
    for b in bandas:
        if libres <= 0:
            break
        cuantas = len(b["marcas"])
        if cuantas <= libres:
            casilleros.append(
                {
                    "tipo": "marcas",
                    "puesto": b["puesto"],
                    "brand_ids": [m["brand_id"] for m in b["marcas"]],
                    "cuantas": cuantas,
                    # El casillero compartido por dos marcas que caben no es
                    # un empate partido: las dos se ven, del mismo tamaño.
                    # La etiqueta la escribe la banda, que ya la deriva.
                    "comparten": cuantas > 1,
                    "texto": b["texto_empate"],
                    "detalle": b["detalle"],
                }
            )
            libres -= cuantas
        else:
            casilleros.append(
                {
                    "tipo": "empate",
                    "puesto": b["puesto"],
                    "brand_ids": [],
                    "cuantas": cuantas,
                    # Cuántos lugares del podio se come esta banda. El front
                    # lo necesita para que el ícono ocupe el hueco entero en
                    # vez de dejar un casillero vacío al lado.
                    "casillas": libres,
                    "comparten": True,
                    "texto": f"{cuantas} marcas con el mismo puntaje",
                    "detalle": _detalle_de_corte(b["puesto"], cuantas),
                }
            )
            libres = 0
    return {
        "casillas": int(casillas),
        "arriba": casilleros[0] if casilleros else None,
        "abajo": casilleros[1:],
        # Que la CABEZA esté compartida es lo que decide si arriba va una
        # marca o van dos. Viaja declarado y no se deduce contando, para que
        # el front no tenga que volver a interpretar el dato.
        "cabeza_compartida": bool(casilleros) and casilleros[0]["cuantas"] > 1,
        "cabeza_partida": bool(casilleros) and casilleros[0]["tipo"] == "empate",
    }


def _detalle_de_corte(puesto: Any, cuantas: int) -> str:
    """Qué dice el ícono de empate cuando el podio parte una banda."""
    return (
        f"El {puesto}º puesto lo comparten {cuantas} marcas con el mismo "
        "puntaje. Poner a una en el podio sería elegirla al azar; dando vuelta "
        "la tarjeta se ve quiénes son."
    )


def tarjeta_de_categoria(filas: list[dict]) -> dict[str, Any]:
    """Una tarjeta de la grilla: su podio por delante y su categoría entera por detrás.

    Las dos caras salen de las MISMAS filas y viajan juntas. No es ahorro de
    round-trips: es que el podio y el gráfico de barras no puedan discrepar.
    El podio nombra marcas por `brand_id` y la lista es la única que las
    describe, así que no hay dos copias que puedan decir cosas distintas.

    **Sin puntaje crudo en la cara.** `texto_marcas` cuenta marcas, que es
    el tamaño de la categoría y no una medición de nadie.
    """
    cid = filas[0].get("category_id") if filas else None
    cuantas = len(filas)
    return {
        "category_id": cid,
        "categoria": categoria_nombrada(cid),
        "marcas": cuantas,
        "texto_marcas": _plural(cuantas, "marca", "marcas"),
        # La bajada del dorso: la misma de la ficha de categoría, que esta
        # tarjeta reemplaza.
        "cabecera": cabecera_de_categoria(filas),
        "podio": podio(filas),
        "lista": [fila_de_ranking(f) for f in filas],
    }


def grilla(filas: list[dict]) -> list[dict[str, Any]]:
    """Las 55 tarjetas, de las filas de TODAS las categorías en una consulta.

    El orden de las categorías es por su NOMBRE legible y no por su
    identificador: `combustibles-gas` y «Combustibles y gas» no ordenan
    igual, y lo que el lector recorre con la vista es el nombre.

    Las filas de cada categoría se reordenan por puntaje acá: el podio se
    arma banda por banda, y una banda mal ordenada pondría en el primer
    casillero a una marca que no encabeza.
    """
    por_categoria: dict[Any, list[dict]] = {}
    for f in filas:
        por_categoria.setdefault(f.get("category_id"), []).append(f)
    tarjetas = []
    for cid, fs in por_categoria.items():
        fs = sorted(fs, key=lambda f: (-(f.get("puntaje") or 0),
                                       f.get("nombre") or ""))
        tarjetas.append(tarjeta_de_categoria(fs))
    tarjetas.sort(key=lambda t: (t["categoria"]["nombre"] or "", str(t["category_id"])))
    return tarjetas


# ── Grupos y marcas en varias categorías ─────────────────────────────────

DIMENSION_CONFIABILIDAD = "confiabilidad"

_MENOS = "\u2212"  # el signo menos de verdad, no el guion

FRASE_POSITIVA = "Se la menciona más en tono positivo que negativo"
FRASE_NEGATIVA = "Se la menciona más en tono negativo que positivo"
#: Para un puntaje exactamente 0: puede ser «la nombran sin juicio» o «no la
#: nombran», así que no se presenta como un veredicto.
FRASE_CERO = "Ni a favor ni en contra"
SIN_DATO_CONFIABILIDAD = (
    "Todavía no hay datos de Confiabilidad para esta marca.")


def _ayuda_confiabilidad() -> str:
    return (
        f"La Confiabilidad va de {_MENOS}100 a 100. Un valor positivo (a la "
        "derecha del cero) quiere decir que a la marca se la menciona más en "
        "tono positivo que negativo; uno negativo (a la izquierda), más en "
        "tono negativo que positivo.")


def confiabilidad(valor: Any) -> dict[str, Any]:
    """Un puntaje de Confiabilidad (−100 a 100) con lo que hace falta para
    leerlo: la cifra con su signo y la frase del tramo.

    El tramo lo da el signo del valor SIN redondear: positivo si es mayor que
    0, negativo si es menor, cero si es exactamente 0.
    """
    if valor is None:
        return {"valor": None, "sin_dato": True, "texto": "—",
                "frase": SIN_DATO_CONFIABILIDAD, "tramo": None}
    v = float(valor)
    if v > 0:
        tramo, frase = "positivo", FRASE_POSITIVA
    elif v < 0:
        tramo, frase = "negativo", FRASE_NEGATIVA
    else:
        tramo, frase = "cero", FRASE_CERO
    cifra = _cifra(abs(v))
    if cifra == _cifra(0):  # -0,04 se lee «0,0», sin signo
        texto = cifra
    else:
        texto = ("+" if v > 0 else _MENOS) + cifra
    return {"valor": v, "sin_dato": False, "texto": texto,
            "frase": frase, "tramo": tramo}


def _superficie_con_signo(s: dict) -> dict[str, Any]:
    """Una superficie de una dimensión con signo: su cifra y su peso."""
    return {
        "plataforma": s.get("plataforma"),
        "nombre": vocabulario.nombre_de_plataforma(s.get("plataforma")),
        "peso": s.get("peso"),
        "peso_es_juicio": bool(s.get("peso_es_juicio")),
        **_peso(s.get("peso"), bool(s.get("peso_es_juicio"))),
        "puntaje": s.get("puntaje"),
        "presencia": s.get("presencia"),
    }


def ranking_de_categoria(filas: list[dict] | None,
                         propia: dict | None = None) -> list[dict[str, Any]]:
    """Las marcas de la categoría con su puntaje y su puesto, de mayor a
    menor: lo que la franja de la categoría necesita. Las que ninguna
    respuesta nombró no se dibujan en la escala; y si la marca de la ficha es
    una de ellas, no hay franja (vacía)."""
    if propia is not None and propia.get("sin_menciones"):
        return []
    return [
        {"brand_id": f.get("brand_id"), "nombre": f.get("nombre"),
         "puntaje": f.get("puntaje"), "puesto": f.get("posicion_categoria")}
        for f in SM.ordenar(list(filas or []))
        if not f.get("sin_menciones")]


def _forma_con_signo(fila: dict | None, superficies: list[dict] | None,
                     base: dict[str, Any],
                     ranking: list[dict] | None = None) -> dict[str, Any]:
    """El bloque de una dimensión con signo: lo que dice `base` (cifra, frase
    y tramo) más el puesto en su categoría y el puntaje por superficie. La
    Confiabilidad y la Recomendación comparten esta forma (contrato C22)."""
    fila = fila or {}
    return {
        **base,
        "puntaje": base.get("valor"),
        "posicion": posicion(fila),
        "presencia": fila.get("presencia"),
        "prominencia": fila.get("prominencia"),
        "superficies": [_superficie_con_signo(s) for s in (superficies or [])],
        # Todas las marcas de la categoría (para la franja), de mayor a menor.
        "ranking": ranking_de_categoria(ranking, fila),
    }


def confiabilidad_de_marca(fila: dict | None,
                           superficies: list[dict] | None = None,
                           ranking: list[dict] | None = None) -> dict[str, Any]:
    """El bloque de Confiabilidad de la ficha de una marca. Sin fila (la
    dimensión todavía no tiene datos para esa marca) dice eso, en neutro."""
    base = {
        **confiabilidad(None if fila is None else fila.get("puntaje")),
        "ayuda": _ayuda_confiabilidad(),
    }
    return _forma_con_signo(fila, superficies, base, ranking)


FRASE_RECOMENDADA = "Las IA la recomiendan más de lo que la desaconsejan"
FRASE_DESACONSEJADA = "Las IA la desaconsejan más de lo que la recomiendan"
SIN_DATO_RECOMENDACION = (
    "Todavía no hay datos de Recomendación para esta marca.")


def _ayuda_recomendacion() -> str:
    return (
        f"La Recomendación va de {_MENOS}100 a 100. Un valor positivo (a la "
        "derecha del cero) quiere decir que las IA recomiendan a la marca más "
        "de lo que la desaconsejan; uno negativo (a la izquierda), que la "
        "desaconsejan más de lo que la recomiendan.")


def recomendacion_de_marca(fila: dict | None,
                           superficies: list[dict] | None = None,
                           ranking: list[dict] | None = None
                           ) -> dict[str, Any] | None:
    """El bloque de Recomendación de la ficha, con la forma de la Confiabilidad.

    Sin fila para la marca es `None` (no se dibuja nada), no un bloque «sin
    dato»: la dimensión puede no estar publicada. El tramo lo da el signo,
    igual que en la Confiabilidad.
    """
    if fila is None or fila.get("puntaje") is None:
        return None
    v = float(fila["puntaje"])
    if v > 0:
        tramo, frase = "positivo", FRASE_RECOMENDADA
    elif v < 0:
        tramo, frase = "negativo", FRASE_DESACONSEJADA
    else:
        tramo, frase = "cero", FRASE_CERO
    base = {**confiabilidad(v), "frase": frase, "tramo": tramo,
            "ayuda": _ayuda_recomendacion()}
    return _forma_con_signo(fila, superficies, base, ranking)


def promedio_de_dimension(prom: dict | None) -> dict[str, Any] | None:
    """El promedio de la categoría para una dimensión (contrato C22).

    `{puntaje, marcas, superficies: [{plataforma, nombre, puntaje}]}`; las `plataforma` son
    los de las superficies de la propia marca. Sin marcas, `None`.
    """
    if not prom or not prom.get("marcas") or prom.get("puntaje") is None:
        return None
    return {
        "puntaje": round(float(prom["puntaje"]), 6),
        "marcas": int(prom["marcas"]),
        "superficies": [
            {"plataforma": s["plataforma"],
             "nombre": vocabulario.nombre_de_plataforma(s["plataforma"]),
             "puntaje": (None if s["puntaje"] is None
                         else round(float(s["puntaje"]), 6))}
            for s in prom.get("superficies", [])],
    }


def _nombres(ids: Any, nombre_de: Any) -> str:
    return ", ".join(nombre_de(b) for b in ids)


def _aviso_de_grupo(faltan: Any, incompletas: Any, nombre_de: Any) -> str | None:
    """Un grupo con datos a medias lo dice. Nunca se calla."""
    partes = []
    if faltan:
        partes.append(
            f"faltan datos de {_plural(len(faltan), 'marca', 'marcas')} del "
            f"grupo ({_nombres(faltan, nombre_de)})")
    if incompletas:
        partes.append(
            f"de {_nombres(incompletas, nombre_de)} faltan datos de alguna "
            "de sus categorías")
    return ("Puntaje parcial: " + "; ".join(partes) + ".") if partes else None


def grupo(resultados: list, nombre_de: Any, logo_de: Any = None) -> dict[str, Any]:
    """El bloque de grupo de una ficha: una entrada por dimensión.

    `resultados` son `jerarquia.PuntajeDeGrupo`. Visibilidad se muestra de
    0 a 100; Confiabilidad (`escala: "con_signo"`) de −100 a 100, con su
    frase por tramo, tanto para el promedio del grupo como para CADA marca
    que lo compone: es la sección con el resultado de las marcas hijas.
    Los textos son para quien mira el panel: no nombran de dónde sale la
    regla.
    """
    dims = []
    for r in resultados:
        con_signo = r.dimension == DIMENSION_CONFIABILIDAD
        n = len(r.marcas)
        if r.puntaje is None:
            texto = ("Este grupo aún no tiene puntaje: ninguna de sus marcas "
                     "tiene datos.")
        elif n == 1:
            texto = "Puntaje del grupo: el de su única marca"
        else:
            texto = f"Puntaje del grupo: promedio de sus {n} marcas"
        marcas = []
        for bid, p in sorted(r.marcas, key=lambda m: (-m[1], nombre_de(m[0]))):
            puntaje = (confiabilidad(p) if con_signo else
                       {"valor": p, "cero_medido": p == 0, "sin_dato": False})
            marcas.append({
                "brand_id": bid,
                "nombre": nombre_de(bid),
                "puntaje": puntaje,
                "logo": logo_de(bid, nombre_de(bid)) if logo_de else None,
            })
        dim = {
            "dimension": r.dimension,
            "nombre": str(r.dimension).capitalize(),
            "puntaje": (confiabilidad(r.puntaje) if con_signo else
                        {"valor": r.puntaje, "sin_dato": r.puntaje is None}),
            "parcial": r.parcial,
            "texto": texto,
            "aviso": _aviso_de_grupo(r.faltan, r.incompletas, nombre_de),
            "marcas": marcas,
        }
        if con_signo:
            dim["escala"] = "con_signo"
            dim["ayuda"] = _ayuda_confiabilidad()
            if r.puntaje is None:
                # Todavía no se mide: no es un grupo «parcial» al que le
                # falte cada marca una por una.
                dim["parcial"], dim["aviso"] = False, None
        dims.append(dim)
    return {"dimensiones": dims}


def categorias_de_marca(filas: list[dict], actual: Any) -> list[dict[str, Any]]:
    """Las categorías en que está la marca, para saltar de una a otra desde
    su ficha. Vacío cuando solo está en una: no hay a dónde saltar."""
    if len(filas) < 2:
        return []
    return [
        {**categoria_nombrada(f["category_id"]),
         "puntaje": medida(f), "actual": f["category_id"] == actual}
        for f in filas
    ]


# ── Las categorías para ordenar (C27) ────────────────────────────────────


def categorias_para_ordenar(
    visibilidad: Sequence[dict],
    confiabilidad: Sequence[dict] = (),
    recomendacion: Sequence[dict] = (),
) -> dict[str, Any]:
    """La página de rubros ordenable: cada categoría con TODAS sus marcas y
    los tres puntajes de cada una (C27).

    Las filas de Visibilidad mandan: una marca sin fila de Visibilidad no
    aparece. Confiabilidad y Recomendación se cruzan por `(category_id,
    brand_id)`; sin fila (o sin la dimensión publicada) viaja `null`. El
    `puesto` es el de Visibilidad (estricto: solo comparten los puntajes
    idénticos, tal como lo dejó el store; sin puesto si ninguna respuesta
    nombró a la marca). Las categorías van por nombre y las marcas por puntaje
    de Visibilidad, de mayor a menor, y por nombre, con las que ninguna
    respuesta nombró al final.
    """
    conf = {(f.get("category_id"), f.get("brand_id")): f for f in confiabilidad}
    rec = {(f.get("category_id"), f.get("brand_id")): f for f in recomendacion}
    por: dict[Any, dict[str, Any]] = {}
    for f in SM.ordenar(list(visibilidad)):
        cid = f.get("category_id")
        c = por.get(cid)
        if c is None:
            c = por[cid] = {
                "category_id": cid,
                "nombre": vocabulario.nombre_de_categoria(cid),
                "respuestas": f.get("respuestas"),
                "preguntas": preguntas.preguntas_de_categoria(cid),
                "marcas": [],
            }
        k = (cid, f.get("brand_id"))
        c["marcas"].append({
            "brand_id": f.get("brand_id"),
            "nombre": f.get("nombre") or f.get("brand_id"),
            "visibilidad": f.get("puntaje"),
            "confiabilidad": conf.get(k, {}).get("puntaje"),
            "recomendacion": rec.get(k, {}).get("puntaje"),
            "puesto": f.get("posicion_categoria"),
            # Qué dimensiones no nombró ninguna respuesta: la pantalla pone
            # la marca al final de esa columna con «Sin menciones».
            "sin_menciones": {
                "visibilidad": bool(f.get("sin_menciones")),
                "confiabilidad": bool(conf.get(k, {}).get("sin_menciones")),
                "recomendacion": bool(rec.get(k, {}).get("sin_menciones")),
            },
        })
    for c in por.values():
        # El N de «puesto de N» de cada columna: lo decide `sin_menciones`, no
        # la pantalla.
        c["de_del_puesto"] = {
            dim: (sum(1 for m in c["marcas"] if not m["sin_menciones"][dim])
                  if SM.DE_CUENTA_SOLO_CON_MENCIONES else len(c["marcas"]))
            for dim in ("visibilidad", "confiabilidad", "recomendacion")}
        c["de_texto"] = {d: SM.de_texto(n)
                         for d, n in c["de_del_puesto"].items()}
    return {"categorias": sorted(
        por.values(), key=lambda c: (c["nombre"] or "", str(c["category_id"])))}


def universo_de_marcas(preguntables: Mapping[str, Sequence[str]]) -> dict[str, int]:
    """El universo que la portada de rubros cuenta (C27): las marcas con al
    menos una categoría preguntable —las que entran a la fase de preguntas por
    marca— y las categorías preguntables distintas entre ellas. Sale de
    `Jerarquia.preguntables`, que el servidor arma de la config de marcas y
    de categorías; no se escribe a mano."""
    con = {b: tuple(c) for b, c in preguntables.items() if c}
    return {"marcas": len(con), "rubros": len({c for cs in con.values() for c in cs})}
