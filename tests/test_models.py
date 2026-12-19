"""Tests del contrato C1: response_id determinístico, normalización de
sources y reglas de status."""
import json
from pathlib import Path

import pytest

from segunlaia.models import (
    REGISTROS,
    HarvestOutcome,
    HarvestTask,
    build_row,
    normalize_sources,
    response_id,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _rid(**overrides):
    base = dict(
        run_id="run-spike-001", method="scraped", platform="chatgpt",
        locale="none", level="category", brand_id=None,
        category_id="cat-placeholder-bancos", prompt_id="P1", run_index=1,
    )
    base.update(overrides)
    return response_id(**base)


class TestResponseId:
    def test_coincide_con_vector_del_fixture(self):
        """El fixture C2 es el vector de prueba de la regla del hash: si el
        algoritmo cambia, la idempotencia contra datos ya persistidos se
        rompe y este test lo delata.

        Lo delató dos veces, y las dos fue un cambio DECLARADO, no un
        accidente: en C8 (2026-09-12, +arm/audience/turn_index) y en la
        batería Alpha (2026-09-19, +reactivo_id/registro/web_search). Cada
        vez los fixtures se recalcularon a propósito. Si este test se pone
        rojo sin que haya un cambio declarado de `_IDENTITY_FIELDS`
        acompañándolo, NO se actualiza el fixture: se busca qué rompió el
        hash."""
        fixture = json.loads(
            (FIXTURES / "raw_responses" / "scraped_chatgpt_ok.ejemplo.json").read_text())
        recomputed = response_id(
            run_id=fixture["run_id"], method=fixture["method"],
            platform=fixture["platform"], locale=fixture["locale"],
            level=fixture["level"], brand_id=fixture["brand_id"],
            category_id=fixture["category_id"], prompt_id=fixture["prompt_id"],
            run_index=fixture["run_index"],
        )
        assert recomputed == fixture["response_id"]

    def test_es_deterministico(self):
        assert _rid() == _rid()

    def test_cambia_si_cambia_la_identidad(self):
        assert _rid() != _rid(run_index=2)
        assert _rid() != _rid(platform="gemini")
        assert _rid() != _rid(method="api")
        assert _rid() != _rid(locale="cl")

    def test_null_no_es_la_cadena_none(self):
        assert _rid(brand_id=None) != _rid(brand_id="None")


class TestAudienceLensHash:
    """C8 (Experimento Lente de Audiencia, spec §9 — 'Punto crítico'): el
    hash tiene que incorporar arm/audience/turn_index o A0/A1/A2/A3/A2b de
    una misma marca colisionan (todas reusan prompt_id='P3', spec §9: "A0
    es idéntico a P3") y el MERGE insert-if-absent (bq.py) se queda con la
    primera, descartando las otras 12 en silencio."""

    def _base(self, **overrides):
        base = dict(
            run_id="run-lente-001", method="api", platform="google_ai_mode",
            locale="cl", level="brand", brand_id="btg-pactual",
            category_id=None, prompt_id="P3", run_index=1,
        )
        base.update(overrides)
        return response_id(**base)

    def test_a0_a2_y_a2b_de_la_misma_marca_no_colisionan(self):
        """Vector de prueba explícito del DoD: A0 (arm='A0'), A2-inversionista
        (arm='A2') y las dos ramas de A2b-inversionista (arm='A2b',
        turn_index=1 y 2) — mismo run_id/marca/run_index/prompt_id='P3' en
        los cuatro casos, solo arm/audience/turn_index cambian."""
        a0 = self._base(arm="A0", audience="general", turn_index=1)
        a2 = self._base(arm="A2", audience="inversionista", turn_index=1)
        a2b_t1 = self._base(arm="A2b", audience="inversionista", turn_index=1)
        a2b_t2 = self._base(arm="A2b", audience="inversionista", turn_index=2)
        ids = [a0, a2, a2b_t1, a2b_t2]
        assert len(set(ids)) == len(ids), (
            "response_id colisionó entre arms/turnos distintos de la misma "
            f"marca: {ids}"
        )

    def test_sin_la_extension_c8_estos_mismos_casos_colisionaban(self):
        """Control negativo: reproduce el bug real que motivó la corrección.
        Con la fórmula VIEJA (9 campos, sin arm/audience/turn_index) los 4
        casos de arriba comparten TODOS los campos de identidad — mismo
        run_id/method/platform/locale/level/brand_id/category_id=None/
        prompt_id='P3'/run_index=1 — y por lo tanto producían el MISMO hash,
        pese a ser 4 llamadas reales distintas (prompt_text nunca fue parte
        del hash)."""
        import hashlib

        def old_response_id(**_ignored_c8_fields) -> str:
            identity = "|".join([
                "run-lente-001", "api", "google_ai_mode", "cl", "brand",
                "btg-pactual", "", "P3", "1",
            ])
            return hashlib.sha256(identity.encode()).hexdigest()

        old_ids = [
            old_response_id(arm="A0", audience="general", turn_index=1),
            old_response_id(arm="A2", audience="inversionista", turn_index=1),
            old_response_id(arm="A2b", audience="inversionista", turn_index=1),
            old_response_id(arm="A2b", audience="inversionista", turn_index=2),
        ]
        assert len(set(old_ids)) == 1, (
            "la fórmula vieja debería colisionar en los 4 casos — si esto "
            "falla, el 'bug real' que motivó C8 no era tal"
        )

    def test_todas_las_condiciones_de_una_marca_son_distintas(self):
        """13 condiciones reales del spec (§3) para una marca: A0 + 3×A1 +
        3×A2 + 3×A3 + 2×3 tareas de A2b (2 turnos cada una) = 16 tareas,
        16 response_id distintos."""
        audiences = ("inversionista", "postulante", "periodista")
        ids = [self._base(arm="A0", audience="general", turn_index=1)]
        for arm in ("A1", "A2", "A3"):
            for audience in audiences:
                ids.append(self._base(arm=arm, audience=audience, turn_index=1))
        for audience in audiences:
            ids.append(self._base(arm="A2b", audience=audience, turn_index=1))
            ids.append(self._base(arm="A2b", audience=audience, turn_index=2))
        assert len(ids) == 16
        assert len(set(ids)) == 16

    def test_arm_none_es_retrocompatible_con_la_bateria_normal(self):
        """Una tarea normal (fuera del experimento, arm=audience=turn_index
        None) sigue siendo determinística consigo misma — el cambio de
        fórmula no la vuelve inestable, solo distinta de antes (documentado
        en models.py)."""
        assert self._base() == self._base()


class TestNormalizeSources:
    def test_dominio_sin_www_y_posicion_1based(self):
        out = normalize_sources([
            {"title": "a", "url": "https://www.ejemplo.cl/x"},
            {"title": "b", "url": "https://otro.com/y?utm_source=chatgpt.com"},
        ])
        assert out[0]["domain"] == "ejemplo.cl"
        assert out[0]["position"] == 1
        assert out[1]["position"] == 2
        # La URL se conserva tal cual: el utm es marcador de correspondencia.
        assert "utm_source=chatgpt.com" in out[1]["url"]

    def test_vacio_y_none_dan_lista_vacia(self):
        assert normalize_sources([]) == []
        assert normalize_sources(None) == []

    def test_una_url_envuelta_toma_el_dominio_del_title(self):
        """TEST NUEVO (2026-09-22). El seam C1: `domain` NO es el netloc de
        `url` cuando `url` es un envoltorio de redirección declarado — ahí
        el netloc es el host del redirector y el sitio citado está en el
        `title`. La regla vive en `segunlaia/redirectores.py`; esto fija que
        `normalize_sources` la aplique, que es por donde pasan las seis
        superficies. URL real de `raw_responses` (gemini/api)."""
        envuelta = (
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
            "AUZIYQGDkYmJaoUeQxjQpqrbA7swto6r-dvzjgl-QBfIdlc1-MePRpluzLKElUq6"
        )
        out = normalize_sources([{"title": "bcn.cl", "url": envuelta}])
        assert out[0]["domain"] == "bcn.cl"
        assert out[0]["url"] == envuelta   # la URL se conserva tal cual
        assert out[0]["position"] == 1

    def test_una_url_directa_ignora_el_title_aunque_parezca_dominio(self):
        """La otra mitad de la regla, y la que protege a las cinco
        superficies que SÍ entregan URLs reales: con una URL directa el
        dominio sale de la URL, diga lo que diga el `title`."""
        out = normalize_sources([
            {"title": "otracosa.cl", "url": "https://www.cmfchile.cl/x.php"},
        ])
        assert out[0]["domain"] == "cmfchile.cl"


class TestReglas:
    def test_scraped_exige_locale_none(self):
        """Regla D6: los actores no exponen configuración de locale."""
        with pytest.raises(ValueError, match="D6"):
            HarvestTask(
                run_id="r", method="scraped", platform="chatgpt", locale="cl",
                level="brand", brand_id="b", category_id=None,
                prompt_id="P3", prompt_text="x", run_index=1,
            )

    def test_error_sin_mensaje_es_rechazado(self):
        """Nunca descarte silencioso: un error sin mensaje no es registrable."""
        task = HarvestTask(
            run_id="r", method="api", platform="claude", locale="cl",
            level="brand", brand_id="b", category_id=None,
            prompt_id="P3", prompt_text="x", run_index=1,
        )
        with pytest.raises(ValueError, match="error_message"):
            build_row(task, HarvestOutcome(status="error"), "2026-08-28T00:00:00Z")

    def test_build_row_completa_el_contrato(self):
        task = HarvestTask(
            run_id="r", method="api", platform="claude", locale="cl",
            level="category", brand_id=None, category_id="c",
            prompt_id="P1", prompt_text="x", run_index=1,
        )
        row = build_row(task, HarvestOutcome(answer_text="hola"), "2026-08-28T00:00:00Z")
        expected_keys = {
            "response_id", "run_id", "captured_at", "method", "platform",
            "platform_detail", "locale", "level", "brand_id", "category_id",
            "prompt_id", "prompt_text", "run_index", "answer_text", "sources",
            "query_fan_out", "status", "error_message", "provider_run_id",
            "latency_ms", "raw_item",
            # C8 (Experimento Lente de Audiencia)
            "arm", "audience", "induction_mode", "preamble_id", "turn_count",
            "turn_index", "conversation_id", "variant_of",
            # Batería Alpha v3.1
            "reactivo_id", "dimension", "registro", "web_search",
        }
        assert set(row) == expected_keys
        assert row["response_id"] == task.response_id
        assert row["status"] == "ok"
        # C8: null fuera del Experimento Lente de Audiencia.
        assert row["arm"] is None
        assert row["audience"] is None
        assert row["turn_index"] is None

    def test_build_row_propaga_los_campos_c8(self):
        task = HarvestTask(
            run_id="r", method="api", platform="google_ai_mode", locale="cl",
            level="brand", brand_id="b", category_id=None,
            prompt_id="P3", prompt_text="x", run_index=1,
            arm="A2", audience="postulante", induction_mode="implicit",
            preamble_id="A2-postulante", turn_count=1, turn_index=1,
            conversation_id=None, variant_of="P3",
        )
        row = build_row(task, HarvestOutcome(answer_text="hola"), "2026-09-12T00:00:00Z")
        assert row["arm"] == "A2"
        assert row["audience"] == "postulante"
        assert row["induction_mode"] == "implicit"
        assert row["preamble_id"] == "A2-postulante"
        assert row["turn_count"] == 1
        assert row["turn_index"] == 1
        assert row["variant_of"] == "P3"


class TestAlphaHash:
    """Batería Alpha v3.1: el equivalente del control negativo de C8.

    En esta batería una marca genera 15 instancias que comparten
    run_id/method/platform/locale/level/brand_id/category_id=None/run_index
    y se distinguen SOLO por reactivo, registro y si la búsqueda iba
    encendida. `prompt_text` nunca entra al hash (C1, por diseño). Sin esos
    tres campos en la cadena de identidad, las 15 colapsan a 1 y el MERGE
    insert-if-absent se queda con la primera, descartando 14 en silencio —
    habiéndolas pagado.
    """

    def _id(self, **overrides):
        base = dict(
            run_id="run-alpha-001", method="api", platform="chatgpt",
            locale="cl", level="brand", brand_id="codelco", category_id=None,
            prompt_id="4.1-base", run_index=1,
        )
        base.update(overrides)
        return response_id(**base)

    def test_las_15_instancias_de_una_marca_son_15_hashes_distintos(self):
        """Vector explícito: los 9 reactivos de marca, con sus registros —
        2.1/3.1/4.1 en los tres, el resto solo base. Eran 18 cuando la
        batería tenía el registro periodistico."""
        con_registros = ("2.1", "3.1", "4.1")
        solo_base = ("2.2", "3.2", "3.3", "4.3", "5.1", "5.2")
        ids = []
        for rid in con_registros:
            for registro in REGISTROS:
                ids.append(self._id(reactivo_id=rid, registro=registro,
                                    web_search=True))
        for rid in solo_base:
            ids.append(self._id(reactivo_id=rid, registro="base",
                                web_search=True))
        assert len(ids) == 15
        assert len(set(ids)) == 15, "colisión entre instancias de una misma marca"

    def test_el_brazo_sin_busqueda_no_colisiona_con_el_normal(self):
        """3.1/3.2/3.3 base corren en los DOS brazos dentro de la MISMA
        corrida. Si `web_search` no entrara al hash, el brazo de control
        pisaría al normal y se perdería justo la comparación que el brazo
        existe para hacer."""
        for rid in ("3.1", "3.2", "3.3"):
            con = self._id(reactivo_id=rid, registro="base", web_search=True)
            sin = self._id(reactivo_id=rid, registro="base", web_search=False)
            assert con != sin, f"{rid}: los dos brazos comparten response_id"

    def test_sin_la_extension_alpha_estos_mismos_casos_colisionaban(self):
        """CONTROL NEGATIVO — reproduce el bug que la extensión evita.

        Con la fórmula anterior a Alpha (12 campos, sin reactivo_id/registro/
        web_search) las 15 instancias de una marca comparten TODOS los campos
        de identidad: mismo run_id/method/platform/locale/level/brand_id/
        category_id=None/run_index, y arm/audience/turn_index en None porque
        esta batería no es el experimento. Solo `prompt_id` las distinguiría
        — y `prompt_id` era 'P3'..'P7' en la POC, no un id por instancia.
        """
        import hashlib

        def id_previo_a_alpha(prompt_id: str) -> str:
            """Los 12 campos de la era C8, con prompt_id al estilo POC: un id
            por REACTIVO, no por instancia."""
            identity = "|".join([
                "run-alpha-001", "api", "chatgpt", "cl", "brand",
                "codelco", "", prompt_id, "1", "", "", "",
            ])
            return hashlib.sha256(identity.encode()).hexdigest()

        # Las 3 instancias de 4.1 (3 registros) y los 2 brazos de 3.2: con el
        # id por reactivo, 4.1 colapsa a 1 hash y 3.2 a otro.
        cuatro_uno = [id_previo_a_alpha("4.1") for _ in REGISTROS]
        assert len(set(cuatro_uno)) == 1, (
            "la fórmula vieja debería colisionar en los registros de 4.1 — "
            "si esto falla, el bug que motivó la extensión no era tal")
        tres_dos = [id_previo_a_alpha("3.2"), id_previo_a_alpha("3.2")]
        assert len(set(tres_dos)) == 1, (
            "la fórmula vieja debería colisionar entre los dos brazos de 3.2")

    def test_la_dimension_no_altera_el_hash(self):
        """`dimension` es función de `reactivo_id` (4.1→4): no distingue dos
        tareas que el reactivo ya no distinguiera. Si alguien la agregara a
        _IDENTITY_FIELDS, este test no cambiaría de color — por eso el
        invariante se afirma sobre la TAREA, que sí la lleva."""
        a = HarvestTask(
            run_id="r", method="api", platform="chatgpt", locale="cl",
            level="brand", brand_id="codelco", category_id=None,
            prompt_id="4.1-base", prompt_text="x", run_index=1,
            reactivo_id="4.1", dimension=4, registro="base", web_search=True)
        b = HarvestTask(**{**a.__dict__, "dimension": 99})
        assert a.response_id == b.response_id

    def test_una_tarea_alpha_sin_registro_se_rechaza_al_construirla(self):
        """Sin `registro`, las instancias de un mismo reactivo colisionan.
        Se rechaza en el constructor, no aguas abajo ni después de pagar."""
        with pytest.raises(ValueError, match="exige registro"):
            HarvestTask(
                run_id="r", method="api", platform="chatgpt", locale="cl",
                level="brand", brand_id="codelco", category_id=None,
                prompt_id="4.1", prompt_text="x", run_index=1,
                reactivo_id="4.1", dimension=4)

    def test_registro_invalido_se_rechaza(self):
        with pytest.raises(ValueError, match="registro inválido"):
            HarvestTask(
                run_id="r", method="api", platform="chatgpt", locale="cl",
                level="brand", brand_id="codelco", category_id=None,
                prompt_id="x", prompt_text="x", run_index=1,
                reactivo_id="4.1", registro="marketinero")

    def test_build_row_lleva_las_cuatro_columnas_alpha(self):
        task = HarvestTask(
            run_id="r", method="api", platform="chatgpt", locale="cl",
            level="brand", brand_id="codelco", category_id=None,
            prompt_id="3.2-base-nosearch", prompt_text="x", run_index=1,
            reactivo_id="3.2", dimension=3, registro="base", web_search=False)
        row = build_row(task, HarvestOutcome(answer_text="ok"), "2026-09-19T00:00:00Z")
        assert row["reactivo_id"] == "3.2"
        assert row["dimension"] == 3
        assert row["registro"] == "base"
        assert row["web_search"] is False
        # Las columnas del experimento quedan en null: las dos baterías se
        # separan con un predicado (C8 vs Alpha), no se pisan.
        assert row["arm"] is None and row["audience"] is None

    def test_las_columnas_alpha_estan_en_el_schema_de_bigquery(self):
        """El insert manda las columnas de `build_row`; si el schema no las
        declara, explota recién al primer load_table_from_json — es decir,
        después de pagar la primera llamada (incidente real 2026-09-12)."""
        from segunlaia.bq import RAW_RESPONSES_SCHEMA

        declaradas = {f["name"] for f in RAW_RESPONSES_SCHEMA}
        for name in ("reactivo_id", "dimension", "registro", "web_search"):
            assert name in declaradas, f"{name} no está en RAW_RESPONSES_SCHEMA"
        por_nombre = {f["name"]: f for f in RAW_RESPONSES_SCHEMA}
        assert por_nombre["dimension"]["type"] == "INT64"
        assert por_nombre["web_search"]["type"] == "BOOL"
        # Aditivas y NULLABLE: una columna REQUIRED nueva rompería toda fila
        # ya persistida de la POC y del experimento.
        for name in ("reactivo_id", "dimension", "registro", "web_search"):
            assert por_nombre[name]["mode"] == "NULLABLE"


class TestNormalizeSourcesConIcono:
    def test_una_url_goto_toma_el_dominio_del_icono(self):
        from segunlaia.models import normalize_sources
        out = normalize_sources([{
            "title": "Clínicas de Chile: Inicio",
            "url": "https://www.google.com/goto?url=CAESXAHEIkXX",
            "icono": ("https://encrypted-tbn3.gstatic.com/faviconV2?url=https://"
                      "www.clinicasdechile.cl&client=AIM&size=32"),
        }])
        assert out == [{"title": "Clínicas de Chile: Inicio",
                        "url": "https://www.google.com/goto?url=CAESXAHEIkXX",
                        "domain": "clinicasdechile.cl", "position": 1}]
