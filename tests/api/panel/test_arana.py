"""La araña por superficie: el payload que la sostiene y lo que el front
promete sobre ella sin que haya que abrir un navegador.

La geometría —que el vértice caiga donde el valor dice, que la serie tenue
quede detrás— no se puede afirmar desde acá: vive en
`test_arana_pintada.py`, que lo MIRA en Chrome. Un test que cuente
polígonos no prueba que el gráfico se entienda.

Lo que sí se prueba acá es lo que decide el servidor, que es todo lo que el
cliente no puede componer: quién es la serie de atrás, que venga alineada a
los mismos ejes, y las tres frases que explican un gráfico que no tiene
nada que mostrar.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import vistas, vocabulario
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_arana import DATOS, PLATAFORMAS
from tests.api.panel.datos_panel import DATOS as DATOS_BASE
from tests.api.panel.datos_panel import _verificador_falso

RAIZ = Path(__file__).resolve().parents[3]
ESTATICOS = RAIZ / "segunlaia/api/panel/static"
JS = (ESTATICOS / "app.js").read_text(encoding="utf-8")
CSS = (ESTATICOS / "styles.css").read_text(encoding="utf-8")
HTML = (ESTATICOS / "index.html").read_text(encoding="utf-8")


def _sin_comentarios(js: str) -> str:
    """El JS sin comentarios, por la misma razón que en `test_front.py`: los
    comentarios de este front EXPLICAN las reglas y por lo tanto nombran las
    palabras prohibidas. Buscarlas sobre el archivo entero daría un rojo
    falso, y borrar la explicación para que el test pase sería al revés."""
    return re.sub(r"(?m)^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", js, flags=re.S))


# El bloque de la araña, acotado por sus dos marcas de sección: así «el
# front no hace X en la araña» no se contamina con lo que hace el resto del
# archivo, ni al revés.
BLOQUE = JS[JS.index("/* ── La araña por superficie"):JS.index("/* ── Vista 4")]


@pytest.fixture(scope="module")
def cli() -> TestClient:
    app = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=_verificador_falso,
    )
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def ficha(cli: TestClient, bid: str) -> dict:
    r = cli.get(f"/api/marca/{bid}")
    assert r.status_code == 200, r.text
    return r.json()


# ── 1 · La serie principal: la que ya viajaba ────────────────────────────


def test_la_arana_tiene_un_eje_por_superficie_declarada(cli) -> None:
    """Los ejes no son seis escritos en el código: son los que trae el dato.

    Si entrara una séptima superficie, la araña la dibuja sin que nadie
    toque una línea. Por eso el esperado se pide a la DECLARACIÓN y no se
    escribe acá: escribir «6» sería exactamente la tabla copiada que el
    panel evita en todas partes.
    """
    d = ficha(cli, "mutual")
    assert d["arana"]["ejes"] == len(PLATAFORMAS)
    assert [s["plataforma"] for s in d["superficies"]] == PLATAFORMAS


def test_la_serie_principal_no_se_duplica_en_el_payload(cli) -> None:
    """La marca sale de `superficies[]`, que ya viajaba. `arana` trae sólo
    lo que no se podía armar en el cliente: dos copias del mismo valor se
    despegan la una de la otra el día que una se filtre."""
    a = ficha(cli, "mutual")["arana"]
    assert "superficies" not in a
    assert set(a) == {
        "ejes", "colapsada", "texto", "detalle", "comparacion", "sin_comparacion",
    }


# ── 2 · La serie de atrás ────────────────────────────────────────────────


def test_la_serie_de_atras_es_la_cabeza_de_la_categoria(cli) -> None:
    c = ficha(cli, "mutual")["arana"]["comparacion"]
    assert c["brand_id"] == "achs"
    assert c["es_la_segunda"] is False


def test_en_la_ficha_de_la_cabeza_la_serie_de_atras_es_la_segunda(cli) -> None:
    """Decisión del equipo: la ficha de una líder no se queda sin serie de
    contraste. Las 62 marcas que encabezan su categoría son justamente las
    que más se miran."""
    c = ficha(cli, "achs")["arana"]["comparacion"]
    assert c["brand_id"] == "mutual"
    assert c["es_la_segunda"] is True


@pytest.mark.parametrize(
    "bid,esperado", [("mutual", "ACHS"), ("achs", "Mutual de Seguridad"),
                     ("ist", "ACHS"), ("cero", "Marca Uno")],
)
def test_la_serie_de_atras_lleva_el_nombre_de_la_marca_que_es(
    cli, bid: str, esperado: str
) -> None:
    """Nunca «la líder» en abstracto. Es lo que hace que las categorías con
    la cabeza empatada no obliguen a elegir una líder que no existe."""
    c = ficha(cli, bid)["arana"]["comparacion"]
    assert c["nombre"] == esperado
    assert esperado in c["detalle"]
    assert "la líder" not in c["detalle"].lower()


def test_la_cabeza_empatada_no_obliga_a_elegir_una_lider(cli) -> None:
    """`uno` y `dos` comparten el puesto 1. La serie de atrás es una FILA
    con nombre, así que la pregunta «cuál de las dos es la líder» —que no
    tiene respuesta— nunca se hace."""
    c = ficha(cli, "uno")["arana"]["comparacion"]
    assert c["nombre"] == "Marca Dos"
    assert "comparte el puesto" in c["detalle"].lower()
    assert "mismo puntaje" in c["detalle"]


def test_la_serie_de_atras_viene_alineada_a_los_ejes_de_la_ficha(cli) -> None:
    """Las dos series comparten los ejes: el eje `i` de una tiene que ser el
    eje `i` de la otra.

    Si el front tuviera que cruzarlas por `plataforma`, el día que una marca
    tuviera una superficie de más las dos series quedarían rotadas una
    respecto de la otra y el gráfico seguiría dibujándose, sin que nada se
    pusiera rojo. Por eso la alineación la hace el servidor.
    """
    d = ficha(cli, "mutual")
    ejes = [s["plataforma"] for s in d["superficies"]]
    atras = [s["plataforma"] for s in d["arana"]["comparacion"]["superficies"]]
    assert atras == ejes


def test_los_nombres_de_los_ejes_de_la_serie_de_atras_salen_del_vocabulario(
    cli,
) -> None:
    for s in ficha(cli, "mutual")["arana"]["comparacion"]["superficies"]:
        assert s["nombre"] == vocabulario.nombre_de_plataforma(s["plataforma"])
        assert s["nombre"] != s["plataforma"] or s["plataforma"] not in PLATAFORMAS


def test_la_serie_de_atras_trae_los_valores_de_esa_marca(cli) -> None:
    """Y no los de la ficha: el defecto silencioso sería dibujar dos veces
    la misma serie y que el gráfico se viera perfecto."""
    d = ficha(cli, "mutual")
    propios = [s["puntaje"] for s in d["superficies"]]
    atras = [s["puntaje"] for s in d["arana"]["comparacion"]["superficies"]]
    de_achs = [s["puntaje"] for s in DATOS["superficies"]["achs"]]
    assert atras == de_achs
    assert atras != propios


# ── 3 · Los tres casos que se ven como un gráfico roto ───────────────────


def test_una_categoria_de_una_sola_marca_no_inventa_una_segunda(cli) -> None:
    a = ficha(cli, "unica")["arana"]
    assert a["comparacion"] is None
    assert a["sin_comparacion"] and "una sola marca" in a["sin_comparacion"]


def test_la_marca_en_cero_declara_que_la_arana_colapsa(cli) -> None:
    """Las 26 marcas con 0 en las seis superficies dibujan un punto en el
    centro, que es exactamente lo que se ve cuando un gráfico no carga.
    Viaja declarado para que la pantalla pueda decir cuál de las dos es."""
    a = ficha(cli, "cero")["arana"]
    assert a["colapsada"] is True
    assert a["texto"] == "no apareció en ninguna respuesta"
    assert a["detalle"] and "cero medido" in a["detalle"]
    assert "no cargó" in a["detalle"]


def test_una_marca_con_algo_medido_no_viaja_colapsada(cli) -> None:
    """El control: sin esto, `colapsada: True` para todas pasaría el test
    de arriba."""
    assert ficha(cli, "mutual")["arana"]["colapsada"] is False


def test_la_serie_de_atras_incompleta_se_declara_y_no_se_dibuja(cli) -> None:
    """A la cabeza de `despareja` le falta una superficie. Cerrar el
    polígono pidiéndole un vértice que no existe lo dibujaría igual de
    terminado que uno medido."""
    c = ficha(cli, "pareja")["arana"]["comparacion"]
    assert c["completa"] is False
    assert c["detalle"].startswith("No hay serie de atrás")
    assert "Marca Coja" in c["detalle"]
    assert [s["puntaje"] for s in c["superficies"]].count(None) == 1


def test_una_serie_vacia_no_se_declara_completa() -> None:
    """`all([])` es `True`, y con eso una ficha sin superficies declararía
    una serie completa de cero puntos."""
    a = vistas.arana(
        {"nombre": "X", "respuestas": 36, "category_id": "chica"},
        [], {"brand_id": "y", "nombre": "Y", "category_id": "chica"}, [], False,
    )
    assert a["comparacion"]["completa"] is False


def test_el_eje_donde_no_apareció_llega_marcado(cli) -> None:
    """`prominencia` NULL no es un 0 cualquiera: es que la marca no salió en
    ninguna de las 6 respuestas de esa superficie. El vértice va al centro
    —el valor es cero medido— pero se dibuja distinto."""
    d = ficha(cli, "mutual")
    claude = next(s for s in d["superficies"] if s["plataforma"] == "claude")
    assert claude["puntaje"] == 0
    assert claude["prominencia_no_aplica"] is True
    otros = [s for s in d["superficies"] if s["plataforma"] != "claude"]
    assert not any(s["prominencia_no_aplica"] for s in otros)


# ── 4 · Lo que el cambio de payload NO puede traer ───────────────────────


def test_la_arana_no_agrega_ninguna_ruta(cli) -> None:
    """El delta es de payload, no de superficie expuesta. Toda ruta nueva es
    una ruta más que puede quedar fuera del auth-gate, que es exactamente lo
    que costó caro en la POC 1.1."""
    rutas = set(cli.app.openapi()["paths"])
    assert rutas == {
        "/health", "/api/grilla", "/api/categorias", "/api/categorias/orden",
        "/api/categoria/{category_id}", "/api/marca/{brand_id}",
        "/api/marca/{brand_id}/superficie/{plataforma}", "/api/validacion",
        "/api/marca/{brand_id}/respuestas",
        "/api/marca/{brand_id}/respuestas/opciones",
        # De dónde vienen las citas de la marca (C17): lectura, con el mismo gate.
        "/api/marca/{brand_id}/fuentes",
        # La respuesta completa de una cita para el modal (C22): lectura, con
        # el mismo gate; las zonas privadas solo las ve una cuenta de la organización.
        "/api/respuesta/{response_id}",
        # La zona cualitativa de la marca (C22/C19): lectura, con el mismo gate.
        "/api/marca/{brand_id}/cualitativa",
        # La cartera de la ficha (C22 §8): lectura del índice y de las
        # fuentes de las marcas elegidas, con el mismo gate; nada privado.
        "/api/marca/{brand_id}/cartera", "/api/marca/{brand_id}/cartera/fuentes",
        # La única ruta de ESCRITURA del panel: el botón de opinar (C13).
        # Entró declarada acá a propósito — este conjunto fijo es justo lo
        # que impide que una ruta se monte sin que nadie la mire.
        "/api/feedback",
        # La foto de una ficha de lugar de AI Mode (`fotos_lugares.py`):
        # lectura, con el mismo gate. Gasta (Places se cobra por foto), por
        # eso además lleva un tope mensual.
        "/api/foto-lugar/{data_cid}",
    }


def test_la_arana_es_aditiva_sobre_la_ficha_que_ya_habia() -> None:
    """El resto de la ficha no cambió. Se compara contra el fixture
    compartido, que es el que usan los veinte tests que ya existían."""
    app = create_panel_app(
        PanelStoreEstatico(DATOS_BASE), logos=CatalogoLogos(),
        token_verifier=_verificador_falso,
    )
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    d = c.get("/api/marca/mutual").json()
    # Los campos de C22.
    assert set(d) - {"arana", "promedio_categoria", "recomendacion",
                     "nombres_de_dimension", "jerarquia", "ranking"} == {
        "rotulo", "brand_id", "nombre", "category_id", "categoria",
        "puntaje", "presencia", "prominencia", "prominencia_no_aplica",
        "posicion", "percentil_en_categoria", "percentil",
        "logo", "superficies", "corpus",
    }


def test_la_arana_no_trae_una_libreria_de_graficos() -> None:
    """Los únicos scripts de afuera siguen siendo los dos de Firebase.

    Un panel que se despliega con nombres de clientes reales no suma un CDN
    por un gráfico de seis ejes.
    """
    externos = re.findall(r'<script[^>]+src="(https?://[^"]+)"', HTML)
    assert all(u.startswith("https://www.gstatic.com/firebasejs/")
               for u in externos), externos
    assert len(externos) == 2
    # Y el JS tampoco va a buscar nada afuera. La única URL que queda es el
    # namespace de SVG, que es un identificador del estándar y no se pide
    # por red: `createElementNS` lo compara como cadena.
    hosts = set(re.findall(r"https?://([^/:\s\"'`)]+)", _sin_comentarios(JS)))
    # `localhost` es el aviso de arranque local, no una dependencia.
    assert hosts <= {"localhost", "www.w3.org"}, hosts


def test_la_arana_se_dibuja_con_el_dom_y_no_con_innerhtml() -> None:
    """La misma regla del resto del front: lo único que entra por
    `innerHTML` es el texto de las respuestas, que ya viene escapado."""
    assert "createElementNS" in JS
    assert "innerHTML" not in BLOQUE


# ── 5 · Que las dos series se distingan sin mirar el color ───────────────


def _regla(selector: str) -> str:
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert m, f"falta la regla CSS {selector!r}"
    return m.group(1)


def test_las_dos_series_no_se_distinguen_solo_por_opacidad() -> None:
    """Alguien que no distingue bien los colores tiene que poder separarlas,
    y una impresión en blanco y negro también.

    Tres señales independientes: el tono, el trazo —continuo contra
    discontinuo— y la forma del vértice, que la dibuja el JS.
    """
    propia = _regla(".arana-propia .arana-area")
    tenue = _regla(".arana-tenue .arana-area")
    assert "stroke-dasharray" in tenue, "la serie de atrás tiene que ir punteada"
    assert "stroke-dasharray" not in propia, (
        "si las dos van punteadas, el trazo deja de distinguirlas")
    assert "--arana-propia" in propia and "--arana-tenue" in tenue
    # La forma del vértice: redondo la propia, cuadrado la de atrás.
    assert "circle" in JS and "rect" in JS


def test_los_colores_de_la_arana_salen_de_variables_y_no_de_literales() -> None:
    """El panel tiene un tema y puede tener otro. Un `#1f4e79` suelto en una
    regla de la araña no lo seguiría."""
    for sel in (".arana-propia .arana-area", ".arana-tenue .arana-area",
                ".arana-reja .arana-anillo", ".arana-propia .arana-vertice"):
        cuerpo = _regla(sel)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", cuerpo), (
            f"{sel} tiene un color literal: los tonos viven en `:root`")


def test_el_peso_de_la_superficie_no_entra_en_la_arana() -> None:
    """Decisión del equipo, registrada: los seis ejes van iguales y el peso no se
    menciona —ni en el rótulo del eje ni en una nota al pie—. No es un
    olvido, así que esto existe para que nadie lo «arregle»."""
    codigo = _sin_comentarios(BLOQUE).lower()
    assert "peso" not in codigo
    assert "ponder" not in codigo


def test_la_arana_degrada_en_pantalla_angosta_y_no_se_recorta() -> None:
    """Los rótulos de los ejes no entran a ese ancho, así que el eje pasa a
    decir su ordinal y el nombre se lee en la tabla. Lo que no puede pasar
    es que el gráfico se corte."""
    angosta = CSS[CSS.rindex("@media (max-width: 760px)"):]
    assert ".arana-ejes .arana-nombre { display: none; }" in angosta
    assert ".arana-ejes .arana-ordinal { display: block; }" in angosta
    assert ".arana-tabla .arana-ord { display: table-cell; }" in angosta
