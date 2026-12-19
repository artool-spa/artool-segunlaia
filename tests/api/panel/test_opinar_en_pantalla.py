"""El botón de opinar, MIRADO y USADO en un navegador de verdad.

**Por qué no alcanza con leer el JS ni con un DOM de juguete.** Tres cosas
de esta pantalla no existen fuera de un navegador:

1. `getSelection()`, y sobre todo CUÁNDO se lee. La cita se captura en
   `pointerdown` porque al apretar el botón el navegador ya movió el foco y
   la selección puede haberse ido. Un DOM armado a mano no tiene ese
   momento.
2. La captura nativa. `getDisplayMedia` se reemplaza por un flujo de un
   `<canvas>` —un `MediaStream` REAL— así que el camino que corre es el de
   producción: un cuadro, el lienzo, el PNG. Y con una pista de verdad se
   puede preguntar si quedó `ended`, que es la única forma de comprobar el
   `stop()` que apaga el indicador de «estás compartiendo la pantalla».
3. Lo que el formulario manda. El servidor ya está probado contra un POST
   adversario (`test_feedback.py`); lo que falta es la otra mitad: que el
   navegador no mande de más. Eso se lee del cuerpo que sale por `fetch`,
   no de la fila, que para entonces ya está derivada.

**El servidor es el real**, con el destino de feedback inyectado por
`feedback.FABRICA`, así que lo que se envía llega de verdad y la fila se
puede mirar al final.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar nada. El salto dice por qué, y `PANEL_OPINAR=exigir` lo
convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel import feedback
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "opinar_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_OPINAR") == "exigir"

# Exactamente lo que el navegador tiene permitido mandar. Esta es la lista
# entera: todo lo demás lo pone el servidor.
LO_QUE_MANDA_EL_NAVEGADOR = {
    "tipo", "comentario", "cita", "ruta", "viewport", "user_agent",
    "imagen_png",
}


def _falta(que: str):
    msg = (
        f"No se pudo USAR el botón: falta {que}. Esto no tiene sustituto por "
        "texto —la selección, la captura nativa y el cuerpo que sale por el "
        "cable no existen fuera de un navegador—, así que es «no pude "
        "mirar», no «está bien». PANEL_OPINAR=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


class _Destino:
    def __init__(self) -> None:
        self.filas: list[dict] = []

    def guardar(self, fila: dict) -> None:
        self.filas.append(dict(fila))


class _Almacen:
    def __init__(self) -> None:
        self.objetos: list[tuple[str, bytes]] = []

    def subir(self, nombre: str, png: bytes) -> str:
        self.objetos.append((nombre, png))
        return f"gs://{feedback.BUCKET_IMAGENES}/{nombre}"


@contextmanager
def _servidor(destino, almacen):
    """La app REAL con el front REAL, en modo local.

    Sin login: `token_verifier` inyectado, que es lo que hace que
    `/auth/config` declare el modo local y el front entre derecho a la
    pantalla. El gate ya tiene sus propios tests; acá estorba.
    """
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org",
                                   "email_verified": True},
        servir_front=True,
    )
    cfg = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover - solo si uvicorn no arranca
            raise RuntimeError("uvicorn no arrancó")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def uso():
    """Una sola corrida del arnés: levantar Chrome y usar el formulario
    diez veces cuesta segundos, y todos los tests miran el mismo paseo."""
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")

    destino, almacen = _Destino(), _Almacen()
    fabrica_vieja = feedback.FABRICA
    feedback.FABRICA = lambda store: feedback.ServicioDeFeedback(
        store, destino=destino, almacen=almacen)
    try:
        with _servidor(destino, almacen) as url:
            proc = correr(
                ["node", str(ARNES), url, _chrome()],
                cwd=RAIZ, capture_output=True, text=True, timeout=300,
            )
            if proc.returncode != 0:
                raise AssertionError(
                    f"el arnés no pudo usar el botón:\n{proc.stderr[-4000:]}")
            visto = json.loads(proc.stdout)
    finally:
        feedback.FABRICA = fabrica_vieja
    visto["filas"] = destino.filas
    visto["objetos"] = almacen.objetos
    return visto


# ── 1 · El botón está, y se puede apretar, en las cuatro vistas ───────────


@pytest.mark.parametrize("vista", ["grilla", "categoria", "marca", "celda"])
def test_el_boton_de_opinar_esta_en_todas_las_vistas(uso, vista) -> None:
    """Cuelga de `<body>` y no de `#vista`, que es lo que cada vista
    reemplaza. Si colgara de ahí, desaparecería en la primera navegación y
    nadie lo notaría hasta que alguien quisiera opinar de la pantalla más
    profunda — que es justo la que más tiene para comentar."""
    v = uso["vistas"][vista]
    assert v["hay"] and v["seVe"], v
    assert v["posicion"] == "fixed", v


@pytest.mark.parametrize("vista", ["grilla", "categoria", "marca", "celda"])
def test_y_se_puede_APRETAR_en_todas(uso, vista) -> None:
    """Que esté no alcanza: lo que importa es qué hay delante en ese píxel.
    Un botón tapado por el contenido se ve igual en el DOM."""
    v = uso["vistas"][vista]
    assert v["alcanzable"], (
        f"en «{vista}» el centro del botón lo ocupa otro elemento: está "
        "tapado")
    assert v["dentroDelViewport"], f"en «{vista}» el botón se sale de la pantalla"


# ── 2 · La cita sale de lo que la persona tenía seleccionado ─────────────


def test_con_texto_seleccionado_el_formulario_CITA_esa_seleccion(uso) -> None:
    """Es lo que resuelve «opinar de los textos» sin construir anclaje de
    elementos: cada comentario dice de qué frase habla."""
    p = uso["pasos"]["conSeleccion"]
    assert p["abierto"] is True
    assert p["citaVisible"] is True, p
    assert p["cita"].strip(), "el formulario abrió con la cita vacía"
    assert p["cita"].strip() in p["seleccionado"], (
        f"la cita no es lo que estaba seleccionado: {p['cita']!r} vs "
        f"{p['seleccionado']!r}")


def test_la_cita_queda_FIJA_aunque_la_seleccion_se_pierda_despues(uso) -> None:
    """La cita se captura al abrir y no se vuelve a leer después.

    El arnés abre con un clic de ratón DE VERDAD y, ya abierto, borra la
    selección de la página —lo que pasa cuando la persona hace clic en
    cualquier otro lado—. Si el formulario volviera a leer la selección al
    pintar o al enviar, citaría vacío.

    **Lo que se midió, para que nadie lo lea de más.** Antes del rediseño el
    foco entraba al cuadro de texto, y ESO —no el clic— colapsaba la
    selección; ahora entra a las tarjetas de tipo y la selección sigue viva
    después de abrir (`seleccionadoDespues` lo registra). Tampoco prueba que
    haga falta leerla en `pointerdown` y no en `click`: en Chrome las dos
    lecturas dan lo mismo (sonda del 2026-10-02), y esa mutación sobrevive.
    """
    p = uso["pasos"]["conSeleccion"]
    assert p["seleccionado"].strip(), "el arnés no llegó a seleccionar nada"
    assert p["cita"].strip(), "el formulario abrió sin cita: no hay qué fijar"
    assert p["citaTrasPerderLaSeleccion"] == p["cita"], (
        "al perderse la selección de la página, la cita cambió: el formulario "
        f"la vuelve a leer después de abrir: {p['citaTrasPerderLaSeleccion']!r}")


def test_la_cita_viaja_con_el_comentario(uso) -> None:
    c = uso["pasos"]["envioSimple"]["cuerpo"]
    assert c["cita"].strip(), c
    assert c["cita"] == uso["pasos"]["conSeleccion"]["cita"]


def test_sin_seleccion_no_se_inventa_ninguna_cita(uso) -> None:
    """El control. Una cita que apareciera siempre —con el texto de la vez
    anterior, por ejemplo— ataría cada comentario a una frase al azar."""
    p = uso["pasos"]["sinSeleccion"]
    assert p["abierto"] is True
    assert p["citaVisible"] is False, p
    assert p["cita"] == "", p


# ── 3 · Lo que el navegador manda, y lo que NO ───────────────────────────


def test_el_navegador_manda_EXACTAMENTE_lo_que_le_toca(uso) -> None:
    """La otra mitad del POST adversario. El servidor ya ignora lo que no
    le toca; esto exige que el formulario tampoco lo mande, para que un
    cambio futuro no empiece a filtrar campos confiando en que alguien del
    otro lado los va a descartar."""
    c = uso["pasos"]["envioSimple"]["cuerpo"]
    de_mas = set(c) - LO_QUE_MANDA_EL_NAVEGADOR
    assert de_mas == set(), (
        f"el formulario manda campos que no le tocan: {sorted(de_mas)}")
    for derivado in ("autor_email", "run_id", "matcher_version",
                     "escenario_pesos", "brand_id", "category_id",
                     "plataforma", "feedback_id"):
        assert derivado not in c, derivado


def test_manda_el_tipo_y_el_comentario_que_se_eligieron(uso) -> None:
    c = uso["pasos"]["envioSimple"]["cuerpo"]
    assert c["tipo"] == "dato"
    assert c["comentario"] == "la cifra de la ficha no cuadra"


def test_la_direccion_que_manda_es_la_de_la_pantalla_en_la_que_estaba(uso) -> None:
    """Y sale del único traductor de estado a URL del front. Si se
    reconstruyera en el formulario, la quinta vista que alguien agregue
    mandaría comentarios con la dirección de otra pantalla."""
    assert uso["pasos"]["envioSimple"]["cuerpo"]["ruta"] == "#/marca/mutual"


def test_manda_el_viewport_y_el_user_agent(uso) -> None:
    c = uso["pasos"]["envioSimple"]["cuerpo"]
    assert "x" in c["viewport"] and c["viewport"][0].isdigit(), c["viewport"]
    assert c["user_agent"], c


def test_el_servidor_guardo_la_fila_con_la_marca_DERIVADA(uso) -> None:
    """La vuelta entera: el formulario mandó una dirección, el servidor la
    leyó contra el dato y la fila quedó atada a la marca correcta."""
    f = uso["filas"][0]
    assert f["brand_id"] == "mutual"
    assert f["category_id"] == "mutuales-seguridad"
    assert f["autor_email"] == "local@ejemplo.org"
    assert f["comentario"] == "la cifra de la ficha no cuadra"


def test_el_formulario_se_cierra_y_se_agradece(uso) -> None:
    p = uso["pasos"]["envioSimple"]
    assert p["cerro"] is True
    assert "Gracias" in p["gracias"], p["gracias"]


# ── 4 · El pantallazo ────────────────────────────────────────────────────


class TestLaCapturaQueFunciona:
    def test_aparece_la_vista_previa_con_la_imagen(self, uso):
        """La vista previa es lo ÚNICO que evita adjuntar sin querer algo
        que no era el panel: el diálogo del navegador deja elegir cualquier
        ventana y el panel no puede saber cuál eligieron."""
        p = uso["pasos"]["conCaptura"]
        assert p["previaVisible"] is True, p
        assert p["previaConImagen"] is True, p
        assert p["anchoDeLaPrevia"] > 0, (
            "la vista previa tiene un `img` que no decodificó nada")

    def test_la_pista_se_detiene_apenas_se_tiene_el_cuadro(self, uso):
        """Sin `stop()` el navegador deja encendido el indicador de «estás
        compartiendo la pantalla» y la persona cree —con razón— que la
        seguimos mirando. Se pregunta por el estado de la pista REAL, que es
        lo único que no se puede fingir."""
        pistas = uso["pasos"]["conCaptura"]["pistas"]
        assert pistas, "el arnés no capturó ninguna pista: no se probó nada"
        assert set(pistas) == {"ended"}, (
            f"quedó una pista viva después de tomar el cuadro: {pistas}")

    def test_el_png_viaja_en_el_envio(self, uso):
        c = uso["pasos"]["envioConFoto"]
        assert c["tieneImagen"] is True, c
        assert c["bytesDeLaImagen"] > 0

    def test_y_el_servidor_lo_escribio_en_el_bucket(self, uso):
        """La vuelta entera de la imagen: la ruta queda en la fila y los
        bytes en el objeto."""
        import base64

        objetos = uso["objetos"]
        assert len(objetos) == 1, objetos
        nombre, datos = objetos[0]
        assert datos.startswith(b"\x89PNG\r\n\x1a\n"), (
            "lo que llegó al bucket no es un PNG")
        fila = next(f for f in uso["filas"] if f["imagen_objeto"])
        assert fila["imagen_objeto"].endswith(nombre)
        assert fila["imagen_bytes"] == len(datos)
        del base64

    def test_la_captura_no_bloqueo_el_envio_ni_lo_demoro_de_mas(self, uso):
        """El comentario con foto salió, y salió con su propio texto."""
        c = uso["pasos"]["envioConFoto"]
        assert c["comentario"] == "este gráfico sale raro"
        assert c["tipo"] == "otro"


class TestDescartarElPantallazo:
    def test_tras_descartar_el_envio_va_SIN_imagen(self, uso):
        """Descartar tiene que descartar de verdad. Si la previa se fuera
        de la pantalla pero el PNG siguiera en memoria, la persona mandaría
        una captura que creyó haber quitado."""
        c = uso["pasos"]["trasDescartar"]["cuerpo"]
        assert c["tieneImagen"] is False, c
        assert c["comentario"] == "sin foto, gracias"

    def test_y_el_bucket_no_recibio_un_segundo_objeto(self, uso):
        assert len(uso["objetos"]) == 1, (
            "se subió una imagen que la persona había descartado")


class TestLaCapturaNUNCABloqueaElEnvio:
    """Las tres formas de quedarse sin foto. En las tres el comentario sale
    igual: perder el texto por perder la captura sería absurdo."""

    def test_sin_getDisplayMedia_se_avisa_y_el_comentario_sale(self, uso):
        p = uso["pasos"]["sinSoporte"]
        assert p["aviso"], (
            "un navegador que no sabe capturar no dijo nada: la persona se "
            "queda apretando un botón que no hace nada")
        assert p["avisoEsError"] is False, (
            "no saber capturar no es un error de la persona")
        assert p["mando"] is True and p["cerro"] is True
        assert p["cuerpo"]["tieneImagen"] is False

    def test_una_captura_demasiado_grande_se_dice_bien(self, uso):
        """El aviso dice lo que pasó —no entra, ni reducida— sin cifras de
        bytes, y no queda ninguna imagen adjunta."""
        p = uso["pasos"]["capturaEnorme"]
        assert p["aviso"] == ("La captura es demasiado grande, incluso "
                              "reducida. Envía el comentario sin la imagen."), p["aviso"]
        assert p["avisoEsError"] is False, p
        assert p["previaVisible"] is False, "quedó adjunta una captura que no entra"
        assert p["textoDelBotonDeFoto"] == "Agregar una captura de pantalla", p
        assert set(p["pistas"]) == {"ended"}, p["pistas"]

    def test_cancelar_el_dialogo_no_deja_ni_aviso_ni_foto(self, uso):
        """Cancelar es una decisión, no un error: no merece un cartel. Lo
        que sí tiene que pasar es que el envío siga funcionando."""
        p = uso["pasos"]["cancelada"]
        assert p["previaVisible"] is False, p
        assert p["avisoEsError"] is False, p
        assert p["mando"] is True and p["cerro"] is True

    def test_en_los_tres_casos_el_servidor_recibio_el_comentario(self, uso):
        textos = [f["comentario"] for f in uso["filas"]]
        for esperado in ("este gráfico sale raro", "sin foto, gracias",
                         "sin soporte de captura",
                         "cancelé el diálogo a propósito"):
            assert esperado in textos, (esperado, textos)


# ── 5 · El camino feo del formulario ─────────────────────────────────────


def test_un_comentario_vacio_no_sale_de_la_pantalla(uso) -> None:
    """Se frena en el front para no gastar una ida al servidor en algo que
    el servidor va a rechazar igual — y el formulario queda abierto con lo
    que la persona tenía escrito."""
    p = uso["pasos"]["vacio"]
    assert p["enviados"] == 5, (
        f"el comentario vacío se mandó igual: {p['enviados']} envíos")
    assert p["abierto"] is True, "se cerró el formulario sin mandar nada"
    assert p["avisoEsError"] is True and p["aviso"], p


@pytest.mark.parametrize("paso", ["vacio", "telefonoVacio"])
def test_el_aviso_de_error_SE_VE_sin_tener_que_buscarlo(uso, paso) -> None:
    """Con el formulario más alto que la ventana, el aviso al final del
    contenido quedaba bajo el pliegue: apretar Enviar con el comentario
    vacío parecía no hacer nada. Vive en el pie, junto a «Enviar»."""
    v = uso["pasos"][paso]["avisoALaVista"]
    assert v["seVe"] is True, f"el aviso de error no está a la vista: {v}"


def test_una_cita_mas_larga_que_el_tope_se_avisa_y_NO_se_recorta(uso) -> None:
    """Recortarla sería citar media frase y atribuirle el comentario a esa
    mitad. Se dice, y el botón de quitar la cita está al lado."""
    p = uso["pasos"]["citaLarga"]
    assert p["enviados"] == 5, (
        f"la cita larga se mandó igual: {p['enviados']} envíos")
    assert p["avisoEsError"] is True, p
    assert "cita" in p["aviso"].lower(), p["aviso"]
    assert len(p["cita"]) == 3000, (
        "la cita se recortó en la pantalla: la persona no vería qué pasó")


def test_el_contador_de_caracteres_acompana_lo_escrito(uso) -> None:
    """Sin contador, pasarse del tope se descubre recién al apretar Enviar
    — y lo que se escribió largo ya se escribió."""
    assert uso["pasos"]["conSeleccion"]["cuenta"], "no hay contador"


def test_al_final_el_servidor_tiene_una_fila_por_comentario(uso) -> None:
    """El cierre: cinco envíos aceptados, cinco filas. Ni una de más —la
    idempotencia no se disparó donde no tocaba— ni una de menos."""
    assert uso["totalEnviado"] == 5
    assert len(uso["filas"]) == 5, [f["comentario"] for f in uso["filas"]]


def test_un_comentario_mas_largo_que_el_tope_se_avisa_y_NO_se_recorta(uso) -> None:
    """El tope de 4000 sigue igual que antes del rediseño: se avisa con la
    cifra, no se manda y no se recorta lo que la persona escribió."""
    p = uso["pasos"]["comentarioLargo"]
    assert p["enviados"] == 5, (
        f"el comentario largo se mandó igual: {p['enviados']} envíos")
    assert p["avisoEsError"] is True and "4000" in p["aviso"], p["aviso"]
    assert "comentario" in p["aviso"].lower(), (
        f"el aviso no habla del comentario: {p['aviso']!r}")
    assert p["largoEnElCuadro"] == 4001, "el cuadro de texto recortó lo escrito"
    assert p["cuentaPasada"] is True, "el contador no marcó que se pasó del tope"


# ── 6 · Los textos: invitan, y dicen que el panel está en desarrollo ─────
#
# Son para personas ajenas al desarrollo. Se prueban como se VEN, leídos del
# formulario abierto, y no como cadenas del código.

TEXTOS_ESPERADOS = {
    "antetitulo": None,  # ya no hay antetítulo: queda un solo título
    "titulo": "Ayúdanos a mejorar Según la IA",
    "bajada": (
        "Según la IA está en desarrollo y siempre se pueden incorporar "
        "mejoras y actualizaciones. Cuéntanos qué crees que hay que "
        "ajustar: leemos cada comentario y lo usamos para corregir esta "
        "herramienta."),
    "rotulos": ["¿Sobre qué es?", "Cuéntanos qué viste"],
    "ayudas": [
        "Qué encontraste y qué esperabas ver. Con tus palabras está bien: no "
        "hace falta que sea técnico.",
        "Opcional. Antes de enviarla vas a ver la imagen."],
    "tipos": ["Un texto", "Una clasificación", "Un dato", "Otra cosa"],
    "detalles": [
        "Una frase que no dice lo que debería o que no se entiende bien.",
        "Una marca o una fuente que crees que quedó en el lugar equivocado.",
        "Una cifra o un hecho que crees que no cuadra.",
        "Una idea, una duda o lo que no encaje en lo anterior."],
    "botones": ["Cancelar", "Enviar comentario"],
    "pantallazo": "Agregar una captura de pantalla",
}


@pytest.mark.parametrize("clave", sorted(TEXTOS_ESPERADOS))
def test_el_formulario_dice_lo_que_tiene_que_decir(uso, clave) -> None:
    assert uso["pasos"]["textos"][clave] == TEXTOS_ESPERADOS[clave]


def test_con_la_captura_puesta_el_boton_ofrece_cambiarla(uso) -> None:
    assert uso["pasos"]["conCaptura"]["textoDelBotonDeFoto"] == (
        "Cambiar la captura de pantalla")


def test_ningun_texto_visible_del_formulario_dice_pantallazo() -> None:
    """La palabra es «captura de pantalla» en todo el formulario: botón,
    ayuda, vista previa, descartar y avisos. Se leen las cadenas de
    `app.js` sin comentarios, que es todo lo que puede llegar a la pantalla."""
    import re
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text(encoding="utf-8")
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    js = re.sub(r"(?m)^\s*//.*$", "", js)
    cadenas = [m.group(2) for m in re.finditer(r'(["`])((?:[^"`\\]|\\.)*)\1', js)]
    # Lo interpolado (`${TOPE_DEL_PANTALLAZO}`) es código, no texto: se quita.
    visibles = [re.sub(r"\$\{[^}]*\}", "", c) for c in cadenas]
    malas = [c for c in visibles if "pantallazo" in c.lower()]
    assert malas == [], f"textos visibles que dicen «pantallazo»: {malas}"


def test_la_bajada_admite_que_el_panel_esta_en_desarrollo(uso) -> None:
    """La propiedad, aparte del texto exacto: si alguien reescribe la bajada,
    tiene que seguir diciendo que está en desarrollo y que admite mejoras."""
    b = uso["pasos"]["textos"]["bajada"].lower()
    assert "en desarrollo" in b and "mejoras" in b, b


def test_el_dialogo_se_nombra_por_su_titulo(uso) -> None:
    assert uso["pasos"]["textos"]["etiquetaDelDialogo"] == (
        "Ayúdanos a mejorar Según la IA")


def test_las_opciones_siguen_mandando_los_mismos_valores(uso) -> None:
    """Las tarjetas son pantalla; el valor es el contrato con el servidor."""
    assert uso["pasos"]["textos"]["radios"] == [
        "texto", "clasificacion", "dato", "otro"]


def test_elegir_una_tarjeta_con_el_raton_elige_su_opcion(uso) -> None:
    """El radio no se dibuja: lo que se aprieta es la tarjeta entera."""
    assert uso["pasos"]["tarjeta"]["elegido"] == "dato"


@pytest.mark.parametrize("prohibido", ["DEC-", "/api", "feedback", "C13",
                                       "imagen_png", "vos ", "querés"])
def test_el_formulario_no_muestra_jerga_ni_voseo(uso, prohibido) -> None:
    assert prohibido.lower() not in uso["pasos"]["textos"]["todo"].lower()


# ── 7 · Foco y teclado ───────────────────────────────────────────────────


class TestFoco:
    def test_al_abrir_el_foco_entra_al_formulario(self, uso):
        f = uso["pasos"]["foco"]["focoAlAbrir"]
        assert f["enLaCaja"] is True, f
        assert f["nombre"] == "opinar-tipo", (
            "el foco no entró a la elección de tipo, arriba de todo: " f"{f}")

    def test_Tab_desde_el_ultimo_vuelve_al_primero(self, uso):
        f = uso["pasos"]["foco"]["trasTabDesdeElUltimo"]
        assert f["enLaCaja"] is True and f["nombre"] == "opinar-tipo", (
            f"el Tab se escapó del formulario: {f}")

    def test_Shift_Tab_desde_el_primero_va_al_ultimo(self, uso):
        f = uso["pasos"]["foco"]["trasShiftTabDesdeElPrimero"]
        assert f["id"] == "opinar-enviar", f

    def test_Escape_cierra_y_devuelve_el_foco_al_boton(self, uso):
        f = uso["pasos"]["foco"]
        assert f["cerroConEsc"] is True
        assert f["focoAlCerrarConEsc"]["id"] == "opinar-btn", f["focoAlCerrarConEsc"]

    def test_Cancelar_cierra_y_devuelve_el_foco_al_boton(self, uso):
        f = uso["pasos"]["foco"]
        assert f["cerroConCancelar"] is True
        assert f["focoAlCancelar"]["id"] == "opinar-btn", f["focoAlCancelar"]

    def test_un_clic_en_el_fondo_cierra(self, uso):
        assert uso["pasos"]["foco"]["cerroConElFondo"] is True


# ── 8 · Nace del botón y vuelve a él ─────────────────────────────────────

TOLERANCIA_PX = 2


def _coincide(visible: dict, boton: dict) -> bool:
    return all(abs(visible[k] - boton[k]) <= TOLERANCIA_PX
               for k in ("x", "y", "r", "b"))


@pytest.mark.parametrize("donde", ["animacion", "telefono"])
class TestDesdeElBoton:
    """El primer cuadro al abrir y el último al cerrar son el botón: lo que
    se ve de la caja ocupa exactamente su rectángulo."""

    def test_el_primer_cuadro_al_abrir_es_el_boton(self, uso, donde):
        c = uso["pasos"][donde]["alAbrir"]
        assert not c.get("sinAnimacion"), "al abrir, la caja no se animó"
        assert c["movimiento"] == "desde-el-boton", c
        assert _coincide(c["visible"], c["boton"]), (
            f"al abrir, la caja no parte del botón: se ve {c['visible']}, "
            f"el botón está en {c['boton']}")

    def test_el_ultimo_cuadro_al_cerrar_es_el_boton(self, uso, donde):
        c = uso["pasos"][donde]["alCerrar"]
        assert not c.get("sinAnimacion"), "al cerrar, la caja no se animó"
        assert _coincide(c["visible"], c["boton"]), (
            f"al cerrar, la caja no vuelve al botón: se ve {c['visible']}, "
            f"el botón está en {c['boton']}")

    def test_abierto_no_queda_recorte_ni_animacion_colgando(self, uso, donde):
        """Si el último cuadro quedara pegado, la próxima medición partiría
        de una caja recortada al tamaño del botón."""
        a = uso["pasos"][donde]
        assert a["abrio"] is True and a["cerro"] is True, a
        assert a["yaAbierto"]["clip"] == "none", a["yaAbierto"]
        assert a["yaAbierto"]["animaciones"] == 0, a["yaAbierto"]

    def test_abierto_no_hay_scroll_horizontal_y_Enviar_se_ve(self, uso, donde):
        a = uso["pasos"][donde]["yaAbierto"]
        assert a["scrollHorizontal"] is False, a
        e = a["enviar"]
        assert 0 <= e["x"] and e["r"] <= a["ancho"], e
        assert 0 <= e["y"] and e["b"] <= a["alto"], (
            f"«Enviar» queda fuera de la ventana: {e}")


def test_a_400px_el_formulario_ocupa_la_pantalla(uso) -> None:
    a = uso["pasos"]["telefono"]["yaAbierto"]
    assert a["ancho"] == 400, a
    assert a["caja"] == {"x": 0, "y": 0, "r": 400, "b": a["alto"],
                         "w": 400, "h": a["alto"]}, a["caja"]
    assert a["columnasDeTarjetas"] == 1, a


def test_en_escritorio_las_tarjetas_van_de_a_dos(uso) -> None:
    assert uso["pasos"]["animacion"]["yaAbierto"]["columnasDeTarjetas"] == 2


# ── 9 · prefers-reduced-motion: fundido, nada se mueve ───────────────────


class TestSinMovimiento:
    def test_la_caja_solo_cambia_de_opacidad(self, uso):
        m = uso["pasos"]["sinMovimiento"]
        for fase in ("alAbrir", "alCerrar"):
            c = m[fase]
            assert not c.get("sinAnimacion"), (
                f"{fase}: con movimiento reducido no hubo ni fundido")
            assert c["movimiento"] == "fundido", c
            assert c["propiedades"] == ["opacity"], (
                f"con movimiento reducido la caja anima {c['propiedades']}")

    def test_el_primer_cuadro_ya_esta_en_su_lugar_y_tamano(self, uso):
        m = uso["pasos"]["sinMovimiento"]
        c = m["alAbrir"]
        assert not c.get("sinAnimacion"), "con movimiento reducido no hubo ni fundido"
        assert c["clip"] == "none", c
        assert c["visible"] == {k: c["caja"][k] for k in ("x", "y", "r", "b")}
        assert c["caja"] == m["yaAbierto"]["caja"], (
            "la caja cambió de lugar o de tamaño entre el primer cuadro y el final")

    def test_y_aun_asi_hay_transicion(self, uso):
        """Sin movimiento no es sin transición: aparece con un fundido."""
        c = uso["pasos"]["sinMovimiento"]["alAbrir"]
        assert not c.get("sinAnimacion"), "con movimiento reducido no hubo ni fundido"
        assert c["opacidad"] < 0.1 and c["duracion"] > 0, c

    def test_abre_y_cierra(self, uso):
        m = uso["pasos"]["sinMovimiento"]
        assert m["abrio"] is True and m["cerro"] is True


# ── 10 · Tema oscuro ─────────────────────────────────────────────────────


def _rgb(c: str) -> tuple[float, float, float]:
    import re
    return tuple(int(x) for x in re.findall(r"\d+", c)[:3])


def _contraste(a: str, b: str) -> float:
    def lum(rgb):
        c = [x / 255 for x in rgb]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    l1, l2 = sorted((lum(_rgb(a)), lum(_rgb(b))), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def test_en_oscuro_la_caja_usa_el_papel_oscuro(uso) -> None:
    o = uso["pasos"]["oscuro"]
    assert o["papel"] == "rgb(21, 28, 37)", o


@pytest.mark.parametrize("tinta,fondo", [
    ("tinta", "papel"), ("bajada", "papel"),
    ("enviarTinta", "enviarFondo"), ("botonTinta", "botonFondo"),
])
def test_en_oscuro_todo_se_lee(uso, tinta, fondo) -> None:
    """El acento oscuro es un celeste claro: el blanco encima no se lee."""
    o = uso["pasos"]["oscuro"]
    assert _contraste(o[tinta], o[fondo]) >= 4.5, (tinta, o[tinta], fondo, o[fondo])


def test_hay_un_solo_encabezado_y_nombra_al_dialogo(uso) -> None:
    """Un solo título (h2) y ningún antetítulo; el diálogo se nombra por él."""
    t = uso["pasos"]["textos"]
    assert t["encabezados"] == ["H2:Ayúdanos a mejorar Según la IA"], t["encabezados"]
    assert t["antetitulo"] is None


def test_a_360_px_el_formulario_queda_sobre_la_cabecera_del_sitio(uso) -> None:
    """En el teléfono la cabecera (sticky) sube por encima de los botones
    flotantes; el formulario ocupa la pantalla y tiene que quedar sobre ella:
    si no, tapa el título y deja tocar el menú detrás del diálogo."""
    a = uso["pasos"]["a360"]
    assert a["tituloEsElTitulo"], a
    assert a["cabeceraTapada"], a
    assert a["botonDeLaCabeceraTapado"], a
