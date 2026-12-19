"""Tests de la fórmula y de su rótulo.

Lo que se verifica acá no es que el hash sea un hash: es que **no exista un
camino para escribir una fila calculada con una fórmula y rotulada con otra**.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.formula import (
    AUSENTE, ErrorFormula, Formula, ReglaLista, TRAMOS_D22, TRAMOS_D49, Tramo,
    VIGENTE, vis_f1, vis_f2,
)


class TestLaTablaDeTramos:
    @pytest.mark.parametrize("pos,ch,esperado", [
        (1, 1, (100, 100)), (1, 99999, (100, 100)),
        (2, 1, (80, 100)), (3, 1, (60, 100)),
        (3, 99999, (60, 100)),          # los tres primeros son por RANGO
        (4, 1000, (40, 100)),           # borde exacto: mil entra
        (4, 1001, (20, 0)),             # mil y uno no
        (99, 500, (40, 100)),
        (99, 5000, (20, 0)),
        (None, None, AUSENTE),
    ])
    def test_la_tabla_de_D49_completa(self, pos, ch, esperado):
        assert vis_f2().evaluar(pos, ch) == esperado

    def test_el_corte_de_los_mil_caracteres_es_INCLUSIVO(self):
        """Un off-by-one acá mueve el 29 % de las menciones de tramo."""
        f = vis_f2()
        assert f.evaluar(4, 1000)[1] == 100
        assert f.evaluar(4, 1001)[1] == 0

    def test_mas_alla_de_los_mil_PUNTUA_pero_no_cuenta_de_presencia(self):
        """Es la razón de que `presencia` pase a `presencia_efectiva`: la
        marca aparece y vale 0."""
        pts, pres = vis_f2().evaluar(5, 5000)
        assert pts == 20 and pres == 0

    def test_la_formula_vieja_NO_mira_el_offset(self):
        f = vis_f1()
        assert f.evaluar(5, 10) == f.evaluar(5, 10 ** 6) == (40, 100)

    def test_posicion_cero_es_error_no_cero_puntos(self):
        with pytest.raises(ErrorFormula, match="1-based"):
            vis_f2().evaluar(0, 1)

    def test_pos_char_cero_es_error(self):
        """`pos_char` es 1-based en C10: 0 no es un offset que exista."""
        with pytest.raises(ErrorFormula, match="pos_char"):
            vis_f2().evaluar(1, 0)

    def test_una_marca_que_aparece_SIN_offset_es_error(self):
        with pytest.raises(ErrorFormula, match="obligatorio"):
            vis_f2().evaluar(1, None)

    def test_un_hueco_en_la_tabla_se_detecta_al_CONSTRUIR(self):
        """Y no en medio de una corrida de 427 marcas."""
        with pytest.raises(ErrorFormula, match="hueco"):
            dataclasses.replace(vis_f2(), tramos=(Tramo(1, 3, 100, 100),))

    def test_una_tabla_que_no_arranca_en_1_se_rechaza(self):
        with pytest.raises(ErrorFormula, match="posición 1"):
            dataclasses.replace(vis_f2(), tramos=(Tramo(2, None, 10, 100),))

    def test_tramo_invertido(self):
        with pytest.raises(ErrorFormula, match="invertido"):
            Tramo(5, 2, 10, 100)

    def test_presencia_fuera_de_rango(self):
        with pytest.raises(ErrorFormula, match="presencia"):
            Tramo(1, 1, 100, 150)


class TestLaHuellaCubreTodoLoQueMueveElNumero:
    """Si algo mueve el número y no mueve la huella, se puede escribir una
    fila que mide otra cosa con el mismo rótulo."""

    @pytest.mark.parametrize("campo,valor", [
        ("reactivos", ("1.1", "1.3")),
        ("tramos", TRAMOS_D22),
        ("escenario", "C"),
        ("pesos_declarados", (("chatgpt", 50.0), ("gemini", 50.0))),
        ("regla_lista", None),
        ("decimales", 2),
    ])
    def test_cambiar_cualquiera_cambia_la_huella(self, campo, valor):
        base = vis_f2()
        otra = dataclasses.replace(base, **{campo: valor})
        assert otra.huella != base.huella, f"{campo} no entra en la huella"
        assert otra.version != base.version

    def test_cambiar_la_regla_de_lista_cambia_la_huella(self):
        base = vis_f2()
        otra = dataclasses.replace(
            base, regla_lista=ReglaLista(2, 80, base.regla_lista.lexico))
        assert otra.huella != base.huella

    def test_la_NOTA_no_mueve_la_huella(self):
        """Es documentación: no mueve el número, así que no puede forzar un
        rótulo nuevo sobre filas idénticas."""
        base = vis_f2()
        assert dataclasses.replace(base, nota="otra cosa").huella == base.huella

    def test_la_huella_es_estable_entre_corridas(self):
        assert vis_f2().huella == vis_f2().huella

    def test_la_serializacion_va_con_las_CLAVES_ORDENADAS(self):
        """Hoy el dict ya se escribe en orden, así que sacar `sort_keys` no
        cambiaría ninguna huella — y por eso un mutante que lo saca sobrevive
        a cualquier test de resultado. Lo que protege es el FUTURO: el día que
        alguien agregue un campo en el medio, sin `sort_keys` todas las
        huellas se mueven sin que ninguna fórmula haya cambiado, y las filas
        ya escritas dejan de ser reproducibles.
        """
        import json
        claves = list(json.loads(vis_f2().canonico()))
        assert claves == sorted(claves)

    def test_la_serializacion_no_depende_del_locale_ni_del_unicode(self):
        """`ensure_ascii` fijo: una huella que cambia según cómo se codifique
        una tilde es una huella que no identifica nada."""
        c = vis_f2().canonico()
        assert c == c.encode("ascii").decode("ascii")

    def test_no_depende_del_ORDEN_del_dict_de_pesos(self):
        a = vis_f2()
        b = dataclasses.replace(
            a, pesos_declarados=tuple(reversed(a.pesos_declarados)))
        # El orden sí cambia la tupla, así que la huella cambia: la
        # canonicalización es de CLAVES, no de orden de tupla. Se fija para
        # que quede dicho que el constructor tiene que ordenar.
        assert a.pesos_declarados == tuple(sorted(a.pesos_declarados))
        assert b.huella != a.huella

    def test_las_dos_formulas_vivas_tienen_huellas_distintas(self):
        assert vis_f1().huella != vis_f2().huella

    def test_el_rotulo_es_compuesto_como_matcher_version(self):
        v = vis_f2().version
        assert v.startswith("vis-f2+f-")
        assert len(v.split("+f-")[1]) == 12

    def test_un_nombre_con_mas_rompe_el_formato_y_se_rechaza(self):
        with pytest.raises(ErrorFormula, match=r"\+"):
            dataclasses.replace(vis_f2(), nombre="vis+f2")


class TestLosPesosSalenDeLaHuellaYNoDelModulo:
    def test_la_formula_pondera_con_lo_que_rotula(self, monkeypatch):
        """Si alguien edita ESCENARIOS después de construir la fórmula, la
        fórmula tiene que seguir ponderando con lo que su huella declara —si
        no, el número se mueve sin que el rótulo se entere."""
        f = vis_f2()
        antes = f.pesos()
        monkeypatch.setitem(PESOS.ESCENARIOS, "D",
                            {"chatgpt": 99.0, "gemini": 1.0})
        assert f.pesos() == antes

    def test_los_pesos_normalizados_suman_uno(self):
        for e in PESOS.ESCENARIOS:
            assert sum(vis_f2(e).pesos().values()) == pytest.approx(1.0)

    def test_vis_f1_usa_los_pesos_HISTORICOS(self):
        """Tomarlos de ESCENARIOS daría una «fórmula vieja» con pesos nuevos,
        que no es ninguna de las dos."""
        assert dict(vis_f1().pesos_declarados)["google_ai_mode"] == 30.8
        assert dict(vis_f2("D").pesos_declarados)["google_ai_mode"] == 27.0


class TestElCorpusYLaVigente:
    def test_la_vigente_se_alimenta_SOLO_de_1_1(self):
        assert VIGENTE.reactivos == ("1.1",)

    def test_la_anterior_mezclaba_1_1_y_1_3(self):
        assert vis_f1().reactivos == ("1.1", "1.3")

    def test_una_formula_sin_reactivos_no_mide_nada(self):
        with pytest.raises(ErrorFormula, match="no mide nada"):
            dataclasses.replace(vis_f2(), reactivos=())

    def test_una_formula_sin_pesos_no_pondera_nada(self):
        with pytest.raises(ErrorFormula, match="no pondera"):
            dataclasses.replace(vis_f2(), pesos_declarados=())


class TestLosTresParametrosQueMuevenElNumeroEstanEnLaHuella:
    """`prominencia_derivada`, `incluir_copilot` y el léxico de D50 movían el
    número sin mover el rótulo. Los tres eran la misma forma de defecto que
    `formula.py` existe para impedir, y dos de ellos además eran **defaults**
    — el vector que ya costó `--matcher-version` y `UMBRAL_EMPATE_DEFAULT`."""

    def test_prominencia_derivada_esta_en_la_huella(self):
        a = vis_f2()
        b = dataclasses.replace(a, prominencia_derivada=False)
        assert a.huella != b.huella

    def test_incluir_copilot_esta_en_la_huella(self):
        a = vis_f2()
        b = dataclasses.replace(a, incluir_copilot=False)
        assert a.huella != b.huella

    def test_los_dos_son_OBLIGATORIOS_y_no_tienen_default(self):
        """Un valor que hay que escribir queda en el log; un default se
        hereda en silencio."""
        import inspect
        campos = {f.name: f for f in dataclasses.fields(Formula)}
        for n in ("prominencia_derivada", "incluir_copilot"):
            assert campos[n].default is dataclasses.MISSING, n
            assert campos[n].default_factory is dataclasses.MISSING, n

    def test_cuanto_vale_NO_APARECER_esta_en_la_huella(self):
        """`AUSENTE` define el puntaje de toda marca que no se nombra, que es
        la mayoría de las celdas. Es definición y no opción —nada la
        parametriza—, pero el modo de falla realista es una edición de la
        constante, y el default del campo se evalúa contra ella."""
        a = vis_f2()
        b = dataclasses.replace(a, ausente=(0, 50))
        assert a.huella != b.huella
        assert a.evaluar(None, None) == (0, 0)
        assert b.evaluar(None, None) == (0, 50)

    def test_el_lexico_de_D50_esta_en_la_huella(self):
        """El 2026-10-02 se editó `_ORDEN` —«líderes» dejó de contar como
        «lideró»—, cambió qué respuestas tienen lista, y la huella salió
        idéntica porque `ReglaLista` sólo llevaba los dos umbrales."""
        from segunlaia.scoring import listas
        a = vis_f2()
        b = dataclasses.replace(
            a, regla_lista=ReglaLista(a.regla_lista.min_items,
                                      a.regla_lista.max_item,
                                      "otro-lexico"))
        assert a.huella != b.huella
        assert a.regla_lista.lexico == listas.huella_lexico()

    def test_el_lexico_se_DERIVA_de_los_patrones_compilados(self):
        """No es una constante que haya que acordarse de subir: si alguien
        edita un patrón, la huella cambia sola."""
        from segunlaia.scoring import listas
        antes = listas.huella_lexico()
        original = listas._ORDEN
        try:
            import re
            listas._ORDEN = re.compile(r"\bjamas\b")
            assert listas.huella_lexico() != antes
        finally:
            listas._ORDEN = original
        assert listas.huella_lexico() == antes

    def test_los_FLAGS_de_un_regex_entran_tambien(self):
        """`re.IGNORECASE` prendido o apagado cambia qué listas existen y el
        patrón se ve igual."""
        from segunlaia.scoring import listas
        import re
        antes = listas.huella_lexico()
        original = listas._ORDEN
        try:
            listas._ORDEN = re.compile(original.pattern)   # sin IGNORECASE
            assert listas.huella_lexico() != antes
        finally:
            listas._ORDEN = original

    def test_con_escenario_NO_pierde_los_campos_nuevos(self):
        """El modo de falla que `con_escenario` cierra: `ranking.py`
        re-listaba siete kwargs para armar la fórmula de cada escenario, y un
        campo nuevo se habría ido al default sin que nada se ponga rojo."""
        base = dataclasses.replace(vis_f2(), prominencia_derivada=False,
                                   incluir_copilot=False)
        otro = base.con_escenario("A")
        assert otro.prominencia_derivada is False
        assert otro.incluir_copilot is False
        assert otro.regla_lista == base.regla_lista
        assert otro.escenario == "A" and otro.version != base.version


class TestD2Confiabilidad:
    """`conf-f1` reusa la maquinaria de D1 tal cual: lo único que cambia es
    el corpus. Por eso el rótulo tiene que distinguirse SOLO."""

    def test_el_rotulo_se_distingue_sin_que_nadie_se_acuerde(self):
        """Todo igual salvo `reactivos`, y `reactivos` entra en la huella."""
        from segunlaia.scoring.formula import conf_f1
        v, c = vis_f2(), conf_f1()
        assert v.tramos == c.tramos
        assert v.regla_lista == c.regla_lista
        assert v.pesos_declarados == c.pesos_declarados
        assert v.decimales == c.decimales
        assert v.prominencia_derivada == c.prominencia_derivada
        assert v.incluir_copilot == c.incluir_copilot
        assert v.reactivos == ("1.1",) and c.reactivos == ("1.3",)
        assert v.huella != c.huella
        assert c.version.startswith("conf-f1+f-")

    def test_una_fila_de_D2_no_puede_pisar_una_de_D1(self):
        from segunlaia.scoring.formula import conf_f1
        from segunlaia.scoring.indice_bq import Clave
        comun = dict(run_id="r", matcher_version="m", brand_id="b",
                     category_id="c", confianza="90")
        a = Clave(formula=vis_f2(), dimension="visibilidad", **comun)
        b = Clave(formula=conf_f1(), dimension="confiabilidad", **comun)
        assert a.dimension_id != b.dimension_id

    def test_es_la_FORMULA_la_que_las_separa_y_no_solo_la_dimension(self):
        """**Encontrado por mutación.** El test de arriba pasaba igual con
        `formula_version` FUERA del hash, porque las dos claves también
        difieren en `dimension`. Probaba que dos filas distintas tienen ids
        distintos, que es otra cosa.

        Acá cambia **solo la fórmula**: misma dimensión, misma marca, misma
        categoría, mismo escenario. Es el caso real que importa — recalcular
        D1 con la definición nueva de `prominencia` que el equipo tiene abierta.
        """
        from segunlaia.scoring.indice_bq import Clave
        comun = dict(run_id="r", matcher_version="m", brand_id="b",
                     category_id="c", dimension="visibilidad", confianza="90")
        a = Clave(formula=vis_f2(), **comun)
        b = Clave(formula=dataclasses.replace(vis_f2(),
                                              prominencia_derivada=False),
                  **comun)
        assert a.escenario_pesos == b.escenario_pesos
        assert a.formula_version != b.formula_version
        assert a.dimension_id != b.dimension_id

    def test_la_CONFIANZA_tambien_separa(self):
        """El agujero que el operador especificó y yo encontré: la vara con la que se
        rankea no estaba en la identidad. Poblar al 90 % y después al 95 %
        daba el MISMO id con `posicion_categoria` distinta."""
        from segunlaia.scoring.indice_bq import Clave
        comun = dict(run_id="r", matcher_version="m", brand_id="b",
                     category_id="c", dimension="visibilidad",
                     formula=vis_f2())
        assert (Clave(confianza="90", **comun).dimension_id
                != Clave(confianza="95", **comun).dimension_id)

    def test_una_confianza_que_nadie_mide_no_se_puede_rotular(self):
        from segunlaia.scoring.indice_bq import Clave, ErrorIndice
        with pytest.raises(ErrorIndice, match="confianza"):
            Clave(run_id="r", matcher_version="m", brand_id="b",
                  category_id="c", dimension="visibilidad",
                  formula=vis_f2(), confianza="80")


class TestDeDimensionCruzaCodigoContraElYaml:
    """**Este cruce sí es genuino.** Los reactivos de la fórmula están
    declarados en código y los de la dimensión salen del YAML, así que no es
    el archivo comparado consigo mismo. Es, de hecho, lo que reemplaza a lo
    que el cruce mapa-contra-batería podía hacer antes de que el mapa pasara
    a salir del YAML."""

    def test_las_dos_que_se_calculan_cierran(self):
        from segunlaia.scoring.formula import de_dimension
        assert de_dimension("visibilidad").reactivos == ("1.1",)
        assert de_dimension("confiabilidad").reactivos == ("1.3",)

    def test_si_el_YAML_mueve_el_reactivo_y_nadie_toca_la_formula_SE_CAE(self):
        from segunlaia.scoring import dimensiones as DIM
        from segunlaia.scoring.formula import de_dimension
        falso = DIM.Dimension(2, "confiabilidad", "Confiabilidad", ("1.2",),
                              DIM.NIVEL_CATEGORIA, DIM.PUBLICA)
        otras = tuple(d for d in DIM.DIMENSIONES if d.clave != "confiabilidad")
        try:
            DIM.DIMENSIONES = otras + (falso,)
            with pytest.raises(ErrorFormula, match="el corpus está adentro|"
                                                   "el YAML dice"):
                de_dimension("confiabilidad")
        finally:
            DIM.DIMENSIONES = otras[:1] + (
                DIM.Dimension(2, "confiabilidad", "Confiabilidad", ("1.3",),
                              DIM.NIVEL_CATEGORIA, DIM.PUBLICA),) + otras[1:]

    def test_una_dimension_SIN_formula_no_devuelve_un_default(self):
        """D4 no tiene fórmula. Devolver «algo» produciría un número con un
        rótulo plausible."""
        from segunlaia.scoring.formula import de_dimension
        with pytest.raises(ErrorFormula, match="todavía no tiene fórmula"):
            de_dimension("recomendacion_dirigida")

    def test_una_dimension_que_NO_EXISTE_levanta_del_mapa(self):
        from segunlaia.scoring.dimensiones import ErrorDimensiones
        from segunlaia.scoring.formula import de_dimension
        with pytest.raises(ErrorDimensiones):
            de_dimension("inventada")
