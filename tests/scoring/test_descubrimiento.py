"""Tests de los extractores de descubrimiento (C10, `metodo='descubrimiento'`).

**Ninguna llamada a una API de pago.** Las respuestas de los proveedores se
construyen acá con la forma exacta que devuelven, verificada contra el
pre-flight real del 2026-09-23.
"""
from __future__ import annotations

import json

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring.descubrimiento import (
    EXTRACTORES, INSTRUCCION, SCHEMA_GOOGLE, SCHEMA_JSON, ResultadoIlegible,
    custom_id_de, linea_batch, menciones_de_descubrimiento,
    nombres_de_resultado,
)
from segunlaia.scoring.menciones import MatcherAlias

OA = EXTRACTORES["gpt-6-luna"]
GO = EXTRACTORES["gemini-3.8-flash"]


@pytest.fixture(scope="module")
def matcher():
    return MatcherAlias(load_alpha_brands(DATA_DIR / "brands.alpha.yaml"), "alias-v4")


def salida_openai(rid, nombres, error=None):
    if error is not None:
        return {"custom_id": rid, "error": error, "response": None}
    return {"custom_id": rid, "error": None, "response": {"status_code": 200, "body": {
        "model": "gpt-6-luna",
        "choices": [{"message": {"content": json.dumps(
            {"entidades": [{"nombre": n} for n in nombres]}, ensure_ascii=False)}}]}}}


def salida_google(rid, nombres):
    return {"key": rid, "response": {"candidates": [{"content": {"parts": [
        {"text": json.dumps({"entidades": [{"nombre": n} for n in nombres]},
                            ensure_ascii=False)}]}}]}}


# --------------------------------------------------------------------------
# Construcción del batch
# --------------------------------------------------------------------------

class TestLineaBatch:
    def test_custom_id_es_el_response_id(self):
        """Los resultados del batch llegan en cualquier orden: se indexan por
        `custom_id`, nunca por posición."""
        assert custom_id_de(linea_batch(OA, "resp-7", "x"), OA) == "resp-7"
        assert custom_id_de(linea_batch(GO, "resp-7", "x"), GO) == "resp-7"

    def test_custom_id_vacio_es_error(self):
        with pytest.raises(ValueError):
            linea_batch(OA, "", "texto")

    def test_openai_pide_salida_estructurada_estricta(self):
        b = linea_batch(OA, "r", "texto")["body"]
        assert b["model"] == "gpt-6-luna"
        rf = b["response_format"]
        assert rf["type"] == "json_schema"
        assert rf["json_schema"]["strict"] is True
        assert rf["json_schema"]["schema"] == SCHEMA_JSON

    def test_google_pide_salida_estructurada(self):
        cfg = linea_batch(GO, "r", "texto")["request"]["generation_config"]
        assert cfg["response_mime_type"] == "application/json"
        assert cfg["response_schema"] == SCHEMA_GOOGLE

    def test_el_texto_viaja_entero_y_sin_tocar(self):
        t = "Línea 1\n\nLínea 2 — con guión y “comillas”."
        assert linea_batch(OA, "r", t)["body"]["messages"][1]["content"] == t
        assert linea_batch(GO, "r", t)["request"]["contents"][0]["parts"][0]["text"] == t

    def test_la_instruccion_prohibe_inventar(self):
        assert "No inventes" in INSTRUCCION
        assert "EXACTAMENTE" in INSTRUCCION

    def test_proveedor_desconocido(self):
        from dataclasses import replace
        with pytest.raises(ValueError):
            linea_batch(replace(OA, proveedor="acme"), "r", "t")

    def test_los_dos_extractores_tienen_matcher_version_distinto(self):
        """Conviven en la misma tabla y se comparan por consulta (C10)."""
        assert OA.matcher_version != GO.matcher_version
        assert all(e.matcher_version.startswith("desc-")
                   for e in EXTRACTORES.values())


# --------------------------------------------------------------------------
# Lectura del resultado
# --------------------------------------------------------------------------

class TestNombresDeResultado:
    def test_openai(self):
        rid, ns = nombres_de_resultado(salida_openai("r1", ["Tenpo", "Fintual"]), OA)
        assert (rid, ns) == ("r1", ["Tenpo", "Fintual"])

    def test_google(self):
        rid, ns = nombres_de_resultado(salida_google("r1", ["Tenpo"]), GO)
        assert (rid, ns) == ("r1", ["Tenpo"])

    def test_deduplica_ignorando_caja_y_tildes(self):
        _, ns = nombres_de_resultado(
            salida_openai("r", ["Itaú", "ITAU", "itaú", "Tenpo"]), OA)
        assert ns == ["Itaú", "Tenpo"]

    def test_descarta_vacios_y_no_strings(self):
        linea = salida_openai("r", ["Tenpo"])
        linea["response"]["body"]["choices"][0]["message"]["content"] = json.dumps(
            {"entidades": [{"nombre": "  "}, {"nombre": 7}, {"nombre": " Tenpo "}]})
        _, ns = nombres_de_resultado(linea, OA)
        assert ns == ["Tenpo"]

    @pytest.mark.parametrize("linea", [
        salida_openai("r", [], error={"code": "rate_limit"}),
        {"custom_id": "r", "error": None, "response": {"body": {}}},
        {"custom_id": "r", "error": None, "response": {"body": {
            "choices": [{"message": {"content": "no soy json"}}]}}},
        {"custom_id": "r", "error": None, "response": {"body": {
            "choices": [{"message": {"content": '{"otra_cosa": 1}'}}]}}},
    ])
    def test_filas_rotas_levantan_ResultadoIlegible(self, linea):
        """Una respuesta que falló no puede hacer caer el resto de un batch
        YA PAGADO — el llamador las cuenta y sigue."""
        with pytest.raises(ResultadoIlegible):
            nombres_de_resultado(linea, OA)


# --------------------------------------------------------------------------
# Ubicación determinista
# --------------------------------------------------------------------------

TEXTO = ("Los principales bancos son Banco de Chile y BCI. "
         "Tambien compiten Tenpo y Fintual, y otra vez Tenpo al final.")


class TestUbicacion:
    def test_la_posicion_la_calculamos_nosotros(self, matcher):
        ms, _ = menciones_de_descubrimiento(
            "r", "run", TEXTO, ["Tenpo", "Banco de Chile"], matcher, "desc-v1")
        for m in ms:
            assert TEXTO[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion

    def test_nombre_ausente_del_texto_se_descarta_y_se_cuenta(self, matcher):
        """Verificación de alucinaciones, gratis: si no está en el texto,
        `pos_char` no existe y el contrato no lo puede guardar."""
        ms, res = menciones_de_descubrimiento(
            "r", "run", TEXTO, ["Tenpo", "Banco Inventado S.A."],
            matcher, "desc-v1")
        assert [m.mencion for m in ms] == ["Tenpo"]
        assert res.no_estan_en_el_texto == 1
        assert res.ubicadas == 1

    def test_veces_cuenta_todas_las_ocurrencias(self, matcher):
        ms, _ = menciones_de_descubrimiento("r", "run", TEXTO, ["Tenpo"],
                                            matcher, "desc-v1")
        assert ms[0].veces == 2

    def test_brand_id_se_puebla_si_la_entidad_esta_en_el_universo(self, matcher):
        """C10: `brand_id IS NULL` ⇒ descubrimiento, pero NO al revés. Es la
        vía para medir el recall del extractor contra el matcher."""
        ms, res = menciones_de_descubrimiento(
            "r", "run", TEXTO, ["Banco de Chile"], matcher, "desc-v1")
        assert ms[0].brand_id == "banco-de-chile"
        assert ms[0].metodo == "descubrimiento"
        assert res.del_universo == 1

    def test_entidad_fuera_del_universo_va_sin_brand_id(self, matcher):
        texto = "La consultora Acme Analytics publicó el informe."
        ms, res = menciones_de_descubrimiento(
            "r", "run", texto, ["Acme Analytics"], matcher, "desc-v1")
        assert ms[0].brand_id is None
        assert res.del_universo == 0

    def test_confianza_siempre_null(self, matcher):
        """`confianza` hereda `riesgo_matching`, que solo existe para marcas
        del universo — una entidad descubierta no lo tiene."""
        ms, _ = menciones_de_descubrimiento(
            "r", "run", TEXTO, ["Banco de Chile", "Tenpo"], matcher, "desc-v1")
        assert all(m.confianza is None for m in ms)

    def test_respeta_limites_de_palabra(self, matcher):
        ms, res = menciones_de_descubrimiento(
            "r", "run", "La region metropolitana crece.", ["Metro"],
            matcher, "desc-v1")
        assert ms == []
        assert res.no_estan_en_el_texto == 1

    def test_salida_ordenada_por_pos_char(self, matcher):
        ms, _ = menciones_de_descubrimiento(
            "r", "run", TEXTO, ["Fintual", "BCI", "Banco de Chile"],
            matcher, "desc-v1")
        assert [m.pos_char for m in ms] == sorted(m.pos_char for m in ms)

    def test_texto_vacio(self, matcher):
        ms, res = menciones_de_descubrimiento("r", "run", "", ["Tenpo"],
                                              matcher, "desc-v1")
        assert ms == [] and res.no_estan_en_el_texto == 1

    def test_sin_nombres(self, matcher):
        ms, res = menciones_de_descubrimiento("r", "run", TEXTO, [], matcher, "desc-v1")
        assert ms == [] and res.ubicadas == 0

    def test_matcher_version_viaja_en_la_fila(self, matcher):
        ms, _ = menciones_de_descubrimiento("r", "run", TEXTO, ["Tenpo"],
                                            matcher, "desc-gpt-6-luna-v1")
        assert ms[0].matcher_version == "desc-gpt-6-luna-v1"
        assert ms[0].mencion_id != ms[0].mencion_id.upper()


class TestHuecosQueEncontroLaMutacion:
    """Dos mutantes sobrevivieron a la primera pasada del arnés. Estos son
    los tests que los matan — y los dos huecos eran reales."""

    def test_error_del_proveedor_manda_aunque_venga_con_cuerpo(self):
        """El primer test de filas rotas usaba `response: None`, así que la
        fila explotaba por `TypeError` y no por el `error` — pasaba por la
        razón equivocada. Con error Y cuerpo válido a la vez, ignorar el
        `error` devolvería entidades de una fila que falló."""
        linea = salida_openai("r", ["Tenpo"])
        linea["error"] = {"code": "rate_limit_exceeded", "message": "slow down"}
        with pytest.raises(ResultadoIlegible):
            nombres_de_resultado(linea, OA)

    def test_error_del_proveedor_manda_tambien_en_google(self):
        linea = salida_google("r", ["Tenpo"])
        linea["error"] = {"code": 429}
        with pytest.raises(ResultadoIlegible):
            nombres_de_resultado(linea, GO)

    def test_ubica_nombres_con_tilde(self, matcher):
        """El texto contra el que se busca ya viene con los acentos plegados
        (`normalizar`), así que el nombre que devuelve el modelo tiene que
        plegarse igual. Sin eso, toda entidad con tilde se pierde: `Itaú`,
        `Colún`, `Cecinas Mödinger`."""
        texto = "El banco Itaú Chile y la lechera Colún exportan."
        ms, res = menciones_de_descubrimiento(
            "r", "run", texto, ["Itaú Chile", "Colún"], matcher, "desc-v1")
        assert [m.mencion for m in ms] == ["Itaú Chile", "Colún"]
        assert res.no_estan_en_el_texto == 0
        for m in ms:
            assert texto[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion

    def test_ubica_aunque_el_modelo_devuelva_el_nombre_sin_tilde(self, matcher):
        """Caso simétrico y frecuente: el modelo escribe `Itau` y el texto
        dice `Itaú`. El plegado es de los dos lados."""
        texto = "El banco Itaú Chile lidera."
        ms, _ = menciones_de_descubrimiento(
            "r", "run", texto, ["Itau Chile"], matcher, "desc-v1")
        assert [m.mencion for m in ms] == ["Itaú Chile"]


class TestGuardaDeDespacho:
    """`_vivo` decide si ya hay un batch en pie. Un falso negativo cuesta
    3.520 pedidos pagados dos veces."""

    def _vivo(self, batch, ex):
        from scripts.descubrimiento_batch import _vivo
        return _vivo(batch, ex)

    def test_sin_batch_previo(self):
        assert self._vivo(None, OA) is None

    @pytest.mark.parametrize("estado", ["validating", "in_progress", "finalizing",
                                        "completed"])
    def test_openai_batch_en_pie_bloquea(self, estado):
        assert self._vivo({"id": "b1", "status": estado}, OA) == "b1"

    @pytest.mark.parametrize("estado", ["failed", "expired", "cancelled"])
    def test_openai_batch_muerto_no_bloquea(self, estado):
        assert self._vivo({"id": "b1", "status": estado}, OA) is None

    @pytest.mark.parametrize("estado", ["BATCH_STATE_PENDING", "BATCH_STATE_RUNNING",
                                        "BATCH_STATE_SUCCEEDED"])
    def test_google_batch_en_pie_bloquea(self, estado):
        b = {"name": "batches/x", "metadata": {"state": estado}}
        assert self._vivo(b, GO) == "batches/x"

    @pytest.mark.parametrize("estado", ["BATCH_STATE_FAILED", "BATCH_STATE_CANCELLED",
                                        "BATCH_STATE_EXPIRED"])
    def test_google_batch_muerto_no_bloquea(self, estado):
        b = {"name": "batches/x", "metadata": {"state": estado}}
        assert self._vivo(b, GO) is None

    def test_google_sin_metadata_se_considera_en_pie(self):
        """Ante la duda, NO despachar: equivocarse hacia el lado caro es
        pagar el barrido dos veces."""
        assert self._vivo({"name": "batches/x"}, GO) == "batches/x"


class TestProcesarSalidaBatch:
    """El camino de recolección completo, contra un archivo de salida falso
    con la forma exacta que devuelve el proveedor.

    Existe porque ese camino va a correr **desatendido y sobre dato ya
    pagado**, y hasta que un batch real termine no hay forma de ejercitarlo
    de otro modo. Las etiquetas pagadas que se pierden se pagan dos veces.
    """

    TEXTOS = {
        "r1": "Compiten Tenpo y Fintual en pagos.",
        "r2": "Lideran Banco de Chile y BCI.",
        "r3": "La consultora Acme Analytics publicó el informe.",
    }

    def procesar(self, matcher, lineas, lote=5000):
        from segunlaia.scoring.descubrimiento import procesar_salida_batch
        lotes = list(procesar_salida_batch(
            lineas, OA, self.TEXTOS, "run-x", matcher, filas_por_lote=lote))
        return lotes, lotes[-1][1]

    def test_indexa_por_custom_id_no_por_posicion(self, matcher):
        """Los resultados llegan en cualquier orden. Si se indexara por
        posición, las entidades de r1 se le colgarían a r3."""
        lineas = [json.dumps(salida_openai("r3", ["Acme Analytics"])),
                  json.dumps(salida_openai("r1", ["Tenpo", "Fintual"]))]
        lotes, res = self.procesar(matcher, lineas)
        por_resp = {}
        for lote, _ in lotes:
            for m in lote:
                por_resp.setdefault(m.response_id, []).append(m.mencion)
        assert sorted(por_resp["r1"]) == ["Fintual", "Tenpo"]
        assert por_resp["r3"] == ["Acme Analytics"]
        assert res.leidas == 2

    def test_una_fila_rota_no_tumba_el_batch(self, matcher):
        lineas = [
            json.dumps(salida_openai("r1", ["Tenpo"])),
            json.dumps(salida_openai("r2", [], error={"code": "rate_limit"})),
            "no soy json",
            "",
            json.dumps(salida_openai("r2", ["BCI"])),
        ]
        _, res = self.procesar(matcher, lineas)
        assert res.leidas == 2
        assert res.ilegibles == 2
        assert res.filas == 2

    def test_respuesta_sin_texto_se_cuenta_y_se_saltea(self, matcher):
        """Sin el texto original no se puede ubicar nada: `pos_char` no
        existiría. Se cuenta para que el hueco sea visible."""
        lineas = [json.dumps(salida_openai("fantasma", ["Tenpo"]))]
        _, res = self.procesar(matcher, lineas)
        assert res.sin_texto == 1 and res.filas == 0

    def test_cuenta_alucinaciones_y_coincidencias_con_el_universo(self, matcher):
        lineas = [json.dumps(salida_openai("r2", ["Banco de Chile", "Banco Falso"]))]
        _, res = self.procesar(matcher, lineas)
        assert res.ubicadas == 1
        assert res.no_estan_en_el_texto == 1
        assert res.del_universo == 1

    def test_lotea_sin_perder_filas(self, matcher):
        lineas = [json.dumps(salida_openai("r1", ["Tenpo", "Fintual"])),
                  json.dumps(salida_openai("r2", ["Banco de Chile", "BCI"]))]
        lotes, res = self.procesar(matcher, lineas, lote=2)
        assert sum(len(l) for l, _ in lotes) == 4 == res.filas
        assert len(lotes) > 1, "con lote=2 tiene que cortar más de una vez"

    def test_el_resumen_final_es_acumulado(self, matcher):
        lineas = [json.dumps(salida_openai("r1", ["Tenpo"])),
                  json.dumps(salida_openai("r2", ["BCI"]))]
        lotes, res = self.procesar(matcher, lineas, lote=1)
        assert res.leidas == 2
        assert [r.leidas for _, r in lotes] == sorted(r.leidas for _, r in lotes)

    def test_salida_vacia(self, matcher):
        _, res = self.procesar(matcher, [])
        assert (res.leidas, res.filas, res.ilegibles) == (0, 0, 0)

    def test_acepta_dicts_ya_parseados(self, matcher):
        _, res = self.procesar(matcher, [salida_openai("r1", ["Tenpo"])])
        assert res.filas == 1


class TestOrdenAlEscribir:
    """`orden` de C10 es el rank DENTRO de una respuesta. Numerar un lote de
    5.000 filas de corrido daría órdenes de 1 a 5.000 y rompería el contrato
    y su invariante de `1..n` sin huecos."""

    def test_el_orden_se_reinicia_por_respuesta(self, matcher):
        from scripts.descubrimiento_batch import _filas
        from segunlaia.scoring.descubrimiento import procesar_salida_batch
        lineas = [json.dumps(salida_openai("r1", ["Tenpo", "Fintual"])),
                  json.dumps(salida_openai("r2", ["Banco de Chile", "BCI"]))]
        textos = TestProcesarSalidaBatch.TEXTOS
        lote = next(iter(procesar_salida_batch(
            lineas, OA, textos, "run-x", matcher)))[0]
        filas = _filas(lote)
        por_resp = collections_defaultdict(filas)
        for ordenes in por_resp.values():
            assert ordenes == list(range(1, len(ordenes) + 1))
        assert len(por_resp) == 2


def collections_defaultdict(filas):
    import collections
    d = collections.defaultdict(list)
    for f in filas:
        d[f["response_id"]].append(f["orden"])
    return {k: sorted(v) for k, v in d.items()}
