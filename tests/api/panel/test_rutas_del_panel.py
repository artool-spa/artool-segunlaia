"""Cada vista del panel tiene dirección, y la dirección lleva a la vista.

El panel era una SPA sin ruteo: toda la navegación era un `onclick` que
reescribía `#vista` y actualizaba un objeto `ruta` que se mantenía al día y
**no se publicaba en ninguna parte**. Las tres consecuencias eran de
producto y no de estilo: no se podía mandar el enlace de una marca —que es
el uso natural de la herramienta—, recargar volvía al ranking, y Atrás se
salía del panel en vez de retroceder un nivel.

**Por qué esto se mira en un navegador y no en un DOM de juguete.** Lo que
hay que probar es el historial y la barra de direcciones, que no existen
fuera de un navegador: `location.hash`, el `hashchange` que dispara
escribirlo, y que `Page.navigateToHistoryEntry` —lo que hacen los botones
Atrás y Adelante— traiga la vista correcta. Un evento `hashchange`
disparado a mano pasa aunque el historial esté vacío.

**La prueba que vale es la de vuelta.** Publicar la URL y no leerla da un
panel que escribe direcciones bonitas en la barra y las ignora al pegarlas:
en la pantalla de quien publicó el enlace se ve perfecto, y el enlace no
lleva a ninguna parte. Por eso cada dirección se prueba dos veces: de ida
navegando con clicks y leyendo la barra, y de vuelta pegándola en un
documento **limpio** —con paso previo por `about:blank`, porque un
`Page.navigate` de `#/a` a `#/b` no recarga nada— y mirando dónde cae.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome
no se puede mirar, y un `skip` silencioso se lee igual que un verde. El
salto dice por qué, y `PANEL_RUTAS=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS, app, store  # noqa: F401

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "rutas_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RUTAS") == "exigir"


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la barra de direcciones: falta {que}. Este test "
        "no tiene sustituto por texto —el historial y `location.hash` no "
        "existen fuera de un navegador—, así que esto es «no pude mirar», "
        "no «está bien». PANEL_RUTAS=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _verificador_local(_token):
    return {"email": "local@ejemplo.org", "email_verified": True}


@contextmanager
def _servidor():
    """La app REAL con el front REAL en un puerto de verdad.

    Sin `logos_dir`: las marcas caen al monograma, que no pide ni un
    archivo. Lo que se mira acá es la dirección, no la pintura.
    """
    aplicacion = create_panel_app(
        PanelStoreEstatico(DATOS),
        logos=CatalogoLogos(),
        token_verifier=_verificador_local,
        servir_front=True,
    )
    cfg = uvicorn.Config(aplicacion, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover - solo si uvicorn no arranca
            raise RuntimeError("uvicorn no arrancó")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    """Una sola mirada: levantar Chrome cuesta segundos."""
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium con que mirar")
    with _servidor() as url:
        proc = correr(
            ["node", str(ARNES), url, _chrome()],
            cwd=RAIZ, capture_output=True, text=True, timeout=300,
        )
        if proc.returncode != 0:
            raise AssertionError(
                f"el arnés no pudo mirar la barra:\n{proc.stderr[-3000:]}")
        return json.loads(proc.stdout)


# ── 1 · De IDA: navegar con clicks y leer la barra ────────────────────────
#
# La dirección sale de `ruta`, que es un objeto que YA existía y YA se
# mantenía al día. Lo que faltaba era publicarlo.


@pytest.mark.parametrize(
    "vista, hash_esperado",
    [
        ("grilla", "#/categorias"),
        ("categoria", "#/categoria/mutuales-seguridad"),
        ("marca", "#/marca/mutual"),
        ("celda", "#/marca/mutual/superficie/gemini"),
        ("respuestas", "#/marca/mutual/respuestas?plataforma=chatgpt&pregunta=1.1"),
    ],
)
def test_navegar_a_una_vista_le_pone_su_direccion_a_la_barra(
    visto: dict, vista: str, hash_esperado: str
) -> None:
    """La falla de producto más cara de la lista: en una herramienta cuyo
    uso natural es «mira lo de Falabella», no se podía mandar el link."""
    v = visto["ida"][vista]
    assert v["hash"] == hash_esperado, (
        f"La vista «{vista}» quedó en la barra como {v['hash']!r}. "
        f"Se esperaba {hash_esperado!r}."
    )


def test_las_vistas_tienen_direcciones_DISTINTAS(visto: dict) -> None:
    """Una dirección que sirve para dos vistas no es una dirección: el
    historial no sabría cuál de las dos restaurar."""
    direcciones = {k: v["hash"] for k, v in visto["ida"].items()}
    assert len(set(direcciones.values())) == len(direcciones), direcciones


def test_dar_vuelta_una_tarjeta_ES_navegar(visto: dict) -> None:
    """La tarjeta dada vuelta REEMPLAZA a la ficha de categoría, así que
    tiene que tener su dirección: si la vuelta fuera solo un estado del
    DOM, no se podría mandar «mira lo de supermercados» ni volver a ella
    con Atrás."""
    v = visto["ida"]["categoria"]
    assert v["volteada"] == "mutuales-seguridad", v["volteada"]
    assert v["hash"] == "#/categoria/mutuales-seguridad"
    assert v["encabezado"] == "Mutuales de seguridad", v["encabezado"]


# ── 2 · De VUELTA: la misma dirección, pegada en un documento limpio ─────
#
# Esta es la que vale. Si la URL se publica pero no se lee, todo lo de
# arriba pasa y el enlace sigue sin llevar a ninguna parte.


def test_todas_las_direcciones_pegadas_pintan_algo(visto: dict) -> None:
    """Ninguna pantalla en blanco. Es la precondición de todo lo demás: un
    `#vista` vacío pasaría cualquier aserción que solo mire lo que NO está."""
    for clave, v in visto["pegadas"].items():
        assert v["pinto"], f"«{clave}» ({v['pedida']}) no terminó de pintar"
        assert v["texto"].strip(), f"«{clave}» quedó en blanco"


def test_pegar_la_direccion_de_una_marca_llega_a_esa_marca(visto: dict) -> None:
    v = visto["pegadas"]["marca"]
    assert "Mutual de Seguridad" in v["encabezado"]
    assert v["indice"] >= 1, "Llegó a la ficha sin las tarjetas del índice"
    assert v["hash"] == "#/marca/mutual"


def test_pegar_la_direccion_de_una_celda_llega_a_las_respuestas(visto: dict) -> None:
    """La pantalla más profunda. Es la que más barato sale perder: hasta
    acá solo se llegaba con cuatro clicks encadenados."""
    v = visto["pegadas"]["celda"]
    # La URL nombra la superficie con su identificador —`gemini`— y la
    # PANTALLA con su nombre de producto. Que las dos cosas convivan es
    # justamente lo que se quiere: el enlace se puede pegar y lo que se lee
    # no es el identificador de una tabla.
    assert "Mutual de Seguridad" in v["encabezado"] and "Gemini" in v["encabezado"]
    assert v["respuestas"] >= 1, "Llegó al drill-down sin una sola respuesta"
    assert [m["texto"] for m in v["migas"]] == [
        "Rubros", "Mutuales de seguridad", "Mutual de Seguridad", "Gemini"
    ]


def test_las_respuestas_de_una_marca_tienen_direccion_con_su_seleccion(visto: dict) -> None:
    """De ida: el botón de la ficha lleva a la página y la barra dice qué se
    está leyendo (la primera pregunta y la primera plataforma)."""
    v = visto["ida"]["respuestas"]
    assert v["tarjetasDeRespuesta"] == 3, v["texto"][:300]
    assert [m["texto"] for m in v["migas"]] == [
        "Rubros", "Mutuales de seguridad", "Mutual de Seguridad", "Respuestas"]


def test_pegar_la_direccion_de_unas_respuestas_restaura_la_seleccion(visto: dict) -> None:
    """De vuelta: la dirección pegada en un documento limpio llega a la misma
    pregunta y plataforma, y la barra queda como se pegó."""
    v = visto["pegadas"]["respuestas"]
    assert v["hash"] == "#/marca/mutual/respuestas?plataforma=gemini&pregunta=2.2", v["hash"]
    assert v["pregunta"] == "2.2"
    assert v["tarjetasDeRespuesta"] == 1, v["texto"][:300]


def test_pegar_la_direccion_de_una_categoria_llega_a_su_tarjeta_dada_vuelta(
    visto: dict,
) -> None:
    """`#/categoria/X` ya no es una ficha aparte: es la tarjeta X dada
    vuelta, con todas las marcas de la categoría en su gráfico de barras.

    Pegada en un documento limpio tiene que llegar CON la tarjeta dada
    vuelta, no a la grilla sin voltear: eso sería la pantalla de al lado
    con la dirección de esta."""
    v = visto["pegadas"]["categoria"]
    assert v["volteada"] == "mutuales-seguridad", (
        f"llegó a la grilla sin dar vuelta la tarjeta: {v['volteada']!r}")
    assert v["encabezado"] == "Mutuales de seguridad"
    assert v["filas"] == 3, (
        f"la categoría tiene 3 marcas y el dorso pintó {v['filas']}")


def test_la_raiz_sin_fragmento_se_normaliza_a_la_direccion_de_la_grilla(
    visto: dict,
) -> None:
    """Entrar por `/` tiene que dejar una dirección copiable, no una vacía.

    Y con `replaceState`, que no crea una entrada: si la normalización
    empujara una, el primer Atrás no haría nada visible."""
    v = visto["pegadas"]["raiz"]
    assert v["hash"] == "#/categorias"
    assert v["tarjetas"] == 2, (
        f"el fixture tiene 2 categorías y salieron {v['tarjetas']} tarjetas")
    assert v["volteada"] is None, "la grilla arrancó con una tarjeta dada vuelta"


# ── 3 · Las direcciones VIEJAS siguen llegando a algo correcto ────────────
#
# `#/ranking` nombraba el ranking unificado de las 427 marcas, que ya no
# existe. Esas URLs están pegadas en conversaciones: contestarles «enlace no
# encontrado» se lee como que el panel se rompió, no como que la pantalla
# cambió. Se traducen a lo que describen y la barra se reescribe sola, con
# `replaceState`, para que no quede una dirección que nombra algo que no
# está pasando.


@pytest.mark.parametrize(
    "caso, hash_esperado",
    [
        ("viejoRanking", "#/categorias"),
        ("viejoRankingCategoria", "#/categoria/mutuales-seguridad"),
        # El orden se descarta: las dos pestañas se fueron con el ranking
        # unificado. Lo que queda es la categoría que la URL nombra.
        ("viejoRankingOrden", "#/categoria/mutuales-seguridad"),
        ("viejoOrdenSolo", "#/categorias"),
    ],
)
def test_una_direccion_vieja_llega_a_la_pantalla_que_la_reemplazo(
    visto: dict, caso: str, hash_esperado: str
) -> None:
    v = visto["pegadas"][caso]
    assert v["hash"] == hash_esperado, (
        f"«{caso}» ({v['pedida']}) quedó en {v['hash']!r}")
    assert not v["vacio"].strip(), (
        f"«{caso}» cayó en «enlace no encontrado»: {v['vacio']!r}")


def test_la_direccion_vieja_de_una_categoria_llega_a_su_tarjeta_dada_vuelta(
    visto: dict,
) -> None:
    """No alcanza con que la barra diga lo correcto: lo que importa es que
    la pantalla muestre lo que el enlace pedía."""
    v = visto["pegadas"]["viejoRankingCategoria"]
    assert v["volteada"] == "mutuales-seguridad"
    assert v["encabezado"] == "Mutuales de seguridad"


# ── 4 · Una dirección que no lleva a ninguna parte ───────────────────────
#
# Dos fallas distintas y las dos prohibidas: quedar en blanco, y mostrar
# los datos de otra cosa. La segunda es peor, porque se lee como un
# resultado.

INVALIDAS = [
    "sinGramatica", "marcaSinId", "marcaInexistente", "categoriaInexistente",
    "superficieInexistente", "viejoRankingCategoriaInexistente",
    "porcentajeSuelto", "respuestasDeMarcaInexistente", "respuestasDePreguntaInexistente",
]


@pytest.mark.parametrize("caso", INVALIDAS)
def test_una_direccion_invalida_no_deja_la_pantalla_en_blanco(
    visto: dict, caso: str
) -> None:
    v = visto["invalidas"][caso]
    assert v["pinto"], f"«{caso}» ({v['pedida']}) no terminó de pintar"
    assert v["vacio"].strip(), (
        f"«{caso}» ({v['pedida']}) no dijo qué no se encontró: "
        f"{v['texto'][:200]!r}"
    )


@pytest.mark.parametrize("caso", INVALIDAS)
def test_una_direccion_invalida_no_muestra_los_datos_de_otra_cosa(
    visto: dict, caso: str
) -> None:
    """La falla cara: un enlace a una marca borrada que caiga en la grilla
    se lee como «esta es la pantalla que pediste», que es decir algo falso.
    """
    v = visto["invalidas"][caso]
    assert v["filas"] == 0, f"«{caso}» pintó {v['filas']} filas de marca"
    assert v["tarjetas"] == 0, f"«{caso}» pintó {v['tarjetas']} tarjetas"
    assert v["respuestas"] == 0 and v["superficies"] == 0
    assert v["tarjetasDeRespuesta"] == 0, f"«{caso}» pintó respuestas"
    assert v["encabezado"] == "", f"«{caso}» encabezó con {v['encabezado']!r}"


def test_las_respuestas_de_una_marca_que_no_existe_dicen_CUAL(visto: dict) -> None:
    v = visto["invalidas"]["respuestasDeMarcaInexistente"]
    assert "no-existe" in v["vacio"], v["vacio"]


def test_una_marca_que_no_existe_dice_CUAL_no_existe(visto: dict) -> None:
    """El panel ya sabe contestar `not_found` en la API, con el
    identificador adentro. Acá se usa: «no se encontró» a secas manda a
    buscar el problema a ciegas."""
    v = visto["invalidas"]["marcaInexistente"]
    assert "no-existe" in v["vacio"], v["vacio"]


def test_una_categoria_que_no_existe_no_finge_una_grilla(visto: dict) -> None:
    """Una categoría inexistente NO da 404: la grilla la pide junto con las
    otras y simplemente no está. Sin comprobarlo contra las categorías
    cargadas, la pantalla quedaría siendo la grilla entera con la dirección
    de una categoría: mentir en las dos direcciones a la vez."""
    for caso in ("categoriaInexistente", "viejoRankingCategoriaInexistente"):
        v = visto["invalidas"][caso]
        assert "no-existe" in v["vacio"], (caso, v["vacio"])
        assert v["volteada"] is None, caso


def test_un_fragmento_sin_gramatica_dice_cuales_son_las_direcciones_buenas(
    visto: dict,
) -> None:
    v = visto["invalidas"]["sinGramatica"]
    assert "#/zapato" in v["vacio"], v["vacio"]
    assert any("#/marca/" in n for n in v["notas"]), v["notas"]
    assert any("#/marca/…/respuestas" in n for n in v["notas"]), (
        f"la lista de direcciones buenas no nombra la de las respuestas: {v['notas']}")
    assert any("#/categorias" in n for n in v["notas"]), (
        "el panel no nombra su propia pantalla inicial entre las direcciones "
        f"buenas: {v['notas']}")


def test_un_fragmento_sin_gramatica_se_deja_puesto_en_la_barra(visto: dict) -> None:
    """Reescribirlo a la grilla borraría la pregunta junto con el problema:
    el que pegó el enlace no vería nunca qué pegó mal."""
    assert visto["invalidas"]["sinGramatica"]["hash"] == "#/zapato"


# ── 5 · Recargar y el historial ──────────────────────────────────────────


def test_recargar_deja_la_pantalla_donde_estaba(visto: dict) -> None:
    v = visto["recarga"]
    assert v["hash"] == "#/marca/mutual/superficie/gemini"
    assert "Gemini" in v["encabezado"], v["encabezado"]
    assert v["respuestas"] >= 1


# Con el historial DEL NAVEGADOR (`Page.navigateToHistoryEntry`), que es lo
# que hacen los botones. Un `hashchange` disparado a mano pasa aunque el
# historial no tenga ni una entrada.


def _paso(visto: dict, nombre: str) -> dict:
    return next(p for p in visto["historial"]["pasos"] if p["paso"] == nombre)


@pytest.mark.parametrize("paso", ["atras1", "atras2", "adelante"])
def test_atras_y_adelante_no_abandonan_el_panel(visto: dict, paso: str) -> None:
    """La tercera consecuencia del defecto, y la más desconcertante de usar:
    sin ruteo el historial no tiene ni una entrada del panel, así que el
    primer Atrás no retrocede un nivel — se va de la herramienta."""
    v = _paso(visto, paso)
    assert not v["fuera"], (
        f"Tras «{paso}» el navegador quedó FUERA del panel, en {v['href']!r}.")


def test_atras_retrocede_un_nivel_en_vez_de_salirse_del_panel(visto: dict) -> None:
    """Y el nivel de arriba de una marca es su categoría, que ahora es la
    tarjeta dada vuelta."""
    assert visto["historial"]["pudoAtras1"], "No había a dónde retroceder"
    v = _paso(visto, "atras1")
    assert v["hash"] == "#/categoria/mutuales-seguridad", v["hash"]
    assert v["volteada"] == "mutuales-seguridad"


def test_un_solo_atras_basta_para_subir_un_nivel(visto: dict) -> None:
    """Si la navegación empujara DOS entradas por salto, cada Atrás dejaría
    la pantalla igual y habría que apretarlo dos veces. En pantalla se ve
    como un botón que a veces no hace nada."""
    assert visto["historial"]["pudoAtras2"]
    v = _paso(visto, "atras2")
    assert v["hash"] == "#/categorias", v["hash"]
    assert v["tarjetas"] == 2 and v["volteada"] is None, v


def test_adelante_vuelve_a_la_vista_de_la_que_se_habia_retrocedido(
    visto: dict,
) -> None:
    assert visto["historial"]["pudoAdelante"]
    v = _paso(visto, "adelante")
    assert v["hash"] == "#/categoria/mutuales-seguridad", v["hash"]
    assert v["volteada"] == "mutuales-seguridad"


@pytest.mark.parametrize("paso", ["marca", "atras1", "atras2", "adelante"])
def test_el_historial_nunca_deja_una_vista_con_la_direccion_de_otra(
    visto: dict, paso: str
) -> None:
    """La condición que ata las dos mitades. Cada una mirada por separado
    se ve bien con el defecto puesto: la barra dice una cosa y la pantalla
    muestra otra."""
    v = _paso(visto, paso)
    esperado = {
        "#/categorias": lambda s: s["tarjetas"] == 2 and s["volteada"] is None,
        "#/categoria/mutuales-seguridad": lambda s: (
            s["volteada"] == "mutuales-seguridad"
            and s["encabezado"] == "Mutuales de seguridad"),
        "#/marca/mutual": lambda s: s["indice"] >= 1
        and "Mutual de Seguridad" in s["encabezado"],
    }[v["hash"]]
    assert esperado(v), f"La barra dice {v['hash']!r} y la pantalla muestra otra cosa: {v['texto'][:200]!r}"


# ── 6 · La guarda del servidor ───────────────────────────────────────────
#
# Estos DOS nacen verdes y lo dicen: hoy el ruteo es por fragmento y el
# servidor no ganó ni una ruta. Están para que no las gane a escondidas —y
# para que, si algún día se pasa a `pushState`, quien lo haga tenga que
# demostrar acá que lo que devuelve la ruta nueva es la CÁSCARA y no datos.
#
# El antecedente no es hipotético: en la POC 1.1 el hueco no fue «la app no
# tenía auth», fue «esa ruta no pasaba por la auth que la app sí tenía», y
# quedó expuesto un informe con nombres de clientes reales.

PROFUNDAS = [
    "/categorias",
    "/ranking",
    "/categoria/mutuales-seguridad",
    "/marca/mutual",
    "/marca/mutual/superficie/gemini",
    "/marca/mutual/respuestas",
]

NOMBRES_DE_MARCA = [f["nombre"] for f in DATOS["puntajes"]]


def test_la_cascara_que_se_sirve_sin_credencial_no_trae_un_solo_dato(app) -> None:
    """`/` es pública a propósito **porque está vacía**. Esa es toda la
    razón por la que puede serlo."""
    cascara = TestClient(app).get("/panel")
    assert cascara.status_code == 200
    for nombre in NOMBRES_DE_MARCA:
        assert nombre not in cascara.text, (
            f"La cáscara pública trae el nombre de una marca: {nombre!r}")


@pytest.mark.parametrize("ruta", PROFUNDAS)
def test_una_ruta_profunda_o_no_existe_o_es_la_misma_cascara_vacia(
    app, ruta: str
) -> None:
    sin = TestClient(app)
    cascara = sin.get("/panel").text
    r = sin.get(ruta)
    if r.status_code == 404:
        return  # el ruteo es por fragmento: el servidor no sabe de esto
    assert r.status_code == 200, (
        f"{ruta} contestó {r.status_code}: ni 404 ni cáscara")
    assert r.text == cascara, (
        f"{ruta} devuelve algo que NO es la cáscara de `/`. Una ruta nueva "
        "del front solo puede devolver la cáscara: los datos van por "
        "`/api/*`, que sí pide credencial.")
