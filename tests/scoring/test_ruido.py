"""Tests del detector de ruido de Copilot (`copilot-ruido-v1`).

Un test por regla y por caso de borde de la variante E de la limpieza de
Copilot.

Fixtures, de dos orígenes y ninguno toca BigQuery:

* **Ejemplos versionados:** los 3 ítems de Copilot escritos a mano de
  `tests/fixtures/apify/microsoft-copilot-search-scraper/*.ejemplo.json`, con
  la forma de los de la sonda del 2026-09-21 (tarjetas encadenadas, etiqueta
  sin duplicar, sin fuentes), pasados por `normalize_sources` como en
  producción.
* **Sintéticas:** literales de este archivo. Los patrones salen de los
  ejemplos textuales de la propuesta. Las 660 respuestas de la propuesta viven
  solo en BigQuery y en un archivo local fuera del repo: sus cifras NO se
  verifican aquí (ver el PR).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from segunlaia.config import Brand
from segunlaia.models import normalize_sources
from segunlaia.scoring.menciones import MatcherAlias
from segunlaia.scoring.ruido import _normalizar
from segunlaia.scoring.ruido import (
    ENCADENADA_MAX, HUECO_MAX_LINEAS, TIPO_TARJETA, TIPO_WIDGET_HUECO,
    TIPO_WIDGET_PLANTILLA, VERSION, analizar_ruido, enmascarar_ruido,
    ruido_copilot,
)

SONDA = (Path(__file__).resolve().parents[1] / "fixtures" / "apify"
         / "microsoft-copilot-search-scraper")


def src(*titulos):
    return [{"title": t, "url": "https://x.example/" + str(i)}
            for i, t in enumerate(titulos)]


def span(texto, desde, hasta_incl=None):
    """(ini, fin) de la primera aparición de `desde` hasta el fin de `hasta_incl`."""
    a = texto.index(desde)
    b = (texto.index(hasta_incl, a) + len(hasta_incl)) if hasta_incl else a + len(desde)
    return a, b


def textos(texto, intervalos):
    return [texto[a:b] for a, b, _ in intervalos]


def item(nombre):
    d = json.loads((SONDA / f"{nombre}.ejemplo.json").read_text(encoding="utf-8"))
    return d["text"].strip(), normalize_sources(d["sources"])


def marca(brand_id, name):
    return Brand(brand_id=brand_id, name=name, aliases=[], category_id="c",
                 segmento="B2C", riesgo_matching="bajo")


# --------------------------------------------------------------------------
# Versión y forma de la salida
# --------------------------------------------------------------------------

class TestForma:
    def test_constantes_de_la_propuesta(self):
        # Fijadas con el número literal: los otros tests las importan y una
        # constante mutada se movería con ellos.
        from segunlaia.scoring import ruido as r
        assert (r.TITULO_MIN, r.ETIQUETA_MIN, r.ETIQUETA_MAX, r.ENCADENADA_MAX,
                r.HUECO_MAX_LINEAS, r._VENTANA) == (8, 3, 80, 40, 80, 160)

    def test_version(self):
        assert VERSION == "copilot-ruido-v1"
        assert analizar_ruido("hola", []).version == "copilot-ruido-v1"

    @pytest.mark.parametrize("texto,fuentes", [
        (None, None), ("", []), ("sin ruido alguno", []),
        ("sin ruido alguno", src("Un titulo cualquiera")),
    ])
    def test_sin_ruido_o_entradas_vacias(self, texto, fuentes):
        assert ruido_copilot(texto, fuentes) == []
        assert analizar_ruido(texto, fuentes).tarjetas_sin_resolver == []

    def test_sources_degenerados_no_rompen(self):
        t = "X+1X. Un titulo largo"
        malas = [None, [], [{"title": None}], [{}], [{"title": 5}], ["texto"],
                 [{"title": "corto"}]]
        for s in malas:
            assert ruido_copilot(t, s) == []

    def test_ruido_copilot_es_la_lista_de_analizar(self):
        t = "Dato.Diario UnoDiario Uno. Ranking de bancos 2026"
        s = src("Ranking de bancos 2026")
        assert ruido_copilot(t, s) == analizar_ruido(t, s).intervalos

    def test_no_muta_las_entradas_y_es_determinista(self):
        t = "Dato.Diario UnoDiario Uno. Ranking de bancos 2026"
        s = src("Ranking de bancos 2026")
        antes = copy.deepcopy(s)
        a = ruido_copilot(t, s)
        assert ruido_copilot(t, s) == a and s == antes

    def test_intervalos_ordenados_sin_solape_y_dentro_del_texto(self):
        t, s = item("cl-afp")
        iv = ruido_copilot(t, s)
        assert len(iv) >= 2
        for (a, b, _), (c, d, _) in zip(iv, iv[1:]):
            assert 0 <= a < b <= c < d <= len(t)

    def test_fin_es_exclusivo_y_el_enmascarado_preserva_el_largo(self):
        t = "Dato.Diario UnoDiario Uno. Ranking de bancos 2026 fin"
        iv = ruido_copilot(t, src("Ranking de bancos 2026"))
        m = enmascarar_ruido(t, iv)
        assert len(m) == len(t)
        assert m == "Dato." + " " * (len(t) - len("Dato.") - len(" fin")) + " fin"

    def test_enmascarar_conserva_saltos_de_linea(self):
        assert enmascarar_ruido("ab\ncd", [(0, 5, "x")]) == "  \n  "


# --------------------------------------------------------------------------
# Regla 1 y 3: tarjeta con etiqueta duplicada
# --------------------------------------------------------------------------

class TestTarjetaEtiquetaDuplicada:
    TIT = "Ranking de bancos 2026"

    def test_etiqueta_con_mas_n(self):
        t = f"Texto citado.atencionchilena.cl+3atencionchilena.cl. {self.TIT} y sigue"
        iv = ruido_copilot(t, src(self.TIT))
        assert iv == [(*span(t, "atencionchilena.cl+3", self.TIT), TIPO_TARJETA)]
        assert t[:iv[0][0]] == "Texto citado."
        assert t[iv[0][1]:] == " y sigue"

    def test_etiqueta_sin_mas_n(self):
        t = f"Dato.Diario UnoDiario Uno. {self.TIT}"
        iv = ruido_copilot(t, src(self.TIT))
        assert textos(t, iv) == [f"Diario UnoDiario Uno. {self.TIT}"]

    def test_borra_de_la_etiqueta_al_fin_del_titulo_no_mas_alla(self):
        t = f"Dato.RankiaRankia. {self.TIT} Otra frase real."
        (a, b, _), = ruido_copilot(t, src(self.TIT))
        assert t[a:b].startswith("RankiaRankia.") and t[a:b].endswith(self.TIT)
        assert t[b:] == " Otra frase real."

    def test_toma_la_etiqueta_mas_larga(self):
        # «Diario Financiero» duplicado: no basta con duplicar «Financiero».
        t = f"Dato.Diario Financiero+1Diario Financiero. {self.TIT}"
        (a, _, _), = ruido_copilot(t, src(self.TIT))
        assert t[a:].startswith("Diario Financiero+1")

    def test_etiqueta_maxima_80_y_minima_3(self):
        largo = "L" * 80
        t = f"x.{largo}{largo}. {self.TIT}"
        (a, _, _), = ruido_copilot(t, src(self.TIT))
        assert t[a] == "L" and a == 2
        demasiado = "L" * 81
        t2 = f"x.{demasiado}{demasiado}. {self.TIT}"
        (a2, _, _), = ruido_copilot(t2, src(self.TIT))
        assert a2 == 4  # tope 80: la X de 80 L se repite desde el 5.º carácter
        t3 = f"x.abab. {self.TIT}"  # etiqueta de 2 caracteres: no cuenta
        assert ruido_copilot(t3, src(self.TIT)) == []

    def test_titulo_repetido_se_borra_cada_vez(self):
        t = (f"Uno.AAAAAA+1AAAAAA. {self.TIT} medio texto real."
             f"Dos.BBBBB+2BBBBB. {self.TIT} fin.")
        iv = ruido_copilot(t, src(self.TIT))
        assert len(iv) == 2
        assert all(x.endswith(self.TIT) for x in textos(t, iv))
        assert "medio texto real." not in "".join(textos(t, iv))

    def test_titulo_de_menos_de_8_caracteres_no_se_busca(self):
        corto = "Top 2026"  # 8: entra
        assert len(corto) == 8
        t = f"x.ZZZZ+1ZZZZ. {corto}"
        assert len(ruido_copilot(t, src(corto))) == 1
        asi_no = "Top 26"
        t2 = f"x.ZZZZ+1ZZZZ. {asi_no}"
        assert ruido_copilot(t2, src(asi_no)) == []

    def test_titulo_prefijo_de_otro_gana_el_mas_largo(self):
        corto = "Mejores agencias de Chile"
        largo = "Mejores agencias de Chile para 2026"
        t = f"x.AAAAA+1AAAAA. {largo} fin"
        (a, b, _), = ruido_copilot(t, src(corto, largo))
        assert t[a:b].endswith(largo) and t[b:] == " fin"

    def test_el_titulo_tiene_que_ser_de_sources_de_la_misma_fila(self):
        t = f"x.AAAAA+1AAAAA. {self.TIT}"
        assert ruido_copilot(t, src("Otro titulo distinto aqui")) == []


# --------------------------------------------------------------------------
# Tarjetas encadenadas, sin punto, sin resolver (los bordes de la propuesta)
# --------------------------------------------------------------------------

class TestEncadenadas:
    T1 = "Caja de Compensación Chile 2026"
    T2 = "Cajas de Compensación: comparativo"
    T3 = "Qué son las cajas | BBCL Contigo | BioBioChile"

    def test_ejemplo_de_la_propuesta(self):
        # `…afiliación.atencionchilena.cl+3atencionchilena.cl. Caja de
        # Compensación Chile 2026…Rankia Chile. Cajas de…BioBioChile. Qué son…`
        t = (f"Requisitos de afiliación.atencionchilena.cl+3atencionchilena.cl. "
             f"{self.T1}Rankia Chile. {self.T2}BioBioChile. {self.T3}\n\nSigue.")
        iv = ruido_copilot(t, src(self.T1, self.T2, self.T3))
        a = t.index("atencionchilena.cl+3")
        assert iv == [(a, t.index("\n\nSigue."), TIPO_TARJETA)]
        assert "Rankia Chile" in t[iv[0][0]:iv[0][1]]  # la etiqueta no duplicada se traga

    def test_tarjeta_encadenada_con_etiqueta_simple(self):
        t = f"Dato.AAA+1AAA. {self.T1}Rankia Chile. {self.T2} fin"
        (a, b, _), = ruido_copilot(t, src(self.T1, self.T2))
        assert t[a:b].startswith("AAA+1AAA") and t[a:b].endswith(self.T2)

    def test_encadenada_hasta_40_caracteres(self):
        etiqueta = "abcdefghijklmnopqrstuvwxyz0123456789ABCD"[:ENCADENADA_MAX]  # sin repeticiones
        t = f"Dato.AAA+1AAA. {self.T1}{etiqueta}. {self.T2} fin"
        assert textos(t, ruido_copilot(t, src(self.T1, self.T2)))[0].endswith(self.T2)
        assert len(ruido_copilot(t, src(self.T1, self.T2))) == 1
        # Con 41 la etiqueta ya no se considera parte de la tarjeta.
        t2 = f"Dato.AAA+1AAA. {self.T1}{etiqueta}E. {self.T2} fin"
        r = analizar_ruido(t2, src(self.T1, self.T2))
        assert textos(t2, r.intervalos) == [f"AAA+1AAA. {self.T1}"]
        assert len(r.tarjetas_sin_resolver) == 1

    @pytest.mark.parametrize("corte", ["|", "\n"])
    def test_no_encadena_a_traves_de_pipe_ni_salto(self, corte):
        t = f"Dato.AAA+1AAA. {self.T1}Rankia{corte}Chile. {self.T2} fin"
        r = analizar_ruido(t, src(self.T1, self.T2))
        assert textos(t, r.intervalos) == [f"AAA+1AAA. {self.T1}"]
        assert [t[a:b] for a, b in r.tarjetas_sin_resolver] == [self.T2]

    def test_la_etiqueta_duplicada_tiene_prioridad_sobre_el_encadenado(self):
        # Antes (versión descartada) la prosa «Expansión acelerada en RM» entre
        # dos tarjetas se tragaba como etiqueta encadenada.
        t = (f"Dato.AAA+1AAA. {self.T1}Expansión acelerada en RM BioBioChile"
             f"BioBioChile. {self.T2} fin")
        iv = ruido_copilot(t, src(self.T1, self.T2))
        assert textos(t, iv) == [f"AAA+1AAA. {self.T1}",
                                 f"BioBioChileBioBioChile. {self.T2}"]
        assert "Expansión acelerada en RM" not in "".join(textos(t, iv))

    def test_titulos_contiguos_no_se_descartan(self):
        t1, t2 = "Primer titulo largo. ", "Segundo titulo largo"
        t = f"Dato.AAAA+1AAAA. {t1}{t2}"
        r = analizar_ruido(t, src(t1, t2))
        assert [t[a:b] for a, b in r.tarjetas_sin_resolver] == [t2]

    def test_titulos_solapados_gana_el_que_empieza_antes(self):
        a_ = "Ranking. Mejores bancos de Chile"
        b_ = "Mejores bancos de Chile 2026"
        t = f"Dato.AAAA+1AAAA. {a_} 2026"
        r = analizar_ruido(t, src(a_, b_))
        assert textos(t, r.intervalos) == [f"AAAA+1AAAA. {a_}"]
        assert r.tarjetas_sin_resolver == []

    def test_titulo_pegado_al_anterior_sin_etiqueta_no_se_encadena(self):
        # «. » directamente tras un título: etiqueta vacía, no hay qué borrar.
        t = f"Dato.AAA+1AAA. {self.T1}. {self.T2} fin"
        r = analizar_ruido(t, src(self.T1, self.T2))
        assert textos(t, r.intervalos) == [f"AAA+1AAA. {self.T1}"]
        assert [t[a:b] for a, b in r.tarjetas_sin_resolver] == [self.T2]

    def test_el_punto_de_la_etiqueta_no_es_un_comodin(self):
        # «ab.cl» no es duplicado de «abXcl»: el patrón se escapa.
        t = f"Dato.abXclab.cl. {self.T1} fin"
        r = analizar_ruido(t, src(self.T1))
        assert r.intervalos == [] and len(r.tarjetas_sin_resolver) == 1

    def test_dup_que_empezaria_dentro_de_la_tarjeta_previa_se_encadena(self):
        t1 = "Mejores agencias de Chile Baz"
        t = f"Dato.AAA+1AAA. {t1}BazBaz. {self.T2} fin"
        iv = ruido_copilot(t, src(t1, self.T2))
        assert len(iv) == 1 and t[iv[0][1] - len(self.T2):iv[0][1]] == self.T2
        a, b, _ = iv[0]
        assert t[:a] == "Dato." and t[b:] == " fin"


class TestResiduosQueNoSeLimpian:
    TIT = "Ranking de bancos 2026"

    def test_titulo_sin_punto_antes_es_prosa_y_no_se_reporta(self):
        # (iii) nombres de lugar en prosa: borrarlos sería un falso positivo.
        t = f"Visita {self.TIT} hoy"
        r = analizar_ruido(t, src(self.TIT))
        assert r.intervalos == [] and r.tarjetas_sin_resolver == []

    def test_titulo_al_inicio_del_texto(self):
        r = analizar_ruido(self.TIT + " abre", src(self.TIT))
        assert r.intervalos == [] and r.tarjetas_sin_resolver == []

    def test_etiqueta_unica_sin_duplicar_se_senala_y_no_se_borra(self):
        # (i) título que sí está pero sin etiqueta duplicada ni tarjeta previa.
        t = f"Prosa real. Solo una etiqueta. {self.TIT} fin"
        r = analizar_ruido(t, src(self.TIT))
        assert r.intervalos == []
        assert [t[a:b] for a, b in r.tarjetas_sin_resolver] == [self.TIT]

    def test_titulo_ausente_o_truncado_en_sources_no_cierra_el_borrado(self):
        t = f"Dato.AAAAA+1AAAAA. {self.TIT} extra de la tarjeta"
        assert ruido_copilot(t, src("Ranking de bancos 2026 extra de la tarjeta XX")) == []
        assert ruido_copilot(t, []) == []

    def test_resueltas_no_aparecen_entre_las_sin_resolver(self):
        t = f"Dato.AAAAA+1AAAAA. {self.TIT} fin"
        assert analizar_ruido(t, src(self.TIT)).tarjetas_sin_resolver == []


# --------------------------------------------------------------------------
# Tarjeta dentro de una tabla (pipe de apertura)
# --------------------------------------------------------------------------

class TestTarjetaEnTabla:
    TIT = "Merco realiza el primer ranking | Tele 13"

    def test_tarjeta_a_mitad_de_celda_no_toca_los_pipes(self):
        t = (f"| Clínica | Fortalezas |\n| --- | --- |\n"
             f"| **Alemana** | Líder.metamodelo.cl+1metamodelo.cl. {self.TIT} | Costos |")
        (a, b, _), = ruido_copilot(t, src(self.TIT))
        assert t[a:b] == f"metamodelo.cl+1metamodelo.cl. {self.TIT}"
        assert t[b:] == " | Costos |"

    def test_tarjeta_que_ocupa_la_celda_entera_incluye_el_pipe_de_apertura(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| A | B |\n| --- | --- |\n| Dato | bigbuda.clbigbuda.cl. {tit} |\n"
        (a, b, _), = ruido_copilot(t, src(tit))
        assert t[a:b] == f"| bigbuda.clbigbuda.cl. {tit}"
        assert t[b:] == " |\n"

    def test_celda_entera_al_final_del_texto(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| Dato | bigbuda.clbigbuda.cl. {tit}"
        (a, b, _), = ruido_copilot(t, src(tit))
        assert t[a:b].startswith("| bigbuda") and b == len(t)

    def test_pipe_de_apertura_solo_si_la_celda_cierra_justo_despues(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| Dato | bigbuda.clbigbuda.cl. {tit} sigue texto |"
        (a, _, _), = ruido_copilot(t, src(tit))
        assert t[a:].startswith("bigbuda")  # sin `|` de apertura

    def test_celda_entera_que_cierra_con_salto_de_linea_sin_pipe(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| Dato | bigbuda.clbigbuda.cl. {tit}\nsigue"
        (a, b, _), = ruido_copilot(t, src(tit))
        assert t[a:b].startswith("| bigbuda") and t[b:] == "\nsigue"

    def test_pipe_con_dos_espacios_de_separacion_si_se_incluye(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| Dato |  bigbuda.clbigbuda.cl. {tit} |"
        (a, _, _), = ruido_copilot(t, src(tit))
        assert t[a:].startswith("|  bigbuda")

    def test_pipe_lejano_no_se_incluye(self):
        tit = "Mejores agencias de publicidad 2026"
        t = f"| Dato |   bigbuda.clbigbuda.cl. {tit} |"
        (a, _, _), = ruido_copilot(t, src(tit))
        assert t[a:].startswith("bigbuda")

    def test_la_tabla_queda_con_el_ancho_del_encabezado(self):
        # Medido por el predicado de la propuesta: celdas de más por el `|`
        # del título. Tras enmascarar desaparece el desajuste.
        t = (f"| Clínica | Notas |\n| --- | --- |\n"
             f"| Alemana | Líder.metamodelo.cl+1metamodelo.cl. {self.TIT} |\n"
             f"| Santa María | Buena |")
        crudo = [_ncols(l) for l in t.split("\n")]
        assert crudo[2] != crudo[0]
        m = enmascarar_ruido(t, ruido_copilot(t, src(self.TIT)))
        enmascarado = [_ncols(l) for l in m.split("\n")]
        assert len(set(enmascarado)) == 1


def _ncols(linea):
    import re
    s = linea.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") else s
    return len(re.split(r"(?<!\\)\|", s))


# --------------------------------------------------------------------------
# Regla 2a: líneas de plantilla del widget de mapa
# --------------------------------------------------------------------------

class TestWidgetPlantilla:
    @pytest.mark.parametrize("linea", [
        "Use Ctrl + scroll to zoom the map",
        "Use two fingers to move the map",
        "© 2026 TomTom",
        "© 2025 TomTom, © 2025 Microsoft Corporation",
        "[Directions](https://www.bing.com/maps/directions?rtp=pos.-33_-70)",
    ])
    def test_cada_linea_de_plantilla(self, linea):
        t = f"Antes del mapa.\n{linea}\nDespués del mapa."
        iv = ruido_copilot(t, [])
        assert iv == [(len("Antes del mapa.\n"), len("Antes del mapa.\n") + len(linea),
                       TIPO_WIDGET_PLANTILLA)]

    def test_linea_con_sangria_y_espacios_finales(self):
        t = "a\n   Use Ctrl + scroll to zoom the map  \nb"
        (a, b, tipo), = ruido_copilot(t, [])
        assert t[a:b] == "   Use Ctrl + scroll to zoom the map  " and tipo == TIPO_WIDGET_PLANTILLA

    @pytest.mark.parametrize("linea", [
        "Recuerda: Use Ctrl + scroll to zoom the map",
        "Use Ctrl + scroll to zoom the map hoy",
        "© TomTom",
        "Mapa de [Directions](https://www.bing.com/maps/directions?x=1)",
        "Mi opinión sobre TomTom es buena",
    ])
    def test_solo_lineas_exactas_de_plantilla(self, linea):
        assert ruido_copilot(f"a\n{linea}\nb", []) == []

    def test_cuatro_lineas_seguidas_son_cuatro_intervalos_separados_por_el_salto(self):
        t = ("Use Ctrl + scroll to zoom the map\nUse two fingers to move the map\n"
             "© 2026 TomTom\nTexto real")
        iv = ruido_copilot(t, [])
        assert len(iv) == 3
        assert t[iv[-1][1]:] == "\nTexto real"

    def test_una_linea_de_plantilla_dentro_de_una_tabla_no_se_toca(self):
        # El recorrido de filas de tabla no mira las plantillas: solo las
        # líneas fuera de fila (así lo define la regla de la propuesta).
        t = "| a | b |\n| --- | --- |\n| Use Ctrl + scroll to zoom the map | x |"
        assert ruido_copilot(t, []) == []


# --------------------------------------------------------------------------
# Regla 2b: hueco del widget dentro de una fila de tabla
# --------------------------------------------------------------------------

ENCABEZADO = "| Lugar | Dirección | Horario |\n| --- | --- | --- |\n"


class TestWidgetHueco:
    def test_fila_incompleta_con_hueco_de_tomtom(self):
        t = (ENCABEZADO + "| A | Calle 1 | 9 |\n| B | Calle 2\n"
             "Use Ctrl + scroll to zoom the map\n© 2026 TomTom\n| 10 |\n"
             "\nTexto posterior")
        iv = ruido_copilot(t, [])
        ini = t.index("Use Ctrl")
        fin = t.index("TomTom") + len("TomTom")
        assert iv == [(ini, fin, TIPO_WIDGET_HUECO)]

    def test_el_hueco_incluye_el_contenido_ajeno_a_la_plantilla(self):
        t = (ENCABEZADO + "| B | Calle 2\nOpen · Closes 8:30 PM\nAvenue 2425, Providencia\n"
             "© 2026 TomTom\n| 10 |")
        (a, b, tipo), = ruido_copilot(t, [])
        assert tipo == TIPO_WIDGET_HUECO
        assert t[a:b].startswith("Open") and t[a:b].endswith("TomTom")

    def test_sin_tomtom_en_el_hueco_no_es_widget(self):
        t = ENCABEZADO + "| B | Calle 2\nUna nota cualquiera\n| 10 |"
        assert ruido_copilot(t, []) == []

    def test_fila_completa_no_abre_hueco(self):
        t = ENCABEZADO + "| A | Calle 1 | 9 |\n© 2026 TomTom\n| B | C | 1 |"
        iv = ruido_copilot(t, [])
        assert [i[2] for i in iv] == [TIPO_WIDGET_PLANTILLA]

    def test_la_fila_de_separacion_no_cuenta_como_incompleta(self):
        t = "| a | b | c |\n|---|\nUse Ctrl + scroll to zoom the map\n| x | y | z |"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_el_encabezado_incompleto_fija_el_ancho_de_referencia(self):
        # El ancho sale de la primera fila del bloque; si todas miden lo mismo
        # no hay fila «incompleta».
        t = "| a | b |\n| c | d |\n© 2026 TomTom\n| e | f |"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_dos_huecos_en_la_misma_fila(self):
        t = ("| a | b | c | d |\n| --- | --- | --- | --- |\n| 1 | 2\n© 2026 TomTom\n"
             "| 3\nUse two fingers to move the map TomTom\n| 4 |")
        iv = ruido_copilot(t, [])
        assert [i[2] for i in iv] == [TIPO_WIDGET_HUECO, TIPO_WIDGET_HUECO]

    def test_una_fila_completada_no_sigue_fusionando_huecos_posteriores(self):
        t = (ENCABEZADO + "| B | Calle 2\n© 2026 TomTom\n| 10 |\n"
             "© 2026 TomTom\n| C | D | 1 |")
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_HUECO,
                                                          TIPO_WIDGET_PLANTILLA]

    @staticmethod
    def _con_hueco_de(lineas):
        relleno = "\n".join(["texto"] * (lineas - 1))
        return ENCABEZADO + f"| B | Calle 2\n© 2026 TomTom\n{relleno}\n| 10 |"

    def test_hueco_de_hasta_79_lineas_se_fusiona(self):
        t = self._con_hueco_de(HUECO_MAX_LINEAS - 1)
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_HUECO]

    def test_hueco_de_80_lineas_o_mas_no_se_fusiona(self):
        for n in (HUECO_MAX_LINEAS, HUECO_MAX_LINEAS + 1):
            t = self._con_hueco_de(n)
            assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_la_fila_de_separacion_no_abre_hueco(self):
        t = "| a | b | c |\n|---|\n© 2026 TomTom\n| x | y | z |"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_el_pipe_escapado_no_separa_celdas(self):
        t = ("| a | b | c |\n| --- | --- | --- |\n| x \\| y | z |\n"
             "© 2026 TomTom\n| w |")
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_HUECO]

    def test_fila_sin_pipe_de_cierre_mide_lo_mismo_que_el_encabezado(self):
        t = "| a | b | c |\n| 1 | 2 | 3\n© 2026 TomTom\n| 4 | 5 | 6 |"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_fila_sin_pipe_de_apertura_en_el_encabezado(self):
        t = "a | b | c |\n| 1 | 2 | 3 |\n| 4 | 5 | 6 |"
        assert ruido_copilot(t, []) == []

    def test_filas_con_sangria_son_filas(self):
        t = "   | a | b | c |\n   | 1 | 2\n© 2026 TomTom\n   | 3 |"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_HUECO]

    def test_otra_tabla_despues_de_una_linea_en_blanco_tiene_su_propio_ancho(self):
        t = ("| a | b | c |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n\nUn párrafo.\n\n"
             "| x | y |\n| z | w |\n© 2026 TomTom\n| q | r |")
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]

    def test_una_linea_en_blanco_dentro_de_la_tabla_no_la_parte(self):
        # Igual que el código de la propuesta: el ancho solo se olvida si tras
        # la línea en blanco no sigue otra fila.
        t = ("| a | b | c |\n| --- | --- | --- |\n\n| x | y\n© 2026 TomTom\n| q |")
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_HUECO]

    def test_hueco_al_final_sin_fila_siguiente_no_es_hueco(self):
        t = ENCABEZADO + "| B | Calle 2\n© 2026 TomTom\nfin"
        assert [i[2] for i in ruido_copilot(t, [])] == [TIPO_WIDGET_PLANTILLA]


# --------------------------------------------------------------------------
# Intervalos de familias distintas
# --------------------------------------------------------------------------

class TestMezcla:
    def test_tarjeta_y_widget_conviven_ordenados(self):
        tit = "Ranking de bancos 2026"
        t = (f"Dato.AAAAA+1AAAAA. {tit}\n\nUse Ctrl + scroll to zoom the map\nFin")
        iv = ruido_copilot(t, src(tit))
        assert [i[2] for i in iv] == [TIPO_TARJETA, TIPO_WIDGET_PLANTILLA]

    def test_intervalos_que_se_tocan_se_funden(self):
        # Una tarjeta pegada a una línea de plantilla: nada queda entre medio.
        tit = "Ranking de bancos 2026"
        t = f"Dato.AAAAA+1AAAAA. {tit}\nUse Ctrl + scroll to zoom the map"
        iv = ruido_copilot(t, src(tit))
        # el salto de línea separa los intervalos: no se funden a través de él
        assert len(iv) == 2 and iv[0][1] + 1 == iv[1][0]


class TestNormalizar:
    def test_ordena_funde_los_que_se_tocan_o_solapan_y_descarta_vacios(self):
        assert _normalizar([(10, 20, "b"), (0, 5, "a"), (5, 8, "c"),
                            (18, 30, "d"), (40, 40, "v"), (50, 60, "e")]) == [
            (0, 8, "a"), (10, 30, "b"), (50, 60, "e")]

    def test_un_intervalo_contenido_no_acorta_al_mayor(self):
        assert _normalizar([(0, 10, "a"), (2, 5, "b")]) == [(0, 10, "a")]

    def test_vacio(self):
        assert _normalizar([]) == []


# --------------------------------------------------------------------------
# Ítems de ejemplo con la forma de la sonda de Copilot
# --------------------------------------------------------------------------

EJEMPLOS = {
    # nombre: intervalos esperados (ini, fin), contados a mano sobre el ejemplo
    "cl-aerolineas-sin-fuentes": [],
    "cl-afp": [(313, 508), (713, 766)],
    "cl-alimentos": [(214, 349), (410, 485)],
}


class TestFixturesDeEjemplo:
    @pytest.mark.parametrize("nombre", sorted(EJEMPLOS))
    def test_intervalos_conocidos(self, nombre):
        t, s = item(nombre)
        iv = ruido_copilot(t, s)
        assert [(a, b) for a, b, _ in iv] == EJEMPLOS[nombre]
        assert all(tipo == TIPO_TARJETA for _, _, tipo in iv)

    def test_afp_encadena_tres_tarjetas_y_no_toca_la_prosa(self):
        t, s = item("cl-afp")
        (a, b, _), _ = ruido_copilot(t, s)
        assert t[a:b].startswith("spensiones.cl+2spensiones.cl. Información de las AFP vigentes")
        assert t[a:b].endswith("Preguntas frecuentes sobre el sistema de pensiones")
        assert "Ejemplo Noticias" in t[a:b] and "Guía Previsional Ejemplo" in t[a:b]
        m = enmascarar_ruido(t, ruido_copilot(t, s))
        # la prosa y la tabla siguen intactas
        assert "Entre las que suelen nombrarse están AFP Capital" in m
        assert "| **Capital** | Administra fondos de pensiones |" in m
        assert "spensiones.cl" not in m and "Ejemplo.org" not in m

    def test_alimentos_encadena_con_etiqueta_sin_duplicar(self):
        t, s = item("cl-alimentos")
        (a, b, _), _ = ruido_copilot(t, s)
        assert "Directorio Ejemplo. Fabricantes de alimentos: Watts y otras empresas del sector" in t[a:b]
        assert t[a:b].startswith("Ejemplo.org+1Ejemplo.org. ")

    @pytest.mark.parametrize("nombre,n", [("cl-afp", 2), ("cl-alimentos", 2),
                                           ("cl-aerolineas-sin-fuentes", 0)])
    def test_conteo_de_tarjetas(self, nombre, n):
        t, s = item(nombre)
        assert len(ruido_copilot(t, s)) == n

    @pytest.mark.parametrize("nombre", sorted(EJEMPLOS))
    def test_sin_residuos_y_sin_titulos_a_la_vista(self, nombre):
        t, s = item(nombre)
        r = analizar_ruido(t, s)
        assert r.tarjetas_sin_resolver == []
        m = enmascarar_ruido(t, r.intervalos)
        assert len(m) == len(t)
        for fuente in s:
            titulo = fuente["title"]
            if titulo and len(titulo) >= 8:
                assert ". " + titulo not in m

    def test_los_ejemplos_no_traen_widget(self):
        for nombre in sorted(EJEMPLOS):
            t, s = item(nombre)
            assert all(i[2] == TIPO_TARJETA for i in ruido_copilot(t, s))




# --------------------------------------------------------------------------
# Contrato con el enmascarado (sin conectar al matcher: el matcher no cambia)
# --------------------------------------------------------------------------

class TestContratoDeEnmascarado:
    """Lo que `alias-v5` va a hacer con los intervalos, probado con el matcher
    actual sin modificarlo: texto enmascarado en vez de crudo."""

    def test_marca_solo_en_el_titulo_de_una_tarjeta_deja_de_ser_mencion(self):
        tit = "Ranking de BioBioChile sobre hospitales"
        t = f"Hospitales varios.Diario UnoDiario Uno. {tit} fin"
        m = MatcherAlias([marca("bbc", "BioBioChile")], "alias-v4")
        assert [x.brand_id for x in m.menciones("r", "run", t)] == ["bbc"]
        enm = enmascarar_ruido(t, ruido_copilot(t, src(tit)))
        assert m.menciones("r", "run", enm) == []

    def test_mencion_real_conserva_su_pos_char(self):
        tit = "Ranking de bancos 2026"
        t = f"Según BioBioChile hay datos.Diario UnoDiario Uno. {tit} fin"
        m = MatcherAlias([marca("bbc", "BioBioChile")], "alias-v4")
        enm = enmascarar_ruido(t, ruido_copilot(t, src(tit)))
        antes = m.menciones("r", "run", t)
        despues = m.menciones("r", "run", enm)
        assert antes and [x.pos_char for x in antes] == [x.pos_char for x in despues]
