"""El front EJECUTADO, no solo leído.

`test_front.py` lee el texto del JS: sirve para prohibir —que no haya
vocabulario de evolución, que no haya cifras escritas a mano— pero **no
puede decir si una función corre**. Un `grep` de `function
tarjetaDeCategoria` pasa igual con el cuerpo roto, y `node --check` solo
comprueba que el archivo parsea.

Acá se monta un DOM mínimo, se carga `app.js` **tal cual se sirve** y se
ejecutan las funciones que arman la pantalla contra un payload con la forma
real, generado por el store de ejemplo.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` no se puede
ejecutar nada, y un `skip` silencioso se lee igual que un verde. El salto
dice por qué, y `PANEL_FRONT_EJECUTADO=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from segunlaia.api.panel import vistas
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import (
    APERTURA_DE_DOS_REACTIVOS,
    DATOS,
    RESPUESTAS_POR_MARCA,
    RESPUESTAS_POR_SUPERFICIE,
    SUPERFICIE_DE_DOS_REACTIVOS,
)

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "front_arnes.mjs"
EXIGIR = os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir"


def _ficha_con_puntos() -> dict:
    """Atributos de una marca con 12 respuestas: Solidez la destacan 8; Precio lo critican 5 y lo destacan 2
    (más una respuesta con los dos signos, que no es un punto)."""
    from segunlaia.api.panel import cualitativa as cual
    from tests.api.panel import test_cualitativa_ruta as R

    plats = ("chatgpt", "gemini", "claude")
    resp = [R._r(f"u{k}", plats[k % 3], "2.2", fuente=(k != 0)) for k in range(12)]   # u0, sin fuente citada
    items = [R._i(f"u{k}", plats[k % 3], "2.2", "atributo", tema="solidez", signo="+",
                  cita=f"solidez de u{k}") for k in range(8)]
    items += [R._i(f"u{k}", plats[k % 3], "2.2", "atributo", tema="precio", signo="-",
                   cita=f"precio caro en u{k}") for k in range(5)]
    items += [R._i(f"u{k}", plats[k % 3], "2.2", "atributo", tema="precio", signo="+",
                   cita=f"precio bueno en u{k}") for k in (5, 6)]
    items += [R._i(f"u{k}", plats[k % 3], "2.2", "atributo", tema="cobertura", signo="+",
                   cita=f"cobertura de u{k}") for k in range(6, 11)]   # 5 respuestas: menos que Precio (7), más neto
    items += [R._i("u11", "claude", "2.2", "atributo", tema="precio", signo="+", cita="mixta"),
              R._i("u11", "claude", "2.2", "atributo", tema="precio", signo="-", cita="mixta", orden=1)]
    return cual.ficha_para_pantalla(resp, items, [], False)


def _zona_cualitativa_bajo_umbral() -> dict:
    """Lo que arma el servidor para una marca en la que ningún atributo ni
    defecto llega a la mitad de las respuestas: una cuenta de la organización y un
    invitado."""
    from segunlaia.api.panel import cualitativa as cual
    from tests.api.panel import test_cualitativa_ruta as R

    resp = R._universo(10)
    items = [R._i("u0", "chatgpt", "2.2", "atributo", tema="solidez", signo="+"),
             R._i("u1", "gemini", "2.2", "atributo", tema="precio", signo="-"),
             R._i("u2", "chatgpt", "5.1", "ficha", campo="fundacion", valor="1893")]
    resp.append(R._r("u2", "chatgpt", "5.1"))
    out = {quien: cual.ficha_para_pantalla(resp, items, [], artool)
           for quien, artool in (("artool", True), ("invitado", False))}
    # Una fortaleza que sostienen 6 de las 10 respuestas y un defecto bajo el
    # umbral: las dos columnas tienen filas (la de defectos, de relleno).
    con_filas = [R._i(f"u{k}", "chatgpt" if k % 2 else "gemini", "2.2", "atributo",
                      tema="solidez", signo="+") for k in range(6)]
    out["con_filas"] = cual.ficha_para_pantalla(resp, con_filas + items[1:], [], False)
    # Solo fortalezas: la columna de defectos no tiene ningún tema.
    out["sin_defectos"] = cual.ficha_para_pantalla(resp, items[:1] + items[2:], [], False)
    # Dos columnas vacías con textos distintos: la pantalla pinta lo que dice
    # el servidor en cada una (no un texto propio ni el de la otra columna).
    vacia = cual.ficha_para_pantalla(resp, items[2:], [], False)
    vacia["publica"]["atributos_y_defectos_vacios"] = {
        "fortalezas": "texto del servidor para fortalezas",
        "defectos": "texto del servidor para defectos"}
    out["sin_atributos"] = vacia
    # Episodios con las tres atribuciones que emite `consolidar._atribucion`,
    # producidas por el consolidador real (no escritas a mano): una de la
    # marca, una de una empresa del grupo y una sin sujeto que se pueda situar.
    r31 = [R._r(f"e{k}", "chatgpt" if k % 2 else "gemini", "3.1") for k in range(3)]
    eps = [R._i("e0", "chatgpt", "3.1", "episodio", valor="Multa directa", tema="regulatorio",
                organismo="SERNAC", anio=2021, sujeto="marca"),
           R._i("e1", "gemini", "3.1", "episodio", valor="Multa del grupo", tema="regulatorio",
                organismo="CMF", anio=2022, sujeto="grupo", sujeto_nombre="Holding Ejemplo"),
           R._i("e2", "chatgpt", "3.1", "episodio", valor="Multa sin precisar", tema="regulatorio",
                organismo="SII", anio=2023, sujeto="grupo", sujeto_nombre="Otra Empresa")]
    out["con_episodios"] = cual.ficha_para_pantalla(r31, eps, ["Holding Ejemplo"], True)
    # Decisiones del administrador (C23): el primer episodio «no corresponde»,
    # el tercero y el único defecto ocultos. Para Artool y para un invitado.
    decisiones = {"episodio|SERNAC|2021|": {"atribucion_marcada": "no_corresponde"},
                  "episodio|SII|2023|": {"oculto": True},
                  "atributo|precio||-": {"oculto": True}}
    # El que «no corresponde» lo dicen dos IA: sin la regla, iría primero.
    otra = [R._r("e3", "gemini", "3.1")]
    eps2 = eps + [R._i("e3", "gemini", "3.1", "episodio", valor="Multa directa", tema="regulatorio",
                       organismo="SERNAC", anio=2021, sujeto="marca")]
    for quien, artool in (("con_decisiones", True), ("con_decisiones_invitado", False)):
        out[quien] = cual.ficha_para_pantalla(r31 + otra + resp, eps2 + items, ["Holding Ejemplo"],
                                              artool, decisiones)
    return out


def _conviene_con_preguntas() -> dict:
    """«¿Conviene?» como lo arma el servidor, con la pregunta exacta de cada
    mirada (la misma fuente que `test_cualitativa_conviene_panel`)."""
    from segunlaia.api.panel import cualitativa as cual
    from tests.api.panel import test_cualitativa_conviene_panel as C

    return cual.ficha_para_pantalla(
        C.RESPUESTAS, C.ITEMS, [], False, preguntas=C.PREGUNTAS)["publica"]


def _payload() -> dict:
    """El mismo payload que arma el servidor, no uno inventado a mano."""
    store = PanelStoreEstatico(DATOS)
    marcas = []
    for f in store.ranking():
        fila = vistas.fila_de_ranking(f)
        fila["logo"] = {
            "brand_id": f["brand_id"], "archivo": None, "nivel": "ninguna",
            "provisorio": False, "motivo": None,
            "iniciales": f["nombre"][:2].upper(), "color": "#1f4e79",
        }
        marcas.append(fila)
    # La superficie de la ficha, con la apertura del corpus REAL: un
    # reactivo. La rama de dos reactivos —separador entre pastillas y chip de
    # concentración— se dibuja aparte, con la forma declarada en
    # `datos_panel`, porque D1 ya no puede llegar a ella.
    sup = vistas.superficie(
        DATOS["superficies"]["mutual"][2], DATOS["apertura"]["mutual"]
    )
    sup_dos_reactivos = vistas.superficie(
        SUPERFICIE_DE_DOS_REACTIVOS, APERTURA_DE_DOS_REACTIVOS
    )
    def _logo(f):
        return {
            "brand_id": f["brand_id"], "archivo": None, "nivel": "ninguna",
            "provisorio": False, "motivo": None,
            "iniciales": f["nombre"][:2].upper(), "color": "#1f4e79",
        }

    def _tarjeta(filas):
        """Una tarjeta como la arma el SERVIDOR, con los logos puestos.

        Pasa por `vistas.tarjeta_de_categoria` igual que `/api/grilla`: lo
        que se ejercita es el payload real, no un diccionario a mano."""
        t = vistas.tarjeta_de_categoria(
            sorted(filas, key=lambda f: (-(f["puntaje"] or 0), f["nombre"])))
        for m in t["lista"]:
            m["logo"] = _logo(m)
        return t

    def _sintetica(cid, puestos, umbral=5.0):
        """Una categoría con la forma de empates que se quiere mirar.

        `puestos` es la lista de `posicion_categoria` en orden de
        puntaje. `empatada_con` se DERIVA de ahí en vez de escribirse a
        mano: un `empatada_con` asimétrico haría pasar un test con el podio
        mal armado, que es exactamente el modo de falla silencioso de esta
        pantalla.
        """
        n = len(puestos)
        ids = [f"{cid}-{i}" for i in range(n)]
        filas = []
        for i, (bid, puesto) in enumerate(zip(ids, puestos)):
            filas.append({
                "calculado_at": None,
                "brand_id": bid, "nombre": f"Marca {cid} {i + 1}",
                "category_id": cid, "categoria_marcas": n,
                "dimension": "visibilidad", "dimensiones_del_indice": 7,
                "puntaje": 90.0 - i, "presencia": 80.0, "prominencia": 70.0,
                "posicion_categoria": puesto,
                "empatada_con": [o for o, q in zip(ids, puestos)
                                 if q == puesto and o != bid],
                "umbral_empate_categoria": umbral,
                "percentil_en_categoria": round(100 * (n - i - 1) / n, 1),
                "respuestas": RESPUESTAS_POR_MARCA, "sensibilidad_pesos": 1.0,
                "sensibilidad_alta": False,
            })
        return filas

    return {
        "cualitativa": _zona_cualitativa_bajo_umbral(),
        "puntos": _ficha_con_puntos(),
        "conviene": _conviene_con_preguntas(),
        "marcas": marcas,
        # Las cinco formas de podio que hay que poder mirar, cada una con su
        # trampa. Las dos primeras salen del fixture compartido; las otras
        # tres son sintéticas porque el fixture no tiene categorías de esa
        # forma, y la forma es justamente lo que se mira.
        "tarjetas": {
            # 1º, 2º y 3º distintos: el podio se llena sin ninguna decisión.
            "normal": _tarjeta(store.ranking("mutuales-seguridad")),
            # Dos marcas comparten el puesto 1 → las DOS arriba, una abajo.
            "cabezaEmpatada": _tarjeta(store.ranking("chica")),
            # Una banda de tres en el 3er puesto: el podio la partiría, así
            # que el tercer casillero no lleva logo.
            "podioCortado": _tarjeta(_sintetica("cortada", [1, 2, 3, 3, 3])),
            # La banda arranca en el SEGUNDO y tampoco cabe: el ícono tiene
            # que llevarse los dos casilleros, no solo el tercero. Si se
            # quedara con el tercero, el segundo seguiría afirmando «esta es
            # la segunda» de una marca indistinguible de las del ícono.
            "cortadaDesdeElSegundo": _tarjeta(_sintetica("desde2", [1, 2, 2, 2])),
            # Una categoría larga: el dorso tiene que traerlas todas.
            "grande": _tarjeta(_sintetica("grande", list(range(1, 19)))),
        },
        # Los cuatro estados del encabezado de corrida, para mirar la
        # degradación: el dato completo, el dato ausente de dos maneras
        # distintas, y el campo que no viene.
        "corridas": {
            "completa": {
                "run_id": "corrida-de-prueba",
                "calculado_at": "2026-09-19T14:32:00+00:00",
                "texto": "corrida corrida-de-prueba · calculada el 19 de "
                         "septiembre de 2026 a las 11:32",
            },
            "sinTexto": {"run_id": None, "calculado_at": None, "texto": None},
            "nula": None,
            "ausente": {},
        },
        "superficie": sup,
        "superficieDeDosReactivos": sup_dos_reactivos,
        "marcaDeSuperficie": {"brand_id": "mutual"},
        # Las fuentes pasan por `vistas.fuente`, igual que en el servidor:
        # lo que se ejercita es el payload real, no un diccionario a mano.
        "fuentes": [
            vistas.fuente(f)
            for f in store.respuestas_de_celda("mutual", "gemini", "mutuales-seguridad")[0]["fuentes"]
        ],
    }


@pytest.fixture(scope="module")
def render() -> dict:
    if shutil.which("node") is None:
        motivo = "no hay `node` para ejecutar el front; solo se pudo leer el JS"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    # Directorio propio por corrida (ver test_origenes.py): un nombre fijo en TMPDIR lo
    # compartían los workers de xdist y los otros checkouts de la máquina.
    with tempfile.TemporaryDirectory(prefix="panel_front_payload_") as d:
        tmp = Path(d) / "payload.json"
        tmp.write_text(json.dumps(_payload(), ensure_ascii=False), encoding="utf-8")
        r = subprocess.run(
            ["node", str(ARNES), str(tmp)], cwd=RAIZ, capture_output=True, text=True
        )
    assert r.returncode == 0, (
        "El front no llegó a ejecutarse:\n" + (r.stderr or "")[-2000:]
    )
    return json.loads(r.stdout)


# ── Que corra, para empezar ───────────────────────────────────────────────


def test_el_front_se_ejecuta_sin_reventar(render: dict) -> None:
    """Lo mínimo que ningún test de texto podía comprobar.

    Si `app.js` tuviera un error de ejecución —una función que no existe,
    una propiedad de `undefined`— todos los tests que leen el archivo
    seguirían verdes y la pantalla quedaría en blanco.
    """
    assert set(render) >= {"filaNormal", "filaCero", "logos", "superficie"}


def test_el_encabezado_de_corrida_pinta_el_texto_del_servidor(render: dict) -> None:
    assert render["corrida"]["completa"]["texto"] == (
        "corrida corrida-de-prueba · calculada el 19 de septiembre de 2026 "
        "a las 11:32"
    ), render["corrida"]["completa"]
    assert render["corrida"]["completa"]["oculto"] is False


@pytest.mark.parametrize("caso", ["sinTexto", "nula", "ausente"])
def test_sin_dato_de_corrida_el_encabezado_se_va_sin_dejar_hueco(
    render: dict, caso: str
) -> None:
    """Tres formas de no tener el dato: el campo vacío, el objeto nulo y el
    objeto sin campos. En las tres el encabezado se oculta en vez de dejar
    un guión suelto, un `undefined` o el texto viejo.
    """
    v = render["corrida"][caso]
    assert v["oculto"] is True, (
        f"sin dato de corrida el encabezado quedó a la vista: {v!r}")
    for basura in ("undefined", "null", "NaN", "—"):
        assert basura not in v["texto"], (
            f"el encabezado degradado imprimió {basura!r}: {v!r}")


# ── El cero medido, en la pantalla ────────────────────────────────────────


def test_el_cero_medido_se_dibuja_con_su_denominador(render: dict) -> None:
    """Un cero y un hueco no pueden terminar en la misma celda vacía."""
    assert render["filaCero"]["ceroMarcado"] > 0, (
        "La fila de una marca en cero no lleva la clase que la distingue."
    )
    # El denominador sale del dato, no de un literal: ya pasó de 36 a 18
    # cuando el corpus pasó a un reactivo.
    assert f"0 de {RESPUESTAS_POR_MARCA}" in render["filaCero"]["texto"], (
        f"El cero salió sin su denominador: {render['filaCero']['texto']!r}"
    )
    assert any(f"ninguna de las {RESPUESTAS_POR_MARCA}" in t
               for t in render["filaCero"]["titulos"]), (
        "Falta la explicación de que es un cero medido y no un dato faltante."
    )


def test_una_marca_normal_no_se_dibuja_como_cero(render: dict) -> None:
    """La contraparte: si todo saliera marcado, la marca no diría nada."""
    assert "0 de 36" not in render["filaNormal"]["texto"]


def test_la_fila_muestra_el_puesto_con_el_tamano_de_la_categoria(render: dict) -> None:
    """«1º» solo no dice nada; «1º de 3» sí."""
    assert "de las 3 mencionadas" in render["filaNormal"]["texto"]


def test_la_fila_muestra_el_percentil_junto_a_la_visibilidad(render: dict) -> None:
    """El percentil NUNCA se muestra sin la visibilidad absoluta al lado:
    ser primero no dice casi nada sobre cuánto te nombran.

    Y se muestra deletreado: `pct 83,3` era una abreviatura de una palabra
    que además no se explica sola. Lo que se afirma acá es que en la fila
    están **las dos** cifras, cada una legible — no que estén escritas de
    una manera concreta.
    """
    t = render["filaNormal"]["texto"]
    assert "/100" in t, f"falta la visibilidad absoluta: {t!r}"
    assert "le gana al" in t, f"falta el percentil deletreado: {t!r}"
    assert "pct" not in t, (
        f"el percentil sigue abreviado, que es lo que no se entendía: {t!r}")


def test_el_percentil_de_la_fila_lo_escribe_el_servidor(render: dict) -> None:
    """El texto que se dibuja es LITERALMENTE el que derivó `vistas`.

    Si el front volviera a componerlo —`pct ${num(...)}`—, este test se
    pone rojo aunque la pantalla se vea igual: la propiedad que se cuida es
    dónde vive la frase, no cómo se ve.
    """
    fila = next(f for f in PanelStoreEstatico(DATOS).ranking()
                if f["brand_id"] == "achs")
    esperado = vistas.percentil(fila)["texto"]
    assert esperado and esperado in render["filaNormal"]["texto"], (
        f"la fila no dibuja el texto del servidor ({esperado!r}): "
        f"{render['filaNormal']['texto']!r}")


# ── El logo y su marca de provisorio ──────────────────────────────────────


def test_sin_archivo_se_dibuja_el_monograma(render: dict) -> None:
    sin = render["logos"]["sinLogo"]
    assert sin["hijo"] == "div", "Sin archivo tiene que salir un monograma, no un <img>"
    assert sin["texto"] == "MS"


def test_con_archivo_se_dibuja_la_imagen(render: dict) -> None:
    assert render["logos"]["conLogo"]["hijo"] == "img"


def test_el_logo_sin_confirmar_lleva_la_clase_y_el_motivo(render: dict) -> None:
    p = render["logos"]["provisorio"]
    assert "provisorio" in p["clase"]
    assert "isotipo en vez del logotipo" in p["title"]
    assert "sin confirmar" in p["title"].lower()


def test_un_logo_confirmado_no_lleva_la_marca(render: dict) -> None:
    assert "provisorio" not in render["logos"]["conLogo"]["clase"]


# ── Las pastillas de presencia ────────────────────────────────────────────


def test_hay_UNA_PASTILLA_POR_RESPUESTA_de_la_celda(render: dict) -> None:
    """Cuántas pastillas hay sale del DATO, no de un número en el front.

    Eran seis con el corpus de dos reactivos y son tres con el de uno. El
    front dibujaba `s.respuestas` pastillas, así que esto pasó solo; lo que
    este test fija es que siga saliendo de ahí, porque la presencia toma
    pocos valores y por eso no se dibuja como barra continua.
    """
    assert render["superficie"]["pastillas"] == RESPUESTAS_POR_SUPERFICIE == 3


def test_las_pastillas_llenas_son_las_apariciones(render: dict) -> None:
    """La celda del ejemplo está a un tercio: 1 de 3."""
    assert render["superficie"]["llenas"] == 1
    assert f"1 de {RESPUESTAS_POR_SUPERFICIE}" in render["superficie"]["texto"]


def test_con_UN_reactivo_no_hay_separador_ni_chip_de_concentracion(
    render: dict
) -> None:
    """**Lo que el corpus nuevo apaga, y que no es una regresión.**

    El separador deja ver que un 3 de 6 puede ser «3 y 0». Con un solo
    reactivo no hay dos grupos que separar ni otra pregunta en la que no
    aparecer, así que las dos señales desaparecen — y el `title` por
    reactivo sigue estando, que es lo que un `porR.length === 2` escrito en
    el front se habría llevado puesto al caer a la rama de abajo.
    """
    s = render["superficie"]
    assert s["separadores"] == 0
    assert "concentrada en una pregunta" not in s["texto"]
    assert "pregunta 1.1" in s["texto"]
    assert "1.3" not in s["texto"], (
        "1.3 volvió al drill-down: alimenta D2 Confiabilidad, no D1.")
    assert any("Pregunta 1.1" in x for x in s["titulos"]), (
        "Se perdió el `title` por reactivo de cada pastilla: es lo que se "
        "cae si el front vuelve a decidir la rama con un `=== 2`.")


def test_con_DOS_reactivos_vuelven_el_separador_y_el_chip(render: dict) -> None:
    """La MISMA función, con una superficie de dos reactivos.

    La rama que D1 ya no alcanza tiene que seguir dibujándose, porque la
    próxima dimensión que el panel sirva puede declarar dos reactivos. Si se
    perdiera, el único síntoma sería que la aclaración deja de salir — que
    no se parece a un error.
    """
    s = render["superficieDeDosReactivos"]
    assert s["pastillas"] == 6
    assert s["llenas"] == 3
    assert s["separadores"] == 1
    assert "concentrada en una pregunta" in s["texto"]
    # El id 1.3 (Confianza) se ve como 1.2: el front pinta el número visible.
    assert "1.1" in s["texto"] and "1.2" in s["texto"] and "1.3" not in s["texto"]
    assert any("no duda" in x for x in s["titulos"]), (
        "Falta la explicación de que el modelo es consistente y lo que cambia "
        "es la pregunta."
    )





def test_el_peso_de_juicio_se_ve_distinto(render: dict) -> None:
    """El peso de `google_ai_mode` no sale de una medición."""
    sup = vistas.superficie(
        DATOS["superficies"]["mutual"][1], DATOS["apertura"]["mutual"]
    )
    assert sup["peso_es_juicio"] is True
    # «decidido» se leía como *confirmado*, o sea lo contrario de lo que el
    # campo dice. La etiqueta nueva nombra las dos cosas: de dónde sale ese
    # número y de dónde NO.
    assert "no medido" in sup["peso_texto"], sup["peso_texto"]
    assert "a criterio" in sup["peso_texto"], sup["peso_texto"]
    assert "decidido" not in sup["peso_texto"], (
        "«decidido» se lee como «confirmado»: dice lo contrario de que ese "
        "peso no se midió")
    # y en pantalla, sobre la superficie del arnés, el peso NO es de juicio
    assert "no medido" not in render["superficie"]["texto"], (
        "si todos los pesos salieran marcados, la marca no distinguiría nada")


# ── Las fuentes citadas, EJECUTADAS ───────────────────────────────────────
#
# Acá no alcanza con leer el JS. Con el defecto puesto y sin él, `app.js`
# tiene un `el("a", …)`: lo que cambia es si ese `<a>` se construye para una
# fuente sin resolver y a dónde apunta su `href`. Eso solo se ve corriendo
# la función.


def test_una_fuente_que_no_requeria_resolucion_sale_como_enlace(render) -> None:
    f = render["fuentes"][0]
    assert f["esEnlace"] is True
    assert f["href"] == "https://x.cl/nota"
    # Sin etiqueta: es el 84 % de las fuentes, y marcarlas sería marcar
    # como novedad el caso normal.
    assert f["etiqueta"] is None
    # Y su título es un título de verdad, así que se muestra como tal.
    assert f["esDominio"] is False


def test_una_fuente_resuelta_enlaza_al_DESTINO(render) -> None:
    f = render["fuentes"][1]
    assert f["esEnlace"] is True
    assert f["href"] == "https://es.wikipedia.org/wiki/Mutual"
    assert f["resolucion"] == "resuelta"
    # Su `title` era `wikipedia.org`, o sea un dominio: la etiqueta usa el
    # dominio REAL, que es más preciso, y se dibuja como dominio.
    assert f["texto"].startswith("es.wikipedia.org")
    assert f["esDominio"] is True


def test_una_fuente_SIN_RESOLVER_no_se_dibuja_como_enlace(render) -> None:
    """El corazón del arreglo del lado de la pantalla.

    Ofrecer el redirector caducado sería un enlace roto con cara de enlace
    bueno: el usuario hace clic y aterriza en un error, sin forma de saber
    que el problema no era la fuente.
    """
    f = render["fuentes"][2]
    assert f["esEnlace"] is False, (
        "una fuente sin resolver se está dibujando como enlace")
    assert f["href"] is None
    assert f["resolucion"] == "pendiente"
    assert f["etiqueta"], "no se declara que el enlace no se pudo resolver"


def test_la_fuente_sin_resolver_NO_DESAPARECE_de_la_lista(render) -> None:
    """Que el modelo la haya citado es un hecho, se pueda abrir o no.
    Esconderla sería cambiar un enlace roto por un dato borrado."""
    assert len(render["fuentes"]) == 3
    assert render["fuentes"][2]["texto"].startswith("perdida.cl")


def test_ningun_enlace_del_front_apunta_a_un_redirector(render) -> None:
    """La propiedad entera, sobre lo que efectivamente se dibujó."""
    hrefs = [f["href"] for f in render["fuentes"] if f["href"]]
    assert hrefs, "no se dibujó ningún enlace: el test no probaría nada"
    assert not [h for h in hrefs
                if "vertexaisearch" in h or "redirect" in h]


# ── El papel del tile, ejecutado ──────────────────────────────────────────
#
# Leer el JS no alcanza: con el defecto puesto y sin él el archivo tiene un
# `classList.add`. Lo que importa es en qué nodo termina la clase.


def test_el_papel_oscuro_va_en_la_IMAGEN_y_no_en_la_caja(render: dict) -> None:
    """La clase tiene que caer en `img.logo`, que es el rectángulo que el
    activo transparente deja ver. Puesta en la caja, el fondo quedaría por
    detrás del borde y la imagen seguiría con su papel claro encima."""
    o = render["logos"]["enOscuro"]
    assert "en-oscuro" in o["claseImg"], o
    assert "logo" in o["claseImg"], o
    assert "en-oscuro" not in o["claseCaja"], (
        f"el papel oscuro quedó en la caja y no en la imagen: {o['claseCaja']!r}")


def test_un_activo_de_papel_claro_no_lleva_la_clase(render: dict) -> None:
    """El control: si la clase se pusiera siempre, no distinguiría nada y
    los 288 activos de tinta oscura se irían al papel oscuro."""
    assert "en-oscuro" not in render["logos"]["enClaro"]["claseImg"]


def test_sin_dato_de_fondo_el_tile_se_queda_en_papel_claro(render: dict) -> None:
    """Un payload sin `fondo` —el de antes de esta tanda, o un activo que
    nadie midió— no puede dejar el tile en un estado nuevo."""
    assert "en-oscuro" not in render["logos"]["sinFondo"]["claseImg"]


def test_papel_oscuro_y_sin_confirmar_conviven_en_el_mismo_tile(render: dict) -> None:
    """Son dos propiedades independientes: sobre qué se lee el activo, y si
    la marca está confirmada. Perder una al ganar la otra sería perder
    información, no decoración."""
    p = render["logos"]["oscuroProvisorio"]
    assert "en-oscuro" in p["claseImg"], p
    assert "provisorio" in p["claseCaja"], p
    assert "isotipo" in p["title"], p


def test_el_monograma_nunca_recibe_el_papel_oscuro(render: dict) -> None:
    """El monograma trae su propio color de fondo y sus iniciales blancas:
    pisarle el fondo lo volvería ilegible. Aunque el payload traiga
    `fondo: "oscuro"`, sin archivo no hay imagen que pintar."""
    m = render["logos"]["monogramaConFondoOscuro"]
    assert m["hijo"] == "div", m
    assert "monograma" in m["claseHijo"], m
    assert "en-oscuro" not in m["claseHijo"], m


def test_la_zona_cualitativa_pone_la_ficha_sobre_el_separador_y_el_invitado_la_ve(render: dict) -> None:
    z = render["cualitativa"]
    titulos = lambda zona: [s["titulo"] or ("SEPARADOR" if s["separador"] else None) for s in zona]
    assert titulos(z["artool"]) == ["Lo que dicen las IA", "Atributos y defectos", "Ficha según las IA",
                                    "SEPARADOR", "Episodios y sanciones", "Quejas recurrentes"]
    assert titulos(z["invitado"]) == ["Lo que dicen las IA", "Atributos y defectos", "Ficha según las IA"]


def _filas_de_puntos(seccion: dict) -> dict:
    return {f["tema"]: f for f in seccion["puntosPorFila"]}


def test_bajo_el_umbral_las_columnas_se_completan_y_se_dibujan_sus_filas(render: dict) -> None:
    for quien in ("artool", "invitado"):
        atributos = next(s for s in render["cualitativa"][quien] if s["titulo"] == "Atributos y defectos")
        assert atributos["temas"] == 2, "una fila por tema"
        assert atributos["vacios"] == []
        # Un defecto (rojo, a la izquierda) y una fortaleza (verde, a la derecha), un punto cada una.
        filas = _filas_de_puntos(atributos)
        assert {t: (f["menos"], f["mas"]) for t, f in filas.items()} == {"Solidez": (0, 1), "Precio": (1, 0)}
        assert all(f["paradasDeTab"] == 1 for f in filas.values()), "una sola parada de Tab por fila"


def test_una_columna_sin_ningun_tema_lo_dice_en_vez_de_quedar_en_blanco(render: dict) -> None:
    atributos = next(s for s in render["cualitativa"]["sin_defectos"] if s["titulo"] == "Atributos y defectos")
    assert atributos["temas"] == 1
    assert atributos["vacios"] == ["Las IA no coinciden en ninguno."]
    assert [(f["menos"], f["mas"]) for f in atributos["puntosPorFila"]] == [(0, 1)]


def test_una_fortaleza_sobre_el_umbral_se_dibuja_junto_al_defecto_de_relleno(render: dict) -> None:
    atributos = next(s for s in render["cualitativa"]["con_filas"] if s["titulo"] == "Atributos y defectos")
    assert atributos["temas"] == 2 and atributos["vacios"] == []
    filas = _filas_de_puntos(atributos)
    assert (filas["Solidez"]["menos"], filas["Solidez"]["mas"]) == (0, 6)    # seis respuestas, seis puntos verdes
    assert (filas["Precio"]["menos"], filas["Precio"]["mas"]) == (1, 0)      # el defecto de relleno


def test_las_filas_van_por_total_de_respuestas_y_no_por_el_neto(render: dict) -> None:
    p = render["puntos"]
    # Solidez 8 > Precio 7 > Cobertura 5 respuestas, aunque por neto Cobertura (5) superaría a Precio (3)
    assert p["temasEnOrden"] == ["Solidez", "Precio", "Cobertura"]
    assert p["cabeceras"] == "− DefectosFortalezas +"
    assert p["rotuloDeLaFila"] == "Precio: 5 lo critican y 2 lo destacan"


def test_cada_lado_muestra_el_numero_de_sus_puntos_y_la_bajada_es_la_del_servidor(render: dict) -> None:
    z = next(s for s in render["cualitativa"]["con_filas"] if s["titulo"] == "Atributos y defectos")
    assert z["bajada"].startswith("Lo que la IA destaca y critica de la marca.")
    filas = _filas_de_puntos(z)
    assert filas["Solidez"]["numeros"] == ["0", "6"]      # rojos, verdes: el número cuenta los puntos
    assert filas["Precio"]["numeros"] == ["1", "0"]


def test_el_clic_en_un_punto_cambia_la_cita_a_la_de_esa_respuesta_sea_roja_o_verde(render: dict) -> None:
    p = render["puntos"]
    # Estado inicial: ningún punto elegido y sin cita debajo (la bajada pide hacer clic).
    assert p["inicial"] == "" and p["ranuraOcultaAlInicio"] is True
    assert p["pulsadosAlInicio"] == 0
    assert p["recuadrosDeIndicacion"] == 1 and p["instruccionAlInicio"] is True
    assert p["instruccionTexto"] == "Elige un punto para ver lo que dijo esa respuesta"
    assert p["paradasAlInicio"] == [1, 1, 1], "cada fila es alcanzable con Tab desde el principio"
    assert "Lo critica" in p["trasClicRojo"] and "Precio" in p["trasClicRojo"] and "precio caro en u" in p["trasClicRojo"]
    assert p["pulsadosTrasRojo"] == 1, "un solo punto elegido a la vez"
    assert p["ranuraOcultaTrasClic"] is False and p["instruccionTrasClic"] is False, "con un punto elegido sobra la indicación"
    assert "Lo destaca" in p["trasClicVerde"] and "precio bueno en u" in p["trasClicVerde"]
    assert "mixta" not in p["trasClicRojo"] + p["trasClicVerde"], "la respuesta con los dos signos no es un punto"


def test_los_puntos_se_recorren_con_teclado_con_una_sola_parada_de_tab_por_fila(render: dict) -> None:
    p = render["puntos"]
    assert p["total"] == 7                       # 5 rojos + 2 verdes (la mixta no cuenta)
    assert p["paradas"] == 1
    assert p["paradaTrasClic"] == 5              # tras pulsar el primer verde, la parada de Tab es ese punto
    assert p["flechaConsumida"] is True          # las flechas no deben desplazar la página
    assert (p["der1"], p["der2"]) == (1, 2)      # ArrowRight avanza de a uno, de izquierda a derecha
    assert p["fin"] == 6 and p["mas_alla_del_fin"] == 6       # End y el tope derecho
    assert p["inicio"] == 0 and p["mas_alla_del_inicio"] == 0  # Home y el tope izquierdo
    assert p["paradasAlFinal"] == 1
    assert p["otraTeclaNoSeConsume"] is True
    assert p["etiquetas"][0] == "Precio: lo critica ChatGPT, sin fuente citada"      # u0
    assert p["etiquetas"][1] == "Precio: lo critica ChatGPT, con fuente citada"      # u3


def test_cada_columna_vacia_pinta_el_texto_que_manda_el_servidor(render: dict) -> None:
    atributos = next(s for s in render["cualitativa"]["sin_atributos"] if s["titulo"] == "Atributos y defectos")
    assert atributos["temas"] == 0
    assert atributos["vacios"] == ["texto del servidor para fortalezas",
                                   "texto del servidor para defectos"]


def test_cada_atribucion_de_un_episodio_se_pinta_con_su_etiqueta_y_ninguna_cruda(render: dict) -> None:
    """Los tres valores que emite el consolidador, pintados por el front.

    El payload sale de `consolidar._atribucion` y no de un literal: si el
    servidor dice `del_grupo` y la tabla del front espera otra clave, la
    celda mostraría el valor crudo."""
    eps = next(s for s in render["cualitativa"]["con_episodios"] if s["titulo"] == "Episodios y sanciones")
    assert eps["atribuciones"] == {"Multa directa": "Directa", "Multa del grupo": "Del grupo",
                                   "Multa sin precisar": "Sin precisar"}, eps["atribuciones"]


def test_el_consolidador_no_emite_mas_atribuciones_que_las_tres_que_el_front_etiqueta() -> None:
    """Si `_atribucion` gana un valor, este test obliga a darle etiqueta en
    `seccionEpisodios` antes de que llegue a la pantalla como texto crudo."""
    import inspect
    import re as _re
    from segunlaia.cualitativa import consolidar
    emitidos = set(_re.findall(r'return "([a-z_]+)"', inspect.getsource(consolidar._atribucion)))
    assert emitidos == {"directa", "del_grupo", "indeterminada"}, emitidos


def _seccion(render: dict, zona: str, titulo: str) -> dict:
    return next(s for s in render["cualitativa"][zona] if s["titulo"] == titulo)


def test_un_episodio_que_no_corresponde_se_pinta_con_su_etiqueta_y_al_final(render: dict) -> None:
    eps = _seccion(render, "con_decisiones", "Episodios y sanciones")
    assert eps["atribuciones"] == {"Multa directa": "No corresponde",
                                   "Multa del grupo": "Del grupo"}, eps["atribuciones"]
    assert eps["orden"] == ["Multa del grupo", "Multa directa"]


def test_la_cuenta_de_artool_ve_el_aviso_de_ocultos_en_cada_seccion(render: dict) -> None:
    eps = _seccion(render, "con_decisiones", "Episodios y sanciones")
    atr = _seccion(render, "con_decisiones", "Atributos y defectos")
    assert eps["notas"] == ["1 ítem de esta sección está oculto."]
    assert atr["notas"] == ["1 ítem de esta sección está oculto."]
    quejas = _seccion(render, "con_decisiones", "Quejas recurrentes")
    assert quejas["notas"] == []


def test_un_invitado_no_ve_ningun_aviso_de_ocultos(render: dict) -> None:
    zona = render["cualitativa"]["con_decisiones_invitado"]
    assert all(s["notas"] == [] for s in zona)
    assert all(s["notas"] == [] for s in render["cualitativa"]["con_episodios"])


def test_una_barra_negativa_redondea_hacia_la_izquierda_y_queda_plana_en_el_cero(render: dict) -> None:
    neg, pos = render["esquinasDeBarra"]
    assert (neg["izquierda"], neg["ancho"], neg["radio"]) == ("30%", "20%", "4px 0 0 4px"), neg
    assert (pos["izquierda"], pos["ancho"], pos["radio"]) == ("50%", "20%", "0 4px 4px 0"), pos


def test_en_la_franja_el_rotulo_de_abajo_se_aparta_de_la_rayita_del_de_arriba(render: dict) -> None:
    """Marca en 50 y comparada en 52: la comparada sube una fila y la marca
    se ancla a la izquierda de su círculo, así la rayita de la comparada (en
    52) no cruza su texto."""
    r = render["rotulosFranja"]
    assert float(r["comparada"]["y"]) < float(r["yo"]["y"]), r
    assert r["yo"]["text-anchor"] == "end", r


# ── Las diferencias de puntaje son la resta de las cifras que se ven ──────
#
# Con «68,0» y «56,1» a la vista, «+12,0» es una resta que el lector no puede
# repetir: el servidor mandó 68,04 y 56,06 y la pantalla restó los valores
# sin redondear. La regla: se redondea a un decimal ANTES de restar, con la
# MISMA salida de formato que escribe cada cifra.


def _visible(cifra: str) -> int:
    """Las décimas de una cifra tal como se leyó en pantalla (coma decimal,
    punto de miles, signo ASCII o «−»)."""
    return round(float(cifra.replace("\u2212", "-").replace(".", "").replace(",", ".")) * 10)


def _lo_que_dice(texto: str) -> int | None:
    """Las décimas con signo que escribe una diferencia, o None si dice «igual»."""
    import re
    m = re.match(r"([+\u2212])(\d[\d.]*,\d)", texto)
    if not m:
        return None
    n = _visible(m.group(2))
    return n if m.group(1) == "+" else -n


def test_la_diferencia_del_reloj_es_la_resta_de_las_cifras_visibles(render: dict) -> None:
    for d in render["diferencias"]:
        esperado = _visible(d["cifraA"]) - _visible(d["cifraB"])
        for donde in ("promedio", "comparada"):
            texto = d[donde]
            if esperado == 0:
                assert texto.startswith("igual a"), (d, donde)
            else:
                assert _lo_que_dice(texto) == esperado, (
                    f"{d['cifraA']} y {d['cifraB']} se ven; la diferencia ({donde}) "
                    f"dice {texto!r}, la resta de lo visible es {esperado / 10}")


def test_la_frase_de_comparacion_usa_la_resta_de_las_cifras_visibles(render: dict) -> None:
    import re
    for d in render["diferencias"]:
        esperado = _visible(d["cifraA"]) - _visible(d["cifraB"])
        if esperado == 0:
            assert "mismo puntaje" in d["frase"], d
            continue
        m = re.search(r"por (\d[\d.]*,\d) pts", d["frase"])
        assert m and _visible(m.group(1)) == abs(esperado), d
        ganadora = "Analista-1" if esperado > 0 else "Analista-2"
        assert d["frase"].startswith(f"{ganadora} supera"), d


def test_el_caso_real_68_0_y_56_1_da_11_9(render: dict) -> None:
    d = next(x for x in render["diferencias"] if x["a"] == 68.04 and x["b"] == 56.06)
    assert (d["cifraA"], d["cifraB"]) == ("68,0", "56,1")
    assert d["promedio"].startswith("+11,9 pts"), d["promedio"]


def test_los_negativos_y_los_x5_se_redondean_como_la_cifra(render: dict) -> None:
    """−3,05 se ve «−3,1» (no −3,0): la resta usa esa cifra."""
    d = next(x for x in render["diferencias"] if x["a"] == -3.05 and x["b"] == 0)
    assert d["cifraA"].replace("-", "\u2212") == "\u22123,1"
    assert d["promedio"].startswith("\u22123,1 pts"), d["promedio"]


def test_un_valor_que_se_ve_0_0_no_lleva_signo(render: dict) -> None:
    por = {s["v"]: s["texto"] for s in render["signos"]}
    for v in (-0.04, -0.049, 0.04, 0.0):
        assert por[v] == "0,0", (v, por[v])
    assert por[-0.05] == "\u22120,1" and por[0.05] == "+0,1"
    assert por[-3.05] == "\u22123,1" and por[3.05] == "+3,1"


def test_en_la_tabla_de_la_arana_va_en_negrita_el_mayor_de_cada_fila(render: dict) -> None:
    """Marca, comparada y detrás: el mayor a un decimal en negrita; 50,04 y
    50,01 empatan a la vista (50,0), y con empate arriba ninguno; sin dato
    de la marca, compiten las otras dos."""
    assert render["mayorDeLaFila"] == [
        [True, False, False],
        [False, False, True],
        [False, False, False],
        [False, True, False],
    ], render["mayorDeLaFila"]


def test_el_brillo_viaja_por_el_arco_en_tramos_y_no_va_en_un_arco_corto(render: dict) -> None:
    corto, largo = render["brillo"]
    assert corto == {"v": 5, "hay": False, "tramos": 0, "puntas": 0, "conTrazo": False}, corto
    assert largo == {"v": 80, "hay": True, "tramos": 90, "puntas": 2, "conTrazo": True}, largo


def test_confiabilidad_y_recomendacion_explican_como_se_leen_con_signo(render: dict) -> None:
    conf, rec = render["ayudasConSigno"]
    assert conf["resumen"] == rec["resumen"] == "¿Cómo se lee este indicador?"
    assert conf["columnas"] == ["Posición", "Positiva", "Negativa", "Mixta", "Neutra"]
    assert rec["columnas"] == ["Posición", "Recomendada", "Desaconsejada", "Mixta", "Neutra"]
    assert conf["filas"] == rec["filas"] == 5
    # El ejemplo es una cuenta que el lector puede repetir con la tabla.
    assert "(100 + 100 \u2212 80) \u00f7 3 = 40" in conf["texto"], conf["texto"]
    assert "\u2212100: todas las respuestas te ponen en duda" in conf["texto"]
    assert ("En la primera pregunta, la etiqueta es recomendada, mixta, neutra o desaconsejada; en la segunda, "
            "a considerar, mixta, neutra o a evitar. Las mixtas valen 0 y entran al promedio; las neutras no entran: "
            "no te suben ni te bajan.") in rec["texto"], rec["texto"]
    assert "no hay mixta" not in rec["texto"] and "Acá" not in rec["texto"]
    assert "tres modelos de IA que actúan como jueces" in conf["texto"] and "tres modelos" in rec["texto"]


def test_los_oficiales_traen_totales_y_la_lista_del_grupo_ordenada(render: dict) -> None:
    o = render["oficiales"]
    assert o["totales"] == ["La marca2sitios1cuenta", "Su grupo3 marcas5sitios4cuentas"], o["totales"]
    assert o["marcas"] == [
        {"texto": "Alfa1sitio3cuentas", "vacia": False},
        {"texto": "Gama1sitio3cuentas", "vacia": False},
        {"texto": "Beta0sitios0cuentas", "vacia": True},
    ], o["marcas"]
    assert o["ceros"] == 2


def test_al_cambiar_de_mirada_el_front_cambia_la_pregunta_y_es_la_del_servidor(render: dict) -> None:
    """Ejecuta `cajaConviene` y pulsa cada botón de mirada: la pregunta en
    cursiva que se ve es exactamente la que mandó el servidor para esa mirada."""
    from tests.api.panel import test_cualitativa_conviene_panel as C

    v = render["conviene"]
    assert v["botones"] == ["Ciudadano", "Trabajo"]
    assert v["pregunta_inicial"] == f"“{C.PREGUNTAS['base'][0]}”"
    assert v["pregunta_tras_clic"] == f"“{C.PREGUNTAS['laboral'][0]}”"
    assert v["pregunta_inicial"] != v["pregunta_tras_clic"]
    assert v["oculta_sin_texto"] is True


def test_en_el_telefono_la_cita_es_una_tarjeta_con_x_que_se_cierra_con_x_o_escape_y_devuelve_el_foco(render: dict) -> None:
    m = render["puntosMovil"]
    assert m["abierta"] is True and "Lo critica" in m["textoAbierta"]
    assert m["focoEnLaTarjeta"] is True, "al abrirse, el foco pasa a la tarjeta"
    assert m["botonesCerrar"] == 1 and m["etiquetaCerrar"] == "Cerrar"
    assert "Lo destaca" in m["otroPunto"] and m["marcadosConOtro"] == 1, "otro punto con la tarjeta abierta cambia la cita"
    assert m["cerradaConX"] is True and m["marcadosTrasX"] == 0, "al cerrar, el punto queda sin selección"
    assert m["focoVuelveAlPunto"] is True
    assert m["cerradaConEscape"] is True and m["marcadosTrasEscape"] == 0
    assert m["focoVuelveTrasEscape"] is True and m["escapeConsumido"] is True
    assert m["otraTecla"] is True, "otra tecla no cierra la tarjeta"
    # Al cerrar la tarjeta no queda punto elegido: el estado vuelve a ser el inicial y la indicación reaparece.
    assert m["instruccionTrasX"] is True and m["instruccionTrasEscape"] is True
    assert m["instruccionAbierta"] is False


def test_en_escritorio_la_cita_sigue_debajo_sin_mover_el_foco_y_escape_no_la_cierra(render: dict) -> None:
    e = render["puntosEscritorio"]
    assert e["abierta"] is True and e["focoEnLaTarjeta"] is False
    assert e["cerradaConEscape"] is False and e["escapeConsumido"] is False
    assert e["marcadosTrasEscape"] == 1
