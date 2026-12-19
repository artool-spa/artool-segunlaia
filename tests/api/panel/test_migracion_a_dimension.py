"""La migración del panel a las tablas de dimensión, criterio por criterio.

El panel mostraba un número rotulado **«Visibilidad» que no era Visibilidad**:
se calculaba sobre los reactivos 1.1 **y** 1.3, y el mapa cerrado del índice
los separa en D1 Visibilidad (1.1) y D2 Confiabilidad (1.3). El rótulo decía
además «1 de las **cinco** dimensiones» cuando son siete.

Lo que este archivo fija es lo que se puede comprobar **sin BigQuery**: la
forma de la consulta, el rótulo, la frase del corpus y la frontera con
`scoring`. Lo que solo el dato puede contestar —que los líderes nuevos de
verdad aparecen, que D2 no se cuela, y que el join no multiplica filas— vive
en `test_dimension_viva.py`, porque ninguna fixture puede verlo: una fixture
dice lo que yo escribí en ella.

**Los seis criterios, y dónde se comprueba cada uno:**

| # | Criterio | Dónde |
| :- | :- | :- |
| 1 | Los 17 líderes nuevos aparecen | `test_dimension_viva` |
| 2 | El rótulo dice siete **y** el puntaje sale de la tabla nueva | acá |
| 3 | Sin tocar `rotulo_del_indice.py` | acá |
| 4 | El rótulo vuelve a enumerar las otras seis | acá y `test_vistas` |
| 5 | D2 no aparece en ninguna pantalla | `test_dimension_viva` |
| 6 | La frase del corpus cuadra | acá y `test_vistas` |
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from segunlaia.api import rotulo_del_indice
from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas
from segunlaia.scoring import dimensiones as mapa
from tests.api.panel.datos_panel import app, cliente, store  # noqa: F401

RAIZ = Path(__file__).resolve().parents[3]


class ClienteFalso:
    """Captura el SQL en vez de ejecutarlo. Igual que en `test_panel_store`:
    lo que hay que defender es el TEXTO de la consulta."""

    def __init__(self) -> None:
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]


def _sql_de_todas_las_consultas() -> list[tuple[str, str]]:
    c = ClienteFalso()
    s = st.BigQueryPanelStore(c)
    s.ranking()
    s.ranking("banca")
    s.categorias()
    s.marca("bci")
    s.superficies("bci", "banca")
    s.validar_escenario()
    s.apertura_por_reactivo("bci", "banca")
    s.respuestas_de_celda("bci", "chatgpt", "banca")
    nombres = ["ranking", "ranking(cat)", "categorias", "marca", "superficies",
               "validar_escenario", "apertura_por_reactivo",
               "respuestas_de_celda"]
    return list(zip(nombres, [sql for sql, _p in c.consultas]))


SQL = _sql_de_todas_las_consultas()


# ── 2 · El puntaje sale de la tabla NUEVA ─────────────────────────────────


@pytest.mark.parametrize("nombre,sql", SQL, ids=[n for n, _ in SQL])
def test_ninguna_consulta_del_panel_toca_LA_TABLA_VIEJA(nombre: str, sql: str) -> None:
    """**El estado a medias es el más convincente de todos.**

    Un panel que dice «siete» con el puntaje saliendo todavía de
    `visibilidad_marca` se ve perfecto: el rótulo está bien, el podio se
    dibuja, nadie nota nada. Y el número sigue siendo el que mezcla D1 con
    D2.

    Por eso el nombre de la tabla vieja se prohíbe por su nombre propio, en
    TODAS las consultas, en vez de comprobar solo que la nueva aparezca:
    las dos cosas pueden ser ciertas a la vez en una consulta que lea las dos.
    """
    assert "visibilidad_marca" not in sql, (
        f"{nombre} sigue leyendo `visibilidad_marca`. Esa tabla calcula el "
        "puntaje sobre 1.1 y 1.3 juntos —D1 Visibilidad y D2 Confiabilidad— "
        "bajo un rótulo que dice «Visibilidad».")


@pytest.mark.parametrize("nombre,sql", SQL, ids=[n for n, _ in SQL])
def test_ninguna_consulta_proyecta_una_columna_llamada_visibilidad(
    nombre: str, sql: str
) -> None:
    """La columna se llama `puntaje`: la tabla es comparable entre
    dimensiones y `dimension` dice de cuál. Un `visibilidad` ahí sería un
    nombre que miente en la mitad de las filas."""
    assert not re.search(r"\bvisibilidad\b", sql), (
        f"{nombre} proyecta o filtra por `visibilidad`, que no es una columna "
        "de `dimension_marca`.")


def test_el_puntaje_del_payload_sale_de_la_columna_puntaje(cliente) -> None:
    """De punta a punta: lo que el front dibuja viene de `puntaje`."""
    d = cliente.get("/api/marca/mutual").json()
    assert "puntaje" in d and "visibilidad" not in d
    assert d["puntaje"]["valor"] is not None
    grilla = cliente.get("/api/grilla").json()
    for t in grilla["categorias"]:
        for m in t["lista"]:
            assert "puntaje" in m and "visibilidad" not in m, m


def test_la_presencia_y_la_prominencia_SIGUEN_LLEGANDO(cliente) -> None:
    """Se fueron a `detalle_presencia` y no son decorativas.

    Alimentan el cuadro `presencia × prominencia ÷ 100` de la ficha y las
    pastillas por superficie. Si el join se perdiera, la ficha se dibujaría
    igual —con dos huecos— y nada se pondría rojo.
    """
    d = cliente.get("/api/marca/mutual").json()
    assert d["presencia"] is not None
    assert d["prominencia"] is not None
    for s in d["superficies"]:
        assert "presencia" in s and "prominencia" in s, s
    con_prominencia = [s for s in d["superficies"] if s["prominencia"] is not None]
    assert con_prominencia, (
        "Ninguna superficie trajo prominencia: el join a `detalle_presencia` "
        "no está llegando a la apertura por superficie.")


# ── La identidad de la fila, y la fórmula derivada ────────────────────────


def test_el_predicado_fija_la_identidad_ENTERA_del_calculo() -> None:
    """`dimension_id` es
    `sha256(run_id|matcher_version|escenario_pesos|formula_version|dimension|
    brand_id|category_id)`.

    De esos siete, `brand_id` y `category_id` son el GRANO —varían fila a
    fila— y los otros cinco son la configuración del cálculo. Los cinco van
    en la constante, más `confianza_umbral`, que decide el umbral de empate
    y con él el puesto, el grupo de empate y el percentil.
    """
    for campo in ("run_id", "matcher_version", "escenario_pesos", "dimension",
                  "formula_version", "confianza_umbral"):
        assert f"{campo} = @{campo}" in st._C11, (
            f"`{campo}` no está en el predicado único de C11.")
    # `supresiones_version` va aparte porque va con OTRO operador, y el
    # operador es la mitad del requisito: con `=` y el valor de hoy —`NULL`—
    # la selección no devolvería ni una fila. Ver
    # `test_supresiones_en_el_predicado.py`, que lo mide contra la tabla.
    assert "supresiones_version IS NOT DISTINCT FROM @supresiones_version" \
        in st._C11, (
            "`supresiones_version` no está en el predicado único de C11, o "
            "no está con `IS NOT DISTINCT FROM`.")


#: Cómo se nombra un campo del predicado contra su parámetro. Las dos formas
#: valen y las dos tienen que contarse: `=` para los campos que nunca son
#: `NULL`, `IS NOT DISTINCT FROM` para `supresiones_version`, cuyo valor de
#: hoy ES `NULL`. Con el patrón viejo —solo `=`— este test se pondría rojo
#: por el motivo equivocado: diría que la huella sobra cuando lo que pasó es
#: que el patrón no sabe leer el `WHERE`.
_CAMPO_CONTRA_SU_PARAMETRO = r"(\w+) (?:=|IS NOT DISTINCT FROM) @\1"


def test_la_huella_del_error_describe_EL_MISMO_predicado_que_se_consulta() -> None:
    """El mensaje de `SeleccionVacia` nombra la selección que falló.

    Si alguien agrega un campo al predicado y se olvida de `huella`, el error
    describe una selección distinta de la que se pidió — y entonces manda a
    revisar el lugar equivocado.

    **La huella es además de dónde `_q` saca los parámetros**, así que un
    campo en el `WHERE` que no esté acá no es sólo un mensaje impreciso: es
    un `@parametro` sin declarar y la consulta ni corre.
    """
    s = st.BigQueryPanelStore(ClienteFalso())
    en_el_where = set(re.findall(_CAMPO_CONTRA_SU_PARAMETRO, st._C11))
    assert en_el_where == set(s.huella), (
        f"El predicado filtra por {sorted(en_el_where)} y la huella del error "
        f"declara {sorted(s.huella)}.")


def test_el_corpus_del_drill_down_lo_declara_LA_FORMULA() -> None:
    """1.3 alimenta D2 Confiabilidad, no D1. El drill-down mostraba sus
    respuestas debajo de una cifra que decía «Visibilidad»."""
    assert st.REACTIVOS_VISIBILIDAD == mapa.por_clave(st.DIMENSION).reactivos
    assert "1.3" not in st.REACTIVOS_VISIBILIDAD


def test_cero_filas_para_la_seleccion_es_un_ERROR_Y_NO_UNA_PANTALLA_VACIA(
) -> None:
    """**El desfase código/dato, declarado.**

    El panel pide una huella fijada (`MATCHER_VERSION`, `FORMULA_VERSION`,
    `SUPRESIONES_VERSION`); la tabla la puebla scoring por su cuenta. Si
    alguien mueve un pin antes de que existan sus filas —o scoring retira
    las que el pin nombra— el predicado selecciona una huella sin filas.

    Una pantalla vacía se lee como «todavía no hay datos» y no como «el panel
    pide algo que no existe». Las dos se ven igual y solo una se arregla.
    """
    from segunlaia.api.errors import ApiError
    from segunlaia.api.panel.store import PanelStoreEstatico, SeleccionVacia

    vacio = PanelStoreEstatico({"puntajes": []})
    with pytest.raises(SeleccionVacia) as e:
        vacio.ranking()
    assert isinstance(e.value, ApiError) and e.value.status_code == 500
    with pytest.raises(SeleccionVacia):
        vacio.categorias()


def test_una_categoria_que_no_existe_sigue_siendo_un_404_y_no_un_500(
    cliente
) -> None:
    """La contraparte: si `SeleccionVacia` se disparara también con filtro de
    categoría, pedir una categoría inexistente daría 500 y el 404 del
    endpoint quedaría inalcanzable."""
    assert cliente.get("/api/categoria/no-existe").status_code == 404


# ── 3 · Sin tocar `rotulo_del_indice.py` ──────────────────────────────────


def test_el_rotulo_no_necesito_saber_nada_de_esta_migracion() -> None:
    """**Criterio 3, como propiedad y no como `git diff`.**

    Si `rotulo_del_indice.py` hubiera tenido que cambiar para que el rótulo
    dijera siete, no estaba derivando del dato: estaba fijando un total. Se
    comprueba de la forma que no es tautológica — que el módulo no sepa nada
    de la tabla nueva, que su total salga del mapa y que no haya un número
    escrito.

    (Su docstring sigue describiendo la transición contra
    `visibilidad_marca`, y eso es correcto: esa tabla existe y la maqueta la
    sigue leyendo, declarando cinco. Lo que este test prohíbe es que el
    módulo tenga que CONOCER la tabla nueva.)
    """
    fuente = Path(rotulo_del_indice.__file__).read_text(encoding="utf-8")
    for prohibido in ("dimension_marca", "detalle_presencia", "puntaje",
                      "formula_version", "confianza_umbral"):
        assert prohibido not in fuente, (
            f"`rotulo_del_indice.py` nombra {prohibido!r}: presenta el mapa "
            "del índice y no tiene por qué saber de qué tabla sale el dato.")
    assert rotulo_del_indice.TOTAL_DEL_MAPA is mapa.DIMENSIONES_DEL_INDICE
    assert not re.search(r"TOTAL_DEL_MAPA\s*=\s*\d", fuente)


# ── 4 · El rótulo vuelve a enumerar ───────────────────────────────────────


def test_el_rotulo_vuelve_a_enumerar_PORQUE_EL_DATO_YA_CALZA(cliente) -> None:
    """**La guarda se apagó sola, y eso es la prueba de que funcionaba.**

    `otras_dimensiones()` devolvía `[]` porque el dato declaraba un índice de
    cinco y el mapa tiene siete: enumerar siete nombres sobre un índice de
    cinco miente seguro. La tabla nueva declara siete, así que la guarda deja
    de dispararse — sin que nadie toque `rotulo_del_indice.py`.
    """
    r = cliente.get("/api/grilla").json()["rotulo"]
    assert r["total"] == rotulo_del_indice.TOTAL_DEL_MAPA == 7
    assert "1 de las siete dimensiones" in r["texto"]
    assert len(r["otras"]) == 4       # Confiabilidad y Recomendación tienen pin
    for d in mapa.DIMENSIONES[3:]:
        assert d.nombre in r["texto"], f"El rótulo no nombra {d.nombre!r}"


def test_la_guarda_SIGUE_EN_PIE_para_un_dato_que_no_calza(cliente) -> None:
    """La contraparte, y lo que impide leer el test de arriba como «la guarda
    se sacó». Un dato que declare otro total se sigue callando."""
    from tests.api.panel.datos_panel import DATOS

    fila = dict(DATOS["puntajes"][0], dimensiones_del_indice=5)
    r = vistas.rotulo([fila])
    assert r["total"] == 5 and r["otras"] == []
    for d in mapa.DIMENSIONES[1:]:
        assert d.nombre not in r["texto"]


# ── 6 · La frase del corpus cuadra ────────────────────────────────────────


def test_la_frase_del_corpus_MULTIPLICA_HASTA_SU_PROPIO_TOTAL(cliente) -> None:
    """**Criterio 6.**

    Era mitad derivada y mitad escrita a mano: el total salía del dato y el
    «2 reactivos» estaba en el JS. Con el corpus de un reactivo la pantalla
    habría dicho «Sobre 18 respuestas: 6 × 2 × 3» —que da 36— con la
    aritmética rota a la vista del cliente.
    """
    c = cliente.get("/api/marca/mutual").json()["corpus"]
    assert c["cuadra"] is True, c
    assert c["superficies"] * c["reactivos"] * c["repeticiones"] == c["respuestas"]
    assert str(c["respuestas"]) in c["texto"]
    assert f"{c['reactivos']} pregunta" in c["texto"]


def test_si_la_multiplicacion_NO_cuadra_la_frase_PIERDE_EL_DESGLOSE() -> None:
    """Una aritmética rota en pantalla es peor que un desglose ausente: se
    lee como un error de cálculo del panel, y entonces el número de al lado
    tampoco se cree."""
    sup = [{"respuestas": 3}] * 6
    ap = [{"reactivo_id": "1.1", "respuestas": 3}] * 6
    c = vistas.corpus({"respuestas": 99}, sup, ap)
    assert c["cuadra"] is False
    assert "×" not in c["texto"] and "99" in c["texto"]


def test_el_front_NO_COMPONE_la_frase_del_corpus() -> None:
    """La otra mitad del criterio 6: que no quede una segunda redacción.

    Mientras el desglose estuvo escrito en el JS, los dos lados dijeron lo
    mismo y nadie lo notó. Lo que impide que vuelva a pasar no es la frase
    corregida: es que el front no tenga de dónde componer otra.
    """
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text(encoding="utf-8")
    sin_comentarios = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    sin_comentarios = re.sub(r"(?m)^\s*//.*$", "", sin_comentarios)
    for prohibido in ("reactivos ×", "superficies ×", "repeticiones"):
        assert prohibido not in sin_comentarios, (
            f"El front vuelve a componer el corpus ({prohibido!r}). La frase "
            "la deriva `vistas.corpus`, entera.")
    assert "corpus.texto" in sin_comentarios
    assert "corpus.por_superficie" in sin_comentarios


# ── La frontera nueva con `scoring` ───────────────────────────────────────


