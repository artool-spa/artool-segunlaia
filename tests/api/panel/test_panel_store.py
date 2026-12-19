"""El acceso a datos del panel: predicados, costo y forma de la respuesta.

Los tests **no tocan BigQuery**. Usan un cliente falso que captura el SQL y
los parámetros, porque lo que hay que defender acá es el TEXTO de la
consulta: que el predicado obligatorio de C11 esté, que no haya `SELECT *`,
y que no se proyecte una columna deprecada.

La forma del resultado se verifica contra `PanelStoreEstatico`, que
implementa el mismo protocolo en memoria.
"""
from __future__ import annotations

import re

import pytest

from segunlaia.api.panel import store as st
from segunlaia.api.panel.store import resumir_invariante
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico


class ClienteFalso:
    """Captura el SQL en vez de ejecutarlo. Stubea lo más afuera posible:
    la frontera con BigQuery, no el módulo que arma la consulta."""

    def __init__(self) -> None:
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        # Una fila vacía y no una lista vacía: `validar_escenario` devuelve
        # siempre exactamente una fila (es un agregado sin GROUP BY), y un
        # falso que devolviera cero inventaría un caso que BigQuery no
        # produce. Estos tests miran el SQL, no el contenido.
        return [{}]


def _todas_las_consultas() -> list[tuple[str, str, dict]]:
    """Ejecuta TODOS los métodos que consultan y devuelve sus SQL.

    Recorrer los métodos en vez de listar SQL a mano es deliberado: un
    método nuevo que se olvide del predicado entra solo a esta batería.
    """
    c = ClienteFalso()
    s = BigQueryPanelStore(c)
    s.ranking()
    s.ranking("banca")
    s.categorias()
    s.marca("bci")
    s.superficies("bci", "banca")
    s.validar_escenario()
    s.apertura_por_reactivo("bci", "banca")
    s.respuestas_de_celda("bci", "chatgpt", "banca")
    metodos = [
        "ranking", "ranking(cat)", "categorias", "marca", "superficies",
        "validar_escenario", "apertura_por_reactivo", "respuestas_de_celda",
    ]
    return [(m, sql, par) for m, (sql, par) in zip(metodos, c.consultas)]


CONSULTAS = _todas_las_consultas()
IDS = [m for m, _s, _p in CONSULTAS]


@pytest.mark.parametrize("nombre,sql,params", CONSULTAS, ids=IDS)
def test_toda_consulta_a_c11_lleva_el_predicado_obligatorio(
    nombre: str, sql: str, params: dict
) -> None:
    """La identidad ENTERA del cálculo va en toda consulta a C11.

    No alcanza con de dónde salieron los datos (`run_id`,
    `matcher_version`, `escenario_pesos`): hace falta también con qué
    cuentas (`formula_version`, `confianza_umbral`) y de qué dimensión
    (`dimension`). Los escenarios de pesos por las dimensiones calculadas
    están materializados a propósito, y quien no filtra ve cada marca muchas
    veces.

    **`dimension` es además lo que separa a un store de otro.** La vista
    pública trae Visibilidad, Confiabilidad y Recomendación espontánea, y
    cada una se sirve en su propio store. Confiar en que la vista filtra lo
    que cada store debe mostrar sería el error que la vista vino a evitar,
    un piso más arriba.

    **`formula_version` y `confianza_umbral` cierran un defecto LATENTE.**
    Hoy hay una sola fórmula por (dimensión, escenario), así que sin ellos la
    consulta ya devuelve una fila por marca y nada se ve. El día que convivan
    dos, devuelve dos: el podio dibuja una marca repetida, o una de dos
    cálculos elegida por el planificador. Ningún test de fixture lo vería —
    por eso la cardinalidad se mide además contra el dato vivo.
    """
    if st.TABLA_DIMENSION not in sql:
        pytest.skip("no consulta C11")
    for clave in ("run_id", "matcher_version", "escenario_pesos", "dimension",
                  "formula_version", "confianza_umbral"):
        assert f"@{clave}" in sql, (
            f"{nombre}: la consulta toca C11 sin filtrar por {clave}. "
            "Las combinaciones vivas —escenarios de pesos por dimensiones "
            "calculadas— conviven en la tabla: sin el predicado completo, "
            "cada marca aparece varias veces."
        )
        assert clave in params


@pytest.mark.parametrize("nombre,sql,params", CONSULTAS, ids=IDS)
def test_ninguna_consulta_usa_select_estrella(
    nombre: str, sql: str, params: dict
) -> None:
    """Regla de costo: `raw_responses` pesa ~1,6 GB y `answer_text` es el
    grueso. Cada consulta proyecta lo que necesita y nada más."""
    assert not re.search(r"SELECT\s+\*", sql, re.I), (
        f"{nombre}: `SELECT *` sobre tablas de este tamaño escanea columnas "
        "que nadie va a mirar, y `raw_item` no se proyecta nunca."
    )


@pytest.mark.parametrize("nombre,sql,params", CONSULTAS, ids=IDS)
def test_ninguna_consulta_proyecta_el_percentil_deprecado(
    nombre: str, sql: str, params: dict
) -> None:
    """`percentil_global` es un alias DEPRECADO de `percentil_en_categoria`
    y se elimina el 2026-10-16. El nombre viejo además es falso: el
    percentil es dentro de la categoría, no del universo de 427."""
    assert "percentil_global" not in sql, (
        f"{nombre}: proyecta `percentil_global`, que se elimina el "
        "2026-10-16. Usar `percentil_en_categoria`."
    )


def test_solo_el_drill_down_proyecta_el_texto_de_las_respuestas() -> None:
    """`answer_text` es la columna cara. No puede haber un camino que la
    escanee sin acotar a una marca y una superficie."""
    con_texto = [n for n, sql, _p in CONSULTAS if "answer_text" in sql]
    assert con_texto == ["respuestas_de_celda"], (
        f"Estos métodos proyectan `answer_text`: {con_texto}. Solo el "
        "drill-down puede, y exigiendo marca y superficie."
    )


def test_el_drill_down_exige_marca_y_superficie() -> None:
    sql = dict((n, s) for n, s, _p in CONSULTAS)["respuestas_de_celda"]
    assert "@brand_id" in sql and "@plataforma" in sql


def test_la_validacion_es_por_escenario_y_no_global() -> None:
    """El chequeo que parece cubrir y no cubre.

    `COUNT(DISTINCT brand_id) = 427` sobre la tabla ENTERA sigue dando 427
    aunque un escenario esté a medio poblar, porque las marcas se repiten
    entre escenarios. Si la validación no lleva el predicado, pasa por
    casualidad y no por corrección.
    """
    sql = dict((n, s) for n, s, _p in CONSULTAS)["validar_escenario"]
    assert "COUNT(DISTINCT brand_id)" in sql
    assert "@escenario_pesos" in sql, (
        "La validación cuenta marcas sin filtrar escenario: daría 427 "
        "aunque este escenario estuviera incompleto."
    )


def test_el_ranking_ordena_por_puntaje_y_no_por_puesto_ni_percentil() -> None:
    """El puesto sirve para mostrar UNA medición, jamás para seguir un
    cambio; y el percentil responde otra pregunta («cuánto de tu categoría
    le ganaste»). El orden de la portada es por cuánto te nombran."""
    sql = dict((n, s) for n, s, _p in CONSULTAS)["ranking"]
    orden = sql[sql.index("ORDER BY"):]
    assert "puntaje DESC" in orden
    assert "posicion_categoria" not in orden and "percentil" not in orden


def test_el_drill_down_pide_LOS_REACTIVOS_QUE_DECLARA_LA_FORMULA() -> None:
    """El corpus no se escribe acá: se le pregunta a `scoring`.

    Era `("1.1", "1.3")` a mano, y ese par juntaba D1 Visibilidad (1.1) con
    D2 Confiabilidad (1.3) bajo un rótulo que decía «Visibilidad». El
    drill-down mostraba entonces respuestas de una pregunta que no alimenta
    la cifra que la pantalla explica.

    Se compara contra el mapa del índice (`scoring/dimensiones.py`), que
    cruza sus reactivos contra `data/reactivos.alpha.yaml`. Dos fuentes para
    el corpus —el YAML y una tupla copiada— son dos que se arreglan de a una.
    """
    from segunlaia.scoring import dimensiones

    _n, _sql, par = [c for c in CONSULTAS if c[0] == "respuestas_de_celda"][0]
    esperados = list(dimensiones.por_clave(st.DIMENSION).reactivos)
    assert sorted(par["reactivos"]) == sorted(esperados)
    assert "1.3" not in par["reactivos"], (
        "1.3 volvió al corpus del drill-down: alimenta D2 Confiabilidad, no "
        "D1 Visibilidad, y el mapa cerrado del índice las separa.")


def test_el_formula_version_que_viaja_al_WHERE_es_EL_DEL_PIN() -> None:
    """La huella de fórmula sale de `FORMULA_VERSION`, no de scoring.

    Los pines están en `test_pin_de_formula.py`; acá se comprueba el
    transporte: lo que llega al parámetro de la consulta es el pin.
    """
    _n, _sql, par = CONSULTAS[0]
    assert par["formula_version"] == st.FORMULA_VERSION[st.DIMENSION]


# ── La forma del resultado, contra el store en memoria ────────────────────

DATOS = {
    "puntajes": [
        {"brand_id": "a", "nombre": "Alfa", "category_id": "x", "categoria_marcas": 3,
         "puntaje": 80.0, "presencia": 100.0, "prominencia": 80.0,
         "posicion_categoria": 1, "empatada_con": [], "umbral_empate_categoria": 5.0,
         "percentil_en_categoria": 83.3, "respuestas": 18, "sensibilidad_pesos": 1.0,
         "sensibilidad_alta": False, "dimension": "visibilidad",
         "dimensiones_del_indice": 7},
        {"brand_id": "b", "nombre": "Beta", "category_id": "x", "categoria_marcas": 3,
         "puntaje": 0.0, "presencia": 0.0, "prominencia": None,
         "posicion_categoria": 3, "empatada_con": [], "umbral_empate_categoria": 5.0,
         "percentil_en_categoria": 16.7, "respuestas": 18, "sensibilidad_pesos": 12.0,
         "sensibilidad_alta": True, "dimension": "visibilidad",
         "dimensiones_del_indice": 7},
    ],
}


def test_el_store_estatico_ordena_igual_que_el_de_bigquery() -> None:
    s = PanelStoreEstatico(DATOS)
    assert [f["brand_id"] for f in s.ranking()] == ["a", "b"]


def test_la_categoria_declara_cuantas_marcas_estan_en_cero() -> None:
    """Un `puntaje = 0` es un cero MEDIDO sobre las respuestas de su
    categoría, no un hueco. Se cuenta aparte para poder dibujarlo
    distinto."""
    c = PanelStoreEstatico(DATOS).categorias()[0]
    assert c["marcas_en_cero"] == 1
    assert "marcas_sensibles" not in c and "umbral_empate_categoria" not in c


def test_ningun_archivo_de_esta_suite_colisiona_de_nombre_con_otro() -> None:
    """Dos tests con el mismo basename rompen la COLECCIÓN de la suite entera.

    Sin `__init__.py` en el árbol de tests, pytest nombra los módulos por su
    basename, y dos `test_store.py` en directorios distintos dan
    `import file mismatch`: no falla un test, falla el `collect` y **no corre
    nada**. Pasó de verdad acá — este archivo se llamaba `test_store.py` y
    colisionaba con otro del mismo nombre.

    Es peor que un rojo: un rojo deja ver los otros 1.300 verdes, y esto
    deja la suite sin señal para los tres frentes que comparten el worktree.
    Aislado el archivo pasaba, así que solo se ve corriendo la suite entera.
    """
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[3]
    mios = {p.name for p in (raiz / "tests/api/panel").glob("test_*.py")}
    ajenos = [
        p for p in raiz.glob("tests/**/test_*.py")
        if p.name in mios and p.parent.name != "panel"
    ]
    assert not ajenos, (
        "Estos archivos comparten basename con los de esta suite y rompen la "
        f"colección completa: {[str(p) for p in ajenos]}. Renombrar los de "
        "`tests/api/panel/`, que son los nuestros."
    )



# ── El empaquetado ────────────────────────────────────────────────────────


def _dockerfile(con_comentarios: bool = False) -> str:
    """El Dockerfile, por defecto SIN comentarios."""
    from pathlib import Path

    texto = (Path(__file__).resolve().parents[3] / "despliegue/Dockerfile.panel").read_text()
    if con_comentarios:
        return texto
    return "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))


def test_la_imagen_arranca_el_modulo_del_producto() -> None:
    """El servicio arranca el módulo del panel y ningún otro."""
    d = _dockerfile()
    assert 'ENTRYPOINT ["python", "-m", "segunlaia.api.panel"]' in d


def test_la_imagen_trae_los_logos_y_el_front() -> None:
    """Los dos modos de falla que NO se notan mirando la pantalla.

    Sin el front, el panel arranca y sirve una cáscara vacía. Sin los
    logos, sirve un monograma por marca — que es exactamente lo que se ve cuando
    todo está bien y el dominio de logos todavía no entregó. Los dos tienen
    un fallback que funciona, así que ninguno se ve como un error: por eso
    se comprueban en el build.
    """
    d = _dockerfile()
    assert "COPY assets/ ./assets/" in d, (
        "Los logos viven fuera de `segunlaia/`, así que necesitan su propio COPY."
    )
    for comprobacion in ("test -d assets/logos", "test -f data/brand_logos.yaml",
                         "test -f segunlaia/api/panel/static/index.html"):
        assert comprobacion in d, f"El build no verifica: {comprobacion}"


# ── El resumen de la invariante, sin BigQuery ─────────────────────────────
# Casos que la tabla real no produce, y que son justamente los peligrosos.

BUENA = {
    "menciones": 12000,
    "con_sintaxis_de_markdown": 0,
    "offset_que_no_apunta_a_la_mencion": 0,
    # Los totales viajan MEDIDOS al lado de los detectados: hay un control
    # por cada carácter del alfabeto, y el resumen exige que estén los
    # TODOS. El 11 no es una cifra viva ni una afirmación sobre la corrida —
    # es la forma de la fila que devuelve la consulta.
    "controles_markdown": 11,
    "control_markdown_detectado": 11,
    "controles_offset": 1,
    "control_offset_detectado": 1,
}


def test_una_medicion_limpia_concluye_que_la_invariante_se_cumple() -> None:
    assert resumir_invariante(BUENA) is True


def test_una_tabla_vacia_NO_concluye_que_la_invariante_se_cumple() -> None:
    """Con cero menciones, los dos ceros se cumplen por vacuidad.

    Es «no pude mirar» disfrazado de «no pasó nada», y es el caso que va a
    aparecer si alguien apunta el panel a una corrida sin menciones.
    """
    assert resumir_invariante(dict(BUENA, menciones=0)) is False


def test_un_detector_roto_NO_concluye_que_la_invariante_se_cumple() -> None:
    """Si el control no se detecta, el detector no funciona y los ceros de
    las menciones reales no significan nada."""
    assert resumir_invariante(dict(BUENA, control_markdown_detectado=0)) is False
    assert resumir_invariante(dict(BUENA, control_offset_detectado=0)) is False


def test_UN_control_apagado_entre_varios_tampoco_se_da_por_bueno() -> None:
    """«Al menos un control detectado» no alcanza, y esa es LA lección.

    Hay un control por cada carácter del alfabeto. Si el predicado pierde un
    carácter, se apaga **un** control y los otros diez siguen encendidos:
    con un criterio de «alguno», la medición se declararía válida sobre un
    detector que ya no ve una clase entera de menciones.

    Es exactamente lo que pasó: los controles funcionaban —detectaban lo que
    sabían detectar— mientras al alfabeto le faltaba la barra invertida y el
    guardia reportaba 0 sobre 12 menciones reales de `desc-gpt-6-luna-v1`.
    """
    casi = dict(BUENA, control_markdown_detectado=BUENA["controles_markdown"] - 1)
    assert resumir_invariante(casi) is False, (
        "Se dio por buena una medición en la que un control no se detectó. "
        "Ese control es el único que vigila su carácter del alfabeto."
    )
    assert resumir_invariante(dict(BUENA, control_offset_detectado=0)) is False


def test_sin_el_TOTAL_de_controles_la_medicion_no_se_da_por_buena() -> None:
    """Sin saber cuántos controles se pusieron, «detectado» no se puede leer.

    Un `control_markdown_detectado = 1` significa «funciona» si había un
    control y «se apagaron diez» si había once. La consulta manda el total
    junto al detectado justamente para que no haya que adivinarlo, y un
    total ausente es «no se midió», no «se midió y dio bien».
    """
    sin_total = {k: v for k, v in BUENA.items() if k != "controles_markdown"}
    assert resumir_invariante(sin_total) is False
    sin_total_offset = {k: v for k, v in BUENA.items() if k != "controles_offset"}
    assert resumir_invariante(sin_total_offset) is False


def test_una_medicion_SIN_controles_puestos_no_se_da_por_buena() -> None:
    """Cero controles puestos y cero detectados no es una medición válida.

    `0 == 0` es verdadero y se leería como «todos detectados». El caso llega
    solo si alguien vacía la lista de controles, y ahí el cero de menciones
    con markdown vuelve a tener dos causas indistinguibles.
    """
    vacia = dict(BUENA, controles_markdown=0, control_markdown_detectado=0)
    assert resumir_invariante(vacia) is False


def test_UN_offset_corrido_tumba_el_veredicto() -> None:
    """**La mitad que NO se tocó, fijada acá y no heredada de otro test.**

    Es la única propiedad del dato que el veredicto todavía afirma, así que
    es la que tiene que tener un test propio: una aserción que viaja de
    arrimada dentro de otro caso se muere con ese caso. Al sacar del
    veredicto la condición del markdown, el test que cubría las dos
    violaciones juntas se quedaba con la mitad del contenido y nadie lo
    habría notado — lo que quedaba seguía verde.

    Con UNA sola mención corrida alcanza: el predicado es «cero», no «pocas».
    Un `<mark>` corrido señala el texto equivocado, que es peor que no
    señalar nada, y el panel no puede publicar un verde sobre eso.
    """
    assert resumir_invariante(dict(BUENA, offset_que_no_apunta_a_la_mencion=1)) is False, (
        "Una mención cuyo `pos_char` NO apunta a su propio texto y el "
        "veredicto igual concluye que cada offset apunta a su mención. Eso es "
        "lo único que este veredicto afirma: si no lo afirma, no afirma nada."
    )
    muchas = dict(BUENA, offset_que_no_apunta_a_la_mencion=BUENA["menciones"])
    assert resumir_invariante(muchas) is False


def test_el_markdown_en_las_menciones_YA_NO_tumba_el_veredicto() -> None:
    """La decisión, fijada: `con_sintaxis_de_markdown` salió del veredicto.

    No es una laxitud que se coló: es lo contrario de heredar un rojo
    perpetuo. Esa condición era un **proxy** de que el render pudiera emitir
    cada mención de una pieza, y esa protección hoy vive MEDIDA en
    `test_invariante_viva.py::test_el_render_emite_cada_mencion_viva_de_una_pieza`,
    que pasa las menciones vivas por el renderer de verdad. La propiedad del
    dato dejó de cumplirse en `alias-v3` y no va a volver: dejarla habría
    hecho que el panel publicara un veredicto negativo para siempre por algo
    que ya no implica nada sobre si lo que se ve es correcto.

    Este test existe para que el día que alguien la vuelva a poner tenga que
    venir a borrarlo, y leer por qué salió.
    """
    assert resumir_invariante(dict(BUENA, con_sintaxis_de_markdown=326)) is True, (
        "Volvió al veredicto una propiedad del dato que no se va a volver a "
        "cumplir. El panel quedaría publicando un rojo perpetuo."
    )
    # Y la cifra SIGUE MEDIDA: lo que salió es su peso en el veredicto, no
    # la medición. Que siga viajando es lo que permite publicarla como
    # número sin que dictamine.
    assert "con_sintaxis_de_markdown" in BUENA


def test_una_medicion_incompleta_no_se_da_por_buena() -> None:
    """Si falta una clave, la conclusión es «no» y no «sí por omisión»."""
    assert resumir_invariante({}) is False


def test_una_clave_que_FALTA_no_cuenta_como_cero() -> None:
    """Un campo ausente es «no se midió», no «se midió y dio cero».

    El caso: la consulta cambia y deja de devolver una de las columnas. Con
    el default optimista, `resumir_invariante` concluiría que la invariante
    se cumple **a partir de una medición que no existe** — y lo diría con la
    misma cara que cuando sí la midió.

    Lo destapó una mutación: cambiar el default de -1 a 0 sobrevivía, porque
    el único test de medición incompleta pasaba un diccionario vacío y ahí
    fallaba antes por `menciones`.
    """
    sin_offset = {
        k: v for k, v in BUENA.items() if k != "offset_que_no_apunta_a_la_mencion"
    }
    assert resumir_invariante(sin_offset) is False, (
        "Faltaba la medición del offset y aun así concluyó que cada offset "
        "apunta a su mención."
    )
    sin_detectado = {
        k: v for k, v in BUENA.items() if k != "control_offset_detectado"
    }
    assert resumir_invariante(sin_detectado) is False


def test_el_crudo_solo_se_lee_de_ai_mode_con_tarjetas_y_de_la_corrida() -> None:
    """`raw_item` es la columna más cara de `raw_responses`. La única
    consulta que la proyecta (`crudos_de_tarjetas`, para los encabezados de
    las tarjetas de lugar) se acota a la corrida, a Google AI Mode y a las
    respuestas que traen tarjetas; ninguna consulta por pantalla la toca."""
    assert not [n for n, sql, _p in CONSULTAS if "raw_item" in sql]
    c = ClienteFalso()
    BigQueryPanelStore(c).crudos_de_tarjetas()
    (sql, params), = c.consultas
    assert "raw_item" in sql
    assert "@run_id" in sql and params["run_id"] == st.RUN_ID
    assert "platform = @plataforma" in sql
    assert params["plataforma"] == "google_ai_mode"
    assert "STRPOS(answer_text, @marca_de_tarjeta) > 0" in sql
    assert params["marca_de_tarjeta"] == "[Cómo llegar]("
