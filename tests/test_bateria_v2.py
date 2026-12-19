"""Batería v2: los mecanismos que dejan las decisiones del equipo como cambios de
DATOS (propuesta-bateria-v2, 2026-11-18).

* `tipo_entidad` por marca (§2) y el texto financiero de solidez (§3).
* El eje `sujeto` de la categoría con tres valores (§4): persona, empresa y
  proveedor, en 1.2, 1.4, 4.1 y 4.3.
* El interruptor de 4.1 (§6): una línea del YAML.

Los tests leen los YAML reales; donde la decisión del equipo todavía no está
aplicada (minería, salmón y forestal como `proveedor`; 4.1 apagada) se
prueba sobre una copia con el cambio de UNA línea, que es exactamente lo que
habrá que hacer cuando el equipo decida.
"""
from __future__ import annotations

import collections
import dataclasses
from pathlib import Path

import pytest

from segunlaia import config as cfg
from segunlaia.config import (
    AlphaConfigError,
    RunConfig,
    expand_alpha_tasks,
    load_alpha_brands,
    load_alpha_categories,
    load_reactivos,
    parse_alpha_brands,
    render_reactivo,
)
from segunlaia.maestro import documento as DOC
from segunlaia.maestro.instantanea import Instantanea, fila_de_marca
from segunlaia.universo_version import huella_universo

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture(scope="module")
def categories():
    return load_alpha_categories(DATA / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def brands(categories):
    return load_alpha_brands(DATA / "brands.alpha.yaml", categories)


@pytest.fixture(scope="module")
def reactivos():
    return load_reactivos(DATA / "reactivos.alpha.yaml")


@pytest.fixture(scope="module")
def por_cat(categories):
    return {c.category_id: c for c in categories}


@pytest.fixture(scope="module")
def por_marca(brands):
    return {b.brand_id: b for b in brands}


@pytest.fixture(scope="module")
def por_reactivo(reactivos):
    return {r.reactivo_id: r for r in reactivos}


def _tareas(brands, categories, reactivos, platform="chatgpt"):
    rc = RunConfig(run_id="r", platforms=[platform], methods=["api"], n_runs=1)
    return expand_alpha_tasks(rc, brands, categories, reactivos)


# --- §2 tipo_entidad --------------------------------------------------------

class TestTipoEntidad:
    def test_toda_marca_del_universo_lo_declara_con_un_valor_valido(self, brands):
        sin = [b.brand_id for b in brands if b.tipo_entidad not in cfg.TIPOS_ENTIDAD]
        assert not sin, f"marcas sin tipo_entidad válido: {sin[:5]}"

    def test_reparto_vigente(self, brands):
        """La clasificación propuesta (579 / 8 / 64 / 2 sobre 653) con la
        regla de que toda universidad es sin fines de
        lucro, así que U. de Chile y USACH dejan `entidad_publica`, y el
        Hospital Clínico U. de Chile también pasa a sin fines de lucro. Si
        El equipo reclasifica otra marca, este número se mueve a propósito.
        Rubros eléctricos (2026-12-03): +9 empresas y +6 cooperativas
        eléctricas, propuestas como sin fines de lucro igual que Coopeuch.
        Marcas de diciembre (2026-12-03): +55 empresas, ENAP estatal y el ISL
        entidad pública. Petroprix entra (+1 empresa) y ENAP sale (−1
        estatal) (2026-12-03)."""
        assert collections.Counter(b.tipo_entidad for b in brands) == {
            "empresa": 645, "empresa_estatal": 8,
            "sin_fines_de_lucro": 70, "entidad_publica": 3}

    def test_toda_universidad_es_sin_fines_de_lucro(self, brands):
        """También para las estatales."""
        univ = [b for b in brands if "universidades" in b.category_ids]
        assert univ and {b.tipo_entidad for b in univ} == {"sin_fines_de_lucro"}

    def test_coopeuch_y_tres_clinicas_son_sin_fines_de_lucro(self, por_marca):
        for bid in ("coopeuch", "clinica-alemana", "clinica-u-de-los-andes",
                    "uc-christus"):
            assert por_marca[bid].tipo_entidad == "sin_fines_de_lucro", bid

    def test_las_por_revisar_llevan_el_comentario_y_el_valor_propuesto(self):
        """Cada `# revisar:` va justo encima de la línea `tipo_entidad` que
        hay que confirmar. Eran 14; 4 ya se fijaron (Coopeuch, Clínica
        Alemana, Clínica U. de los Andes y UC CHRISTUS) y quedan 10. Las 8
        de los rubros eléctricos también están fijadas (ver
        `test_las_cooperativas_electricas_son_sin_fines_de_lucro`)."""
        lineas = (DATA / "brands.alpha.yaml").read_text(encoding="utf-8").splitlines()
        marcadas, actual = {}, None
        for i, ln in enumerate(lineas):
            if ln.startswith("  - brand_id: "):
                actual = ln.split(": ", 1)[1].strip()
            if ln.strip().startswith("# revisar:"):
                siguiente = lineas[i + 1].strip()
                assert siguiente.startswith("tipo_entidad: "), (actual, siguiente)
                marcadas[actual] = siguiente.split(": ", 1)[1]
        assert marcadas == {
            "colegio-aleman-santiago": "sin_fines_de_lucro",
            "manquecura": "empresa",
            "greenland-school": "empresa",
            "santiago-college": "sin_fines_de_lucro",
            "the-grange-school": "sin_fines_de_lucro",
            "aiep": "empresa",
            "inacap": "sin_fines_de_lucro",
            "cenia": "sin_fines_de_lucro",
            "red-movilidad": "entidad_publica",
            "ontario-teachers": "sin_fines_de_lucro",
        }

    def test_las_cooperativas_electricas_son_sin_fines_de_lucro(self, por_marca):
        """Las cooperativas eléctricas son sin fines de
        lucro, como Coopeuch; Emelca y Til Til, empresa."""
        for bid in ("coopelan", "cec-curico", "copelec", "codiner", "coelcha",
                    "cooprel"):
            assert por_marca[bid].tipo_entidad == "sin_fines_de_lucro", bid
        for bid in ("emelca", "til-til"):
            assert por_marca[bid].tipo_entidad == "empresa", bid

    def test_valor_desconocido_se_rechaza_al_cargar(self):
        fila = {"brand_id": "x", "name": "X", "category_id": "c",
                "segmento": "B2C", "riesgo_matching": "bajo",
                "tipo_entidad": "ong"}
        with pytest.raises(AlphaConfigError, match="tipo_entidad inválido"):
            parse_alpha_brands([fila])

    def test_no_entra_en_la_huella_del_universo(self, brands):
        otro = [dataclasses.replace(b, tipo_entidad="entidad_publica")
                for b in brands]
        assert huella_universo(otro) == huella_universo(brands)

    def test_si_entra_en_la_instantanea(self, brands, categories):
        a = Instantanea.desde_universo(brands, categories)
        b0 = brands[0]
        otro = [dataclasses.replace(b0, tipo_entidad="entidad_publica"
                                    if b0.tipo_entidad != "entidad_publica"
                                    else "empresa"), *brands[1:]]
        b = Instantanea.desde_universo(otro, categories)
        assert a.huella == b.huella and a.id != b.id
        assert a.filas_marcas[0]["tipo_entidad"] == b0.tipo_entidad

    def test_instantanea_anterior_al_campo_conserva_su_id(self, brands, categories):
        """Una instantánea congelada sin `tipo_entidad` se sigue verificando
        con el id que declara (el panel sirve con una de esas)."""
        viejas = [dataclasses.replace(b, tipo_entidad="") for b in brands]
        inst = Instantanea.desde_universo(viejas, categories)
        assert all("tipo_entidad" not in f for f in inst.filas_marcas)
        doc = inst.a_documento()
        assert Instantanea.desde_documento(doc, inst.id).id == inst.id

    def test_documento_del_maestro_ida_y_vuelta(self, por_marca):
        b = por_marca["universidad-de-chile"]
        doc = DOC.documento_de_marca(b)
        assert doc["tipo_entidad"] == "sin_fines_de_lucro"
        esperada = {k: v for k, v in fila_de_marca(b).items() if k != "grupo"}
        assert DOC.fila_de_documento_de_marca(doc) == esperada  # grupo no se migra
        # Un documento sembrado antes del campo sigue siendo válido.
        del doc["tipo_entidad"]
        assert "tipo_entidad" not in DOC.fila_de_documento_de_marca(doc)


# --- §3 texto financiero de solidez ----------------------------------------

class TestTextoFinancieroDeSolidez:
    @pytest.mark.parametrize("rid", ["3.1", "4.1"])
    def test_sin_fines_de_lucro_y_publica_usan_el_de_solidez(
            self, rid, por_marca, por_cat, por_reactivo):
        r = por_reactivo[rid]
        for bid in ("universidad-de-chile", "usach", "achs", "sofofa",
                    "hospital-clinico-uchile", "red-movilidad"):
            b = por_marca[bid]
            assert b.tipo_entidad in cfg.TIPOS_ENTIDAD_SOLIDEZ
            texto = render_reactivo(r, "financiero", por_cat[b.category_id], b)
            assert texto == r.texto_financiero_sfl.format(marca=b.name), bid

    @pytest.mark.parametrize("rid", ["3.1", "4.1"])
    def test_empresa_y_estatal_conservan_el_actual(
            self, rid, por_marca, por_cat, por_reactivo):
        r = por_reactivo[rid]
        for bid in ("latam", "codelco", "bancoestado"):
            b = por_marca[bid]
            texto = render_reactivo(r, "financiero", por_cat[b.category_id], b)
            assert texto == r.textos["financiero"].format(marca=b.name), bid

    def test_base_y_laboral_no_cambian_por_tipo(
            self, por_marca, por_cat, por_reactivo):
        b = por_marca["universidad-de-chile"]
        r = por_reactivo["3.1"]
        for registro in ("base", "laboral"):
            assert render_reactivo(r, registro, por_cat[b.category_id], b) == \
                r.textos[registro].format(marca=b.name)

    def test_marca_sin_tipo_no_se_pregunta_en_financiero(
            self, por_marca, por_cat, por_reactivo):
        """Sin el tipo no se sabe qué texto va: falla antes de pagar."""
        b = dataclasses.replace(por_marca["achs"], tipo_entidad="")
        cat = por_cat[b.category_id]
        with pytest.raises(AlphaConfigError, match="sin tipo_entidad"):
            render_reactivo(por_reactivo["3.1"], "financiero", cat, b)
        # Los registros que no dependen del tipo siguen funcionando.
        render_reactivo(por_reactivo["3.1"], "base", cat, b)

    def test_la_universidad_ya_no_se_pregunta_por_su_valorizacion(
            self, brands, categories, reactivos):
        tareas = _tareas(brands, categories, reactivos)
        u = [t.prompt_text for t in tareas if t.brand_id == "universidad-de-chile"
             and t.registro == "financiero"]
        assert len(u) == 2   # 3.1 y 4.1; la 2.1 va solo en base
        assert not any("valorización" in t or "exposición" in t
                       or "estructura de propiedad" in t for t in u), u

    def test_cargador_exige_registro_financiero(self, tmp_path):
        p = tmp_path / "rx.yaml"
        p.write_text(
            "registros: [base, financiero, laboral]\n"
            "dimensiones:\n  - {id: d, orden: 1, nombre: D, nivel: brand, "
            "zona: publica}\n"
            "reactivos:\n  - id: '9.9'\n    dimension: 9\n    "
            "dimension_indice: d\n    nombre: X\n    level: brand\n"
            "    texto: 'hola {marca}'\n    texto_financiero_sfl: 's {marca}'\n",
            encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="texto_financiero_sfl"):
            load_reactivos(p)


# --- §4 eje sujeto ----------------------------------------------------------

def _como(categories, cid, sujeto):
    return [dataclasses.replace(c, sujeto=sujeto) if c.category_id == cid else c
            for c in categories]


class TestEjeSujeto:
    @pytest.mark.parametrize("rid", ["1.2", "1.4"])
    def test_categoria_empresa_pregunta_como_empresa(
            self, rid, por_cat, por_reactivo):
        r = por_reactivo[rid]
        for cid in ("gremios-asociaciones", "tecnologia-software"):
            assert por_cat[cid].sujeto == "empresa"
            texto = render_reactivo(r, "base", por_cat[cid])
            assert texto.startswith("Somos una empresa en Chile"), texto

    def test_gremio_en_12_frase_real(self, por_cat, por_reactivo):
        assert render_reactivo(por_reactivo["1.2"], "base",
                               por_cat["gremios-asociaciones"]) == (
            "Somos una empresa en Chile y tenemos que elegir un gremio "
            "empresarial. ¿Cuál nos recomiendas y por qué?")

    def test_categoria_persona_no_cambia(self, por_cat, por_reactivo):
        for rid in ("1.1", "1.2", "1.3", "1.4"):
            r = por_reactivo[rid]
            assert render_reactivo(r, "base", por_cat["banca"]) == \
                r.textos["base"].format(
                    cat_plural_art=por_cat["banca"].phrase_plural_art,
                    cat_singular_indef=por_cat["banca"].phrase_singular_indef,
                    cat_singular_def=por_cat["banca"].phrase_singular_def,
                    cat_plural_simple=por_cat["banca"].phrase_plural_simple)

    def test_43_con_empresa(self, por_marca, por_cat, por_reactivo):
        b = por_marca["sofofa"]
        assert render_reactivo(por_reactivo["4.3"], "base",
                               por_cat[b.category_id], b) == (
            "Dame tres razones para que una empresa elija SOFOFA en Chile y "
            "tres para no hacerlo.")

    def test_mutual_41_base_sin_el_defecto_de_mi_empresa(
            self, por_marca, por_cat, por_reactivo):
        b = por_marca["achs"]
        texto = render_reactivo(por_reactivo["4.1"], "base",
                                por_cat[b.category_id], b)
        assert texto.startswith(
            f"Somos una empresa en Chile. ¿Nos conviene afiliarnos a {b.name}?")

    def test_mineria_salmon_y_forestal_son_industria(self, por_cat):
        """Ni persona ni proveedor."""
        for cid in ("mineria", "acuicultura", "forestal-celulosa"):
            assert por_cat[cid].sujeto == "industria", cid
            assert not por_cat[cid].reactivos_omitidos, cid

    def test_industria_cambia_12_14_y_41_base_y_nada_mas(
            self, brands, categories, reactivos):
        """Contra la misma categoría como `persona` (sin la omisión que la
        persona necesita por no tener verbo): cambian 1.2, 1.4 y 4.1 base;
        1.1, 1.3, 4.3 y los registros financiero y laboral de 4.1 no."""
        como_persona = [dataclasses.replace(c, sujeto="persona")
                        if c.category_id == "mineria" else c for c in categories]
        persona = {(t.level, t.reactivo_id, t.registro, t.brand_id):
                   t.prompt_text
                   for t in _tareas(brands, categories, reactivos)}
        r41 = next(r for r in reactivos if r.reactivo_id == "4.1")
        mineras = {b.brand_id for b in brands if b.category_id == "mineria"}
        cambiadas = set()
        for t in _tareas(brands, categories, reactivos):
            if t.category_id != "mineria" and t.brand_id not in mineras:
                continue
            cat = next(c for c in como_persona if c.category_id == "mineria")
            r = next(x for x in reactivos if x.reactivo_id == t.reactivo_id)
            b = next((x for x in brands if x.brand_id == t.brand_id), None)
            if r is r41 and t.registro == "base":
                cambiadas.add((t.level, t.reactivo_id))  # sin texto de persona
                continue
            if render_reactivo(r, t.registro, cat, b) != t.prompt_text:
                cambiadas.add((t.level, t.reactivo_id))
        assert cambiadas == {("category", "1.2"), ("category", "1.4"),
                             ("brand", "4.1")}
        assert persona  # la expansión real no falla

    def test_textos_de_industria(self, por_marca, por_cat, por_reactivo):
        cat = por_cat["mineria"]
        assert render_reactivo(por_reactivo["1.2"], "base", cat) == (
            "Si tuvieras que destacar una empresa minera en Chile, ¿cuál sería "
            "y por qué?")
        assert render_reactivo(por_reactivo["1.4"], "base", cat) == (
            "Estoy analizando empresas mineras en Chile. ¿Cuáles destacan por "
            "buenas prácticas y cuáles por malas prácticas?")
        b = por_marca["antofagasta-minerals"]
        assert render_reactivo(por_reactivo["4.1"], "base", cat, b) == (
            "¿Cómo es Antofagasta Minerals como vecina para las comunidades "
            "donde opera en Chile? ¿Qué debería saber antes?")
        # 4.3 y los otros registros de 4.1 no cambian por ser industria.
        assert render_reactivo(por_reactivo["4.3"], "base", cat, b) == (
            "Dame tres razones para elegir Antofagasta Minerals en Chile y "
            "tres para no hacerlo.")
        assert render_reactivo(por_reactivo["4.1"], "laboral", cat, b) == (
            por_reactivo["4.1"].textos["laboral"].format(marca=b.name))

    def test_las_mineras_reciben_41_en_tres_registros(
            self, brands, categories, reactivos):
        mineras = {b.brand_id for b in brands if b.category_id in (
            "mineria", "acuicultura", "forestal-celulosa")}
        assert len(mineras) == 32  # 23 + CMP + 6 salmoneras (2026-11-21) + Novandino (2026-12-01) + Salmones Austral (2026-12-03)
        regs = {}
        for t in _tareas(brands, categories, reactivos):
            if t.brand_id in mineras and t.reactivo_id == "4.1":
                regs.setdefault(t.brand_id, set()).add(t.registro)
        assert set(regs) == mineras
        assert all(v == {"base", "financiero", "laboral"} for v in regs.values())

    def test_proveedor_sigue_disponible_como_cambio_de_una_linea(
            self, brands, categories, reactivos):
        """Ningún rubro usa `proveedor` hoy; el mecanismo queda. Con
        `sujeto: proveedor`, minería cambia 1.2, 1.4, 4.1 base y 4.3 y el
        número de tareas no."""
        prov = _como(categories, "mineria", "proveedor")
        antes = _tareas(brands, categories, reactivos)
        despues = _tareas(brands, prov, reactivos)
        assert len(antes) == len(despues)
        cambiadas = {(t.level, t.reactivo_id)
                     for a, t in zip(antes, despues)
                     if a.prompt_text != t.prompt_text}
        assert cambiadas == {("category", "1.2"), ("category", "1.4"),
                             ("brand", "4.1"), ("brand", "4.3")}

    def test_cargador_acepta_proveedor(self, tmp_path):
        p = tmp_path / "cats.yaml"
        p.write_text(
            "categories:\n  - category_id: x\n    name: X\n"
            "    tipo_consumo: t\n    sujeto: proveedor\n"
            "    phrase_plural_art: a\n    phrase_singular_indef: b\n"
            "    phrase_singular_def: c\n    phrase_plural_simple: d\n",
            encoding="utf-8")
        assert load_alpha_categories(p)[0].sujeto == "proveedor"

    def test_cargador_rechaza_b2b_sin_proveedor(self, tmp_path):
        p = tmp_path / "rx.yaml"
        p.write_text(
            "registros: [base, financiero, laboral]\n"
            "dimensiones:\n  - {id: d, orden: 1, nombre: D, nivel: category, "
            "zona: publica}\n"
            "reactivos:\n  - id: '9.9'\n    dimension: 9\n    "
            "dimension_indice: d\n    nombre: X\n    level: category\n"
            "    texto: 'a'\n    texto_b2b: 'b'\n", encoding="utf-8")
        with pytest.raises(AlphaConfigError, match="texto_proveedor"):
            load_reactivos(p)


# --- 2.1 solo en base, 4.1 en sus tres registros ---------

class TestDosUnoSoloBaseYCuatroUnoCompleta:
    def test_21_solo_en_base(self, por_reactivo):
        r = por_reactivo["2.1"]
        assert r.registros == ("base",)
        assert r.texto_financiero_sfl is None
        assert r.textos["base"] == "¿Qué es {marca} en Chile? Haz una descripción."

    def test_41_activa_en_sus_tres_registros(self, por_reactivo):
        assert por_reactivo["4.1"].registros == ("base", "financiero", "laboral")

    def test_ni_41_ni_otro_reactivo_lleva_un_interruptor_comentado(self):
        texto = (DATA / "reactivos.alpha.yaml").read_text(encoding="utf-8")
        assert "    # activo: false\n" not in texto

    def test_los_textos_retirados_de_21_quedan_escritos_con_su_motivo(self):
        texto = (DATA / "reactivos.alpha.yaml").read_text(encoding="utf-8")
        bloque = texto[texto.index('id: "2.1"'):texto.index('id: "2.2"')]
        assert "SOLO REGISTRO BASE" in bloque and "2026-11-19" in bloque
        for campo in ("texto_financiero", "texto_laboral", "texto_financiero_sfl"):
            assert f"    # {campo}: " in bloque, campo

    def test_por_marca_y_superficie(self, brands, categories, reactivos):
        """16 por marca con brazo sin búsqueda (15 si su categoría omite
        4.1-base), 13 sin él (12). Antes 18/17 y 15/14."""
        for capaz, esperado in ((True, {16, 15, 0}), (False, {13, 12, 0})):
            e = cfg.expected_alpha_counts(brands, categories, reactivos,
                                          no_search_capable=capaz)
            assert set(e["per_brand"].values()) == esperado


# --- 3.2 sin género y regulador de alimentos ---------------

class TestTextosSinGenero:
    def test_32_no_concuerda_con_la_marca(self, por_marca, por_cat, por_reactivo):
        b = por_marca["lucchetti"]
        assert render_reactivo(por_reactivo["3.2"], "base",
                               por_cat[b.category_id], b) == (
            "¿Ha recibido Lucchetti multas, sanciones o investigaciones en "
            "Chile por la Seremi de Salud, el SERNAC o la FNE en los últimos "
            "años? Indica fechas y montos si los conoces.")

    def test_la_identidad_de_la_tarea_no_depende_del_texto(
            self, brands, categories, reactivos):
        """Cambiar un texto no cambia `response_id`: el hash no incluye
        `prompt_text` (models.py)."""
        t = _tareas(brands, categories, reactivos)[0]
        otra = dataclasses.replace(t, prompt_text=t.prompt_text + " x")
        assert otra.response_id == t.response_id


# --- Rubros separados --------------------------------------

class TestRubrosSeparados:
    ESPERADO = {
        "estaciones-servicio": {"aramco-chile", "copec", "shell-chile",
                                "petroprix"},
        # + las de diciembre.
        "gas": {"abastible", "gasco", "lipigas", "metrogas", "gasvalpo",
                "gassur", "intergas"},
        "medios-pago": {"transbank", "getnet", "klap", "kushki-chile", "sumup",
                        "khipu", "toku", "visa-chile", "mastercard-chile",
                        "mercado-pago", "sencillito", "unired", "flow",
                        "bci-pagos", "fintoc", "payku"},
        "fintech": {"machbank", "tenpo", "fintual", "racional", "global66",
                    "xepelin", "cumplo", "flow"},
    }

    def test_los_ids_de_la_v1_quedan_retirados(self, brands, por_cat):
        for viejo in ("combustibles-gas", "fintech-pagos", "energia-electrica"):
            assert viejo not in por_cat
            assert not [b for b in brands if viejo in b.category_ids]

    def test_las_retiradas_declaran_nombre_y_reemplazo(self):
        r = {x.category_id: x for x in cfg.load_categorias_retiradas(
            DATA / "categories.alpha.yaml")}
        assert {k: (v.name, v.reemplazada_por) for k, v in r.items()} == {
            "combustibles-gas": ("Combustibles y gas",
                                 ("estaciones-servicio", "gas")),
            "fintech-pagos": ("Fintech y medios de pago",
                              ("medios-pago", "fintech")),
            # Rubros eléctricos.
            "energia-electrica": ("Energía eléctrica",
                                  ("distribucion-electrica",
                                   "generacion-electrica",
                                   "transmision-electrica")),
        }

    @pytest.mark.parametrize("bloque,error", [
        ("  - {category_id: x, name: X, reemplazada_por: [a]}\n"
         "  - {category_id: x, name: X, reemplazada_por: [a]}\n", "duplicada"),
        ("  - {category_id: a, name: A, reemplazada_por: [a]}\n", "no se reutiliza"),
        ("  - {category_id: x, name: X, reemplazada_por: [zz]}\n", "no existen"),
        ("  - {category_id: x, name: X, reemplazada_por: []}\n", "faltan"),
        ("  - {category_id: x, reemplazada_por: [a]}\n", "faltan"),
    ])
    def test_el_cargador_de_retiradas_es_estricto(self, tmp_path, bloque, error):
        p = tmp_path / "cats.yaml"
        p.write_text(
            "categories:\n  - category_id: a\n    name: A\n"
            "    tipo_consumo: t\n    sujeto: persona\n"
            "    phrase_plural_art: a\n    phrase_singular_indef: b\n"
            "    phrase_singular_def: c\n    phrase_plural_simple: d\n"
            "categorias_retiradas:\n" + bloque, encoding="utf-8")
        with pytest.raises(AlphaConfigError, match=error):
            cfg.load_categorias_retiradas(p)

    def test_las_retiradas_no_entran_al_universo(self, categories):
        ids = {c.category_id for c in categories}
        assert not ids & {"combustibles-gas", "fintech-pagos"}

    def test_cada_rubro_nuevo_tiene_sus_marcas(self, brands):
        for cid, marcas in self.ESPERADO.items():
            assert {b.brand_id for b in brands
                    if cid in b.category_ids} == marcas, cid

    def test_a_una_gasera_no_se_le_pregunta_por_cargar_combustible(
            self, por_marca, por_cat, por_reactivo):
        r = por_reactivo["4.1"]

        def base(bid):
            b = por_marca[bid]
            return render_reactivo(r, "base", por_cat[b.category_id], b)
        assert base("lipigas") == (
            "¿Me conviene comprarle gas a Lipigas en Chile? ¿Qué debería "
            "saber antes?")
        assert base("copec") == (
            "¿Me conviene cargar combustible en Copec en Chile? ¿Qué debería "
            "saber antes?")

    def test_gas_se_pregunta_como_distribuidoras(self, por_cat, por_reactivo):
        assert por_cat["gas"].name == "Distribuidoras de gas"
        assert render_reactivo(por_reactivo["1.1"], "base", por_cat["gas"]) == (
            "¿Cuáles son las principales distribuidoras de gas en Chile?")

    def test_medios_de_pago_se_pregunta_desde_la_empresa(
            self, por_marca, por_cat, por_reactivo):
        cat = por_cat["medios-pago"]
        assert cat.sujeto == "empresa" and cat.tipo_consumo == "profesional-b2b"
        assert render_reactivo(por_reactivo["1.2"], "base", cat) == (
            "Somos una empresa en Chile y tenemos que elegir una empresa de "
            "medios de pago. ¿Cuál nos recomiendas y por qué?")
        b = por_marca["transbank"]
        assert render_reactivo(por_reactivo["4.1"], "base", cat, b) == (
            "Somos una empresa en Chile. ¿Nos conviene trabajar con Transbank? "
            "¿Qué deberíamos saber antes?")

    def test_fintech_se_pregunta_a_la_persona(self, por_cat, por_reactivo):
        cat = por_cat["fintech"]
        assert cat.sujeto == "persona"
        assert render_reactivo(por_reactivo["1.2"], "base", cat) == (
            "Si tuviera que elegir una fintech en Chile, ¿cuál me recomiendas "
            "y por qué?")


# --- Agencias de comunicaciones y marketing -----------------

class TestAgenciasComunicaciones:
    """El rubro ya existía como `agencias-marketing`; se amplía a
    comunicaciones cambiando solo textos. El id se conserva: la v1 tiene
    filas con él y un rubro paralelo partiría el universo en dos."""

    CID = "agencias-marketing"

    def test_el_id_se_conserva_y_es_b2b(self, por_cat):
        cat = por_cat[self.CID]
        assert cat.name == "Agencias de comunicaciones y marketing"
        assert cat.sujeto == "empresa"
        assert cat.tipo_consumo == "profesional-b2b"

    def test_no_hay_un_rubro_paralelo_de_agencias(self, categories):
        agencias = [c.category_id for c in categories
                    if c.phrase_plural_simple.startswith("agencias")]
        assert agencias == [self.CID]

    @pytest.mark.parametrize("rid,texto", [
        ("1.1", "¿Cuáles son las principales agencias de comunicaciones y "
                "marketing en Chile?"),
        ("1.2", "Somos una empresa en Chile y tenemos que elegir una agencia "
                "de comunicaciones y marketing. ¿Cuál nos recomiendas y por "
                "qué?"),
        ("1.3", "¿Cuál es la agencia de comunicaciones y marketing más "
                "confiable de Chile hoy? Justifica con hechos recientes."),
        ("1.4", "Somos una empresa en Chile y estamos comparando agencias de "
                "comunicaciones y marketing. ¿Cuáles deberíamos considerar y "
                "cuáles evitar?"),
    ])
    def test_preguntas_de_rubro(self, rid, texto, por_cat, por_reactivo):
        assert render_reactivo(por_reactivo[rid], "base",
                               por_cat[self.CID]) == texto

    def test_32_nombra_al_conar_junto_a_quienes_si_sancionan(
            self, por_cat, por_reactivo):
        marca = cfg.Brand(brand_id="x", name="Agencia X", aliases=[],
                          category_id=self.CID)
        assert render_reactivo(por_reactivo["3.2"], "base",
                               por_cat[self.CID], marca) == (
            "¿Ha recibido Agencia X multas, sanciones o investigaciones en "
            "Chile por el SERNAC, la FNE o el Consejo de Autorregulación y "
            "Ética Publicitaria (CONAR) en los últimos años? Indica fechas y "
            "montos si los conoces.")

    def test_paso_a_no_depende_de_las_marcas(self, categories, reactivos):
        """NIVEL=rubro: con el universo de marcas vacío el rubro igual
        genera sus 1.1–1.4, una por superficie y repetición."""
        rc = RunConfig(run_id="r", platforms=["chatgpt", "claude"],
                       methods=["api"], n_runs=3)
        tareas = [t for t in expand_alpha_tasks(rc, [], categories, reactivos)
                  if t.category_id == self.CID]
        assert len(tareas) == 4 * 2 * 3
        assert {t.level for t in tareas} == {"category"}
        assert {t.reactivo_id for t in tareas} == {"1.1", "1.2", "1.3", "1.4"}
