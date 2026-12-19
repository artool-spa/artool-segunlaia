"""Las descripciones de columna son parte del contrato, no decoración.

Viven en el código junto al schema porque **la gente lee el schema**: una
advertencia que existe solo en `contracts.md` no existe para quien hace un
`DESCRIBE` o abre la consola. Es el caso C9 aplicado a nosotros — quien leía
el schema quedaba bien informado y quien leía la prosa, mal.

Estos tests existen para que no se desincronicen: agregar un campo sin su
descripción, o dejar la descripción de un campo que ya no existe, rompe acá.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import menciones_bq as MBQ
from segunlaia.scoring import ranking_bq as RBQ

#: Tope de BigQuery para la descripción de una columna.
TOPE = 1024


def campos(schema, prefijo=""):
    for f in schema:
        yield prefijo + f["name"], f
        if f["type"] == "RECORD":
            yield from campos(f["fields"], f"{prefijo}{f['name']}.")


MODULOS = [("menciones (C10)", MBQ), ("visibilidad_marca (C11)", RBQ)]


@pytest.mark.parametrize("nombre,mod", MODULOS, ids=[m[0] for m in MODULOS])
class TestCoherencia:
    def test_todo_campo_tiene_descripcion(self, nombre, mod):
        faltan = [k for k, f in campos(mod.schema_api()) if not f.get("description")]
        assert not faltan, f"{nombre}: campos sin descripción: {faltan}"

    def test_no_sobran_descripciones(self, nombre, mod):
        """Una descripción huérfana significa que alguien borró un campo y se
        olvidó de su documentación — o que la escribió con el nombre mal."""
        base = mod.MENCIONES_SCHEMA if mod is MBQ else mod.MARCA_SCHEMA
        reales = {k for k, _ in campos(base)}
        sobran = set(mod.DESCRIPCIONES) - reales
        assert not sobran, f"{nombre}: descripciones sin campo: {sorted(sobran)}"

    def test_entran_en_el_tope_de_bigquery(self, nombre, mod):
        largas = [(k, len(f["description"])) for k, f in campos(mod.schema_api())
                  if len(f["description"]) > TOPE]
        assert not largas, f"{nombre}: pasan {TOPE} caracteres: {largas}"

    def test_no_son_el_nombre_repetido(self, nombre, mod):
        """Una descripción que repite el nombre del campo no informa nada."""
        for k, f in campos(mod.schema_api()):
            d = f["description"].lower()
            assert len(d) > len(k) + 10, f"{nombre}: {k} tiene descripción vacía de contenido"

    def test_schema_api_no_altera_la_forma(self, nombre, mod):
        """Solo agrega `description`: tipo, modo y anidamiento intactos."""
        base = mod.MENCIONES_SCHEMA if mod is MBQ else mod.MARCA_SCHEMA
        a = {k: (f["type"], f["mode"]) for k, f in campos(base)}
        b = {k: (f["type"], f["mode"]) for k, f in campos(mod.schema_api())}
        assert a == b


class TestLasAdvertenciasViajanConElDato:
    """Los campos que se usan mal si no se lee el contrato. Cada test fija
    que la advertencia correspondiente está EN LA COLUMNA."""

    @staticmethod
    def desc(mod, nombre):
        return dict(campos(mod.schema_api()))[nombre]["description"]

    def test_percentil_dice_que_es_dentro_de_la_categoria(self):
        d = self.desc(RBQ, "percentil_en_categoria")
        assert "LA CATEGORÍA" in d and "no 427" in d
        assert "NO ES ORDEN DE VISIBILIDAD" in d

    def test_percentil_dice_que_promedia_50_por_identidad(self):
        """Ya no lleva el 56,43 fósil: con rango medio (D37) el promedio es
        50,00 por álgebra, no por medición."""
        d = self.desc(RBQ, "percentil_en_categoria")
        assert "RANGO MEDIO" in d
        assert "50,00" in d and "identidad algebraica" in d
        assert "56,43" not in d

    def test_el_alias_viejo_esta_deprecado(self):
        d = self.desc(RBQ, "percentil_global")
        assert "DEPRECADO" in d and "2026-10-16" in d

    def test_posicion_dice_que_no_compara_dos_mediciones(self):
        d = self.desc(RBQ, "posicion_categoria")
        assert "NO SIRVE PARA COMPARAR DOS MEDICIONES" in d
        assert "105" in d

    def test_visibilidad_dice_que_cero_es_medido(self):
        d = self.desc(RBQ, "visibilidad")
        assert "CERO MEDIDO" in d.upper()
        assert "NO UN DATO FALTANTE" in d.upper()

    def test_sensibilidad_alta_dice_que_es_de_la_marca(self):
        assert "PROPIEDAD DE LA MARCA" in self.desc(RBQ, "sensibilidad_alta").upper()

    def test_peso_es_juicio_explica_que_significa_true(self):
        d = self.desc(RBQ, "superficies.peso_es_juicio")
        assert "NO SALE DE UNA MEDICIÓN" in d.upper()
        assert "google_ai_mode" in d

    @pytest.mark.parametrize("mod,campo", [
        (RBQ, "matcher_version"), (RBQ, "escenario_pesos"),
        (MBQ, "matcher_version"), (MBQ, "run_id"),
    ])
    def test_los_predicados_obligatorios_se_declaran(self, mod, campo):
        assert "PREDICADO OBLIGATORIO" in self.desc(mod, campo)

    def test_la_tabla_declara_que_no_es_el_indice(self):
        d = self.desc(RBQ, "dimension")
        assert "NO ES EL ÍNDICE" in d.upper()
        assert "5" in d

    def test_orden_de_C10_advierte_que_visibilidad_no_lo_usa(self):
        assert "NO usa este campo" in self.desc(MBQ, "orden")


class TestLaGuardaDeMetadatos:
    """Actualizar descripciones tiene que ser una operación de metadatos.
    `update_table` lo es **por diseño de BigQuery**, no por algo que
    controlemos — y la tabla ya tiene un consumidor conectado, así que si
    alguna vez dejara de serlo hay que enterarse acá."""

    @staticmethod
    def _g(**kw):
        from scripts.sincronizar_descripciones import verificar_metadatos
        base = dict(tabla="t", antes_creada="t0", antes_filas=100,
                    despues_creada="t0", despues_filas=100)
        return verificar_metadatos(**{**base, **kw})

    def test_sin_cambios_pasa(self):
        assert self._g() is None

    def test_detecta_que_la_tabla_se_recreo(self):
        from scripts.sincronizar_descripciones import TablaRecreada
        with pytest.raises(TablaRecreada, match="se RECREÓ"):
            self._g(despues_creada="T1")

    def test_detecta_que_se_movieron_datos(self):
        from scripts.sincronizar_descripciones import TablaRecreada
        with pytest.raises(TablaRecreada, match="número de filas"):
            self._g(despues_filas=0)

    def test_el_mensaje_dice_los_dos_valores(self):
        from scripts.sincronizar_descripciones import TablaRecreada
        with pytest.raises(TablaRecreada) as e:
            self._g(despues_filas=7)
        assert "100" in str(e.value) and "7" in str(e.value)

    def test_una_tabla_vaciada_no_pasa_desapercibida(self):
        """El caso peor: misma tabla, cero filas. `created` no cambia, así
        que solo lo ve el chequeo de filas."""
        from scripts.sincronizar_descripciones import TablaRecreada
        with pytest.raises(TablaRecreada):
            self._g(despues_creada="t0", despues_filas=0)


# ===================================================================== fechas
#
# **Una cifra en una descripción va con su FECHA, y «vigente» no es una
# fecha.** La regla es del operador del back-office y corrige una conclusión peor
# —«las cifras envejecen, no las pongas»—, que lleva a sacarlas. No hay que
# sacarlas: son lo mejor que tienen estas descripciones. El «157 global
# contra 295 sumando» de `reactivo_id` hizo que una discusión sobre el
# predicado durara un mensaje en vez de tres. Una cifra FECHADA no miente
# nunca: envejece a la vista.
#
# El defecto que esto vigila ya ocurrió dos veces, las dos con cifras del
# PILOTO escritas en presente: `unanime` decía «Son 104 de 508 en la medición
# vigente» cuando eran 2.792 de 16.061, y `categoria` decía «medido: 3 de 60»
# cuando eran 137 de 2.189. Los absolutos estaban 27 veces abajo y **la
# proporción aguantaba**, que es lo que las hacía invisibles.
#
# **Por qué la guarda NO busca dígitos.** De las 174 descripciones del
# frente, 84 traen dígitos y solo ~16 traen una cifra medida: el resto son
# constantes de la definición (`sha256`, `1-based`, `0–100`, `D1…D7`, las
# 427 marcas del universo declarado). Una guarda sobre dígitos marcaría 84 y
# acertaría en 16 — se silencia sola. Esta busca la PROSA que afirma una
# medición junto a una cifra, que es lo que distingue «se midió esto» de
# «esto se define así». Medido sobre el corpus actual: marca 13 y exime 1.

import re

#: Lo que cuenta como fecha: absoluta, o un mes con su año.
_FECHA = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"|(?:ene|feb|mar|abr|may|jun|jul|ago|sept?|oct|nov|dic)[a-z]*[-\s]\d{4}",
    re.I)

#: Una CIFRA, no un número cualquiera: ≥3 dígitos, un decimal con coma, o un
#: porcentaje. `1-based`, `0–100` y `sha256` no son cifras medidas.
_CIFRA = r"(?:\d[\d.]*\d[.,]\d+|\d{3,}|\d[\d.]{3,}|\d+(?:,\d+)?\s*%)"

#: La prosa que AFIRMA una medición, pegada a una cifra.
_AFIRMA = [
    re.compile(r"\bmedid[oa]s?\b.{0,80}?" + _CIFRA, re.I | re.S),
    re.compile(_CIFRA + r".{0,40}?\bmedid[oa]s?\b", re.I | re.S),
    re.compile(r"\bhoy\b.{0,60}?" + _CIFRA, re.I | re.S),
    re.compile(r"\bvigente\b.{0,60}?" + _CIFRA, re.I | re.S),
    re.compile(_CIFRA + r".{0,40}?\bvigente\b", re.I | re.S),
    # «N de M»: un conteo sobre una base. Atrapa «3 de 60» y «104 de 508»,
    # y no «1º de 11» ni «1 de sus 7 dimensiones».
    re.compile(r"\d+\s+de\s+(?:las?\s+)?(?:\d{1,3}(?:\.\d{3})+|\d{2,})"),
    re.compile(r"\bmedid[oa]s?\b[:\s]+\d", re.I),
]

#: **Las exentas, una por una y con el motivo escrito.** Entrar acá es una
#: decisión, no un atajo: la cifra tiene que ser una CONSTANTE DE LA
#: DEFINICIÓN —algo que vale por construcción— y no una medición.
EXENTAS: dict[tuple[str, str], str] = {
    ("ranking_bq.DESCRIPCIONES", "superficies.peso"):
        "«los declarados suman 100,00 EXACTO desde D48» no se midió: los "
        "pesos se declaran y se normalizan, así que la suma vale por "
        "construcción. D48 ya dice desde cuándo.",
}

_MODULOS_FECHA = [
    "segunlaia.scoring.polaridad_bq", "segunlaia.scoring.juez_bq",
    "segunlaia.scoring.menciones_bq", "segunlaia.scoring.indice_bq",
    "segunlaia.scoring.ranking_bq",
]


def _todas_las_descripciones():
    import importlib
    for ruta in _MODULOS_FECHA:
        mod = importlib.import_module(ruta)
        corto = ruta.rsplit(".", 1)[-1]
        for attr in dir(mod):
            if "DESCRIPCIONES" not in attr:
                continue
            d = getattr(mod, attr)
            if isinstance(d, dict):
                for col, txt in d.items():
                    yield f"{corto}.{attr}", col, txt


def _afirma_una_medicion(txt):
    return [i for i, p in enumerate(_AFIRMA) if p.search(txt)]


class TestCadaCifraMedidaVaConSuFecha:
    def test_ninguna_cifra_medida_queda_sin_fecha(self):
        sin_fecha = []
        for dic, col, txt in _todas_las_descripciones():
            if (dic, col) in EXENTAS or not _afirma_una_medicion(txt):
                continue
            if not _FECHA.search(txt):
                sin_fecha.append(f"{dic}[{col}]")
        assert not sin_fecha, (
            "estas descripciones afirman una medición sin decir CUÁNDO se "
            f"midió: {sin_fecha}. Una cifra sin fecha envejece en silencio y "
            "sigue leyéndose como vigente — es el defecto exacto de `unanime` "
            "(«104 de 508 en la medición vigente», que eran del piloto). "
            "Pon la fecha y la base, o declárala exenta en EXENTAS con el "
            "motivo si es una constante de la definición.")

    def test_la_exencion_lleva_motivo_escrito(self):
        """Una exención sin motivo es una guarda apagada con otro nombre."""
        flacas = [k for k, v in EXENTAS.items() if len(v.strip()) < 40]
        assert not flacas, f"exentas sin motivo suficiente: {flacas}"

    def test_no_sobran_exenciones(self):
        """Si la descripción dejó de afirmar una medición, la exención
        sobra — y una exención de más es una guarda que ya no mira."""
        vivas = {(d, c) for d, c, t in _todas_las_descripciones()
                 if _afirma_una_medicion(t)}
        sobran = set(EXENTAS) - vivas
        assert not sobran, f"exenciones que ya no aplican: {sorted(sobran)}"

    def test_la_guarda_atrapa_el_defecto_que_la_motivo(self):
        """Mutación fija: los cuatro textos reales que estaban mal."""
        for viejo in [
            "Son 104 de 508 en la medicion vigente, asi que un consumidor",
            "mueven un puntaje (medido: 3 de 60).",
            "Medido: los 8 pares mas grandes cubren 1.068 de 2.179 sospechas",
            "sensibilidad_pesos > 2 x umbral. Hoy 36 de 427 (8 %).",
            # Sin ninguna palabra de medicion: lo unico que la delata es la
            # forma «N de M». Sin esa regla, esta se escapa entera.
            "El pozo son 137 de 2.189 sospechas en categoria propia.",
        ]:
            assert _afirma_una_medicion(viejo), viejo
            assert not _FECHA.search(viejo)

    def test_la_guarda_no_marca_una_constante_de_la_definicion(self):
        """El otro lado: una guarda que marca todo se silencia sola."""
        for constante in [
            "sha256(run_id|response_id|brand_id|pos_char).",
            "Offset 1-based de la aparicion sobre answer_text.",
            "Puntaje 0-100 de ESTA dimension.",
            # El texto real: el ordinal lo salva. «1 de 11» a secas SÍ se
            # marca, y está bien que se marque — es ambiguo.
            "Cuantas marcas compiten en esta categoria. '1º de 11' dice algo.",
            "Siempre 7. Cubre 1 de sus 7 dimensiones.",
        ]:
            assert not _afirma_una_medicion(constante), constante

    def test_entran_en_el_tope_de_bigquery(self):
        """`unanime` quedó en 1.003 de 1.024 al fecharla. El tope es duro:
        BigQuery rechaza el DDL entero, no trunca."""
        largas = [(f"{d}[{c}]", len(t)) for d, c, t
                  in _todas_las_descripciones() if len(t) > TOPE]
        assert not largas, f"pasan {TOPE} caracteres: {largas}"


class TestElSincronizadorConoceLasTablasDePolaridad:
    """**Es la herramienta que repara el destrozo, y no las miraba.**

    La migración de `estado` recreó `polaridad_decision` y se llevó puestas
    las siete descripciones en silencio. Se repararon a mano porque este
    script no conoce esa tabla — una herramienta de reparación que no conoce
    una tabla es peor que no tenerla, porque se corre, dice «ya está al día»
    y nadie vuelve a mirar.
    """

    def test_cubre_las_cuatro_de_polaridad(self):
        from segunlaia.scoring import polaridad_bq as PBQ
        from scripts.sincronizar_descripciones import TABLAS
        cubiertas = {t for t, _ in TABLAS}
        for tabla in (PBQ.TABLA, PBQ.TABLA_REVISION, PBQ.TABLA_DECISION,
                      PBQ.TABLA_BITACORA):
            assert tabla in cubiertas, f"el sincronizador no conoce {tabla}"

    def test_no_pierde_las_que_ya_cubria(self):
        from scripts.sincronizar_descripciones import TABLAS
        cubiertas = {t for t, _ in TABLAS}
        assert {"menciones", "visibilidad_marca", "juez_menciones"} <= cubiertas

    def test_la_lista_sale_de_polaridad_bq_y_no_de_una_copia(self):
        """Una segunda lista escrita a mano es cómo se olvidó la primera."""
        from segunlaia.scoring import polaridad_bq as PBQ
        from scripts.sincronizar_descripciones import TABLAS
        declaradas = {t for t, _, _ in PBQ.tablas_descritas()}
        assert declaradas <= {t for t, _ in TABLAS}

    def test_cubre_las_dos_tablas_del_indice(self):
        """`dimension_marca` y `detalle_presencia` quedaron con descripciones
        viejas («0–100») tras corregirlas en código, y no había con qué
        sincronizarlas. La lista sale de `indice_bq`, no de una copia."""
        from segunlaia.scoring import indice_bq as IBQ
        from scripts.sincronizar_descripciones import TABLAS
        por_tabla = dict(TABLAS)
        assert por_tabla.get(IBQ.TABLA_COMPARABLE) is IBQ.schema_comparable
        assert por_tabla.get(IBQ.TABLA_DETALLE) is IBQ.schema_detalle

    def test_toda_tabla_que_sincroniza_declara_todos_sus_campos_descritos(self):
        """Si el schema declarado no describe un campo, el sincronizador no
        puede repararlo: lo dejaría sin descripción y seguiría en 0."""
        from scripts.sincronizar_descripciones import TABLAS
        for tabla, schema_fn in TABLAS:
            sin = [k for k, f in campos(schema_fn())
                   if not (f.get("description") or "").strip()]
            assert not sin, f"{tabla}: campos sin descripción declarada: {sin}"


class TestElSincronizadorNoSeCallaLoQueNoPudoReparar:
    """**El modo de falla que lo trajo acá fue el silencio**: columnas sin
    descripción y ninguna llamada fallando. Un reparador que termina en 0
    habiendo dejado columnas peladas enseña a no mirar la salida.

    El caso real que esto cubre: una columna que está en BigQuery y el repo
    no declara —justo lo que pasa cuando alguien agrega una a mano—. El
    script **no puede** describirla, y tiene que decirlo.
    """

    def _correr(self, monkeypatch, columnas_vivas):
        from google.cloud import bigquery

        from scripts import sincronizar_descripciones as S

        class _Tabla:
            created, num_rows = "t0", 7

            def __init__(self):
                self.schema = [
                    bigquery.SchemaField(n, "STRING", mode="NULLABLE",
                                         description=d)
                    for n, d in columnas_vivas]

        viva = _Tabla()

        class _Cliente:
            def __init__(self, **kw):
                pass

            def get_table(self, ref):
                return viva

            def update_table(self, tb, campos):
                viva.schema = tb.schema
                return viva

        monkeypatch.setattr(bigquery, "Client", _Cliente)
        monkeypatch.setattr(S, "TABLAS", [("t", lambda: [
            {"name": "a", "type": "STRING", "mode": "NULLABLE",
             "description": "la que el repo sí declara"}])])
        return S.main(["--ejecutar"])

    def test_devuelve_1_si_queda_una_columna_sin_descripcion(self, monkeypatch):
        assert self._correr(monkeypatch, [("a", None), ("ajena", None)]) == 1

    def test_devuelve_0_cuando_las_describio_todas(self, monkeypatch):
        assert self._correr(monkeypatch, [("a", None)]) == 0


class TestVisibilidadMarcaEstaCongelada:
    """**La tabla viva no es el esquema rediseñado**.

    `visibilidad_marca` está congelada desde el cálculo del 2026-10-01: sus
    3.416 filas son de `vis-f1` y no tiene `formula_version` ni
    `presencia_efectiva`. `DESCRIPCIONES` describe el esquema de D47-D51, y
    escribírselas a la tabla viva era afirmar que `presencia` es un alias, que
    `respuestas` vale 18 o que el id lleva la fórmula. El sincronizador tiene
    que usar `schema_congelada()`.
    """

    @staticmethod
    def _desc(nombre):
        return dict(campos(RBQ.schema_congelada()))[nombre]["description"]

    def test_el_sincronizador_escribe_el_schema_congelado(self):
        from scripts.sincronizar_descripciones import TABLAS
        assert dict(TABLAS)[RBQ.TABLA] is RBQ.schema_congelada

    def test_no_nombra_las_columnas_que_la_tabla_viva_no_tiene(self):
        nombres = {k for k, _ in campos(RBQ.schema_congelada())}
        assert not nombres & set(RBQ.CAMPOS_NUEVOS), (
            "la tabla viva no tiene estas columnas: el sincronizador las "
            "reportaría como «sin_vivo» y sus descripciones no se aplican")

    def test_es_el_schema_rediseniado_sin_los_campos_nuevos(self):
        """Misma forma, mismo orden; solo faltan los tres de D51."""
        esperado = [k for k, _ in campos(RBQ.MARCA_SCHEMA)
                    if k not in RBQ.CAMPOS_NUEVOS]
        assert [k for k, _ in campos(RBQ.schema_congelada())] == esperado

    def test_no_altera_la_forma(self):
        base = {k: (f["type"], f["mode"]) for k, f in campos(RBQ.MARCA_SCHEMA)
                if k not in RBQ.CAMPOS_NUEVOS}
        con = {k: (f["type"], f["mode"]) for k, f in campos(RBQ.schema_congelada())}
        assert con == base

    def test_cada_sobrescritura_es_de_un_campo_de_la_tabla_viva(self):
        reales = {k for k, _ in campos(RBQ.schema_congelada())}
        assert set(RBQ.DESCRIPCIONES_CONGELADA) <= reales

    def test_las_sobrescrituras_entran_en_el_tope(self):
        largas = {k: len(v) for k, v in RBQ.DESCRIPCIONES_CONGELADA.items()
                  if len(v) > TOPE}
        assert not largas, largas

    def test_el_id_no_dice_que_lleva_formula_version(self):
        d = self._desc("visibilidad_id")
        assert "|formula_version|" not in d
        assert "NO lleva formula_version" in d

    def test_presencia_no_es_un_alias_en_esta_tabla(self):
        """La columna nueva no existe acá: llamar «alias» a `presencia` manda
        a quien lee a una columna que no está."""
        for nombre in ("presencia", "superficies.presencia"):
            d = self._desc(nombre)
            assert "DEPRECADO" not in d, nombre
            assert ("esta tabla no tiene esa columna" in d
                    or "NO es la presencia_efectiva" in d), nombre

    def test_las_cifras_de_cobertura_son_las_de_la_formula_anterior(self):
        assert "siempre 36" in self._desc("respuestas")
        assert "siempre 6" in self._desc("superficies.respuestas")
        assert "Siempre 5" in self._desc("dimensiones_del_indice")

    def test_dice_que_esta_congelada_y_hasta_cuando(self):
        for nombre in ("visibilidad_id", "visibilidad", "presencia",
                       "prominencia", "respuestas"):
            d = self._desc(nombre)
            assert "CONGELADA" in d and "2026-10-01" in d, nombre
            assert "vis-f1" in d and "D47-D51" in d, nombre

    def test_el_peso_es_juicio_sigue_siendo_true_en_google_ai_mode(self):
        d = self._desc("superficies.peso_es_juicio")
        assert "TRUE solo en google_ai_mode" in d
        assert "FALSE en las seis superficies" not in d

    def test_el_esquema_rediseniado_no_cambio(self):
        """`DESCRIPCIONES` sigue siendo el de D47-D51: es el que usaría una
        tabla nueva. Separar no es reescribir."""
        assert "formula_version" in RBQ.DESCRIPCIONES["visibilidad_id"]
        assert "DEPRECADO" in RBQ.DESCRIPCIONES["presencia"]
        assert "formula_version" in {f["name"] for f in RBQ.schema_api()}
