"""Tests de `scripts/guarda_fugas.py` — la guarda contra fugas de estrato.

El test que más importa de este archivo es `test_una_lista_de_nombres_no_pasa`:
si la guarda se convirtiera en una lista de nombres prohibidos, ese test se pone
en rojo. Es la propiedad central —la guarda verifica comportamiento, no nombres—
y tiene que estar amarrada a un test, no a un comentario.
"""
from __future__ import annotations

import csv
import random
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from guarda_fugas import (  # noqa: E402
    FUGA,
    LIMPIA,
    SOSPECHA,
    ErrorDeEntrada,
    dictaminar,
    evaluar,
    filas_en_grupos_puros,
    main,
    medir,
)

# Los ocho estratos reales del set de polaridad, con sus tamaños reales.
ESTRATOS = (
    ["polaridad_pendiente"] * 24
    + ["polaridad_negativo"] * 24
    + ["polaridad_positivo"] * 24
    + ["polaridad_neutral"] * 24
    + ["polaridad_mixto"] * 24
    + ["precision_ajena"] * 20
    + ["precision_propia"] * 20
    + ["recall"] * 20
)


def _base(estratos=ESTRATOS):
    """Filas con identidad única y los estratos que les corresponden."""
    filas = [{"ancla_id": f"id{i:04d}"} for i in range(len(estratos))]
    estrato_por_id = {f["ancla_id"]: e for f, e in zip(filas, estratos)}
    return filas, estrato_por_id


def _medir(filas, estrato_por_id, **kw):
    kw.setdefault("permutaciones", 400)
    ms = medir(filas, estrato_por_id, "ancla_id", **kw)
    dictaminar(ms)
    return {m.columna: m for m in ms}


def _por_columna(filas, estrato_por_id, columna):
    return _medir(filas, estrato_por_id)[columna]


# --------------------------------------------------------------------------- #
# El estadístico de pureza
# --------------------------------------------------------------------------- #


def test_un_valor_unico_no_agrupa_nada():
    # Tres grupos de una fila: ninguno agrupa, aunque los tres sean "puros".
    assert filas_en_grupos_puros([["a"], ["b"], ["c"]]) == 0


def test_cuenta_solo_los_grupos_de_un_solo_estrato():
    assert filas_en_grupos_puros([["a", "a"], ["b", "c"], ["d", "d", "d"]]) == 5


def test_la_identidad_unica_no_es_fuga_aunque_determine_el_estrato():
    # `ancla_id` identifica perfectamente la fila, y por lo tanto su estrato.
    # Sin corrección por azar parecería la peor fuga del archivo; en realidad no
    # agrupa nada, porque ordenar por ella da 180 bloques de una fila.
    filas, est = _base()
    m = _por_columna(filas, est, "ancla_id")
    assert m.filas_agrupadas == 0
    assert m.veredicto == LIMPIA


# --------------------------------------------------------------------------- #
# Fugas
# --------------------------------------------------------------------------- #


def test_fuga_de_nombre_inocente_con_un_valor_por_estrato():
    """El caso real: un peso de reponderación, un valor por estrato.

    Nada en el nombre `peso_relativo` lo delata. Lo que lo delata es que toma
    exactamente tantos valores como estratos y que cada uno cae en uno solo.
    """
    filas, est = _base()
    pesos = {e: round(13.7 + i * 4.3, 2) for i, e in enumerate(dict.fromkeys(ESTRATOS))}
    for f in filas:
        f["peso_relativo"] = str(pesos[est[f["ancla_id"]]])

    m = _por_columna(filas, est, "peso_relativo")
    assert m.valores == 8
    assert m.filas_agrupadas == 180
    assert m.fraccion == 1.0
    assert m.veredicto == FUGA


def test_fuga_con_pocos_valores_y_particion_limpia():
    """Cuatro valores, cuatro bloques puros: pocas categorías no es inocencia.

    Mata al mutante que descarta las columnas de baja cardinalidad por suponer
    que "pocos valores" implica "no agrupa".
    """
    estratos = ["a"] * 10 + ["b"] * 10 + ["c"] * 10 + ["d"] * 10
    filas, est = _base(estratos)
    for f in filas:
        f["lote"] = f"L{est[f['ancla_id']]}"

    m = _por_columna(filas, est, "lote")
    assert m.valores == 4
    assert m.filas_agrupadas == 40
    assert m.veredicto == FUGA


def test_fuga_parcial_que_agrupa_la_mitad_del_archivo():
    """La mitad del archivo en bloques puros ya es una fuga, no un residuo."""
    filas, est = _base()
    for i, f in enumerate(filas):
        e = est[f["ancla_id"]]
        # Las cinco franjas de polaridad quedan delatadas; el resto es ruido único.
        f["banda"] = e if e.startswith("polaridad_") else f"libre{i}"

    m = _por_columna(filas, est, "banda")
    assert m.filas_agrupadas == 120
    assert m.fraccion > 0.5
    assert m.veredicto == FUGA


def test_fuga_por_presencia_que_la_pureza_sola_no_ve():
    """`senal_riesgo`: texto libre casi todo único, pero su presencia excluye estratos.

    Sobre el archivo real la pureza le da z=3.8 —por debajo del umbral— y la
    información z=19.4. Si la guarda tuviera solo el estadístico de pureza,
    daría por limpia a una de las tres fugas que nació para atajar.
    """
    filas, est = _base()
    for i, f in enumerate(filas):
        e = est[f["ancla_id"]]
        # Solo las filas de recall traen señal, y cada una con su texto propio.
        f["senal"] = f"alias riesgoso n{i}" if e == "recall" else ""

    m = _por_columna(filas, est, "senal")
    assert m.filas_agrupadas < 10, "la pureza casi no la ve: ese es el punto"
    assert m.info_z > 6.0
    assert m.veredicto == SOSPECHA


# --------------------------------------------------------------------------- #
# Residuo aceptable
# --------------------------------------------------------------------------- #


def _con_residuo():
    """Columna tipo `marca`: casi todo único, con unos pocos pares dentro de un estrato."""
    filas, est = _base()
    pares = [f for f in filas if est[f["ancla_id"]] == "recall"][:12]
    repetidos = {f["ancla_id"]: f"MarcaRep{i // 2}" for i, f in enumerate(pares)}
    for i, f in enumerate(filas):
        f["marca"] = repetidos.get(f["ancla_id"], f"Marca{i}")
    return filas, est


def test_el_residuo_estructural_no_es_una_fuga():
    filas, est = _con_residuo()
    m = _por_columna(filas, est, "marca")
    assert m.filas_agrupadas == 12
    assert m.fraccion < 0.2
    assert m.veredicto == SOSPECHA, "está sobre el azar, pero no reconstruye nada"


def test_el_ruido_dentro_del_azar_queda_limpio():
    """Una columna correlacionada con nada no debe pedir acuse de recibo."""
    filas, est = _base()
    rnd = random.Random(99)
    for f in filas:
        f["categoria"] = f"cat{rnd.randrange(40)}"
    m = _por_columna(filas, est, "categoria")
    assert m.veredicto == LIMPIA


# --------------------------------------------------------------------------- #
# EL test central: la guarda no mira nombres
# --------------------------------------------------------------------------- #


def test_una_lista_de_nombres_no_pasa():
    """Mismos datos, nombres opacos: los veredictos no cambian.

    Un mutante que reemplace la medición por una lista de nombres prohibidos
    —`motivo_muestra`, `senal_riesgo`, `menciones_que_representa`— pone este
    test en rojo por los dos lados a la vez:

      - `c1` filtra el estrato y no está en ninguna lista imaginable.
      - `motivo_muestra` está en todas las listas y aquí es ruido inofensivo.
    """
    filas, est = _base()
    pesos = {e: str(round(7.1 + i, 2)) for i, e in enumerate(dict.fromkeys(ESTRATOS))}
    rnd = random.Random(7)
    for i, f in enumerate(filas):
        f["c1"] = pesos[est[f["ancla_id"]]]          # fuga con nombre opaco
        f["motivo_muestra"] = f"x{rnd.randrange(40)}"  # nombre culpable, contenido inocuo
        f["senal_riesgo"] = f"s{i}"                    # nombre culpable, todo único

    ms = _medir(filas, est)
    assert ms["c1"].veredicto == FUGA
    assert ms["motivo_muestra"].veredicto == LIMPIA
    assert ms["senal_riesgo"].veredicto == LIMPIA


def test_renombrar_las_columnas_no_cambia_ningun_veredicto():
    """Invariante de la propiedad anterior, sobre un archivo completo."""
    filas, est = _con_residuo()
    pesos = {e: str(i) for i, e in enumerate(dict.fromkeys(ESTRATOS))}
    for f in filas:
        f["menciones_que_representa"] = pesos[est[f["ancla_id"]]]

    original = {m.columna: m.veredicto for m in _medir(filas, est).values()}

    mapa = {c: ("ancla_id" if c == "ancla_id" else f"col_{i}") for i, c in enumerate(filas[0])}
    renombradas = [{mapa[c]: v for c, v in f.items()} for f in filas]
    nuevo = {m.columna: m.veredicto for m in _medir(renombradas, est).values()}

    assert [nuevo[mapa[c]] for c in original] == list(original.values())


# --------------------------------------------------------------------------- #
# Acuses de residuo
# --------------------------------------------------------------------------- #


def _acuse(columna, filas_agrupadas, motivo="Correlación estructural del muestreo de recall, no explotable."):
    return {"columna": columna, "filas_agrupadas": filas_agrupadas, "motivo": motivo}


def test_un_acuse_exacto_deja_pasar_el_residuo():
    filas, est = _con_residuo()
    ms = list(_medir(filas, est).values())
    codigo, problemas = evaluar(ms, [_acuse("marca", 12)])
    assert codigo == 0
    assert problemas == []


def test_sin_acuse_el_residuo_no_pasa_en_silencio():
    filas, est = _con_residuo()
    codigo, problemas = evaluar(list(_medir(filas, est).values()), [])
    assert codigo == 2
    assert any("sin acusar" in p for p in problemas)


def test_un_acuse_con_el_numero_viejo_vuelve_a_fallar():
    """La deriva rompe el acuse: es una medición, no un nombre."""
    filas, est = _con_residuo()
    codigo, problemas = evaluar(list(_medir(filas, est).values()), [_acuse("marca", 27)])
    assert codigo == 2
    assert any("desactualizado" in p for p in problemas)


def test_no_se_puede_acusar_una_fuga():
    """El techo: lo que reconstruye la partición no se tolera, se saca."""
    filas, est = _base()
    pesos = {e: str(i) for i, e in enumerate(dict.fromkeys(ESTRATOS))}
    for f in filas:
        f["peso"] = pesos[est[f["ancla_id"]]]

    codigo, problemas = evaluar(list(_medir(filas, est).values()), [_acuse("peso", 180)])
    assert codigo == 1
    assert any("inadmisible" in p for p in problemas)


def test_un_acuse_que_ya_no_aplica_es_un_error_y_no_un_silencio():
    """Así no crece sola la lista: las entradas muertas se caen."""
    filas, est = _con_residuo()
    ms = list(_medir(filas, est).values())
    codigo, problemas = evaluar(ms, [_acuse("marca", 12), _acuse("ancla_id", 0)])
    assert codigo == 2
    assert any("caduco" in p and "ancla_id" in p for p in problemas)


def test_un_acuse_sobre_una_columna_inexistente_es_un_error():
    filas, est = _con_residuo()
    ms = list(_medir(filas, est).values())
    codigo, problemas = evaluar(ms, [_acuse("marca", 12), _acuse("fantasma", 3)])
    assert codigo == 2
    assert any("caduco" in p and "fantasma" in p for p in problemas)


def test_un_acuse_sin_motivo_sustantivo_se_rechaza():
    filas, est = _con_residuo()
    ms = list(_medir(filas, est).values())
    codigo, problemas = evaluar(ms, [_acuse("marca", 12, motivo="ok")])
    assert codigo == 2
    assert any("no explica" in p for p in problemas)


def test_un_acuse_sin_numero_se_rechaza():
    filas, est = _con_residuo()
    ms = list(_medir(filas, est).values())
    codigo, problemas = evaluar(ms, [{"columna": "marca", "motivo": "x" * 40}])
    assert codigo == 2
    assert any("no trae `filas_agrupadas`" in p for p in problemas)


# --------------------------------------------------------------------------- #
# Errores de uso
# --------------------------------------------------------------------------- #


def test_archivos_que_no_se_cruzan_son_un_error_y_no_un_veredicto_limpio():
    filas, est = _base()
    for f in filas:
        f["x"] = "1"
    est.pop(filas[0]["ancla_id"])
    with pytest.raises(ErrorDeEntrada, match="no se cruzan"):
        medir(filas, est, "ancla_id", permutaciones=0)


def test_un_solo_estrato_es_un_error():
    filas, est = _base(["unico"] * 20)
    for f in filas:
        f["x"] = "1"
    with pytest.raises(ErrorDeEntrada, match="un solo estrato"):
        medir(filas, est, "ancla_id", permutaciones=0)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _escribir(ruta, filas):
    with ruta.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)


def _cli_fixture(tmp_path, con_fuga):
    filas, est = _con_residuo()
    if con_fuga:
        pesos = {e: str(i) for i, e in enumerate(dict.fromkeys(ESTRATOS))}
        for f in filas:
            f["menciones_que_representa"] = pesos[est[f["ancla_id"]]]
    ciego = tmp_path / "ciego.csv"
    estratos = tmp_path / "estratos.csv"
    _escribir(ciego, filas)
    _escribir(estratos, [{"ancla_id": k, "motivo_muestra": v} for k, v in est.items()])
    return ciego, estratos


def _args(ciego, estratos, *extra):
    return [str(ciego), str(estratos), "--identidad", "ancla_id", "--permutaciones", "300", *extra]


def test_cli_sale_distinto_de_cero_ante_una_fuga(tmp_path, capsys):
    ciego, estratos = _cli_fixture(tmp_path, con_fuga=True)
    codigo = main(_args(ciego, estratos))
    assert codigo != 0
    assert codigo == 1
    assert "FUGA" in capsys.readouterr().out


def test_cli_sale_cero_con_el_residuo_acusado(tmp_path, capsys):
    ciego, estratos = _cli_fixture(tmp_path, con_fuga=False)
    acuses = tmp_path / "acuses.toml"
    acuses.write_text(
        '[[residuo]]\ncolumna = "marca"\nfilas_agrupadas = 12\n'
        'motivo = "Correlación estructural del muestreo de recall, no explotable."\n',
        encoding="utf-8",
    )
    codigo = main(_args(ciego, estratos, "--acuses", str(acuses)))
    assert codigo == 0
    assert "Sin fugas" in capsys.readouterr().out


def test_cli_json_sirve_para_un_if(tmp_path, capsys):
    import json

    ciego, estratos = _cli_fixture(tmp_path, con_fuga=True)
    codigo = main(_args(ciego, estratos, "--json"))
    datos = json.loads(capsys.readouterr().out)
    assert datos["codigo"] == codigo == 1
    fugas = [c for c in datos["columnas"] if c["veredicto"] == FUGA]
    assert [c["columna"] for c in fugas] == ["menciones_que_representa"]


def test_cli_archivo_ilegible_no_se_confunde_con_limpio(tmp_path, capsys):
    ciego, estratos = _cli_fixture(tmp_path, con_fuga=False)
    assert main(_args(ciego, estratos, "--columna-estrato", "no_existe")) == 3


def test_el_script_es_ejecutable_desde_la_linea_de_comandos(tmp_path):
    ciego, estratos = _cli_fixture(tmp_path, con_fuga=True)
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "guarda_fugas.py"), *_args(ciego, estratos)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 1
    assert "FUGA" in r.stdout


# --------------------------------------------------------------------------- #
# Los archivos reales
# --------------------------------------------------------------------------- #

CIEGO_REAL = ROOT / "entregables" / "polaridad-180-etiquetar-ciega.csv"
TRAZA_REAL = ROOT / "entregables" / "polaridad-180-trazabilidad.csv"

# Medido a mano sobre el set de 180 y reproducido por esta guarda. Las cuatro
# columnas delatoras ya no están en el archivo ciego (viven en el de
# trazabilidad), así que aquí se reconstruye el archivo tal como scoring lo
# generó antes de partirlo, que es donde la tabla tiene sentido.
TABLA_ESPERADA = {
    "ancla_id": (180, 0),
    "marca": (122, 27),
    "aparece_como": (139, 31),
    "categoria": (49, 6),
    "superficie": (6, 0),
    "reactivo_id": (3, 0),
    "truncado": (2, 0),
    "menciones_que_representa": (8, 180),
}

faltan_los_reales = pytest.mark.skipif(
    not (CIEGO_REAL.exists() and TRAZA_REAL.exists()),
    reason=(
        "los CSV de las 180 respuestas etiquetadas (`entregables/`) no se publican"
    ),
)


def _reales():
    ciego = list(csv.DictReader(CIEGO_REAL.open(encoding="utf-8-sig")))
    traza = {r["ancla_id"]: r for r in csv.DictReader(TRAZA_REAL.open(encoding="utf-8-sig"))}
    est = {k: v["motivo_muestra"] for k, v in traza.items()}
    return ciego, traza, est






