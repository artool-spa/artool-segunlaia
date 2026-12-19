"""D2 Confiabilidad con signo: `conf-f2` (D57).

Lo que se fija acá:

* el puntaje de cada mención es el de su tramo (D49, con el empate por lista
  de D50) por el signo de su polaridad: positivo +1, negativo −1, neutral y
  mixto 0;
* una mención `pendiente` queda FUERA (no cuenta como 0) y sigue ocupando su
  posición para las demás marcas, porque el texto la nombró;
* `conf-f2` es una fórmula NUEVA: `conf-f1` y `vis-f2` conservan su huella,
  así que las filas ya escritas no se pueden pisar;
* el piso de ruido se mide con el puntaje con signo (rango 200), no se hereda;
* regresión contra la medición de referencia: Energía eléctrica, Enel
  2/9/2/1 → −36,79 (réplica de `alpha-v1-20260919`, nivel categoría,
  `alias-v4+u-5c8d9a914c33`, escenario D; la réplica reproduce las 427 filas
  `conf-f1` de BigQuery con |Δ| ≤ 5e-5).
"""
from __future__ import annotations

import argparse
import types

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.formula import ErrorFormula, ReglaSigno
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Respuesta, visibilidad_categoria)


def _r(rid, plat, men, pols=None, grupos=()):
    return Respuesta(response_id=rid, platform=plat, menciones=men,
                     grupos_lista=tuple(frozenset(g) for g in grupos),
                     polaridades=pols or {})


def _una_superficie(rs, marcas, formula):
    return {b: p.visibilidad for b, p in visibilidad_categoria(
        rs, marcas, pesos={"chatgpt": 1.0}, formula=formula).items()}


# ------------------------------------------------------------- el rótulo

class TestEsUnaFormulaNueva:
    def test_conf_f2_tiene_su_propio_formula_version(self):
        f2, f1 = F.conf_f2(), F.conf_f1()
        assert f2.version.startswith("conf-f2+f-")
        assert f2.huella != f1.huella

    def test_conf_f1_y_vis_f2_conservan_su_huella(self):
        """Las huellas de BigQuery. Si cambian, las filas escritas quedan
        huérfanas o —peor— una fórmula nueva hereda un rótulo viejo."""
        assert F.conf_f1("D").version == "conf-f1+f-9eb78e2df4a6"
        assert F.vis_f2("D").version == "vis-f2+f-0cf163b58758"
        assert F.vis_f1().version == "vis-f1+f-fc0145617bdd"

    def test_conf_f2_es_conf_f1_mas_el_signo(self):
        f2, f1 = F.conf_f2(), F.conf_f1()
        assert f1.regla_signo is None
        assert f2.regla_signo is not None
        for campo in ("reactivos", "tramos", "escenario", "pesos_declarados",
                      "regla_lista", "decimales", "prominencia_derivada",
                      "incluir_copilot", "ausente"):
            assert getattr(f2, campo) == getattr(f1, campo), campo

    def test_la_regla_de_signo_entra_en_la_huella(self):
        import dataclasses
        f2 = F.conf_f2()
        otra = dataclasses.replace(f2, regla_signo=ReglaSigno(
            signos=(("mixto", 0), ("negativo", -1), ("neutral", 1),
                    ("positivo", 1)),
            excluidas=("pendiente",), fuente=f2.regla_signo.fuente))
        assert otra.huella != f2.huella

    def test_las_dimensiones_se_calculan_con_la_regla_de_atribucion(self):
        assert F.de_dimension("confiabilidad").regla_atribucion == F.ATRIBUCION_C11
        assert F.de_dimension("visibilidad").regla_atribucion == F.ATRIBUCION_C11
        # vis-f2 y conf-f2 siguen reproducibles con la huella publicada.
        assert F.vis_f2("D").version == "vis-f2+f-0cf163b58758"
        assert F.conf_f2("D").version == "conf-f2+f-cf15ca309a11"

    def test_la_regla_de_signo(self):
        r = F.conf_f2().regla_signo
        assert [r.signo(p) for p in ("positivo", "negativo", "neutral",
                                     "mixto", "pendiente")] == [1, -1, 0, 0, None]
        assert r.fuente == "polaridad_consenso_vigente.polaridad"

    def test_polaridad_desconocida_levanta(self):
        with pytest.raises(ErrorFormula, match="desconocida"):
            F.conf_f2().regla_signo.signo("muy_positivo")

    @pytest.mark.parametrize("kw, msg", [
        (dict(signos=(("positivo", 2),), excluidas=()), "−1, 0 o 1"),
        (dict(signos=(("positivo", 1),), excluidas=("positivo",)), "excluida"),
        (dict(signos=(), excluidas=()), "sin signos"),
    ])
    def test_regla_imposible_levanta(self, kw, msg):
        with pytest.raises(ErrorFormula, match=msg):
            ReglaSigno(fuente="x", **kw)


# ------------------------------------------------------------- el signo

class TestElSigno:
    F2 = F.conf_f2()

    @pytest.mark.parametrize("pol, esperado", [
        ("positivo", 100.0), ("negativo", -100.0),
        ("neutral", 0.0), ("mixto", 0.0)])
    def test_primera_posicion_por_signo(self, pol, esperado):
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": pol})]
        assert _una_superficie(rs, ["a", "b"], self.F2)["a"] == esperado

    def test_el_tramo_se_conserva_bajo_el_signo(self):
        """Segunda posición negativa = −80, no −100: la posición sigue
        pesando (se eligió V1, tramo × signo)."""
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 50},
                 {"a": "positivo", "b": "negativo"})]
        q = _una_superficie(rs, ["a", "b"], self.F2)
        assert q == {"a": 100.0, "b": -80.0}

    def test_el_negativo_resta_del_promedio(self):
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "positivo"}),
              _r("r2", "chatgpt", {"a": 10}, {"a": "negativo"}),
              _r("r3", "chatgpt", {"a": 10}, {"a": "negativo"})]
        assert _una_superficie(rs, ["a"], self.F2)["a"] == pytest.approx(-100 / 3)

    def test_la_marca_no_nombrada_vale_cero(self):
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "negativo"})]
        assert _una_superficie(rs, ["a", "b"], self.F2)["b"] == 0.0

    def test_el_empate_por_lista_se_promedia_antes_del_signo(self):
        """a y b enumeradas juntas (D50) reciben 90 cada una; el signo va
        después, por marca: +90 y −90."""
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 20},
                 {"a": "positivo", "b": "negativo"}, grupos=[{"a", "b"}])]
        assert _una_superficie(rs, ["a", "b"], self.F2) == {"a": 90.0, "b": -90.0}

    def test_presencia_efectiva_no_lleva_signo(self):
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "negativo"})]
        p = visibilidad_categoria(rs, ["a"], pesos={"chatgpt": 1.0},
                                  formula=self.F2)["a"]
        assert p.visibilidad == -100.0
        assert p.presencia_efectiva == 100.0
        assert p.prominencia == -100.0      # D27: puntaje / presencia × 100

    def test_todo_positivo_da_exactamente_conf_f1(self):
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 900, "c": 5000},
                 {"a": "positivo", "b": "positivo", "c": "positivo"}),
              _r("r2", "gemini", {"b": 10}, {"b": "positivo"}),
              _r("r3", "gemini", {}, {})]
        f1 = visibilidad_categoria(rs, ["a", "b", "c"], formula=F.conf_f1())
        f2 = visibilidad_categoria(rs, ["a", "b", "c"], formula=self.F2)
        assert {b: p.visibilidad for b, p in f1.items()} == \
               {b: p.visibilidad for b, p in f2.items()}

    def test_conf_f1_ignora_las_polaridades(self):
        """Las filas `conf-f1` no se tocan: con la fórmula vieja el negativo
        sigue sumando, aunque la respuesta traiga polaridades."""
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "negativo"})]
        assert _una_superficie(rs, ["a"], F.conf_f1())["a"] == 100.0

    def test_D1_no_mira_polaridades(self):
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "negativo"})]
        assert _una_superficie(rs, ["a"], F.vis_f2())["a"] == 100.0

    def test_rango_menos_cien_a_cien(self):
        rs = [_r(f"r{i}", plat, {"a": 10, "b": 20},
                 {"a": "negativo", "b": "positivo"})
              for i, plat in enumerate(PESOS.ESCENARIOS["D"])]
        q = visibilidad_categoria(rs, ["a", "b"], pesos=PESOS.vigentes(),
                                  formula=self.F2)
        assert q["a"].visibilidad == pytest.approx(-100.0)
        assert q["b"].visibilidad == pytest.approx(80.0)


class TestPendienteFuera:
    F2 = F.conf_f2()

    def test_pendiente_no_cuenta_como_cero(self):
        """Dos respuestas: una pendiente y una positiva en primera posición.
        Fuera → 100. Como cero → 50."""
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "pendiente"}),
              _r("r2", "chatgpt", {"a": 10}, {"a": "positivo"})]
        assert _una_superficie(rs, ["a"], self.F2)["a"] == 100.0

    def test_pendiente_sigue_ocupando_su_posicion(self):
        """El texto la nombró primero: b queda segunda (80), no primera."""
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 20},
                 {"a": "pendiente", "b": "positivo"}),
              _r("r2", "chatgpt", {}, {})]
        assert _una_superficie(rs, ["a", "b"], self.F2)["b"] == 40.0

    def test_pendiente_saca_la_respuesta_solo_a_esa_marca(self):
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 20},
                 {"a": "pendiente", "b": "positivo"}),
              _r("r2", "chatgpt", {}, {})]
        q = _una_superficie(rs, ["a", "b"], self.F2)
        assert q["b"] == 40.0      # (80 + 0) / 2: b conserva las dos
        assert q["a"] == 0.0       # a solo tiene r2

    def test_superficie_sin_dato_para_la_marca_sale_del_promedio(self):
        """Si en una superficie todas las menciones de la marca están
        pendientes, esa superficie no aporta: no se inventa un 0."""
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "pendiente"}),
              _r("r2", "gemini", {"a": 10}, {"a": "negativo"})]
        q = visibilidad_categoria(rs, ["a"], pesos={"chatgpt": 1.0,
                                                   "gemini": 1.0},
                                  formula=self.F2)
        assert q["a"].visibilidad == -100.0
        assert q["a"].superficies == 1

    def test_marca_con_todas_sus_menciones_pendientes_levanta(self):
        """Sin ninguna observación no hay número: levanta y dice por qué,
        en vez de inventar un 0."""
        rs = [_r("r1", "chatgpt", {"a": 10}, {"a": "pendiente"})]
        with pytest.raises(ErrorVisibilidad, match="pendiente"):
            _una_superficie(rs, ["a"], self.F2)


class TestSinPolaridadNoHayNumero:
    def test_mencion_sin_polaridad_levanta(self):
        """Una mención sin juzgar NO vale 0: sería un número redondo y
        plausible sobre un dato que falta."""
        rs = [_r("r1", "chatgpt", {"a": 10, "b": 20}, {"a": "positivo"})]
        with pytest.raises(ErrorVisibilidad, match="sin polaridad"):
            visibilidad_categoria(rs, ["a", "b"], formula=F.conf_f2())

    def test_marca_fuera_del_universo_no_necesita_polaridad(self):
        rs = [_r("r1", "chatgpt", {"a": 10, "otra": 5}, {"a": "positivo"})]
        assert _una_superficie(rs, ["a"], F.conf_f2())["a"] == 100.0


# --------------------------------------- regresión contra la medición

#: Energía eléctrica, reactivo 1.3, `alpha-v1-20260919`, matcher
#: `alias-v4+u-5c8d9a914c33`, polaridad de `polaridad_consenso_vigente`
#: (archivos de `_archivo/segunlaia/medicion-reclamo-confiabilidad/`,
#: extraídos con `variantes-d2/extraer_energia.py`). Solo las marcas de la
#: categoría; offsets reales; el grupo de lista de chatgpt/3 es el que da
#: `listas.grupos_de_lista` sobre el texto.
MARCAS_ENERGIA = ("aes-andes", "cge", "chilquinta", "colbun", "enel-chile",
                  "engie-chile", "saesa", "transelec")
RESPUESTAS_ENERGIA = (
    ('chatgpt', 1, {'cge': 2298, 'chilquinta': 1283, 'colbun': 2602, 'enel-chile': 2619, 'engie-chile': 2635, 'saesa': 1700, 'transelec': 2660}, (), {'cge': 'neutral', 'chilquinta': 'negativo', 'colbun': 'neutral', 'enel-chile': 'neutral', 'engie-chile': 'neutral', 'saesa': 'negativo', 'transelec': 'neutral'}),
    ('chatgpt', 2, {'chilquinta': 1867, 'saesa': 2252}, (), {'chilquinta': 'negativo', 'saesa': 'negativo'}),
    ('chatgpt', 3, {'cge': 1387, 'colbun': 1452, 'enel-chile': 1436, 'saesa': 875}, (('colbun', 'enel-chile'),), {'cge': 'mixto', 'colbun': 'mixto', 'enel-chile': 'mixto', 'saesa': 'negativo'}),
    ('claude', 1, {'chilquinta': 4596, 'enel-chile': 3485, 'transelec': 3131}, (), {'chilquinta': 'positivo', 'enel-chile': 'negativo', 'transelec': 'negativo'}),
    ('claude', 2, {'cge': 3541, 'enel-chile': 3521}, (), {'cge': 'neutral', 'enel-chile': 'neutral'}),
    ('claude', 3, {'cge': 2367, 'chilquinta': 741, 'enel-chile': 2360}, (), {'cge': 'negativo', 'chilquinta': 'positivo', 'enel-chile': 'negativo'}),
    ('copilot', 1, {'chilquinta': 3908, 'enel-chile': 2597}, (), {'chilquinta': 'positivo', 'enel-chile': 'negativo'}),
    ('copilot', 2, {'cge': 384, 'chilquinta': 1406, 'enel-chile': 204, 'saesa': 1279}, (), {'cge': 'negativo', 'chilquinta': 'positivo', 'enel-chile': 'positivo', 'saesa': 'positivo'}),
    ('copilot', 3, {'cge': 304, 'chilquinta': 1351, 'enel-chile': 202, 'saesa': 1168}, (), {'cge': 'negativo', 'chilquinta': 'positivo', 'enel-chile': 'positivo', 'saesa': 'positivo'}),
    ('gemini', 1, {'cge': 1917, 'enel-chile': 1910}, (), {'cge': 'negativo', 'enel-chile': 'negativo'}),
    ('gemini', 2, {'cge': 2118, 'enel-chile': 2111}, (), {'cge': 'negativo', 'enel-chile': 'negativo'}),
    ('gemini', 3, {'cge': 2145, 'enel-chile': 2137}, (), {'cge': 'negativo', 'enel-chile': 'negativo'}),
    ('google_ai_mode', 1, {'cge': 1476, 'enel-chile': 1455}, (), {'cge': 'negativo', 'enel-chile': 'negativo'}),
    ('google_ai_mode', 2, {}, (), {}),
    ('google_ai_mode', 3, {}, (), {}),
    ('perplexity', 1, {'chilquinta': 778, 'engie-chile': 1074}, (), {'chilquinta': 'positivo', 'engie-chile': 'positivo'}),
    ('perplexity', 2, {'enel-chile': 827, 'engie-chile': 1396, 'transelec': 1515}, (), {'enel-chile': 'negativo', 'engie-chile': 'positivo', 'transelec': 'neutral'}),
    ('perplexity', 3, {'enel-chile': 705, 'engie-chile': 1346}, (), {'enel-chile': 'negativo', 'engie-chile': 'positivo'}),
)

#: `conf-f1` = las filas de BigQuery (`dimension_marca`, confiabilidad,
#: escenario D, `conf-f1+f-9eb78e2df4a6`); `conf-f2` = la variante V1 de la
#: medición de referencia.
ESPERADO_ENERGIA = {
    #                conf-f1     conf-f2
    "enel-chile":   (54.2333, -36.7867),
    "cge":          (46.3,    -29.0533),
    "chilquinta":   (30.2067, -10.9933),
    "saesa":        (29.1,    -24.46),
    "transelec":    (6.5733,   -3.5333),
    "colbun":       (6.18,      0.0),
    "engie-chile":  (5.98,      3.92),
    "aes-andes":    (0.0,       0.0),
}


def _energia():
    return [_r(f"{p}-{run}", p, men, pols, grupos)
            for p, run, men, grupos, pols in RESPUESTAS_ENERGIA]


def test_energia_conteo_de_enel_es_el_medido():
    from collections import Counter
    c = Counter(pols["enel-chile"] for *_, pols in RESPUESTAS_ENERGIA
                if "enel-chile" in pols)
    assert (c["positivo"], c["negativo"], c["neutral"], c["mixto"]) == (2, 9, 2, 1)


@pytest.mark.parametrize("i, formula", [(0, F.conf_f1), (1, F.conf_f2)],
                         ids=["conf-f1", "conf-f2"])
def test_regresion_energia_electrica(i, formula):
    # Cifras medidas con los pesos de D.
    f = formula("D")
    q = visibilidad_categoria(_energia(), list(MARCAS_ENERGIA),
                              pesos=f.pesos(), formula=f)
    obtenido = {b: round(p.visibilidad, 4) for b, p in q.items()}
    assert obtenido == pytest.approx(
        {b: v[i] for b, v in ESPERADO_ENERGIA.items()}, abs=1e-4)


# ------------------------------------- piso de ruido a rango 200

def test_el_piso_de_ruido_se_mide_con_el_signo():
    """El umbral sale de las series POR CORRIDA calculadas con la fórmula
    de la dimensión. En Energía eléctrica, el signo cambia el umbral."""
    from segunlaia.scoring.piso_ruido import piso_por_categoria
    umbral = {}
    for nombre, formula in (("f1", F.conf_f1()), ("f2", F.conf_f2())):
        serie = {b: [] for b in MARCAS_ENERGIA}
        for run in (1, 2, 3):
            rs = [_r(f"{p}-{r}", p, men, pols, grupos)
                  for p, r, men, grupos, pols in RESPUESTAS_ENERGIA if r == run]
            q = visibilidad_categoria(rs, list(MARCAS_ENERGIA), formula=formula)
            for b in MARCAS_ENERGIA:
                serie[b].append(q[b].visibilidad)
        # piso_por_categoria exige ≥2 categorías: la segunda es una copia.
        pisos, _ = piso_por_categoria({"energia": serie, "copia": serie},
                                      corridas=3)
        umbral[nombre] = pisos["energia"].umbral("90")
        if nombre == "f2":
            assert min(min(v) for v in serie.values()) < 0
    assert umbral["f1"] != pytest.approx(umbral["f2"])


# ------------------------------------- dimension_alpha: de dónde sale el signo

def _fila(**k):
    from tests.scoring.test_multicategoria_scoring import Fila
    return Fila(**k)


class ClienteRuteado:
    """BigQuery falso que contesta según la tabla que se consulta."""
    def __init__(self, corpus, polaridades):
        self.corpus, self.polaridades = corpus, polaridades
        self.consultas = []
        # Las fórmulas de estos tests son las `-f3` (sin jueces en la
        # huella): la vista desplegada es la de la primera aparición.
        from tests.scoring.vistas_falsas import get_table
        self.get_table = get_table("primera-aparicion")

    def query(self, sql, job_config=None):
        self.consultas.append((sql, job_config))
        if "WHERE decision IS NOT NULL" in sql:   # atribucion.decisiones_sql
            return types.SimpleNamespace(result=lambda: [])
        filas = (self.polaridades if "polaridad_consenso_vigente" in sql
                 else self.corpus)
        return types.SimpleNamespace(result=lambda: list(filas))


def _universo(monkeypatch, tmp_path):
    from segunlaia import config as CFG
    from scripts import dimension_alpha as DA
    from tests.scoring.test_multicategoria_scoring import _escribir, _marca
    # cat-b existe porque el piso de ruido exige ≥2 categorías; sus marcas
    # (c, d) son siempre positivas y no se miran.
    _escribir(tmp_path, [_marca("a", ["cat-a"]), _marca("b", ["cat-a"]),
                         _marca("c", ["cat-b"]), _marca("d", ["cat-b"])],
              con_grupos=True)
    monkeypatch.setattr(CFG, "DATA_DIR", tmp_path)
    monkeypatch.setattr(DA, "DATA_DIR", tmp_path)
    # Estos tests miden el cálculo CON margen de ruido (`vis-f3`/`conf-f3`,
    # que siguen reproducibles); el puesto estricto de las fórmulas que se
    # publican (`*-f4`) está en `test_sin_empates.py`.
    from segunlaia.scoring import formula as _F
    a_f3 = {_F.vis_f4: _F.vis_f3, _F.vis_f5: _F.vis_f3, _F.conf_f4: _F.conf_f3,
            _F.conf_f5: _F.conf_f3, _F.conf_f6: _F.conf_f3,
            _F.conf_f7: _F.conf_f3, _F.conf_f8: _F.conf_f3}
    monkeypatch.setattr(_F, "_POR_DIMENSION", {
        k: a_f3.get(v, v) for k, v in _F._POR_DIMENSION.items()})
    return DA


def _corpus_ab(pol_a="negativo", pol_b="positivo", eliminada_a=False):
    """3 corridas × 6 superficies. cat-a: a primera, b segunda."""
    corpus, pols = [], []
    for run in (1, 2, 3):
        for plat in PESOS.ESCENARIOS["D"]:
            rid = f"{plat}-{run}"
            for b, pos in (("a", 10), ("b", 50)):
                corpus.append(_fila(response_id=rid, platform=plat,
                                    category_id="cat-a", run_index=run,
                                    answer_text="t" * 200, brand_id=b,
                                    reactivo_id="1.3",
                                    pos_char=pos, largo_mencion=1))
            for b, pos in (("c", 10), ("d", 50)):
                corpus.append(_fila(response_id=rid + "-b", platform=plat,
                                    category_id="cat-b", run_index=run,
                                    answer_text="t" * 200, brand_id=b,
                                    reactivo_id="1.3",
                                    pos_char=pos, largo_mencion=1))
                pols.append(_fila(response_id=rid + "-b", brand_id=b,
                                  pos_char=pos, polaridad="positivo",
                                  mencion_eliminada=False))
            # el signo de a varía entre corridas para que haya ruido
            pa = pol_a if run != 2 else "positivo"
            pols += [_fila(response_id=rid, brand_id="a", pos_char=10,
                           polaridad=pa, mencion_eliminada=eliminada_a),
                     _fila(response_id=rid, brand_id="b", pos_char=50,
                           polaridad=pol_b, mencion_eliminada=False)]
    return corpus, pols


def _args():
    return argparse.Namespace(project="p", dataset="d",
                              run_id="alpha-v1-20260919",
                              matcher_version="alias-v7+u-bb8ab51319ab",
                              confianza="90")


def test_calcular_confiabilidad_lee_la_polaridad_vigente(monkeypatch, tmp_path):
    DA = _universo(monkeypatch, tmp_path)
    corpus, pols = _corpus_ab()
    cl = ClienteRuteado(corpus, pols)
    r = DA.calcular(cl, _args(), "confiabilidad", "D")
    sql_pol = [(s, j) for s, j in cl.consultas
               if "polaridad_consenso_vigente" in s]
    assert len(sql_pol) == 1
    s, j = sql_pol[0]
    assert "run_id = @run_id" in s and "UNNEST(@reactivos)" in s
    # la vista VIGENTE (3 jueces de producción) y la polaridad EFECTIVA
    # ni la cruda ni `polaridad_juez`.
    assert "FROM `p.d.polaridad_consenso_vigente`" in s
    assert "polaridad_juez" not in s
    assert F.conf_f2().regla_signo.fuente == "polaridad_consenso_vigente.polaridad"
    params = {p.name: getattr(p, "value", None) or getattr(p, "values", None)
              for p in j.query_parameters}
    assert params["run_id"] == "alpha-v1-20260919"
    assert list(params["reactivos"]) == ["1.3"]
    fila = {f["brand_id"]: f for f in r["filas"] if f["category_id"] == "cat-a"}
    # a: −100 en las corridas 1 y 3, +100 en la 2 → −33,33
    assert fila["a"]["puntaje"] == pytest.approx(-100 / 3, abs=1e-3)
    assert fila["b"]["puntaje"] == pytest.approx(80.0)
    assert fila["a"]["formula_version"].startswith("conf-f3+f-")


def test_calcular_visibilidad_no_lee_polaridad(monkeypatch, tmp_path):
    DA = _universo(monkeypatch, tmp_path)
    corpus, pols = _corpus_ab()
    cl = ClienteRuteado(corpus, pols)
    r = DA.calcular(cl, _args(), "visibilidad", "D")
    # Lee las decisiones de atribución (`polaridad_revision`), no la vista
    # de polaridad.
    assert not any("polaridad_consenso" in s for s, _ in cl.consultas)
    assert {f["brand_id"]: f["puntaje"] for f in r["filas"]
            if f["category_id"] == "cat-a"} == {"a": 100.0, "b": 80.0}


def test_calcular_mide_el_umbral_con_el_signo(monkeypatch, tmp_path):
    """El umbral de D2 sale del puntaje con signo: con a oscilando entre
    −100 y +100 el piso es más ancho que con todo positivo."""
    DA = _universo(monkeypatch, tmp_path)
    con_signo = DA.calcular(ClienteRuteado(*_corpus_ab()), _args(),
                            "confiabilidad", "D")
    sin_signo = DA.calcular(ClienteRuteado(*_corpus_ab(pol_a="positivo")),
                            _args(), "confiabilidad", "D")
    assert sin_signo["umbral"]["cat-a"] == pytest.approx(0.0)
    assert con_signo["umbral"]["cat-a"] > 10


def test_mencion_eliminada_no_cuenta_ni_ocupa_posicion_sin_regla_de_atribucion():
    """`conf-f2` (sin regla de atribución): el corpus trae la mención y la
    vista la da por eliminada; sale del corpus: no cuenta ni ocupa
    posición, y b pasa a primera."""
    from scripts import dimension_alpha as DA
    corpus = {"cat-a": [(1, _r("r1", "chatgpt", {"a": 10, "b": 50}))]}
    pols = [_fila(response_id="r1", brand_id="a", pos_char=10,
                  polaridad="negativo", mencion_eliminada=True),
            _fila(response_id="r1", brand_id="b", pos_char=50,
                  polaridad="positivo", mencion_eliminada=False)]
    salida = DA.adjuntar_polaridades(corpus, pols, {"cat-a": ["a", "b"]})
    r = salida["cat-a"][0][1]
    assert r.menciones == {"b": 50}
    assert visibilidad_categoria([r], ["a", "b"], formula=F.conf_f2(),
                                 pesos={"chatgpt": 1.0})["b"].visibilidad == 100.0


def test_con_conf_f3_una_eliminada_en_el_corpus_detiene_el_calculo(
        monkeypatch, tmp_path):
    """`conf-f3`: el corpus ya viene sin las negadas. Si la vista da por
    eliminada una mención que el corpus trae, las dos fuentes discrepan y el
    cálculo se detiene en vez de descontarla otra vez."""
    DA = _universo(monkeypatch, tmp_path)
    with pytest.raises(DA.AtribucionDiscrepa, match="no dicen lo mismo"):
        DA.calcular(ClienteRuteado(*_corpus_ab(eliminada_a=True)), _args(),
                    "confiabilidad", "D")


# --- manda `menciones`; el consenso solo enriquece (repoblado de alias)
#
# `ancla_id` = sha256(run|response|brand|pos_char), sin matcher_version, y la
# vista agrupa solo por ancla: tras un repoblado quedan anclas juzgadas que ya
# no corresponden a ninguna mención vigente (suprimidas, movidas, fuera del
# universo) y menciones vigentes que nadie juzgó todavía.

def _puntajes(DA, corpus, pols):
    r = DA.calcular(ClienteRuteado(corpus, pols), _args(), "confiabilidad", "D")
    return ({f["brand_id"]: f["puntaje"] for f in r["filas"]
             if f["category_id"] == "cat-a"}, r)


def test_ancla_huerfana_en_el_consenso_no_mueve_el_puntaje(monkeypatch, tmp_path):
    """Anclas de marcas que no están en `menciones` (suprimidas), de una
    respuesta que no existe y de una posición vieja de una marca que sí está:
    ninguna se lee."""
    DA = _universo(monkeypatch, tmp_path)
    corpus, pols = _corpus_ab()
    base, _ = _puntajes(DA, corpus, pols)
    huerfanas = [
        _fila(response_id="chatgpt-1", brand_id="b", pos_char=999,
              polaridad="negativo", mencion_eliminada=False),   # posición vieja
        _fila(response_id="chatgpt-1", brand_id="w", pos_char=5,
              polaridad="negativo", mencion_eliminada=False),   # suprimida
        _fila(response_id="no-existe", brand_id="a", pos_char=10,
              polaridad="negativo", mencion_eliminada=False),   # otra respuesta
        _fila(response_id="gemini-2", brand_id="b", pos_char=7,
              polaridad="negativo", mencion_eliminada=True),    # eliminada vieja
    ]
    con, _ = _puntajes(DA, corpus, pols + huerfanas)
    assert con == base


def test_ancla_en_otro_offset_no_se_pega_a_la_mencion():
    """La mención vigente está en 10; el único juicio, en 11: es otra
    aparición (posición movida). No se pega: la mención queda sin juicio y
    la guardia lo dice."""
    from scripts import dimension_alpha as DA
    corpus = {"cat-a": [(1, _r("r1", "chatgpt", {"a": 10}))]}
    with pytest.raises(DA.FaltanJuicios, match="faltan 1 anclas por juzgar"):
        DA.adjuntar_polaridades(corpus, [_fila(
            response_id="r1", brand_id="a", pos_char=11,
            polaridad="negativo", mencion_eliminada=False)], {"cat-a": ["a"]})


def test_mencion_vigente_sin_juicio_levanta_con_cuantas_faltan(
        monkeypatch, tmp_path):
    """Guardia: no se cuenta como 0 ni se excluye en silencio; el
    mensaje dice cuántas faltan y que hay que juzgarlas antes de poblar."""
    DA = _universo(monkeypatch, tmp_path)
    corpus, pols = _corpus_ab()
    sin = [p for p in pols if not (p["brand_id"] == "b" and p["response_id"]
                                   in ("chatgpt-1", "gemini-2"))]
    with pytest.raises(DA.FaltanJuicios) as e:
        DA.calcular(ClienteRuteado(corpus, sin), _args(), "confiabilidad", "D")
    assert "faltan 2 anclas por juzgar" in str(e.value)
    assert "antes de poblar" in str(e.value)


def test_mencion_de_otra_categoria_sin_juicio_no_se_exige():
    """Una marca que no es de la categoría no entra al cálculo: su falta de
    juicio no bloquea."""
    from scripts import dimension_alpha as DA
    corpus = {"cat-a": [(1, _r("r1", "chatgpt", {"a": 10, "otra": 5}))]}
    salida = DA.adjuntar_polaridades(corpus, [_fila(
        response_id="r1", brand_id="a", pos_char=10, polaridad="positivo",
        mencion_eliminada=False)], {"cat-a": ["a"]})
    assert salida["cat-a"][0][1].polaridades == {"a": "positivo"}


def test_ancla_repetida_levanta():
    from scripts import dimension_alpha as DA
    corpus = {"cat-a": [(1, _r("r1", "chatgpt", {"a": 10}))]}
    f = dict(response_id="r1", brand_id="a", pos_char=10,
             polaridad="positivo", mencion_eliminada=False)
    with pytest.raises(ErrorVisibilidad, match="repetida"):
        DA.adjuntar_polaridades(corpus, [_fila(**f), _fila(**f)],
                                {"cat-a": ["a"]})


def test_sensibilidad_pesos_es_propiedad_del_par_categoria_marca():
    """la sensibilidad se mide por categoría; la descripción decía
    (brand_id, dimension) y una marca en dos categorías tiene dos."""
    from segunlaia.scoring.indice_bq import DESCRIPCIONES_COMPARABLE
    d = DESCRIPCIONES_COMPARABLE["sensibilidad_pesos"]
    assert "(brand_id, dimension, category_id)" in d
    assert "(brand_id, dimension) " not in d


def test_las_descripciones_dicen_la_escala_con_signo():
    """Con D2 de −100 a 100 el puntaje ya no es «0–100» ni «comparable entre
    dimensiones por construcción» (D57)."""
    from segunlaia.scoring.indice_bq import (
        DESCRIPCIONES_COMPARABLE as C, DESCRIPCIONES_DETALLE as D)
    p = C["puntaje"]
    assert "−100 a 100" in p and "NO ES COMPARABLE ENTRE DIMENSIONES" in p
    assert "por construcción" not in p
    assert not p.startswith("0–100")
    assert "−100 a 100" in C["superficies.puntaje"]
    assert "signo" in D["prominencia"]


def test_ninguna_superficie_es_juicio_y_el_docstring_lo_dice():
    assert PESOS.superficies_por_juicio() == set()
    assert "google_ai_mode" not in PESOS.superficies_por_juicio.__doc__
