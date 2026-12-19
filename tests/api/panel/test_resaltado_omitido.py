"""Cuando el tramo marcado no es la mención, el panel NO resalta.

**Qué defecto cierra.** El drill-down marcaba la mención con un `<mark>` en
`pos_char` y, cuando el render no podía ubicarla bien, la marcaba igual y
ponía al lado un chip «resaltado incierto». O sea: una marca amarilla sobre
un tramo que no es la mención, con una advertencia. Un resaltado corrido
señala el texto equivocado; no resaltar no señala nada. Para quien lee,
encontrar un nombre a ojo en una respuesta es trivial; decidir si creerle a
un resaltado que viene con una advertencia, no.

**Dónde está el corte.** NO en «la mención trae un `*`» ni en «trae un `\\`»
—eso describe los 16 casos medidos hoy, no la propiedad—, sino en **si el
tramo marcado coincide con la mención**. Se comprueba en dos mitades, y cada
una tiene su test acá:

1. que el tramo de origen SEA la mención (`answer_text[pos_char…]`), que es
   lo único que el renderer no puede ver porque recibe un `inicio` y un
   `largo`, nunca el texto;
2. que haya salido de UNA pieza y entera, que es lo que mide el
   `Diagnostico` de `markdown.py`.

El argumento completo vive en `vistas.MOTIVOS_DE_OMISION`, al lado de las
frases que el lector lee.

**Los textos son REALES**, sacados de `segunlaia.menciones` con
`alias-v4+u-5c8d9a914c33` (las 16 menciones con sintaxis de markdown de las
7.816 del corpus del drill-down). Inventarlos mediría el invento: lo que
rompe el render es cómo escribe el modelo, no cómo escribiría uno.

**Qué cambió con D-panel-2.** Las 16 ahora salen de una pieza y SÍ se
resaltan: el renderer les consume la sintaxis. O sea que hoy **no queda
ninguna mención real que el renderer no pueda emitir entera**, y el guardia
de «no se resalta» se quedaría sin caso. Para que siga teniendo uno, el
único tramo construido del archivo es `PARTIDO_MENCION` —texto real, tramo
armado a mano cruzando un borde de bloque— y está declarado como tal donde
se define. El corte sigue siendo el mismo; lo que cambió es qué lo cruza.

**Fixture propia, no `datos_panel.DATOS`.** Esa fixture es la de la pantalla
normal y la miran una docena de tests; meterle respuestas rotas cambiaría lo
que ellos miden. Acá se arma un store con lo mínimo para preguntar por una
celda.
"""
from __future__ import annotations

import copy
import re
from html import unescape

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import vistas
from segunlaia.api.panel.markdown import render, texto_plano
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS

# ── Los textos, tal como están en la tabla ────────────────────────────────
#
# `Colo\-Colo`: el guión escapado. El renderer se come la barra y emite el
# `-` literal. Hasta `c661525` el resaltado salía en TRES `<mark>` —`Colo`,
# `-`, `Colo`—: tres pastillas con su borde redondeado cada una, que en
# Chrome se leían como tres hallazgos, y el panel prefería no marcar nada.
# Desde D-panel-2 sale en UNO solo, `Colo-Colo`, y SÍ se resalta.
BARRA_TEXTO = (
    "Los principales y más exitosos clubes de fútbol en Chile son el "
    "Colo\\-Colo, la Universidad de Chile y la Universidad Católica."
)
BARRA_MENCION = "Colo\\-Colo"
BARRA_POS = BARRA_TEXTO.index(BARRA_MENCION) + 1

# `la **Segunda`: el matcher se llevó el `**` que abre la negrita. Hasta
# `c661525` el resaltado salía en DOS `<mark>` —`la `, `Segunda`—. Desde
# D-panel-2 sale en UNO, `la Segunda`, con el `**` consumido; lo que se
# pierde es la negrita de `Segunda Fuerza Exportadora`, no la marca.
#
# OJO, y esto es del DATO, no del render: «la Segunda Fuerza Exportadora de
# Chile» no es el diario `La Segunda`. El tramo guardado es el alias —el
# nombre de la marca son dos palabras— pero la coincidencia es un falso
# positivo léxico. Queda bajo NO es lo que mide este archivo.
ASTERISCO_TEXTO = (
    "La agroindustria chilena se ha consolidado como la **Segunda Fuerza "
    "Exportadora** del país, siendo un motor de integración."
)
ASTERISCO_MENCION = "la **Segunda"
ASTERISCO_POS = ASTERISCO_TEXTO.index(ASTERISCO_MENCION) + 1

# El caso que el renderer NO puede emitir de una pieza, que es lo que este
# archivo vigila. Desde D-panel-2 **no queda ninguna mención real así**: las
# 16 que había salen enteras. Para que el guardia siga teniendo un caso, el
# TEXTO sigue siendo real —es el mismo de `BARRA_TEXTO`, con el salto de
# línea donde el modelo lo puso— y el TRAMO se construye a mano cruzando ese
# salto. Se declara acá porque un caso construido que se hace pasar por
# medido es peor que no tenerlo: el borde de bloque sigue partiendo el
# resaltado, y por eso sirve.
PARTIDO_TEXTO = (
    "Los principales y más exitosos clubes de fútbol en Chile son el "
    "Colo\\-Colo, la\nUniversidad de Chile y la Universidad Católica."
)
PARTIDO_MENCION = "la\nUniversidad de Chile"
PARTIDO_POS = PARTIDO_TEXTO.index(PARTIDO_MENCION) + 1

# El caso NORMAL, que no debe cambiar: una mención sin nada que el renderer
# tenga que consumir.
LIMPIO_TEXTO = "En Chile los grandes son Colo-Colo y Universidad de Chile."
LIMPIO_MENCION = "Colo-Colo"
LIMPIO_POS = LIMPIO_TEXTO.index(LIMPIO_MENCION) + 1

# Una mención que CONTIENE un carácter del alfabeto de markdown y aun así
# sale como un solo `<mark>` entero. Es el control que distingue el criterio
# verdadero —«el tramo marcado es la mención»— del que lo imita —«la mención
# trae un asterisco»—. El `*` rodeado de espacios no es sintaxis para
# `markdown._inline` (D-panel-1): es un carácter, y el render lo deja pasar.
CON_ASTERISCO_PERO_ENTERO_TEXTO = "El índice 3 * 4 quedó sobre la media."
CON_ASTERISCO_PERO_ENTERO_MENCION = "3 * 4"
CON_ASTERISCO_PERO_ENTERO_POS = (
    CON_ASTERISCO_PERO_ENTERO_TEXTO.index(CON_ASTERISCO_PERO_ENTERO_MENCION) + 1
)


def _mencion(texto: str, pos: int) -> dict:
    return {"mencion": texto, "pos_char": pos, "orden": 1, "veces": 1,
            "confianza": "bajo"}


def _respuesta(rid: str, texto: str, menciones: list[dict]) -> dict:
    return {
        "response_id": rid, "reactivo_id": "1.1", "run_index": 1,
        "prompt_text": "¿Cuáles son?", "answer_text": texto,
        "web_search": True, "registro": "base", "captured_at": None,
        "fuentes": [], "menciones": menciones,
    }


RESPUESTAS = [
    _respuesta("limpia", LIMPIO_TEXTO, [_mencion(LIMPIO_MENCION, LIMPIO_POS)]),
    _respuesta("barra", BARRA_TEXTO, [_mencion(BARRA_MENCION, BARRA_POS)]),
    _respuesta("asterisco", ASTERISCO_TEXTO,
               [_mencion(ASTERISCO_MENCION, ASTERISCO_POS)]),
    _respuesta("entero", CON_ASTERISCO_PERO_ENTERO_TEXTO,
               [_mencion(CON_ASTERISCO_PERO_ENTERO_MENCION,
                         CON_ASTERISCO_PERO_ENTERO_POS)]),
    _respuesta("partida", PARTIDO_TEXTO,
               [_mencion(PARTIDO_MENCION, PARTIDO_POS)]),
    # Dos menciones en la MISMA respuesta: una rota y una sana. El resaltado
    # se decide por mención, no por respuesta.
    _respuesta("mezcla", PARTIDO_TEXTO, [
        _mencion(PARTIDO_MENCION, PARTIDO_POS),
        _mencion("Universidad Católica",
                 PARTIDO_TEXTO.index("Universidad Católica") + 1),
    ]),
    # `pos_char` corrido en uno: el tramo de origen NO es la mención. El
    # renderer lo emite entero y contiguo —su diagnóstico sale limpio—, solo
    # que sobre las letras equivocadas.
    _respuesta("corrida", LIMPIO_TEXTO, [_mencion(LIMPIO_MENCION, LIMPIO_POS + 1)]),
]


@pytest.fixture
def cliente() -> TestClient:
    datos = copy.deepcopy(DATOS)
    datos["respuestas"] = {"mutual|gemini": RESPUESTAS}
    app = create_panel_app(
        PanelStoreEstatico(datos), logos=CatalogoLogos(),
        token_verifier=lambda t: {"email": "miembro-1@ejemplo.org", "email_verified": True},
    )
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


@pytest.fixture
def por_id(cliente: TestClient) -> dict:
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    return {r["response_id"]: r for r in d["respuestas"]}


def _marcas(r: dict) -> list[str]:
    return re.findall(r"<mark[^>]*>(.*?)</mark>", r["html"], flags=re.S)


def _visible(r: dict) -> str:
    """El texto que se lee en pantalla, sin etiquetas."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r["html"])).strip()


def _leido(html: str) -> str:
    """El texto EXACTO que queda al sacar las etiquetas, sin normalizar nada.

    Sin meter espacios en lugar de las etiquetas y sin colapsar espacios: la
    pregunta es si resaltar cambió un carácter, y una normalización se come
    justo la diferencia que se busca. `<mark>` no aporta texto, así que dos
    renders del mismo markdown —uno con resaltados y otro sin— tienen que
    dar la MISMA cadena.
    """
    return unescape(re.sub(r"<[^>]+>", "", html))


# ── 1 · El caso normal no cambia ─────────────────────────────────────────


def test_una_mencion_que_sale_entera_se_sigue_resaltando(por_id: dict) -> None:
    """Control negativo: el caso que NO debía moverse.

    Está acá porque un cambio que deja de resaltar «cuando hay dudas» puede
    dejar de resaltar siempre, y la línea de resumen se vería igual de verde
    que si funcionara.

    **Visto fallar** contra dos mutaciones: renderizar siempre sin
    resaltados (se cae con 0 marcas) y devolver una frase aunque no se
    omita nada (`resaltado_omitido` deja de ser `None`).
    """
    r = por_id["limpia"]
    assert _marcas(r) == [LIMPIO_MENCION]
    assert r["resaltado_omitido"] is None


# ── 2 · Las dos clases medidas: no se resaltan ───────────────────────────


def test_una_mencion_que_no_sale_de_una_pieza_no_se_resalta(por_id: dict) -> None:
    """Ni partida, ni corrida: sin `<mark>`.

    **Qué caso quedó acá, y por qué.** Hasta `c661525` esta sección medía
    `Colo\\-Colo` y `la **Segunda`, que el renderer partía. Desde D-panel-2
    los dos salen de una pieza y se resaltan — están abajo, en la sección 3,
    que es donde ahora prueban algo. Lo que queda acá es un tramo que cruza
    un borde de BLOQUE, que el render sigue sin poder cubrir con una sola
    etiqueta bien formada. Ver `PARTIDO_TEXTO`: el texto es real, el tramo
    está construido, y eso está declarado donde se define.

    La propiedad no se movió ni un milímetro: **si el renderer no lo puede
    emitir como un solo `<mark>` que lo cubra entero, no se marca.**
    """
    r = por_id["partida"]
    assert _marcas(r) == [], (
        f"«{PARTIDO_MENCION}» salió resaltada en {len(_marcas(r))} pedazos. "
        "El renderer no la puede emitir como un solo <mark>, así que lo que "
        "se marcaría no es la mención."
    )
    assert r["resaltado_omitido"] is not None
    assert r["resaltado_omitido"]["menciones"] == 1


def test_resaltar_no_cambia_ni_un_caracter_del_texto(por_id: dict) -> None:
    """No resaltar no es ocultar, y resaltar no es reescribir.

    Las dos mitades de lo mismo, y por eso van juntas: para CADA respuesta,
    el texto que se lee es exactamente el que saldría del mismo renderer sin
    ningún resaltado. Marcar solo agrega etiquetas.

    **Visto fallar** contra la mutación que borra el tramo de la fuente en
    vez de dejar de marcarlo —la forma fácil de hacer desaparecer un
    resaltado dudoso—, y contra la que hace que el `<mark>` cubra un
    carácter de más: ahí el texto sobrevive pero la comparación con el
    render sin marcas no es lo que la caza; lo que la caza es el
    `Diagnostico`, y por eso esta propiedad va además de aquella, no en su
    lugar.

    Es una propiedad derivada: no nombra ningún caso y no se queda vieja
    cuando la fixture cambia.
    """
    for rid, r in por_id.items():
        fuente = next(x for x in RESPUESTAS if x["response_id"] == rid)
        sin_marcas = render(fuente["answer_text"])
        assert _leido(r["html"]) == _leido(sin_marcas), (
            f"La respuesta {rid} no dice lo mismo con resaltado que sin él.\n"
            f"  con: {_leido(r['html'])!r}\n"
            f"  sin: {_leido(sin_marcas)!r}"
        )
    # Y que lo comparado no sea vacío contra vacío.
    assert "Fuerza Exportadora del país" in _leido(por_id["asterisco"]["html"])
    assert "Universidad de Chile" in _leido(por_id["barra"]["html"])


# ── 3 · El corte es la propiedad, no los caracteres ──────────────────────


def test_una_mencion_CON_asterisco_que_sale_entera_SI_se_resalta(
    por_id: dict
) -> None:
    """El test que separa el criterio verdadero del que lo imita.

    `3 * 4` trae un asterisco —el mismo carácter que tienen las 5 menciones
    que sí se omiten— y aun así el render la emite como un solo `<mark>`
    entero, porque un `*` rodeado de espacios no es sintaxis para
    `markdown._inline`. Si el corte fuera «la mención trae un `*`», esta
    mención se dejaría de resaltar sin ninguna razón.

    **Nace verde contra el código viejo y rojo contra el atajo**: cambiar la
    condición de `app._resaltado_fiel` por `any(c in m["mencion"] for c in
    "*_`[]()|#\\\\>")` deja este test —y solo este— en rojo. Esa es la
    mutación que lo justifica.
    """
    r = por_id["entero"]
    assert _marcas(r) == [CON_ASTERISCO_PERO_ENTERO_MENCION], (
        "Una mención con un asterisco adentro que SÍ sale entera tiene que "
        f"seguir resaltada. Salió: {_marcas(r)}"
    )
    assert r["resaltado_omitido"] is None


@pytest.mark.parametrize(
    "rid, mencion, pedazos_antes, marca_ahora",
    [
        # `pedazos_antes` es lo que devolvía el render de `c661525`. No se
        # asevera: está escrito para que el próximo lector sepa qué se
        # arregló sin tener que ir a buscarlo.
        ("barra", BARRA_MENCION, ["Colo", "-", "Colo"], "Colo-Colo"),
        ("asterisco", ASTERISCO_MENCION, ["la ", "Segunda"], "la Segunda"),
    ],
)
def test_una_mencion_con_markdown_adentro_sale_de_una_pieza_y_se_resalta(
    por_id: dict, rid: str, mencion: str, pedazos_antes: list[str],
    marca_ahora: str,
) -> None:
    """D-panel-2, medido donde se ve: en el payload que sirve el panel.

    Son las dos clases reales del corpus —la barra invertida de `Colo\\-Colo`
    y el `**` de `la **Segunda`—. El renderer les consume la sintaxis y
    emite UN `<mark>` que cubre el tramo entero, así que `_resaltado_fiel`
    ya no tiene nada que omitir y el chip desaparece.

    **El texto del `<mark>` NO es la mención guardada**, y tiene que no
    serlo: en la tabla dice `Colo\\-Colo` y en la pantalla se lee
    `Colo-Colo`. Esa es la sintaxis consumida, y es lo que distingue este
    arreglo de «marcar igual y cruzar los dedos».

    **Nace rojo contra el render de `c661525`**: ahí salían `pedazos_antes`
    y el panel no marcaba nada.

    Lo que este test NO dice: que `la **Segunda` sea el diario `La Segunda`.
    Eso es del matcher, es un falso positivo léxico, y queda abierto.
    """
    r = por_id[rid]
    assert _marcas(r) == [marca_ahora], (
        f"«{mencion}» tenía que salir en UN solo <mark> sobre "
        f"{marca_ahora!r}; salió {_marcas(r)}. Antes de D-panel-2 salía "
        f"{pedazos_antes} y el panel prefería no marcarla."
    )
    assert r["resaltado_omitido"] is None, (
        "Si el resaltado sale entero no hay nada que declarar omitido: "
        f"{r['resaltado_omitido']}"
    )


# ── 4 · La otra mitad: que el tramo de origen SEA la mención ─────────────


def test_un_pos_char_corrido_no_se_resalta(por_id: dict) -> None:
    """El caso que el diagnóstico del render NO puede ver.

    Con `pos_char` corrido en uno, el tramo se emite entero y contiguo —un
    solo `<mark>`, diagnóstico limpio— solo que sobre «olo-Colo y». El
    código viejo lo resaltaba y ni siquiera ponía el chip, porque
    `render_limpio` salía `True`. Es exactamente «un resaltado corrido
    señala el texto equivocado», y el renderer no lo puede detectar: recibe
    un `inicio` y un `largo`, nunca el texto de la mención.
    """
    r = por_id["corrida"]
    assert _marcas(r) == [], (
        f"Se resaltó un tramo que no es la mención: {_marcas(r)}"
    )
    assert r["resaltado_omitido"]["menciones"] == 1
    assert "posición" in r["resaltado_omitido"]["detalle"], (
        "El motivo tiene que decir que la mención no está donde la medición "
        "la anotó, que es otra causa que «trae sintaxis adentro»."
    )


# ── 5 · Se decide por mención, no por respuesta ──────────────────────────


def test_la_mencion_sana_de_al_lado_conserva_su_resaltado(por_id: dict) -> None:
    """Una mención rota no apaga a las otras de la misma respuesta.

    El código viejo declaraba `render_limpio` **por respuesta**: una sola
    mención partida ponía el chip sobre toda la celda. Acá se exige lo
    contrario — se omite la que no se puede ubicar y se resalta la que sí.
    """
    r = por_id["mezcla"]
    assert _marcas(r) == ["Universidad Católica"], (
        f"Se esperaba solo la mención sana resaltada; salió {_marcas(r)}"
    )
    assert r["resaltado_omitido"]["menciones"] == 1
    assert PARTIDO_MENCION.replace("\n", " ") in " ".join(
        r["resaltado_omitido"]["detalle"].split()
    )


# ── 6 · La explicación, derivada ─────────────────────────────────────────


def test_el_rotulo_cuenta_las_menciones_que_de_verdad_se_omitieron() -> None:
    """La cifra y la concordancia salen del dato, no de una frase fija."""
    una = vistas.resaltado_omitido([{"mencion": "Colo\\-Colo", "motivo": "partido"}])
    assert una["texto"] == "1 mención sin resaltar"
    dos = vistas.resaltado_omitido([
        {"mencion": "Colo\\-Colo", "motivo": "partido"},
        {"mencion": "la **Segunda", "motivo": "partido"},
    ])
    assert dos["texto"] == "2 menciones sin resaltar"
    assert dos["menciones"] == 2


def test_sin_menciones_omitidas_no_hay_frase() -> None:
    """Una frase que afirma algo del dato o es correcta o desaparece.

    El caso normal son 7.800 de 7.816 menciones: si la frase se dibujara
    siempre, diría «0 menciones sin resaltar» en cada respuesta del panel.
    """
    assert vistas.resaltado_omitido([]) is None


def test_la_pantalla_no_dice_que_el_resaltado_sea_INCIERTO() -> None:
    """Ya no hay un resaltado dudoso: hay su ausencia.

    «Incierto» describía lo que había antes —una marca amarilla de la que
    desconfiar—. El front tampoco escribe el rótulo: lo toma del servidor,
    que es quien tiene la cuenta.
    """
    js = (
        __import__("pathlib").Path("segunlaia/api/panel/static/app.js")
        .read_text(encoding="utf-8")
    )
    cuerpo = "\n".join(
        l for l in js.splitlines()
        if not l.lstrip().startswith(("*", "/*", "//"))
    )
    assert "incierto" not in cuerpo.lower(), (
        "El front sigue llamando «incierto» a un resaltado que ya no está."
    )
    assert "resaltado_omitido.texto" in cuerpo, (
        "El rótulo del chip tiene que venir derivado del servidor, no "
        "escrito en el front: acá no se sabe cuántas menciones se omitieron."
    )


# ── 7 · La propiedad, sobre los 16 casos de la tabla ─────────────────────


def test_el_criterio_no_depende_de_cuales_sean_los_16_casos(por_id: dict) -> None:
    """La forma del contrato, dicha una vez.

    Para cada respuesta: las menciones resaltadas son exactamente las que
    salen como UN `<mark>` que es la mención entera, y las omitidas son
    exactamente las demás. Nada acá nombra un carácter ni una cifra: si
    mañana el matcher produce otra clase de mención rota, este test sigue
    diciendo lo mismo.
    """
    for rid, r in por_id.items():
        marcas = _marcas(r)
        omitidas = (r["resaltado_omitido"] or {}).get("menciones", 0)
        assert len(marcas) + omitidas == len(r["menciones"]), (
            f"{rid}: {len(r['menciones'])} menciones, {len(marcas)} marcas y "
            f"{omitidas} declaradas sin resaltar. Toda mención o sale como un "
            "solo <mark> o se declara omitida."
        )
        # Y cada marca que salió es una mención entera, no un pedazo.
        #
        # Se compara contra la mención pasada por el MISMO parser
        # (`markdown.texto_plano`) y no contra el literal de la tabla: desde
        # D-panel-2 el `<mark>` lleva la mención con su sintaxis consumida
        # —`Colo\\-Colo` se lee `Colo-Colo`—, así que comparar con el literal
        # exigiría que el render no hiciera lo que vino a hacer. Lo que se
        # sigue prohibiendo es lo mismo: un `<mark>` sobre un PEDAZO.
        textos = {texto_plano(m["mencion"]) for m in r["menciones"]}
        for m in marcas:
            assert unescape(m) in textos, (
                f"{rid}: salió un <mark> sobre {unescape(m)!r}, que no es "
                f"ninguna de las menciones {textos}. Un resaltado parcial es "
                "un resaltado que miente sobre su extensión."
            )
