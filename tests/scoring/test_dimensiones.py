"""Tests del mapa de dimensiones del índice.

El valor de este módulo no es la lista: es **el cruce contra la batería**. Un
mapa escrito a mano que nadie verifica es exactamente lo que ya había —tres
copias desincronizadas— con una capa de dataclass encima.
"""
from __future__ import annotations

import pytest

from segunlaia.config import DATA_DIR, load_reactivos
from segunlaia.config import AlphaConfigError
from segunlaia.scoring.dimensiones import (
    DIMENSIONES, DIMENSIONES_DEL_INDICE, Dimension, ErrorDimensiones, PRIVADA,
    PUBLICA, VIGENTE, de_reactivo, descripcion_del_indice, mapa_reactivos,
    otras, por_clave, privadas, publicas, rotulo_cobertura,
    verificar_contra_bateria, verificar_invariantes,
)


#: **EL MAPA, PINEADO COMO DECISIÓN Y NO COMO DERIVACIÓN.**
#:
#: Está escrito literal acá a propósito, duplicando lo que el módulo lee.
#: **El futuro que esta nota anunciaba ya pasó:** desde el PR #13
#: `dimensiones.py` LEE el mapa de `data/reactivos.alpha.yaml` en vez de
#: declararlo, así que `verificar_contra_bateria()` dejó de cruzar dos
#: fuentes — cruzaría el archivo consigo mismo. Pasa siempre, deja de
#: proteger, y nada se pone rojo. Es la misma forma que un `--dry-run` que da
#: 571 contra 571.
#:
#: **Esta tabla es la única pata del esquema que no es tautológica.** No es
#: una cifra derivada que pueda cambiar sola: es la decisión del equipo, y si el
#: YAML se desvía de ella el test se cae aunque el módulo y el YAML estén
#: perfectamente de acuerdo entre sí. T1 pineó la misma tabla del lado de
#: ellos (`MAPA_CERRADO` en `tests/test_dimensiones_indice.py`), con el mismo
#: argumento; que haya dos pines independientes es a propósito.
#:
#: ⚠️ **Si este test se cae, la respuesta NO es actualizar esta tabla.** Es
#: confirmar con el equipo que el modelo cambió, y recién entonces moverla. Un
#: «arreglo» que la sincroniza con el YAML borra la última verificación que
#: queda y no deja rastro.
MAPA_DE_LAS_SIETE = (
    # (número, clave, nombre, reactivos, nivel, zona)
    (1, "visibilidad", "Visibilidad", ("1.1",), "categoria", "publica"),
    (2, "confiabilidad", "Confiabilidad", ("1.3",), "categoria", "publica"),
    (3, "recomendacion_espontanea", "Recomendación espontánea",
     ("1.2", "1.4"), "categoria", "publica"),
    (4, "recomendacion_dirigida", "Recomendación dirigida",
     ("4.1", "4.3"), "marca", "publica"),
    (5, "claridad_oferta", "Claridad de la oferta",
     ("2.1", "2.2"), "marca", "publica"),
    (6, "consistencia_ficha", "Consistencia de la ficha",
     ("5.1", "5.2"), "marca", "publica"),
    (7, "riesgo_reputacional", "Riesgo reputacional",
     ("3.1", "3.2", "3.3"), "marca", "privada"),
)


class TestElMapaCoincideConLaTablaFijada:
    """La segunda fuente. Ver `MAPA_DE_LAS_SIETE`."""

    def test_las_siete_coinciden_con_la_decision(self):
        actual = tuple((d.numero, d.clave, d.nombre, d.reactivos, d.nivel,
                        d.zona.nombre) for d in DIMENSIONES)
        assert actual == MAPA_DE_LAS_SIETE

    @pytest.mark.parametrize("numero,clave,nombre,reacs,nivel,zona",
                             MAPA_DE_LAS_SIETE)
    def test_cada_una_por_separado(self, numero, clave, nombre, reacs, nivel,
                                   zona):
        """Una por una además del bloque: el error dice CUÁL se movió."""
        d = por_clave(clave)
        assert (d.numero, d.nombre, d.reactivos, d.nivel, d.zona.nombre) == (
            numero, nombre, reacs, nivel, zona)

    def test_los_slugs_van_SIN_ARTICULOS(self):
        """Cinco de los siete ya eran sin artículo; los dos con artículo eran
        la excepción de su propia lista. El slug termina en la columna
        `dimension` de BigQuery: es VALOR DE DATO, no nombre de variable, así
        que cambiarlo después es migrar filas."""
        assert por_clave("claridad_oferta").numero == 5
        assert por_clave("consistencia_ficha").numero == 6
        for d in DIMENSIONES:
            assert "_de_la_" not in d.clave and "_del_" not in d.clave


@pytest.fixture(scope="module")
def reactivos():
    return load_reactivos(DATA_DIR / "reactivos.alpha.yaml")


class TestLoQueElYamlNoGarantizaPorConstruccion:
    """Lo que quedó de `verificar_contra_bateria()` después de que el mapa
    pasara a salir del YAML. **Todo lo que acá se verifica es algo que el
    cargador de `config` no puede decidir mirando el YAML solo.**"""

    def test_las_invariantes_cierran(self):
        verificar_invariantes()

    def test_una_publica_DESPUES_de_una_privada_rompe(self):
        """El dato cumple el prefijo; esto verifica que la GUARDA lo exija.
        Nada en el YAML lo impide: `zona` es un campo libre por dimensión.
        Sin este chequeo, «las públicas» vuelve a ser una lista con huecos
        que cada consumidor tiene que conocer de memoria."""
        import segunlaia.scoring.dimensiones as mod
        intercalado = (
            Dimension(1, "a", "A", ("1.1",), mod.NIVEL_CATEGORIA, PRIVADA),
            Dimension(2, "b", "B", ("1.3",), mod.NIVEL_CATEGORIA, PUBLICA),
        )
        with pytest.raises(ErrorDimensiones, match="prefijo sin salto"):
            verificar_invariantes(intercalado)

    @pytest.mark.parametrize("malo", [
        "Visibilidad",            # mayúscula
        "recomendación_dirigida",  # acento
        "claridad oferta",        # espacio
        "_visibilidad",           # arranca con guion bajo
        "9vidas",                 # arranca con dígito
    ])
    def test_un_slug_que_no_sirve_de_valor_de_dato_rompe(self, malo):
        """El slug termina en la columna `dimension` de BigQuery. El YAML
        acepta cualquier string; cambiarlo después es migrar filas."""
        import segunlaia.scoring.dimensiones as mod
        d = (Dimension(1, malo, "X", ("1.1",), mod.NIVEL_CATEGORIA, PUBLICA),)
        with pytest.raises(ErrorDimensiones, match="slug"):
            verificar_invariantes(d)

    def test_un_slug_con_articulo_rompe(self):
        import segunlaia.scoring.dimensiones as mod
        d = (Dimension(1, "claridad_de_la_oferta", "X", ("1.1",),
                       mod.NIVEL_CATEGORIA, PUBLICA),)
        with pytest.raises(ErrorDimensiones, match="artículo"):
            verificar_invariantes(d)

    def test_una_zona_sin_motivo_rompe_al_CONSTRUIR(self):
        """El YAML declara la etiqueta; el motivo vive en código. Una zona
        nueva en el YAML llegaría al panel como una palabra sin respaldo."""
        import segunlaia.scoring.dimensiones as mod
        with pytest.raises(ErrorDimensiones, match="MOTIVO"):
            mod._ZONAS.pop("publica")
            try:
                mod._construir()
            finally:
                mod._ZONAS["publica"] = PUBLICA


class TestLoQueSeMUDOAlCargadorDelYaml:
    """**Lo que el cruce protegía y ya no protege desde acá.** Estos tests no
    verifican `dimensiones.py`: verifican que la protección siga existiendo
    en el lugar al que se mudó. Sin ellos, «se mudó al cargador» es una
    afirmación de un comentario y no un hecho ejecutable."""

    def test_un_reactivo_con_dimension_inexistente_LO_ATAJA_EL_CARGADOR(
            self, tmp_path):
        """Antes: «todo reactivo activo entra en exactamente una dimensión»,
        verificado acá. Ahora: FK `dimension_indice` en `load_reactivos`."""
        import yaml
        from segunlaia.config import DATA_DIR
        d = yaml.safe_load(
            (DATA_DIR / "reactivos.alpha.yaml").read_text(encoding="utf-8"))
        d["reactivos"][0]["dimension_indice"] = "no_existe"
        q = tmp_path / "r.yaml"
        q.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="dimension_indice"):
            load_reactivos(q)

    def test_un_reactivo_SIN_EL_CAMPO_tambien_se_cae_pero_feo(self, tmp_path):
        """El caso literal de `test_un_reactivo_nuevo_sin_asignar_rompe`, que
        era el de `main`: entra uno a la batería y **nadie lo mapea**.

        La propiedad se cumple —no se carga—, así que el borrado no la
        perdió. Pero el error es un `KeyError: 'dimension_indice'` pelado, no
        un `AlphaConfigError` que diga qué falta y dónde. **Es un hueco de
        calidad de mensaje en `config.load_reactivos` (archivo de T1),
        reportado y no editado acá.** Este test fija que FALLA, y acepta las
        dos excepciones a propósito: el día que T1 lo mejore, no se cae.
        """
        import yaml
        from segunlaia.config import DATA_DIR
        d = yaml.safe_load(
            (DATA_DIR / "reactivos.alpha.yaml").read_text(encoding="utf-8"))
        d["reactivos"].append({"id": "9.9", "dimension": 9,
                               "nombre": "Inventado", "level": "category",
                               "texto": "x"})     # sin `dimension_indice`
        q = tmp_path / "r.yaml"
        q.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with pytest.raises((AlphaConfigError, KeyError)):
            load_reactivos(q)

    def test_una_dimension_que_mezcla_niveles_LO_ATAJA_EL_CARGADOR(
            self, tmp_path):
        """1.1 es de categoría y 2.1 de marca: promediarlas sería promediar
        dos preguntas distintas. Lo exige `load_reactivos` reactivo por
        reactivo contra el nivel de su dimensión."""
        import yaml
        from segunlaia.config import DATA_DIR
        d = yaml.safe_load(
            (DATA_DIR / "reactivos.alpha.yaml").read_text(encoding="utf-8"))
        for r in d["reactivos"]:
            if r["id"] == "2.1":
                r["dimension_indice"] = "visibilidad"
        q = tmp_path / "r.yaml"
        q.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="nivel"):
            load_reactivos(q)

    def test_la_numeracion_sin_huecos_LA_ATAJA_EL_CARGADOR(self, tmp_path):
        import yaml
        from segunlaia.config import DATA_DIR, load_dimensiones_indice
        d = yaml.safe_load(
            (DATA_DIR / "reactivos.alpha.yaml").read_text(encoding="utf-8"))
        d["dimensiones"][2]["orden"] = 9
        q = tmp_path / "r.yaml"
        q.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="orden"):
            load_dimensiones_indice(q)

    def test_una_dimension_sin_reactivos_LA_ATAJA_EL_CARGADOR(self, tmp_path):
        import yaml
        from segunlaia.config import DATA_DIR
        d = yaml.safe_load(
            (DATA_DIR / "reactivos.alpha.yaml").read_text(encoding="utf-8"))
        for r in d["reactivos"]:
            if r["dimension_indice"] == "confiabilidad":
                r["dimension_indice"] = "visibilidad"
        q = tmp_path / "r.yaml"
        q.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="sin ningún reactivo"):
            load_reactivos(q)


class TestElCruceViejoYaNoCruzaNada:
    """`verificar_contra_bateria` se conserva por firma (el panel la importa)
    y lo único que todavía puede cruzar honestamente es que la batería que se
    le pasa sea la que armó el mapa."""

    def test_con_la_bateria_real_pasa(self, reactivos):
        verificar_contra_bateria(reactivos)

    def test_con_OTRA_bateria_se_cae(self, reactivos):
        """Si alguien carga la batería desde otro YAML y verifica contra este
        mapa, el mapa que verifica no es el que va a usar."""
        with pytest.raises(ErrorDimensiones, match="no es la que armó"):
            verificar_contra_bateria(
                [r for r in reactivos if r.reactivo_id != "1.3"])

    def test_los_trece_reactivos_activos_entran(self, reactivos):
        assert len(reactivos) == 13
        assert set(mapa_reactivos()) == {r.reactivo_id for r in reactivos}

    def test_ningun_reactivo_alimenta_DOS_dimensiones(self):
        """**La única de las cuatro de `main` que se repone.**

        Hoy es cierta por construcción —`dimension_indice` es un escalar y
        `_construir()` hace UN `append` por reactivo—, pero **ningún test la
        falseaba**: `mapa_reactivos()` devuelve un dict, así que un duplicado
        colapsaría en silencio y el conteo seguiría dando 13.

        Y el camino para romperla es concreto, no imaginario: si el YAML
        gana algún día una lista `reactivos:` por dimensión —que es la forma
        «natural» de escribirlo— un id repetido entre dos dimensiones pasaría
        sin que nada se queje, y el reactivo contaría dos veces en el índice.
        Por eso la guarda vive en `verificar_invariantes()`, que corre al
        importar, y no sólo acá.
        """
        todos = [r for d in DIMENSIONES for r in d.reactivos]
        assert len(todos) == len(set(todos)) == 13

    def test_la_GUARDA_de_lo_anterior_existe_y_no_es_solo_el_dato(self):
        """Sin esto, borrar el chequeo no rompe nada: el dato cumple."""
        import segunlaia.scoring.dimensiones as mod
        repetido = (
            Dimension(1, "a", "A", ("1.1", "1.3"), mod.NIVEL_CATEGORIA, PUBLICA),
            Dimension(2, "b", "B", ("1.3",), mod.NIVEL_CATEGORIA, PUBLICA),
        )
        with pytest.raises(ErrorDimensiones, match="alimenta D1 y D2"):
            verificar_invariantes(repetido)


class TestElCampoDimensionDelYamlNoEsLaDimensionDelIndice:
    """La confusión que produjo el mapa equivocado que el panel tiene en
    pantalla. Se fija como test para que quede dicho en un lugar ejecutable."""

    def test_los_cuatro_de_categoria_declaran_la_misma_familia(self, reactivos):
        familia = {r.reactivo_id: r.dimension for r in reactivos
                   if r.level == "category"}
        assert familia == {"1.1": 1, "1.2": 1, "1.3": 1, "1.4": 1}

    def test_pero_se_reparten_en_TRES_dimensiones_del_indice(self):
        assert de_reactivo("1.1").clave == "visibilidad"
        assert de_reactivo("1.3").clave == "confiabilidad"
        assert de_reactivo("1.2").clave == de_reactivo("1.4").clave
        assert de_reactivo("1.2").clave == "recomendacion_espontanea"
        assert len({de_reactivo(r).numero for r in ("1.1", "1.2", "1.3")}) == 3

    def test_la_familia_2_no_es_la_dimension_2(self, reactivos):
        """El mapa viejo del panel decía «2 = Claridad de la oferta» leyendo
        la familia. D2 es Confiabilidad, y Claridad es D5."""
        familia_2 = {r.reactivo_id for r in reactivos if r.dimension == 2}
        assert familia_2 == {"2.1", "2.2"}
        assert por_clave("confiabilidad").numero == 2
        assert de_reactivo("2.1").numero == 5
        assert de_reactivo("2.1").nombre == "Claridad de la oferta"


class TestNumeracionYZonas:
    def test_son_siete(self):
        assert DIMENSIONES_DEL_INDICE == len(DIMENSIONES) == 7

    def test_el_total_es_derivado_y_no_un_literal(self, monkeypatch):
        """Decía 5 mientras la lista de nombres de al lado decía otra cosa."""
        from segunlaia.scoring import dimensiones as mod
        assert mod.DIMENSIONES_DEL_INDICE == len(mod.DIMENSIONES)

    def test_numeracion_sin_huecos(self):
        assert [d.numero for d in DIMENSIONES] == list(range(1, 8))

    def test_las_publicas_son_un_PREFIJO_sin_salto(self):
        """La zona pública se lee de corrido, sin salto: así «las
        públicas» es un prefijo y no una lista con huecos."""
        assert [d.numero for d in publicas()] == [1, 2, 3, 4, 5, 6]
        assert [d.numero for d in privadas()] == [7]

    def test_cuales_son_privadas(self):
        assert {d.clave for d in privadas()} == {"riesgo_reputacional"}

    def test_la_ficha_de_hechos_es_publica(self):
        """5.1 y 5.2 (la «Ficha según las IA») son zona pública, y es la
        dimensión entera: no hay otro reactivo que se mueva con ella."""
        d = por_clave("consistencia_ficha")
        assert d.zona is PUBLICA and d.reactivos == ("5.1", "5.2")
        assert de_reactivo("5.1").zona is PUBLICA
        assert de_reactivo("5.2").zona is PUBLICA
        assert de_reactivo("3.1").zona is PRIVADA

    def test_la_zona_trae_su_MOTIVO_y_no_solo_la_etiqueta(self):
        """Quien muestre la etiqueta tiene que poder decir por qué, igual que
        con `PROCEDENCIA` en pesos.py."""
        assert "ADVERSO" in PRIVADA.motivo
        assert PUBLICA.motivo.strip() and PRIVADA.motivo.strip()
        assert PUBLICA.motivo != PRIVADA.motivo

    def test_la_dimension_vigente_es_visibilidad(self):
        assert VIGENTE.clave == "visibilidad"
        assert VIGENTE.reactivos == ("1.1",)


class TestApiEstable:
    """El panel importa esto desde fuera de `scoring`."""

    def test_por_clave_desconocida_dice_cuales_hay(self):
        with pytest.raises(ErrorDimensiones, match="visibilidad"):
            por_clave("inexistente")

    def test_de_reactivo_desconocido_levanta(self):
        with pytest.raises(ErrorDimensiones, match="9.9"):
            de_reactivo("9.9")

    def test_mapa_reactivos_es_consumible(self):
        m = mapa_reactivos()
        assert m["1.1"] == "visibilidad" and m["3.2"] == "riesgo_reputacional"
        assert len(m) == 13

    def test_descripcion_del_indice_nombra_las_siete(self):
        d = descripcion_del_indice()
        for x in DIMENSIONES:
            assert x.nombre in d
        assert "D7" in d


class TestRotuloDeCobertura:
    """«1 de las 7; las otras seis no están medidas» es el rótulo más
    importante que el panel tiene en pantalla."""

    def test_nombra_las_otras_seis(self):
        assert len(otras("visibilidad")) == 6
        assert all(d.clave != "visibilidad" for d in otras("visibilidad"))
        assert "Confiabilidad" in rotulo_cobertura("visibilidad")

    def test_si_la_fila_declara_otro_total_NO_las_enumera(self):
        """La guarda que traía el panel: una fila escrita contra otra versión
        del índice no se puede nombrar desde este mapa. Decir el número sin
        inventar nombres es mejor que nombrar mal."""
        assert otras("visibilidad", total_declarado=5) == ()
        texto = rotulo_cobertura("visibilidad", 5)
        assert "1 de 5" in texto
        assert "Confiabilidad" not in texto
        assert "no se pueden nombrar" in texto

    def test_con_el_total_correcto_si_las_enumera(self):
        assert len(otras("visibilidad", total_declarado=7)) == 6
        assert "Confiabilidad" in rotulo_cobertura("visibilidad", 7)
