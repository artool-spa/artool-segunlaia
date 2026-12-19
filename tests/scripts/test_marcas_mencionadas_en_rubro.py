"""Informe de menciones del paso A (`scripts/marcas_mencionadas_en_rubro`).
Funciones puras: sin BigQuery."""
from segunlaia.scoring.menciones import Mencion
from scripts import marcas_mencionadas_en_rubro as S


def _m(brand, dudosa=None, forma=None):
    return Mencion(response_id="x", run_id="r", matcher_version="v",
                   brand_id=brand, mencion=forma or brand, pos_char=1, veces=1,
                   metodo="alias", confianza=None, dudosa_por=dudosa)


def _r(rid, cat, plat, *men):
    return {"response_id": rid, "category_id": cat, "platform": plat,
            "menciones": list(men)}


UNIV = {"banca": ["b1", "b2", "b3"], "alimentos": ["a1"],
        "lacteos": ["l1", "l2"], "carnes-avicola": ["c1"],
        "seguros": ["s1", "b1"]}


class TestRubros:
    def test_lanzamiento_v2_pregunta_alimentos_solo_y_evalua_20_marcas(self):
        r = S.rubros_de("lanzamiento")
        assert len(r) == 10
        assert r["alimentos"] == (("alimentos",),
                                  ("alimentos", "carnes-avicola", "lacteos"))
        assert "carnes-avicola" not in r and "lacteos" not in r
        assert r["banca"] == (("banca",), ("banca",))

    def test_un_id_explicito_lee_y_evalua_solo_su_categoria(self):
        r = S.rubros_de("lacteos,banca")
        assert r["lacteos"] == (("lacteos",), ("lacteos",))
        assert r["banca"] == (("banca",), ("banca",))


class TestAgregar:
    RUBROS = {"banca": (("banca",), ("banca",)),
              "alimentos": (("alimentos",),
                            ("alimentos", "carnes-avicola", "lacteos"))}

    def test_incluidas_fuera_y_plataformas(self):
        resp = [_r("1", "banca", "chatgpt", _m("b1"), _m("b2", dudosa="b1")),
                _r("2", "banca", "gemini", _m("b1")),
                # marca de otro rubro nombrada en banca: no cuenta para banca
                _r("3", "banca", "gemini", _m("a1")),
                # una lácteo nombrada en la 1.1 de alimentos SÍ cuenta
                _r("4", "alimentos", "claude", _m("l1")),
                # la 1.1 de lacteos no es del rubro alimentos v2
                _r("5", "lacteos", "claude", _m("l2"))]
        ag = S.agregar(resp, self.RUBROS, UNIV)
        banca = ag["rubros"]["banca"]
        assert banca["respuestas"] == 3
        assert set(banca["menciona"]) == {"b1", "b2"}
        assert len(banca["menciona"]["b1"].respuestas) == 2
        assert banca["menciona"]["b1"].plataformas == {"chatgpt", "gemini"}
        assert len(banca["menciona"]["b2"].firmes) == 0
        ali = ag["rubros"]["alimentos"]
        assert set(ali["menciona"]) == {"l1"}
        assert ali["universo"] == {"a1", "l1", "l2", "c1"}
        assert S.incluidas(ag) == ["b1", "b2", "l1"]
        assert ag["otros"] == {"a1": 1}

    def test_categoria_sin_universo_aborta(self):
        import pytest
        with pytest.raises(SystemExit, match="mineria"):
            S.agregar([], {"mineria": (("mineria",), ("mineria",))}, UNIV)


class TestCandidatos:
    def test_descarta_los_del_universo_actual_y_agrupa(self):
        filas = [{"response_id": "1", "mencion": "Banco Nuevo"},
                 {"response_id": "2", "mencion": "banco nuevo"},
                 {"response_id": "1", "mencion": "BancoEstado"},   # conocida
                 {"response_id": "2", "mencion": "Ripley"},        # matcheada
                 {"response_id": "9", "mencion": "Otra"}]          # fuera
        c = S.candidatos(filas, {"bancoestado"}, {"2": {"ripley"}},
                         {"1": "banca", "2": "banca"},
                         {"1": "chatgpt", "2": "gemini"})
        assert list(c["banca"]) == ["banco nuevo"]
        assert c["banca"]["banco nuevo"]["respuestas"] == {"1", "2"}
        assert c["banca"]["banco nuevo"]["plataformas"] == {"chatgpt", "gemini"}

    def test_anota_sin_descartar_el_nombre_que_contiene_una_marca(self):
        filas = [{"response_id": "1", "mencion": "Banco de Crédito (BCI)"},
                 {"response_id": "1", "mencion": "CMF"}]
        c = S.candidatos(filas, set(), {}, {"1": "banca"}, {"1": "chatgpt"},
                         contiene=lambda n: "bci" if "BCI" in n else None)
        assert c["banca"]["banco de credito (bci)"]["contiene"] == "bci"
        assert c["banca"]["cmf"]["contiene"] is None
