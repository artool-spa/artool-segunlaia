"""Las fuentes citadas, y por qué «el campo tiene algo» no prueba nada.

**El defecto.** Gemini no entrega la URL de sus fuentes: entrega un
redirector efímero. Medido en `raw_responses` sobre `alpha-v1-20260919`, sus
60.165 fuentes tenían **un solo** dominio —`vertexaisearch.cloud.google.com`—
contra 10.866 de perplexity o 6.366 de claude. El drill-down las pintaba como
enlaces, o sea ofrecía sesenta mil links muertos.

**Lo que hace falta recordar no es el defecto: es por qué era invisible.** El
campo `domain` **no estaba vacío**. Tenía un valor, así que pasaba cualquier
chequeo de presencia, y un análisis de fuentes habría reportado «gemini cita
un dominio sesenta mil veces» como si fuera un hallazgo sobre el medio en vez
de un artefacto del transporte.

Por eso el primer bloque de este archivo **demuestra que un test de presencia
no sirve acá**: monta el estado con el defecto y comprueba que pasa el
chequeo de presencia y falla el de dominios reales. Sin esa demostración, los
tests de abajo parecerían celo y se borrarían en la próxima limpieza.

**Dónde vive la resolución.** No acá: en la vista `segunlaia.fuentes` (C12),
del lado del dato. El panel no es su único consumidor —scoring también lee
fuentes— y una regla repetida se arregla en un sitio y se olvida en el otro.
Lo que se prueba en este archivo es que el panel la CONSUME bien y no se
inventa la suya.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, app, cliente, store  # noqa: F401


class ClienteFalso:
    """Captura el SQL en vez de ejecutarlo."""

    def __init__(self) -> None:
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]


def _sql_del_drilldown() -> str:
    c = ClienteFalso()
    BigQueryPanelStore(c).respuestas_de_celda("bci", "gemini", "banca")
    return c.consultas[0][0]


def _sin_comentarios(sql: str) -> str:
    """Un SQL sin sus `--`.

    Los comentarios de esta consulta EXPLICAN la regla y por lo tanto
    nombran justamente lo que está prohibido leer (`sources`,
    `url_original`). Buscar sobre el texto entero daría un falso rojo, y
    borrar la explicación para que el test pase sería al revés de lo que se
    quiere.

    **Toma el SQL como argumento** —y no lo busca él mismo— para que el
    control positivo pueda pasar por esta misma función con una lectura
    plantada. Escrito al revés, un `return ""` dejaba los tests de abajo
    pasando sobre la nada; lo encontró un mutante, y es la cuarta vez hoy
    que me falta el control POR LA MISMA PUERTA.
    """
    return re.sub(r"--[^\n]*", " ", sql)


# ── Las dos medidas, y la diferencia entre ellas ─────────────────────────

def tiene_algo_en_el_campo(fuentes: list[dict]) -> bool:
    """La medida que NO sirve: ¿el dominio está poblado?"""
    return all(f.get("dominio") for f in fuentes)


def dominios_reales(fuentes: list[dict]) -> set[str]:
    """La medida que sí: ¿a cuántos dominios DISTINTOS llevan de verdad?

    Un transporte que colapsa todas las fuentes en un redirector da 1 por
    muchas fuentes que haya. Es la forma del defecto, y es lo que un chequeo
    de presencia no puede ver.
    """
    return {f["dominio"] for f in fuentes if f.get("dominio")}


def _como_las_entrega_la_vista(n: int, *, estado: str) -> list[dict]:
    """`n` fuentes con la forma de C12, de un proveedor que envuelve.

    `title` trae un dominio y no un título, que es lo que hace Gemini.
    """
    out = []
    for i in range(n):
        resuelta = estado != vistas.FUENTE_PENDIENTE
        out.append({
            "title": f"medio{i}.cl",
            "position": i,
            "url_final": f"https://www.medio{i}.cl/nota" if resuelta else None,
            "dominio_real": f"medio{i}.cl" if resuelta else None,
            "estado_resolucion": estado,
        })
    return out


class TestUnChequeoDePresenciaNoPruebaNADA_aca:
    """El bloque que justifica a todos los demás.

    Si alguien reemplazara los tests de abajo por un
    `assert fuente["dominio"]`, esto queda como la prueba de que no alcanza.
    """

    def test_como_era_ANTES_pasaba_el_chequeo_de_presencia(self):
        """El estado real previo: el panel proyectaba `sources[].domain` tal
        cual, así que el campo venía poblado — con el host del redirector."""
        como_antes = [{"dominio": "vertexaisearch.cloud.google.com",
                       "url": f"https://vertexaisearch.cloud.google.com/r/{i}"}
                      for i in range(60)]
        assert tiene_algo_en_el_campo(como_antes) is True, (
            "este es el punto del archivo: el campo tenía algo")
        assert len(dominios_reales(como_antes)) == 1, (
            "...y sesenta fuentes llevaban a un solo dominio")

    def test_con_la_vista_llevan_a_dominios_DISTINTOS(self):
        sanas = [vistas.fuente(s) for s in
                 _como_las_entrega_la_vista(60, estado=vistas.FUENTE_RESUELTA)]
        assert tiene_algo_en_el_campo(sanas) is True
        assert len(dominios_reales(sanas)) == 60, (
            "la vista tiene que devolver los dominios reales, no uno solo")

    def test_y_ninguna_apunta_a_un_redirector(self):
        sanas = [vistas.fuente(s) for s in
                 _como_las_entrega_la_vista(60, estado=vistas.FUENTE_RESUELTA)]
        assert not [f for f in sanas if "vertexaisearch" in str(f)], (
            "el redirector se coló en algún campo del payload")

    def test_pendiente_deja_el_campo_VACIO_a_proposito(self):
        """Lo que hace visible al hueco: sin destino no hay dominio que
        mostrar, y el panel lo declara en vez de rellenarlo con cualquier
        cosa."""
        rotas = [vistas.fuente(s) for s in
                 _como_las_entrega_la_vista(60, estado=vistas.FUENTE_PENDIENTE)]
        assert tiene_algo_en_el_campo(rotas) is False
        assert all(f["url"] is None for f in rotas)


class TestLosTresEstadosDeC12:
    """Tres y no dos, y el 84 % es el que NO es un problema."""

    def test_no_requeria_es_el_caso_normal_y_no_se_marca(self):
        """319.243 de 379.408 fuentes en Alpha. Etiquetarlas sería marcar
        como novedad el caso normal, y ahogaría la etiqueta que importa."""
        f = vistas.fuente({
            "title": "Sodimac Temuco: ubicación y horario",
            "url_final": "https://temuco.org/s/", "dominio_real": "temuco.org",
            "estado_resolucion": "no_requeria"})
        assert f["resolucion"] == vistas.FUENTE_NO_REQUERIA
        assert f["url"] == "https://temuco.org/s/"
        assert f["etiqueta_resolucion"] is None, (
            "se está marcando como novedad el 84 % de las fuentes")

    def test_resuelta_ofrece_el_DESTINO(self):
        f = vistas.fuente(_como_las_entrega_la_vista(
            1, estado=vistas.FUENTE_RESUELTA)[0])
        assert f["resolucion"] == vistas.FUENTE_RESUELTA
        assert f["url"] == "https://www.medio0.cl/nota"
        assert f["dominio"] == "medio0.cl"
        assert f["etiqueta_resolucion"], "no se declara que se resolvió"

    def test_pendiente_NO_CAE_a_ninguna_url(self):
        f = vistas.fuente(_como_las_entrega_la_vista(
            1, estado=vistas.FUENTE_PENDIENTE)[0])
        assert f["resolucion"] == vistas.FUENTE_PENDIENTE
        assert f["url"] is None and f["dominio"] is None
        assert f["etiqueta_resolucion"], "no se declara el estado"
        # Pero la fuente NO desaparece: sigue teniendo qué mostrar.
        assert f["etiqueta"] == "medio0.cl"

    @pytest.mark.parametrize("estado", ["error", "timeout", "ok", "", None])
    def test_un_estado_que_nadie_previo_cae_del_lado_SEGURO(self, estado):
        """La regla enumera los dos estados que habilitan un enlace, en vez
        de excluir los que no. Un valor nuevo del contrato no puede
        convertirse solo en un enlace que quizá no abra."""
        crudo = dict(_como_las_entrega_la_vista(
            1, estado=vistas.FUENTE_RESUELTA)[0], estado_resolucion=estado)
        f = vistas.fuente(crudo)
        assert f["resolucion"] == vistas.FUENTE_PENDIENTE
        assert f["url"] is None

    def test_sin_destino_no_hay_enlace_aunque_el_estado_diga_que_si(self):
        crudo = dict(_como_las_entrega_la_vista(
            1, estado=vistas.FUENTE_RESUELTA)[0], url_final=None)
        assert vistas.fuente(crudo)["resolucion"] == vistas.FUENTE_PENDIENTE

    def test_se_usan_LAS_PALABRAS_del_contrato(self):
        """Dos vocabularios para un concepto es la misma enfermedad que dos
        joins para una regla."""
        assert vistas.FUENTE_NO_REQUERIA == "no_requeria"
        assert vistas.FUENTE_RESUELTA == "resuelta"
        assert vistas.FUENTE_PENDIENTE == "pendiente"


class TestUnTituloQueEsUnDominioNoEsUnTitulo:
    """C12 lo avisa en la descripción de la columna: en Gemini la superficie
    pone el dominio en `title`. Medido en Alpha: 60.161 de sus 60.165
    fuentes traen un dominio pelado ahí, contra 88 de las 173.552 de
    perplexity.

    Arreglar el destino y dejar la etiqueta diciendo `blogspot.com` sería
    arreglar media cosa.
    """

    def test_un_titulo_de_verdad_se_respeta(self):
        f = vistas.fuente({
            "title": "Sodimac Temuco: ubicación, horario y qué encontrar",
            "url_final": "https://temuco.org/s/", "dominio_real": "temuco.org",
            "estado_resolucion": "no_requeria"})
        assert f["etiqueta"].startswith("Sodimac Temuco")
        assert f["etiqueta_es_dominio"] is False

    def test_un_titulo_que_es_un_dominio_se_cambia_por_el_dominio_REAL(self):
        """Y el real es MÁS preciso: la vista entrega el host sin `www.`,
        así que donde el título dice `wikipedia.org` el dominio dice
        `es.wikipedia.org`."""
        f = vistas.fuente({
            "title": "wikipedia.org",
            "url_final": "https://es.wikipedia.org/wiki/Mutual",
            "dominio_real": "es.wikipedia.org",
            "estado_resolucion": "resuelta"})
        assert f["etiqueta"] == "es.wikipedia.org"
        assert f["etiqueta_es_dominio"] is True

    def test_un_titulo_vacio_tambien_cae_al_dominio(self):
        """610 fuentes de chatgpt en Alpha vienen sin título."""
        f = vistas.fuente({
            "title": "", "url_final": "https://x.cl/a", "dominio_real": "x.cl",
            "estado_resolucion": "no_requeria"})
        assert f["etiqueta"] == "x.cl" and f["etiqueta_es_dominio"] is True

    @pytest.mark.parametrize("titulo", [
        "blogspot.com", "youtube.com", "es.wikipedia.org", "peru-retail.com"])
    def test_el_detector_ve_los_dominios_que_de_verdad_aparecen(self, titulo):
        f = vistas.fuente({"title": titulo, "url_final": "https://d.cl",
                           "dominio_real": "d.cl",
                           "estado_resolucion": "resuelta"})
        assert f["etiqueta_es_dominio"] is True, titulo

    @pytest.mark.parametrize("titulo", [
        "Sodimac - Homecenter | Todo en Hogar",
        "Minvu elaboró ranking de empresas",
        "Easy y Sodimac estrechan competencia",
        "Premio Procalidad 2026"])
    def test_el_detector_NO_se_come_titulos_de_verdad(self, titulo):
        """El control simétrico. Un detector que marcara cualquier texto
        corto cambiaría títulos buenos por dominios."""
        f = vistas.fuente({"title": titulo, "url_final": "https://d.cl",
                           "dominio_real": "d.cl",
                           "estado_resolucion": "no_requeria"})
        assert f["etiqueta_es_dominio"] is False, titulo
        assert f["etiqueta"] == titulo

    def test_la_regla_mira_la_FORMA_y_no_la_plataforma(self):
        """Misma fuente, misma forma de título, sin que nadie diga de qué
        superficie viene."""
        import inspect

        src = inspect.getsource(vistas._etiqueta_de_fuente)
        assert "platform" not in src and "gemini" not in src.split('"""')[2]


class TestElPanelNO_SE_INVENTA_su_propia_resolucion:
    """La regla vive una sola vez, en la vista. Si el panel volviera a hacer
    su join, el día que cambie algo se arregla en uno y en el otro no — y
    «el otro» puede ser scoring, que también lee fuentes.
    """

    def test_lee_la_vista_de_fuentes(self):
        assert st.TABLA_FUENTES == "mi-proyecto.segunlaia.fuentes"
        assert st.TABLA_FUENTES in _sql_del_drilldown()

    def test_NO_vuelve_a_unir_contra_la_tabla_de_resolucion(self):
        sql = _sql_del_drilldown()
        assert "urls_resueltas" not in sql, (
            "el panel está rehaciendo la resolución por su cuenta")

    @pytest.mark.parametrize("plantado", [
        "SELECT r.sources FROM t",
        "SELECT s.domain FROM UNNEST(r.sources) s",
        "SELECT f.url_original FROM v",
    ])
    def test_el_detector_de_SQL_VE_una_lectura_plantada(self, plantado):
        """Control positivo, **por la misma puerta que el SQL de verdad**.

        Escrito aparte no controlaba nada: un `_sin_comentarios` que
        devolviera cadena vacía dejaba pasar los tests de abajo sobre la
        nada. Lo encontró un mutante.
        """
        limpio = _sin_comentarios(plantado)
        assert re.search(r"sources|domain|url_original", limpio), plantado

    def test_el_detector_NO_marca_el_comentario_que_lo_explica(self):
        """El control simétrico: si marcara los `--` que explican la regla,
        la única salida sería borrar la explicación."""
        comentario = "  -- ya no se lee `sources` ni `url_original`\n  SELECT 1"
        assert not re.search(r"sources|url_original",
                             _sin_comentarios(comentario))

    def test_ya_no_proyecta_sources(self):
        """`sources[].domain` quedó con el host del redirector: reexponerlo
        sería plantar el mismo defecto en la puerta nueva."""
        sql = _sin_comentarios(_sql_del_drilldown())
        assert "sources" not in sql, (
            "volvió a leerse `sources`, que es de donde salía el defecto")
        assert "domain" not in sql

    def test_no_trae_el_redirector_ni_para_mostrarlo_en_un_hover(self):
        assert "url_original" not in _sin_comentarios(_sql_del_drilldown())

    def test_el_modulo_entero_dejo_de_nombrar_sources(self):
        texto = Path("segunlaia/api/panel/store.py").read_text(encoding="utf-8")
        codigo = re.sub(r"#[^\n]*", " ", texto)
        codigo = re.sub(r'"""(?:(?!""").)*"""', " ", codigo, flags=re.S)
        codigo = re.sub(r"--[^\n]*", " ", codigo)
        assert "sources" not in codigo, (
            "queda una lectura de `sources` fuera de los comentarios")


class TestElSQL_acotado_y_sin_perder_fuentes:
    def test_filtra_por_run_id(self):
        """Conviven nueve corridas; 7.684 filas no son de Alpha."""
        sql = _sql_del_drilldown()
        bloque = sql[sql.index("), fuentes AS ("):sql.index("), men AS (")]
        assert "f.run_id = @run_id" in bloque

    def test_va_acotado_al_MISMO_predicado_que_la_celda(self):
        sql = _sql_del_drilldown()
        bloque = sql[sql.index("), fuentes AS ("):sql.index("), men AS (")]
        for predicado in ("f.level = 'category'",
                          "f.category_id = marca.category_id",
                          "f.platform = @plataforma",
                          "f.reactivo_id IN UNNEST(@reactivos)"):
            assert predicado in bloque, predicado

    def test_una_respuesta_SIN_fuentes_no_desaparece(self):
        """Una respuesta sin fuentes no produce filas en la vista, así que
        sin el `IFNULL` se caería del resultado — y una respuesta sin
        fuentes es un dato, no un hueco."""
        assert "IFNULL(f.fuentes, [])" in _sql_del_drilldown()
        assert "LEFT JOIN fuentes f USING (response_id)" in _sql_del_drilldown()

    def test_el_orden_de_las_fuentes_se_conserva(self):
        assert "ORDER BY f.position" in _sql_del_drilldown()

    def test_sigue_sin_haber_select_estrella(self):
        assert "SELECT *" not in _sql_del_drilldown()


class TestElPayloadDelPanel:
    """De punta a punta, por la ruta HTTP."""

    def _fuentes(self, cliente):
        d = cliente.get("/api/marca/mutual/superficie/gemini").json()
        return d["respuestas"][0]["fuentes"]

    def test_declara_la_resolucion_de_cada_fuente(self, cliente):
        assert [f["resolucion"] for f in self._fuentes(cliente)] == [
            vistas.FUENTE_NO_REQUERIA, vistas.FUENTE_RESUELTA,
            vistas.FUENTE_PENDIENTE]

    def test_la_resuelta_lleva_al_destino(self, cliente):
        f = self._fuentes(cliente)[1]
        assert f["url"] == "https://es.wikipedia.org/wiki/Mutual"
        assert f["dominio"] == "es.wikipedia.org"
        assert f["etiqueta"] == "es.wikipedia.org", (
            "la etiqueta se quedó con el `wikipedia.org` del título")

    def test_la_pendiente_NO_trae_url(self, cliente):
        f = self._fuentes(cliente)[2]
        assert f["url"] is None
        assert f["etiqueta_resolucion"]

    def test_ninguna_fuente_se_perdio_por_el_camino(self, cliente):
        crudas = PanelStoreEstatico(DATOS).respuestas_de_celda("mutual", "gemini", "mutuales-seguridad")
        assert len(self._fuentes(cliente)) == len(crudas[0]["fuentes"]) == 3

    def test_el_payload_no_publica_ningun_redirector(self, cliente):
        assert "vertexaisearch" not in str(self._fuentes(cliente))
