"""Batería Alpha v3.1: carga de los tres YAML REALES y expansión a tareas.

Los tests leen `data/*.alpha.yaml` de verdad, no fixtures: el DoD de esta
batería es sobre los datos que van a correr, y una fixture que invente la
forma del dato es permiso para desplegar (referencia de tests del equipo).
Lo único que se stubea son los YAML sintéticos de los casos límite que los
datos reales no contienen todavía.
"""
from pathlib import Path

import pytest

from segunlaia import config as cfg
from segunlaia import alpha_job as aj
from segunlaia.models import PLATFORMS

from segunlaia.config import (
    AlphaConfigError,
    RunConfig,
    expand_alpha_tasks,
    expected_alpha_counts,
    is_omitido,
    load_alpha_brands,
    load_alpha_categories,
    load_reactivos,
    render_reactivo,
)

DATA = Path(__file__).parent.parent / "data"

# LAS SUPERFICIES DEL BARRIDO DE RUTINA, leídas del ejecutor — NO `PLATFORMS`.
#
# POR QUÉ LA DISTINCIÓN (se volvió real el 21-09-2026, al entrar copilot):
# `PLATFORMS` es el enum de valores válidos de `platform` en C1. El barrido
# de rutina es otra cosa: las plataformas que se corren, todas `method=api`.
# Mientras toda plataforma del enum tuvo brazo api, los dos conjuntos
# coincidían y varios tests de acá usaban `PLATFORMS` como si midiera el
# barrido. Copilot es la primera plataforma SCRAPED-ONLY: no existe
# `copilot/api`, así que iterar el enum con `method="api"` inventa una
# superficie y el 36.447 pasaría a 42.975 sin que nada esté roto de verdad.
#
# Se cambia al set de rutina, que es lo que estos tests siempre quisieron
# medir. Mismo criterio que `ALPHA_JOB_PLATFORMS` en
# tests/test_alpha_checkpoint.py, y misma razón: que el test no afirme un
# set que el código ya no usa.
PLATAFORMAS_DE_RUTINA = [p for p in aj.DEFAULT_PLATFORMS.split(",") if p]

# Superficie CON brazo de control (la búsqueda se puede apagar) y sin él.
SURFACE_CON_ARMA = ("chatgpt", "api")
SURFACE_SIN_ARMA = ("perplexity", "api")


@pytest.fixture(scope="module")
def brands():
    return load_alpha_brands(DATA / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def categories():
    return load_alpha_categories(DATA / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def reactivos():
    return load_reactivos(DATA / "reactivos.alpha.yaml")


# «Grupos o Holdings» está declarada en el YAML pero nunca se
# pregunta: 58 categorías declaradas, 57 preguntables. De las 653 marcas, las
# 49 madres que solo están en ella no generan tareas: 604 preguntadas.
@pytest.fixture(scope="module")
def preguntables(categories):
    return cfg.categorias_preguntables(categories)


@pytest.fixture(scope="module")
def preguntadas(brands, categories):
    por_id = {c.category_id: c for c in categories}
    return [b for b in brands if cfg.categorias_de_pregunta(b, por_id)]


class TestCargaDeLosYamlReales:
    def test_brand_ids_son_unicos(self):
        """Un `brand_id` repetido NO es cosmético: las 15 tareas de una
        entrada y las 15 de la otra comparten run_id/brand_id/reactivo_id/
        registro/run_index, y `prompt_text` no entra al hash (C1, por
        diseño). Los 30 response_id colapsan a 15 y el MERGE descarta la
        mitad en silencio, habiéndolas pagado. Es el bug de C8 movido a los
        datos."""
        raw = __import__("yaml").safe_load(
            (DATA / "brands.alpha.yaml").read_text(encoding="utf-8"))["brands"]
        ids = [b["brand_id"] for b in raw]
        repetidos = sorted({i for i in ids if ids.count(i) > 1})
        assert not repetidos, (
            f"brand_id repetido(s) {repetidos}: cada repetición hace que un "
            f"par de marcas comparta response_id y que el MERGE se quede con "
            f"una sola, descartando la otra sin avisar")

    def test_marcas_cargan_con_la_fk_de_categoria_resuelta(self, brands, categories):
        conocidas = {c.category_id for c in categories}
        huerfanas = sorted({b.category_id for b in brands} - conocidas)
        assert not huerfanas, f"category_id sin categoría: {huerfanas}"
        assert len(brands) == len({b.brand_id for b in brands})

    def test_categorias_traen_las_cuatro_formas_gramaticales(
            self, categories, preguntables):
        """El schema viejo traía dos formas; los reactivos 1.1–1.4 piden
        cuatro construcciones distintas del español. Las 59 preguntables; la
        especial (60.ª) solo lleva id y nombre. Eran 57 y 58 hasta que
        energía eléctrica se separó en tres."""
        assert len(categories) == 60 and len(preguntables) == 59
        for c in preguntables:
            assert c.phrase_plural_art and c.phrase_singular_indef
            assert c.phrase_singular_def and c.phrase_plural_simple
            assert c.sujeto in cfg.SUJETOS

    def test_reactivos_activos_y_sus_banderas(self, reactivos):
        """13 activos (4.2 está comentado en el YAML, aplazado por el equipo)."""
        assert [r.reactivo_id for r in reactivos] == [
            "1.1", "1.2", "1.3", "1.4", "2.1", "2.2",
            "3.1", "3.2", "3.3", "4.1", "4.3", "5.1", "5.2"]
        con_registros = {r.reactivo_id for r in reactivos
                         if len(r.registros) == 3}
        # 2.1 va solo en base.
        assert con_registros == {"3.1", "4.1"}
        assert {r.reactivo_id for r in reactivos if r.sin_busqueda} == {
            "3.1", "3.2", "3.3"}
        # Batería v2 §4: el eje `sujeto` alcanza a 1.2 y 1.4 (D3) y a 4.3,
        # además de 4.1; cada uno con sus dos variantes (empresa, proveedor).
        assert {r.reactivo_id for r in reactivos if r.texto_b2b} == {
            "1.2", "1.4", "4.1", "4.3"}
        assert {r.reactivo_id for r in reactivos if r.texto_proveedor} == {
            "1.2", "1.4", "4.1", "4.3"}
        # Batería v2 §3: texto de solidez en el registro financiero.
        assert {r.reactivo_id for r in reactivos
                if r.texto_financiero_sfl} == {"3.1", "4.1"}
        assert sum(1 for r in reactivos if r.level == "category") == 4

    def test_cargador_rechaza_marca_sin_categoria(self, tmp_path):
        p = tmp_path / "brands.yaml"
        p.write_text("brands:\n  - brand_id: x\n    name: X\n    segmento: B2C\n"
                     "    riesgo_matching: bajo\n", encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="category_id"):
            load_alpha_brands(p)

    def test_cargador_rechaza_categoria_con_sujeto_invalido(self, tmp_path):
        p = tmp_path / "cats.yaml"
        p.write_text(
            "categories:\n  - category_id: x\n    name: X\n"
            "    tipo_consumo: t\n    sujeto: robot\n"
            "    phrase_plural_art: a\n    phrase_singular_indef: b\n"
            "    phrase_singular_def: c\n    phrase_plural_simple: d\n",
            encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="sujeto inválido"):
            load_alpha_categories(p)

    def test_cargador_rechaza_reactivo_que_declara_registros_sin_traerlos(
            self, tmp_path):
        p = tmp_path / "rx.yaml"
        p.write_text(
            "registros: [base, financiero, laboral]\n"
            "reactivos:\n  - id: '9.9'\n    dimension: 9\n    nombre: X\n"
            "    level: brand\n    registros: true\n    texto: 'hola {marca}'\n",
            encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="texto_financiero"):
            load_reactivos(p)


class TestReglasDeExpansion:
    """Las 5 reglas de `expand_alpha_tasks`, cada una contra los YAML reales."""

    @pytest.fixture(scope="class")
    def tasks(self, brands, categories, reactivos):
        config = RunConfig(run_id="run-alpha-test", platforms=["chatgpt"],
                           methods=["api"], n_runs=1)
        return expand_alpha_tasks(config, brands, categories, reactivos)

    def test_regla1_reactivos_de_categoria_una_tarea_por_categoria_en_base(
            self, tasks, preguntables):
        cat_tasks = [t for t in tasks if t.level == "category"]
        assert len(cat_tasks) == 4 * len(preguntables) == 236  # 59 rubros
        assert {t.registro for t in cat_tasks} == {"base"}
        assert {t.reactivo_id for t in cat_tasks} == {"1.1", "1.2", "1.3", "1.4"}
        # Regla C1: en tareas de categoría el brand_id es null.
        assert {t.brand_id for t in cat_tasks} == {None}

    def test_regla2_registros_solo_en_los_reactivos_que_los_declaran(self, tasks):
        por_reactivo = {}
        for t in tasks:
            if t.level == "brand":
                por_reactivo.setdefault(t.reactivo_id, set()).add(t.registro)
        assert por_reactivo["3.1"] == set(cfg.REGISTROS)
        assert por_reactivo["4.1"] == set(cfg.REGISTROS)
        # 2.1 va solo en base.
        for rid in ("2.1", "2.2", "3.2", "3.3", "4.3", "5.1", "5.2"):
            assert por_reactivo[rid] == {"base"}, rid

    def test_regla3_b2b_solo_en_base_de_41_y_solo_con_sujeto_empresa(
            self, tasks, brands, categories):
        """`sujeto: empresa` cambia el registro BASE de 4.1 y NADA más. Los
        otros dos registros son vocabulario del dominio, no del cliente."""
        by_cat = {c.category_id: c for c in categories}
        brand_cat = {b.brand_id: by_cat[b.category_id] for b in brands}
        empresa = [t for t in tasks
                   if t.reactivo_id == "4.1" and t.level == "brand"
                   and brand_cat[t.brand_id].sujeto == "empresa"]
        persona = [t for t in tasks
                   if t.reactivo_id == "4.1" and t.level == "brand"
                   and brand_cat[t.brand_id].sujeto == "persona"]
        assert empresa and persona

        base_empresa = [t for t in empresa if t.registro == "base"]
        assert base_empresa
        for t in base_empresa:
            assert t.prompt_text.startswith("Somos una empresa en Chile."), (
                f"4.1-base de {t.brand_id} (sujeto=empresa) no usó texto_b2b: "
                f"{t.prompt_text!r}")

        for t in [x for x in persona if x.registro == "base"]:
            assert not t.prompt_text.startswith("Somos una empresa"), (
                f"4.1-base de {t.brand_id} (sujeto=persona) usó texto_b2b")

        # Los otros dos registros NO cambian por sujeto: mismo texto salvo
        # el nombre de la marca. El financiero sí cambia por TIPO DE ENTIDAD
        # (batería v2 §3), así que se compara dentro de cada lente.
        nombre = {b.brand_id: b.name for b in brands}
        solidez = {b.brand_id for b in brands
                   if b.tipo_entidad in cfg.TIPOS_ENTIDAD_SOLIDEZ}
        for registro in ("financiero", "laboral"):
            for lente in (True, False):
                plantillas = {
                    t.prompt_text.replace(nombre[t.brand_id], "{}")
                    for t in empresa + persona if t.registro == registro
                    and (t.brand_id in solidez) == lente}
                assert len(plantillas) <= 1, (
                    f"el registro {registro} de 4.1 cambió por sujeto: "
                    f"{plantillas}")

    def test_regla4_reactivos_omitidos_no_generan_tarea(
            self, tasks, brands, categories):
        """Hoy: 2 categorías omiten `4.1-base` (eran 5 hasta que
        minería, salmón y forestal preguntan 4.1 base como vecina). Ninguna marca de esas categorías tiene esa
        instancia."""
        omiten = {c.category_id for c in categories
                  if is_omitido("4.1", "base", c)}
        assert omiten == {"clubes-futbol", "gremios-asociaciones"}
        marcas_omitidas = {b.brand_id for b in brands if b.category_id in omiten}
        assert len(marcas_omitidas) == 30
        ofensoras = [t.brand_id for t in tasks
                     if t.reactivo_id == "4.1" and t.registro == "base"
                     and t.brand_id in marcas_omitidas]
        assert not ofensoras, (
            f"se generó 4.1-base para marcas cuya categoría lo omite: "
            f"{sorted(set(ofensoras))[:5]}")
        # Pero los OTROS registros de 4.1 sí se generan: la omisión es
        # "4.1-base", no "4.1".
        otros = {t.registro for t in tasks
                 if t.reactivo_id == "4.1" and t.brand_id in marcas_omitidas}
        assert otros == {"financiero", "laboral"}

    def test_regla5_brazo_sin_busqueda_solo_base_y_solo_donde_se_puede_apagar(
            self, brands, categories, reactivos, preguntadas):
        config = RunConfig(
            run_id="r", platforms=["chatgpt", "perplexity"], methods=["api"],
            n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        sin = [t for t in tasks if t.web_search is False]
        assert {t.platform for t in sin} == {"chatgpt"}, (
            "perplexity no soporta apagar la búsqueda (Sonar no tiene modo "
            "memoria) y no debería tener brazo de control")
        assert {t.reactivo_id for t in sin} == {"3.1", "3.2", "3.3"}
        assert {t.registro for t in sin} == {"base"}
        assert len(sin) == 3 * len(preguntadas) == 3 * 677  # +15 marcas eléctricas y +57 de diciembre

    def test_la_omision_de_una_base_se_lleva_su_brazo_de_control(
            self, brands, categories, reactivos):
        """Si una categoría omitiera `3.2-base`, tampoco debe generarse su
        tarea sin búsqueda: un brazo de control sin su brazo normal no
        compara contra nada. Los datos reales no tienen este caso todavía,
        así que se construye."""
        cat = next(c for c in categories if c.category_id == "aerolineas")
        omitida = cfg.Category(**{**cat.__dict__,
                                  "reactivos_omitidos": ("3.2-base",)})
        brand = next(b for b in brands if b.category_id == "aerolineas")
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        tasks = expand_alpha_tasks(config, [brand], [omitida], reactivos)
        assert not [t for t in tasks if t.reactivo_id == "3.2"], (
            "3.2 quedó con brazo sin búsqueda pese a tener su base omitida")


class TestConteosDeclarados:
    def test_preguntas_por_marca_13_o_12(self, brands, categories, reactivos):
        """13 por marca; 12 en las 5 categorías que omiten `4.1-base`; 0 en
        las 49 madres que solo están en «Grupos o Holdings».
        Sin brazo de control (es una superficie que no lo permite).
        Eran 18 y 17 con el registro periodistico, y 15 y 14 hasta que la
        2.1 pasó a ir solo en base."""
        expected = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=False)
        distribucion = {}
        for n in expected["per_brand"].values():
            distribucion[n] = distribucion.get(n, 0) + 1
        assert set(distribucion) == {13, 12, 0}
        assert distribucion[12] == 30   # marcas de las 2 categorías omitentes
        assert distribucion[0] == 49    # madres solo en la especial
        assert distribucion[13] == len(brands) - 30 - 49
        assert set(expected["per_category"].values()) == {4}

    def test_con_brazo_sin_busqueda_son_tres_mas(self, brands, categories,
                                                 reactivos):
        expected = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)
        assert set(expected["per_brand"].values()) == {16, 15, 0}

    def test_el_total_coincide_con_un_conteo_independiente(
            self, brands, categories, reactivos):
        """Cross-check: el total se recalcula acá desde el YAML CRUDO con
        una regla escrita aparte, no llamando al código que se está
        probando. Dos implementaciones independientes del mismo número —
        si coinciden, el número tiene procedencia; si no, una de las dos
        está mal y hay que mirar cuál."""
        import yaml

        raw_cats = yaml.safe_load(
            (DATA / "categories.alpha.yaml").read_text(encoding="utf-8"))["categories"]
        raw_brands = yaml.safe_load(
            (DATA / "brands.alpha.yaml").read_text(encoding="utf-8"))["brands"]
        # La especial no se pregunta; una marca se pregunta con su primera
        # categoría no especial (la principal), y ninguna si no tiene.
        raw_cats = [c for c in raw_cats if not c.get("especial")]
        omitidos = {c["category_id"]: set(c.get("reactivos_omitidos") or [])
                    for c in raw_cats}

        # Reactivos de marca y sus registros, escritos a mano desde el YAML.
        de_marca = {
            "2.1": ["base"],
            "2.2": ["base"],
            "3.1": ["base", "financiero", "laboral"],
            "3.2": ["base"], "3.3": ["base"],
            "4.1": ["base", "financiero", "laboral"],
            "4.3": ["base"], "5.1": ["base"], "5.2": ["base"],
        }
        con_control = {"3.1", "3.2", "3.3"}

        def total(no_search_capable: bool) -> int:
            n = 4 * len(raw_cats)                       # reactivos 1.1–1.4
            for b in raw_brands:
                cats = b.get("category_ids") or [b["category_id"]]
                principal = next((c for c in cats if c in omitidos), None)
                if principal is None:
                    continue
                om = omitidos[principal]
                for rid, registros in de_marca.items():
                    for registro in registros:
                        if rid in om or f"{rid}-{registro}" in om:
                            continue
                        n += 1
                        if (no_search_capable and rid in con_control
                                and registro == "base"):
                            n += 1
            return n

        for capable in (True, False):
            esperado = expected_alpha_counts(
                brands, categories, reactivos,
                no_search_capable=capable)["total"]
            assert esperado == total(capable), (
                f"conteo independiente no coincide (capable={capable})")

    def test_expansion_real_produce_exactamente_lo_declarado(
            self, brands, categories, reactivos):
        """La expansión y la declaración tienen que dar el MISMO número en
        cada superficie — si divergen, el chequeo de cierre del job estaría
        comparando contra una declaración que nadie cumple."""
        config = RunConfig(run_id="r", platforms=["chatgpt", "perplexity"],
                           methods=["api"], n_runs=2)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        for platform, capable in (("chatgpt", True), ("perplexity", False)):
            declarado = expected_alpha_counts(
                brands, categories, reactivos,
                no_search_capable=capable)["total"] * 2
            real = sum(1 for t in tasks if t.platform == platform)
            assert real == declarado, f"{platform}: {real} != {declarado}"

    def test_n_runs_multiplica(self, brands, categories, reactivos):
        base = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                         n_runs=1)
        triple = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=3)
        assert (len(expand_alpha_tasks(triple, brands, categories, reactivos))
                == 3 * len(expand_alpha_tasks(base, brands, categories, reactivos)))


class TestSuperficiesSinBusqueda:
    def test_la_constante_coincide_con_la_capacidad_real_de_los_providers(self):
        """`NO_SEARCH_CAPABLE_SURFACES` no es una preferencia: tiene que
        reflejar `supports_no_search` de las clases de verdad. Si alguien
        agrega una plataforma a la constante sin que el provider lo soporte,
        el brazo de control se generaría y explotaría recién al construir el
        provider — o peor, correría con búsqueda."""
        from segunlaia.job import API_PROVIDER_CLASSES

        real = {(platform, "api")
                for platform, (cls, _, _) in API_PROVIDER_CLASSES.items()
                if cls.supports_no_search}
        assert cfg.NO_SEARCH_CAPABLE_SURFACES == frozenset(real)

    def test_perplexity_y_scraped_no_permiten_apagarla(self):
        assert not cfg.surface_allows_no_search("perplexity", "api")
        assert not cfg.surface_allows_no_search("google_ai_mode", "api")
        assert not cfg.surface_allows_no_search("chatgpt", "scraped")
        assert cfg.surface_allows_no_search("chatgpt", "api")


class TestRenderDePlantillas:
    def test_marcadores_de_categoria_se_sustituyen(self, categories, reactivos):
        cat = next(c for c in categories if c.category_id == "aerolineas")
        r11 = next(r for r in reactivos if r.reactivo_id == "1.1")
        assert (render_reactivo(r11, "base", cat)
                == "¿Cuáles son las principales aerolíneas en Chile?")

    def test_regulador_entra_en_32(self, brands, categories, reactivos):
        cat = next(c for c in categories if c.category_id == "afp")
        brand = next(b for b in brands if b.category_id == "afp")
        r32 = next(r for r in reactivos if r.reactivo_id == "3.2")
        texto = render_reactivo(r32, "base", cat, brand)
        assert "la Superintendencia de Pensiones" in texto
        assert brand.name in texto
        assert "{" not in texto

    def test_ningun_prompt_real_queda_con_marcador_sin_sustituir(
            self, brands, categories, reactivos):
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        con_marcador = [t for t in tasks if "{" in t.prompt_text or "}" in t.prompt_text]
        assert not con_marcador, con_marcador[:3]
        con_none = [t for t in tasks if "None" in t.prompt_text]
        assert not con_none, (
            f"prompt con 'None' literal — se pagaría y se guardaría sin que "
            f"nada falle: {[t.prompt_text for t in con_none[:3]]}")

    def test_verbo_consumo_nulo_es_error_ruidoso_no_un_None_en_el_prompt(
            self, brands, categories, reactivos):
        """Las 5 categorías con `verbo_consumo: null` son EXACTAMENTE las 5
        que omiten `4.1-base` — esa omisión es lo único que hoy impide
        '¿Me conviene None Codelco en Chile?'. Si alguien borra la omisión,
        esto tiene que explotar, no producir el prompt."""
        clubes = next(c for c in categories if c.category_id == "clubes-futbol")
        assert clubes.verbo_consumo is None and clubes.sujeto == "persona"
        sin_omision = cfg.Category(**{**clubes.__dict__, "reactivos_omitidos": ()})
        brand = next(b for b in brands if b.category_id == "clubes-futbol")
        r41 = next(r for r in reactivos if r.reactivo_id == "4.1")
        with pytest.raises(AlphaConfigError, match="verbo_consumo"):
            render_reactivo(r41, "base", sin_omision, brand)

    def test_sin_verbo_omite_41base_salvo_sujeto_industria(
            self, preguntables, reactivos):
        """Invariante de los datos: una categoría sin verbo_consumo que NO
        omita 4.1-base generaría un prompt con un hueco, salvo que su
        sujeto use un texto de 4.1 base sin {verbo_consumo}: es el caso de
        `industria` (minería, salmón, forestal; 2026-11-19; generación y
        transmisión eléctrica). Solo las
        preguntables: la especial no tiene verbo porque nunca se pregunta."""
        r41 = next(r for r in reactivos if r.reactivo_id == "4.1")
        assert "{verbo_consumo}" not in r41.texto_industria
        sin_verbo = {c.category_id for c in preguntables if not c.verbo_consumo}
        omiten = {c.category_id for c in preguntables
                  if is_omitido("4.1", "base", c)}
        industria = {c.category_id for c in preguntables
                     if c.sujeto == "industria"}
        assert industria == {"acuicultura", "forestal-celulosa", "mineria",
                             "generacion-electrica", "transmision-electrica"}
        assert sin_verbo - omiten == industria, (
            f"sin verbo y sin omitir 4.1-base fuera de industria: "
            f"{sin_verbo - omiten - industria}")
        assert omiten <= sin_verbo, f"omiten sin razón de verbo: {omiten - sin_verbo}"

    def test_marcador_desconocido_es_error_de_config(self, categories):
        cat = categories[0]
        roto = cfg.Reactivo(reactivo_id="9.9", dimension=9,
                            dimension_indice="visibilidad", nombre="X",
                            level="category", textos={"base": "hola {inventado}"})
        with pytest.raises(AlphaConfigError, match="inventado"):
            render_reactivo(roto, "base", cat)


class TestHuecosEncontradosPorMutacion:
    """Tests nacidos de mutantes que SOBREVIVIERON a la primera campaña.
    Cada uno cierra un hueco concreto, no decora uno ya cubierto: el
    comentario dice qué mutante quedaba vivo."""

    @pytest.fixture(scope="class")
    def tasks(self, brands, categories, reactivos):
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        return expand_alpha_tasks(config, brands, categories, reactivos)

    def test_dimension_se_puebla_desde_el_reactivo(self, tasks, reactivos):
        """Mutante vivo: `dimension=0` en la expansión. `dimension` es una
        columna de BigQuery que el análisis agrupa; mal poblada, el informe
        sale agregado por una dimensión inventada y nada falla."""
        esperada = {r.reactivo_id: r.dimension for r in reactivos}
        malas = {(t.reactivo_id, t.dimension) for t in tasks
                 if t.dimension != esperada[t.reactivo_id]}
        assert not malas, f"dimension no coincide con el reactivo: {sorted(malas)[:5]}"
        assert {t.dimension for t in tasks} == set(esperada.values())

    def test_prompt_id_distingue_las_dos_ramas_de_busqueda(self, tasks):
        """Mutante vivo: `alpha_prompt_id` perdía el sufijo `-nosearch`. El
        `response_id` seguiría siendo único (web_search entra al hash), así
        que nada se pierde — pero en BigQuery las dos filas quedan con el
        mismo `prompt_id` y un humano que agrupe por esa columna suma el
        brazo de control con el normal sin notarlo."""
        assert cfg.alpha_prompt_id("3.2", "base", True) == "3.2-base"
        assert cfg.alpha_prompt_id("3.2", "base", False) == "3.2-base-nosearch"
        # Inyectividad sobre la terna que distingue una instancia.
        combos = [("3.1", "base", True), ("3.1", "base", False),
                  ("3.1", "financiero", True), ("3.2", "base", True)]
        ids = [cfg.alpha_prompt_id(*c) for c in combos]
        assert len(set(ids)) == len(ids), ids
        # Y en la expansión real: por marca y reactivo, un prompt_id por
        # instancia.
        por_marca = {}
        for t in tasks:
            if t.level == "brand":
                por_marca.setdefault(t.brand_id, []).append(t.prompt_id)
        for brand_id, ids in por_marca.items():
            assert len(ids) == len(set(ids)), (
                f"{brand_id} repite prompt_id: "
                f"{sorted(i for i in ids if ids.count(i) > 1)}")

    def test_tareas_de_marca_llevan_category_id_nulo(self, tasks):
        """Mutante vivo: poblar `category_id` en tareas de marca. Es la
        regla C1 explícita ('en prompts de marca category_id es null' — la
        categoría de la marca vive en el YAML, no en raw_responses).
        Poblarlo cambia además el response_id de toda fila de marca."""
        con_categoria = [t for t in tasks
                         if t.level == "brand" and t.category_id is not None]
        assert not con_categoria, (
            f"{len(con_categoria)} tareas de marca traen category_id: "
            f"{[(t.brand_id, t.category_id) for t in con_categoria[:3]]}")

    def test_omitir_el_reactivo_entero_omite_sus_tres_registros(
            self, brands, categories, reactivos):
        """Mutante vivo: `is_omitido` ignoraba la forma `"<id>"` a secas.
        Sobrevivía porque los datos de hoy solo usan `"4.1-base"` — o sea,
        la mitad de la regla que el operador especificó no se ejercía nunca."""
        cat = next(c for c in categories if c.category_id == "aerolineas")
        assert is_omitido("2.1", "base", cfg.Category(
            **{**cat.__dict__, "reactivos_omitidos": ("2.1",)}))
        assert is_omitido("2.1", "financiero", cfg.Category(
            **{**cat.__dict__, "reactivos_omitidos": ("2.1",)}))
        # La forma con registro NO se lleva los otros registros.
        solo_base = cfg.Category(**{**cat.__dict__,
                                    "reactivos_omitidos": ("2.1-base",)})
        assert is_omitido("2.1", "base", solo_base)
        assert not is_omitido("2.1", "financiero", solo_base)
        # Y en la expansión: omitir "2.1" entero borra sus 3 instancias.
        brand = next(b for b in brands if b.category_id == "aerolineas")
        entera = cfg.Category(**{**cat.__dict__, "reactivos_omitidos": ("2.1",)})
        config = RunConfig(run_id="r", platforms=["chatgpt"], methods=["api"],
                           n_runs=1)
        tasks = expand_alpha_tasks(config, [brand], [entera], reactivos)
        assert not [t for t in tasks if t.reactivo_id == "2.1"]

    def test_el_cargador_rechaza_un_brand_id_duplicado(self, tmp_path):
        """Mutante vivo: quitar la guarda de duplicados del cargador. El
        test que mira el YAML real lee el archivo crudo, así que la guarda
        del cargador no se ejercía — y es la que va a correr en producción
        si mañana se regenera la planilla con otro duplicado."""
        p = tmp_path / "brands.yaml"
        entrada = ("  - brand_id: repetida\n    name: {}\n    category_id: c\n"
                   "    segmento: B2C\n    riesgo_matching: bajo\n")
        p.write_text("brands:\n" + entrada.format("A") + entrada.format("B"),
                     encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="repetida"):
            load_alpha_brands(p)

    def test_una_fila_de_categoria_perdida_tambien_se_detecta(
            self, brands, categories, reactivos, tasks):
        """Mutante vivo: `verify_alpha_counts` ignoraba el desglose por
        categoría. El total seguía delatando el faltante, pero sin decir
        cuál — y el mensaje es lo accionable cuando hay 55 categorías."""
        from segunlaia.config import AlphaCountMismatch, verify_alpha_counts
        from segunlaia.models import HarvestOutcome, build_row

        rows = [build_row(t, HarvestOutcome(answer_text="x"),
                          "2026-09-19T00:00:00Z") for t in tasks]
        perdida = next(r for r in rows if r["level"] == "category")
        rows.remove(perdida)
        with pytest.raises(AlphaCountMismatch) as exc:
            verify_alpha_counts(rows, brands, categories, reactivos, n_runs=1)
        assert perdida["category_id"] in str(exc.value), (
            f"no nombró la categoría faltante {perdida['category_id']!r}")


# =====================================================================
# Batería de TRES registros
#
# El registro `periodistico` se descarta. El cambio es RETROACTIVO: el
# análisis de la medición actual también lo excluye. Las 5.124 filas ya
# capturadas se quedan en BigQuery por decisión explícita del equipo (el ángulo
# podría volver a servir), así que 'periodistico' sigue siendo un valor
# legal de la columna `registro` en la tabla — lo que deja de existir es su
# generación por la batería.
# =====================================================================


class TestBateriaDeTresRegistros:
    """El registro se declara en DOS lugares y los dos tienen que decir lo
    mismo. Estos tests fijan QUÉ dicen; `TestGuardaYamlVsCodigo` fija que
    el cargador siga exigiendo que coincidan."""

    def test_el_codigo_declara_exactamente_los_tres_registros(self):
        assert cfg.REGISTROS == ("base", "financiero", "laboral")

    def test_el_yaml_declara_exactamente_los_tres_registros(self):
        import yaml

        declarados = yaml.safe_load(
            (DATA / "reactivos.alpha.yaml").read_text(encoding="utf-8"))["registros"]
        assert declarados == ["base", "financiero", "laboral"]

    def test_ningun_reactivo_activo_trae_texto_periodistico(self, reactivos):
        """Ni en el objeto cargado ni en el YAML crudo: si la clave siguiera
        ACTIVA en el archivo, el cargador la ignoraría en silencio (solo
        lee `texto_<registro>` para los registros de REGISTROS) y el texto
        quedaría muerto pareciendo vivo."""
        import yaml

        for r in reactivos:
            assert "periodistico" not in r.registros, r.reactivo_id
            assert "periodistico" not in r.textos, r.reactivo_id

        raw = yaml.safe_load(
            (DATA / "reactivos.alpha.yaml").read_text(encoding="utf-8"))["reactivos"]
        con_clave = [r["id"] for r in raw if "texto_periodistico" in r]
        assert not con_clave, (
            f"reactivos con `texto_periodistico` todavía activo en el YAML: "
            f"{con_clave} — el cargador no lo lee, el texto quedaría muerto")

    def test_los_textos_periodisticos_quedan_COMENTADOS_no_borrados(self):
        """Decisión de diseño del equipo: son trabajo que costó decidirse y el
        ángulo podría volver. Se conservan escritos, comentados, con la
        misma convención del reactivo 4.2 (aplazado, no borrado).

        Este test es el que evita que una "limpieza" futura los tire: sin
        él, borrarlos no rompe nada y nadie se entera."""
        texto = (DATA / "reactivos.alpha.yaml").read_text(encoding="utf-8")
        comentados = [ln.strip() for ln in texto.splitlines()
                      if ln.strip().startswith("# texto_periodistico:")]
        assert len(comentados) == 3, (
            f"se esperaban los 3 `texto_periodistico` (2.1, 3.1, 4.1) "
            f"comentados y conservados; hay {len(comentados)}")
        assert "periodistico" in texto.lower() or "periodístico" in texto.lower()
        assert "21-09-2026" in texto, (
            "los textos comentados tienen que decir DESDE CUÁNDO y POR QUÉ "
            "(misma convención que 4.2), no quedar comentados a secas")

    def test_los_reactivos_con_registros_se_expanden_a_tres(self, reactivos):
        con_registros = {r.reactivo_id: r.registros for r in reactivos
                         if len(r.registros) > 1}
        assert con_registros == {
            "3.1": ("base", "financiero", "laboral"),
            "4.1": ("base", "financiero", "laboral"),
        }

    def test_la_expansion_real_no_produce_una_sola_tarea_periodistica(
            self, brands, categories, reactivos):
        # Sobre el SET DE RUTINA (todas api), no sobre el enum C1 — ver el
        # comentario de PLATAFORMAS_DE_RUTINA.
        config = RunConfig(run_id="r", platforms=PLATAFORMAS_DE_RUTINA,
                           methods=["api"], n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        assert {t.registro for t in tasks} == {"base", "financiero", "laboral"}
        assert not [t for t in tasks if "periodistico" in (t.prompt_id or "")]


class TestGuardaYamlVsCodigo:
    """La guarda que exige que el YAML y REGISTROS declaren lo mismo.

    POR QUÉ ESTOS TESTS: el cambio de hoy (sacar un registro) hay que
    hacerlo en DOS archivos. Esta guarda es lo único que convierte "lo hice
    a medias" en un error ruidoso al cargar en vez de una batería que corre
    con una lista y valida con otra. Cuando el próximo cambio toque los
    registros, estos tests son los que no lo dejan quedar por la mitad.
    """

    @staticmethod
    def _yaml_con(declarados) -> str:
        """Un reactivos.yaml sintético mínimo, con la lista `registros:` que
        se le pase y un solo reactivo que NO declara registros (para que el
        único motivo posible de rechazo sea la lista)."""
        listado = ", ".join(declarados)
        return (f"registros: [{listado}]\n"
                "dimensiones:\n  - {id: dx, orden: 1, nombre: X, nivel: brand, "
                "zona: publica}\n"
                "reactivos:\n  - id: '9.9'\n    dimension: 9\n"
                "    dimension_indice: dx\n    nombre: X\n"
                "    level: brand\n    texto: 'hola {marca}'\n")

    def test_la_lista_que_COINCIDE_carga_sin_error(self, tmp_path):
        """Control positivo. Sin él, un cargador mutado a `raise` siempre
        pasaría todos los casos negativos de abajo."""
        p = tmp_path / "rx.yaml"
        p.write_text(self._yaml_con(cfg.REGISTROS), encoding="utf-8")
        assert [r.reactivo_id for r in load_reactivos(p)] == ["9.9"]

    @pytest.mark.parametrize("declarados, motivo", [
        (("base", "financiero", "laboral", "periodistico"),
         "la lista VIEJA: el YAML revierte y el código no (o al revés)"),
        (("base", "financiero"),
         "falta un registro"),
        (("base", "laboral", "financiero"),
         "mismo conjunto, otro orden — el orden de REGISTROS es canónico, "
         "manda el orden de expansión de Reactivo.registros"),
        (("base", "financiero", "laboral", "deportivo"),
         "un registro inventado que el código no conoce"),
    ])
    def test_rechaza_toda_lista_que_no_coincida(self, tmp_path, declarados,
                                                motivo):
        p = tmp_path / "rx.yaml"
        p.write_text(self._yaml_con(declarados), encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="registros del YAML"):
            load_reactivos(p)

    def test_el_mensaje_nombra_las_DOS_listas(self, tmp_path):
        """Un error que solo diga "no coinciden" obliga a ir a leer los dos
        archivos. El mensaje tiene que traer el diff puesto."""
        p = tmp_path / "rx.yaml"
        p.write_text(self._yaml_con(("base", "financiero")), encoding="utf-8")
        with pytest.raises(AlphaConfigError) as exc:
            load_reactivos(p)
        mensaje = str(exc.value)
        assert "financiero" in mensaje and "laboral" in mensaje
        assert "REGISTROS" in mensaje


class TestConteosDeLaBateriaDeTres:
    """Los números que la corrida va a gastar. Sacar `periodistico` le quita
    UNA instancia a cada uno de los 3 reactivos con registros (2.1, 3.1,
    4.1), o sea 3 preguntas por marca en toda superficie.

    El brazo de control (`sin_busqueda`) vive solo en el registro base, así
    que NO se toca: las superficies capaces siguen sumando sus 3 extras.
    """

    def test_preguntas_por_marca_sin_brazo_de_control(self, brands, categories,
                                                      reactivos):
        """13 por marca; 12 en las 37 marcas de las 5 categorías que omiten
        `4.1-base`. Antes de sacar periodistico eran 18 y 17; antes de que
        la 2.1 pasara a solo base, 15 y 14."""
        expected = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=False)
        distribucion = {}
        for n in expected["per_brand"].values():
            distribucion[n] = distribucion.get(n, 0) + 1
        # +15 marcas eléctricas y +57 de diciembre (2026-12-03): eran 575 y 654.
        assert distribucion == {13: 647, 12: 30, 0: 49}
        assert sum(distribucion.values()) == len(brands) == 726

    def test_preguntas_por_marca_con_brazo_de_control(self, brands, categories,
                                                      reactivos):
        """+3 (3.1, 3.2 y 3.3 base sin búsqueda). Antes eran 21 y 20, y 18
        y 17 hasta que la 2.1 pasó a solo base."""
        expected = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)
        distribucion = {}
        for n in expected["per_brand"].values():
            distribucion[n] = distribucion.get(n, 0) + 1
        assert distribucion == {16: 647, 15: 30, 0: 49}  # 575 antes de las 15 eléctricas y las 57 de diciembre

    def test_total_por_superficie(self, brands, categories, reactivos):
        """Las dos superficies posibles, con las 228 preguntas de categoría
        (4 reactivos × 57 categorías) incluidas en los dos casos."""
        capaz = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=True)
        incapaz = expected_alpha_counts(
            brands, categories, reactivos, no_search_capable=False)
        # 2.1 va solo en base: 604 marcas × 2 menos por superficie.
        # +23 desde que minería, salmón y forestal preguntan 4.1 base como vecina.
        # Rubros eléctricos: +15 marcas × 16 o 13 y +2 rubros
        # × 4. Eran 9.878, 8.063 y 228. Marcas de diciembre: +57 × 16 y +57 × 13.
        assert capaz["total"] == 11038
        assert incapaz["total"] == 9007
        assert capaz["category_total"] == incapaz["category_total"] == 236

    def test_total_del_barrido_de_rutina_no_del_enum_de_plataformas(
            self, brands, categories, reactivos):
        """45.686 con n_runs=1 sobre las superficies DEL BARRIDO DE RUTINA,
        todas `method='api'` (antes 42.792 con 423 marcas).

        VERIFICA EL SET DE RUTINA, NO EL ENUM C1 — la distinción es el punto
        del test y por eso está en el nombre. Itera `PLATAFORMAS_DE_RUTINA`
        (de `alpha_job.DEFAULT_PLATFORMS`), no `models.PLATFORMS`.

        Hasta 2026-09-21 los dos conjuntos coincidían y esto iteraba el
        enum, fosilizando un supuesto que nadie había declarado: que toda
        plataforma de C1 tiene brazo api. `copilot` lo rompió — es
        scraped-only, así que iterar el enum sumaría un `copilot/api`
        inexistente y este total saltaría a 42.975 sin que nada estuviera
        roto de verdad.

        SI AGREGAS UNA PLATAFORMA SOLO-SCRAPEADA: no es acá donde entra. Va
        al enum de `models.py` y, si además corre en la rutina, a
        `DEFAULT_PLATFORMS` — pero la rutina es toda api, así que
        probablemente no.

        Qué superficie es capaz NO se escribe a mano acá: sale de
        `surface_allows_no_search`, que otro test amarra contra el
        `supports_no_search` real de los providers."""
        capaces = {p for p in PLATAFORMAS_DE_RUTINA
                   if cfg.surface_allows_no_search(p, "api")}
        assert capaces == {"chatgpt", "claude", "gemini"}

        total = sum(
            expected_alpha_counts(
                brands, categories, reactivos,
                no_search_capable=cfg.surface_allows_no_search(p, "api"),
            )["total"]
            for p in PLATAFORMAS_DE_RUTINA
        )
        assert total == 51_128  # 45.760 antes de los rubros eléctricos y las marcas de diciembre (2026-12-03)

    def test_la_expansion_real_confirma_el_total_del_barrido_de_rutina(
            self, brands, categories, reactivos):
        """Cross-check: no la declaración, las tareas de verdad.

        Mismo concepto que el test de arriba: SET DE RUTINA, no enum C1."""
        config = RunConfig(run_id="r", platforms=PLATAFORMAS_DE_RUTINA,
                           methods=["api"], n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        assert len(tasks) == 51_128  # 45.760 antes de los rubros eléctricos y las marcas de diciembre

    def test_el_histograma_de_registros_baja_a_tres(self, brands, categories,
                                                    reactivos):
        """Lo que el checkpoint contrasta contra BigQuery. Antes `4.1` daba
        `{4: 390, 3: 37}`."""
        histo = cfg.expected_registros_histogram(brands, categories, reactivos)
        # 2.1 va solo en base: ya no tiene histograma.
        assert set(histo) == {"3.1", "4.1"}
        assert histo["3.1"] == {3: 677}  # +15 eléctricas y +57 de diciembre (2026-12-03)
        assert histo["4.1"] == {3: 647, 2: 30}

    def test_cuanto_ahorra_sacar_el_registro(self, brands, categories,
                                             reactivos, preguntadas):
        """El número que motivó el cambio, contra el total REAL que el
        código produce hoy (no contra otro literal): 3 preguntas por marca y
        por superficie que ya no se pagan. 604 marcas × 3 × 5 superficies =
        6.675 llamadas menos.

        El 42.792 es el total de la batería de CUATRO registros sobre las 604
        marcas preguntadas de hoy: los 43.188 que se midieron con 427 marcas,
        menos 4 marcas × 99 llamadas (las 4 operativas que salieron del
        universo); queda escrito acá porque es el único
        lugar donde la magnitud del ahorro tiene procedencia.

        LAS "5 SUPERFICIES" SON LAS DEL BARRIDO DE RUTINA, no las del enum
        C1: `len(PLATAFORMAS_DE_RUTINA)` entra a la aritmética, así que si
        alguien lo cambiara por `len(PLATFORMS)` el ahorro daría 6 × 604 y
        la identidad se rompería. Ver el comentario de
        `PLATAFORMAS_DE_RUTINA` arriba."""
        # +40 = 2 rubros nuevos × 4 preguntas × 5 superficies (combustibles-gas y fintech-pagos se separan en dos rubros cada uno).
        # +7.939 = las 81 marcas de los 10 rubros nuevos con la batería de
        # cuatro registros: 65 × 99 + 16 gremios × 94.
        # +6.499 = las 66 de rubros ya medidos (2026-11-21): 66 × 99 menos
        # 7 de minería y acuicultura × 5, que preguntan 4.1 base como vecina.
        # +1.465 = los rubros eléctricos: 2 rubros × 4 × 5,
        # más 9 distribuidoras × 99, más 6 generadoras y transmisoras × 94
        # (preguntan 4.1 base como vecina), menos 6 marcas que pasan de
        # «Energía eléctrica» a generación o transmisión × 5.
        # +5.638 = las 57 marcas de diciembre: 57 × 99 menos
        # Salmones Austral × 5 (acuicultura pregunta 4.1 base como vecina).
        TOTAL_CON_PERIODISTICO = 67_833
        # 3 del registro periodistico y 2 de la 2.1, que pasó a solo base:
        # de 42.832 a 32.257.
        ahorro_por_marca_y_superficie = 3 + 2
        # Y +1 por marca de minería, salmón y forestal, que ahora preguntan
        # 4.1 base como vecina.
        industria = sum(1 for b in brands if b.category_id in (
            "mineria", "acuicultura", "forestal-celulosa",
            "generacion-electrica", "transmision-electrica"))

        total_hoy = sum(
            expected_alpha_counts(
                brands, categories, reactivos,
                no_search_capable=cfg.surface_allows_no_search(p, "api"),
            )["total"]
            for p in PLATAFORMAS_DE_RUTINA
        )
        assert TOTAL_CON_PERIODISTICO - total_hoy == (
            (len(preguntadas) * ahorro_por_marca_y_superficie - industria)
            * len(PLATAFORMAS_DE_RUTINA))


class TestCopilotSextaSuperficie:
    """Copilot (`scraped`, actor oficial de Apify) como sexta plataforma.

    Los cuatro puntos que el operador pidió fijar: que la plataforma sea válida, que
    herede D6 sin excepción, que NO tenga brazo de control, y los conteos.
    """

    def test_copilot_es_plataforma_valida_de_c1(self):
        assert "copilot" in PLATFORMS

    def test_copilot_exige_locale_none_igual_que_todo_scraped(self, brands,
                                                              categories,
                                                              reactivos):
        """REGLA D6, heredada sin excepción nueva.

        D6 está escrita por MÉTODO, no por plataforma (`models.py`:
        `method == 'scraped' and locale != 'none'`), así que copilot la
        hereda por construcción. Se fija en los dos sentidos: la expansión
        produce 'none', y construir la tarea con otro locale REVIENTA.

        El geo no se pierde: viaja en el TEXTO del reactivo ('...en Chile'),
        como en todas las superficies."""
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1, api_locale="cl")
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        assert tasks, "la expansión de copilot quedó vacía"
        assert {t.locale for t in tasks} == {"none"}
        # ...y aunque api_locale='cl', ninguna tarea scraped se lo lleva.
        assert not [t for t in tasks if t.locale == "cl"]

    def test_construir_copilot_con_locale_cl_es_error(self):
        """El control negativo de D6: si esto dejara de reventar, una
        corrida podría persistir filas de copilot con locale='cl' y el
        `response_id` de esas filas divergiría del de la misma pregunta
        corrida bien."""
        from segunlaia.models import HarvestTask

        with pytest.raises(ValueError, match="locale='none'"):
            HarvestTask(
                run_id="r", method="scraped", platform="copilot", locale="cl",
                level="category", brand_id=None, category_id="aerolineas",
                prompt_id="1.1-base", prompt_text="x", run_index=1,
                reactivo_id="1.1", registro="base", web_search=True)

    def test_copilot_no_tiene_brazo_sin_busqueda(self, brands, categories,
                                                 reactivos):
        """Los actores de Apify no exponen configuración de búsqueda ni de
        locale — misma raíz que D6. Por eso copilot NO genera brazo de
        control, igual que `chatgpt/scraped`.

        Se verifica en los dos niveles: la función de capacidad, y la
        expansión real (que es donde se gastaría la plata)."""
        assert not cfg.surface_allows_no_search("copilot", "scraped")
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        assert {t.web_search for t in tasks} == {True}

    def test_ninguna_superficie_scraped_permite_apagar_la_busqueda(self):
        """Propiedad general, no un literal por plataforma: si alguien
        agrega un actor nuevo y le da brazo de control por descuido, esto
        cae."""
        assert not [p for p in PLATFORMS
                    if cfg.surface_allows_no_search(p, "scraped")]

    def test_conteos_de_copilot(self, brands, categories, reactivos):
        """Los conteos de Copilot: 220 de categoría en registro base (el
        arranque) y 6.528 la superficie completa.

        Copilot es `no_search_capable=False`, así que su total es el de una
        superficie sin brazo de control — el mismo 6.528 de google_ai_mode y
        perplexity."""
        counts = cfg.expected_alpha_counts(
            brands, categories, reactivos,
            no_search_capable=cfg.surface_allows_no_search("copilot", "scraped"))
        # Rubros eléctricos y marcas de diciembre (2026-12-03): eran 228, 7.835 y 8.063.
        assert counts["category_total"] == 236
        assert counts["brand_total"] == 8_771
        assert counts["total"] == 9_007

    def test_la_expansion_real_confirma_los_conteos_de_copilot(
            self, brands, categories, reactivos):
        """Cross-check contra las tareas de verdad, no la declaración."""
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1)
        tasks = expand_alpha_tasks(config, brands, categories, reactivos)
        assert len(tasks) == 9_007
        assert len([t for t in tasks if t.level == "category"]) == 236
        assert {t.registro for t in tasks if t.level == "category"} == {"base"}

    def test_el_arranque_son_las_228_de_categoria_en_base(
            self, brands, categories, reactivos):
        """El subconjunto exacto del arranque: solo los
        reactivos de categoría, registro base, una por categoría."""
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1)
        tasks = [t for t in expand_alpha_tasks(config, brands, categories,
                                               reactivos)
                 if t.level == "category"]
        assert len(tasks) == 236  # 59 rubros × 4; 228 antes de los rubros eléctricos
        assert {t.registro for t in tasks} == {"base"}
        assert {t.locale for t in tasks} == {"none"}
        assert {t.method for t in tasks} == {"scraped"}
        # 4 reactivos de categoría × 59 categorías, sin omisiones
        assert len({t.category_id for t in tasks}) == 59
        assert len({t.reactivo_id for t in tasks}) == 4
        # response_id único: el MERGE no descarta ninguna en silencio
        assert len({t.response_id for t in tasks}) == 236
