"""C11 · `supresiones_version` en el predicado, con el OPERADOR correcto.

**El defecto que este archivo defiende tiene dos caras y las dos son
silenciosas.**

1. **Que la columna falte.** `dimension_marca` lleva `supresiones_version` en
   `dimension_id` cuando el conjunto no está vacío, y el MERGE es por
   `dimension_id`: cada conjunto de supresiones escribe una fila NUEVA en vez
   de pisar la anterior. El día que exista la primera supresión van a convivir
   dos filas por grano —una con `NULL` y otra con valor— y un predicado al que
   le falte el término se trae **las dos**. Eso pinta una marca dos veces en
   el ranking, o promedia dos puntajes en uno, sin error y sin nada raro a la
   vista.

2. **Que esté con `=`.** Hoy el valor correcto es `NULL`, y en SQL
   `columna = NULL` no es falso: es `NULL`, o sea **no matchea nada**. Con `=`
   el panel entero se queda sin filas sobre datos perfectos, y el síntoma es
   una `SeleccionVacia` que manda a revisar scoring. La causa queda a dos
   saltos del efecto.

**La segunda no la ve ninguna fixture**, porque una fixture no evalúa SQL. Por
eso la mitad de abajo de este archivo mide contra **BigQuery vivo** y compara
tres números en la MISMA corrida: el predicado viejo de seis campos, el nuevo
con `IS NOT DISTINCT FROM`, y el mutante con `=`. Ninguno está congelado acá
—la tabla se reescribe en su lugar— y lo que se afirma son relaciones entre
los tres.

**«No pude mirar» no es «está bien».** Sin credenciales los tests vivos
saltan diciendo por qué; `PANEL_SUPRESIONES_VIVA=exigir` los convierte en
fallo, que es como deberían correr en un pipeline. Lo que **no** salta nunca
es el caso «BigQuery contestó y la selección vino vacía»: eso es un rojo, no
un salto, porque es exactamente el defecto que se está buscando.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas

EXIGIR = os.environ.get("PANEL_SUPRESIONES_VIVA") == "exigir"

#: El término tal cual tiene que aparecer en el `WHERE`.
TERMINO = "supresiones_version IS NOT DISTINCT FROM @supresiones_version"

#: Y el mutante del que este archivo existe para defender.
MUTANTE = "supresiones_version = @supresiones_version"


class ClienteFalso:
    """Captura el SQL y los parámetros en vez de ejecutarlos."""

    def __init__(self) -> None:
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]


# ── 1 · El predicado y la huella, sin tocar BigQuery ──────────────────────


class TestLaColumnaEstaEnLaSeleccion:
    def test_el_termino_esta_en_el_predicado_unico(self) -> None:
        assert TERMINO in st._C11, (
            "`supresiones_version` no entra al predicado de C11: el día que "
            "exista la primera supresión, la selección trae dos filas por "
            f"grano. Predicado: {st._C11!r}")

    def test_y_NO_esta_con_un_igual(self) -> None:
        """El mutante, cazado sin red. Es el que alguien escribe «para
        simplificar» y que deja el panel sin filas."""
        assert MUTANTE not in st._C11, (
            "`supresiones_version = @supresiones_version` con el valor de "
            "hoy (NULL) no matchea NADA: la selección entera sale vacía y el "
            "panel falla con `SeleccionVacia` sobre datos perfectos.")

    def test_la_huella_la_declara_con_su_VALOR_y_no_con_un_rotulo(self) -> None:
        """La huella no es sólo el mensaje de error: es de donde `_q` saca
        los parámetros. Un rótulo legible acá —«sin revisar»— se iría a la
        consulta como una cadena y la selección saldría vacía."""
        s = st.BigQueryPanelStore(ClienteFalso())
        assert "supresiones_version" in s.huella
        assert s.huella["supresiones_version"] == st.SUPRESIONES_VERSION

    def test_el_parametro_viaja_con_el_pin_en_todas_las_consultas(self) -> None:
        """No alcanza con que esté en la huella: tiene que llegar ligado."""
        c = ClienteFalso()
        s = st.BigQueryPanelStore(c)
        s.ranking()
        s.categorias()
        s.marca("bci")
        s.superficies("bci", "banca")
        s.validar_escenario()
        assert c.consultas, "no se capturó ni una consulta"
        for sql, params in c.consultas:
            assert "supresiones_version" in params, (
                f"la consulta no liga `@supresiones_version`: {sql[:200]!r}")
            assert params["supresiones_version"] == "atr-0+e3b0c44298fc", params

    def test_el_default_es_el_conjunto_de_decisiones_vigente(self) -> None:
        """Literal propio de `store.py`: el de las filas `vis-f5`/`conf-f8`/`rec-f7`."""
        assert st.SUPRESIONES_VERSION == "atr-0+e3b0c44298fc"

    def test_el_error_vacio_NOMBRA_la_columna_y_la_escribe_como_SQL(self) -> None:
        """Quien lea el error va a ir a buscar la fila con SQL, no con
        Python: `NULL`, no `None`; y con el pin vigente, su valor."""
        s = st.BigQueryPanelStore(ClienteFalso(), supresiones_version=None)
        with pytest.raises(st.SeleccionVacia) as e:
            s._exigir_filas([])
        assert "supresiones_version=NULL" in str(e.value), str(e.value)
        s = st.BigQueryPanelStore(ClienteFalso())
        with pytest.raises(st.SeleccionVacia) as e:
            s._exigir_filas([])
        assert "supresiones_version=atr-0+e3b0c44298fc" in str(e.value), \
            str(e.value)


# ── 2 · De dónde sale el valor: el entorno ────────────────────────────────


class TestElValorSaleDelEntornoConDefaultEnLaConstante:
    """Como las otras tres variables de la medición. **Con una vuelta propia**: una
    variable de entorno no puede ser `NULL` —en Cloud Run todo valor es una
    cadena— y el valor de hoy ES `NULL`. Sin un acuerdo explícito,
    `SUPRESIONES_VERSION: ""` en el YAML pediría la versión «cadena vacía» y
    el panel saldría sin filas: el mismo apagón que el `=`, por la otra
    punta.
    """

    def test_sin_la_variable_manda_la_constante(self) -> None:
        assert entrada._supresiones_del_entorno({}) is st.SUPRESIONES_VERSION

    def test_el_token_NULL_pide_la_version_de_las_filas_sin_revisar(self) -> None:
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": "NULL"}) is None
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": "null"}) is None

    def test_la_cadena_vacia_tambien(self) -> None:
        """Una variable declarada y sin valor es una variable que nadie
        fijó. Hacerla pedir la versión «cadena vacía» dejaría el panel sin
        filas y el YAML se vería bien."""
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": ""}) is None
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": "   "}) is None

    def test_un_valor_de_verdad_llega_TAL_CUAL(self) -> None:
        """Sin normalizar: el rótulo lleva un sha del contenido y una
        mayúscula cambiada es otra versión."""
        v = "sup-12+9834876dcf01"
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": v}) == v

    def test_el_entorno_le_GANA_a_la_constante(self) -> None:
        v = "sup-7+aaaa1111bbbb"
        assert entrada._supresiones_del_entorno(
            {"SUPRESIONES_VERSION": v}) != st.SUPRESIONES_VERSION


# ── 3 · CONTRA BIGQUERY VIVO ──────────────────────────────────────────────


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def vivo():
    """El cliente y la huella del panel, contra la tabla de verdad."""
    try:
        from google.cloud import bigquery

        cli = bigquery.Client(project="mi-proyecto")
        s = st.BigQueryPanelStore(cli)
        # Un toque mínimo para distinguir «no hay credencial» de «la
        # selección está vacía»: lo primero salta, lo segundo es rojo.
        cli.query("SELECT 1").result()
        return cli, s
    except Exception as e:  # credenciales ausentes, sin red, sin permiso
        _saltar(f"no se pudo abrir BigQuery para medir el predicado: {e!r}")


def _cuenta(cli, where: str, params: dict) -> int:
    from google.cloud import bigquery

    qp = [bigquery.ScalarQueryParameter(k, "STRING", v)
          for k, v in params.items()]
    sql = (f"SELECT COUNT(*) AS n FROM `{st.TABLA_DIMENSION}` WHERE {where}")
    cfg = bigquery.QueryJobConfig(query_parameters=qp)
    return list(cli.query(sql, job_config=cfg))[0]["n"]


def _predicado_viejo() -> str:
    """El predicado SIN la columna nueva, DERIVADO de `_C11`.

    No se escribe a mano: copiado, dejaría de seguir a `_C11` el día que
    alguien le toque otro campo, y las dos cifras dejarían de ser comparables
    sin que nada se pusiera rojo.

    Y se arma tirando el término entero por el NOMBRE de la columna, no
    quitando la cadena exacta: así sobrevive a que alguien cambie el
    operador —que es justo el mutante que este archivo persigue— y la
    medición de referencia sigue dando lo que daba. Con `.replace(TERMINO)`,
    el mutante rompía la referencia y los tests vivos se iban a `skip`: un
    verde silencioso en lugar de un rojo.
    """
    return " AND ".join(
        t for t in st._C11.split(" AND ") if "supresiones_version" not in t)


@pytest.fixture(scope="module")
def conteos(vivo) -> dict:
    cli, s = vivo
    h = dict(s.huella)
    viejo = _predicado_viejo()
    assert TERMINO not in viejo, (
        "no se pudo reconstruir el predicado de seis campos: el término "
        f"cambió de forma. _C11 = {st._C11!r}")
    sin_la_columna = {k: v for k, v in h.items() if k != "supresiones_version"}
    try:
        return {
            "viejo": _cuenta(cli, viejo, sin_la_columna),
            "nuevo": _cuenta(cli, st._C11, h),
            "mutante": _cuenta(cli, st._C11.replace(TERMINO, MUTANTE), h),
        }
    except Exception as e:
        _saltar(f"no se pudo contar contra la tabla: {e!r}")


@pytest.mark.servicio_real
class TestElPredicadoNuevoDevuelveLoMismoQueElViejo:
    def test_la_seleccion_del_panel_TIENE_filas(self, conteos: dict) -> None:
        """La condición que hace que todo lo demás signifique algo. Cero
        filas acá no es un salto: es el defecto."""
        assert conteos["nuevo"] > 0, (
            "la selección del panel, con `supresiones_version` adentro, no "
            "devuelve ni una fila contra la tabla viva. Es exactamente el "
            f"apagón silencioso que este archivo defiende: {conteos}")

    def test_agregar_la_columna_NO_cambio_ni_una_fila(self, conteos: dict) -> None:
        """La propiedad que permite adoptar el predicado ANTES de que exista
        la primera supresión: hoy los dos seleccionan lo mismo."""
        assert conteos["nuevo"] == conteos["viejo"], (
            f"el predicado de siete campos trae {conteos['nuevo']} filas y el "
            f"de seis {conteos['viejo']}. Con el valor de hoy tienen que "
            "coincidir exactamente.")

    def test_EL_MUTANTE_el_igual_deja_la_seleccion_VACIA(
        self, vivo
    ) -> None:
        """**El test que caza el `=` contra el dato real.**

        No depende del pin vigente: fija en el propio test una selección con
        `supresiones_version` NULL —las filas `vis-f2` de la generación
        `alias-v7`, que siguen en la tabla— y mide el operador sobre ella.
        Con `IS NOT DISTINCT FROM` esa selección trae filas; con `=` y NULL,
        cero. Corre siempre que haya BigQuery, sea cual sea el pin del panel.
        """
        cli, _ = vivo
        huella_null = {
            "run_id": "alpha-v1-20260919",
            "matcher_version": "alias-v7+u-bb8ab51319ab",
            "escenario_pesos": "D", "dimension": "visibilidad",
            "formula_version": "vis-f2+f-0cf163b58758",
            "confianza_umbral": "90", "supresiones_version": None}
        from google.cloud import bigquery

        def contar(where: str) -> int:
            qp = [bigquery.ScalarQueryParameter(k, "STRING", v)
                  for k, v in huella_null.items()]
            sql = f"SELECT COUNT(*) AS n FROM `{st.TABLA_DIMENSION}` WHERE {where}"
            cfg = bigquery.QueryJobConfig(query_parameters=qp)
            return list(cli.query(sql, job_config=cfg))[0]["n"]

        try:
            nuevo = contar(st._C11)
            mutante = contar(st._C11.replace(TERMINO, MUTANTE))
        except Exception as e:
            _saltar(f"no se pudo contar contra la tabla: {e!r}")
        assert nuevo > 0, (
            "las filas publicadas con supresiones NULL (`vis-f2`, "
            "`alias-v7`) no están: este test ya no tiene con qué medir el "
            f"operador. {nuevo=}")
        assert mutante == 0, (
            "con `=` y la versión en NULL la selección debería venir VACÍA, "
            f"y trajo {mutante} filas.")

    def test_el_RANKING_entero_sigue_llegando_por_el_camino_del_panel(
        self, vivo, conteos: dict
    ) -> None:
        """No es lo mismo contar filas que servirlas: el ranking pasa por el
        join a `detalle_presencia` y por `_exigir_filas`."""
        _, s = vivo
        try:
            filas = s.ranking()
        except Exception as e:
            if isinstance(e, st.SeleccionVacia):
                raise
            _saltar(f"no se pudo leer el ranking: {e!r}")
        assert len(filas) == conteos["nuevo"], (
            f"el ranking sirvió {len(filas)} filas y la selección tiene "
            f"{conteos['nuevo']}: el join está moviendo la cardinalidad")


# ── 4 · En pantalla, con el valor efectivo ────────────────────────────────


class TestLaVersionLlegaAlEncabezado:
    def test_el_caso_de_HOY_dice_sin_revisar_y_no_se_queda_mudo(self) -> None:
        """`NULL` y `sup-0+…` son OPUESTOS: uno dice «nadie revisó» y el otro
        «se revisó y no había nada». Dejar el `NULL` en blanco borra la
        única señal que los separa."""
        m = vistas.medicion("alias-x", "D", None)
        campo = [c for c in m["campos"] if c["clave"] == "supresiones_version"]
        assert campo, (
            f"el caso NULL se quedó mudo en el encabezado: {m}")
        assert campo[0]["valor"] == vistas.SIN_REVISAR
        assert "supresiones_version" not in m["faltan"]
        assert vistas.SIN_REVISAR in m["texto"]

    def test_y_NO_se_ve_igual_que_sup_0(self) -> None:
        """Si los dos se dibujaran igual, la columna no estaría diciendo
        nada en pantalla."""
        sin_revisar = vistas.medicion("alias-x", "D", None)["texto"]
        revisado = vistas.medicion(
            "alias-x", "D", "sup-0+e3b0c44298fc")["texto"]
        assert sin_revisar != revisado, (
            f"«nadie revisó» y «revisado, nada que suprimir» se leen igual: "
            f"{sin_revisar!r}")
        assert "sup-0+e3b0c44298fc" in revisado

    def test_el_rotulo_no_afirma_de_mas(self) -> None:
        """«sin revisar» dice que nadie miró, no que haya menciones mal
        atribuidas. El detalle que viaja al `title` lo acota."""
        campo = [c for c in vistas.medicion("alias-x", "D", None)["campos"]
                 if c["clave"] == "supresiones_version"][0]
        assert campo["detalle"] == vistas.DETALLE_SIN_REVISAR
        assert "no se revisó" in campo["detalle"]

    def test_un_valor_de_verdad_viaja_como_IDENTIFICADOR(self) -> None:
        v = "sup-12+9834876dcf01"
        campo = [c for c in vistas.medicion("alias-x", "D", v)["campos"]
                 if c["clave"] == "supresiones_version"][0]
        assert campo["valor"] == v
        assert campo["literal"] is False, (
            "una versión de verdad se compara carácter a carácter contra el "
            "YAML de despliegue: tiene que ir en monoespaciado como las otras")

    def test_un_store_que_NO_sabe_declararla_se_calla(self) -> None:
        """La diferencia entre `None` y `AUSENTE`, que es toda la razón del
        centinela. El store estático del modo demo no consultó nada: decir
        «sin revisar» sería afirmar algo sobre una tabla que no miró."""
        m = vistas.medicion("alias-x", "D")
        assert [c["clave"] for c in m["campos"]] == [
            "matcher_version", "escenario_pesos"]
        assert m["faltan"] == ["supresiones_version"]

    def test_el_payload_del_panel_la_trae_DEL_STORE(self) -> None:
        """El valor efectivo, no la constante reimportada: es la propiedad
        entera de la medición."""
        from fastapi.testclient import TestClient

        from segunlaia.api.panel.app import create_panel_app
        from segunlaia.api.panel.logos import CatalogoLogos
        from segunlaia.api.panel.store import PanelStoreEstatico
        from tests.api.panel.datos_panel import DATOS

        mutante = "sup-99+mutante0f1e2d"
        assert mutante != st.SUPRESIONES_VERSION
        store = PanelStoreEstatico(DATOS)
        store.matcher_version = "alias-mut"
        store.escenario_pesos = "mut-Z"
        store.supresiones_version = mutante
        c = TestClient(create_panel_app(
            store, logos=CatalogoLogos(),
            token_verifier=lambda _t: {"email": "x@ejemplo.org",
                                       "email_verified": True}))
        c.headers.update({"Authorization": "Bearer token-de-prueba"})
        d = c.get("/api/categorias").json()
        assert mutante in d["medicion"]["texto"], d["medicion"]
