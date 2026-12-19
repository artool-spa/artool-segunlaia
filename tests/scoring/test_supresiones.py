"""Tests de las supresiones humanas (D56).

Lo que se protege acá no es un formato: es que **el rótulo y el número
describan el MISMO conjunto**. El error que el diseño tiene que hacer
imposible es hashear una lista y filtrar con otra — las dos lecturas se ven
bien por separado y no dejan rastro.
"""
import inspect

import pytest

from segunlaia.scoring import supresiones as S
from segunlaia.scoring import polaridad_bq as B


# --------------------------------------------------------------- alcance

def test_solo_la_aparicion_se_aplica_al_scoring():
    """Las de `alias` y `par` ya están aplicadas por el matcher corregido.
    Volver a filtrarlas descontaría DOS VECES la misma corrección y el número
    saldría de menos sin que nada fallara."""
    assert S.aplica_al_scoring("aparicion") is True
    assert S.aplica_al_scoring("par") is False
    assert S.aplica_al_scoring("alias") is False


def test_un_alcance_desconocido_revienta():
    with pytest.raises(ValueError):
        S.aplica_al_scoring("todo")


def test_el_sql_filtra_por_alcance_y_toma_la_decision_mas_reciente():
    sql = S.vigentes_sql("p", "d")
    assert "alcance = 'aparicion'" in sql
    assert "estado = 'confirmado'" in sql
    assert "ORDER BY decidido_en DESC" in sql, (
        "un 'rechazado' posterior LEVANTA una supresión; tomar cualquiera de "
        "las dos filas daría el conjunto de otro día")
    assert "ORDER BY ancla_id" in sql, (
        "la huella no puede depender del orden en que BigQuery devolvió")


# ------------------------------------------------------------- la huella

def test_la_huella_es_del_contenido_y_no_del_tamano():
    """Un `COUNT(*)` colisiona: dos conjuntos distintos del mismo tamaño
    compartirían rótulo. Misma trampa que «la resta de agregados da cero»."""
    a = S.Supresiones(("aaa", "bbb", "ccc"), "r", "t")
    b = S.Supresiones(("aaa", "bbb", "zzz"), "r", "t")
    assert len(a) == len(b)
    assert a.huella != b.huella
    assert a.version != b.version


def test_la_huella_puede_achicarse():
    """Un `rechazado` saca un ancla del conjunto: el rótulo no puede ser un
    contador que solo sube."""
    grande = S.Supresiones(("aaa", "bbb", "ccc"), "r", "t")
    chico = S.Supresiones(("aaa", "bbb"), "r", "t")
    assert chico.version != grande.version
    assert len(chico) < len(grande)


def test_el_conjunto_vacio_tiene_su_propia_huella():
    """Una corrida sin supresiones tiene que poder distinguirse de una con
    supresiones, no compartir rótulo con ella."""
    v = S.vacio("r")
    assert v.version.startswith("sup-0+")
    assert v.version != S.Supresiones(("aaa",), "r", "t").version


def test_un_conjunto_desordenado_no_se_acepta():
    """Si no, la misma supresión produce dos huellas distintas según cómo haya
    salido la consulta."""
    with pytest.raises(ValueError, match="ordenadas"):
        S.Supresiones(("bbb", "aaa"), "r", "t")


def test_un_ancla_repetida_no_se_acepta():
    with pytest.raises(ValueError, match="repetida"):
        S.Supresiones(("aaa", "aaa"), "r", "t")


# ------------------------- el tercer requisito: leer UNA vez y congelar

class ClienteFalso:
    """Devuelve un conjunto distinto en cada llamada. Si algo re-consulta, el
    test lo ve."""

    def __init__(self, *tandas):
        self.tandas = list(tandas)
        self.llamadas = 0

    def query(self, sql, job_config=None):
        self.llamadas += 1
        tanda = self.tandas[min(self.llamadas - 1, len(self.tandas) - 1)]
        return type("Job", (), {"result": lambda _s: [{"ancla_id": a}
                                                      for a in tanda]})()


def test_el_conjunto_se_lee_UNA_vez_y_queda_congelado():
    """**El error que esto hace imposible:** hashear con una consulta y
    filtrar con otra. El rótulo describiría un conjunto y el número usaría
    otro, y las dos lecturas se verían bien por separado — BigQuery no da una
    transacción entre ellas.
    """
    c = ClienteFalso(["aaa", "bbb"], ["zzz"])
    sup = S.cargar(c, "p", "d", "run")
    assert c.llamadas == 1
    # usar el objeto muchas veces no vuelve a consultar
    for _ in range(5):
        sup.huella, sup.version, sup.suprime("aaa"), sup.suprime("zzz")
    assert c.llamadas == 1, (
        f"se consultó {c.llamadas} veces: el conjunto no está congelado")
    assert sup.suprime("aaa") and not sup.suprime("zzz"), (
        "filtró con la segunda tanda: el número usaría otro conjunto que el "
        "que el rótulo declara")


def test_ni_la_huella_ni_el_filtro_reciben_un_cliente():
    """El invariante es estructural, no de disciplina: sin un cliente a mano,
    no se puede volver a consultar aunque alguien quiera.

    Se verifica sobre el AST y no por subcadena: la primera versión buscaba
    `"client" not in fuente` y fallaba porque `client` cae dentro de
    «cliente» en la docstring. Es exactamente el error de frontera de palabra
    que este proyecto ya pagó dos veces — D53 contando contención por
    subcadena, y el minimizador disparando dentro de «trabajo».
    """
    import ast
    assert list(inspect.signature(S.Supresiones.suprime).parameters) == [
        "self", "ancla_id"]
    clase = next(n for n in ast.parse(inspect.getsource(S)).body
                 if isinstance(n, ast.ClassDef) and n.name == "Supresiones")
    for fn in [n for n in ast.walk(clase) if isinstance(n, ast.FunctionDef)]:
        params = [a.arg for a in fn.args.args]
        assert not ({"client", "cliente", "bq"} & set(params)), (fn.name, params)
    llamadas = [n.func.attr for n in ast.walk(clase)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert "query" not in llamadas, (
        "la clase consulta por su cuenta: el conjunto dejaría de estar "
        "congelado y el rótulo podría describir otra lista que el filtro")


def test_la_huella_y_el_filtro_leen_la_misma_tupla():
    c = ClienteFalso(["aaa", "bbb"])
    sup = S.cargar(c, "p", "d", "run")
    esperada = S.Supresiones(("aaa", "bbb"), "run", sup.leido_en).huella
    assert sup.huella == esperada
    assert all(sup.suprime(a) for a in sup.anclas)


# ------------------------------------------------------------- rotación

def test_la_rotacion_separa_lo_que_entro_de_lo_que_salio():
    a = S.Supresiones(("aaa", "bbb", "ccc"), "r", "t")
    b = S.Supresiones(("aaa", "bbb", "zzz"), "r", "t")
    r = S.rotacion(a, b)
    assert (r.entraron, r.salieron, r.estables) == (1, 1, 2)
    assert r.tasa == pytest.approx(1 / 3)


def test_la_primera_corrida_tiene_rotacion_completa():
    r = S.rotacion(None, S.Supresiones(("aaa", "bbb"), "r", "t"))
    assert (r.entraron, r.salieron, r.estables) == (2, 0, 0)
    assert r.tasa == 1.0


def test_la_rotacion_de_un_conjunto_sin_cambios_es_cero():
    a = S.Supresiones(("aaa", "bbb"), "r", "t")
    assert S.rotacion(a, a).tasa == 0.0


# -------------------------------------------------------- bitácora en BQ

def test_la_bitacora_guarda_el_contenido_y_no_solo_el_total():
    nombres = {f["name"] for f in B.BITACORA_SCHEMA}
    assert {"entraron", "salieron", "estables", "tasa_rotacion"} <= nombres, (
        "con solo n_anclas no se puede distinguir 'se agregaron 3' de 'se "
        "agregaron 5 y se levantaron 2'")
    assert all(f["name"] in B.BITACORA_DESCRIPCIONES for f in B.BITACORA_SCHEMA)


def test_la_descripcion_de_la_tasa_dice_para_que_sirve():
    """Es la métrica que dice cuándo parar de parchar y arreglar de raíz; si
    no lo dice la columna, se lee como un porcentaje más."""
    d = B.BITACORA_DESCRIPCIONES["tasa_rotacion"]
    assert "ARREGLAR DE RAIZ" in d or "ARREGLAR DE RAÍZ" in d


def test_el_alcance_es_obligatorio_en_la_revision():
    campo = next(f for f in B.REVISION_SCHEMA if f["name"] == "alcance")
    assert campo["mode"] == "REQUIRED", (
        "si fuera opcional, una fila sin alcance se filtraría o no según cómo "
        "esté escrito el WHERE, y las dos lecturas se verían razonables")
    d = B.DESCRIPCIONES_REVISION_ALCANCE if hasattr(
        B, "DESCRIPCIONES_REVISION_ALCANCE") else B.REVISION_DESCRIPCIONES["alcance"]
    assert "SOLO 'aparicion'" in d


# ------------------------- la huella en la identidad de la fila del índice

def _clave(**kw):
    from segunlaia.scoring.indice_bq import Clave
    from segunlaia.scoring.formula import vis_f2
    base = dict(run_id="r", matcher_version="m", formula=vis_f2(),
                dimension="visibilidad", brand_id="b", category_id="c",
                confianza="90")
    return Clave(**{**base, **kw})


def test_una_supresion_cambia_la_identidad_de_la_fila():
    """El defecto que esto cierra: dos filas con el mismo `dimension_id` y
    distinto número, porque una se calculó antes de una tanda de revisión y
    la otra después. Cuarto caso de la misma familia en el proyecto."""
    sin = _clave()
    con = _clave(supresiones=S.Supresiones(("aaa",), "r", "t"))
    assert con.dimension_id != sin.dimension_id
    assert con.supresiones_version == "sup-1+" + S.Supresiones(
        ("aaa",), "r", "t").huella


def test_el_conjunto_VACIO_no_cambia_la_identidad():
    """Una fila calculada sin supresiones y una calculada antes de que
    existieran son el MISMO número con el MISMO insumo.

    Meter el rótulo del conjunto vacío en el hash cambiaría la identidad de
    las 3.416 filas ya escritas en `dimension_marca` sin que ningún número se
    hubiera movido, y el MERGE las duplicaría en vez de encontrarlas.
    """
    assert _clave(supresiones=S.vacio("r")).dimension_id == _clave().dimension_id


def test_el_rotulo_viaja_igual_aunque_el_conjunto_este_vacio():
    """Para poder leer «se calculó con cero supresiones» sin recalcularlo, y
    distinguirlo de «se calculó antes de la feature» (NULL)."""
    assert _clave(supresiones=S.vacio("r")).supresiones_version == "sup-0+" \
        + S.vacio("r").huella
    assert _clave().supresiones_version is None


def test_dos_conjuntos_distintos_dan_identidades_distintas():
    a = _clave(supresiones=S.Supresiones(("aaa", "bbb"), "r", "t"))
    b = _clave(supresiones=S.Supresiones(("aaa", "ccc"), "r", "t"))
    assert a.dimension_id != b.dimension_id


def test_la_columna_esta_en_el_schema_y_en_la_fila():
    from segunlaia.scoring import indice_bq as I
    nombres = {f["name"] for f in I.COMPARABLE_SCHEMA}
    assert "supresiones_version" in nombres
    campo = next(f for f in I.COMPARABLE_SCHEMA
                 if f["name"] == "supresiones_version")
    assert campo["mode"] == "NULLABLE", (
        "las 3.416 filas anteriores a la feature no tienen valor y NULL es "
        "justamente lo que las distingue de un conjunto vacío")
    fila = _clave(supresiones=S.vacio("r")).columnas()
    assert fila["supresiones_version"] == S.vacio("r").version


def test_la_descripcion_avisa_que_alias_y_par_no_estan_aca():
    """Filtrar por ellas además de por esta columna descontaría dos veces la
    misma corrección, y el número saldría de menos sin que nada fallara."""
    from segunlaia.scoring import indice_bq as I
    d = I.DESCRIPCIONES_COMPARABLE["supresiones_version"] if hasattr(
        I, "DESCRIPCIONES_COMPARABLE") else None
    if d is None:
        import re
        fuente = open(I.__file__).read()
        m = re.search(r'"supresiones_version":\n(.*?)\n    "calculado_at"',
                      fuente, re.S)
        d = m.group(1)
    assert "'alias' y 'par' NO están acá" in d or "NO están acá" in d
    assert "descontaría dos veces" in d


# ---------------------------------------------- la migración de la columna

class TablaFalsa:
    def __init__(self, campos):
        from google.cloud import bigquery
        self.schema = [bigquery.SchemaField.from_api_repr(f) for f in campos]
        self.actualizada = False


class ClienteSchema:
    def __init__(self, campos):
        self.tabla = TablaFalsa(campos)
        self.updates = 0

    def get_table(self, ref):
        return self.tabla

    def update_table(self, tabla, campos):
        self.updates += 1
        self.tabla = tabla


def _campos_vivos(sin=("supresiones_version",)):
    from segunlaia.scoring import indice_bq as I
    return [f for f in I.schema_comparable() if f["name"] not in sin]


def test_la_migracion_agrega_solo_la_columna_que_falta():
    from segunlaia.scoring import indice_bq as I
    c = ClienteSchema(_campos_vivos())
    agregados = I.migrar_schema(c, "p", "d", dry_run=True)
    assert agregados == ["supresiones_version"]
    assert c.updates == 0, "dry_run no puede mandar nada"


def test_la_migracion_aplicada_manda_una_sola_vez():
    from segunlaia.scoring import indice_bq as I
    c = ClienteSchema(_campos_vivos())
    I.migrar_schema(c, "p", "d", dry_run=False)
    assert c.updates == 1


def test_la_migracion_NO_PASA_si_borraria_una_columna():
    """La guarda es lo que distingue esto de un `ALTER TABLE` suelto: un
    schema que perdió una columna no se manda, se denuncia."""
    from segunlaia.scoring import indice_bq as I
    vivos = I.schema_comparable() + [
        {"name": "columna_vieja", "type": "STRING", "mode": "NULLABLE",
         "description": "una que la tabla tiene y el contrato ya no"}]
    c = ClienteSchema(vivos)
    with pytest.raises(ValueError, match="BORRARÍA"):
        I.migrar_schema(c, "p", "d", dry_run=True)
    assert c.updates == 0


def test_la_migracion_NO_PASA_si_cambia_un_tipo():
    from segunlaia.scoring import indice_bq as I
    vivos = [{**f, "type": "INT64"} if f["name"] == "formula_version" else f
             for f in _campos_vivos()]
    c = ClienteSchema(vivos)
    with pytest.raises(ValueError, match="cambia de tipo"):
        I.migrar_schema(c, "p", "d", dry_run=True)


def test_la_deriva_NULLABLE_vs_REQUIRED_se_reporta_y_no_bloquea(capsys):
    """El antecedente de `percentil_en_categoria`: entró con ALTER TABLE y
    quedó NULLABLE donde el contrato la declara REQUIRED. BigQuery no deja
    apretarla después, así que tratarla como error haría imposible toda
    migración futura. Se reporta."""
    from segunlaia.scoring import indice_bq as I
    vivos = [{**f, "mode": "NULLABLE"} if f["name"] == "formula_version" else f
             for f in _campos_vivos()]
    c = ClienteSchema(vivos)
    agregados = I.migrar_schema(c, "p", "d", dry_run=True)
    assert agregados == ["supresiones_version"]
    assert "deriva" in capsys.readouterr().out


# ------------------- el conjunto se acota a la corrida que se calcula
#
# **El defecto en espejo.** Dejamos el conjunto vacío fuera del hash para que
# el rótulo no se moviera sin que se moviera la cifra; y al mismo tiempo
# `vigentes_sql` leía TODAS las corridas, con lo que una supresión de la
# corrida B movía la `supresiones_version` de la corrida A sin tocar su
# número — `ancla_id` lleva `run_id` adentro, así que un ancla de B nunca
# matchea una mención de A. Mismo modo de falla, lado opuesto, mismo módulo.

def test_el_sql_acota_el_conjunto_a_la_corrida():
    sql = S.vigentes_sql("p", "d")
    assert "@run_id" in sql, (
        "sin filtrar por corrida, una supresión de otra corrida cambia esta "
        "supresiones_version sin cambiar ninguna cifra de esta corrida")


def test_cargar_pasa_la_corrida_como_parametro():
    """No alcanza con que el SQL lo mencione: hay que mandarlo."""
    visto = {}

    class Cliente:
        def query(self, sql, job_config=None):
            visto["sql"] = sql
            visto["params"] = {p.name: p.value
                               for p in (job_config.query_parameters
                                         if job_config else [])}
            return type("J", (), {"result": lambda _s: []})()

    S.cargar(Cliente(), "p", "d", "corrida-A")
    assert visto["params"].get("run_id") == "corrida-A", visto["params"]


def test_una_supresion_de_OTRA_corrida_no_mueve_la_huella_de_esta():
    """**La propiedad.** Es la que hoy no se cumple.

    Se simula a nivel de conjunto: lo que el SQL devuelva para la corrida A
    tiene que ser lo mismo haya o no supresiones de la corrida B.
    """
    solo_a = S.Supresiones(("ancla-de-A-1", "ancla-de-A-2"), "corrida-A", "t")

    class ClienteQueFiltra:
        """Honra el filtro: devuelve solo las anclas de la corrida pedida."""
        TABLA = {"corrida-A": ["ancla-de-A-1", "ancla-de-A-2"],
                 "corrida-B": ["ancla-de-B-1"]}

        def query(self, sql, job_config=None):
            params = {p.name: p.value for p in (job_config.query_parameters
                                                if job_config else [])}
            run = params.get("run_id")
            filas = ([{"ancla_id": a} for a in self.TABLA.get(run, [])]
                     if run else
                     [{"ancla_id": a} for v in self.TABLA.values() for a in v])
            return type("J", (), {"result": lambda _s: sorted(
                filas, key=lambda f: f["ancla_id"])})()

    sup = S.cargar(ClienteQueFiltra(), "p", "d", "corrida-A")
    assert sup.anclas == solo_a.anclas, (
        f"el conjunto de la corrida A trajo {sup.anclas}: una supresión de B "
        f"se coló y le mueve la huella a A")
    assert sup.huella == solo_a.huella
