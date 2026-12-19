"""los jueces de polaridad y de D3 clasifican cómo trata LA
RESPUESTA COMPLETA a la marca, no su primera aparición.

Qué fija este archivo:

* los dos prompts piden la respuesta entera y conservan `no_es_la_marca`
  con sentido de respuesta; los de `primera-aparicion` quedan congelados con
  el sha con que se pagaron sus etiquetas;
* el cambio de semántica está versionado (`-v2`, `prompt_sha`, `conf-f7`,
  `rec-f6`) y las fórmulas anteriores conservan su rótulo;
* nada mezcla las dos semánticas: ni la lente de una vista, ni las
  decisiones humanas anteriores, ni una fórmula leyendo la vista de la otra.
"""
from __future__ import annotations

import json
import types

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B
from segunlaia.scoring import recomendacion_bq as RB
from segunlaia.scoring import recomendacion_juez as RJ
from scripts import dimension_alpha as DA
from tests.scoring import vistas_falsas as VF

CORTE = "2026-11-03T00:00:00+00:00"


def _caso(reactivo="1.3", veces=(3, None)):
    texto = ("Hay 7 isapres: Banmédica, Colmena y Cruz Blanca. "
             "🥇 1. Colmena Golden Cross — Líder en menos reclamos.")
    ms = (P.MencionCaso("colmena", "Colmena", "Colmena", texto.index("Colmena") + 1,
                        "m1", veces[0]),
          P.MencionCaso("banmedica", "Banmédica", "Banmédica",
                        texto.index("Banmédica") + 1, "m2", veces[1]))
    return P.RespuestaCaso("r1", "run", reactivo, "claude", "isapres", texto,
                           ms, "alias-v9")


# ------------------------------------------------------------------ prompts

def test_el_prompt_de_polaridad_pide_la_respuesta_completa():
    t = P.INSTRUCCION_POL
    assert "LA RESPUESTA COMPLETA" in t and "TODAS sus apariciones" in t
    assert "SOLO la PRIMERA aparicion" in t
    # mixto: elogio en un lugar y crítica en otro
    assert "en un lugar y la critica" in t
    # todas las apariciones pesan igual (la posición ya pondera
    # después, con la tabla de visibilidad); una enumeración de pasada no
    # valora; mixto pide valoraciones fuertes en los dos sentidos
    assert "TODAS las apariciones pesan igual" in t
    assert "enumeracion" in t and "fuente citada" in t
    assert "FUERTES en los dos sentidos" in t
    assert "Una reserva menor no basta" in t
    assert "EN ESA aparicion" not in t
    assert "cada\nnumero se clasifica por separado" not in t
    assert "se clasifica por separado" not in t


def test_no_es_la_marca_se_responde_sobre_toda_la_respuesta():
    t = P.INSTRUCCION_POL
    assert "`no_es_la_marca`: true cuando NINGUNA" in t
    assert "al menos una aparicion SI nombra a la marca, es false" in \
        " ".join(t.split())
    assert "DOS preguntas independientes" in t


def test_el_prompt_de_d3_pide_la_respuesta_completa():
    for r in RJ.REACTIVOS:
        t = RJ.INSTRUCCIONES[r]
        assert "LA RESPUESTA COMPLETA" in t and "TODAS sus" in t
        assert "EN ESA aparicion" not in t
        assert "cada numero se clasifica por separado" not in t
        # todas pesan igual; sin 'mixta', propuesta y advertencia
        # fuertes sin dirección neta es neutra, venga primero la que venga
        assert "TODAS las apariciones pesan igual" in t
        assert "enumeracion" in t and "fuente citada" in t
        u = " ".join(t.split())
        assert "la desaconseja con fuerza en otro, sin direccion neta, sea " \
            "cual sea la que viene antes" in u
        assert "`conflicto`" in t
        # el dominio no cambia: no hay 'mixta' en D3
        for e in RJ.ETIQUETAS[r]:
            assert f"'{e}'" in t


_REGLA_RETIRADA = ("primera mencion", "primera valoracion", "pesa mas")


def _vigentes():
    yield "polaridad", P.INSTRUCCION_POL
    for r in RJ.REACTIVOS:
        yield f"D3 {r}", RJ.INSTRUCCIONES[r]


@pytest.mark.parametrize("frase", _REGLA_RETIRADA)
def test_los_prompts_vigentes_no_ponderan_la_primera_mencion(frase):
    """la posición de la mención se pondera DESPUÉS del juez, con la
    misma tabla de posición que visibilidad. Si el prompt vuelve a darle más
    peso a la primera mención (o a la primera valoración), la posición se
    cuenta dos veces. Sin distinguir mayúsculas: el prompt la escribió como
    «PRIMERA MENCION» y como «primera valoracion»."""
    for nombre, t in _vigentes():
        plano = " ".join(t.split()).lower()
        assert frase not in plano, (
            f"el prompt vigente de {nombre} vuelve a ponderar la primera "
            f"mención ({frase!r}): se retiró porque la posición ya "
            f"pondera después del juez")


def test_los_prompts_de_la_primera_aparicion_quedan_congelados():
    """Son los que produjeron las etiquetas `-v1` ya pagadas: el sha tiene
    que seguir siendo el de las filas de BigQuery."""
    assert P.PROMPT_SHA_PRIMERA == "59f7464ed750c2db"
    assert RJ.PROMPT_SHA_PRIMERA == "6d5f5ef723032c08"
    assert P.PROMPT_SHA != P.PROMPT_SHA_PRIMERA
    assert RJ.PROMPT_SHA != RJ.PROMPT_SHA_PRIMERA
    assert "EN ESA aparicion" in P.INSTRUCCION_POL_PRIMERA
    # el schema congelado no lleva `conflicto`
    assert "conflicto" not in json.dumps(RJ.schema("1.2", conflicto=False))
    assert "conflicto" in json.dumps(RJ.schema("1.2"))


def test_el_mensaje_nombra_la_marca_y_cuantas_veces_aparece():
    c = _caso()
    for msg in (P.mensaje_usuario(c), RJ.mensaje_usuario(_caso("1.2"))):
        assert "MARCAS A CLASIFICAR (2)" in msg
        assert "primera aparicion como «Colmena»; el texto la nombra 3 veces" in msg
        # sin `veces` conocido (aparición de una persona) no se inventa
        assert "«Banmédica»\n" in msg or msg.rstrip().endswith("«Banmédica»")
        # solo la primera aparición lleva la marca
        assert msg.count("⟦2⟧") == 1 and msg.count("⟦1⟧") == 1
        assert "⟦2⟧Colmena y" in msg and "1. Colmena Golden" in msg


def test_veces_viene_del_matcher_y_no_de_una_persona():
    assert P.veces_de({"veces": 4, "origen": "matcher"}) == 4
    assert P.veces_de({"veces": 1, "origen": "persona"}) is None
    m = P.MencionCaso("x", "X", "X", 1, "m", 1)
    assert "nombra 1 vez" in P.linea_de_marca(1, m)


def test_los_cuerpos_de_los_proveedores_llevan_el_prompt_nuevo():
    c = _caso()
    for j in P.JUECES_PILOTO:
        l = P.linea_batch(j, c)
        s = str(l)
        assert "LA RESPUESTA COMPLETA" in s and "MARCAS A CLASIFICAR" in s
        lr = RJ.linea_batch(j, _caso("1.4"))
        assert "LA RESPUESTA COMPLETA" in str(lr)


# --------------------------------------------------------------- versiones

def test_el_rotulo_del_juez_lleva_la_semantica():
    j = P.JUEZ_OPENAI
    assert P.juez_version(j) == f"pol-gpt-6-luna@default-v2+p-{P.PROMPT_SHA}"
    assert P.juez_version_primera(j) == \
        "pol-gpt-6-luna@default-v1+p-59f7464ed750c2db"
    assert RJ.juez_version(j) == f"rec-gpt-6-luna@default-v2+p-{RJ.PROMPT_SHA}"
    assert RJ.juez_version_primera(j) == \
        "rec-gpt-6-luna@default-v1+p-6d5f5ef723032c08"
    assert P.semantica_de(P.juez_version(j)) == P.SEMANTICA_RESPUESTA
    assert P.semantica_de(RJ.juez_version_primera(j)) == P.SEMANTICA_PRIMERA
    with pytest.raises(ValueError):
        P.semantica_de("pol-gpt-6-luna@default-v9+p-59f7464ed750c2db")
    with pytest.raises(ValueError):
        P.semantica_de("j1")


def test_las_formulas_de_la_primera_aparicion_conservan_su_rotulo():
    """Calculadas (no publicadas) con los jueces `-v1`: su huella no se mueve
    porque cambie el prompt vigente."""
    assert F.conf_f5("D").version == "conf-f5+f-5ff887f0d54a"
    assert F.conf_f6("D").version == "conf-f6+f-8d8da044022b"
    assert F.rec_f4("D").version == "rec-f4+f-7f79b9675f97"
    assert F.rec_f5("D").version == "rec-f5+f-6ad55b12b428"


def test_conf_f7_y_rec_f6_son_las_anteriores_con_los_jueces_nuevos():
    from dataclasses import replace
    c6, c7 = F.conf_f6("D"), F.conf_f7("D")
    assert c7.regla_signo.jueces == P.huella_de_lente(P.lente())
    assert c6.regla_signo.jueces == P.huella_de_lente(
        P.lente(P.juez_version_primera))
    assert c7.regla_signo.jueces != c6.regla_signo.jueces
    assert replace(c7, nombre="conf-f6", regla_signo=c6.regla_signo,
                   nota=c6.nota) == c6
    r5, r6 = F.rec_f5("D"), F.rec_f6("D")
    assert r6.regla_etiqueta.jueces == P.huella_de_lente(RJ.lente())
    assert r6.regla_etiqueta.jueces != r5.regla_etiqueta.jueces
    assert replace(r6, nombre="rec-f5", regla_etiqueta=r5.regla_etiqueta,
                   nota=r5.nota) == r5


# ------------------------------------------------------- vistas: la lente

def test_una_lente_no_mezcla_semanticas():
    mezcla = P.lente() + [P.juez_version_primera(P.JUEZ_OPENAI)]
    with pytest.raises(ValueError, match="mezcla"):
        P.exige_corte_de_decisiones(mezcla)
    with pytest.raises(ValueError, match="mezcla"):
        B.create_view_vigente_sql("p", "d", mezcla, decisiones_desde=CORTE)
    with pytest.raises(ValueError, match="mezcla"):
        RB.create_view_sql("p", "d", jueces=RJ.lente() + ["j1"],
                           decisiones_desde=CORTE)


@pytest.mark.parametrize("construir", [
    lambda c: B.create_view_vigente_sql("p", "d", P.lente(),
                                        decisiones_desde=c),
    lambda c: RB.create_view_sql("p", "d", jueces=RJ.lente(),
                                 decisiones_desde=c),
])
def test_la_vista_de_respuesta_completa_exige_el_corte_de_decisiones(construir):
    with pytest.raises(ValueError, match="decisiones_desde"):
        construir(None)
    sql = construir(CORTE)
    assert "decidido_en >= TIMESTAMP '2026-11-03T00:00:00+00:00'" in sql


def test_el_corte_va_en_la_decision_humana_y_no_en_la_revision():
    for sql, tabla in ((B.create_view_vigente_sql(
                            "p", "d", P.lente(), decisiones_desde=CORTE),
                        "`p.d.polaridad_decision`"),
                       (RB.create_view_sql("p", "d", decisiones_desde=CORTE),
                        "`p.d.recomendacion_decision`")):
        i = sql.index(tabla)
        assert "decidido_en >= TIMESTAMP" in sql[i:sql.index("QUALIFY", i)]
        assert sql.count("decidido_en >= TIMESTAMP") == 1
        j = sql.index("`p.d.polaridad_revision`")
        assert "decidido_en >= TIMESTAMP" not in \
            sql[j:sql.index("QUALIFY", j)]


def test_la_vista_de_la_primera_aparicion_no_cambia():
    """Con la lente `-v1` (la desplegada hoy) el SQL es el de siempre: sin
    corte, y sin exigirlo."""
    vieja = B.create_view_vigente_sql("p", "d", P.lente(P.juez_version_primera))
    assert "decidido_en >=" not in vieja
    rvieja = RB.create_view_sql("p", "d",
                                jueces=RJ.lente(RJ.juez_version_primera))
    assert "decidido_en >=" not in rvieja


@pytest.mark.parametrize("malo", ["2026-11-03", "ayer",
                                  "2026-11-03T00:00:00' OR TRUE --"])
def test_el_corte_tiene_que_ser_un_instante_con_zona(malo):
    with pytest.raises(ValueError):
        B.create_view_vigente_sql("p", "d", P.lente(), decisiones_desde=malo)


# ------------------------------------- el lector: dimension_alpha y la vista

def _vq(tabla, semantica):
    return VF.view_query(tabla, semantica)


@pytest.mark.parametrize("formula,semantica", [
    (F.conf_f6, P.SEMANTICA_PRIMERA), (F.conf_f7, P.SEMANTICA_RESPUESTA),
    (F.rec_f5, P.SEMANTICA_PRIMERA), (F.rec_f6, P.SEMANTICA_RESPUESTA),
    (F.conf_f3, P.SEMANTICA_PRIMERA), (F.rec_f1, P.SEMANTICA_PRIMERA),
])
def test_la_formula_lee_la_vista_de_su_semantica(formula, semantica):
    f = formula("D")
    DA.verificar_lente(_vq(DA.vista_de(f), semantica), f)


@pytest.mark.parametrize("formula,semantica", [
    (F.conf_f6, P.SEMANTICA_RESPUESTA), (F.conf_f7, P.SEMANTICA_PRIMERA),
    (F.rec_f5, P.SEMANTICA_RESPUESTA), (F.rec_f6, P.SEMANTICA_PRIMERA),
    # sin jueces en la huella: anteriores a los jueces de la respuesta completa
    (F.conf_f3, P.SEMANTICA_RESPUESTA), (F.rec_f1, P.SEMANTICA_RESPUESTA),
])
def test_la_formula_no_lee_la_vista_de_la_otra_semantica(formula, semantica):
    f = formula("D")
    with pytest.raises(DA.LenteDiscrepa):
        DA.verificar_lente(_vq(DA.vista_de(f), semantica), f)


@pytest.mark.parametrize("formula", [F.conf_f7, F.rec_f6])
def test_la_vista_nueva_sin_corte_no_se_lee(formula):
    f = formula("D")
    vq = _vq(DA.vista_de(f), P.SEMANTICA_RESPUESTA)
    sin_corte = "\n".join(l for l in vq.splitlines()
                          if "decidido_en >= TIMESTAMP" not in l)
    assert sin_corte != vq
    with pytest.raises(DA.LenteDiscrepa, match="corte"):
        DA.verificar_lente(sin_corte, f)


def test_la_vista_con_un_juez_de_menos_no_se_lee():
    f = F.conf_f7("D")
    vq = B.create_view_vigente_sql("p", "d", P.lente()[:2],
                                   decisiones_desde=CORTE)
    with pytest.raises(DA.LenteDiscrepa):
        DA.verificar_lente(vq, f)


def test_cargar_polaridades_verifica_antes_de_consultar():
    consultas = []
    cli = types.SimpleNamespace(
        get_table=VF.get_table(P.SEMANTICA_PRIMERA),
        query=lambda *a, **k: consultas.append(a))
    with pytest.raises(DA.LenteDiscrepa):
        DA.cargar_polaridades(cli, "p", "d", "run", F.conf_f7("D"))
    assert consultas == []
