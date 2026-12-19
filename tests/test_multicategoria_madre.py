"""Varias categorías por marca y marca madre.

Tres cosas se defienden acá:

1. El cargador rechaza, con un mensaje que nombra la marca y la regla,
   cada forma inválida de la jerarquía: madre inexistente, autorreferencia,
   más de una madre, madre fuera de «Grupos o Holdings», ciclos de 2 y 3.
2. La categoría especial «Grupos o Holdings» no genera NADA: ni tareas, ni
   conteos esperados, ni registros en el histograma del checkpoint.
3. La huella del universo: la fórmula nueva coincide con la previa en las
   marcas de una categoría y sin madre, es estable ante el orden de la lista
   de categorías, y la vigente sobre el YAML real queda fijada.

Los YAML de los casos límite son sintéticos para aislar cada regla. Las
categorías preguntables se toman del YAML REAL, para que la gramática y las
omisiones sean las de verdad. La jerarquía real (PR de datos de grupos) la
fija `tests/test_grupos_aplicados.py`.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

from segunlaia import config as cfg
from segunlaia.config import (
    AlphaConfigError,
    AlphaCountMismatch,
    Brand,
    Category,
    RunConfig,
    categorias_de_pregunta,
    expand_alpha_tasks,
    expected_alpha_counts,
    expected_questions_per_brand,
    expected_questions_per_category,
    expected_registros_histogram,
    load_alpha_brands,
    load_alpha_categories,
    load_reactivos,
    verify_alpha_counts,
)
from segunlaia.models import HarvestOutcome, build_row
from segunlaia.universo_version import describir_universo, huella_universo

DATA = Path(__file__).parent.parent / "data"

#: La huella vigente (C9, C10): 653 marcas, 844 alias, 58 categorías. Se movió
#: a propósito por Grupo Luksic como madre, Quillayes y
#: Surlat en una marca, el retiro de cuatro marcas, la batería v2
#: (combustibles-gas y fintech-pagos se separan en dos rubros cada uno) y los
#: alias de nombre completo de PwC, EY, Bain y Laboratorio Chile, y «MPC» de
#: Moller & Pérez-Cotapos.
#: Se movió de `u-629a721ee433` a esta por los rubros eléctricos: 15 marcas nuevas, 18 alias nuevos y `energia-electrica`
#: partido en distribución, generación y transmisión. 669 marcas, 867 alias,
#: 60 categorías.
#: Se movió de `u-476d7d329af9` a esta al sumar las 57 marcas de diciembre:
#: 726 marcas, 928 alias, 60 categorías.
#: Se movió de `u-6b152093508a` a esta al sumar comercio electrónico a
#: Falabella, Paris, Ripley, Líder, Sodimac y Tottus, y el alias «Mundo Líder» de Líder
#: (2026-12-03): 726 marcas, 929 alias, 60 categorías.
#: Con Petroprix, sin ENAP y con «Ripley.com» y «BuscaLibre.com»: 726 marcas, 930 alias, 60 categorías.
#: La de `menciones` de la v1 es `u-14696d0bddea` hasta el repoblado.
HUELLA_VIGENTE = "u-fc4e80278f08"

GRUPOS = Category(category_id="grupos-holdings", name="Grupos o Holdings",
                  especial=cfg.ESPECIAL_GRUPOS)


@pytest.fixture(scope="module")
def reactivos():
    return load_reactivos(DATA / "reactivos.alpha.yaml")


@pytest.fixture(scope="module")
def reales():
    return {c.category_id: c for c in
            load_alpha_categories(DATA / "categories.alpha.yaml")}


@pytest.fixture(scope="module")
def categorias(reales):
    """Dos preguntables reales (una que omite `4.1-base` y otra que no) y
    la especial."""
    return [reales["aerolineas"], reales["mineria"], GRUPOS]


def _marca(brand_id, cats, madre=None, **kw):
    # `tipo_entidad`: sin él, el registro financiero no se puede armar
    # (batería v2: el texto depende del tipo de entidad).
    kw.setdefault("tipo_entidad", "empresa")
    return Brand(brand_id=brand_id, name=brand_id.upper(), aliases=[],
                 category_id=cats[0], categorias_extra=tuple(cats[1:]),
                 segmento="B2C", riesgo_matching="bajo", marca_madre=madre,
                 **kw)


# =====================================================================
# Cargador de categorías
# =====================================================================

_CAT_NORMAL = (
    "  - category_id: {id}\n    name: N\n    tipo_consumo: t\n"
    "    sujeto: persona\n    phrase_plural_art: a\n"
    "    phrase_singular_indef: b\n    phrase_singular_def: c\n"
    "    phrase_plural_simple: d\n")
_CAT_GRUPOS = ("  - category_id: {id}\n    name: Grupos o Holdings\n"
               "    especial: grupos\n")


def _cats_yaml(tmp_path, cuerpo, nombre="categories.alpha.yaml"):
    p = tmp_path / nombre
    p.write_text("categories:\n" + cuerpo, encoding="utf-8")
    return p


class TestCargadorDeCategorias:
    def test_la_especial_carga_sin_textos_de_pregunta(self, tmp_path):
        p = _cats_yaml(tmp_path, _CAT_NORMAL.format(id="a")
                       + _CAT_GRUPOS.format(id="grupos-holdings"))
        cats = {c.category_id: c for c in load_alpha_categories(p)}
        assert cats["grupos-holdings"].es_grupos
        assert not cats["grupos-holdings"].preguntable
        assert cats["a"].preguntable and not cats["a"].es_grupos

    def test_una_normal_sigue_exigiendo_los_textos(self, tmp_path):
        p = _cats_yaml(tmp_path, "  - category_id: a\n    name: A\n")
        with pytest.raises(AlphaConfigError, match="faltan campos"):
            load_alpha_categories(p)

    def test_rechaza_un_especial_desconocido(self, tmp_path):
        p = _cats_yaml(tmp_path, "  - category_id: x\n    name: X\n"
                                 "    especial: holding\n")
        with pytest.raises(AlphaConfigError, match="`especial` inválido"):
            load_alpha_categories(p)

    def test_rechaza_dos_categorias_de_grupos(self, tmp_path):
        p = _cats_yaml(tmp_path, _CAT_GRUPOS.format(id="g1")
                       + _CAT_GRUPOS.format(id="g2"))
        with pytest.raises(AlphaConfigError, match="más de una categoría"):
            load_alpha_categories(p)

    def test_la_especial_exige_nombre(self, tmp_path):
        p = _cats_yaml(tmp_path, "  - category_id: g\n    especial: grupos\n")
        with pytest.raises(AlphaConfigError, match="name"):
            load_alpha_categories(p)


# =====================================================================
# Cargador de marcas: categorías y jerarquía
# =====================================================================

def _brands_yaml(tmp_path, filas: list[str], con_categorias=True):
    """Escribe brands.alpha.yaml; con `con_categorias`, también su vecino
    categories.alpha.yaml (a, b y la especial `g`), que es lo que activa
    las validaciones que cruzan con las categorías."""
    if con_categorias:
        _cats_yaml(tmp_path, _CAT_NORMAL.format(id="a")
                   + _CAT_NORMAL.format(id="b") + _CAT_GRUPOS.format(id="g"))
    p = tmp_path / "brands.alpha.yaml"
    p.write_text("brands:\n" + "".join(filas), encoding="utf-8")
    return p


def _fila(bid, cats="category_id: a", madre=None):
    s = (f"  - brand_id: {bid}\n    name: {bid}\n    {cats}\n"
         f"    segmento: B2C\n    riesgo_matching: bajo\n")
    if madre is not None:
        s += f"    marca_madre: {madre}\n"
    return s


class TestCargadorDeMarcas:
    def test_una_categoria_como_siempre(self, tmp_path):
        [m] = load_alpha_brands(_brands_yaml(tmp_path, [_fila("x")]))
        assert m.category_ids == ("a",) and m.category_id == "a"
        assert m.categorias_extra == () and m.marca_madre is None

    def test_varias_categorias(self, tmp_path):
        [m] = load_alpha_brands(_brands_yaml(
            tmp_path, [_fila("x", "category_ids: [b, a]")]))
        assert m.category_ids == ("b", "a")
        assert m.category_id == "b", "la principal es la primera del YAML"

    def test_la_especial_nunca_es_la_principal_si_hay_otra(self, tmp_path):
        """La compatibilidad (`category_id` escalar) la leen scoring y el
        panel: si fuera «Grupos o Holdings», la marca rankearía ahí."""
        [m] = load_alpha_brands(_brands_yaml(
            tmp_path, [_fila("x", "category_ids: [g, b, a]")]))
        assert m.category_ids == ("b", "a", "g")
        assert m.category_id == "b"

    def test_solo_la_especial(self, tmp_path):
        [m] = load_alpha_brands(_brands_yaml(
            tmp_path, [_fila("x", "category_ids: [g]")]))
        assert m.category_ids == ("g",)

    def test_rechaza_las_dos_formas_juntas(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila(
            "x", "category_id: a\n    category_ids: [b]")])
        with pytest.raises(AlphaConfigError,
                           match="'x'.*`category_id` y `category_ids`"):
            load_alpha_brands(p)

    def test_rechaza_lista_vacia(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", "category_ids: []")])
        with pytest.raises(AlphaConfigError, match="'x'.*al menos una"):
            load_alpha_brands(p)

    def test_rechaza_categoria_repetida(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", "category_ids: [a, a]")])
        with pytest.raises(AlphaConfigError, match="'x'.*repetida"):
            load_alpha_brands(p)

    def test_rechaza_categoria_inexistente(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", "category_ids: [a, zzz]")])
        with pytest.raises(AlphaConfigError,
                           match=r"'x'.*no existen.*\['zzz'\]"):
            load_alpha_brands(p)

    def test_sin_categorias_al_lado_no_cruza_pero_carga(self, tmp_path):
        """Los tests de casos límite escriben solo el archivo de marcas;
        ahí no hay contra qué validar las categorías."""
        p = _brands_yaml(tmp_path, [_fila("x", "category_ids: [zzz]")],
                         con_categorias=False)
        [m] = load_alpha_brands(p)
        assert m.category_ids == ("zzz",)

    def test_las_categorias_pasadas_mandan(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", "category_id: a")],
                         con_categorias=False)
        with pytest.raises(AlphaConfigError, match="no existen"):
            load_alpha_brands(p, categories=[GRUPOS])

    def test_madre_valida_varios_niveles(self, tmp_path):
        """CCU → Quiñenco → Grupo Luksic es válido."""
        p = _brands_yaml(tmp_path, [
            _fila("luksic", "category_ids: [g]"),
            _fila("quinenco", "category_ids: [g]", madre="luksic"),
            _fila("ccu", "category_ids: [a, g]", madre="quinenco"),
            _fila("cristal", "category_id: a", madre="ccu"),
        ])
        por_id = {m.brand_id: m for m in load_alpha_brands(p)}
        assert por_id["cristal"].marca_madre == "ccu"
        assert por_id["luksic"].marca_madre is None

    def test_rechaza_autorreferencia(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", "category_ids: [g]", madre="x")])
        with pytest.raises(AlphaConfigError,
                           match="'x': no puede ser su propia marca madre"):
            load_alpha_brands(p)

    def test_rechaza_autorreferencia_sin_categorias(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", madre="x")],
                         con_categorias=False)
        with pytest.raises(AlphaConfigError, match="propia marca madre"):
            load_alpha_brands(p)

    def test_rechaza_madre_inexistente(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("x", madre="fantasma")])
        with pytest.raises(AlphaConfigError,
                           match="'x': su marca madre 'fantasma' no existe"):
            load_alpha_brands(p)

    def test_rechaza_mas_de_una_madre(self, tmp_path):
        p = _brands_yaml(tmp_path, [
            _fila("m1", "category_ids: [g]"), _fila("m2", "category_ids: [g]"),
            _fila("x", madre="[m1, m2]")])
        with pytest.raises(AlphaConfigError,
                           match="'x'.*una sola marca madre"):
            load_alpha_brands(p)

    def test_rechaza_madre_fuera_de_grupos(self, tmp_path):
        p = _brands_yaml(tmp_path, [
            _fila("operativa", "category_id: b"),
            _fila("x", madre="operativa")])
        with pytest.raises(AlphaConfigError,
                           match="'x': su marca madre 'operativa' no está en "
                                 "la categoría «Grupos o Holdings»"):
            load_alpha_brands(p)

    def test_acepta_madre_operativa_que_ademas_es_grupo(self, tmp_path):
        p = _brands_yaml(tmp_path, [
            _fila("ccu", "category_ids: [a, g]"), _fila("x", madre="ccu")])
        assert {m.brand_id for m in load_alpha_brands(p)} == {"ccu", "x"}

    def test_rechaza_ciclo_de_dos(self, tmp_path):
        p = _brands_yaml(tmp_path, [
            _fila("a1", "category_ids: [g]", madre="a2"),
            _fila("a2", "category_ids: [g]", madre="a1")])
        with pytest.raises(AlphaConfigError,
                           match="ciclo en las marcas madre: a1 → a2 → a1"):
            load_alpha_brands(p)

    def test_rechaza_ciclo_de_tres(self, tmp_path):
        p = _brands_yaml(tmp_path, [
            _fila("a1", "category_ids: [g]", madre="a2"),
            _fila("a2", "category_ids: [g]", madre="a3"),
            _fila("a3", "category_ids: [g]", madre="a1")])
        with pytest.raises(AlphaConfigError,
                           match="ciclo en las marcas madre: a1 → a2 → a3 → a1"):
            load_alpha_brands(p)

    def test_rechaza_ciclo_al_que_se_llega_desde_afuera(self, tmp_path):
        """La cola (x) no es parte del ciclo, pero lo alcanza; el mensaje
        nombra solo el ciclo."""
        p = _brands_yaml(tmp_path, [
            _fila("x", madre="a1"),
            _fila("a1", "category_ids: [g]", madre="a2"),
            _fila("a2", "category_ids: [g]", madre="a1")])
        with pytest.raises(AlphaConfigError,
                           match="ciclo en las marcas madre: a1 → a2 → a1\\."):
            load_alpha_brands(p)

    def test_rechaza_ciclo_sin_categorias(self, tmp_path):
        p = _brands_yaml(tmp_path, [_fila("a1", madre="a2"),
                                    _fila("a2", madre="a1")],
                         con_categorias=False)
        with pytest.raises(AlphaConfigError, match="ciclo"):
            load_alpha_brands(p)


# =====================================================================
# La especial no genera preguntas, y una marca en dos categorías
# =====================================================================

class TestExclusionDeGrupos:
    def test_la_especial_no_espera_preguntas_de_categoria(self, reactivos):
        assert expected_questions_per_category(GRUPOS, reactivos) == 0

    def test_la_especial_no_espera_preguntas_de_marca(self, reactivos):
        m = _marca("holding", ["grupos-holdings"])
        assert expected_questions_per_brand(
            m, GRUPOS, reactivos, no_search_capable=True) == 0

    def test_expected_alpha_counts_la_excluye(self, categorias, reactivos):
        solo = _marca("holding", ["grupos-holdings"])
        normal = _marca("aero", ["aerolineas"])
        e = expected_alpha_counts([solo, normal], categorias, reactivos,
                                  no_search_capable=True)
        assert "grupos-holdings" not in e["per_category"]
        assert e["per_brand"]["holding"] == 0
        assert e["per_brand"]["aero"] == 16  # 18 antes de que la 2.1 va solo en base
        assert e["category_total"] == 8      # 2 preguntables × 4 reactivos

    def test_expand_no_genera_tareas_de_la_especial(self, categorias, reactivos):
        solo = _marca("holding", ["grupos-holdings"])
        tareas = expand_alpha_tasks(
            RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                      n_runs=1),
            [solo], categorias, reactivos)
        assert not [t for t in tareas if t.category_id == "grupos-holdings"]
        assert not [t for t in tareas if t.brand_id == "holding"]
        assert len(tareas) == 8

    def test_el_brazo_sin_busqueda_tampoco_la_lista(self, categorias, reactivos):
        e = cfg._expected_del_brazo([], categorias, reactivos,
                                    no_search_capable=True, brazos="sin")
        assert set(e["per_category"]) == {"aerolineas", "mineria"}

    def test_el_histograma_del_checkpoint_la_ignora(self, categorias, reactivos):
        solo = _marca("holding", ["grupos-holdings"])
        assert expected_registros_histogram([solo], categorias, reactivos) == {}

    def test_verificacion_de_cierre_con_una_marca_holding(
            self, categorias, reactivos):
        """Extremo a extremo: lo que se expande es lo que se espera."""
        marcas = [_marca("holding", ["grupos-holdings"]),
                  _marca("ccu", ["aerolineas", "grupos-holdings"],
                         ), _marca("min", ["mineria"], madre="holding")]
        tareas = expand_alpha_tasks(
            RunConfig(run_id="r", platforms=["chatgpt", "perplexity"],
                      methods=["api"], n_runs=1),
            marcas, categorias, reactivos)
        filas = [build_row(t, HarvestOutcome(answer_text="x"), "t")
                 for t in tareas]
        verify_alpha_counts(filas, marcas, categorias, reactivos, n_runs=1)

    def test_una_fila_de_la_especial_descuadra_el_total(
            self, categorias, reactivos):
        """Si algo llegara a preguntar por la especial, el cierre lo ve."""
        marcas = [_marca("aero", ["aerolineas"])]
        tareas = expand_alpha_tasks(
            RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                      n_runs=1), marcas, categorias, reactivos)
        filas = [build_row(t, HarvestOutcome(answer_text="x"), "t")
                 for t in tareas]
        intrusa = dict(next(f for f in filas if f["level"] == "category"))
        intrusa["category_id"] = "grupos-holdings"
        with pytest.raises(AlphaCountMismatch):
            verify_alpha_counts(filas + [intrusa], marcas, categorias,
                                reactivos, n_runs=1)


class TestMarcaEnDosCategorias:
    def _tareas(self, marcas, categorias, reactivos):
        return expand_alpha_tasks(
            RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                      n_runs=1), marcas, categorias, reactivos)

    def test_vigente_pregunta_una_vez_con_la_principal(
            self, categorias, reactivos):
        """`PREGUNTAS_DE_MARCA_POR_CATEGORIA = False`: dos categorías cuestan
        lo mismo que una, con la gramática de la principal."""
        assert cfg.PREGUNTAS_DE_MARCA_POR_CATEGORIA is False
        doble = _marca("x", ["aerolineas", "mineria"])
        una = _marca("x", ["aerolineas"])
        t_doble = self._tareas([doble], categorias, reactivos)
        t_una = self._tareas([una], categorias, reactivos)
        assert ([t.response_id for t in t_doble]
                == [t.response_id for t in t_una])
        assert ([t.prompt_text for t in t_doble]
                == [t.prompt_text for t in t_una])
        e = expected_alpha_counts([doble], categorias, reactivos,
                                  no_search_capable=True)
        assert e["per_brand"]["x"] == 16

    def test_la_principal_decide_las_omisiones(self, categorias, reactivos):
        """Una principal que omite `4.1-base` da 15, no 16. Minería ya no la
        omite, así que la omisión se declara acá."""
        omitente = [dataclasses.replace(c, reactivos_omitidos=("4.1-base",))
                    if c.category_id == "mineria" else c for c in categorias]
        e = expected_alpha_counts([_marca("x", ["mineria", "aerolineas"])],
                                  omitente, reactivos, no_search_capable=True)
        assert e["per_brand"]["x"] == 15
        e = expected_alpha_counts([_marca("x", ["aerolineas", "mineria"])],
                                  omitente, reactivos, no_search_capable=True)
        assert e["per_brand"]["x"] == 16

    def test_la_especial_primero_no_cambia_nada(self, categorias, reactivos):
        by_id = {c.category_id: c for c in categorias}
        m = _marca("x", ["grupos-holdings", "aerolineas"])
        assert [c.category_id for c in categorias_de_pregunta(m, by_id)] == [
            "aerolineas"]

    def test_con_la_constante_en_true_pregunta_por_cada_una(
            self, categorias, reactivos, monkeypatch):
        """La otra opción para el equipo: una vez por categoría preguntable, cada
        una con su gramática y SIN colisión de `response_id`."""
        monkeypatch.setattr(cfg, "PREGUNTAS_DE_MARCA_POR_CATEGORIA", True)
        doble = _marca("x", ["aerolineas", "mineria", "grupos-holdings"])
        tareas = [t for t in self._tareas([doble], categorias, reactivos)
                  if t.level == "brand"]
        assert len(tareas) == 16 + 16  # minería ya no omite 4.1-base
        assert len({t.response_id for t in tareas}) == len(tareas)
        assert {t.category_id for t in tareas} == {"aerolineas", "mineria"}
        e = expected_alpha_counts([doble], categorias, reactivos,
                                  no_search_capable=True)
        assert e["per_brand"]["x"] == 32  # 16 + 16; minería ya no omite 4.1-base
        filas = [build_row(t, HarvestOutcome(answer_text="x"), "t")
                 for t in self._tareas([doble], categorias, reactivos)]
        verify_alpha_counts(filas, [doble], categorias, reactivos, n_runs=1)
        # 4.1 en aerolíneas tiene los 3 registros; en minería, 2. La unión: 3.
        assert expected_registros_histogram(
            [doble], categorias, reactivos)["4.1"] == {3: 1}

    def test_datos_reales_la_especial_nunca_es_principal_si_hay_otra(self):
        """Con el PR de datos de grupos, 33 marcas reales tienen dos
        categorías: la especial siempre queda segunda. Desde los rubros
        eléctricos hay además dos marcas con dos
        categorías preguntables: Enel (distribución y generación) y CGE
        (distribución y transmisión). Desde diciembre (2026-12-03), también
        Ingevec, NTT DATA y Flow están en dos rubros preguntables. Con las
        marcas de comercio electrónico (2026-12-03), Falabella, Paris, Líder,
        Sodimac y Tottus suman `ecommerce`, y Ripley es la única con tres categorías: la
        suya, `ecommerce` y la especial, que sigue última."""
        marcas = load_alpha_brands(DATA / "brands.alpha.yaml")
        triples = {m.brand_id: m.category_ids for m in marcas
                   if len(m.category_ids) > 2}
        assert triples == {"ripley": ("tiendas-departamento", "ecommerce",
                                      "grupos-holdings")}
        dobles = [m for m in marcas if len(m.category_ids) == 2]
        assert len(dobles) == 42
        con_especial = [m for m in dobles if "grupos-holdings" in m.category_ids]
        assert len(con_especial) == 32
        assert all(m.category_ids[1] == "grupos-holdings" for m in con_especial)
        assert {m.brand_id: m.category_ids for m in dobles
                if m not in con_especial} == {
            "enel-chile": ("distribucion-electrica", "generacion-electrica"),
            "cge": ("distribucion-electrica", "transmision-electrica"),
            "ingevec": ("inmobiliarias", "construccion"),
            "ntt-data": ("tecnologia-software", "consultoras-auditoras"),
            "flow": ("medios-pago", "fintech"),
            "falabella": ("tiendas-departamento", "ecommerce"),
            "paris": ("tiendas-departamento", "ecommerce"),
            "lider": ("supermercados", "ecommerce"),
            "sodimac": ("mejoramiento-hogar", "ecommerce"),
            "tottus": ("supermercados", "ecommerce")}


# =====================================================================
# Huella del universo
# =====================================================================

def _huella_previa(brands) -> str:
    """La fórmula de `universo_version.py` ANTES de copiada tal
    cual: `category_id` escalar y sin `marca_madre`."""
    filas = sorted(({
        "brand_id": b.brand_id, "name": b.name,
        "aliases": sorted(b.aliases or []), "category_id": b.category_id,
        "riesgo_matching": b.riesgo_matching,
    } for b in brands), key=lambda f: f["brand_id"])
    s = json.dumps(filas, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":"))
    return "u-" + hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


@pytest.fixture(scope="module")
def brands():
    return load_alpha_brands(DATA / "brands.alpha.yaml")


class TestHuella:
    def test_el_yaml_real_conserva_la_huella_vigente(self, brands):
        """653 marcas (604 + 49 madres), 844 alias, 58 categorías (57 +
        la especial). Si cambia, cambió el universo: repoblado."""
        assert huella_universo(brands) == HUELLA_VIGENTE
        assert describir_universo(brands) == {
            # +15 marcas, +18 alias y +2 categorías por los rubros eléctricos;
            # +57 marcas y +61 alias por las marcas de diciembre; +1 alias
            # («Mundo Líder») por las marcas de comercio electrónico; Petroprix
            # entra (+1 marca, +1 alias), ENAP sale (−1, −2) y se suman
            # «Ripley.com» y «BuscaLibre.com» (+2).
            "universo_version": HUELLA_VIGENTE, "marcas": 726, "alias": 930,
            "categorias": 60}

    def test_una_sola_categoria_serializa_como_antes(self, brands):
        """La propiedad general detrás del valor fijo: con una categoría y
        sin madre, la fórmula nueva y la previa coinciden marca por marca."""
        simples = [b for b in brands
                   if len(b.category_ids) == 1 and b.marca_madre is None]
        assert len(simples) >= 25
        for b in simples[:25]:
            assert huella_universo([b]) == _huella_previa([b]), b.brand_id

    def test_el_orden_de_la_lista_no_mueve_la_huella(self, brands):
        tocada, otras = brands[0], brands[1:]
        ab = dataclasses.replace(tocada, category_id="a",
                                 categorias_extra=("b", "c"))
        ba = dataclasses.replace(tocada, category_id="c",
                                 categorias_extra=("a", "b"))
        assert huella_universo(otras + [ab]) == huella_universo(otras + [ba])

    def test_agregar_una_categoria_mueve_la_huella(self, brands):
        tocada, otras = brands[0], brands[1:]
        mas = dataclasses.replace(tocada, categorias_extra=("grupos-holdings",))
        assert huella_universo(otras + [mas]) != huella_universo(brands)

    def test_dos_categorias_no_equivalen_a_ninguna_de_las_dos(self, brands):
        tocada, otras = brands[0], brands[1:]
        dos = dataclasses.replace(tocada, category_id="a",
                                  categorias_extra=("b",))
        solo_a = dataclasses.replace(tocada, category_id="a")
        solo_b = dataclasses.replace(tocada, category_id="b")
        h = {huella_universo(otras + [x]) for x in (dos, solo_a, solo_b)}
        assert len(h) == 3

    def test_la_madre_mueve_la_huella(self, brands):
        tocada, otras = brands[0], brands[1:]
        con_madre = dataclasses.replace(tocada, marca_madre=brands[1].brand_id)
        assert huella_universo(otras + [con_madre]) != huella_universo(brands)
