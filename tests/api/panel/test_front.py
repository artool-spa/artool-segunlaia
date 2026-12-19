"""El front: que se sirva, y que no contenga lo que no puede contener.

Un panel puede cumplir todas las reglas en el payload y romperlas en el
navegador. Estos tests miran el archivo que efectivamente se sirve.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.api.panel.datos_panel import app, cliente, store  # noqa: F401
from fastapi.testclient import TestClient

ESTATICOS = Path("segunlaia/api/panel/static")
JS = (ESTATICOS / "app.js").read_text(encoding="utf-8")
HTML = (ESTATICOS / "index.html").read_text(encoding="utf-8")
CSS = (ESTATICOS / "styles.css").read_text(encoding="utf-8")
RUBROS = (ESTATICOS / "rubros.js").read_text(encoding="utf-8")


def _js_sin_comentarios() -> str:
    """El JS sin comentarios.

    Importa: los comentarios de este front EXPLICAN las reglas y por lo
    tanto nombran justamente las palabras prohibidas («no hay flecha,
    delta ni subió N puestos»). Buscar sobre el archivo entero daría un
    falso rojo, y quitar la explicación para que el test pase sería
    exactamente al revés de lo que se quiere.
    """
    sin_bloque = re.sub(r"/\*.*?\*/", "", JS, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", sin_bloque)


CODIGO = _js_sin_comentarios()


def test_el_front_se_sirve(cliente) -> None:
    assert cliente.get("/panel").status_code == 200
    for archivo in ("app.js", "styles.css"):
        assert cliente.get(f"/static/{archivo}").status_code == 200


def test_no_se_puede_salir_del_directorio_de_estaticos(cliente) -> None:
    r = cliente.get("/static/..%2F..%2Fstore.py")
    assert r.status_code in (400, 404), "El servidor de estáticos deja salir del directorio"


@pytest.mark.parametrize(
    "palabra",
    ["delta", "tendencia", "evolución", "evolucion", "variación", "variacion",
     "subió", "bajó", "↑", "↓", "▲", "▼"],
)
def test_el_front_no_dibuja_evolucion(palabra: str) -> None:
    """Nada de evolución, flechas ni «subió N puestos».

    El puesto no sirve para comparar dos mediciones: entre dos
    configuraciones, 105 de 427 marcas cambian de puesto moviéndose menos
    que el umbral de ruido de su categoría, y 47 de ellas con menos de un
    punto. El mecanismo es cruzar la frontera de un grupo de empate, no
    moverse.
    """
    # `deltaY` del evento de la rueda (el zoom de la franja) es cuánto giró
    # la rueda, no un cambio entre mediciones: se quita solo ese uso exacto.
    codigo = CODIGO.lower().replace("e.deltay", "")
    assert palabra.lower() not in codigo, (
        f"El front usa {palabra!r}: no hay forma honesta de dibujar un cambio "
        "con estos datos."
    )


@pytest.mark.parametrize("palabra", ["score", "índice segunlaia", "indice segunlaia",
                                     "puntaje segunlaia"])
def test_el_front_no_llama_indice_ni_score_al_resultado(palabra: str) -> None:
    """Un nombre neutro invita a graficar esto como si fuera el índice
    completo, y esto cubre 1 de sus 5 dimensiones."""
    texto = (CODIGO + HTML + CSS).lower()
    assert palabra not in texto


def test_la_pantalla_no_tiene_la_franja_del_rotulo_del_indice() -> None:
    """La franja oscura «1 de las siete dimensiones del índice…» se quitó de
    todas las vistas: ni su elemento, ni la función que la pintaba, ni su
    estilo. (El campo `rotulo` del servidor puede seguir viajando.)"""
    assert 'id="rotulo"' not in HTML
    assert "pintarRotulo" not in CODIGO and "#rotulo" not in CODIGO
    assert not re.search(r"\.rotulo\b(?!-)", CSS), "quedó CSS de la franja del rótulo"


def test_el_unico_innerhtml_con_dato_del_servidor_es_el_texto_renderizado() -> None:
    """Los nombres de marca y todo lo demás se escriben con `textContent`.

    El texto de las respuestas sí va por `innerHTML`, pero lo produce
    `markdown.py`, que escapa lo que viene del modelo y emite solo las
    etiquetas de su propio subconjunto.
    """
    usos = re.findall(r"(\w+)\.innerHTML\s*=\s*([^;]+);", CODIGO)
    permitidos = {"r.html", "`Se preguntó: ${r.prompt}`", "`Se preguntó: ${r.pregunta}`"}
    for _var, valor in usos:
        assert valor.strip() in permitidos, (
            f"`innerHTML = {valor.strip()}` no está permitido: todo lo que no "
            "venga renderizado por el servidor se escribe con textContent."
        )


def test_la_presencia_se_dibuja_con_pastillas_y_no_con_una_barra() -> None:
    """Solo puede tomar 7 valores, porque cada superficie aporta exactamente
    6 respuestas. Una barra continua promete una precisión que no existe."""
    assert ".pastilla" in CSS
    assert "pastillas" in CODIGO


def test_el_monograma_usa_la_misma_caja_que_el_logo() -> None:
    """Para que una categoría entera sin logos se vea igual de terminada.
    Un cuadro vacío diría «acá falló algo», y no falló nada: `ninguna` es un
    resultado esperado del dominio de logos."""
    bloque = re.search(r"\.logo,\s*\.monograma\s*\{([^}]*)\}", CSS)
    assert bloque, "El logo y el monograma tienen que compartir la regla de caja"
    assert "width" in bloque.group(1) and "border-radius" in bloque.group(1)


def test_hay_fallback_si_la_imagen_del_logo_no_carga() -> None:
    assert "onerror" in CODIGO, (
        "Si el archivo existe en el YAML pero no carga, el navegador mostraría "
        "una imagen rota en vez del monograma."
    )


def test_la_marca_de_logo_sin_confirmar_no_depende_solo_del_color() -> None:
    """Una diferencia únicamente cromática desaparece para quien no
    distingue esos tonos, y desaparece entera en una captura en blanco y
    negro o en un PDF impreso — que es como va a circular este panel.

    Por eso la señal que manda es geométrica: borde discontinuo más esquina
    doblada.
    """
    bloque = re.search(
        r"\.caja-logo\.provisorio \.logo,\s*\.caja-logo\.provisorio \.monograma\s*\{([^}]*)\}",
        CSS,
    )
    assert bloque, "Falta la regla del logo sin confirmar"
    assert "dashed" in bloque.group(1), (
        "La marca de «sin confirmar» tiene que sobrevivir sin color: un borde "
        "discontinuo se ve en escala de grises y en papel."
    )
    assert re.search(r"\.caja-logo\.provisorio::after\s*\{[^}]*border-bottom:", CSS), (
        "Falta la segunda señal geométrica (la esquina doblada)."
    )


def test_el_logo_sin_confirmar_no_se_dibuja_como_alerta() -> None:
    """No es un error ni una advertencia: es una hipótesis que alguien va a
    confirmar. Si se marcara en rojo, el panel se vería roto cuando en
    realidad está siendo honesto."""
    bloque = re.search(r"\.caja-logo\.provisorio[^{]*\{([^}]*)\}", CSS).group(1)
    assert "--alerta" not in bloque, (
        "El logo sin confirmar usa el color de alerta. Es provisorio, no un problema."
    )


def test_el_front_no_decide_por_su_cuenta_que_logo_esta_sin_confirmar() -> None:
    """La regla de qué cuenta como «todavía no confirmado» es del servidor
    (`provisorio`). Si el front leyera el nivel, un nivel nuevo del contrato
    —`estimada` es el que viene— obligaría a tocar el front."""
    assert "logo.provisorio" in CODIGO
    assert '"estimada"' not in CODIGO and "'estimada'" not in CODIGO


def test_el_motivo_del_logo_esta_a_un_hover() -> None:
    assert re.search(r"caja\.title\s*=", CODIGO), (
        "El motivo tiene que estar al alcance del que mira, no enterrado en el YAML."
    )


# Números que pueden aparecer literales en un texto de pantalla porque
# DEFINEN algo y no MIDEN nada: la escala del puntaje, la conversión a
# porcentaje, y el corte de los tramos que el propio texto nombra.
CIFRAS_ESTRUCTURALES = {"100", "13"}

# El namespace de SVG, excluido como LITERAL ENTERO y no como número suelto.
# `createElementNS` lo exige para que el navegador trate los nodos de la
# araña como SVG y no como elementos desconocidos de HTML, así que no es un
# texto de pantalla ni una cifra: es un identificador fijo del estándar.
# Se excluye la cadena completa a propósito — admitir «2000» a secas dejaría
# pasar un 2000 medido escrito en cualquier otra frase.
NAMESPACE_DE_SVG = "http://www.w3.org/2000/svg"


def test_ninguna_cifra_medida_esta_escrita_en_un_texto_de_pantalla() -> None:
    """Una cifra medida escrita en prosa envejece en silencio.

    Nada se pone rojo, la frase sigue sonando bien, y afirma algo que dejó
    de ser cierto. Pasó ya: el efecto del tamaño de categoría estaba escrito
    como «media 57,4», y medido contra el dato de hoy da **56,0**. La cifra
    de al lado (23,7) no se había movido, así que la frase se leía entera
    como correcta.

    Estas cifras se movieron dos veces en un día —recálculo del percentil y
    repoblación de la tabla— y viene una tercera por la corrección del
    matcher. Derivadas, o son correctas o desaparecen.

    Lo que SÍ puede ir literal es un número que define algo: la escala
    0–100, el `× 100` del porcentaje, o el corte de un tramo que el texto
    nombra. Esos no envejecen porque no miden.
    """
    hallazgos = []
    for m in re.finditer(r'(["`])((?:[^"`\\]|\\.)*)\1', CODIGO):
        texto = m.group(2)
        if texto == NAMESPACE_DE_SVG:
            continue
        for c in re.finditer(r"\d+[,.]\d+|\b\d{2,}\b", texto):
            if c.group(0) not in CIFRAS_ESTRUCTURALES:
                hallazgos.append((c.group(0), texto[:80]))
    assert not hallazgos, (
        "Hay cifras medidas escritas a mano en textos de pantalla: "
        f"{hallazgos}. Se derivan del dato en vivo, o se dejan fechadas como "
        "medición de un día concreto, pero no se escriben como permanentes."
    )


# ── La cara de la tarjeta no lleva puntaje crudo ──────────────────────────
#
# El ranking unificado traía un aviso —«la visibilidad no es comparable
# entre categorías: el puntaje crudo está confundido con el tamaño de la
# categoría»— que existía porque esa pantalla invitaba a una comparación
# inválida. La grilla elimina la pantalla. Lo que NO puede pasar es que el
# problema vuelva por la puerta de al lado: 55 puntajes crudos uno al lado
# del otro, en 55 tarjetas, son la misma comparación inválida sin el aviso.


def test_las_dos_frases_del_ranking_unificado_se_fueron_con_la_pantalla() -> None:
    """Y no quedaron sueltas. Una función que ya no llama nadie es una
    función que el próximo cambio vuelve a enchufar sin su premisa."""
    for muerta in ("avisoDeComparabilidad", "avisoDeLideres",
                   "categoriasALaVista", "verRanking", "ordenRanking"):
        assert muerta not in CODIGO, (
            f"`{muerta}` sobrevivió al ranking unificado: o la pantalla no "
            "se fue del todo, o quedó código que nadie llama.")


def _funcion_de_rubros(nombre: str, siguiente: str) -> str:
    sin = re.sub(r"/\*.*?\*/", "", RUBROS, flags=re.S)
    return sin[sin.index(f"function {nombre}("):sin.index(f"function {siguiente}(")]


def test_la_lista_de_rubros_no_dibuja_ninguna_cifra_de_las_marcas() -> None:
    """La lista de rubros pone un rubro al lado de otro: un puntaje ahí es la
    comparación inválida entre rubros que la pantalla no puede invitar a
    hacer. Las cifras viven en el desglose, donde todas son del mismo rubro.

    Se prohíbe el camino: `pintar` no lee ninguna dimensión de una marca."""
    lista = _funcion_de_rubros("pintar", "laurel")
    for prohibida in ("m.visibilidad", "m.confiabilidad", "m.recomendacion", "m[", "cifra(", ".puesto"):
        assert prohibida not in lista, (
            f"la lista de rubros lee {prohibida!r}: volvió a llevar una cifra de las marcas")


def test_el_desglose_ordena_cada_dimension_con_su_propio_puntaje() -> None:
    """Los tres rankings salen de la misma función, con la columna como dato:
    una cuarta copia del orden es la que el próximo cambio deja distinta."""
    desglose = _funcion_de_rubros("desglose", "laurel") if "function desglose(" in RUBROS else ""
    assert "rankingDe(c.marcas, col)" in RUBROS
    assert 'm[col.id]' in RUBROS


# ── El papel del tile ─────────────────────────────────────────────────────


def test_el_front_no_decide_por_su_cuenta_el_papel_del_logo() -> None:
    """La misma regla que con `provisorio`: la decide el SERVIDOR.

    Si el front mirara el nombre del archivo o abriera la imagen, el panel
    pasaría a hacer trabajo de imagen en cada pintada de cada fila. El
    servidor manda `fondo` ya resuelto y acá sólo se pone la clase.
    """
    assert "logo.fondo" in CODIGO, (
        "el front no lee `fondo` del payload: alguien movió la decisión")
    assert "en-oscuro" in CODIGO
    for heuristica in ("naturalWidth", "canvas", "getImageData", "luminanc"):
        assert heuristica not in CODIGO.split("function cuadroMarca")[1][:1200], (
            f"`cuadroMarca` mira {heuristica!r}: la decisión del papel volvió "
            "al camino de render")


def test_el_papel_oscuro_no_se_le_aplica_al_monograma() -> None:
    """El monograma trae su propio color de fondo y sus iniciales blancas.
    La regla del papel oscuro cuelga de `.logo`, nunca de `.monograma`."""
    bloque = re.search(r"\.logo\.en-oscuro\s*\{([^}]*)\}", CSS)
    assert bloque, "Falta la regla del tile de papel oscuro"
    assert "background" in bloque.group(1)
    assert not re.search(r"\.monograma[^{]*\.en-oscuro|\.en-oscuro[^{]*\.monograma", CSS), (
        "el papel oscuro alcanza al monograma")


def test_el_provisorio_sobre_papel_oscuro_le_gana_a_la_regla_de_provisorio() -> None:
    """La trampa de cascada: `.caja-logo.provisorio .logo` es (0,3,0) y le
    gana a `.logo.en-oscuro`, que es (0,2,0). Sin una regla más específica,
    un logo sin confirmar de tinta blanca vuelve al papel claro y queda
    invisible igual que antes."""
    bloque = re.search(
        r"\.caja-logo\.provisorio \.logo\.en-oscuro\s*\{([^}]*)\}", CSS)
    assert bloque, (
        "Falta la regla del provisorio sobre papel oscuro: el provisorio le "
        "gana por especificidad y lo devuelve al papel claro")
    cuerpo = bloque.group(1)
    assert "papel-logo-oscuro" in cuerpo, cuerpo
    assert "dashed" in cuerpo, (
        "el provisorio sobre papel oscuro perdió el borde discontinuo, que "
        "es una de sus dos señales")


# ── Dónde vive el texto que explica una cifra ─────────────────────────────

# Las etiquetas que el panel usa para EXPLICAR un número, y el campo del
# payload del que cada una sale. El criterio está escrito entero en
# `vistas.py`: si la frase lleva una cifra del dato adentro, la escribe el
# servidor derivándola de esa cifra; el front elige cuál de los dos tamaños
# dibuja —`texto` en una pastilla, `detalle` en el `title`— y nunca cómo se
# dice.
ETIQUETAS_DERIVADAS = {
    "la sensibilidad al peso": ("s.texto", "s.detalle"),
    "el peso de la superficie": ("s.peso_texto", "s.peso_detalle"),
    "el puesto de la fila": ("m.posicion.texto", "m.posicion.detalle"),
    "el empate de la fila": ("m.posicion.texto_empate",
                             "m.posicion.detalle_empate"),
    "el percentil de la fila": ("m.percentil.texto", "m.percentil.detalle"),
    "el casillero de empate del podio": ("c.texto", "c.detalle"),
}


@pytest.mark.parametrize("etiqueta", sorted(ETIQUETAS_DERIVADAS))
def test_las_etiquetas_que_explican_una_cifra_salen_del_servidor(
    etiqueta: str,
) -> None:
    """El front PINTA esas frases, no las arma.

    Es la misma regla del rótulo y del encabezado de corrida, y la razón es
    la de siempre: una frase escrita a mano al lado de un número envejece
    en silencio. Acá además había una que ya decía algo falso —`peso 30,9%
    · decidido`, donde «decidido» se lee como *confirmado* y el campo dice
    justo lo contrario— y otra que decía demasiado poco: `sensible 3,3×`,
    sin decir sensible a qué ni el factor de qué.
    """
    for campo in ETIQUETAS_DERIVADAS[etiqueta]:
        assert campo in CODIGO, (
            f"{etiqueta} no se dibuja desde `{campo}`: o el front volvió a "
            "componerla, o el servidor dejó de mandarla.")


@pytest.mark.parametrize(
    "compuesta",
    ["`sensible ${num(", "pct ${num(", "`peso ${num(", "empatada con ${",
     "`${m.posicion.puesto}º de ${m.posicion.de}`"],
)
def test_el_front_no_vuelve_a_componer_esas_etiquetas(compuesta: str) -> None:
    """La contraparte, por si alguien deja las dos formas conviviendo.

    Un payload que trae `texto` y un front que igual lo arma a mano pasa el
    test de arriba y sigue teniendo la frase en dos sitios: el día que el
    cálculo cambie, la pantalla y el servidor dirían cosas distintas.
    """
    assert compuesta not in CODIGO, (
        f"el front compone {compuesta!r}: esa frase lleva una cifra adentro "
        "y la escribe el servidor.")


def test_el_rubro_se_titula_con_su_NOMBRE() -> None:
    """`category_id` sigue viajando —es lo que la URL nombra— pero lo que se
    LEE es el nombre."""
    assert 'el("span", "cg-nombre", c.nombre)' in RUBROS, (
        "la fila del rubro volvió a titularse con el identificador")
    assert "fila.dataset.categoria = c.category_id" in RUBROS


def test_la_categoria_no_se_repite_debajo_de_cada_fila() -> None:
    """El dorso de una tarjeta es UNA categoría y su encabezado la nombra:
    repetirla bajo las 18 filas de Automotriz es la misma palabra 18 veces.

    Se prohíbe el parámetro, no solo su uso: una bandera que hoy es siempre
    falsa es una rama que nadie prueba y que el próximo cambio deja mal."""
    assert 'el("div", "donde", m.categoria.nombre)' not in CODIGO, (
        "la fila volvió a dibujar la categoría debajo del nombre")
    assert "function filaMarca(m)" in CODIGO, (
        "`filaMarca` volvió a recibir la bandera de categoría")


# ── Español neutro: sin voseo en lo que se ve ─────────────────────────────

VOSEO = re.compile(
    r"\b(vos|tenés|podés|querés|sabés|hacés|entrá|mirá|hacé|pedí|agregá|elegí|intentá|revisá|"
    r"escribí|copiá|fijate|andá|volvé|probá|seleccioná|ingresá|cargá|esperá|contanos|decinos|"
    r"usá|tocá|apretá|recargá|quitá|acortalo|pegá|cerrá|abrí|descartá|mandá|enviá|confirmá|"
    r"dejá|buscá|tomá|sacá|guardá|cliqueá|chequeá|avisá|probalo|mandalo|hacelo|decime|fijá|"
    r"acá)\b"
    # Imperativo voseante con pronombre pegado y sin tilde («cerrala»,
    # «miralo», «cambiala»): en tú lleva tilde y a veces cambia la raíz
    # («ciérrala», «míralo», «cámbiala»). La lista de arriba no lo cubría.
    r"|\b(cerr|mir|eleg|prob|guard|borr|ped|abr|cambi|us|busc|agreg|quit|escrib|mand|dej|sac|tom|"
    r"apret|revis|copi|envi|confirm|carg|ingres|seleccion|descart|recarg|peg|avis|intent|cerr)"
    r"[aei](la|lo|las|los|me|nos)\b",
    re.I)


def test_ningun_texto_visible_del_front_usa_voseo() -> None:
    """Los comentarios del código no se ven; el código de cada `.js` de
    `static/` y el `index.html` sí. Un voseo de instrucciones ya llegó una
    vez al producto (y «Cerrala» se coló porque la lista no tenía enclíticos)."""
    # Todo el código sin comentarios, no solo lo que está entre comillas: un
    # template con otro template adentro (`${x ? `…` : ""}`) desarma la
    # extracción de cadenas, y así se coló «Cerrala».
    # Todos los `.js` de `static/`, no una lista fija: un archivo nuevo queda
    # cubierto solo.
    sin_comentarios = lambda s: re.sub(r"(?m)^\s*//.*$", "", re.sub(r"/\*.*?\*/", "", s, flags=re.S))
    visibles = [(f.name, sin_comentarios(f.read_text(encoding="utf-8"))) for f in sorted(ESTATICOS.glob("*.js"))]
    assert {n for n, _ in visibles} >= {"app.js", "rubros.js"}, visibles
    visibles.append(("index.html", re.sub(r"<!--.*?-->", "", HTML, flags=re.S)))
    malos = [(nombre, m.group(0), t[max(0, m.start() - 40):m.end() + 20]) for nombre, t in visibles for m in VOSEO.finditer(t)]
    assert not malos, f"voseo visible en el front: {malos}"


def _contraste(a: str, b: str) -> float:
    """Razón de contraste WCAG entre dos colores #rrggbb."""
    def lum(h: str) -> float:
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    l1, l2 = sorted((lum(a), lum(b)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def test_en_oscuro_la_pista_del_medidor_se_distingue_de_la_tarjeta() -> None:
    """El fondo de los arcos del reloj tiene que verse sobre la tarjeta: con
    el tono anterior (#232d3a, 1,23 a 1 sobre el papel) el arco vacío casi
    desaparecía. Se pide 1,4 a 1, sin llegar a competir con el dato."""
    bloque = re.search(r':root\[data-tema="oscuro"\]\s*\{(.*?)\n\}', CSS, re.S).group(1)
    tok = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", bloque))
    assert "papel" in tok and "pista-medidor" in tok, sorted(tok)
    assert _contraste(tok["pista-medidor"], tok["papel"]) >= 1.4, tok["pista-medidor"]


def test_la_bajada_de_la_portada_dice_empezamos_y_separa_el_resto_en_otra_frase():
    # Las cifras siguen dinámicas, con singular y plural.
    assert ('`Empezamos con ${totalMarcas} ${totalMarcas === 1 ? "marca" : "marcas"} en ${cats.length} '
            '${cats.length === 1 ? "rubro" : "rubros"}. El resto llegará muy pronto.`') in RUBROS
    assert "Abrimos con" not in RUBROS and "y el resto llegará" not in RUBROS
    # En el sitio público «Empezamos…» va antes de la invitación; en el panel interno no va.
    assert 'if (!interno()) bajada.append(vienen, " ");' in RUBROS
    assert 'bajada.append("Selecciona un rubro para ver cómo se ordenan sus marcas en ",' in RUBROS


def test_la_ayuda_de_visibilidad_habla_de_uso_declarado():
    app = (ESTATICOS / "app.js").read_text(encoding="utf-8")
    assert ("Cada plataforma pesa según su participación entre las herramientas de IA que las personas declaran usar "
            "en Chile, según la Encuesta Descifra.") in app
    assert "usaron en el último mes" not in app
