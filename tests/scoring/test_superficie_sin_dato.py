"""Superficie sin dato en la apertura de una dimensión de juicio.

Con `conf-f8` y `rec-f7` una mención neutral (neutra) o pendiente queda
fuera del promedio de su marca. Cada superficie de un rubro tiene 3
respuestas, así que basta que la marca salga en las 3 con menciones
excluidas para que esa superficie no tenga ninguna observación suya.

Lo que se fija acá:

* el puntaje de la marca y su puesto no cambian: esa superficie no aporta y
  el promedio ponderado se renormaliza sobre las demás (regla de siempre);
* en la apertura, esa superficie sale **sin puntaje** (`None`), no con 0 ni
  levantando: un 0 sería una medición;
* la sensibilidad a los pesos se mide igual, con la misma renormalización
  en cada escenario;
* una marca sin observaciones en ninguna superficie sigue sin número.

Los casos de `test_caso_real_*` son celdas medidas del re-juicio P6
(`_archivo/segunlaia/rejuicio-p6-2026-11`, `alias-v9+u-14696d0bddea`).
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import indice_bq as IBQ
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.ranking import ficha_categoria
from segunlaia.scoring.visibilidad import (
    ErrorVisibilidad, Respuesta, visibilidad_categoria)

CONF = F.conf_f8("D")


def _r(rid, plat, men, pols, reactivo="1.3"):
    return Respuesta(response_id=rid, platform=plat, menciones=men,
                     grupos_lista=(), polaridades=pols, reactivo_id=reactivo)


def _blumar():
    """Acuicultura, conf-f8: blumar en las 3 respuestas de perplexity con
    neutral (la celda real), y con signo en las demás superficies."""
    rs = [_r(f"p{i}", "perplexity", {"blumar": 10, "cermaq": 50},
             {"blumar": "neutral", "cermaq": "positivo"}) for i in range(3)]
    rs += [_r("c1", "chatgpt", {"blumar": 10}, {"blumar": "positivo"}),
           _r("c2", "chatgpt", {"cermaq": 10}, {"cermaq": "mixto"}),
           _r("g1", "gemini", {"blumar": 10, "cermaq": 30},
              {"blumar": "positivo", "cermaq": "negativo"}),
           _r("a1", "google_ai_mode", {"cermaq": 10}, {"cermaq": "positivo"}),
           _r("l1", "claude", {"blumar": 10}, {"blumar": "mixto"})]
    return rs, ["blumar", "cermaq"]


def _sup(ficha, plataforma):
    return next(s for s in ficha.superficies if s.plataforma == plataforma)


class TestApertura:
    def test_la_ficha_se_calcula_con_una_superficie_sin_dato(self):
        rs, marcas = _blumar()
        fichas = ficha_categoria(rs, marcas, None, formula=CONF)
        s = _sup(fichas["blumar"], "perplexity")
        assert s.visibilidad is None
        assert s.presencia_efectiva is None
        assert s.prominencia is None
        assert s.respuestas == 3

    def test_las_demas_superficies_conservan_su_numero(self):
        rs, marcas = _blumar()
        fichas = ficha_categoria(rs, marcas, None, formula=CONF)
        assert _sup(fichas["blumar"], "chatgpt").visibilidad == 50.0
        assert _sup(fichas["blumar"], "gemini").visibilidad == 100.0
        assert _sup(fichas["blumar"], "claude").visibilidad == 0.0
        # La otra marca, en la misma superficie, tiene número.
        assert _sup(fichas["cermaq"], "perplexity").visibilidad == 80.0

    def test_el_total_y_el_puesto_no_cambian(self):
        """El total es el de siempre: perplexity no aporta y el promedio
        ponderado se renormaliza sobre las superficies con dato."""
        rs, marcas = _blumar()
        fichas = ficha_categoria(rs, marcas, None, formula=CONF)
        total = visibilidad_categoria(rs, marcas, pesos=CONF.pesos(),
                                      formula=CONF)
        assert fichas["blumar"].visibilidad == total["blumar"].visibilidad
        w = CONF.pesos()
        # google_ai_mode no la nombra: vale 0 y SÍ entra al denominador.
        a_mano = ((w["chatgpt"] * 50 + w["gemini"] * 100 + w["claude"] * 0
                   + w["google_ai_mode"] * 0)
                  / (w["chatgpt"] + w["gemini"] + w["claude"]
                     + w["google_ai_mode"]))
        assert fichas["blumar"].visibilidad == pytest.approx(a_mano)
        assert fichas["blumar"].posicion_categoria == 1

    def test_neutral_y_pendiente_juntas_tampoco_tienen_numero(self):
        """nike-chile en chatgpt: 1 neutral y 2 pendientes."""
        rs = [_r("c1", "chatgpt", {"nike": 5}, {"nike": "neutral"}),
              _r("c2", "chatgpt", {"nike": 5}, {"nike": "pendiente"}),
              _r("c3", "chatgpt", {"nike": 5}, {"nike": "pendiente"}),
              _r("g1", "gemini", {"nike": 5}, {"nike": "positivo"})]
        f = ficha_categoria(rs, ["nike"], None, formula=CONF)["nike"]
        assert _sup(f, "chatgpt").visibilidad is None
        assert f.visibilidad == 100.0

    def test_una_marca_ausente_de_la_superficie_vale_cero_no_vacio(self):
        """Sin dato es «la nombró y no se sabe cuánto vale»; no nombrarla es
        un 0 medido."""
        rs, marcas = _blumar()
        f = ficha_categoria(rs, marcas, None, formula=CONF)
        assert _sup(f["blumar"], "google_ai_mode").visibilidad == 0.0
        assert _sup(f["blumar"], "google_ai_mode").presencia_efectiva == 0.0


class TestSensibilidad:
    def test_la_sensibilidad_renormaliza_en_cada_escenario(self):
        rs, marcas = _blumar()
        f = ficha_categoria(rs, marcas, None, formula=CONF)["blumar"]
        vals = [visibilidad_categoria(rs, marcas,
                                      pesos=PESOS.normalizados(e),
                                      formula=CONF.con_escenario(e)
                                      )["blumar"].visibilidad
                for e in PESOS.SENSIBILIDAD]
        assert f.sensibilidad_pesos == pytest.approx(max(vals) - min(vals))
        assert f.sensibilidad_pesos > 0


class TestSinNumeroEnTodas:
    def test_una_marca_sin_dato_en_ninguna_superficie_sigue_levantando(self):
        rs = [_r("c1", "chatgpt", {"a": 5, "b": 9}, {"a": "neutral",
                                                     "b": "positivo"}),
              _r("g1", "gemini", {"a": 5}, {"a": "pendiente"})]
        with pytest.raises(ErrorVisibilidad, match="no hay número"):
            ficha_categoria(rs, ["a", "b"], None, formula=CONF)

    def test_el_total_sigue_levantando_sin_el_parametro(self):
        """`sin_dato` es de la apertura; el total no lo usa."""
        rs = [_r("c1", "chatgpt", {"a": 5}, {"a": "neutral"})]
        with pytest.raises(ErrorVisibilidad):
            visibilidad_categoria(rs, ["a"], formula=CONF)
        assert visibilidad_categoria(rs, ["a"], formula=CONF,
                                     sin_dato=True) == {"a": None}


class TestRecomendacion:
    REC = F.rec_f7("D")

    def _rs(self, etiqueta_14="neutra"):
        rs = []
        for i in range(3):
            rs.append(_r(f"c2{i}", "chatgpt", {"a": 5, "b": 9},
                         {"a": "neutra", "b": "recomendada"}, "1.2"))
            rs.append(_r(f"c4{i}", "chatgpt", {"a": 5, "b": 9},
                         {"a": etiqueta_14, "b": "considerar"}, "1.4"))
        for reactivo, etq in (("1.2", "recomendada"), ("1.4", "considerar")):
            rs.append(_r(f"g{reactivo}", "gemini", {"a": 5},
                         {"a": etq}, reactivo))
        return rs

    def test_superficie_sin_dato_en_los_dos_reactivos(self):
        f = ficha_categoria(self._rs(), ["a", "b"], None,
                            formula=self.REC)["a"]
        assert _sup(f, "chatgpt").visibilidad is None
        assert _sup(f, "gemini").visibilidad is not None

    def test_sin_dato_en_un_reactivo_deja_la_superficie_sin_numero(self):
        """D3 promedia los reactivos a partes iguales: con uno sin dato no
        hay media de la superficie, igual que en el total."""
        f = ficha_categoria(self._rs("considerar"), ["a", "b"], None,
                            formula=self.REC)["a"]
        assert _sup(f, "chatgpt").visibilidad is None


class TestFilas:
    def _ficha(self):
        rs, marcas = _blumar()
        from dataclasses import replace
        f = ficha_categoria(rs, marcas, None, formula=CONF)["blumar"]
        return replace(f, category_id="acuicultura")

    def _clave(self):
        return IBQ.Clave(run_id="r", matcher_version="m", formula=CONF,
                         dimension="confiabilidad", brand_id="blumar",
                         category_id="acuicultura", confianza="sin_margen")

    def test_fila_comparable_lleva_null_en_la_superficie_sin_dato(self):
        import datetime as dt
        fila = IBQ.fila_comparable(self._ficha(), self._clave(),
                                   nombre="Blumar",
                                   calculado_at=dt.datetime(2026, 11, 5))
        sup = {s["plataforma"]: s for s in fila["superficies"]}
        assert sup["perplexity"]["puntaje"] is None
        assert sup["perplexity"]["respuestas"] == 3
        assert sup["chatgpt"]["puntaje"] == 50.0

    def test_fila_detalle_lleva_null_en_la_presencia_sin_dato(self):
        fila = IBQ.fila_detalle(self._ficha(), self._clave())
        sup = {s["plataforma"]: s for s in fila["superficies"]}
        assert sup["perplexity"]["presencia_efectiva"] is None
        assert sup["perplexity"]["prominencia"] is None

    @pytest.mark.parametrize("schema,campo", [
        (IBQ.COMPARABLE_SCHEMA, "puntaje"),
        (IBQ.DETALLE_SCHEMA, "presencia_efectiva")])
    def test_el_schema_admite_el_null(self, schema, campo):
        sup = next(f for f in schema if f["name"] == "superficies")
        modo = {g["name"]: g["mode"] for g in sup["fields"]}
        assert modo[campo] == "NULLABLE"
        assert modo["plataforma"] == "REQUIRED"


class TestMigracion:
    """`scripts/ddl/relajar_superficies_sin_dato.relajar`: el schema vivo
    con un solo campo relajado; todo lo demás, idéntico."""

    def _vivo(self, modo="REQUIRED"):
        return [{"name": "puntaje", "type": "FLOAT", "mode": "REQUIRED"},
                {"name": "superficies", "type": "RECORD", "mode": "REPEATED",
                 "fields": [
                     {"name": "plataforma", "type": "STRING",
                      "mode": "REQUIRED"},
                     {"name": "puntaje", "type": "FLOAT", "mode": modo,
                      "description": "vieja"}]}]

    def test_relaja_solo_el_campo_anidado(self):
        from scripts.ddl.relajar_superficies_sin_dato import relajar
        vivo = self._vivo()
        nuevo, cambios = relajar(vivo, "puntaje", "nueva")
        assert nuevo[0] == vivo[0]   # el puntaje de la fila sigue REQUIRED
        hijos = {g["name"]: g for g in nuevo[1]["fields"]}
        assert hijos["puntaje"]["mode"] == "NULLABLE"
        assert hijos["puntaje"]["description"] == "nueva"
        assert hijos["plataforma"]["mode"] == "REQUIRED"
        assert len(cambios) == 2
        assert vivo[1]["fields"][1]["mode"] == "REQUIRED"  # no muta la entrada

    def test_repetir_no_cambia_nada(self):
        from scripts.ddl.relajar_superficies_sin_dato import relajar
        assert relajar(self._vivo("NULLABLE"), "puntaje", "vieja")[1] == []

    def test_un_campo_que_no_existe_levanta(self):
        from scripts.ddl.relajar_superficies_sin_dato import (
            ErrorRelajar, relajar)
        with pytest.raises(ErrorRelajar):
            relajar(self._vivo(), "presencia_efectiva", "x")

    def test_los_campos_son_los_del_schema_declarado(self):
        from scripts.ddl.relajar_superficies_sin_dato import CAMPOS
        for tabla, schema in ((IBQ.TABLA_COMPARABLE, IBQ.COMPARABLE_SCHEMA),
                              (IBQ.TABLA_DETALLE, IBQ.DETALLE_SCHEMA)):
            campo, _ = CAMPOS[tabla]
            sup = next(f for f in schema if f["name"] == "superficies")
            assert {g["name"]: g["mode"] for g in sup["fields"]}[campo] == \
                "NULLABLE"
