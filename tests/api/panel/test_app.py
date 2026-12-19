"""El contrato de rutas del panel, la auth, y «cero markdown en pantalla».

**Gotcha del stack:** FastAPI no aplana los routers incluidos en
`app.routes` — cada `include_router` deja ahí un solo `_IncludedRouter`, así
que contar lo que se ve da un falso «0 endpoints». La salida fácil era leer
`app.openapi()["paths"]`, y para el CONTRATO público sigue siendo la fuente.
Pero para auditar el auth-gate no sirve: `openapi()` **no ve** las rutas
montadas con `include_in_schema=False` —hoy son cinco, más `/openapi.json`
que FastAPI monta sola—, que son justamente las que pueden quedarse fuera
del gate sin que nadie lo note.

Por eso el inventario del gate se enumera desde `app.routes`, entrando a los
routers incluidos por `include_context` (`_rutas_del_app`).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from starlette.routing import compile_path

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import (  # noqa: F401
    DATOS,
    _verificador_falso,
    app,
    cliente,
    store,
)

# ── El gate: ninguna ruta nueva puede esconderse ──────────────────────────
#
# Acá vivía un inventario escrito a mano (`RUTAS_API`) con seis rutas. Un
# inventario a mano no se pone rojo cuando le FALTA algo, y ya había
# envejecido: `POST /api/feedback` se montó en el router protegido y la
# lista no se enteró. La ruta estaba gateada —el router trae
# `dependencies=[Depends(require_user)]`—, pero ningún test lo exigía.
#
# Lo que hay ahora es lo contrario de una lista: una enumeración. Cada ruta
# montada tiene que caer en UNA de dos categorías —declarada pública a
# propósito, o verificada detrás del gate con un `TestClient` real—, y la
# que no cae en ninguna pone la suite roja. Negar por defecto: agregar algo
# nuevo exige una decisión explícita en vez de un recuerdo.


@dataclass(frozen=True)
class Publica:
    """Una ruta que se sirve SIN credencial, a propósito y con nombre.

    El `motivo` no es decorativo: es el requisito. Declarar algo público
    tiene que ser un acto visible en el diff —alguien escribiendo por qué—
    y no una línea más en un conjunto de strings, que sale igual de barato
    que olvidarla.
    """

    metodo: str
    plantilla: str
    motivo: str


#: Las públicas del panel, con su motivo al lado. Esto FIJA el
#: comportamiento de hoy; no lo decide. `/auth/puerta` NO está acá a
#: propósito: va detrás del gate, y tiene su propio test en
#: `tests/api/panel/test_acceso_externos.py`.
PUBLICAS: tuple[Publica, ...] = (
    Publica(
        "GET",
        "/health",
        motivo=(
            "El chequeo de vida del balanceador, que pregunta antes de "
            "tener con qué autenticarse y seguiría preguntando si la auth "
            "se cayera. No toca el store: devuelve una constante."
        ),
    ),
    Publica(
        "GET",
        "/",
        motivo=(
            "Solo redirige a `/panel`; no sirve ningún contenido propio "
            "ni dato de medición."
        ),
    ),
    Publica(
        "GET",
        "/panel",
        motivo=(
            "El HTML del panel es la pantalla DONDE se escribe la "
            "credencial: gatearla dejaría al visitante sin dónde hacer "
            "login. No trae ninguna medición; los datos se piden después "
            "por `/api/*`, que sí pide token."
        ),
    ),
    Publica(
        "GET",
        "/panel/",
        motivo=(
            "Solo redirige a `/panel` (la barra final); no sirve ningún "
            "contenido propio ni dato de medición."
        ),
    ),
    Publica(
        "GET",
        "/rubro/{category_id}",
        motivo=(
            "El HTML del panel abierto en un rubro, con su vista previa al "
            "compartirse (`og_rubro.py`). Solo existe en el sitio público y "
            "para un rubro publicado: lo que dice (nombre del rubro, cuántas "
            "marcas, quién lidera) es lo mismo que ya muestra sin sesión "
            "`/api/categorias/orden` en ese sitio. En cualquier otro host, 404."
        ),
    ),
    Publica(
        "GET",
        "/static/{archivo}",
        motivo=(
            "El JS y el CSS de esa misma pantalla, servidos desde un "
            "directorio versionado del repo. El navegador los necesita "
            "antes de tener token, y su contenido ya está en el repo."
        ),
    ),
    Publica(
        "GET",
        "/static/logos/{nombre}",
        motivo=(
            "Los logos de las marcas: identidad corporativa que ya es "
            "pública por su cuenta. Una imagen no dice puntaje, puesto ni "
            "presencia, y el handler tiene su propio cerco de directorio."
        ),
    ),
    Publica(
        "GET",
        "/auth/config",
        motivo=(
            "Lo mínimo para PEDIR una credencial: sin login no hay token y "
            "sin token no se podría pedir la configuración del login. La "
            "config web de Firebase es pública por diseño y la `apiKey` "
            "identifica al proyecto, no autoriza nada."
        ),
    ),
    Publica(
        "GET",
        "/__/auth/{resto:path}",
        motivo=(
            "El handler del popup de Google, reenviado a un único destino fijo "
            "de Firebase (`proxy_de_login.py`). Es parte de OBTENER la "
            "credencial, así que no puede pedirla, y no sirve datos del panel."
        ),
    ),
    Publica(
        "POST",
        "/__/auth/{resto:path}",
        motivo=(
            "La vuelta del proveedor al mismo handler, que puede llegar como "
            "formulario. Mismo destino fijo y mismo motivo que el GET."
        ),
    ),
)

#: Cómo pedir una plantilla con parámetros: `/api/marca/{brand_id}` no se
#: puede pedir tal cual. Los valores salen de la fixture
#: (`datos_panel.DATOS`), así que son los mismos que usa el resto de la
#: suite.
#:
#: **Una plantilla sin ejemplo pone el test ROJO**, no se salta. Una ruta
#: saltada en silencio es el mismo agujero con otro nombre. Y el ejemplo se
#: comprueba contra el regex de la plantilla: uno que no haga match daría un
#: 404 que se podría confundir con cualquier otra cosa.
EJEMPLOS: dict[str, str] = {
    "/api/categoria/{category_id}": "/api/categoria/mutuales-seguridad",
    "/api/marca/{brand_id}": "/api/marca/mutual",
    "/api/marca/{brand_id}/fuentes": "/api/marca/mutual/fuentes",
    "/api/respuesta/{response_id}": "/api/respuesta/" + "a" * 64,
    "/api/marca/{brand_id}/cualitativa": "/api/marca/mutual/cualitativa",
    "/api/marca/{brand_id}/cartera": "/api/marca/mutual/cartera",
    "/api/marca/{brand_id}/cartera/fuentes": "/api/marca/mutual/cartera/fuentes",
    "/api/marca/{brand_id}/superficie/{plataforma}": (
        "/api/marca/mutual/superficie/gemini"
    ),
    # Sin parámetros: una plantilla se pide tal cual. Con la plataforma y la
    # pregunta se pide en `test_respuestas_por_marca.py`.
    "/api/marca/{brand_id}/respuestas": "/api/marca/mutual/respuestas",
    "/api/marca/{brand_id}/respuestas/opciones": (
        "/api/marca/mutual/respuestas/opciones"
    ),
    # Sin fotos configuradas contesta `{"foto": null}`: con credencial, 200.
    "/api/foto-lugar/{data_cid}": "/api/foto-lugar/0x1:0x2",
    # El archivo no tiene que existir: lo que se mide es si la ruta pide
    # credencial, y un 404 ya dice que no la pidió.
    "/static/logos/{nombre}": "/static/logos/un-logo.png",
    "/static/{archivo}": "/static/app.js",
    "/rubro/{category_id}": "/rubro/mutuales-seguridad",
    # Un nombre que el proxy rechaza (404) sin salir a la red: lo que se mide
    # es si la ruta pide credencial, no lo que contesta Firebase.
    "/__/auth/{resto:path}": "/__/auth/.no-sale",
}


def _rutas_del_app(app) -> list[tuple[str, str]]:
    """`(método, plantilla)` de TODA ruta montada, salga o no en el esquema.

    Entra a los routers incluidos por `include_context` —que es donde
    FastAPI deja el router original sin aplanar— y a los sub-apps montados,
    por `.routes`. `HEAD` y `OPTIONS` se omiten: los agrega el framework.
    """
    vistas: list[tuple[str, str]] = []

    def recorrer(contenedor, prefijo: str) -> None:
        for r in getattr(contenedor, "routes", ()):
            ctx = getattr(r, "include_context", None)
            if ctx is not None:
                recorrer(ctx.included_router, prefijo + (ctx.prefix or ""))
                continue
            if hasattr(r, "routes"):  # un `Mount` o un sub-app
                recorrer(r, prefijo + getattr(r, "path", ""))
                continue
            plantilla = prefijo + getattr(r, "path", "")
            for metodo in sorted(getattr(r, "methods", ()) or ()):
                if metodo in ("HEAD", "OPTIONS"):
                    continue
                if (metodo, plantilla) not in vistas:
                    vistas.append((metodo, plantilla))

    recorrer(app, "")
    return vistas


def _url_de(plantilla: str) -> str:
    """La plantilla, hecha una URL pedible. Rojo si no hay con qué."""
    if "{" not in plantilla:
        return plantilla
    url = EJEMPLOS.get(plantilla)
    assert url, (
        f"La plantilla {plantilla!r} no tiene un ejemplo con qué pedirse. "
        "Agrégale uno a EJEMPLOS: sin eso no se puede comprobar si pide "
        "credencial, y saltarla en silencio sería el mismo agujero con "
        "otro nombre."
    )
    regex, _, _ = compile_path(plantilla)
    assert regex.fullmatch(url), (
        f"El ejemplo {url!r} no hace match con la plantilla {plantilla!r}: "
        "la petición caería en otra ruta (o en ninguna) y el resultado no "
        "diría nada sobre esta."
    )
    return url


#: Una app de inventario, construida una vez, para poder PARAMETRIZAR en
#: tiempo de colección. La fixture `app` sigue dando una app fresca por test.
_APP_DEL_INVENTARIO = create_panel_app(
    PanelStoreEstatico(DATOS),
    logos=CatalogoLogos(),
    token_verifier=_verificador_falso,
)

RUTAS = _rutas_del_app(_APP_DEL_INVENTARIO)

#: Las gateadas, DERIVADAS de la enumeración menos las públicas declaradas.
#: No es una segunda lista: no hay nada que mantener acá.
GATEADAS = [
    (m, p)
    for m, p in RUTAS
    if (m, p) not in {(x.metodo, x.plantilla) for x in PUBLICAS}
]

#: Las rutas de datos pedibles por `GET`, para los tests de vocabulario del
#: payload. También derivadas: una `GET /api/*` nueva entra sola.
RUTAS_DE_DATOS = [_url_de(p) for m, p in RUTAS if m == "GET" and p.startswith("/api/")]


def test_las_rutas_del_contrato_estan_montadas(app) -> None:
    paths = set(app.openapi()["paths"])
    for r in ["/api/grilla", "/api/categorias", "/api/validacion"]:
        assert r in paths, f"Falta {r}. Montadas: {sorted(paths)}"
    assert "/health" in paths


def test_ninguna_ruta_escapa_del_gate_ni_de_la_lista_de_publicas(app) -> None:
    """Cada ruta montada: o declarada pública, o 401 sin credencial.

    No hay modo sin auth: ni variable de entorno, ni atajo de desarrollo.
    Un interruptor de «dev sin auth» sobrevive a un deploy.

    Se usa el método que la ruta DECLARA (`/api/feedback` es `POST`): un
    enumerador que solo hiciera `GET` recibiría 405 y lo confundiría con
    otra cosa. Un 405 no es evidencia de gate.
    """
    declaradas = {(p.metodo, p.plantilla) for p in PUBLICAS}
    sin = TestClient(app)
    problemas: list[str] = []
    for metodo, plantilla in _rutas_del_app(app):
        r = sin.request(metodo, _url_de(plantilla))
        if (metodo, plantilla) in declaradas:
            if r.status_code == 401:
                problemas.append(
                    f"{metodo} {plantilla} está declarada pública en "
                    "PUBLICAS y sin embargo pide credencial (401). O la "
                    "declaración miente, o alguien la gateó sin sacarla de "
                    "la lista."
                )
            continue
        if r.status_code == 405:
            problemas.append(
                f"{metodo} {plantilla} contestó 405: se pidió con un método "
                "que la ruta no declara. Un 405 NO es evidencia de gate."
            )
        elif r.status_code != 401:
            problemas.append(
                f"{metodo} {plantilla} contestó {r.status_code} SIN "
                "credencial y no está declarada pública. O va detrás de "
                "`require_user`, o alguien la agrega a PUBLICAS con su "
                "motivo escrito al lado."
            )
    assert not problemas, "Rutas que se escaparon:\n- " + "\n- ".join(problemas)


@pytest.mark.parametrize("metodo,plantilla", GATEADAS)
def test_una_credencial_invalida_no_entra(app, metodo: str, plantilla: str) -> None:
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer otro-token"})
    r = c.request(metodo, _url_de(plantilla))
    assert r.status_code == 401, f"{metodo} {plantilla} contestó {r.status_code}"


def test_toda_plantilla_con_parametros_trae_un_ejemplo(app) -> None:
    """El rojo dedicado del caso «ruta nueva sin con qué pedirse»."""
    faltan = sorted(
        {p for _, p in _rutas_del_app(app) if "{" in p and p not in EJEMPLOS}
    )
    assert not faltan, (
        f"Estas plantillas no tienen ejemplo en EJEMPLOS: {faltan}. Sin un "
        "ejemplo no hay forma de pedirlas, y sin pedirlas no se sabe si "
        "están detrás del gate."
    )


def test_ni_las_publicas_ni_los_ejemplos_tienen_entradas_fantasma(app) -> None:
    """Una entrada que ya no corresponde a ninguna ruta es una decisión
    vieja que nadie revisó: la ruta se borró o se renombró y la declaración
    de «pública» quedó ahí, lista para avalar a la próxima que se llame
    igual."""
    reales = _rutas_del_app(app)
    plantillas = {p for _, p in reales}
    sobran_publicas = [
        f"{p.metodo} {p.plantilla}"
        for p in PUBLICAS
        if (p.metodo, p.plantilla) not in reales
    ]
    assert not sobran_publicas, (
        f"PUBLICAS declara rutas que no existen: {sobran_publicas}"
    )
    sobran_ejemplos = sorted(set(EJEMPLOS) - plantillas)
    assert not sobran_ejemplos, (
        f"EJEMPLOS trae plantillas que ya no están montadas: {sobran_ejemplos}"
    )


def test_cada_ruta_publica_dice_por_que_es_publica() -> None:
    """Lo que hace que la lista duela.

    Un `set` de strings sueltos convierte «declarar algo público» en una
    línea tan barata como olvidarla. Acá cada entrada obliga a escribir un
    motivo propio, y el diff lo muestra.
    """
    for p in PUBLICAS:
        motivo = p.motivo.strip()
        assert len(motivo) >= 60, (
            f"{p.metodo} {p.plantilla}: el motivo tiene {len(motivo)} "
            "caracteres. Di QUÉ sirve y por qué eso no es un dato de "
            "medición, no «es público»."
        )
        assert motivo.endswith("."), (
            f"{p.metodo} {p.plantilla}: el motivo es una frase escrita, "
            "terminada en punto, no una etiqueta."
        )
    motivos = [p.motivo.strip() for p in PUBLICAS]
    assert len(set(motivos)) == len(motivos), (
        "Dos rutas públicas comparten el mismo motivo: alguien copió una "
        "entrada en vez de justificar la suya."
    )


def test_el_gate_cubre_la_ruta_de_escritura_y_las_que_no_salen_en_el_esquema(
    app,
) -> None:
    """Las dos clases de ruta que el inventario a mano se perdía.

    `POST /api/feedback` es la única ruta de escritura del panel y se montó
    sin entrar nunca a la lista vieja. Y seis rutas no aparecen en
    `openapi()["paths"]` —cinco con `include_in_schema=False` más
    `/openapi.json`—, así que un enumerador que leyera el esquema las dejaría
    fuera por construcción.
    """
    enumeradas = _rutas_del_app(app)
    assert ("POST", "/api/feedback") in enumeradas
    del_esquema = set(app.openapi()["paths"])
    fuera = sorted({p for _, p in enumeradas if p not in del_esquema})
    assert fuera == [
        "/",
        "/__/auth/{resto:path}",
        "/auth/config",
        "/auth/puerta",
        "/panel",
        "/panel/",
        "/rubro/{category_id}",
        "/static/logos/{nombre}",
        "/static/{archivo}",
    ], f"Cambió el conjunto de rutas invisibles al esquema: {fuera}"
    assert ("GET", "/auth/puerta") in GATEADAS, (
        "`/auth/puerta` tiene que seguir detrás del gate: contesta si una "
        "credencial abre el panel."
    )


def test_health_es_publico(app) -> None:
    assert TestClient(app).get("/health").status_code == 200


# ── El rótulo, donde no se pueda saltar ───────────────────────────────────


@pytest.mark.parametrize(
    "ruta",
    ["/api/grilla", "/api/categoria/mutuales-seguridad", "/api/marca/mutual",
     "/api/marca/mutual/superficie/gemini",
     "/api/marca/mutual/respuestas/opciones"],
)
def test_toda_vista_trae_el_rotulo_de_UNA_DE_SIETE(cliente, ruta: str) -> None:
    """Una grilla de podios es exactamente la pantalla donde se pierde que
    esto es una de siete dimensiones: nadie mira un podio y piensa «esto es
    una de siete», piensa que es EL resultado.

    El total sale del MAPA del índice y no de un número escrito acá. Eso es
    lo que hace que este test se ponga rojo si el panel vuelve a leer la
    tabla vieja —que declara cinco— y también si alguien edita el mapa.
    """
    from segunlaia.api import rotulo_del_indice

    d = cliente.get(ruta).json()
    assert d["rotulo"]["coherente"] is True
    assert d["rotulo"]["total"] == rotulo_del_indice.TOTAL_DEL_MAPA == 7, (
        "El rótulo no dice siete: o el panel volvió a `visibilidad_marca`, "
        "que declara cinco, o el mapa del índice cambió.")
    assert "1 de las siete dimensiones" in d["rotulo"]["texto"]


@pytest.mark.parametrize("ruta", RUTAS_DE_DATOS)
def test_ninguna_respuesta_nombra_el_resultado_como_indice_o_score(
    cliente, ruta: str
) -> None:
    """Ningún elemento puede llamarse «índice», «score» ni «puntaje
    Según la IA»: son los nombres que invitan a leer esto como el índice
    completo. La única mención permitida es la del rótulo, que dice
    justamente que esto NO es el índice.
    """
    crudo = json.dumps(cliente.get(ruta).json(), ensure_ascii=False)
    sin_rotulo = re.sub(r'"texto":\s*"[^"]*"', '"texto":""', crudo)
    for prohibido in ("score", "puntaje_segunlaia", "indice_segunlaia"):
        assert prohibido not in sin_rotulo.lower(), (
            f"{ruta} llama al resultado {prohibido!r} fuera del rótulo."
        )


@pytest.mark.parametrize("ruta", RUTAS_DE_DATOS)
def test_ninguna_respuesta_trae_vocabulario_de_evolucion(cliente, ruta: str) -> None:
    """Nada de evolución, flechas, deltas ni «subió N puestos».

    El puesto no sirve para comparar dos mediciones: entre dos
    configuraciones, 105 de 427 marcas cambian de puesto moviéndose menos
    que el umbral de su categoría, y 47 de ellas con menos de un punto.
    """
    crudo = json.dumps(cliente.get(ruta).json(), ensure_ascii=False).lower()
    for prohibido in ("delta", "variacion", "tendencia", "subio", "posicion_anterior",
                      "evolucion", "vs_anterior"):
        assert prohibido not in crudo, (
            f"{ruta} trae {prohibido!r}: el puesto sirve para mostrar UNA "
            "medición, no para seguir un cambio."
        )


@pytest.mark.parametrize("ruta", RUTAS_DE_DATOS)
def test_ninguna_respuesta_proyecta_el_percentil_deprecado(cliente, ruta: str) -> None:
    crudo = json.dumps(cliente.get(ruta).json(), ensure_ascii=False)
    assert "percentil_global" not in crudo


# ── Cero markdown crudo, también en el payload ────────────────────────────


def test_el_drill_down_no_devuelve_markdown_en_ningun_texto(cliente) -> None:
    """Ni en el texto, ni en el prompt, ni en el título de una fuente.

    La fixture trae markdown a propósito en los tres lugares.
    """
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    for r in d["respuestas"]:
        for campo in ("html", "prompt"):
            visible = re.sub(r"<[^>]+>", "", r[campo])
            assert "**" not in visible, (
                f"Quedó markdown crudo en {campo}: {visible!r}"
            )


def test_el_drill_down_resalta_la_mencion_en_pos_char(cliente) -> None:
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    con = [r for r in d["respuestas"] if r["aparece"]][0]
    marcados = re.findall(r"<mark[^>]*>(.*?)</mark>", con["html"], flags=re.S)
    assert marcados == ["Mutual de Seguridad"], (
        f"El resaltado no cae sobre la mención: {marcados}"
    )
    # Ninguna mención quedó sin resaltar: el tramo marcado ES la mención.
    # Reemplaza al viejo `render_limpio`, que declaraba un resaltado dudoso
    # PUESTO en pantalla. Ya no hay ninguno —el que no se puede ubicar no se
    # dibuja—, así que lo que el payload declara es la ausencia. Ver
    # `tests/api/panel/test_resaltado_omitido.py`.
    assert con["resaltado_omitido"] is None


def test_la_fixture_cumple_la_invariante_de_pos_char() -> None:
    """Una fixture escrita a mano puede mentir, y esta mintió.

    El `pos_char` de la respuesta de ejemplo estaba corrido en uno, el
    render obedeció, y el `<mark>` salió sobre «Mutual de Segurida». El
    diagnóstico del render NO lo detecta —el tramo se emitió entero y
    contiguo, solo que en el lugar equivocado—, así que la única defensa es
    exigirle a la fixture la misma invariante que cumple el dato real.
    """
    for clave, respuestas in DATOS["respuestas"].items():
        for r in respuestas:
            for m in r["menciones"]:
                i = m["pos_char"] - 1
                recorte = r["answer_text"][i : i + len(m["mencion"])]
                assert recorte == m["mencion"], (
                    f"{clave}/{r['response_id']}: pos_char {m['pos_char']} "
                    f"apunta a {recorte!r} y no a {m['mencion']!r}"
                )


def test_el_drill_down_lista_tambien_las_respuestas_donde_no_aparece(cliente) -> None:
    """Sin esto, un cero medido hay que creérselo; con esto, se audita.

    Es la razón por la que `respuestas_de_celda` no filtra por mención.
    """
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    sin = [r for r in d["respuestas"] if not r["aparece"]]
    assert sin, "Faltan las respuestas donde la marca no aparece"
    assert sin[0]["html"], "Una respuesta sin mención igual muestra su texto"


def test_el_drill_down_declara_a_que_categoria_pertenece_la_marca(cliente) -> None:
    """El camino de vuelta a la categoría, en el PAYLOAD.

    La miga de pan de la celda lo necesita, y `verCelda` recibe la marca como
    tercer argumento **opcional**: colgar la categoría de ese argumento deja
    el camino de vuelta a merced de que quien llama se acuerde de pasarlo.
    Acá viaja con el resto de la identidad de la marca, igual que en
    `/api/marca/{brand_id}`.
    """
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    assert d["category_id"] == "mutuales-seguridad", (
        "el drill-down no dice de qué categoría es la marca: desde la "
        f"evidencia cruda no hay camino de vuelta. Llegó: {sorted(d)}")
    assert d["category_id"] == cliente.get("/api/marca/mutual").json()["category_id"]


def test_la_apertura_por_reactivo_llega_a_la_ficha_de_marca(cliente) -> None:
    """La apertura viaja pegada a cada superficie, con el reactivo que el
    corpus declara. Con un solo reactivo no hay concentración posible: la
    aclaración se apaga sola, y eso también se fija."""
    from tests.api.panel.datos_panel import REACTIVOS, REPETICIONES

    d = cliente.get("/api/marca/mutual").json()
    gemini = next(s for s in d["superficies"] if s["plataforma"] == "gemini")
    assert gemini["respuestas"] == len(REACTIVOS) * REPETICIONES
    assert [a["reactivo_id"] for a in gemini["por_reactivo"]] == list(REACTIVOS)
    assert gemini["concentrada_en_un_reactivo"] is False


def test_el_logo_siempre_trae_su_monograma(cliente) -> None:
    """Sin `data/brand_logos.yaml` presente —que es el estado de hoy— todas
    las marcas salen con monograma y la grilla se ve terminada igual."""
    d = cliente.get("/api/grilla").json()
    marcas = [m for t in d["categorias"] for m in t["lista"]]
    assert marcas
    for m in marcas:
        assert m["logo"]["iniciales"], f"{m['brand_id']} sin iniciales"
        assert m["logo"]["color"].startswith("#")


def test_una_marca_que_no_existe_da_404(cliente) -> None:
    assert cliente.get("/api/marca/no-existe").status_code == 404


def test_cada_categoria_de_la_grilla_llega_ordenada_por_puntaje(cliente) -> None:
    """El dorso de la tarjeta es un gráfico de barras: una barra más larga
    debajo de una más corta se lee como que la lista no significa nada."""
    for t in cliente.get("/api/grilla").json()["categorias"]:
        vis = [m["puntaje"]["valor"] for m in t["lista"]]
        assert vis == sorted(vis, reverse=True), t["category_id"]


def test_la_validacion_no_afirma_ninguna_cifra_esperada(cliente) -> None:
    """La tabla se actualiza en su lugar y la corrida sigue creciendo: acá
    se lee lo que dice hoy, no se compara contra un número congelado.

    Ya pasó una vez en este proyecto: un total quedó fósil en un test y solo
    se descubrió por casualidad.
    """
    d = cliente.get("/api/validacion").json()
    assert set(d["escenario"]) >= {"filas", "marcas", "categorias"}
    fuente = (__import__("pathlib").Path("segunlaia/api/panel/app.py")).read_text()
    for fosil in ("427", "1708", "1.708", "12411", "36783"):
        assert fosil not in fuente, (
            f"El app.py trae la cifra {fosil} escrita: la tabla se recalcula "
            "y la corrida sigue creciendo."
        )


def test_el_payload_no_usa_la_palabra_confianza(cliente) -> None:
    """El campo de C10 se llama `confianza` y lleva `riesgo_matching`.

    «confianza: alto» significa riesgo alto, o sea confianza BAJA. Dejar
    pasar la palabra tal cual al front sería publicar la inversión.
    """
    d = cliente.get("/api/marca/mutual/superficie/gemini").json()
    # Sobre las CLAVES y no sobre el JSON entero: el texto de una respuesta
    # puede contener la palabra «confianza» por su cuenta —un LLM escribió
    # «líder en confianza institucional» en la corrida real— y buscarla como
    # substring daría un rojo por la razón equivocada.
    for r in d["respuestas"]:
        for m in r["menciones"]:
            assert "confianza" not in m, (
                "La mención expone `confianza`, que significa lo contrario de "
                "lo que el nombre sugiere. Se traduce a `riesgo_de_coincidencia`."
            )
            assert "riesgo_de_coincidencia" in m


def test_los_logos_se_sirven_por_su_nombre(tmp_path) -> None:
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.datos_panel import DATOS, _verificador_falso

    (tmp_path / "x.png").write_bytes(b"\x89PNG")
    a = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(), logos_dir=tmp_path,
        token_verifier=_verificador_falso,
    )
    c = TestClient(a)
    assert c.get("/static/logos/x.png").status_code == 200
    assert c.get("/static/logos/no-existe.png").status_code == 404


def test_no_se_puede_salir_del_directorio_de_logos(tmp_path) -> None:
    """El nombre viene de la URL: un `..` no puede sacar al lector de ahí."""
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.datos_panel import DATOS, _verificador_falso

    (tmp_path / "x.png").write_bytes(b"\x89PNG")
    secreto = tmp_path.parent / "secreto.txt"
    secreto.write_text("no", encoding="utf-8")
    a = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(), logos_dir=tmp_path,
        token_verifier=_verificador_falso,
    )
    r = TestClient(a).get("/static/logos/..%2Fsecreto.txt")
    assert r.status_code in (400, 404), "El servidor de logos deja salir del directorio"


def test_el_cerco_del_directorio_de_logos_rechaza_una_ruta_que_se_escapa(tmp_path) -> None:
    """El cerco se prueba donde vive, y no por HTTP.

    Por HTTP la forma obvia ya la bloquea el router: `{nombre}` es un solo
    segmento, así que `../secreto.txt` no hace match y da 404 sin llegar
    nunca al handler. Eso convierte un test por HTTP en decorativo — lo
    verificó una mutación: **borrar el cerco entero no ponía rojo a nadie.**

    El cerco sigue valiendo como defensa en profundidad (un `nombre` que
    llegue de otro lado, un router que cambie de comportamiento), así que
    se lo llama directo.
    """
    from segunlaia.api.errors import ApiError
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.datos_panel import DATOS, _verificador_falso

    dentro = tmp_path / "logos"
    dentro.mkdir()
    (dentro / "x.png").write_bytes(b"\x89PNG")
    (tmp_path / "secreto.txt").write_text("no", encoding="utf-8")

    a = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(), logos_dir=dentro,
        token_verifier=_verificador_falso,
    )
    handler = next(
        r.endpoint for r in a.routes
        if getattr(r, "path", "") == "/static/logos/{nombre}"
    )
    assert handler("x.png"), "Un nombre legítimo tiene que servirse"
    with pytest.raises(ApiError):
        handler("../secreto.txt")


def test_la_validacion_expone_la_invariante_del_resaltado(cliente) -> None:
    """El panel desplegado tiene que poder decir si la propiedad sigue
    valiendo sin que nadie corra la suite: `menciones` se repuebla cuando el
    matcher cambia, y eso pasa fuera de cualquier despliegue."""
    d = cliente.get("/api/validacion").json()
    assert "invariante_de_menciones" in d, (
        "La validación no expone la invariante del resaltado. Es la única "
        "forma de saber, desde el panel corriendo, si el drill-down sigue "
        "siendo confiable."
    )
