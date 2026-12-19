"""El render del drill-down, medido contra el DATO VIVO y no contra una fixture.

**Qué protege este archivo, en dos mitades que se confunden con facilidad.**

1. **Del RENDER** — que cada mención que existe salga como UN solo `<mark>`
   que la cubre entera. Es nuestra, se puede cumplir, y se rompe exactamente
   cuando el resaltado deja de servir. La mide
   `test_el_render_emite_cada_mencion_viva_de_una_pieza`, pasando las
   menciones vivas por el renderer de verdad.

2. **Del DATO** — que `pos_char` apunte a la propia mención (C10). Esa sí es
   una propiedad del dato, es barata, hoy da cero, y es una comprobación
   independiente del contrato de otro frente. Si un repoblado corriera los
   offsets, el síntoma sería un resaltado sobre el texto **equivocado**, que
   es peor que uno partido: el partido se ve y el corrido no.

**Lo que este archivo DEJÓ de afirmar, y por qué.** Hasta `c661525` afirmaba
también que ninguna mención viva traía sintaxis de markdown adentro. Esa
propiedad del dato dejó de cumplirse en `alias-v3` —el matcher guarda el
alias tal cual aparece en el texto, y hay alias que ahí vienen con un `\\-`
o pegados a un `**`— y no va a volver a cumplirse. Ese rojo iba a quedarse
rojo para siempre, por un motivo correcto, sin que nadie pudiera hacer nada
desde ningún frente: un guardia así se vuelve paisaje por construcción. Lo
reemplazó la mitad 1, que es la que de verdad importaba, y el test que la
mide **declara en su docstring qué dejó de cubrir ese retiro**.

`segunlaia.menciones` se repuebla cuando el matcher cambia. Un matcher
corregido puede producir tramos más largos, alias nuevos o coincidencias que
antes no hacía. Si el render dejara de poder dibujarlos, **los tests de
fixture seguirían verdes**, porque la fixture está congelada. Este archivo
es el único que se puede poner rojo por esa causa.

**Qué defensa YA existe aguas abajo.** Esto es lo segundo, y es distinto de
lo primero. Desde `ae8e7b2` el panel **no publica un resaltado que no sea la
mención**: `app._resaltado_fiel` compara, antes de servir, el tramo que el
`<mark>` cubriría contra el texto de la mención, y cuando no coinciden —la
partió el render, la recortó, la perdió, o el `pos_char` apunta a otro
lado— no la resalta. Sale la respuesta **entera**, sin marca, y un chip dice
«N menciones sin resaltar» con el motivo y los nombres
(`vistas.MOTIVOS_DE_OMISION`, `vistas.resaltado_omitido`).

Las dos cosas, separadas, porque se confunden con facilidad:

* **Un rojo acá significa que el renderer no puede marcar de una pieza
  alguna mención que existe.** Lo que cuesta es el resaltado de esas
  menciones: quien lee ve la respuesta completa y el aviso de por qué no
  están marcadas.
* **Un rojo acá NO significa que la pantalla esté mintiendo.** El
  «resaltado corrido sin que nada avise» que este archivo decía proteger ya
  no es el daño expuesto: tiene su propia defensa, aguas abajo, y tiene sus
  propios tests. Un documento que explica por qué existe una defensa se lee
  fácil como si esa defensa todavía faltara —más cuando el test que lo
  acompaña está en rojo—, y eso ya mandó una vez a apagar un incendio
  apagado.

**El dato, medido y no supuesto.** Contra `alias-v4+u-5c8d9a914c33`, las
menciones que el render no puede emitir enteras **no caen sobre el texto
equivocado**: el
`pos_char` de todas apunta a su propia mención, y eso está MEDIDO acá al
lado —`offset_que_no_apunta_a_la_mencion` vale 0 y tiene su propio test—.
Lo que un resaltado partido rompe es la **extensión** de la marca, no el
texto sobre el que cae. Circuló lo contrario —que algunas marcaban otras
palabras— y es falso.

**Ninguna cifra propia está congelada acá.** No se afirma cuántas menciones
hay: se afirma que las que haya cumplen la propiedad. Ni siquiera el número
de controles: la consulta manda el total junto a los detectados, y acá se
comparan entre sí. La única cifra escrita es la de OTRO frente
(`CITA_DE_SCORING`), y va etiquetada como cita, con fecha y dueño, porque su
único trabajo es impedir que se compare con la de acá.

**Y toda cifra de un fallo viaja con su recorte pegado.** Este archivo mide
sobre el corpus del drill-down; scoring mide sobre la tabla entera. Si uno
valida contra una cifra y el otro verifica contra la otra, uno de los dos
concluye mal — y las dos son correctas.

**Distinguir «no pasó nada» de «no pude mirar».** Sin acceso a BigQuery el
test no puede comprobar nada, y un `skip` silencioso se lee igual que un
verde en la línea de resumen. Por eso el salto dice por qué, y
`PANEL_INVARIANTE_VIVA=exigir` lo convierte en un fallo — que es como
debería correr en un pipeline.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.api.panel.markdown import Resaltado, render_con_diagnostico
from segunlaia.api.panel.store import (
    REACTIVOS_VISIBILIDAD,
    TABLA_MENCIONES,
    TABLA_RESPUESTAS,
)

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_INVARIANTE_VIVA") == "exigir"

#: Cuántas menciones se nombran UNA POR UNA antes de que el mensaje cambie
#: de forma.
#:
#: **El criterio, escrito, porque los dos extremos son igual de inútiles.**
#: Un fallo que cuenta —«16 de 7816»— invita a archivarlo; uno que nombra
#: invita a mirarlo. Pero un fallo de 400 menciones no se mira: se
#: scrollea, y vuelve a ser un número. El tope es el punto donde el mensaje
#: deja de caber en una pantalla: cada mención ocupa dos líneas, así que
#: veinte son unas cuarenta líneas y ahí se corta.
#:
#: Pasado el tope el mensaje **no crece, cambia**, y cambia en dos sitios:
#:
#: 1. **La muestra se reparte entre marcas en vez de cortar por arriba.**
#:    Cortar las primeras veinte de una lista ordenada por marca saca veinte
#:    ejemplos de la MISMA marca y esconde las otras doce — justo la
#:    información que hacía falta. Se toma una por marca, dando vueltas,
#:    hasta llenar el tope: así cada marca afectada aparece nombrada al
#:    menos una vez. Bajo el tope no hay nada que repartir y salen todas, en
#:    el orden de la tabla.
#: 2. **Cierra con el recuento POR MARCA de TODAS**, no solo de las
#:    nombradas. Esa línea es la que decide matcher-contra-renderer cuando
#:    son muchas: 400 repartidas en tres marcas son un alias roto; 400 en
#:    trescientas marcas son el renderer. Con pocas el recuento sobra y no
#:    se imprime.
#:
#: El orden, en los dos casos, sale del `ORDER BY` de la consulta: no baila
#: entre corridas, así que dos fallos seguidos se pueden comparar.
TOPE_DE_MENCIONES_NOMBRADAS = 20

#: Y cuántas marcas entran en ese recuento antes de resumirlo también. Una
#: línea de trescientas marcas es otra forma de no decir nada.
TOPE_DE_MARCAS_EN_EL_RECUENTO = 10


def _store():
    try:
        from google.cloud import bigquery

        from segunlaia.api.panel.store import BigQueryPanelStore

        return BigQueryPanelStore(bigquery.Client(project="mi-proyecto"))
    except Exception as e:  # credenciales ausentes, sin red, proyecto sin permiso
        motivo = f"no se pudo abrir BigQuery para comprobar la invariante: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)


@pytest.fixture(scope="module")
def store():
    """El mismo store que midió, para poder volver a preguntarle por el detalle.

    Separado de `medicion` porque el fallo necesita las dos cosas: la cifra
    que dispara y las filas que la explican.
    """
    return _store()


@pytest.fixture(scope="module")
def medicion(store) -> dict:
    try:
        return store.validar_invariante_de_menciones()
    except Exception as e:
        motivo = f"no se pudo medir la invariante contra la tabla: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)


# ── Nombrar, en vez de contar ────────────────────────────────────────────


def _una_linea(texto: str) -> str:
    """El fragmento en una sola línea: los saltos del markdown no aportan acá."""
    return " ".join((texto or "").split())


#: Lo que el render NO puede hacer, puesto en su camino: cada control es un
#: resaltado que `markdown.py` tiene que declarar roto. Van acá por la misma
#: razón que los de la consulta: un cero en «menciones que no salen de una
#: pieza» tiene dos causas —el render funciona, o el `Diagnostico` se
#: rompió— y se ven idénticas.
#:
#: Hay uno por cada campo del `Diagnostico`, y el de `incompletos` es el que
#: importa más: ahí el resaltado NO sale partido en dos, sale UNO solo y más
#: corto. Un detector que contara emisiones lo daría por bueno, y un
#: resaltado corrido es justamente el que no se ve.
#:
#: `(mencion, pos_char, answer_text, campo_que_enciende)`.
CONTROLES_DE_RENDER: tuple[tuple[str, int, str, str], ...] = (
    ("Marca | X", 3, "| Marca | X |\n|---|---|\n| a | b |", "partidos"),
    ("Marca X #", 4, "## Marca X #", "incompletos"),
    ("(https://a.cl/p", 8, "Ver [M](https://a.cl/p) acá", "no_emitidos"),
    ("Marca", 40, "Marca corta", "fuera_de_rango"),
)


def _recorte(store) -> str:
    """El corpus sobre el que mide ESTE archivo, en palabras.

    Viaja pegado a la cifra del fallo y no escrito en la prosa de arriba
    porque es lo único que vuelve comparables dos números que no lo son. El
    frente de scoring mide la misma clase sobre TODAS las filas de
    `menciones`; acá se mide sobre lo que el drill-down efectivamente
    renderiza, que es un subconjunto. Validar contra una cifra y verificar
    contra la otra hace que uno de los dos concluya mal.

    Sale de `store.huella`, no de literales: el recorte que se declara es el
    mismo que la consulta usó.
    """
    return (
        f"corrida {store.run_id} · matcher {store.matcher_version} · "
        f"nivel categoría · status ok · reactivos "
        f"{', '.join(REACTIVOS_VISIBILIDAD)} (la fórmula de "
        f"{store.dimension}, {store.formula_version})"
    )


#: Lo que mide el OTRO frente, CITADO —no medido acá— para que las dos
#: cifras no se comparen por accidente. Es una cita con fecha y dueño, no
#: una medición de este archivo: si envejece, envejece visiblemente.
#:
#: scoring, 2026-10-05: 326 menciones con markdown en el span sobre 742.815
#: filas de `menciones` (todos los reactivos y niveles). Este archivo mide
#: sobre el recorte del drill-down, que es mucho más chico. Las dos son
#: correctas y no son comparables.
CITA_DE_SCORING = (
    "scoring mide la misma clase sobre TODAS las filas de `menciones` "
    "—326 de 742.815, reportado el 2026-10-05— y acá se mide solo sobre lo "
    "que el drill-down renderiza. Las dos cifras son correctas y NO son "
    "comparables: validar contra una y verificar contra la otra hace que "
    "uno de los dos concluya mal."
)


def _menciones_del_drilldown(store) -> list[dict]:
    """Las menciones que el drill-down renderiza, CON el texto en el que caen.

    Trae `answer_text` porque la propiedad que se mide es del render: no se
    puede afirmar nada sobre un resaltado sin pasarlo por el renderer que lo
    dibuja. Son ~28 MB de texto y ~4 s de consulta; el render de las 7.816
    toma otros ~3 s.

    **El recorte es el del drill-down**, el mismo que mira
    `store.validar_invariante_de_menciones`: nivel categoría, status ok,
    reactivos de la fórmula. No es el corpus de scoring — ver
    `CITA_DE_SCORING`.
    """
    sql = f"""
    WITH m AS (
      SELECT response_id, brand_id, mencion, pos_char
      FROM `{TABLA_MENCIONES}`
      WHERE run_id = @run_id AND matcher_version = @matcher_version
        AND brand_id IS NOT NULL
    ), r AS (
      SELECT response_id, answer_text
      FROM `{TABLA_RESPUESTAS}`
      WHERE run_id = @run_id AND level = 'category' AND status = 'ok'
        AND reactivo_id IN UNNEST(@reactivos)
    )
    SELECT m.brand_id, m.response_id, m.mencion, m.pos_char, r.answer_text
    FROM m JOIN r USING (response_id)
    ORDER BY m.brand_id, m.response_id, m.pos_char
    """
    return store._q(sql, reactivos=list(REACTIVOS_VISIBILIDAD))


def _render_de(fila: dict):
    """El diagnóstico de UNA mención, sola sobre su respuesta.

    **De a una y no todas juntas**, aunque la pantalla las dibuje juntas:
    así un diagnóstico encendido se atribuye a SU mención y no a la vecina.
    Hay menciones que se solapan entre sí —282 pares medidos el 2026-10-05,
    cifra que no se afirma en ningún assert— y renderizadas juntas el solape
    ensucia el veredicto de las dos. El solape es una pregunta del matcher,
    no del render.
    """
    return render_con_diagnostico(
        fila["answer_text"],
        [Resaltado(fila["pos_char"], len(fila["mencion"]))],
    )[1]


@pytest.fixture(scope="module")
def render_del_corpus(store) -> dict:
    """Pasa TODAS las menciones del drill-down por el renderer.

    Devuelve `{"filas": …, "rotas": …}`: cuántas se miraron y cuáles no
    salieron de una sola pieza. Una lista, no un conteo: la decisión se toma
    mirándolas.
    """
    try:
        filas = _menciones_del_drilldown(store)
    except Exception as e:
        motivo = f"no se pudieron traer las menciones del drill-down: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    rotas = [f for f in filas if not _render_de(f).limpio]
    return {"filas": filas, "rotas": rotas}


def _muestra_repartida(filas: list[dict], tope: int) -> list[dict]:
    """Hasta `tope` filas, dando vueltas por marca, conservando el orden.

    Ver `TOPE_DE_MENCIONES_NOMBRADAS` para el porqué. Mantiene el orden
    relativo que trajo la consulta dentro de cada marca y entre marcas, así
    que dos corridas con el mismo dato nombran las mismas.
    """
    if len(filas) <= tope:
        return list(filas)
    por_marca: dict[str, list[dict]] = {}
    for f in filas:
        por_marca.setdefault(f["brand_id"], []).append(f)
    elegidas: list[dict] = []
    vuelta = 0
    while len(elegidas) < tope:
        quedaba = False
        for cola in por_marca.values():
            if vuelta < len(cola):
                quedaba = True
                elegidas.append(cola[vuelta])
                if len(elegidas) == tope:
                    break
        if not quedaba:
            break
        vuelta += 1
    orden = {id(f): i for i, f in enumerate(filas)}
    return sorted(elegidas, key=lambda f: orden[id(f)])


def _recuento_por_marca(filas: list[dict]) -> str:
    cuenta: dict[str, int] = {}
    for f in filas:
        cuenta[f["brand_id"]] = cuenta.get(f["brand_id"], 0) + 1
    orden = sorted(cuenta.items(), key=lambda kv: (-kv[1], kv[0]))
    visibles = orden[:TOPE_DE_MARCAS_EN_EL_RECUENTO]
    texto = " · ".join(f"{marca} ×{n}" for marca, n in visibles)
    if len(orden) > len(visibles):
        texto += f" · y {len(orden) - len(visibles)} marcas más"
    return texto


def _fragmento(fila: dict) -> str:
    """El tramo con la sintaxis a la vista, sacado del MISMO texto que se
    renderizó. Antes salía de una segunda consulta que repetía el recorte a
    mano y podía divergir del que disparaba; ahora es la misma fila."""
    p = fila["pos_char"] - 1
    texto = fila["answer_text"] or ""
    return _una_linea(texto[max(p - 30, 0) : p + len(fila["mencion"]) + 30])


def _nombrar_las_menciones(filas: list[dict]) -> str:
    """El cuerpo del fallo: las menciones, con lo necesario para decidir.

    Lo que tiene que poder contestar quien lo lee sin escribir una consulta
    es **si lo arregla el renderer o si el matcher no debió producirlas
    así**, y eso se contesta mirando el tramo que el matcher guardó al lado
    del texto del que lo sacó. Por eso van las cuatro cosas juntas: la
    mención tal cual quedó, de qué marca, en qué respuesta, y el fragmento
    con la sintaxis visible.

    Las filas son las MISMAS que dispararon el fallo —ya vienen medidas—,
    así que no hace falta el aviso de «el guardia midió N y esta lista trae
    M»: no hay dos consultas que puedan divergir.
    """
    lineas = []
    nombradas = _muestra_repartida(filas, TOPE_DE_MENCIONES_NOMBRADAS)
    for f in nombradas:
        lineas.append(
            f"    · «{f['mencion']}» · marca {f['brand_id']}"
            f" · pos_char {f['pos_char']} · respuesta {f['response_id']}"
        )
        lineas.append(f"        …{_fragmento(f)}…")
    if len(nombradas) < len(filas):
        restantes = len(filas) - len(nombradas)
        lineas.append(
            f"    … y {restantes} menciones más. Arriba va UNA POR MARCA, "
            "dando vueltas, no las primeras de la lista."
        )
        lineas.append(f"    Por marca, las {len(filas)}: {_recuento_por_marca(filas)}")
    return "\n".join(lineas)


# ── Los tests ────────────────────────────────────────────────────────────


def test_el_detector_detecta(medicion: dict) -> None:
    """**Este test va primero porque los demás no valen sin él.**

    Un cero en «menciones con markdown» tiene dos causas posibles: que el
    dato esté limpio, o que el detector esté roto. Se ven idénticas. La
    consulta mete filas sintéticas que SÍ violan la invariante y las pasa
    por el mismo predicado que las reales; si no se detectan, el detector no
    funciona y los ceros de abajo no significan nada.

    Se escribió después de que una mutación mostrara que los tres tests de
    abajo **sobrevivían a romper el detector entero**: con el predicado
    anulado seguían dando cero y seguían pasando.

    **Se exigen TODOS los controles, no alguno.** Hay uno por cada carácter
    del alfabeto que el renderer interpreta. Con «al menos uno» este test
    seguía verde mientras al predicado le faltaba la barra invertida, y el
    guardia reportaba 0 sobre 12 menciones reales de `desc-gpt-6-luna-v1`
    que el renderer parte en tres `<mark>`. Los controles funcionaban:
    detectaban lo que sabían detectar. Nadie había revisado el alfabeto.
    """
    puestos = medicion["controles_markdown"]
    assert puestos > 0, (
        "La consulta no puso ningún control de markdown. Sin controles, el "
        "cero de menciones reales no se distingue de un detector roto."
    )
    assert medicion["control_markdown_detectado"] == puestos, (
        f"Solo {medicion['control_markdown_detectado']} de {puestos} controles "
        "de markdown fueron detectados. Cada control vigila UN carácter del "
        "alfabeto: el que se apagó marca un carácter que el predicado dejó de "
        "ver, y el cero de menciones reales no prueba nada sobre esa clase."
    )
    puestos_offset = medicion["controles_offset"]
    assert puestos_offset > 0, "La consulta no puso ningún control de offset."
    assert medicion["control_offset_detectado"] == puestos_offset, (
        "El control con el `pos_char` corrido NO fue detectado: el predicado "
        "del offset está roto, así que su cero no prueba nada."
    )


def test_hay_menciones_que_comprobar(medicion: dict) -> None:
    """Primero: que la medición haya mirado algo.

    Una tabla vacía haría pasar las dos comprobaciones de abajo por
    vacuidad — cero menciones con markdown y cero offsets malos—, que es
    exactamente el «no pude mirar» disfrazado de «no pasó nada».
    """
    assert medicion["menciones"] > 0, (
        "La medición no encontró ninguna mención en el corpus de Visibilidad. "
        "Las comprobaciones de invariante pasarían por vacuidad."
    )


def test_el_diagnostico_del_render_detecta(store) -> None:
    """**Este test va primero porque el de abajo no vale sin él.**

    Un cero en «menciones que el render no emite de una pieza» tiene dos
    causas posibles: que el render funcione, o que el `Diagnostico` se haya
    roto. Se ven idénticas. `CONTROLES_DE_RENDER` pone resaltados que el
    renderer NO puede dibujar enteros y los pasa por el mismo camino que las
    menciones reales; si no se encienden, el cero de abajo no significa nada.

    Es el mismo argumento que `test_el_detector_detecta` hace para el
    predicado de la tabla, aplicado al otro detector. Son dos detectores
    distintos y cada uno necesita el suyo.
    """
    for mencion, pos, fuente, campo in CONTROLES_DE_RENDER:
        diag = render_con_diagnostico(fuente, [Resaltado(pos, len(mencion))])[1]
        assert not diag.limpio, (
            f"El control {mencion!r} NO enciende el diagnóstico del render. "
            "El cero de `test_el_render_emite_cada_mencion_viva_de_una_pieza` "
            "no distingue «el render funciona» de «el detector se rompió»."
        )
        assert getattr(diag, campo), (
            f"El control {mencion!r} tenía que encender `{campo}` y encendió "
            f"{diag}. Cada campo del `Diagnostico` es un modo de falla "
            "distinto: `incompletos` es el resaltado que sale UNO y más "
            "corto —el que no se ve—, y sin su propio control nadie lo vigila."
        )


def test_el_render_emite_cada_mencion_viva_de_una_pieza(
    store, render_del_corpus: dict
) -> None:
    """LA propiedad que hace que el resaltado del drill-down sirva.

    **Qué reemplazó, y por qué.** Hasta `c661525` acá se afirmaba que
    ninguna mención viva traía sintaxis de markdown adentro. Esa es una
    propiedad **del dato** y dejó de cumplirse en `alias-v3`: el matcher
    guarda el alias tal cual aparece en el texto, y hay alias que en el
    texto vienen con un `\\-` o pegados a un `**`. No va a volver a
    cumplirse, así que ese rojo iba a quedarse rojo para siempre por un
    motivo correcto y sin que nadie pudiera hacer nada desde ningún frente.
    Un guardia así se vuelve paisaje por construcción.

    Lo que acá se exige es **nuestro y se puede cumplir**: que el renderer
    emita cada mención que existe como UN solo `<mark>` que la cubre entera.
    Se rompe exactamente cuando el render deja de servir, que es lo que este
    archivo tiene que vigilar.

    **No es aflojar.** Contra el render de `c661525` este test nace ROJO,
    por las mismas 16 menciones que nombraba el anterior.

    ── Lo que este guardia DEJÓ DE MIRAR ─────────────────────────────────

    **Un guardia que se retira tiene que dejar dicho qué dejó de mirar.**

    El guardia anterior, además de lo suyo, señalaba **de rebote** menciones
    que son falsos positivos de MARCA: tramos que el matcher no debió
    producir, y que caían en su red solo porque casualmente traían markdown
    adentro. Este test ya no los ve, y es correcto que no los vea — mide el
    render, y el render ahora los dibuja bien.

    De las 16 que el fallo anterior nombraba, **3 son de esa clase**
    (`la **Segunda` ×2, `la **tercera` ×1): «la Segunda Fuerza Exportadora
    de Chile» no es el diario y «la tercera app de viajes» no es el diario.
    Quedan abiertas. Las otras 13 —11 de barra
    invertida y los 2 de `grupo **Ultramar`— eran higiene de span y se
    cierran con el arreglo del render: `La Segunda` y `Grupo Ultramar` son
    nombres de marca de dos palabras, así que el tramo guardado SÍ es el
    alias.

    **Y lo que lo vuelve frágil, que es el punto:** esa alarma dependía del
    markdown. `la tercera app de viajes` **sin** asteriscos sería igual de
    falsa y nadie la habría visto nunca. El guardia viejo no cubría esa
    clase: tropezaba con una parte por casualidad. Construir acá un guardia
    de ambigüedad léxica sería un error —es criterio de matcher, no de
    render— así que lo que queda es el hueco, escrito.

    ── El recorte ────────────────────────────────────────────────────────

    La cifra del fallo viaja **con su predicado pegado**. Ver `_recorte` y
    `CITA_DE_SCORING`.
    """
    filas, rotas = render_del_corpus["filas"], render_del_corpus["rotas"]
    assert filas, (
        "La consulta no trajo ninguna mención del corpus del drill-down. Un "
        "cero sobre cero no dice nada del render."
    )
    assert not rotas, (
        f"{len(rotas)} de {len(filas)} menciones no salen como un solo "
        f"<mark> que las cubra enteras.\n"
        f"    Medido sobre — {_recorte(store)}.\n"
        f"    OJO: {CITA_DE_SCORING}\n"
        "Acá están, una por una, con el texto del que salieron. La decisión "
        "es si el renderer tiene que consumir esa sintaxis o si el matcher "
        "no debió producir ese tramo así — se contesta mirándolas:\n"
        + _nombrar_las_menciones(rotas)
        + "\nAguas abajo esto NO sale como un resaltado corrido: "
        "`app._resaltado_fiel` no marca lo que no puede marcar entero y el "
        "chip de `vistas.resaltado_omitido` lo declara. Lo que se pierde es "
        "la marca, no la respuesta."
    )


def test_el_offset_vivo_sigue_apuntando_a_la_mencion(medicion: dict) -> None:
    """La otra mitad: `SUBSTR(answer_text, pos_char, LENGTH(mencion))`.

    Va en su propio test porque una aserción por ausencia puesta detrás de
    otra puede no ejecutarse nunca: si las dos vivieran juntas, un cambio
    que rompiera las dos se atribuiría solo a la primera.
    """
    assert medicion["offset_que_no_apunta_a_la_mencion"] == 0, (
        f"{medicion['offset_que_no_apunta_a_la_mencion']} de "
        f"{medicion['menciones']} menciones tienen un `pos_char` que no apunta "
        "a su propio texto. El <mark> del drill-down queda corrido."
    )


#: Las condiciones de `store.resumir_invariante`, cada una con cómo se lee
#: cuando es ELLA la que tumbó el veredicto. Están acá para NOMBRAR la que
#: falló, no para recalcular el veredicto: el veredicto sigue siendo el que
#: viaja en la fila. Si un día `resumir_invariante` suma una condición que
#: esta lista no tiene, el mensaje lo dice en vez de callarse (ver abajo).
_CONDICIONES = (
    (
        lambda f: f.get("menciones", 0) > 0,
        "la medición no miró ninguna mención: los ceros de abajo se cumplen "
        "por vacuidad (ver `test_hay_menciones_que_comprobar`)",
    ),
    (
        lambda f: f.get("offset_que_no_apunta_a_la_mencion", -1) == 0,
        "hay menciones cuyo `pos_char` no apunta a su propio texto (ver "
        "`test_el_offset_vivo_sigue_apuntando_a_la_mencion`)",
    ),
    (
        lambda f: f.get("controles_markdown", 0) > 0
        and f.get("control_markdown_detectado", -1) == f.get("controles_markdown"),
        "no se detectaron TODOS los controles de markdown: el detector está "
        "roto y ningún cero de arriba prueba nada (ver `test_el_detector_detecta`)",
    ),
    (
        lambda f: f.get("controles_offset", 0) > 0
        and f.get("control_offset_detectado", -1) == f.get("controles_offset"),
        "no se detectaron TODOS los controles de offset (ver "
        "`test_el_detector_detecta`)",
    ),
)


def _por_que_no_concluye(medicion: dict) -> str:
    caidas = [texto for ok, texto in _CONDICIONES if not ok(medicion)]
    if not caidas:
        return (
            "    Ninguna de las condiciones que este mensaje sabe mirar explica "
            "el veredicto. O sea que `store.resumir_invariante` exige algo que "
            "`_CONDICIONES` no tiene: el mensaje se quedó atrás del criterio y "
            "hay que mirarlo ahí."
        )
    return "\n".join(f"    · {t}" for t in caidas)


def test_la_medicion_concluye_por_si_misma(medicion: dict) -> None:
    """El resumen viaja calculado, para que el panel desplegado lo pueda
    mostrar sin reimplementar el criterio en el front.

    **Qué nombra este fallo, y por qué no son las menciones.** Le corresponde
    el mismo criterio que al de arriba —nombrar en vez de contar—, pero lo
    que tiene que nombrar es otra cosa. Este test no mide el dato: mide que
    `store.resumir_invariante` concluya lo mismo que concluyeron los cuatro
    tests de arriba, para que el panel pueda mostrar el veredicto sin volver
    a escribir el criterio en el front. Su `False` tiene **cuatro** causas
    posibles y son trabajos distintos —offset corrido, detector de markdown
    roto, detector de offset roto, tabla vacía—, así que lo que faltaba acá
    era decir **cuál cayó**. Repetir la lista de menciones sería una segunda copia de
    la misma lista en la misma corrida, que es justo lo que hace que una
    lista se deje de leer.
    """
    assert medicion["cada_offset_apunta_a_su_mencion"] is True, (
        "`resumir_invariante` dice que la medición NO permite afirmar que "
        "cada `pos_char` cae sobre su propia mención. El panel publica este "
        "veredicto en un chip, así que mientras esté en False el chip no "
        "puede decir que se comprobó.\n"
        "La condición que cayó:\n" + _por_que_no_concluye(medicion)
    )
