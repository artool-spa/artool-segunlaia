"""El nombre del panel en pantalla: uno solo, y movible de un solo lugar.

El nombre en pantalla ya cambió más de una vez, y por eso vive en una
constante. Un nombre
repartido entre el `<title>`, el encabezado, el gate de login y el rótulo es
un nombre que la próxima vez se cambia en tres sitios y se olvida en el
cuarto, y el que se olvida no se ve hasta que alguien abre esa pantalla.

La propiedad no es «dice Artool». Es **«mover `NOMBRE_DEL_PANEL` mueve todo
lo que el usuario ve, y no queda nada escrito a mano»**. Por eso casi ningún
test de acá nombra el valor: se mueve, y se mira qué lo siguió. Esa es
también la razón de que un cambio de nombre sea una línea.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import nombre as nombre_mod
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import index_renderizado
from tests.api.panel.datos_panel import DATOS, app, cliente, store  # noqa: F401

PLANTILLA = Path("segunlaia/api/panel/static/index.html")

# Los nombres de producto que la plantilla NO puede llevar escritos: el de
# hoy y los que hubo antes. Los viejos también, porque dejarlos sueltos es
# exactamente cómo reaparecen a medias en el próximo cambio.
#
# Que el de HOY esté en la lista es lo que hace que el guardia siga sirviendo
# después de un renombre: con solo los viejos adentro, un cuarto sitio con
# «Panel Artool» escrito a mano pasaría limpio, que es justo el defecto que
# este archivo vino a impedir.
NOMBRES_DE_PRODUCTO = ("Según la IA", "Artool", "Según la IA")


def _sin_comentarios(html: str) -> str:
    """El HTML sin comentarios. Toma el texto como argumento —y no lee el
    archivo— para que el control positivo pueda pasar por esta misma función
    con un nombre plantado. Saca también el crédito del pie («Basado en
    Según la IA, de Artool»): nombra el proyecto de origen, no el panel, y
    no se mueve con `NOMBRE_DEL_PANEL`."""
    html = re.sub(r'<p class="pie-beta pie-credito">.*?</p>', " ", html, flags=re.S)
    return re.sub(r"<!--.*?-->", " ", html, flags=re.S)


#: El sitio de la empresa, que la cabecera enlaza («mi-dominio.example ↗»). Es una
#: dirección, no el nombre del producto: no lo mueve `NOMBRE_DEL_PANEL`.
SITIO_DE_LA_EMPRESA = re.compile(r"(https?://)?artool\.cl\b", re.I)


def _nombres_de_producto_en(html: str) -> list[str]:
    """Qué nombres de producto aparecen, por límite de palabra (sin contar la
    dirección del sitio de la empresa)."""
    html = SITIO_DE_LA_EMPRESA.sub(" ", html)
    return [n for n in NOMBRES_DE_PRODUCTO
            if re.search(rf"\b{n}\b", html, re.I)]

# Lo que el usuario VE del nombre, en el orden en que se lo encuentra.
# Cada entrada es (qué es, cómo sacarlo del HTML servido).
LUGARES_VISIBLES = {
    "title": r"<title>([^<]*)</title>",
    "encabezado": r"<h1>([^<]*)</h1>",
    "gate de login": r'<div class="caja-login">\s*<h2>([^<]*)</h2>',
}


@pytest.fixture
def otro_nombre(monkeypatch):
    """Mueve el nombre a uno que no se parece a nada del proyecto.

    Se elige a propósito un valor que no pueda aparecer por casualidad: si el
    test buscara un nombre que ya existió y alguien lo dejara escrito a mano en la plantilla,
    pasaría igual.
    """
    monkeypatch.setattr(nombre_mod, "NOMBRE_DEL_PANEL", "Zarzaparrilla")
    return "Zarzaparrilla"


class TestElNombreViveEnUnSoloLugar:
    """La prueba de que es uno solo: se mueve, y se mira qué lo siguió."""

    @pytest.mark.parametrize("lugar", sorted(LUGARES_VISIBLES))
    def test_moverlo_mueve_lo_que_se_ve(self, otro_nombre, lugar):
        html = index_renderizado()
        texto = re.search(LUGARES_VISIBLES[lugar], html, re.S).group(1)
        assert otro_nombre in texto, (
            f"el {lugar} no siguió al nombre: dice {texto!r}. Está escrito a "
            "mano y el próximo cambio lo va a dejar atrás")

    def test_moverlo_mueve_tambien_el_rotulo(self, otro_nombre):
        texto = vistas.rotulo(DATOS["puntajes"])["texto"]
        assert otro_nombre in texto, texto

    @pytest.mark.parametrize("quedado", NOMBRES_DE_PRODUCTO)
    def test_y_no_queda_NADA_de_ningun_nombre_de_producto(
        self, otro_nombre, quedado
    ):
        """El control que hace útil a los de arriba: no alcanza con que el
        nombre nuevo aparezca en algún lado si otro sigue puesto en otro.

        Con el valor movido a «Zarzaparrilla», NINGUNO de los nombres de
        producto puede quedar en pantalla: ni el de hoy ni los que hubo.
        El que quede es, por definición, uno escrito a mano.

        La plantilla se mira SIN comentarios, por lo mismo que en
        `TestLaPlantillaNoLLEVA_un_nombre_escrito`: el `<head>` explica que
        el SDK de login es «el del resto del stack de Artool», y esa frase
        describe un hecho que sigue siendo cierto. Borrar la explicación
        para que el test pase sería al revés de lo que se quiere.
        """
        html = _sin_comentarios(index_renderizado())
        rotulo = vistas.rotulo(DATOS["puntajes"])["texto"]
        for superficie, texto in (("la plantilla", html), ("el rótulo", rotulo)):
            assert not re.search(rf"\b{quedado}\b", texto), (
                f"{superficie} tiene «{quedado}» escrito a mano: no siguió al "
                "valor movido")


class TestLaPlantillaNoLLEVA_un_nombre_escrito:
    """El guardia que no depende de que alguien se acuerde.

    Los tres sitios de arriba son los que hay HOY. Si mañana alguien agrega
    un cuarto con el nombre escrito a mano, aquellos tests seguirían verdes.
    Este no: le prohíbe a la plantilla contener un nombre de producto.
    """

    @pytest.mark.parametrize("plantado", [
        "<h1>Panel Artool</h1>",
        "<h1>Panel Según la IA</h1>",
        "<title>Panel Según la IA — Visibilidad de marca</title>",
        "  <h2>panel  artool</h2>",
    ])
    def test_el_detector_VE_un_nombre_plantado(self, plantado):
        """Control positivo, y va primero.

        **Pasa por el detector de verdad, no por un `re.search` escrito al
        lado.** Esa era la diferencia entre un control y un adorno: con el
        control escrito aparte, un `_sin_comentarios` que devolviera cadena
        vacía dejaba el test de abajo pasando sobre la nada. Se vio con un
        mutante, y por eso ahora el texto plantado entra por la misma puerta
        que el archivo.
        """
        assert _nombres_de_producto_en(_sin_comentarios(plantado)), (
            f"el detector no ve el nombre en {plantado!r}: el test de abajo "
            "no estaría probando nada")

    def test_el_detector_NO_se_dispara_con_el_hueco_ni_con_un_comentario(self):
        """El control simétrico. Si marcara el comentario que EXPLICA la
        regla, la única salida sería borrar la explicación — al revés de lo
        que se quiere."""
        assert not _nombres_de_producto_en(_sin_comentarios(
            f"<h1>Panel {nombre_mod.HUECO_EN_LA_PLANTILLA}</h1>\n"
            "<!-- el nombre Artool lo pone el servidor; antes era Según la IA -->"))

    def test_la_plantilla_no_nombra_NINGUN_producto(self):
        """Ni el nuevo ni el viejo. El viejo también: dejarlo suelto es cómo
        reaparece a medias cuando el nombre vuelva a cambiar."""
        hallados = _nombres_de_producto_en(
            _sin_comentarios(PLANTILLA.read_text(encoding="utf-8")))
        assert not hallados, (
            f"`index.html` lleva {hallados} escrito a mano. El nombre lo pone "
            "el servidor desde `panel/nombre.py`; acá va el hueco "
            f"{nombre_mod.HUECO_EN_LA_PLANTILLA}.")

    def test_el_hueco_existe_y_se_rellena_entero(self):
        crudo = PLANTILLA.read_text(encoding="utf-8")
        assert nombre_mod.HUECO_EN_LA_PLANTILLA in crudo, (
            "la plantilla ya no tiene el hueco: o el nombre volvió a estar "
            "escrito a mano, o nadie lo va a poner")
        servido = index_renderizado()
        assert "{{" not in servido, (
            "quedó un hueco sin rellenar en el HTML servido: el usuario ve "
            "las llaves")


class TestElPanelSirveElNombreDeVerdad:
    """Lo anterior se mide sobre la función. Esto, sobre la respuesta HTTP:
    es la que llega al navegador."""

    def test_la_pagina_servida_trae_el_nombre_puesto(self, cliente):
        r = cliente.get("/panel")
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert f"<h1>{nombre_mod.NOMBRE_DEL_PANEL}</h1>" in r.text
        assert "Panel Según" not in r.text
        assert nombre_mod.NOMBRE_DEL_PANEL == "Según la IA"
        assert "{{" not in r.text

    def test_y_sigue_sirviendo_el_resto_del_front(self, cliente):
        """Al cambiar `FileResponse` por un render se podía perder algo del
        archivo por el camino."""
        html = cliente.get("/panel").text
        assert 'id="rotulo"' not in html
        assert 'id="login"' in html
        assert "firebase-auth-compat.js" in html


class TestElRotuloSIGUE_derivandose_del_dato:
    """Lo que el cambio de nombre NO podía tocar.

    El rótulo existe para que nadie lea el panel como si fuera el índice
    completo, y su fuerza está en que el «1 de N» sale de las filas
    mostradas. Cambiar una palabra del texto no puede convertirlo en un
    string fijo: eso sería cambiar un rótulo por un ancla.
    """

    def test_el_N_sigue_saliendo_de_las_filas_y_no_de_una_constante(self):
        fila = dict(DATOS["puntajes"][0], dimensiones_del_indice=6)
        r = vistas.rotulo([fila])
        assert r["total"] == 6
        assert "1 de las seis dimensiones" in r["texto"]

    def test_filas_que_no_coinciden_siguen_declarando_el_desacuerdo(self):
        a = dict(DATOS["puntajes"][0], dimensiones_del_indice=5)
        b = dict(DATOS["puntajes"][0], dimensiones_del_indice=6)
        r = vistas.rotulo([a, b])
        assert r["coherente"] is False
        assert r["total"] is None
        # Y cuando no sabe, no nombra el índice: no hay nada que rotular.
        assert nombre_mod.NOMBRE_DEL_PANEL not in r["texto"]

    def test_la_dimension_sigue_saliendo_del_dato(self):
        fila = dict(DATOS["puntajes"][0], dimension="recomendación")
        assert vistas.rotulo([fila])["texto"].startswith("Recomendación —")


class TestElRenombreNoSALIO_de_la_pantalla:
    """El alcance declarado: solo texto que ve el usuario. El proyecto, el
    dataset, los módulos y los comentarios siguen siendo Según la IA, que es el
    nombre real y el que usa el resto del equipo."""

    def test_el_paquete_y_el_proyecto_siguen_siendo_segunlaia(self):
        from segunlaia.api.firebase import PROYECTO_POR_DEFECTO

        assert PROYECTO_POR_DEFECTO == "mi-proyecto"
        assert vistas.__name__.startswith("segunlaia.")

    def test_el_titulo_de_la_app_no_se_toco(self):
        """`title` de FastAPI es identidad del servicio, no pantalla: lo leen
        el OpenAPI y quien mira los servicios desplegados."""
        from segunlaia.api.panel.app import create_panel_app
        from segunlaia.api.panel.store import PanelStoreEstatico

        assert create_panel_app(PanelStoreEstatico({})).title == "segunlaia-panel"
