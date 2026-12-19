"""Tests del detector de enumeraciones coordinadas (D50).

Los casos positivos y negativos salen de texto REAL de `alpha-v1-20260919`,
no inventado: la regla se definió mirando ese corpus y un fixture inventado
confirmaría la regla contra sí misma.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring.listas import (
    ErrorListas, MAX_ITEM, MIN_ITEMS, Span, enumeraciones, grupos_de_lista,
)


def men(texto, *nombres):
    """`{id: (pos_char 1-based, largo)}` buscando cada nombre en el texto."""
    out = {}
    for n in nombres:
        i = texto.index(n)
        out[n.lower().replace(" ", "-")] = (i + 1, len(n))
    return out


class TestListasPlanasReales:
    """Texto real. Acá el modelo NO ordenó, y D50 dice que empatan."""

    def test_lista_simple_con_y_final(self):
        t = "Las principales aerolineas en Chile son LATAM, SKY y JetSMART."
        g = grupos_de_lista(t, men(t, "LATAM", "SKY", "JetSMART"))
        assert g == (frozenset({"latam", "sky", "jetsmart"}),)

    def test_con_enfasis_markdown_alrededor(self):
        t = ("Las **principales companias** suelen ser **Entel**, "
             "**Movistar**, **Claro** y **WOM**.")
        g = grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro", "WOM"))
        assert g == (frozenset({"entel", "movistar", "claro", "wom"}),)

    def test_la_y_DENTRO_de_un_nombre_no_parte_la_lista(self):
        """«Concha y Toro» aporta una conjunción. Sin enmascarar la mención,
        el nombre de la marca decide si su propia lista existe."""
        t = "Son CCU, Embonor, Andina, Watts y Concha y Toro en el mercado"
        g = grupos_de_lista(t, men(t, "CCU", "Embonor", "Andina", "Watts",
                                   "Concha y Toro"))
        assert len(g) == 1 and len(g[0]) == 5

    def test_un_digito_DENTRO_de_un_nombre_no_descalifica(self):
        t = "Los canales son Chilevision, Mega, Canal 13 y TVN hoy"
        g = grupos_de_lista(t, men(t, "Chilevision", "Mega", "Canal 13", "TVN"))
        assert len(g) == 1 and len(g[0]) == 4

    def test_con_preambulo_largo_antes_del_primer_item(self):
        """El primer ítem arrastra la oración entera; el tramo igual tiene
        que arrancar en la primera mención."""
        t = ("Las principales companias que dominan el mercado de bebidas en "
             "Chile hoy son CCU, Embonor, Andina y Watts.")
        g = grupos_de_lista(t, men(t, "CCU", "Embonor", "Andina", "Watts"))
        assert len(g) == 1 and len(g[0]) == 4


class TestDondeElModeloSI_Ordeno:
    """La exclusión que hace el trabajo fino. Empatar acá borraría
    información: es el error inverso del que D50 vino a arreglar."""

    def test_lidero_y_seguida_por_NO_es_lista_plana(self):
        t = ("En participacion de mercado, LarrainVial lidero con un 23,8 %, "
             "seguida por BTG Pactual con 17,4 % y Banchile con 15 %.")
        assert grupos_de_lista(
            t, men(t, "LarrainVial", "BTG Pactual", "Banchile")) == ()

    def test_liderado_por_seguido_de_NO_es_lista_plana(self):
        t = ("El crecimiento fue liderado por Confuturo, seguido de BICE "
             "Vida, SURA, Camara y BNP Paribas.")
        assert grupos_de_lista(t, men(t, "Confuturo", "BICE Vida", "SURA")) == ()

    def test_porcentajes_entre_los_items_NO_es_lista_plana(self):
        """Los números traen el orden adentro: 35 > 26 > 16 es un ranking."""
        t = "Compran en AliExpress (35%), Temu (26%) y Shein (16%) sobre todo."
        assert grupos_de_lista(t, men(t, "AliExpress", "Temu", "Shein")) == ()

    def test_luego_y_despues_tampoco(self):
        t = "Encabeza Falabella, luego Ripley y despues Paris en el mercado."
        assert grupos_de_lista(t, men(t, "Falabella", "Ripley", "Paris")) == ()


class TestLosLimitesDeLaDefinicion:
    def test_una_lista_NUMERADA_no_es_la_misma_oracion(self):
        t = "1. Cruz Verde\n2. Ahumada\n3. Salcobrand"
        assert grupos_de_lista(t, men(t, "Cruz Verde", "Ahumada",
                                      "Salcobrand")) == ()

    def test_items_en_lineas_distintas_no_cuentan(self):
        t = "- Entel\n- Movistar\n- Claro y WOM"
        g = grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro", "WOM"))
        assert all("entel" not in x for x in g)

    def test_un_par_sin_coma_NO_entra_con_el_minimo_vigente(self):
        """«comas y una y final» exige al menos una coma. Es la lectura
        literal del criterio; el costo está medido y reportado."""
        t = "Los lideres son Adidas y Nike en el mercado chileno."
        assert grupos_de_lista(t, men(t, "Adidas", "Nike")) == ()
        assert len(grupos_de_lista(t, men(t, "Adidas", "Nike"),
                                   min_items=2)) == 1

    def test_conjuncion_REPETIDA_sin_comas_no_es_enumeracion(self):
        """«comas Y una y final»: los separadores de en medio tienen que ser
        comas. «A y B y C» es coordinación repetida, no una enumeración."""
        t = "Son Entel y Movistar y Claro en el mercado."
        assert grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro")) == ()

    def test_un_salto_de_linea_CORTA_la_oracion(self):
        """Un ítem de lista no está en la misma oración que el siguiente, que
        es exactamente lo que «dentro de la misma oración» quiere decir."""
        t = "Entel\nMovistar, Claro y WOM"
        g = grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro", "WOM"))
        assert g == (frozenset({"movistar", "claro", "wom"}),)
        assert all("entel" not in x for x in g)

    def test_sin_y_final_no_es_enumeracion_coordinada(self):
        t = "Hay varias: Entel, Movistar, Claro, WOM, otras."
        assert grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro")) == ()

    def test_un_grupo_de_UNA_marca_no_es_un_grupo(self):
        """Empatar con nadie no es información."""
        t = "Entre pan, queso y Entel no hay relacion."
        assert grupos_de_lista(t, men(t, "Entel")) == ()

    def test_una_marca_cae_en_UN_SOLO_grupo(self):
        t = ("Son Entel, Movistar y Claro. Tambien Entel, VTR y Mundo "
             "compiten.")
        g = grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro"))
        apariciones = sum(1 for x in g if "entel" in x)
        assert apariciones <= 1

    def test_la_oracion_corta_en_el_punto(self):
        t = "El primero es Entel. Despues vienen Movistar, Claro y WOM."
        g = grupos_de_lista(t, men(t, "Entel", "Movistar", "Claro", "WOM"))
        assert g and "entel" not in g[0]


class TestGuardas:
    def test_pos_char_cero_se_rechaza(self):
        """C10 es 1-based: 0 no es un offset que la tabla pueda contener."""
        with pytest.raises(ErrorListas, match="1-based"):
            grupos_de_lista("Entel, Claro y WOM", {"a": (0, 5)})

    def test_min_items_menor_a_dos_no_tiene_sentido(self):
        with pytest.raises(ErrorListas, match="≥2"):
            enumeraciones("x", [], min_items=1)

    def test_tope_de_item_imposible(self):
        with pytest.raises(ErrorListas, match="tope"):
            enumeraciones("x", [], max_item=0)

    def test_span_invertido(self):
        with pytest.raises(ErrorListas, match="imposible"):
            Span(10, 2)

    def test_texto_vacio_no_rompe(self):
        assert grupos_de_lista("", {}) == ()

    def test_los_parametros_vigentes_son_los_declarados(self):
        assert MIN_ITEMS == 3 and MAX_ITEM == 80
