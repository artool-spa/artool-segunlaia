"""Un solo lugar para los nombres, y la séptima plataforma que viene.

El panel mostraba `chatgpt`, `google_ai_mode`, `copilot`, `universidades` y
`combustibles-gas`: identificadores de la tabla puestos donde va un nombre.
Traducirlos no es difícil; lo difícil es que la traducción no se multiplique
por vista, porque entonces la próxima plataforma entra con nombre en tres
pantallas y sin nombre en la cuarta sin que nada se ponga rojo.

Por eso estos tests miran dos propiedades distintas:

1. **Que el nombre exista** — para las seis plataformas de hoy y para la
   séptima que entre mañana. Es el test que el panel no puede escribir solo
   mirando su propio payload: hay que preguntarle a la lista de plataformas
   legales, que vive fuera del panel.
2. **Que el nombre esté en UN lugar** — es decir, que `vistas.py`,
   `app.py` y `app.js` no tengan su propia tabla. Un segundo diccionario
   pasaría todos los tests de pantalla el día que se escribe, y empezaría a
   mentir el día que alguien actualiza el otro.

Y la tercera, que es la que sostiene a las dos: **degrada al identificador,
nunca a un hueco.** Un panel que dice `copilot` es feo; uno que deja la
celda vacía está roto, y lo está en la pantalla de un cliente.

La cuarta sección mira la otra mitad, que es la que NO degrada:

    dato que falta  (el YAML de `data/`)   →  DEGRADAR al identificador
    código que falta (un módulo del repo)  →  GRITAR al arrancar

Un `data/` incompleto es un entorno legítimo; un módulo del propio paquete
que no importa es un despliegue roto, y degradar lo esconde justo del lado
que no sirve. Están los dos casos acá, uno al lado del otro, porque el
parecido es lo que invita a unificarlos.
"""
from __future__ import annotations

import importlib
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from segunlaia.api.panel import vocabulario
from segunlaia.models import PLATFORMS

RAIZ = Path(__file__).resolve().parents[3]


# ── 1 · Que el nombre exista ──────────────────────────────────────────────


def test_las_seis_plataformas_de_hoy_tienen_nombre() -> None:
    """Ninguna de las que hay llega a la pantalla con su identificador."""
    assert vocabulario.plataformas_sin_nombre(PLATFORMS) == [], (
        "Hay plataformas legales sin nombre declarado: el panel las "
        "mostraría con su identificador."
    )


def test_una_plataforma_nueva_sin_nombre_declarado_se_detecta() -> None:
    """**El test que impide que la séptima entre sin nombre.**

    `models.PLATFORMS` es la lista de valores legales de la columna, y las
    superficies declaradas son de donde sale el nombre. Las dos listas
    responden preguntas distintas y por eso pueden divergir: alguien agrega
    la séptima plataforma al modelo, la corrida empieza a traer sus filas, y
    el panel la dibuja como `nueva_plataforma` sin que nadie lo note.

    Acá se monta exactamente esa situación. Si este test deja de distinguir
    —porque alguien hizo que `plataformas_sin_nombre` devuelva siempre
    vacío, por ejemplo— el de arriba pasaría igual y la guarda no valdría
    nada.
    """
    assert vocabulario.plataformas_sin_nombre(
        [*PLATFORMS, "superficie_que_nadie_declaro"]
    ) == ["superficie_que_nadie_declaro"]


def test_el_nombre_de_la_plataforma_es_el_de_producto() -> None:
    """No una versión embellecida del identificador.

    `google_ai_mode` → «Google AI Mode». Un `.title().replace("_", " ")`
    daría «Google Ai Mode», que es el identificador disfrazado: por eso el
    nombre se DECLARA y no se calcula.
    """
    assert vocabulario.nombre_de_plataforma("google_ai_mode") == "Google AI Mode"
    assert vocabulario.nombre_de_plataforma("chatgpt") == "ChatGPT"
    assert vocabulario.nombre_de_plataforma("copilot") == "Copilot"


def test_el_nombre_de_la_categoria_sale_del_universo() -> None:
    """Los dos ejemplos que el equipo marcó en pantalla."""
    assert vocabulario.nombre_de_categoria("universidades") == "Universidades"
    assert vocabulario.nombre_de_categoria("combustibles-gas") == "Combustibles y gas"


def test_las_categorias_retiradas_conservan_su_nombre() -> None:
    """La batería v2 separó `combustibles-gas` y `fintech-pagos` en dos
    rubros cada uno. Las filas de la v1 siguen trayendo los ids viejos y el
    panel los nombra desde `categorias_retiradas:`; los nuevos, desde
    `categories:`."""
    assert vocabulario.nombre_de_categoria("fintech-pagos") == "Fintech y medios de pago"
    assert vocabulario.nombre_de_categoria("gas") == "Distribuidoras de gas"
    assert vocabulario.nombre_de_categoria("medios-pago") == "Medios de pago"


def test_si_las_retiradas_no_se_pueden_leer_las_vigentes_siguen(monkeypatch) -> None:
    """El bloque de retiradas degrada solo: las vigentes no pierden nombre."""
    import segunlaia.config as cfg

    vocabulario._categorias.cache_clear()
    monkeypatch.setattr(
        cfg, "load_categorias_retiradas",
        lambda _p: (_ for _ in ()).throw(OSError("bloque roto")))
    try:
        assert vocabulario.nombre_de_categoria("gas") == "Distribuidoras de gas"
        assert vocabulario.nombre_de_categoria("combustibles-gas") == "combustibles-gas"
    finally:
        vocabulario._categorias.cache_clear()


def test_una_vigente_gana_a_una_retirada_con_el_mismo_id(monkeypatch) -> None:
    import segunlaia.config as cfg

    vocabulario._categorias.cache_clear()
    monkeypatch.setattr(
        cfg, "load_categorias_retiradas",
        lambda _p: [cfg.CategoriaRetirada("gas", "Otro nombre", ("gas",))])
    try:
        assert vocabulario.nombre_de_categoria("gas") == "Distribuidoras de gas"
    finally:
        vocabulario._categorias.cache_clear()


# ── 2 · Que degrade al identificador y no a un hueco ──────────────────────


@pytest.mark.parametrize("desconocido", ["plataforma_nueva", "superficie-rara"])
def test_una_plataforma_sin_nombre_se_muestra_con_su_identificador(
    desconocido: str,
) -> None:
    assert vocabulario.nombre_de_plataforma(desconocido) == desconocido


def test_una_categoria_sin_nombre_se_muestra_con_su_identificador() -> None:
    """`mutuales` no existe en el universo —la real es
    `mutuales-seguridad`— así que es un caso de degradación de verdad."""
    assert vocabulario.nombre_de_categoria("mutuales") == "mutuales"


@pytest.mark.parametrize("vacio", [None, ""])
def test_sin_identificador_no_se_inventa_un_nombre(vacio) -> None:
    """Cadena vacía, no `None` ni la palabra «None» en la pantalla."""
    assert vocabulario.nombre_de_plataforma(vacio) == ""
    assert vocabulario.nombre_de_categoria(vacio) == ""


def test_si_el_universo_no_se_puede_leer_el_panel_no_se_cae(monkeypatch) -> None:
    """Un YAML ausente o a medio escribir degrada a identificadores.

    Es la diferencia entre un panel feo y un panel caído: el selector de
    categorías no puede contestar 500 por una etiqueta.
    """
    import segunlaia.config as cfg

    vocabulario._categorias.cache_clear()
    monkeypatch.setattr(
        cfg, "load_alpha_categories",
        lambda _p: (_ for _ in ()).throw(OSError("no está el archivo")))
    try:
        assert vocabulario.nombre_de_categoria("universidades") == "universidades"
    finally:
        vocabulario._categorias.cache_clear()


# ── 3 · Que el nombre esté en UN lugar ────────────────────────────────────


# Los nombres declarados que NO pueden estar escritos en ningún otro archivo
# del panel. Si alguno aparece, hay una segunda tabla.
_NOMBRES = ("Google AI Mode", "ChatGPT", "Perplexity", "Copilot")

_ARCHIVOS_DEL_PANEL = (
    "segunlaia/api/panel/vistas.py",
    "segunlaia/api/panel/app.py",
    "segunlaia/api/panel/static/app.js",
    "segunlaia/api/panel/static/index.html",
)


@pytest.mark.parametrize("archivo", _ARCHIVOS_DEL_PANEL)
def test_ningun_otro_archivo_del_panel_escribe_un_nombre_de_plataforma(
    archivo: str,
) -> None:
    """La propiedad que hace que «un solo lugar» signifique algo.

    Sin esto, la forma barata de pasar los tests de pantalla sería un
    `{"chatgpt": "ChatGPT", …}` en `app.js`. Pasaría el día que se escribe
    y empezaría a mentir el día que entra la séptima.
    """
    texto = (RAIZ / archivo).read_text(encoding="utf-8")
    for nombre in _NOMBRES:
        assert nombre not in texto, (
            f"{archivo} escribe el nombre {nombre!r}: los nombres viven en "
            "`vocabulario.py` y en ningún otro sitio del panel."
        )


def test_vocabulario_tampoco_escribe_la_tabla_de_plataformas() -> None:
    """Ni siquiera el módulo de nombres la copia: la DERIVA.

    `universe.SURFACES` es donde se declara una superficie de la medición.
    Copiar sus etiquetas acá sería crear la divergencia que este módulo
    existe para evitar — una tabla copiada es una tabla que se queda atrás.
    """
    fuente = (RAIZ / "segunlaia/api/panel/vocabulario.py").read_text(
        encoding="utf-8")
    codigo = re.sub(r'"""(?:.|\n)*?"""', "", fuente)
    for nombre in _NOMBRES:
        assert nombre not in codigo, (
            f"`vocabulario.py` tiene {nombre!r} escrito: la tabla se deriva "
            "de las superficies declaradas, no se copia."
        )
    assert "SURFACES" in codigo, (
        "`vocabulario.py` dejó de leer las superficies declaradas: el nombre "
        "de la séptima plataforma ya no llegaría solo."
    )


def test_el_nombre_de_la_plataforma_sigue_a_la_declaracion(monkeypatch) -> None:
    """Y la derivación es REAL, no un diccionario con el mismo contenido.

    Se mueve la declaración y se mira si el panel se movió con ella. Es la
    misma prueba que el rótulo tiene contra su `dimensiones_del_indice`.
    """
    from segunlaia.api.maqueta import universe

    otra = tuple(
        s if s.platform != "gemini" else type(s)(
            s.platform, s.method, "Gemini Rebautizado", s.descripcion)
        for s in universe.SURFACES
    )
    vocabulario._plataformas.cache_clear()
    monkeypatch.setattr(universe, "SURFACES", otra)
    try:
        assert vocabulario.nombre_de_plataforma("gemini") == "Gemini Rebautizado"
    finally:
        vocabulario._plataformas.cache_clear()


# ── 4 · Que el código ausente NO degrade: que grite, y al arrancar ────────
#
# El `try/except` que estos tests sacaron devolvía `{}` cuando el módulo de
# superficies no importaba. Medido antes del arreglo: el panel arrancaba sin
# una queja y `nombre_de_plataforma('google_ai_mode')` devolvía
# `'google_ai_mode'` — o sea la pantalla volvía a mostrar identificadores en
# crudo y deshacía en silencio una corrección visible. Sin excepción, sin
# log, sin nada rojo.
#
# `segunlaia/api/maqueta/` es de otro equipo (backoffice), así que un
# movimiento de archivo del otro lado basta para gatillarlo.


@contextmanager
def _sin_el_modulo_de_superficies():
    """Simula que `maqueta/universe.py` se movió, sin tocar el disco.

    `None` en `sys.modules` es la marca que CPython usa para «este módulo no
    se puede importar»: un `import` posterior levanta `ImportError`. Falla en
    el mismo punto en que fallaría un archivo movido, y es reversible.

    **No alcanza con `sys.modules`.** `from paquete import submodulo` mira
    primero el ATRIBUTO `submodulo` del paquete padre, que quedó puesto la
    primera vez que alguien lo importó, y con eso se saltea `sys.modules` por
    completo: sin borrar también el atributo, el test pasa en verde contra el
    código viejo y no prueba nada. Verificado — la primera versión de este
    helper hacía exactamente eso.

    Los módulos del panel se sacan de `sys.modules` para que el import de
    verdad vuelva a ejecutarse —si no, se devolvería el ya cargado— y todo se
    restaura exacto al salir.
    """
    from segunlaia.api import maqueta

    previos = dict(sys.modules)
    universe_previo = getattr(maqueta, "universe", None)
    for nombre in [
        n for n in sys.modules
        if n == "segunlaia.api.panel" or n.startswith("segunlaia.api.panel.")
    ]:
        del sys.modules[nombre]
    if universe_previo is not None:
        del maqueta.universe
    sys.modules["segunlaia.api.maqueta.universe"] = None
    try:
        yield
    finally:
        for nombre in [n for n in sys.modules if n not in previos]:
            del sys.modules[nombre]
        sys.modules.update(previos)
        if universe_previo is not None:
            maqueta.universe = universe_previo


def test_sin_el_modulo_de_superficies_el_panel_no_arranca() -> None:
    """**El test del arreglo.** Grita, y grita AL IMPORTAR.

    Que la excepción salga del `import_module` —y no de la primera llamada a
    `nombre_de_plataforma`— es la mitad que importa: así lo ve quien
    despliega, en el arranque del contenedor, y no el cliente al pintar una
    ficha.
    """
    with _sin_el_modulo_de_superficies():
        with pytest.raises(ImportError):
            importlib.import_module("segunlaia.api.panel.vocabulario")


def test_sin_el_modulo_de_superficies_la_app_del_panel_tampoco_se_construye(
) -> None:
    """Y el grito llega hasta la factory, que es lo que arranca el servicio.

    `app.py` importa `vocabulario` al tope, así que el `ImportError` sube
    solo. Este test existe porque esa cadena es lo que convierte «el módulo
    de nombres falla» en «el despliegue se cae»: si mañana alguien hiciera
    el import de `vocabulario` perezoso dentro de una vista, el arreglo se
    perdería sin que el test de arriba lo notara.
    """
    with _sin_el_modulo_de_superficies():
        with pytest.raises(ImportError):
            importlib.import_module("segunlaia.api.panel.app")


def test_si_la_declaracion_de_superficies_se_renombra_tampoco_arranca(
    monkeypatch,
) -> None:
    """Un `SURFACES` renombrado también es código que falta.

    El módulo está, importa bien, y no hay nada que degradar: simplemente ya
    no existe de dónde sacar los nombres. Sin esta guarda se notaría recién
    al pintar, con un `AttributeError` adentro de una vista.
    """
    from segunlaia.api.maqueta import universe

    monkeypatch.delattr(universe, "SURFACES")
    previos = dict(sys.modules)
    for nombre in [
        n for n in sys.modules
        if n == "segunlaia.api.panel" or n.startswith("segunlaia.api.panel.")
    ]:
        del sys.modules[nombre]
    try:
        with pytest.raises(ImportError, match="SURFACES"):
            importlib.import_module("segunlaia.api.panel.vocabulario")
    finally:
        for nombre in [n for n in sys.modules if n not in previos]:
            del sys.modules[nombre]
        sys.modules.update(previos)


def test_el_dato_ausente_degrada_y_el_codigo_ausente_grita(monkeypatch) -> None:
    """Las dos mitades juntas, que es donde se ve que no es incoherencia.

    El parecido entre los dos `try/except` es lo que invita a unificarlos —y
    unificarlos en cualquiera de las dos direcciones es un defecto: envolver
    el import esconde un despliegue roto; desenvolver el YAML hace que el
    selector de categorías conteste 500 por una etiqueta.
    """
    import segunlaia.config as cfg

    # Dato ausente: el panel SIGUE EN PIE y muestra el identificador.
    vocabulario._categorias.cache_clear()
    monkeypatch.setattr(
        cfg, "load_alpha_categories",
        lambda _p: (_ for _ in ()).throw(OSError("no está el archivo")))
    try:
        assert vocabulario.nombre_de_categoria("universidades") == "universidades"
        assert vocabulario.nombre_de_plataforma("chatgpt") == "ChatGPT"
    finally:
        vocabulario._categorias.cache_clear()

    # Código ausente: el panel NO ARRANCA. Nada que degradar.
    with _sin_el_modulo_de_superficies():
        with pytest.raises(ImportError):
            importlib.import_module("segunlaia.api.panel.vocabulario")
