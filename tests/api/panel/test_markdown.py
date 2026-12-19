"""El render de las respuestas, y el resaltado de la mención en `pos_char`.

**Qué defiende esta suite.** Dos requisitos que chocan: la pantalla no puede
mostrar markdown crudo, y la mención se resalta con un offset que apunta al
markdown CRUDO. La conciliación se apoya en una invariante del dato —ninguna
mención cruza un delimitador— que acá se EXIGE en vez de asumirse.

**Las fixtures.** `respuestas.ejemplo.json` son 8 respuestas de ejemplo
escritas a mano, con la forma de una fila de `raw_responses` y sus menciones
(`pos_char` en base 1, como en `segunlaia.menciones`). No vienen de ninguna
IA: cada una tiene la forma de markdown que el panel tiene que dibujar.

Las 8 cubren, una cada una: delimitadores escapados `\\*\\*`, paréntesis
escapados, tabla, negrita plana, encabezado, lista numerada, link markdown y
mención con acentos.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from segunlaia.api.panel.markdown import (
    Resaltado,
    render,
    render_con_diagnostico,
)
from segunlaia.api.panel.store import SINTAXIS_DE_MARKDOWN

FIXTURE = Path(__file__).parent / "respuestas.ejemplo.json"


def _cargar() -> list[dict]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["respuestas"]


RESPUESTAS = _cargar()
IDS = [f"{r['_criterio']}-{r['platform']}" for r in RESPUESTAS]


def _visible(html: str) -> str:
    """El texto que el usuario LEE: el HTML sin las etiquetas que el render
    pone a propósito. Es sobre esto que se mide si algo se filtró."""
    return re.sub(r"<[^>]+>", "", html)


def _resaltados(r: dict) -> list[Resaltado]:
    return [
        Resaltado(m["pos_char"], len(m["mencion"]), m["brand_id"]) for m in r["menciones"]
    ]


def _trae_sintaxis_de_markdown(mencion: str) -> bool:
    """El MISMO predicado que `store.validar_invariante_de_menciones` corre
    contra la tabla viva, no una copia escrita a mano acá.

    Esta función existe por un defecto que se pagó: el alfabeto estaba
    escrito dos veces —una en el SQL y otra acá dentro— y las dos copias
    tenían el mismo hueco. Cuando se arregló el SQL, esta se habría quedado
    atrás **sin ponerse roja**, porque la fixture está congelada y no trae
    ninguna mención con un `\\` adentro. Un predicado repetido es una
    política repetida, y tarde o temprano difieren.

    `SINTAXIS_DE_MARKDOWN` está escrito para servir igual a RE2 (BigQuery) y
    a `re` (Python), que es justamente lo que permite tener uno solo.
    """
    return bool(re.search(SINTAXIS_DE_MARKDOWN, mencion))


# Una mención REAL de `desc-gpt-6-luna-v1`, un matcher que está en la tabla
# hoy. No entra a `respuestas.ejemplo.json` —esa fixture tiene una fila por
# forma de markdown, y la barra invertida no es una de ellas— pero sí tiene
# que estar en el CAMINO del predicado, que es lo que este archivo comprueba.
MENCION_CON_ESCAPE = "Colo\\-Colo"
FUENTE_CON_ESCAPE = "Hoy Colo\\-Colo lidera el torneo"


# ── La invariante sobre la que se construyó el módulo ──────────────────────


@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_la_mencion_cae_donde_dice_pos_char(r: dict) -> None:
    """`SUBSTR(answer_text, pos_char, LENGTH(mencion)) = mencion`.

    Es el contrato de C10 sobre el que se apoya TODO el resaltado. Si se
    rompe, el `<mark>` queda corrido y resalta texto que no es la marca.
    """
    for m in r["menciones"]:
        i = m["pos_char"] - 1
        recorte = r["answer_text"][i : i + len(m["mencion"])]
        assert recorte == m["mencion"], (
            f"pos_char {m['pos_char']} de {m['brand_id']} no apunta a la mención: "
            f"la tabla dice {m['mencion']!r} y ahí dice {recorte!r}. "
            "El resaltado del drill-down se apoya en este offset."
        )


@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_ninguna_mencion_contiene_sintaxis_de_markdown(r: dict) -> None:
    """Ninguna mención trae adentro un carácter que el renderer interprete.

    Esta es LA razón por la que el render puede consumir la sintaxis y aun
    así emitir cada mención como un solo `<mark>`: si una mención no tiene
    markdown adentro, no puede cruzar un delimitador. El día que el matcher
    devuelva una mención con un `*`, este test se pone rojo ANTES que la
    pantalla, que es exactamente para lo que está.

    **Cuáles son esos caracteres no se enumera acá.** El alfabeto vive en
    `store.SINTAXIS_DE_MARKDOWN`, derivado de `markdown.py`; una lista
    escrita en esta docstring se desactualiza en silencio, y una docstring
    que miente sobre lo que el test mide es peor que ninguna.
    """
    for m in r["menciones"]:
        assert not _trae_sintaxis_de_markdown(m["mencion"]), (
            f"La mención {m['mencion']!r} de {m['brand_id']} trae sintaxis de "
            "markdown. El resaltado por tramo contiguo deja de estar garantizado: "
            "hay que revisar `_inline` antes de confiar en el `<mark>`."
        )


def test_el_predicado_de_esta_suite_NO_es_ciego_a_los_escapes() -> None:
    """El hueco que tenía el predicado escrito a mano, puesto en su camino.

    La fixture no trae menciones con `\\` adentro: por eso el test de
    arriba seguía verde con un predicado que no veía la barra invertida. Un verde que no puede ponerse
    rojo no es una comprobación.

    Esta mención es real —`desc-gpt-6-luna-v1` la tiene en la tabla hoy—.
    Las dos mitades se exigen juntas a propósito: que el renderer tenga que
    CONSUMIRLE la barra invertida es lo que justifica que el predicado del
    dato tenga que verla.

    **Qué cambió con D-panel-2.** Antes se exigía que el render la ROMPIERA
    (salía en tres `<mark>`). Ahora sale en uno solo —el arreglo— y lo que
    se exige es lo que siempre importó: que el texto que llega a la pantalla
    NO sea la mención tal cual está en la tabla, porque el render tuvo que
    comerse la sintaxis. Si un día el renderer dejara de interpretar la
    barra invertida, el `<mark>` diría `Colo\\-Colo` y esto se pone rojo.
    """
    pos = FUENTE_CON_ESCAPE.index(MENCION_CON_ESCAPE) + 1
    html_out, diag = render_con_diagnostico(
        FUENTE_CON_ESCAPE, [Resaltado(pos, len(MENCION_CON_ESCAPE))]
    )
    marcas = re.findall(r"<mark[^>]*>(.*?)</mark>", html_out, flags=re.S)
    assert diag.limpio and len(marcas) == 1, (
        f"{MENCION_CON_ESCAPE!r} no sale de una sola pieza ({diag}, "
        f"{marcas}). Desde D-panel-2 tiene que salir en UN `<mark>`."
    )
    assert marcas != [MENCION_CON_ESCAPE], (
        f"El renderer dibujó {MENCION_CON_ESCAPE!r} tal cual: dejó de "
        "interpretar la barra invertida. Este test mide otra cosa y hay que "
        "revisar el alfabeto entero."
    )
    assert _trae_sintaxis_de_markdown(MENCION_CON_ESCAPE), (
        f"El predicado de esta suite no ve {MENCION_CON_ESCAPE!r}, y el "
        "renderer tiene que consumirle la barra. El test de arriba va a "
        "seguir verde sobre menciones que la tabla y la pantalla dicen "
        "distinto."
    )


# ── El render sobre las respuestas de ejemplo ─────────────────────────────────────


@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_cada_mencion_sale_como_un_solo_mark(r: dict) -> None:
    """El diagnóstico en caliente no reporta nada.

    `partidos` significa que salió cortada en dos `<mark>`; `incompletos`,
    que salió corrida porque la sintaxis se comió una parte; `no_emitidos`,
    que no salió. Los tres son el síntoma de que el offset cruzó sintaxis.
    """
    _html, diag = render_con_diagnostico(r["answer_text"], _resaltados(r))
    assert diag.limpio, (
        f"El render partió, corrió o perdió menciones: {diag}. "
        "Cada mención tiene que salir como UN tramo contiguo y completo."
    )


@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_el_texto_de_cada_mark_es_exactamente_la_mencion(r: dict) -> None:
    """Chequea CONTENIDO, no presencia: que haya un `<mark>` no alcanza si
    adentro tiene el texto corrido un carácter."""
    html = render(r["answer_text"], _resaltados(r))
    marcados = re.findall(r"<mark[^>]*>(.*?)</mark>", html, flags=re.S)
    esperados = sorted(m["mencion"] for m in r["menciones"])
    import html as _h

    obtenidos = sorted(_h.unescape(x) for x in marcados)
    assert obtenidos == esperados, (
        "El texto resaltado no coincide con las menciones de la tabla.\n"
        f"  esperado: {esperados}\n  obtenido: {obtenidos}"
    )


# Cada patrón en su propio test: una aserción por ausencia puesta después de
# otra puede no ejecutarse nunca, porque el mutante muere en la primera.
PROHIBIDO = {
    "negrita": r"\*\*",
    "encabezado": r"(?m)^\s*#{1,6}\s",
    "fila_de_tabla": r"(?m)^\s*\|",
    "backtick": r"`",
    "link_markdown": r"\[[^\]\n]*\]\([^\)\s]+\)",
    "vineta": r"(?m)^\s*[-*+]\s+\S",
}


@pytest.mark.parametrize("patron", sorted(PROHIBIDO), ids=sorted(PROHIBIDO))
@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_no_queda_markdown_crudo_en_pantalla(r: dict, patron: str) -> None:
    """Ningún markdown sobrevive al render, en ninguna de las 8 formas.

    La regla: nunca mostrar `.md` sin formatear.
    """
    visible = _visible(render(r["answer_text"], _resaltados(r)))
    hallazgo = re.search(PROHIBIDO[patron], visible)
    assert hallazgo is None, (
        f"Sobrevivió markdown de tipo {patron!r} al render: "
        f"{visible[max(hallazgo.start() - 60, 0) : hallazgo.end() + 60]!r}"
    )


# ── Comportamiento puntual, con casos mínimos ─────────────────────────────


def test_delimitador_escapado_se_lee_como_negrita() -> None:
    """`\\*\\*X\\*\\*` es la forma en que `google_ai_mode` y `copilot`
    devuelven la negrita. Un renderer ingenuo des-escapa y estampa `**` en
    pantalla, que es justo lo prohibido."""
    html = render(r"Destaca \*\*Entel\*\* en el sector.")
    assert "<strong>Entel</strong>" in html
    assert "*" not in _visible(html)


def test_negrita_plana_se_convierte() -> None:
    assert "<strong>Entel</strong>" in render("Destaca **Entel** hoy.")


def test_negrita_sin_pareja_se_descarta() -> None:
    """D-panel-1: un `**` sin cerrar se borra en vez de mostrarse literal."""
    visible = _visible(render("Un **sin cerrar hasta el final"))
    assert "Un sin cerrar hasta el final" == visible


def test_asterisco_suelto_entre_espacios_se_conserva() -> None:
    """Ahí el `*` no es sintaxis, es un carácter. Borrarlo sería mutilar el
    texto del modelo — el caso de una multiplicación."""
    assert "3 * 4" in _visible(render("La cuenta da 3 * 4 exacto."))


def test_html_del_modelo_se_escapa() -> None:
    """El texto viene de un LLM: es entrada no confiable."""
    html = render("Dijo <script>alert(1)</script> y siguió.")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_resaltado_adentro_de_una_negrita_no_se_parte() -> None:
    """El 36 % de las menciones vive adentro de un `**`. Es el caso normal,
    no el borde."""
    fuente = "Destaca **Entel** hoy."
    html, diag = render_con_diagnostico(fuente, [Resaltado(fuente.index("Entel") + 1, 5)])
    assert diag.limpio
    assert "<strong><mark class=\"mencion\">Entel</mark></strong>" in html


def test_un_resaltado_que_sale_CORTO_se_reporta_incompleto() -> None:
    """El detector tiene que DETECTAR. Si esto no se enciende, el
    diagnóstico de `test_cada_mencion_sale_como_un_solo_mark` es decorativo
    y no prueba nada.

    Ojo con el modo de falla, que es el que importa: acá el resaltado **NO
    sale partido en dos**. Sale UN solo `<mark>`, más corto que la mención,
    y un detector que solo contara emisiones lo daría por bueno. Por eso el
    diagnóstico cuenta caracteres cubiertos y no veces. Un resaltado corrido
    o recortado no se ve; uno partido sí.

    **Qué caso se usa, y por qué cambió.** Antes se usaba un tramo que se
    comía un `**`. Desde D-panel-2 ese caso ya no es una falla: el render
    consume el delimitador, lo ACREDITA en `cubiertos` y emite la mención
    entera — que es exactamente el arreglo. El canario tuvo que mudarse a
    una falla que sigue siéndolo: un tramo que se mete en el marcador de un
    BLOQUE. El `#` de cierre de un encabezado no es texto y el bloque lo
    descarta antes de llegar a `_inline`, así que el `<mark>` sale entero y
    corto, sin nada que lo acredite.
    """
    fuente = "## Marca X #"
    # El tramo incluye el `#` de cierre, que el encabezado descarta.
    corto = Resaltado(fuente.index("Marca") + 1, len("Marca X #"))
    html_out, diag = render_con_diagnostico(fuente, [corto])
    assert len(re.findall(r"<mark", html_out)) == 1, (
        "Este caso tiene que salir en UN solo `<mark>`: si saliera partido "
        f"mediría `partidos` y no `incompletos`. Salió: {html_out!r}"
    )
    assert diag.incompletos == [0], (
        "Un resaltado que sale más corto que su mención tiene que salir en "
        f"`incompletos`; salió {diag}."
    )
    assert diag.partidos == [], (
        f"Este caso no tiene que salir partido: {diag}. Si lo estuviera, el "
        "canario de `cubiertos` volvería a estar sin cubrir."
    )


def test_un_resaltado_partido_en_dos_se_reporta_partido() -> None:
    """El otro modo: el tramo cae a los dos lados de sintaxis consumida, y
    sale como DOS `<mark>`."""
    fuente = "El **Banco** de Chile opera."
    # Cubre «Banco** de», o sea texto · delimitador · texto.
    partido = Resaltado(fuente.index("Banco") + 1, len("Banco** de"))
    _html, diag = render_con_diagnostico(fuente, [partido])
    assert diag.partidos == [0], f"Tenía que salir partido; salió {diag}."


def test_un_resaltado_fuera_del_texto_se_reporta() -> None:
    """Distingue «no pasó nada» de «no pude mirar»."""
    _html, diag = render_con_diagnostico("corto", [Resaltado(400, 5)])
    assert diag.fuera_de_rango == [0]


def test_offsets_con_acentos() -> None:
    """`pos_char` cuenta caracteres Unicode, igual que `SUBSTR` de BigQuery.
    Si alguien pasara a contar bytes, acá se corre el resaltado."""
    fuente = "La Compañía Sudamericana opera hace años."
    html = render(fuente, [Resaltado(fuente.index("Compañía") + 1, len("Compañía"))])
    assert ">Compañía</mark>" in html


def test_tabla_se_convierte_en_tabla() -> None:
    html = render("| Marca | Nota |\n|---|---|\n| Entel | alta |\n")
    assert "<th>Marca</th>" in html and "<td>Entel</td>" in html


def test_lista_numerada_se_convierte() -> None:
    html = render("1. uno\n2. dos\n")
    assert "<ol>" in html and html.count("<li>") == 2


def test_encabezado_no_arranca_en_h1() -> None:
    """El h1 es de la página, no del texto del modelo: si el LLM escribe
    `# Título`, no puede competir con el encabezado del panel."""
    assert "<h2>" in render("# Titulo\n") and "<h1>" not in render("# Titulo\n")


def test_texto_vacio_no_revienta() -> None:
    assert render("") == ""
    assert render(None) == ""


# ── Huecos que encontró la mutación ───────────────────────────────────────
# Los cuatro de abajo nacieron de mutantes que SOBREVIVIERON a la primera
# vuelta. Cada uno cierra un camino que la suite no miraba.


def test_un_resaltado_que_arranca_dentro_de_la_sintaxis_no_la_mete_en_el_mark() -> None:
    """Si el tramo empieza sobre un delimitador, el `<mark>` no puede
    arrastrar el `*` adentro.

    Es el modo degradado —no debería pasar con el dato de hoy— pero si pasa,
    la regla de «cero markdown en pantalla» sigue mandando: el resaltado se
    recorta al texto, no se lleva la sintaxis puesta.
    """
    fuente = "Destaca **Entel** hoy."
    # Arranca en el segundo `*`, o sea un carácter ANTES del texto.
    html, _diag = render_con_diagnostico(
        fuente, [Resaltado(fuente.index("**") + 2, len("*Entel"))]
    )
    marcados = re.findall(r"<mark[^>]*>(.*?)</mark>", html, flags=re.S)
    assert marcados == ["Entel"], (
        f"El resaltado se llevó sintaxis adentro: {marcados}. El `<mark>` "
        "tiene que recortarse al texto que efectivamente se emite."
    )


def test_dos_asteriscos_sueltos_no_se_leen_como_una_cursiva() -> None:
    """La regla de pegado existe para esto.

    Sin ella, «3 * 4 y 5 * 6» convierte todo lo del medio en cursiva y se
    come los dos asteriscos: el lector ve «3 4 y 5 6» en itálica y el texto
    del modelo quedó alterado. Un solo asterisco suelto no alcanza para
    detectarlo, porque sin pareja igual sobrevive.
    """
    visible = _visible(render("La cuenta da 3 * 4 y también 5 * 6 exacto."))
    assert visible == "La cuenta da 3 * 4 y también 5 * 6 exacto.", (
        f"Los asteriscos separados por espacio se leyeron como sintaxis: {visible!r}"
    )


def test_un_resaltado_que_cae_entero_sobre_sintaxis_se_reporta_no_emitido() -> None:
    """Dentro de rango pero nunca emitido: el tercer modo de falla.

    Distingue «no pasó nada» de «no pude mirar». Sin esta señal, un
    resaltado que desaparece del todo se ve igual que uno que salió bien.
    """
    fuente = "Destaca **Entel** hoy."
    solo_sintaxis = Resaltado(fuente.index("**") + 1, 2)  # cae justo sobre el `**`
    _html, diag = render_con_diagnostico(fuente, [solo_sintaxis])
    assert diag.no_emitidos == [0], (
        f"Un resaltado que cae entero sobre sintaxis consumida tiene que salir "
        f"en `no_emitidos`; salió {diag}."
    )


def test_link_con_corchetes_escapados_se_convierte() -> None:
    """La otra cara del escapado: `google_ai_mode` también escapa los
    corchetes del link. Sin reconocerlos, el `[` se descarta y el
    `](url)` queda a la vista."""
    html = render(r"Ver \[el listado\]\(https://cmf.cl/x\) para el detalle.")
    assert '<a href="https://cmf.cl/x"' in html
    visible = _visible(html)
    assert "[" not in visible and "]" not in visible and "(" not in visible, (
        f"Quedó sintaxis de link a la vista: {visible!r}"
    )


def test_la_cursiva_exige_que_el_delimitador_que_ABRE_pegue_al_contenido() -> None:
    """El caso que solo cubre la regla de apertura.

    La cursiva tiene dos compuertas —el `*` que abre pega al contenido y el
    que cierra también— y la de cierre tapa casi todo. Este es el caso donde
    solo la de apertura decide: el primer `*` viene con espacio a la derecha
    y el segundo pega a su izquierda. Sin la regla de apertura, «3 * 4x*» se
    convierte en «3 <em> 4x</em>» y se comen los dos asteriscos del texto
    del modelo.

    Se escribió después de que el mutante `pega_der = True` sobreviviera a
    un caso con dos asteriscos sueltos: ahí la compuerta de cierre lo
    mataba, y la de apertura quedaba sin probar.
    """
    assert render("Da 3 * 4x* y sigue.") == "<p>Da 3 * 4x* y sigue.</p>"


# ── El HTML, bien anidado ─────────────────────────────────────────────────


def _mal_anidados(html_salido: str) -> list[str]:
    """Las etiquetas que cierran fuera de orden. Vacío es lo esperado.

    Un parser propio y no `html.parser` de la stdlib: ese es tolerante por
    diseño —reordena y cierra solo, igual que un navegador— y lo que acá se
    quiere medir es justamente lo que el navegador tendría que arreglar.
    """
    pila: list[str] = []
    errores: list[str] = []
    vacias = {"br", "hr", "img", "input", "meta", "link"}
    for cierra, nombre in re.findall(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)[^>]*>", html_salido):
        if nombre.lower() in vacias:
            continue
        if cierra:
            if not pila:
                errores.append(f"</{nombre}> sin apertura")
            elif pila[-1] != nombre:
                errores.append(f"</{nombre}> cierra sobre <{pila[-1]}> abierto")
                pila.pop()
            else:
                pila.pop()
        else:
            pila.append(nombre)
    errores += [f"<{t}> sin cerrar" for t in pila]
    return errores


@pytest.mark.parametrize("r", RESPUESTAS, ids=IDS)
def test_el_html_sale_bien_anidado(r: dict) -> None:
    """Ningún `<mark>` cruza el borde de otra etiqueta.

    **Por qué esto es un test y no una confianza.** Desde D-panel-2 el
    `<mark>` sobrevive a la sintaxis consumida: `_texto` lo deja ABIERTO
    entre dos trozos del mismo tramo. Esa es la pieza que arregló el
    resaltado partido, y es también la única forma nueva de romper el HTML:
    un `<mark>` que se abre adentro de un `<strong>` y cierra afuera.

    Y la consecuencia de romperlo es exactamente el daño que este módulo no
    se puede permitir. Un `<mark>` sin cerrar, o cerrado fuera de orden, el
    navegador lo «arregla» **extendiendo la marca** sobre todo lo que viene
    después: un resaltado derramado sobre texto ajeno, que señala el texto
    equivocado y no se nota. Un resaltado partido se ve; uno corrido, no.

    **Visto fallar** contra la mutación que hace que
    `markdown._cerrar_si_nacio_adentro` devuelva siempre `""` —o sea, que
    una marca nacida adentro de un elemento sobreviva al cierre de ese
    elemento—. Sin este test, esa mutación la cazaba un solo test de toda la
    suite, y por un síntoma indirecto.
    """
    html_out = render(r["answer_text"], _resaltados(r))
    assert _mal_anidados(html_out) == [], (
        f"El HTML de {r['response_id']} sale mal anidado: "
        f"{_mal_anidados(html_out)}. El navegador lo cierra por su cuenta y "
        "el `<mark>` se derrama sobre el texto que sigue."
    )


#: Tramos que CRUZAN el borde de un elemento, en las dos direcciones. La
#: fixture de ejemplo no tiene ninguno —y por eso el test de arriba, solo
#: con ella, pasaba sobre una mutación que rompía el anidamiento—, así que
#: estos van construidos y se dice que lo son.
#:
#: `(nombre, fuente, mencion)`. El tramo se ubica por `index`.
CRUCES_DE_ELEMENTO = (
    # Nace ADENTRO de la negrita y sigue afuera. Es la dirección peligrosa:
    # el `<mark>` no puede sobrevivir al `</strong>`, así que el resaltado
    # tiene que salir PARTIDO. Lo prohibido no es partirlo, es cerrarlo mal.
    ("nace_adentro_sale_afuera", "Destaca **Entel** hoy.", "Entel** ho"),
    # Abre AFUERA y la negrita abre adentro: ésta sí sale de una pieza,
    # porque el elemento se suprime (D-panel-2).
    ("abre_afuera_cruza_negrita", "Es la **Red Nacional** hoy.", "la **Red"),
    # Dentro de una cursiva, cruzando hacia afuera.
    ("nace_en_cursiva", "Dice *Entel* y sigue.", "Entel* y"),
    # Dentro del texto de un link, cruzando hacia afuera.
    ("nace_en_link", "Ver [Entel](https://a.cl) hoy.", "Entel"),
)


@pytest.mark.parametrize(
    "nombre, fuente, mencion", CRUCES_DE_ELEMENTO,
    ids=[c[0] for c in CRUCES_DE_ELEMENTO],
)
def test_un_tramo_que_cruza_un_elemento_sale_bien_anidado(
    nombre: str, fuente: str, mencion: str
) -> None:
    """Los cruces, que la fixture congelada no tiene.

    Un tramo que NACE adentro de un `<strong>` y sigue afuera no se puede
    marcar de una pieza: el `</strong>` llega primero. Lo correcto es
    cerrarlo ahí y DECLARARLO partido —`app._resaltado_fiel` después no lo
    marca—; lo incorrecto es dejarlo abierto, porque el navegador extiende
    la marca sobre el texto que sigue y nadie lo nota.

    **Visto fallar** contra la mutación que hace que
    `markdown._cerrar_si_nacio_adentro` devuelva siempre `""`.
    """
    pos = fuente.index(mencion) + 1
    html_out, diag = render_con_diagnostico(fuente, [Resaltado(pos, len(mencion))])
    assert _mal_anidados(html_out) == [], (
        f"{nombre}: HTML mal anidado {_mal_anidados(html_out)} en "
        f"{html_out!r}. El navegador cierra por su cuenta y el `<mark>` se "
        "derrama sobre lo que sigue."
    )
    # Y lo que se marcó no se sale del tramo, salga en una pieza o en dos.
    marcado = "".join(
        __import__("html").unescape(m)
        for m in re.findall(r"<mark[^>]*>(.*?)</mark>", html_out, flags=re.S)
    )
    assert marcado in mencion or len(marcado) <= len(mencion), (
        f"{nombre}: lo marcado ({marcado!r}) es más largo que la mención "
        f"({mencion!r}): el resaltado se derramó."
    )


def test_el_detector_de_mal_anidado_detecta() -> None:
    """El canario del canario: si `_mal_anidados` no ve nada, el de arriba
    es decorativo y pasa sobre cualquier HTML."""
    assert _mal_anidados("<p><strong><mark>X</strong></mark></p>")
    assert _mal_anidados("<p><mark>X</p>")
    assert _mal_anidados("<p>X</mark></p>")
    assert _mal_anidados("<p><strong><mark>X</mark></strong></p>") == []
