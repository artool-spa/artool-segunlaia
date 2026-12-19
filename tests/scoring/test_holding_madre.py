"""La regla del holding en el matcher: el alias del holding va a la madre y una madre que
además es marca operativa recibe la mención UNA sola vez.

Sin BigQuery, con universos mínimos. Estos tests **fijan** que la
combinación de las reglas ya publicadas en `alias-v6` (una fila por marca,
regla 8 de solapes, regla 9 de doble nombramiento, regla 10 de alias
compartido) cumple la regla para los datos del PR #117 (alias del holding
declarados EN la madre). No se agregó lógica nueva al matcher: son pruebas de
caracterización, nacidas verdes; su valor se mide con
`tests/scoring/mutacion_holding_madre.py` (cada regla de la que dependen,
apagada, los hace fallar).

Modelo de datos usado (el del PR #117):
* madre operativa  — `carozzi`: marca de `alimentos` Y de `grupos-holdings`,
  alias de holding «Empresas Carozzi» en la propia marca;
* madre solo-grupo — `copesa`: solo `grupos-holdings`, alias «Grupo Copesa»;
* hija — `la-tercera` (alias «LT»), `costa`, con `marca_madre`.
"""
from __future__ import annotations

import pytest

from segunlaia.config import Brand
from segunlaia.scoring.menciones import MatcherAlias

PLAT = "chatgpt"
GRUPOS = "grupos-holdings"


def marca(brand_id, name, aliases=(), cats=("c",), madre=None):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=cats[0], categorias_extra=tuple(cats[1:]),
                 segmento="B2C", riesgo_matching="bajo", marca_madre=madre)


def universo():
    return [
        marca("carozzi", "Carozzi", ["Empresas Carozzi"],
              cats=("alimentos", GRUPOS)),
        marca("costa", "Costa", ["Chocolates Costa"], cats=("alimentos",),
              madre="carozzi"),
        marca("copesa", "Copesa", ["Grupo Copesa"], cats=(GRUPOS,)),
        marca("la-tercera", "La Tercera", ["LT"], cats=("prensa",),
              madre="copesa"),
        marca("grupo-falabella", "Grupo Falabella", ["S.A.C.I. Falabella"],
              cats=(GRUPOS,)),
        marca("falabella", "Falabella", cats=("retail",),
              madre="grupo-falabella"),
        marca("empresas-penta", "Empresas Penta", ["Grupo Penta", "Penta"],
              cats=(GRUPOS,)),
        marca("penta-vida", "Penta Vida", ["Penta"], cats=("seguros",),
              madre="empresas-penta"),
    ]


def filas(texto, universo_=None, version="alias-v6", **kw):
    m = MatcherAlias(universo_ if universo_ is not None else universo(),
                     version)
    return {x.brand_id: x for x in m.menciones(
        "r", "x", texto, plataforma=PLAT, **kw)}


# --------------------------------------------------------------------------
# La madre operativa recibe UNA mención
# --------------------------------------------------------------------------

@pytest.mark.parametrize("version", ["alias-v4", "alias-v6"])
def test_madre_por_alias_de_holding_y_por_nombre_operativo_es_una_mencion(version):
    texto = "Empresas Carozzi lidera el rubro. Carozzi exporta a 40 países."
    r = MatcherAlias(universo(), version).menciones(
        "r", "x", texto, plataforma=PLAT, **(
            {"categoria_id": "alimentos"} if version == "alias-v6" else {}))
    assert [x.brand_id for x in r] == ["carozzi"]
    assert r[0].veces == 2
    assert r[0].mencion == "Empresas Carozzi"      # la aparición más larga, primera
    assert r[0].pos_char == 1
    assert r[0].dudosa_por is None


def test_orden_inverso_del_nombre_y_del_alias_sigue_siendo_una_mencion():
    r = filas("Carozzi es líder. Empresas Carozzi crece.",
              categoria_id="alimentos")
    assert list(r) == ["carozzi"]
    assert r["carozzi"].veces == 2
    assert r["carozzi"].mencion == "Carozzi" and r["carozzi"].pos_char == 1


def test_alias_de_holding_solo_acredita_a_la_madre_operativa():
    r = filas("Empresas Carozzi anunció resultados.", categoria_id="alimentos")
    assert list(r) == ["carozzi"]


def test_madre_operativa_y_su_hija_en_la_misma_respuesta_son_dos_filas():
    """No se fusionan: el grupo suma por `marca_madre` en scoring, no acá."""
    r = filas("Empresas Carozzi y Chocolates Costa compiten.",
              categoria_id="alimentos")
    assert sorted(r) == ["carozzi", "costa"]
    assert all(x.veces == 1 and x.dudosa_por is None for x in r.values())


# --------------------------------------------------------------------------
# El alias del holding se atribuye a la madre (no a la hija)
# --------------------------------------------------------------------------

def test_grupo_copesa_va_a_la_madre_y_no_a_la_hija():
    r = filas("Grupo Copesa controla varios medios.", categoria_id="prensa")
    assert list(r) == ["copesa"]
    assert r["copesa"].mencion == "Grupo Copesa"


def test_holding_que_contiene_el_nombre_de_la_hija_no_se_la_acredita():
    """«Grupo Falabella» contiene «Falabella»: la aparición es de la madre."""
    r = filas("Grupo Falabella reportó utilidades.", categoria_id="retail")
    assert list(r) == ["grupo-falabella"]


def test_holding_y_hija_sueltas_en_la_misma_respuesta_dejan_la_hija_dudosa_en_v6():
    """Regla 9 en `alias-v6`: la hija existe pero va a
    Atribución. `alias-v7` lo cambia SOLO cuando lo que la contiene
    es el nombre de su madre directa (ver la sección abajo)."""
    r = filas("Grupo Falabella creció. Falabella abrió tiendas.",
              categoria_id="retail")
    assert sorted(r) == ["falabella", "grupo-falabella"]
    assert r["falabella"].dudosa_por == "grupo-falabella"
    assert r["grupo-falabella"].dudosa_por is None


# --------------------------------------------------------------------------
# `alias-v7`: la hija dentro del NOMBRE de su madre directa no
# queda dudosa. El caso general sigue igual.
# --------------------------------------------------------------------------

def universo_v7():
    return [*universo(),
            # contenedora que no es la madre (caso general)
            marca("uber", "Uber", cats=("transporte",)),
            marca("uber-eats", "Uber Eats", cats=("delivery",)),
            # la madre contiene un ALIAS de la hija, no su nombre
            marca("holding-andes", "Holding Andes", cats=(GRUPOS,)),
            marca("banco-andino", "Banco Andino", ["Andes"], cats=("banca",),
                  madre="holding-andes"),
            # la que contiene es la ABUELA, no la madre directa
            marca("grupo-lider", "Grupo Lider", cats=(GRUPOS,)),
            marca("walmart", "Walmart", cats=(GRUPOS,), madre="grupo-lider"),
            marca("lider", "Lider", cats=("super",), madre="walmart"),
            # otra marca (no la madre) también contiene el nombre de la hija
            marca("banco-falabella", "Banco Falabella", cats=("banca",)),
            ]


def filas7(texto, categoria_id="retail"):
    return filas(texto, universo_v7(), version="alias-v7",
                 categoria_id=categoria_id)


def test_v7_la_hija_en_el_nombre_de_su_madre_no_queda_dudosa():
    r = filas7("Grupo Falabella creció. Falabella abrió tiendas.")
    assert sorted(r) == ["falabella", "grupo-falabella"]
    assert r["falabella"].dudosa_por is None
    assert r["falabella"].dudosa_tipo is None
    # la supresión no cambia: la fila sale de la aparición suelta
    assert r["falabella"].mencion == "Falabella"
    assert r["falabella"].pos_char == len("Grupo Falabella creció. ") + 1
    assert r["falabella"].veces == 1
    assert r["grupo-falabella"].dudosa_por is None


def test_v7_solo_el_nombre_de_la_madre_sigue_sin_fila_de_la_hija():
    r = filas7("Grupo Falabella creció.")
    assert list(r) == ["grupo-falabella"]


def test_v7_contenedora_que_no_es_la_madre_deja_la_duda():
    r = filas7("Uber Eats creció. Uber subió tarifas.", "transporte")
    assert r["uber"].dudosa_por == "uber-eats"


def test_v7_alias_de_la_madre_que_contiene_a_la_hija_deja_la_duda():
    r = filas7("S.A.C.I. Falabella informó. Falabella abrió tiendas.")
    assert r["falabella"].dudosa_por == "grupo-falabella"


def test_v7_madre_que_contiene_un_alias_de_la_hija_deja_la_duda():
    r = filas7("Holding Andes informó. Andes abrió sucursales.", "banca")
    assert r["banco-andino"].dudosa_por == "holding-andes"


def test_v7_alias_de_la_hija_dentro_del_nombre_de_la_madre_deja_la_duda():
    """La hija está en `hija_en_madre` (su NOMBRE está en el de la madre),
    pero lo suprimido es un ALIAS suyo, también dentro del nombre de la madre:
    no es el caso de `alias-v7`."""
    u = [marca("grupo-sur-austral", "Grupo Sur Austral", cats=(GRUPOS,)),
         marca("austral", "Austral", ["Sur Austral"], cats=("banca",),
               madre="grupo-sur-austral")]
    r = filas("Grupo Sur Austral informó. Austral abrió sucursales.", u,
              version="alias-v7", categoria_id="banca")
    assert r["austral"].dudosa_por == "grupo-sur-austral"


def test_v7_la_abuela_no_es_la_madre():
    r = filas7("Grupo Lider informó. Lider abrió tiendas.", "super")
    assert r["lider"].dudosa_por == "grupo-lider"


@pytest.mark.parametrize("texto", [
    "Grupo Falabella creció. Banco Falabella prestó. Falabella abrió tiendas.",
    "Banco Falabella prestó. Grupo Falabella creció. Falabella abrió tiendas.",
])
def test_v7_si_otra_marca_tambien_la_contiene_la_duda_queda(texto):
    """Basta UNA aparición suprimida que no cumpla, esté antes o después."""
    r = filas7(texto)
    assert r["falabella"].dudosa_por is not None


def test_v7_rotulo_experimental_de_la_perilla_ida_y_vuelta():
    from segunlaia.scoring.menciones import (ConfigMatcher, config_de_version,
                                             version_de_config)
    c = ConfigMatcher(hija_en_nombre_de_madre=True)
    assert version_de_config(c) == "exp:madre"
    assert config_de_version("exp:madre") == c


def test_v7_holding_y_hija_con_nombres_distintos_no_cambia():
    """Caso general, nombres distintos: ninguna contención, nada que
    perdonar ni que marcar; igual en v6 y v7."""
    for v in ("alias-v6", "alias-v7"):
        r = filas("Grupo Copesa controla medios. La Tercera publicó.",
                  universo_v7(), version=v, categoria_id="prensa")
        assert sorted(r) == ["copesa", "la-tercera"]
        assert all(x.dudosa_por is None for x in r.values())


def test_v7_pares_del_universo_de_prueba():
    from segunlaia.scoring.menciones import MatcherAlias
    m = MatcherAlias(universo_v7(), "alias-v7")
    assert m.hija_en_madre == {
        "falabella": ("grupo-falabella", "falabella", "grupo falabella")}


def test_resultado_no_depende_del_orden_del_universo():
    texto = "Grupo Falabella creció. Falabella y Grupo Copesa. Carozzi."
    a = MatcherAlias(universo(), "alias-v6")
    b = MatcherAlias(list(reversed(universo())), "alias-v6")
    f = lambda m: [(x.brand_id, x.mencion, x.pos_char, x.veces, x.dudosa_por)
                   for x in m.menciones("r", "x", texto, plataforma=PLAT,
                                        categoria_id="retail")]
    assert f(a) == f(b)


# --------------------------------------------------------------------------
# FRONTERA (alias compartido madre / hija): se fija lo que HACE el matcher
# hoy, sin decidir si es lo que la regla del holding quiere.
# --------------------------------------------------------------------------

def test_penta_en_respuesta_de_la_categoria_de_la_hija_gana_la_hija():
    r = filas("Penta lidera el rubro.", categoria_id="seguros")
    assert list(r) == ["penta-vida"]


def test_penta_en_categoria_ajena_deja_a_madre_e_hija_dudosas():
    r = filas("Penta lidera el rubro.", categoria_id="banca")
    assert sorted(r) == ["empresas-penta", "penta-vida"]
    assert r["penta-vida"].dudosa_por == "empresas-penta"
    assert r["empresas-penta"].dudosa_por == "penta-vida"


def test_holding_explicito_de_penta_acredita_a_la_madre_aunque_penta_suelto_sea_de_la_hija():
    r = filas("Grupo Penta y Penta.", categoria_id="seguros")
    assert r["empresas-penta"].mencion == "Grupo Penta"
    assert r["empresas-penta"].dudosa_por is None
    assert r["penta-vida"].mencion == "Penta"
