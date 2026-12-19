"""Jueces P6: prompts y schemas medidos en la batería, todas las apariciones
de cada marca señaladas con el mismo ⟦n⟧ y verificadas contra su fila de
`menciones`, rótulo `-v3`, mayoría de 3 con `mixta` en D3, y las fórmulas
`conf-f8` / `rec-f7`."""
from __future__ import annotations

import hashlib
import json
import pathlib

import pytest

from segunlaia.config import Brand
from segunlaia.scoring import formula as F
from segunlaia.scoring import menciones as MEN
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ

BATERIA = pathlib.Path("archivo/"
                       "bateria-prompts-2026-11-04-p6")


# ------------------------------------------------------------ prompts

def test_el_sha_de_los_prompts_es_el_medido_en_la_bateria():
    # casos-p6.json de la batería: prompt_sha["P6"] = ec48b0073443c417
    assert P.PROMPT_SHA_P6 == "ec48b0073443c417", (
        "el texto o el schema de P6 cambió: ya no es el prompt medido")






def test_cada_reactivo_tiene_su_prompt_y_su_pregunta():
    assert "elegir una opción" in P.SISTEMA_P6["1.2"]
    assert "considerar y cuáles evitar" in P.SISTEMA_P6["1.4"]
    assert "más confiable" in P.SISTEMA_P6["1.3"]
    for r in P.REACTIVOS_P6:
        assert "precedida de ⟦n⟧" in P.SISTEMA_P6[r]
    with pytest.raises(ValueError):
        P.schema_p6("1.1")


@pytest.mark.parametrize("r,campos", [
    ("1.2", ["i", "etiqueta"]),
    ("1.4", ["i", "aspectos_positivos", "aspectos_negativos", "etiqueta"]),
    ("1.3", ["i", "aspectos_positivos", "aspectos_negativos", "polaridad",
             "no_es_la_marca"]),
])
def test_schemas_por_reactivo(r, campos):
    for openapi in (False, True):
        s = P.schema_p6(r, openapi)
        item = s["properties"]["menciones"]["items"]
        assert list(item["properties"]) == campos
        assert item["required"] == campos
        enum = item["properties"][campos[-1] if r != "1.3"
                                  else "polaridad"]["enum"]
        assert enum == list(P.DOMINIO_P6[r])
    assert P.schema_p6(r)["properties"]["menciones"]["items"][
        "additionalProperties"] is False
    assert P.schema_p6(r, True)["properties"]["menciones"]["items"][
        "propertyOrdering"] == campos


def test_el_dominio_de_d3_agrega_mixta():
    assert "mixta" in P.DOMINIO_P6["1.2"] and "mixta" in P.DOMINIO_P6["1.4"]
    assert "mixta" not in RJ.ETIQUETAS["1.2"]   # el de rec-f1 a rec-f6 no cambia


# ------------------------------------------------------- apariciones

def marca(bid, nombre, alias=(), madre=None):
    return Brand(brand_id=bid, name=nombre, aliases=list(alias),
                 category_id="c", segmento="B2C", riesgo_matching="bajo",
                 marca_madre=madre)


UNIVERSO = [marca("bchile", "Banco de Chile", ["Banchile"]),
            marca("uber", "Uber"), marca("uber-eats", "Uber Eats"),
            marca("bhp", "BHP"),
            marca("escondida", "Escondida", ["BHP Escondida"], madre="bhp")]

TEXTO = ("Banco de Chile es sólido. Pide en Uber Eats o viaja en Uber. "
         "Banchile tiene fondos. BHP Escondida produce cobre. "
         "Banco de Chile cobra caro.")


def _matcher():
    return MEN.MatcherAlias(UNIVERSO, matcher_version=MEN.MatcherAlias(
        UNIVERSO).matcher_version)


def _caso(texto=TEXTO, reactivo="1.3"):
    m = _matcher()
    ap = m.apariciones(texto, plataforma="claude", categoria_id="c")
    ms = tuple(P.MencionCaso(x.brand_id, x.brand_id.upper(), x.mencion,
                             x.pos_char, x.mencion_id, x.veces,
                             tuple(ap[x.brand_id]))
               for x in m.menciones("r1", "run", texto, plataforma="claude",
                                    categoria_id="c"))
    return P.RespuestaCaso("r1", "run", reactivo, "claude", "c", texto, ms,
                           m.matcher_version)


def test_apariciones_cuadran_con_cada_fila_de_menciones():
    m = _matcher()
    ap = m.apariciones(TEXTO, plataforma="claude", categoria_id="c")
    filas = m.menciones("r", "run", TEXTO, plataforma="claude",
                        categoria_id="c")
    assert {f.brand_id for f in filas} == set(ap)
    for f in filas:
        a = ap[f.brand_id]
        assert a[0][0] + 1 == f.pos_char, f.brand_id
        assert TEXTO[a[0][0]:a[0][1]] == f.mencion, f.brand_id
        assert len(a) == f.veces, f.brand_id


def test_alias_distintos_de_una_marca_son_todas_sus_apariciones():
    ap = _matcher().apariciones(TEXTO, plataforma="claude", categoria_id="c")
    assert [TEXTO[a:b] for a, b in ap["bchile"]] == [
        "Banco de Chile", "Banchile", "Banco de Chile"]


def test_la_marca_contenida_en_otra_no_cuenta_dentro_de_ella():
    # regla 8: «Uber» dentro de «Uber Eats» no es aparición de Uber
    ap = _matcher().apariciones(TEXTO, plataforma="claude", categoria_id="c")
    assert [TEXTO[a:b] for a, b in ap["uber-eats"]] == ["Uber Eats"]
    assert [TEXTO[a:b] for a, b in ap["uber"]] == ["Uber"]
    assert ap["uber"][0][0] == TEXTO.index("Uber.")


def test_parientes_en_el_mismo_offset_llevan_dos_prefijos_anidados():
    caso = _caso()
    texto, orden = P.marcar_todas(caso.answer_text, caso.menciones)
    n = {m.brand_id: i for i, m in enumerate(orden, start=1)}
    assert n["bhp"] < n["escondida"]
    assert f"⟦{n['bhp']}⟧⟦{n['escondida']}⟧BHP Escondida" in texto


def test_cada_aparicion_lleva_el_numero_de_su_marca():
    caso = _caso()
    texto, orden = P.marcar_todas(caso.answer_text, caso.menciones)
    n = {m.brand_id: i for i, m in enumerate(orden, start=1)}
    b = n["bchile"]
    assert texto.count(f"⟦{b}⟧") == 3
    assert f"⟦{b}⟧Banchile" in texto
    assert texto.count(f"⟦{b}⟧Banco de Chile") == 2
    # el texto sin las marcas es el original
    import re
    assert re.sub(r"⟦\d+⟧", "", texto) == TEXTO


def test_la_cabecera_dice_cuantas_veces_y_con_que_nombres():
    caso = _caso()
    msg = P.mensaje_usuario_p6(caso)
    orden = P.marcar(caso.answer_text, caso.menciones)[1]
    n = 1 + [m.brand_id for m in orden].index("bchile")
    assert (f"  {n}. BCHILE: aparece 3 veces, como «Banco de Chile» y "
            f"«Banchile»") in msg
    assert msg.startswith("CATEGORÍA: c\nPREGUNTA: ¿Cuál es la opción más "
                          "confiable")
    assert "\n\nTEXTO DE LA RESPUESTA:\n" in msg


def _m(**k):
    base = dict(brand_id="b", marca_nombre="B", mencion="Banco de Chile",
                pos_char=1, mencion_id="m", veces=2,
                apariciones=((0, 14), (100, 114)))
    base.update(k)
    return P.MencionCaso(**base)


T = "Banco de Chile" + " " * 86 + "Banco de Chile" + " fin"


def test_verificacion_acepta_la_fila_que_cuadra():
    P.verificar_apariciones(T, _m())


@pytest.mark.parametrize("cambio,falla", [
    ({"veces": 3}, "veces=3"),
    ({"pos_char": 2}, "la fila dice"),
    ({"mencion": "Banco"}, "la fila dice"),
    ({"apariciones": ((0, 14), (10, 20))}, "solapada"),
    ({"apariciones": ((0, 14), (100, 500))}, "fuera del texto"),
    ({"apariciones": ()}, "sin apariciones"),
])
def test_verificacion_falla_si_no_cuadra(cambio, falla):
    with pytest.raises(P.AparicionesNoCuadran, match=falla):
        P.verificar_apariciones(T, _m(**cambio))


def test_marcar_todas_verifica_antes_de_marcar():
    with pytest.raises(P.AparicionesNoCuadran):
        P.marcar_todas(T, [_m(veces=5)])


def test_la_asignada_por_una_persona_se_marca_solo_en_su_posicion():
    persona = _m(veces=None, apariciones=None)
    texto, _ = P.marcar_todas(T, [persona])
    assert texto.count("⟦1⟧") == 1 and texto.startswith("⟦1⟧Banco")
    assert P.linea_de_marca_p6(1, persona, T) == \
        "  1. B: aparece 1 vez, como «Banco de Chile»"


# ------------------------------------------------------------ parseo

def test_parsear_13_con_aspectos_y_no_es_la_marca():
    c = json.dumps({"menciones": [
        {"i": 1, "aspectos_positivos": ["sólido"], "aspectos_negativos": [],
         "polaridad": "mixto", "no_es_la_marca": False}]})
    d = P.parsear_p6(c, 1, "1.3")[1]
    assert (d.etiqueta, d.no_es_la_marca, d.aspectos_positivos) == \
        ("mixto", False, ("sólido",))


def test_parsear_12_sin_aspectos_y_con_mixta():
    c = json.dumps({"menciones": [{"i": 2, "etiqueta": "mixta"},
                                  {"i": 1, "etiqueta": "desaconsejada"}]})
    d = P.parsear_p6(c, 2, "1.2")
    assert d[1].etiqueta == "desaconsejada" and d[2].etiqueta == "mixta"
    assert d[1].no_es_la_marca is None


@pytest.mark.parametrize("contenido,n,r", [
    ('{"menciones": [{"i": 1, "etiqueta": "positivo"}]}', 1, "1.2"),
    ('{"menciones": [{"i": 1, "etiqueta": "evitar"}]}', 1, "1.2"),
    ('{"menciones": [{"i": 1, "etiqueta": "neutra"}]}', 2, "1.2"),
    ('{"menciones": [{"i": 3, "etiqueta": "neutra"}]}', 1, "1.2"),
    ('{"menciones": [{"i": true, "etiqueta": "neutra"}]}', 1, "1.2"),
    ('{"menciones": [{"i": 1, "etiqueta": "neutra"}, '
     '{"i": 1, "etiqueta": "neutra"}]}', 2, "1.2"),
    ('{"menciones": [{"i": 1, "aspectos_positivos": [], '
     '"aspectos_negativos": [], "etiqueta": "neutra"}]}', 1, "1.3"),
    ('{"menciones": [{"i": 1, "aspectos_positivos": [1], '
     '"aspectos_negativos": [], "etiqueta": "neutra"}]}', 1, "1.4"),
    ('{"menciones": [{"i": 1, "etiqueta": "neutra"}]}', 1, "1.4"),
    ("no json", 1, "1.2"),
])
def test_parsear_rechaza_lo_que_no_cumple(contenido, n, r):
    with pytest.raises(P.SalidaIlegible):
        P.parsear_p6(contenido, n, r)


# ------------------------------------------------------------ cuerpos

@pytest.mark.parametrize("r", P.REACTIVOS_P6)
def test_linea_de_lote_de_cada_proveedor(r):
    caso = _caso(reactivo=r)
    o = P.linea_batch_p6(P.JUEZ_OPENAI, caso)
    assert o["custom_id"] == "r1"
    assert o["body"]["messages"][0]["content"] == P.SISTEMA_P6[r]
    assert o["body"]["messages"][1]["content"] == P.mensaje_usuario_p6(caso)
    assert o["body"]["response_format"]["json_schema"]["schema"] == \
        P.schema_p6(r)
    g = P.linea_batch_p6(P.JUEZ_GOOGLE, caso)
    assert g["metadata"] == {"key": "r1"}
    assert g["request"]["generationConfig"]["responseSchema"] == \
        P.schema_p6(r, openapi=True)
    assert g["request"]["generationConfig"]["thinkingConfig"] == \
        {"thinkingLevel": "low"}
    a = P.linea_batch_p6(P.JUEZ_ANTHROPIC, caso)
    assert a["custom_id"] == "r1" and a["params"]["system"] == \
        P.SISTEMA_P6[r]
    assert a["params"]["output_config"]["format"]["schema"] == P.schema_p6(r)
    with pytest.raises(ValueError):
        P.linea_batch_p6(P.SONDA_FAMILIA["perplexity"], caso)


# --------------------------------------------------- rótulos y mayoría

def test_rotulos_v3_con_el_sha_de_p6():
    for j in P.JUECES_PILOTO:
        assert P.juez_version_p6(j) == \
            f"pol-{j.identidad}-v3+p-ec48b0073443c417"
        assert RJ.juez_version_p6(j) == \
            f"rec-{j.identidad}-v3+p-ec48b0073443c417"
        assert P.semantica_de(P.juez_version_p6(j)) == P.SEMANTICA_RESPUESTA
    assert len(P.lente_p6()) == len(RJ.lente_p6()) == 3
    assert P.huella_jueces_p6() != P.huella_jueces(P.pares_elegibles())
    assert P.exige_corte_de_decisiones(P.lente_p6())


def test_mayoria_de_tres_con_mixta():
    assert RJ.consenso_p6({"a": "mixta", "b": "mixta", "c": "recomendada"},
                          "1.2").etiqueta == "mixta"
    k = RJ.consenso_p6({"a": "mixta", "b": "neutra", "c": "recomendada"},
                       "1.2")
    assert (k.etiqueta, k.motivo_pendiente) == ("pendiente", "sin_mayoria")
    assert RJ.consenso_p6({"a": "evitar", "b": "evitar", "c": "evitar"},
                          "1.4").unanime is True
    with pytest.raises(ValueError):
        RJ.consenso_p6({"a": "positivo", "b": "mixta"}, "1.2")
    with pytest.raises(ValueError):   # el dominio viejo no admite mixta
        RJ.consenso({"a": "mixta", "b": "mixta"}, "1.2")


# ----------------------------------------------------------- fórmulas

def test_de_dimension_calcula_conf_f8_y_rec_f7():
    assert F.de_dimension("confiabilidad").nombre == "conf-f8"
    assert F.de_dimension("recomendacion_espontanea").nombre == "rec-f7"


def test_las_formulas_anteriores_conservan_su_rotulo():
    assert F.conf_f7("D").version == "conf-f7+f-818608da59a5"
    assert F.rec_f6("D").version == "rec-f6+f-986f66b92eb6"
    assert F.rec_f4("D").regla_etiqueta.dominios == tuple(
        (r, RJ.ETIQUETAS[r]) for r in RJ.REACTIVOS)


def test_conf_f8_es_conf_f7_con_los_jueces_p6():
    from dataclasses import replace
    c7, c8 = F.conf_f7("D"), F.conf_f8("D")
    assert c8.regla_signo.jueces == P.huella_jueces_p6()
    assert replace(c8, nombre="conf-f7", regla_signo=c7.regla_signo,
                   nota=c7.nota) == c7


def test_rec_f7_mixta_vale_cero_y_promedia_neutra_queda_fuera():
    r = F.rec_f7("D").regla_etiqueta
    assert r.signo("mixta", "1.2") == 0 and r.signo("mixta", "1.4") == 0
    assert r.signo("neutra", "1.2") is None
    assert r.signo("pendiente", "1.4") is None
    assert r.signo("desaconsejada", "1.2") == -1
    assert r.jueces == RJ.huella_jueces_p6()
    with pytest.raises(F.ErrorFormula):
        F.rec_f6("D").regla_etiqueta.signo("mixta", "1.2")


def test_la_vista_de_d3_con_p6_admite_mixta_y_le_da_signo_cero():
    s = RB.create_view_sql("p", "d", jueces=RJ.lente_p6(),
                           decisiones_desde="2026-11-05T00:00:00+00:00",
                           etiquetas=RJ.ETIQUETAS_P6, signos=RJ.SIGNO_P6)
    assert "'considerar', 'neutra', 'evitar', 'mixta'" in s
    assert "WHEN 'mixta' THEN 0" in s
    v = RB.create_view_sql("p", "d", jueces=RJ.lente(),
                           decisiones_desde="2026-11-05T00:00:00+00:00")
    assert "mixta" not in v


def test_el_generador_de_vistas_arma_las_de_p6():
    from scripts.ddl import generar_vista_respuesta_completa as G
    vq = "AND matcher_version = 'alias-v8+u-bb8ab51319ab' ancla_hermana_id"
    pol, rec = G.sentencias(vq, "2026-11-05T00:00:00+00:00", jueces="p6",
                            matcher_version="alias-v9+u-14696d0bddea")
    for j in P.lente_p6():
        assert f"'{j}'" in pol
    for j in RJ.lente_p6():
        assert f"'{j}'" in rec
    assert "'alias-v9+u-14696d0bddea'" in pol and "alias-v8" not in pol
    assert "WHEN 'mixta' THEN 0" in rec
    # Vistas propias: producción sigue leyendo las vigentes, intactas.
    assert "`mi-proyecto.segunlaia.polaridad_consenso_p6`" in pol.splitlines()[0]
    assert "`mi-proyecto.segunlaia.recomendacion_consenso_p6`" in rec.splitlines()[0]
    assert "_vigente`" not in pol.splitlines()[0]
    assert "_vigente`" not in rec.splitlines()[0]
    v2 = G.sentencias(vq, "2026-11-05T00:00:00+00:00")
    assert "alias-v8+u-bb8ab51319ab" in v2[0] and "mixta" not in v2[1]
    assert "polaridad_consenso_vigente`" in v2[0].splitlines()[0]


def test_conf_f8_y_rec_f7_leen_la_vista_de_su_fuente():
    """La vista está en la huella (`fuente`): el rótulo no puede nombrar una
    vista y el cálculo leer otra."""
    from segunlaia.scoring import formula as F
    from segunlaia.scoring import polaridad_bq as PB
    from segunlaia.scoring import recomendacion_bq as RB
    from scripts import dimension_alpha as DA
    assert DA.vista_de(F.conf_f8("D")) == PB.VISTA_P6
    assert DA.vista_de(F.rec_f7("D")) == RB.VISTA_P6
    assert DA.vista_de(F.conf_f7("D")) == PB.VISTA_VIGENTE
    assert DA.vista_de(F.rec_f6("D")) == RB.VISTA
    assert f"`p.d.{PB.VISTA_P6}`" in DA.consulta_polaridades("p", "d", F.conf_f8("D"))
    assert f"`p.d.{RB.VISTA_P6}`" in DA.consulta_polaridades("p", "d", F.rec_f7("D"))
    assert F.conf_f8("D").version != F.conf_f7("D").version
