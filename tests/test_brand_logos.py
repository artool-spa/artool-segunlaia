"""Integridad del manifiesto de identidad visual (data/brand_logos.yaml).

La regla que ordena este dominio es que un logo equivocado es peor que ningún
logo: el panel dibuja un monograma cuando no hay archivo, y un hueco declarado
se ve bien. Por eso los tests son de cobertura y de procedencia, no de "cuántos
logos conseguimos": `confianza: ninguna` es un resultado legítimo y ninguno de
estos tests presiona para bajar su número.

Sin dependencias fuera de pyyaml + stdlib a propósito: la validación de imagen
se hace leyendo la firma del archivo y la cabecera IHDR, para que el test corra
en el venv del proyecto sin Pillow.
"""
import struct
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).parent.parent
MANIFIESTO = RAIZ / "data" / "brand_logos.yaml"
MARCAS = RAIZ / "data" / "brands.alpha.yaml"
CONFIANZAS = {"alta", "media", "estimada", "ninguna"}
# Los niveles que muestran imagen. `estimada` es la mejor apuesta SIN verificar:
# el panel la dibuja marcada, y por eso cada una debe declarar su `motivo`.
CON_IMAGEN = {"alta", "media", "estimada"}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(scope="module")
def manifiesto():
    return yaml.safe_load(MANIFIESTO.read_text(encoding="utf-8"))["logos"]


@pytest.fixture(scope="module")
def marcas():
    return yaml.safe_load(MARCAS.read_text(encoding="utf-8"))["brands"]


def _png_dims(ruta: Path):
    """(ancho, alto) leyendo la cabecera IHDR, o None si no es un PNG válido."""
    datos = ruta.read_bytes()
    if len(datos) < 24 or not datos.startswith(PNG_MAGIC):
        return None
    # tras la firma: longitud (4) + tipo de chunk (4) debe ser IHDR
    if datos[12:16] != b"IHDR":
        return None
    ancho, alto = struct.unpack(">II", datos[16:24])
    return ancho, alto


# --- cobertura: ni una marca de más, ni una de menos -------------------------

def test_manifiesto_cubre_exactamente_el_universo_alpha(manifiesto, marcas):
    del_manifiesto = [r["brand_id"] for r in manifiesto]
    del_universo = [m["brand_id"] for m in marcas]

    faltan = set(del_universo) - set(del_manifiesto)
    sobran = set(del_manifiesto) - set(del_universo)
    assert not faltan, f"marcas del universo ausentes del manifiesto: {sorted(faltan)}"
    assert not sobran, f"brand_id en el manifiesto que no existe en el universo: {sorted(sobran)}"


def test_ningun_brand_id_repetido(manifiesto):
    vistos, repetidos = set(), set()
    for r in manifiesto:
        if r["brand_id"] in vistos:
            repetidos.add(r["brand_id"])
        vistos.add(r["brand_id"])
    assert not repetidos, f"brand_id repetidos en el manifiesto: {sorted(repetidos)}"


def test_el_manifiesto_no_tiene_un_dominio_propio_de_la_marca(manifiesto):
    """El sitio de cada marca vive en sus fuentes oficiales (C16), y solo ahí.
    Un `dominio` en el manifiesto de logos sería una segunda verdad que se
    separa de la primera (pasó: 41 marcas con un dominio de logo que no estaba
    entre sus oficiales). De dónde salió el archivo lo dice `fuente`."""
    con_dominio = sorted(r["brand_id"] for r in manifiesto if "dominio" in r)
    assert not con_dominio, (
        f"{len(con_dominio)} marcas declaran `dominio` en el manifiesto de logos "
        f"(declarar el sitio en sus fuentes oficiales): {con_dominio[:10]}")


def test_el_ensamblador_no_vuelve_a_escribir_el_dominio():
    texto = (RAIZ / "scripts" / "logos" / "assemble.py").read_text(encoding="utf-8")
    assert '"dominio":' not in texto, (
        "scripts/logos/assemble.py escribe `dominio` en el manifiesto; el sitio "
        "de la marca vive en sus fuentes oficiales (C16)")


def test_toda_marca_declara_una_confianza_valida(manifiesto):
    malas = [(r["brand_id"], r.get("confianza")) for r in manifiesto
             if r.get("confianza") not in CONFIANZAS]
    assert not malas, f"confianza ausente o fuera de {sorted(CONFIANZAS)}: {malas}"


def test_toda_marca_declara_su_procedencia(manifiesto):
    """Incluidas las no resueltas: el motivo es parte del entregable."""
    sin_fuente = [r["brand_id"] for r in manifiesto if not (r.get("fuente") or "").strip()]
    assert not sin_fuente, f"registros sin campo 'fuente': {sin_fuente}"


# --- los resueltos tienen un archivo real ------------------------------------

def test_resueltos_tienen_archivo_existente_y_es_png_valido(manifiesto):
    sin_archivo, no_existen, no_png, degenerados = [], [], [], []
    for r in manifiesto:
        if r.get("confianza") == "ninguna":
            continue
        rel = r.get("archivo")
        if not rel:
            sin_archivo.append(r["brand_id"])
            continue
        ruta = RAIZ / rel
        if not ruta.is_file():
            no_existen.append(rel)
            continue
        dims = _png_dims(ruta)
        if dims is None:
            no_png.append(rel)
        elif dims[0] < 16 or dims[1] < 16:
            degenerados.append((rel, dims))

    assert not sin_archivo, f"confianza distinta de 'ninguna' pero sin archivo: {sin_archivo}"
    assert not no_existen, f"archivo declarado que no existe en disco: {no_existen}"
    assert not no_png, f"archivo que no es un PNG válido: {no_png}"
    assert not degenerados, f"imagen degenerada (placeholder 1x1 o similar): {degenerados}"


def test_toda_estimada_declara_por_que_es_estimacion(manifiesto):
    """Sin `nota`, quien venga a confirmar tiene que rehacer el trabajo para
    saber qué se dudaba. Es el campo que hace honesta a la estimación.

    La llave es `nota` y no `motivo`: es la que ya usa el archivo y la que el
    panel lee, y no vale romper lo que funciona por alinear una palabra.
    """
    sin_nota = [r["brand_id"] for r in manifiesto
                if r.get("confianza") == "estimada" and not (r.get("nota") or "").strip()]
    assert not sin_nota, f"registros 'estimada' sin campo 'nota': {sin_nota}"


def test_no_resueltos_no_declaran_archivo(manifiesto):
    """Un hueco es un hueco: nada de rutas colgando que el panel intente cargar."""
    colgando = [r["brand_id"] for r in manifiesto
                if r.get("confianza") == "ninguna" and r.get("archivo")]
    assert not colgando, f"confianza 'ninguna' pero con archivo declarado: {colgando}"


def test_todo_archivo_en_assets_esta_referenciado(manifiesto):
    """Sin huérfanos: cada PNG en assets/logos pertenece a una marca del manifiesto."""
    referenciados = {r["archivo"] for r in manifiesto if r.get("archivo")}
    en_disco = {f"assets/logos/{p.name}" for p in (RAIZ / "assets" / "logos").glob("*.png")}
    # `{id}.oscuro.png` es la versión para fondo oscuro de un archivo referenciado: no es huérfano.
    huerfanos = {a for a in en_disco - referenciados
                 if not (a.endswith(".oscuro.png") and a.replace(".oscuro.png", ".png") in referenciados)}
    assert not huerfanos, f"archivos en assets/logos sin marca que los referencie: {sorted(huerfanos)}"


# --- compartir un archivo entre marcas exige mismo grupo y declaración --------

def test_archivo_compartido_solo_entre_marcas_del_mismo_grupo_y_declarado(manifiesto, marcas):
    grupo_de = {m["brand_id"]: (m.get("grupo") or None) for m in marcas}
    por_archivo = {}
    for r in manifiesto:
        if r.get("archivo"):
            por_archivo.setdefault(r["archivo"], []).append(r)

    infracciones = []
    for archivo, registros in por_archivo.items():
        if len(registros) < 2:
            continue
        grupos = {grupo_de.get(r["brand_id"]) for r in registros}
        ids = sorted(r["brand_id"] for r in registros)
        if len(grupos) != 1 or None in grupos:
            infracciones.append((archivo, ids, "no comparten un mismo 'grupo'", sorted(map(str, grupos))))
            continue
        sin_declarar = [r["brand_id"] for r in registros
                        if "compart" not in (r.get("nota") or "").lower()]
        if sin_declarar:
            infracciones.append((archivo, ids, "comparten grupo pero no lo declaran en 'nota'", sin_declarar))

    assert not infracciones, f"archivos compartidos indebidamente: {infracciones}"


# --- papel fijado a mano ------------------------------------------------------

def test_el_fondo_fijado_es_claro_u_oscuro_y_tiene_archivo(manifiesto):
    """`fondo` gana sobre la medida del panel (`tinta_de_logo`): un valor mal
    escrito o una fila sin archivo no pueden quedar en el manifiesto."""
    malos = [(r["brand_id"], r["fondo"], r.get("archivo")) for r in manifiesto
             if "fondo" in r and (r["fondo"] not in ("claro", "oscuro")
                                  or not r.get("archivo"))]
    assert not malos, f"`fondo` inválido o sin archivo: {malos}"


# --- el id de Michelob Ultra ---------------------------------------------------

def test_michelob_ultra_tiene_su_id_y_su_logo(manifiesto, marcas):
    """El id histórico `brahma-chile` no vuelve al catálogo, y `michelob-ultra-chile`
    conserva su logo (claro y oscuro) bajo el nombre que lo busca el panel."""
    ids_marcas = {m["brand_id"] for m in marcas}
    assert "brahma-chile" not in ids_marcas, "«Brahma» es otra marca; el id es michelob-ultra-chile"
    assert "michelob-ultra-chile" in ids_marcas

    filas = [r for r in manifiesto if r["brand_id"] == "michelob-ultra-chile"]
    assert len(filas) == 1
    assert filas[0]["confianza"] in CON_IMAGEN
    assert filas[0]["archivo"] == "assets/logos/michelob-ultra-chile.png"
    for nombre in ("michelob-ultra-chile.png", "michelob-ultra-chile.oscuro.png"):
        assert _png_dims(RAIZ / "assets" / "logos" / nombre) is not None, nombre
    assert not list((RAIZ / "assets" / "logos").glob("brahma-chile*"))

    import json
    fondos = json.loads((RAIZ / "segunlaia/api/panel/fondo_de_logo.json").read_text(encoding="utf-8"))
    fondos = {**fondos["activos"], **fondos["fijados"]}
    assert "michelob-ultra-chile.png" in fondos
    assert not [k for k in fondos if k.startswith("brahma-chile")]
