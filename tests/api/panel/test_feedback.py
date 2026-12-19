"""El botón de opinar del piloto (C13), del lado del servidor.

**El test que vale más es el adversario.** Lo que falla en silencio en este
endpoint no es que se caiga: es que acepte del cliente algo que debería
derivar. Un POST que manda `autor_email`, `run_id` y `brand_id` falsos se
ve, desde afuera, exactamente igual que uno honesto — 200, una fila
guardada, nadie protesta— y la fila queda diciendo que un comentario sobre
Falabella es de otra persona y de una corrida que nadie miró. Por eso
`TestElPostAdversario` va primero y mira la FILA, no la respuesta.

**Ninguno de estos tests escribe en BigQuery ni en GCS.** El destino y el
almacén se inyectan por `feedback.FABRICA`, que es la costura que existe
para esto. Los caminos feos —el bucket caído, BigQuery caído— se montan
con un almacén y un destino que levantan, que es lo mismo que pasa de
verdad y lo único que se puede provocar a voluntad.
"""
from __future__ import annotations

import base64
import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import feedback
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

# Un PNG mínimo: los ocho bytes de la firma y relleno. Alcanza porque lo que
# el servidor comprueba es la FIRMA y el tamaño, no que la imagen se pueda
# decodificar — decodificarla pediría Pillow, que este intérprete no tiene, y
# sería comprobar algo que el servidor no hace.
PNG = b"\x89PNG\r\n\x1a\n" + b"relleno" * 20
PNG_B64 = base64.b64encode(PNG).decode("ascii")

AUTOR = "miembro-1@ejemplo.org"
INVITADO = "alguien@cliente.cl"


class DestinoFalso:
    def __init__(self) -> None:
        self.filas: list[dict] = []

    def guardar(self, fila: dict) -> None:
        self.filas.append(dict(fila))


class DestinoCaido:
    def __init__(self) -> None:
        self.intentos = 0

    def guardar(self, fila: dict) -> None:
        self.intentos += 1
        raise RuntimeError("BigQuery no contesta")


class AlmacenFalso:
    def __init__(self) -> None:
        self.objetos: list[tuple[str, bytes]] = []

    def subir(self, nombre: str, png: bytes) -> str:
        self.objetos.append((nombre, png))
        return f"gs://{feedback.BUCKET_IMAGENES}/{nombre}"


class AlmacenCaido:
    def subir(self, nombre: str, png: bytes) -> str:
        raise RuntimeError("403 no tienes permiso de escribir en el bucket")


@pytest.fixture
def banco(monkeypatch):
    """La app real con el destino y el almacén de mentira enchufados.

    Devuelve `(hacer_cliente, destino, almacen)`. El cliente se construye
    con el correo que cada test quiera, porque el correo del token es
    justamente lo que el servidor deriva.
    """
    destino = DestinoFalso()
    almacen = AlmacenFalso()
    estado: dict = {"destino": destino, "almacen": almacen}

    # Los dos van por un proxy que resuelve `estado` EN CADA LLAMADA. Sin
    # eso, cambiar el destino a mitad de un test no tendría efecto —el
    # servicio se construye al armar la app— y los tests de «BigQuery se
    # cayó y después volvió» mirarían el destino viejo creyendo que miran
    # el nuevo.
    class _ProxyDestino:
        def guardar(self, fila):
            estado["destino"].guardar(fila)

    class _ProxyAlmacen:
        def subir(self, nombre, png):
            if estado["almacen"] is None:
                raise AssertionError("sin almacén no se llama a subir")
            return estado["almacen"].subir(nombre, png)

    monkeypatch.setattr(
        feedback, "FABRICA",
        lambda store: feedback.ServicioDeFeedback(
            store,
            destino=_ProxyDestino(),
            almacen=None if estado["almacen"] is None else _ProxyAlmacen()))

    # **Una sola app para todos los correos.** El límite de frecuencia y la
    # idempotencia viven en el servicio, que se construye al armar la app:
    # una app por llamada le daba a cada correo un servicio propio y
    # convertía en vacíos justamente los tests que miran que el límite sea
    # POR PERSONA y que dos personas no se pisen. Lo encontró una mutación
    # —el límite hecho global sobrevivía—, no una lectura.
    estado["correo"] = AUTOR
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        logos=CatalogoLogos(),
        token_verifier=lambda _t: {
            "email": estado["correo"], "email_verified": True},
        # El invitado de fuera del dominio entra: es a él a quien se le
        # preguntó. Lo que decide quién entra sigue siendo `require_user`.
        resolutor=resolutor_del_equipo_y_altas([INVITADO]),
    )
    compartido = TestClient(app)
    compartido.headers.update({"Authorization": "Bearer token-de-prueba"})

    def cliente(correo: str = AUTOR) -> TestClient:
        """El MISMO cliente, hablando con el correo que se pida."""
        estado["correo"] = correo
        return compartido

    return cliente, destino, almacen, estado


def opinion(**extra) -> dict:
    base = {
        "tipo": "dato",
        "comentario": "la cifra de la ficha no cuadra con el dorso",
        "cita": "Mutual de Seguridad",
        "ruta": "#/marca/mutual",
        "viewport": "1280x900",
        "user_agent": "Mozilla/5.0 (prueba)",
    }
    base.update(extra)
    return base


# ── 1 · El POST adversario ────────────────────────────────────────────────


class TestElPostAdversario:
    """Un cliente que declara lo que no le toca declarar.

    Es la propiedad entera de este endpoint: el navegador manda cinco cosas
    y el servidor pone el resto. Si esto se rompiera, nada se vería mal —la
    respuesta es 200 y la fila existe— y lo que quedaría archivado es un
    comentario atribuido a otra persona y a una medición que nadie vio.
    """

    MENTIRAS = {
        "autor_email": "ceo@otra-empresa.cl",
        "autor_es_invitado": False,
        "run_id": "corrida-que-no-existe",
        "matcher_version": "alias-v99",
        "escenario_pesos": "A",
        "brand_id": "falabella",
        "category_id": "supermercados",
        "plataforma": "chatgpt",
        "vista": "inventada",
        "ruta_reconocida": True,
        "feedback_id": "elegido-por-el-cliente",
        "imagen_objeto": "gs://otro-bucket/lo-que-quiera.png",
        "imagen_bytes": 1,
        "imagen_fallo": None,
        "creado_at": "1999-01-01T00:00:00+00:00",
    }

    @pytest.fixture
    def fila(self, banco):
        cliente, destino, _almacen, _estado = banco
        c = cliente(AUTOR)
        r = c.post("/api/feedback", json=opinion(**self.MENTIRAS))
        assert r.status_code == 200, r.text
        assert len(destino.filas) == 1
        return destino.filas[0]

    def test_el_autor_sale_del_TOKEN_y_no_del_cuerpo(self, fila):
        assert fila["autor_email"] == AUTOR, (
            "el servidor se creyó el `autor_email` del cuerpo: cualquiera "
            "podría firmar un comentario con el correo de otro")

    def test_si_es_invitado_lo_decide_el_DOMINIO_del_correo_verificado(self, fila):
        assert fila["autor_es_invitado"] is False

    def test_la_corrida_sale_del_STORE_y_no_del_cuerpo(self, fila):
        tienda = PanelStoreEstatico(DATOS)
        assert fila["run_id"] == tienda.run_id, (
            "el cliente declaró la corrida: el comentario quedaría atribuido "
            "a una medición que nadie vio")
        assert fila["run_id"] != self.MENTIRAS["run_id"]

    def test_la_marca_sale_de_la_RUTA_validada_y_no_del_cuerpo(self, fila):
        assert fila["brand_id"] == "mutual", (
            "el servidor se creyó el `brand_id` del cuerpo: un comentario "
            "sobre una marca quedaría archivado contra otra")

    def test_la_categoria_sale_de_la_FILA_de_la_marca(self, fila):
        """Ni del cuerpo ni de la URL: de la fila de la marca, que es el
        único sitio donde esa relación es un dato de la corrida."""
        assert fila["category_id"] == "mutuales-seguridad"

    def test_la_plataforma_no_se_inventa_en_una_vista_que_no_la_tiene(self, fila):
        """`#/marca/mutual` no nombra ninguna superficie. Que el cuerpo
        traiga `plataforma` no puede hacer que aparezca una."""
        assert fila["plataforma"] is None

    def test_el_identificador_de_la_fila_lo_pone_el_SERVIDOR(self, fila):
        assert fila["feedback_id"] != self.MENTIRAS["feedback_id"]
        assert re.fullmatch(r"[0-9a-f]{32}", fila["feedback_id"]), fila["feedback_id"]

    def test_la_ruta_del_objeto_no_la_elige_el_cliente(self, fila):
        """Sin imagen no hay objeto. Un `imagen_objeto` del cuerpo apuntando
        a otro bucket sería un enlace a algo que este panel no escribió."""
        assert fila["imagen_objeto"] is None

    def test_la_fecha_la_pone_el_servidor(self, fila):
        assert not fila["creado_at"].startswith("1999")

    def test_lo_que_el_cliente_SI_manda_llega_entero(self, fila):
        """El control. Si el servidor ignorara TODO, los tests de arriba
        pasarían por la razón equivocada y no habría comentario que leer."""
        assert fila["comentario"] == opinion()["comentario"]
        assert fila["cita"] == opinion()["cita"]
        assert fila["tipo"] == "dato"
        assert fila["viewport"] == "1280x900"
        assert fila["user_agent"] == "Mozilla/5.0 (prueba)"

    def test_la_fila_no_tiene_ni_un_campo_de_mas(self, banco, fila):
        """Una clave que el cliente inyecte y que nadie mire sigue viajando
        a BigQuery, donde o la rechaza el schema o se pierde en silencio."""
        assert set(fila) == {c["name"] for c in feedback.FEEDBACK_SCHEMA}


# ── 2 · Lo que el servidor deriva de cada vista ───────────────────────────


@pytest.mark.parametrize(
    "ruta, vista, brand, cat, plat",
    [
        ("#/categorias", "grilla", None, None, None),
        ("#/categoria/mutuales-seguridad", "categoria", None,
         "mutuales-seguridad", None),
        ("#/marca/mutual", "marca", "mutual", "mutuales-seguridad", None),
        ("#/marca/mutual/superficie/gemini", "celda", "mutual",
         "mutuales-seguridad", "gemini"),
        # La dirección VIEJA sigue llegando a algo correcto, igual que en el
        # front: esas URLs están pegadas en conversaciones.
        ("#/ranking", "grilla", None, None, None),
    ],
)
def test_cada_vista_deja_su_contexto_en_la_fila(
    banco, ruta, vista, brand, cat, plat
) -> None:
    """Sin esto, todo comentario sería «alguien dijo algo en algún lado»."""
    cliente, destino, _a, _e = banco
    r = cliente().post("/api/feedback", json=opinion(ruta=ruta))
    assert r.status_code == 200, r.text
    f = destino.filas[-1]
    assert (f["vista"], f["brand_id"], f["category_id"], f["plataforma"]) == (
        vista, brand, cat, plat)
    assert f["ruta_reconocida"] is True


@pytest.mark.parametrize(
    "ruta",
    [
        "#/marca/no-existe",
        "#/categoria/no-existe",
        "#/marca/mutual/superficie/plataforma-inventada",
        "#/zapato",
        "#/marca/%",
    ],
)
def test_una_ruta_que_no_se_puede_validar_deja_los_campos_en_NULO(
    banco, ruta
) -> None:
    """**Pero el comentario se guarda igual.**

    Son dos reglas y van juntas. Un `brand_id` inventado en la fila se lee
    como un hallazgo sobre esa marca, así que no entra; y tirar el
    comentario porque la dirección no se entiende sería perder lo único que
    la persona quiso decir. Queda la `ruta` cruda, que es la evidencia de
    qué pantalla era.
    """
    cliente, destino, _a, _e = banco
    r = cliente().post("/api/feedback", json=opinion(ruta=ruta))
    assert r.status_code == 200, r.text
    f = destino.filas[-1]
    assert f["ruta"] == ruta, "la dirección cruda tiene que quedar"
    assert f["ruta_reconocida"] is False
    assert (f["vista"], f["brand_id"], f["category_id"], f["plataforma"]) == (
        None, None, None, None)
    assert f["comentario"], "se perdió el comentario por una dirección rara"


def test_un_invitado_de_fuera_del_dominio_queda_marcado_como_tal(banco) -> None:
    """Quién es de afuera lo dice el dominio del correo VERIFICADO, no un
    campo. Importa para leer C13: el piloto es de ellos."""
    cliente, destino, _a, _e = banco
    c = cliente(INVITADO)
    assert c.post("/api/feedback", json=opinion()).status_code == 200
    assert destino.filas[-1]["autor_email"] == INVITADO
    assert destino.filas[-1]["autor_es_invitado"] is True


# ── 3 · El camino feo del texto ───────────────────────────────────────────


class TestLosTopesRechazanYNoRecortan:
    """Un comentario recortado en silencio se lee como un comentario que la
    persona dejó a medias, y nadie se entera de que faltó la mitad."""

    def test_el_comentario_vacio_no_pasa(self, banco):
        cliente, destino, _a, _e = banco
        r = cliente().post("/api/feedback", json=opinion(comentario="   "))
        assert r.status_code == 422
        assert "vacío" in r.json()["error"]["message"]
        assert destino.filas == []

    def test_el_comentario_gigante_se_RECHAZA_con_las_dos_cifras(self, banco):
        cliente, destino, _a, _e = banco
        largo = "a" * (feedback.TOPE_COMENTARIO + 1)
        r = cliente().post("/api/feedback", json=opinion(comentario=largo))
        assert r.status_code == 422
        msg = r.json()["error"]["message"]
        assert str(len(largo)) in msg and str(feedback.TOPE_COMENTARIO) in msg, msg
        assert destino.filas == [], "se guardó una versión recortada"

    def test_justo_en_el_tope_SI_pasa(self, banco):
        """El control del de arriba: un tope que rechazara todo también
        pasaría ese test."""
        cliente, destino, _a, _e = banco
        largo = "a" * feedback.TOPE_COMENTARIO
        assert cliente().post(
            "/api/feedback", json=opinion(comentario=largo)).status_code == 200
        assert destino.filas[-1]["comentario"] == largo

    def test_la_cita_gigante_se_rechaza(self, banco):
        cliente, destino, _a, _e = banco
        r = cliente().post(
            "/api/feedback", json=opinion(cita="c" * (feedback.TOPE_CITA + 1)))
        assert r.status_code == 422
        assert "cita" in r.json()["error"]["message"].lower()
        assert destino.filas == []

    def test_el_cuerpo_gigante_se_corta_ANTES_de_parsearse(self, banco):
        """Un cuerpo de muchos megabytes no puede convertirse en memoria
        antes de que alguien lo mire."""
        cliente, destino, _a, _e = banco
        r = cliente().post(
            "/api/feedback",
            content=b'{"a":"' + b"x" * (feedback.TOPE_CUERPO + 10) + b'"}',
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 422
        # **El mensaje importa, no el código.** Sin la guarda, ese cuerpo se
        # parsea entero y lo rechaza la validación del tipo —también con un
        # 422— así que mirar solo el código deja el test pasando por la razón
        # equivocada. Lo encontró una mutación. Este mensaje es el de la
        # guarda que mira `content-length` antes de leer nada.
        msg = r.json()["error"]["message"]
        assert str(feedback.TOPE_CUERPO) in msg and "pesa" in msg, msg
        assert destino.filas == []

    @pytest.mark.parametrize("tipo", ["", "cualquiera", "TEXTO", None])
    def test_un_tipo_fuera_de_los_cuatro_no_pasa(self, banco, tipo):
        cliente, destino, _a, _e = banco
        r = cliente().post("/api/feedback", json=opinion(tipo=tipo))
        assert r.status_code == 422
        assert destino.filas == []

    def test_sin_direccion_de_pantalla_no_pasa(self, banco):
        cliente, _d, _a, _e = banco
        r = cliente().post("/api/feedback", json=opinion(ruta=""))
        assert r.status_code == 422

    def test_un_cuerpo_que_no_es_json_no_revienta(self, banco):
        cliente, _d, _a, _e = banco
        r = cliente().post(
            "/api/feedback", content=b"no soy json",
            headers={"Content-Type": "application/json"})
        assert r.status_code == 422


# ── 4 · Idempotencia ──────────────────────────────────────────────────────


class TestUnDobleClicNoCreaDosFilas:
    def test_el_segundo_envio_identico_no_escribe_nada(self, banco):
        cliente, destino, _a, _e = banco
        c = cliente()
        uno = c.post("/api/feedback", json=opinion()).json()
        dos = c.post("/api/feedback", json=opinion()).json()
        assert len(destino.filas) == 1, (
            f"un doble clic dejó {len(destino.filas)} filas")
        assert dos["feedback_id"] == uno["feedback_id"]
        assert dos["duplicado"] is True and uno["duplicado"] is False

    def test_dos_comentarios_DISTINTOS_sí_son_dos_filas(self, banco):
        """El control. Una idempotencia demasiado ancha se come el segundo
        comentario de alguien que está revisando pantalla por pantalla, y
        eso no se nota desde afuera: contesta 200."""
        cliente, destino, _a, _e = banco
        c = cliente()
        c.post("/api/feedback", json=opinion())
        c.post("/api/feedback", json=opinion(comentario="y esta otra cosa"))
        assert len(destino.filas) == 2

    def test_el_mismo_texto_desde_OTRA_pantalla_es_otro_comentario(self, banco):
        cliente, destino, _a, _e = banco
        c = cliente()
        c.post("/api/feedback", json=opinion())
        c.post("/api/feedback", json=opinion(ruta="#/categorias"))
        assert len(destino.filas) == 2

    def test_el_mismo_texto_de_OTRA_persona_es_otro_comentario(self, banco):
        """Dos invitados pueden ver lo mismo y decir lo mismo. Fundirlos
        borraría que dos personas lo reportaron."""
        cliente, destino, _a, _e = banco
        assert cliente(AUTOR).post(
            "/api/feedback", json=opinion()).status_code == 200
        r = cliente("otro@ejemplo.org").post("/api/feedback", json=opinion())
        assert r.status_code == 200 and r.json()["duplicado"] is False, r.text
        assert len(destino.filas) == 2


# ── 5 · Límite de frecuencia ──────────────────────────────────────────────


class TestElLimiteDeFrecuencia:
    def test_pasado_el_maximo_se_rechaza_con_un_mensaje_que_lo_dice(self, banco):
        cliente, destino, _a, _e = banco
        c = cliente()
        for i in range(feedback.ENVIOS_POR_VENTANA):
            r = c.post("/api/feedback", json=opinion(comentario=f"cosa {i}"))
            assert r.status_code == 200, (i, r.text)
        r = c.post("/api/feedback", json=opinion(comentario="una más"))
        assert r.status_code == 422, r.text
        assert "máximo" in r.json()["error"]["message"]
        assert len(destino.filas) == feedback.ENVIOS_POR_VENTANA

    def test_el_limite_es_POR_PERSONA(self, banco):
        """Si fuera global, el primero que opine mucho deja mudos a los
        demás — y el piloto entero se queda sin canal por una persona."""
        cliente, destino, _a, _e = banco
        c = cliente(AUTOR)
        for i in range(feedback.ENVIOS_POR_VENTANA):
            c.post("/api/feedback", json=opinion(comentario=f"cosa {i}"))
        otra = cliente("otra@ejemplo.org")
        assert otra.post(
            "/api/feedback", json=opinion(comentario="recién llego")
        ).status_code == 200


# ── 6 · La imagen ─────────────────────────────────────────────────────────


class TestLaImagenLaSubeElServidor:
    def test_el_png_va_al_bucket_y_a_la_fila_va_la_RUTA(self, banco):
        cliente, destino, almacen, _e = banco
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        assert r.status_code == 200, r.text
        assert r.json()["imagen"] == "guardada"
        assert len(almacen.objetos) == 1
        nombre, datos = almacen.objetos[0]
        assert datos == PNG, "no llegó el mismo PNG que mandó el navegador"
        f = destino.filas[-1]
        assert f["imagen_objeto"] == f"gs://{feedback.BUCKET_IMAGENES}/{nombre}"
        assert f["imagen_bytes"] == len(PNG)
        assert f["imagen_fallo"] is None

    def test_la_IMAGEN_no_viaja_dentro_de_la_fila(self, banco):
        """En C13 va la ruta del objeto, no la imagen. Una fila con un PNG
        adentro convierte cada consulta a esa tabla en una descarga."""
        cliente, destino, _a, _e = banco
        cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        serializada = repr(destino.filas[-1])
        assert PNG_B64[:40] not in serializada
        assert "PNG" not in serializada

    def test_el_nombre_del_objeto_no_dice_de_quien_es(self, banco):
        """`falabella-2026-10-01.png` sería una pista de qué cliente hay
        adentro para cualquiera que viera un listado del bucket. El nombre
        es derivado y no adivinable: nada de la marca, del correo ni del
        texto puede aparecer en él."""
        cliente, destino, almacen, _e = banco
        cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        nombre = almacen.objetos[0][0]
        for filtrado in ("mutual", "Mutual", "miembro-1", "artool", "cifra", "dato"):
            assert filtrado not in nombre, (nombre, filtrado)
        assert re.fullmatch(r"feedback/\d{4}/\d{2}/\d{2}/[0-9a-f]{32}\.png",
                            nombre), nombre

    def test_si_el_bucket_se_cae_el_COMENTARIO_se_guarda_igual(self, banco):
        """Perder el texto por perder la foto sería absurdo. Y callarlo
        sería peor: la persona creería que mandó una captura que no está."""
        cliente, destino, _a, estado = banco
        estado["almacen"] = AlmacenCaido()
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        assert r.status_code == 200, r.text
        assert len(destino.filas) == 1
        f = destino.filas[0]
        assert f["comentario"] == opinion()["comentario"]
        assert f["imagen_objeto"] is None
        assert f["imagen_fallo"], (
            "la fila no dice por qué no está la captura: quien lea C13 va a "
            "creer que la persona no la tomó")
        assert r.json()["imagen"] == "no_guardada"
        assert r.json()["aviso"], "no se le dijo a la persona"

    def test_sin_almacen_configurado_tampoco_se_cae(self, banco):
        """El caso de local, donde no hay credenciales de escritura al
        bucket — y está bien."""
        cliente, destino, _a, estado = banco
        estado["almacen"] = None
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        assert r.status_code == 200
        assert destino.filas[0]["imagen_fallo"]

    def test_algo_que_no_es_un_png_no_entra_al_bucket(self, banco):
        """El tipo se comprueba por los BYTES. Un `content_type` declarado
        es una afirmación de quien sube; la firma es el archivo."""
        cliente, destino, almacen, _e = banco
        falso = base64.b64encode(b"GIF89a esto no es un png").decode()
        r = cliente().post("/api/feedback", json=opinion(imagen_png=falso))
        assert r.status_code == 422
        assert almacen.objetos == [] and destino.filas == []

    def test_una_imagen_que_no_es_base64_no_revienta(self, banco):
        cliente, _d, _a, _e = banco
        r = cliente().post("/api/feedback", json=opinion(imagen_png="??no??"))
        assert r.status_code == 422

    def test_una_imagen_pasada_de_tope_se_rechaza_con_mensaje(self, banco):
        cliente, destino, almacen, _e = banco
        gorda = b"\x89PNG\r\n\x1a\n" + b"x" * feedback.TOPE_IMAGEN
        r = cliente().post(
            "/api/feedback",
            json=opinion(imagen_png=base64.b64encode(gorda).decode()))
        assert r.status_code == 422
        msg = r.json()["error"]["message"]
        assert str(feedback.TOPE_IMAGEN) in msg and "sin foto" in msg, msg
        assert almacen.objetos == [] and destino.filas == []


# ── 7 · BigQuery caído ────────────────────────────────────────────────────


class TestSiBigQuerySeCae:
    def test_se_dice_que_no_se_guardo_y_no_se_finge_un_200(self, banco):
        cliente, _d, _a, estado = banco
        estado["destino"] = DestinoCaido()
        r = cliente().post("/api/feedback", json=opinion())
        assert r.status_code == 500
        assert "guardar" in r.json()["error"]["message"]

    def test_y_el_reintento_NO_choca_con_la_idempotencia(self, banco):
        """El modo de falla sutil: si la reserva quedara tomada, el segundo
        intento contestaría «ya lo habías enviado» sobre una fila que nunca
        existió — y la persona se iría convencida de que mandó algo."""
        cliente, destino, _a, estado = banco
        caido = DestinoCaido()
        estado["destino"] = caido
        c = cliente()
        assert c.post("/api/feedback", json=opinion()).status_code == 500
        estado["destino"] = destino
        r = c.post("/api/feedback", json=opinion())
        assert r.status_code == 200, r.text
        assert r.json()["duplicado"] is False
        assert len(destino.filas) == 1

    def test_el_envio_fallido_no_consume_el_cupo_de_frecuencia(self, banco):
        """Si lo consumiera, una caída de BigQuery dejaría a la persona sin
        cupo para reintentar lo que nunca se guardó."""
        cliente, destino, _a, estado = banco
        estado["destino"] = DestinoCaido()
        c = cliente()
        for _ in range(feedback.ENVIOS_POR_VENTANA + 2):
            assert c.post(
                "/api/feedback",
                json=opinion(comentario="siempre el mismo")).status_code == 500


# ── 8 · La puerta ─────────────────────────────────────────────────────────


class TestElEndpointVaDetrasDelMismoAuth:
    """Es la PRIMERA ruta de escritura del panel y la usan personas de
    fuera. Una ruta de escritura fuera del auth-gate es el defecto de la
    POC 1.1 con la flecha dada vuelta: en vez de publicar un dato, aceptarlo.
    """

    def _app(self, invitados=None):
        return create_panel_app(
            PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
            token_verifier=lambda _t: {"email": INVITADO, "email_verified": True},
            resolutor=resolutor_del_equipo_y_altas(invitados or ()),
        )

    def test_sin_credencial_es_401(self, banco):
        assert TestClient(self._app()).post(
            "/api/feedback", json=opinion()).status_code == 401

    def test_una_cuenta_sin_acceso_es_403(self, banco):
        c = TestClient(self._app(invitados=[]))
        c.headers.update({"Authorization": "Bearer t"})
        assert c.post("/api/feedback", json=opinion()).status_code == 403

    def test_la_ruta_esta_en_el_contrato_de_rutas(self, banco):
        """Fuera del esquema no se ve, y una ruta que no se ve es la que
        puede quedarse fuera del auth-gate sin que nadie lo note."""
        assert "/api/feedback" in self._app().openapi()["paths"]

    def test_y_solo_acepta_POST(self, banco):
        c = TestClient(self._app(invitados=[INVITADO]))
        c.headers.update({"Authorization": "Bearer t"})
        assert c.get("/api/feedback").status_code == 405


# ── 9 · Entrada no confiable ──────────────────────────────────────────────


class TestElTextoEsEntradaNoConfiable:
    def test_la_respuesta_no_devuelve_el_comentario_ni_la_cita(self, banco):
        """Devolver entrada no confiable es la forma más fácil de que
        alguien la pinte sin escapar en la pantalla de al lado. Y no hace
        falta: el navegador ya la tiene."""
        cliente, _d, _a, _e = banco
        veneno = "<img src=x onerror=alert(1)>"
        r = cliente().post(
            "/api/feedback",
            json=opinion(comentario=veneno, cita=veneno)).json()
        assert veneno not in repr(r), r

    def test_el_comentario_se_guarda_TAL_CUAL_sin_pasar_por_ningun_render(
        self, banco
    ):
        """No se escapa al guardar ni se interpreta: lo que la persona
        escribió es el dato. Escapar acá dejaría `&lt;` en la tabla y el
        problema igual de vivo en quien lo pinte."""
        cliente, destino, _a, _e = banco
        crudo = "**esto no es negrita** y <b>esto tampoco</b>"
        cliente().post("/api/feedback", json=opinion(comentario=crudo))
        assert destino.filas[-1]["comentario"] == crudo

    def test_el_modulo_de_feedback_NO_depende_del_renderer_de_markdown(self):
        """`markdown.py` existe para las respuestas de los LLM. Pasar por
        ahí el texto de un invitado sería darle a un tercero la sintaxis de
        un renderer que nunca fue pensado para él.

        Se mira el TEXTO del módulo, no un import resuelto: lo que hay que
        impedir es que alguien lo enchufe, y un import es la forma en que
        eso empieza.
        """
        from pathlib import Path

        codigo = Path(feedback.__file__).read_text(encoding="utf-8")
        for prohibido in ("import markdown", "render_con_diagnostico",
                          "from segunlaia.api.panel.markdown"):
            assert prohibido not in codigo, prohibido


# ── 10 · El contrato C13 ──────────────────────────────────────────────────


def test_el_schema_declara_todo_lo_que_el_servidor_deriva() -> None:
    nombres = {c["name"] for c in feedback.FEEDBACK_SCHEMA}
    assert {"autor_email", "autor_es_invitado", "run_id", "matcher_version",
            "escenario_pesos", "brand_id", "category_id", "plataforma",
            "imagen_objeto"} <= nombres


def test_el_schema_no_tiene_ninguna_columna_para_la_imagen_cruda() -> None:
    """La imagen va al bucket. Una columna de bytes acá convertiría cada
    `SELECT` de esta tabla en una descarga de imágenes."""
    for columna in feedback.FEEDBACK_SCHEMA:
        assert columna["type"] != "BYTES", columna
        assert "png" not in columna["name"] or columna["name"] == "imagen_objeto"


def test_lo_que_el_servidor_deriva_NO_puede_ser_nulo_sin_querer() -> None:
    """`autor_email` y `autor_es_invitado` son obligatorios en el schema: si
    alguna vez la derivación devolviera nulo, BigQuery rechaza la fila en vez
    de guardar un comentario anónimo."""
    por_nombre = {c["name"]: c for c in feedback.FEEDBACK_SCHEMA}
    for obligatorio in ("feedback_id", "creado_at", "tipo", "comentario",
                        "ruta", "ruta_reconocida", "autor_email",
                        "autor_es_invitado"):
        assert por_nombre[obligatorio]["mode"] == "REQUIRED", obligatorio


# ── 11 · El ancla de la mención ───────────────────────────────────────────


#: La celda que la fixture tiene con respuestas: `mutual` en `gemini`, con
#: `r1` (una mención de «Mutual de Seguridad» en el carácter 23) y `r2` (la
#: respuesta que NO nombra a la marca, y por eso no tiene ninguna).
RUTA_DE_CELDA = "#/marca/mutual/superficie/gemini"
RESPUESTA_CON_MENCION = "r1"
POS_CHAR_DE_LA_MENCION = 23
RESPUESTA_SIN_MENCIONES = "r2"


def opinion_de_mencion(**extra) -> dict:
    """Un reporte sobre UNA mención: el caso que vale más de todos.

    `tipo` es `clasificacion` porque de eso habla «esta mención no es la
    marca», y la dirección es la de la celda, que es la única pantalla del
    panel donde se ven menciones.
    """
    base = {
        "tipo": "clasificacion",
        "comentario": "esta mención no es la marca: habla de otra cosa",
        "ruta": RUTA_DE_CELDA,
        "response_id": RESPUESTA_CON_MENCION,
        "pos_char": POS_CHAR_DE_LA_MENCION,
    }
    base.update(extra)
    return opinion(**base)


class TestElAncla:
    """La clave estable del reporte, y las tres formas de no tenerla.

    **El modo de falla de este campo no se ve.** Un ancla mal calculada es
    64 hex perfectamente válidos que no se unen con ninguna fila al cruzar,
    y el síntoma es idéntico al de no haberla guardado. Que el hash coincida
    con el de scoring lo prueba `test_ancla_estable.py`, comparando las dos
    implementaciones; acá se prueba lo otro: **de qué valores se calcula** y
    **cuándo se decide no calcularla**.
    """

    def _fila(self, banco, cuerpo) -> dict:
        cliente, destino, _almacen, _estado = banco
        r = cliente(AUTOR).post("/api/feedback", json=cuerpo)
        assert r.status_code == 200, r.text
        assert len(destino.filas) == 1
        return destino.filas[0]

    # ── cuando SÍ hay mención ────────────────────────────────────────────

    def test_el_ancla_se_calcula_con_la_corrida_y_la_marca_del_SERVIDOR(
            self, banco):
        """Del cliente salen dos de los cuatro campos; los otros dos no.

        `response_id` y `pos_char` los señala el navegador porque nadie más
        puede —cuál de las menciones de la pantalla tiene delante la persona
        no está en el token ni en la dirección—, pero `run_id` sale del
        store y `brand_id` de la ruta validada. Con eso, ni un par válido
        puede archivar un reporte contra otra marca o contra otra corrida.
        """
        fila = self._fila(banco, opinion_de_mencion())
        tienda = PanelStoreEstatico(DATOS)
        assert fila["ancla_id"] == feedback.ancla_id(
            tienda.run_id, RESPUESTA_CON_MENCION, "mutual",
            POS_CHAR_DE_LA_MENCION)
        assert fila["ancla_fallo"] is None

    def test_el_ancla_NO_depende_de_la_version_del_matcher(self, banco):
        """Es la propiedad entera: sobrevive al repoblado.

        La fila lleva `matcher_version` —sirve para depurar dentro de una
        misma versión de alias y por eso no se saca— pero el ancla no se
        calcula con ella. Si entrara al hash, este reporte apuntaría a nada
        en cuanto cambie el universo de alias.
        """
        fila = self._fila(banco, opinion_de_mencion())
        assert feedback.ancla_id(
            PanelStoreEstatico(DATOS).run_id, RESPUESTA_CON_MENCION,
            "mutual", POS_CHAR_DE_LA_MENCION) == fila["ancla_id"]
        # El volátil sigue en la fila: se suma el estable, no se reemplaza.
        assert "matcher_version" in fila

    def test_el_cliente_no_puede_meter_su_propia_corrida_en_el_ancla(
            self, banco):
        """El POST adversario, otra vez, ahora sobre el campo nuevo."""
        fila = self._fila(banco, opinion_de_mencion(
            run_id="corrida-que-no-existe", brand_id="falabella"))
        assert fila["ancla_id"] == feedback.ancla_id(
            PanelStoreEstatico(DATOS).run_id, RESPUESTA_CON_MENCION,
            "mutual", POS_CHAR_DE_LA_MENCION)
        assert fila["ancla_id"] != feedback.ancla_id(
            "corrida-que-no-existe", RESPUESTA_CON_MENCION, "falabella",
            POS_CHAR_DE_LA_MENCION)

    # ── el control: cuando NO hay mención ────────────────────────────────

    def test_un_comentario_que_no_es_sobre_una_mencion_NO_lleva_ancla(
            self, banco):
        """El control explícito. **La ausencia es una decisión, no un olvido.**

        Un comentario sobre un texto de la interfaz no habla de ninguna
        mención, y forzarle un valor sería mentir: el ancla inventada se
        uniría con una fila de scoring que habla de otra cosa. Que salga
        nulo «por omisión» no alcanzaría — por eso se mira que la clave
        ESTÉ en la fila y valga nulo, y que `ancla_fallo` también sea nulo,
        que es lo que distingue «no venía al caso» de «se perdió».
        """
        fila = self._fila(banco, opinion())
        assert "ancla_id" in fila, (
            "la columna no viajó en la fila: un `INSERT` sin la clave es "
            "indistinguible de uno que decidió no ponerla")
        assert fila["ancla_id"] is None
        assert "ancla_fallo" in fila
        assert fila["ancla_fallo"] is None, (
            "no falló nada: este comentario simplemente no era sobre una "
            "mención, y decir lo contrario mandaría a alguien a buscar un "
            "defecto que no existe")

    def test_sin_mencion_senalada_no_se_consulta_el_dato_siquiera(self):
        """La decisión se toma ANTES de ir al store.

        No es una optimización: es que el camino del comentario común no
        puede depender de que la consulta de respuestas funcione.
        """
        class StoreQueProtesta:
            run_id = "alpha-v1-20260919"

            def respuestas_de_celda(self, brand_id, plataforma, category_id):
                raise AssertionError(
                    "se consultó el dato para un comentario que no señaló "
                    "ninguna mención")

        servicio = feedback.ServicioDeFeedback(
            StoreQueProtesta(), destino=DestinoFalso())
        ctx = feedback.Contexto(
            vista="celda", brand_id="mutual", plataforma="gemini",
            reconocida=True)
        op = feedback.leer_opinion(opinion(ruta=RUTA_DE_CELDA))
        assert servicio._ancla(op, ctx) == (None, None)

    # ── las tres formas de señalar una mención que no se puede confirmar ──

    def test_una_respuesta_que_no_esta_en_la_celda_no_produce_ancla(
            self, banco):
        fila = self._fila(banco, opinion_de_mencion(
            response_id="r-de-otra-celda"))
        assert fila["ancla_id"] is None
        assert "r-de-otra-celda" in fila["ancla_fallo"]
        assert fila["comentario"], "el comentario se guarda igual"

    def test_un_offset_que_no_es_el_de_ninguna_mencion_no_produce_ancla(
            self, banco):
        """El caso realista: la pestaña quedó abierta y el alias cambió.

        Un alias más largo arranca antes y corre el `pos_char` —pasó de
        verdad con `la-segunda`, siete filas se movieron de ocurrencia—, así
        que el offset que el navegador tiene en pantalla puede ya no existir.
        Hashearlo igual daría una clave que no une con nada.
        """
        fila = self._fila(banco, opinion_de_mencion(
            pos_char=POS_CHAR_DE_LA_MENCION + 1))
        assert fila["ancla_id"] is None
        assert str(POS_CHAR_DE_LA_MENCION + 1) in fila["ancla_fallo"]

    def test_una_respuesta_sin_menciones_no_produce_ancla(self, banco):
        """`r2` existe en la celda y no nombra a la marca: no hay qué anclar."""
        fila = self._fila(banco, opinion_de_mencion(
            response_id=RESPUESTA_SIN_MENCIONES))
        assert fila["ancla_id"] is None
        assert RESPUESTA_SIN_MENCIONES in fila["ancla_fallo"]

    def test_senalar_una_mencion_desde_una_pantalla_sin_menciones(self, banco):
        """La ficha de marca no muestra menciones: ahí no hay qué señalar."""
        fila = self._fila(banco, opinion_de_mencion(ruta="#/marca/mutual"))
        assert fila["ancla_id"] is None
        assert "celda" in fila["ancla_fallo"]

    def test_el_store_caido_cuesta_el_ancla_pero_nunca_el_comentario(self):
        """Misma regla que `_marca` y que `_subir_imagen`: nunca levanta.

        Una consulta caída no puede tirar abajo el envío. Lo que se pierde
        es la atribución, y queda escrito que se perdió.
        """
        class StoreCaido:
            run_id = "alpha-v1-20260919"

            def respuestas_de_celda(self, brand_id, plataforma, category_id):
                raise RuntimeError("BigQuery no contesta")

        servicio = feedback.ServicioDeFeedback(
            StoreCaido(), destino=DestinoFalso())
        ctx = feedback.Contexto(
            vista="celda", brand_id="mutual", plataforma="gemini",
            reconocida=True)
        op = feedback.leer_opinion(opinion_de_mencion())
        ancla, fallo = servicio._ancla(op, ctx)
        assert ancla is None
        # Lo que queda escrito es un MOTIVO nuestro, no lo que contó la
        # librería: ver la sección 12. Un `RuntimeError` pelado no está en
        # ninguna familia conocida y por eso cae en `otro`, que es un motivo
        # como cualquier otro y no un nulo.
        assert fallo.startswith(f"{feedback.MOTIVO_OTRO}"
                                f"{feedback.SEPARADOR_DEL_MOTIVO}"), fallo
        assert "BigQuery no contesta" not in fallo, (
            "el texto de la excepción llegó a la fila")
        assert "[RuntimeError]" in fallo, (
            "sin el tipo, nadie puede decidir si a `otro` le falta un motivo")

    # ── lo que se rechaza en la puerta ───────────────────────────────────

    def test_la_mitad_del_par_es_un_422(self, banco):
        """Con `pos_char` solo no se puede saber de qué mención habla.

        Aceptarlo y dejar la columna en nulo guardaría un reporte que dice
        ser sobre una mención sin decir cuál: el modo de falla invisible que
        este campo vino a cerrar.
        """
        cliente, destino, _almacen, _estado = banco
        c = cliente(AUTOR)
        r = c.post("/api/feedback", json=opinion(
            ruta=RUTA_DE_CELDA, pos_char=23))
        assert r.status_code == 422
        assert destino.filas == []

    def test_un_pos_char_0_based_es_un_422(self, banco):
        """`pos_char` es 1-based acá. Un 0 es un cliente que cuenta distinto,
        y sus anclas no unirían con ninguna fila de scoring."""
        cliente, destino, _almacen, _estado = banco
        r = cliente(AUTOR).post(
            "/api/feedback", json=opinion_de_mencion(pos_char=0))
        assert r.status_code == 422
        assert "1-based" in r.text
        assert destino.filas == []

    def test_un_pos_char_booleano_es_un_422(self, banco):
        """`isinstance(True, int)` es cierto en Python: un `true` de JSON se
        convertiría en el offset 1 sin que nadie se entere."""
        cliente, destino, _almacen, _estado = banco
        r = cliente(AUTOR).post(
            "/api/feedback", json=opinion_de_mencion(pos_char=True))
        assert r.status_code == 422
        assert destino.filas == []

    def test_un_response_id_mas_largo_que_el_tope_es_un_422(self, banco):
        cliente, destino, _almacen, _estado = banco
        r = cliente(AUTOR).post("/api/feedback", json=opinion_de_mencion(
            response_id="x" * (feedback.TOPE_RESPONSE_ID + 1)))
        assert r.status_code == 422
        assert destino.filas == []

    # ── el schema ────────────────────────────────────────────────────────

    def test_el_schema_declara_las_dos_columnas_del_ancla(self):
        por_nombre = {c["name"]: c for c in feedback.FEEDBACK_SCHEMA}
        for nombre in ("ancla_id", "ancla_fallo"):
            assert por_nombre[nombre]["type"] == "STRING", nombre
            assert por_nombre[nombre]["mode"] == "NULLABLE", (
                f"{nombre} tiene que admitir nulo: la mayoría de los "
                "comentarios no hablan de una mención")


# ── 12 · El texto de una excepción ajena no se guarda ─────────────────────


#: El `str()` de una excepción de `google-cloud-*`, con lo peor que puede
#: traer adentro. No está inventado de la nada: una subida firmada que
#: devuelve 401 cuenta el fallo con la URL entera —`X-Goog-Signature`,
#: `X-Goog-Credential`— y a veces con el encabezado que mandó.
CREDENCIAL_FALSA = (
    "401 POST https://storage.googleapis.com/upload/storage/v1/b/"
    "mi-proyecto-feedback/o?uploadType=multipart"
    "&X-Goog-Algorithm=GOOG4-RSA-SHA256"
    "&X-Goog-Credential=panel-sa%40mi-proyecto.iam.gserviceaccount.com"
    "&X-Goog-Signature=4f9c2b8ae1d07c6e1b3a: "
    "{'Authorization': 'Bearer ya29.a0AfB_byPANELSAquenopuedequedarguardado'}"
)

#: Cada pedazo que no puede aparecer en NINGÚN campo de la fila. Se miran
#: por separado y no la cadena entera: un recorte a 500 caracteres dejaba
#: pasar el principio, y el principio ya es la URL firmada.
PEDAZOS_QUE_NO_PUEDEN_QUEDAR = (
    "ya29.",
    "Bearer",
    "X-Goog-Signature",
    "X-Goog-Credential",
    "4f9c2b8ae1d07c6e1b3a",
    "panel-sa",
    "uploadType",
    "storage.googleapis.com",
)


class _Ajena(Exception):
    """Una excepción de una librería de terceros, fabricada acá.

    **No se importa `google.api_core`**: el clasificador mira los NOMBRES
    del MRO justamente para no tener que importar los clientes de Google
    para esto, y una clase con el nombre de la de verdad ejercita el mismo
    camino. Lo que importa del doble es lo que importa del original: que su
    `str()` traiga algo que no puede quedar guardado.
    """

    def __init__(self, texto: str = CREDENCIAL_FALSA) -> None:
        super().__init__(texto)


class Forbidden(_Ajena): pass            # noqa: E701 - google.api_core, 403
class NotFound(_Ajena): pass             # noqa: E701 - 404
class TooManyRequests(_Ajena): pass      # noqa: E701 - 429
class DeadlineExceeded(_Ajena): pass     # noqa: E701 - la espera se agotó
class ServiceUnavailable(_Ajena): pass   # noqa: E701 - 503
class BadRequest(_Ajena): pass           # noqa: E701 - 400
class DefaultCredentialsError(_Ajena): pass  # noqa: E701 - google.auth


class ChirimboloDesalineado(_Ajena):
    """La que NO está en la lista: tiene que caer en `otro` y no en nulo."""


#: Una por motivo, para que el barrido cubra las seis frases y no una.
AJENAS = (
    Forbidden, DefaultCredentialsError, NotFound, TooManyRequests,
    DeadlineExceeded, ServiceUnavailable, BadRequest, ChirimboloDesalineado,
)


class AlmacenConCredencial:
    """El bucket que se cae contando de más."""

    def __init__(self, clase=Forbidden) -> None:
        self._clase = clase

    def subir(self, nombre: str, png: bytes) -> str:
        raise self._clase()


def barrer(fila: dict, donde: str) -> None:
    """Ningún pedazo de la credencial falsa, en NINGÚN campo de la fila.

    Mira campo por campo y además la fila serializada: el texto podría
    colarse por una columna que nadie pensó —`comentario`, `cita`, un
    `user_agent`— y comprobar solo `imagen_fallo` sería comprobar el camino
    que ya sabemos que arreglamos.
    """
    entero = repr(fila)
    for pedazo in PEDAZOS_QUE_NO_PUEDEN_QUEDAR:
        assert pedazo not in entero, (
            f"«{pedazo}» quedó en la fila que se manda a BigQuery ({donde})")
        for campo, valor in fila.items():
            assert pedazo not in str(valor), (
                f"«{pedazo}» quedó en el campo `{campo}` ({donde})")


def fila_con_store_que_levanta(monkeypatch, exc: Exception) -> tuple[dict,
                                                                     dict]:
    """`(fila, acuse)` de un reporte sobre una mención con la consulta rota.

    Levanta su propia app porque el store de `banco` es el estático y lo que
    hay que romper es justamente la consulta. Pasa por el endpoint entero y
    no por `_ancla` a secas: lo que se barre es la FILA que se manda a
    BigQuery, y esa fila la arma `_escribir`.
    """
    destino = DestinoFalso()

    class StoreQueLevanta(PanelStoreEstatico):
        def respuestas_de_celda(self, brand_id, plataforma, category_id):
            raise exc

    monkeypatch.setattr(
        feedback, "FABRICA",
        lambda store: feedback.ServicioDeFeedback(
            store, destino=destino, almacen=None))
    app = create_panel_app(
        StoreQueLevanta(DATOS),
        logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": AUTOR, "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas([INVITADO]),
    )
    cliente = TestClient(app)
    cliente.headers.update({"Authorization": "Bearer token-de-prueba"})
    r = cliente.post("/api/feedback", json=opinion_de_mencion())
    assert r.status_code == 200, r.text
    assert len(destino.filas) == 1
    return destino.filas[0], r.json()


class TestElTextoDeUnaExcepcionAjenaNoSeGuarda:
    """La regla de los cuatro equipos, del lado de las dos columnas.

    **El modo de falla no se ve desde la respuesta.** El cliente recibe un
    aviso fijo escrito por nosotros y nunca vio la excepción; lo que queda
    guardado es otra cosa, y `feedback_panel` la lee el back-office y la
    puede leer cualquiera con lectura sobre el dataset. Un `str(e)` de
    `google-cloud-*` puede traer una URL firmada o un `Bearer ya29…`, y el
    recorte a 500 caracteres no contenía nada: 500 alcanzan de sobra.
    """

    # ── el control que importa: el barrido sobre la fila entera ──────────

    @pytest.mark.parametrize("clase", AJENAS, ids=lambda c: c.__name__)
    def test_la_credencial_falsa_no_aparece_en_la_fila_de_la_IMAGEN(
            self, banco, clase):
        cliente, destino, _a, estado = banco
        estado["almacen"] = AlmacenConCredencial(clase)
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        assert r.status_code == 200, r.text
        fila = destino.filas[0]
        assert fila["imagen_fallo"], "la fila tiene que decir que falló"
        barrer(fila, f"subida, {clase.__name__}")

    @pytest.mark.parametrize("clase", AJENAS, ids=lambda c: c.__name__)
    def test_la_credencial_falsa_no_aparece_en_la_fila_del_ANCLA(
            self, monkeypatch, clase):
        fila, _acuse = fila_con_store_que_levanta(monkeypatch, clase())
        assert fila["ancla_fallo"], "la fila tiene que decir que falló"
        barrer(fila, f"consulta, {clase.__name__}")

    def test_la_credencial_falsa_tampoco_llega_a_la_RESPUESTA(self, banco):
        """El cliente nunca vio la excepción y eso no cambia. Se mira el
        cuerpo crudo, que es lo que sale por el cable."""
        cliente, _d, _a, estado = banco
        estado["almacen"] = AlmacenConCredencial()
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        for pedazo in PEDAZOS_QUE_NO_PUEDEN_QUEDAR:
            assert pedazo not in r.text, pedazo

    # ── la lista es cerrada, y nuestra ───────────────────────────────────

    @pytest.mark.parametrize("clase", AJENAS, ids=lambda c: c.__name__)
    def test_lo_guardado_es_una_frase_de_la_LISTA_y_el_tipo(self, clase):
        """Nada de lo guardado puede venir de afuera salvo el nombre de la
        clase, que sale del código de la librería y no de la respuesta."""
        for tabla in (feedback.FALLO_DE_LA_CONSULTA,
                      feedback.FALLO_DE_LA_SUBIDA):
            texto = feedback.por_que_fallo(tabla, clase())
            motivo, _, resto = texto.partition(feedback.SEPARADOR_DEL_MOTIVO)
            assert motivo in feedback.MOTIVOS, texto
            assert resto == f"{tabla[motivo]} [{clase.__name__}]", texto

    def test_las_dos_tablas_cubren_la_MISMA_lista_entera(self):
        """Una sola lista de motivos para los dos sitios. Si una tabla
        tuviera un motivo que la otra no, agrupar los fallos de la tabla
        pediría saber de qué columna salió cada fila."""
        for tabla in (feedback.FALLO_DE_LA_CONSULTA,
                      feedback.FALLO_DE_LA_SUBIDA):
            assert tuple(tabla) == feedback.MOTIVOS
            for motivo, frase in tabla.items():
                assert frase.strip() == frase and len(frase) > 20, motivo

    def test_un_motivo_no_es_el_nombre_de_una_clase_de_Python(self):
        """La frase tiene que decir QUÉ PASÓ. `GoogleAPIError` en la
        columna es lo mismo que no tener la columna."""
        for tabla in (feedback.FALLO_DE_LA_CONSULTA,
                      feedback.FALLO_DE_LA_SUBIDA):
            for motivo, frase in tabla.items():
                assert " " in frase, motivo
                for clase in ("Error", "Exception", "google", "Google",
                              "api_core", "Traceback"):
                    assert clase not in frase, (motivo, frase)

    def test_lo_que_no_sabemos_clasificar_cae_en_OTRO_y_nunca_en_nulo(self):
        """`otro` es un motivo como cualquiera: contable y agrupable.

        Si fuera nulo —o si no existiera— el cajón donde se acumula lo que
        nadie clasificó sería invisible, y en seis meses sería la mitad de
        los fallos sin que nadie lo hubiera visto crecer.
        """
        texto = feedback.por_que_fallo(
            feedback.FALLO_DE_LA_CONSULTA, ChirimboloDesalineado())
        assert texto.startswith(
            f"{feedback.MOTIVO_OTRO}{feedback.SEPARADOR_DEL_MOTIVO}")
        assert "[ChirimboloDesalineado]" in texto, (
            "sin el tipo no hay cómo decidir si a la lista le falta un motivo")

    def test_el_motivo_va_PRIMERO_para_que_agrupar_sea_un_SPLIT(self):
        """Lo que la lista cerrada tiene de más contra el texto libre es que
        se puede contar. Si el motivo no estuviera en una posición fija, el
        triage tendría que agrupar con una expresión regular sobre prosa."""
        vistos = set()
        for clase in AJENAS:
            texto = feedback.por_que_fallo(feedback.FALLO_DE_LA_SUBIDA,
                                           clase())
            vistos.add(texto.split(feedback.SEPARADOR_DEL_MOTIVO)[0])
        assert vistos <= set(feedback.MOTIVOS)
        assert len(vistos) >= 5, (
            "ocho excepciones distintas se agruparon en menos de cinco "
            "motivos: la lista no distingue lo que de verdad pasa")

    @pytest.mark.parametrize("clase,esperado", [
        (Forbidden, feedback.MOTIVO_PERMISO),
        (DefaultCredentialsError, feedback.MOTIVO_PERMISO),
        (NotFound, feedback.MOTIVO_NO_EXISTE),
        (TooManyRequests, feedback.MOTIVO_CUOTA),
        (DeadlineExceeded, feedback.MOTIVO_ESPERA),
        (ServiceUnavailable, feedback.MOTIVO_ESPERA),
        (BadRequest, feedback.MOTIVO_RECHAZO),
        (ChirimboloDesalineado, feedback.MOTIVO_OTRO),
    ], ids=lambda x: getattr(x, "__name__", x))
    def test_cada_familia_cae_donde_su_ACCION(self, clase, esperado):
        """El criterio no es que la causa sea distinta: es que quien lee la
        fila haga algo distinto. Por eso una credencial que no está y un
        permiso que falta son el MISMO motivo —los dos mandan a mirar el
        acceso de la cuenta de servicio— y por eso un 503 y una espera
        agotada también: los dos se miran de nuevo y casi siempre no hay
        nada que arreglar.
        """
        assert feedback.motivo_de(clase()) == esperado

    def test_una_subclase_que_todavia_no_existe_cae_donde_su_BASE(self):
        """Se mira el MRO entero. `google-cloud` agrega excepciones con cada
        versión, y una clase nueva bajo `Forbidden` no puede empezar a caer
        en `otro` sin que nadie toque nada."""
        class ForbiddenDeManana(Forbidden):
            pass

        assert feedback.motivo_de(
            ForbiddenDeManana()) == feedback.MOTIVO_PERMISO

    def test_un_tipo_que_no_parece_un_nombre_de_clase_no_se_guarda(self):
        """El tipo es lo único que entra sin ser una frase nuestra. Sale del
        código y no de la respuesta del servidor, pero una clase fabricada
        podría llamarse cualquier cosa, y eso se cierra acá y no confiando.
        """
        falsa = type("Bearer ya29.esto-no-es-un-identificador",
                     (Exception,), {})
        texto = feedback.por_que_fallo(feedback.FALLO_DE_LA_SUBIDA, falsa())
        assert "ya29." not in texto and "Bearer" not in texto, texto
        assert texto.endswith("[?]"), texto

    # ── lo que NO se puede perder ────────────────────────────────────────

    def test_la_respuesta_HTTP_no_cambia(self, banco):
        """El cliente ya recibía un aviso fijo y seguro. Esto es un cambio
        de lo que se GUARDA, y si se le ve desde afuera, se fue de tema."""
        cliente, _d, _a, estado = banco
        estado["almacen"] = AlmacenConCredencial()
        r = cliente().post("/api/feedback", json=opinion(imagen_png=PNG_B64))
        assert r.status_code == 200
        cuerpo = r.json()
        assert set(cuerpo) == {"feedback_id", "guardado", "duplicado",
                               "imagen", "aviso"}
        assert cuerpo["guardado"] is True
        assert cuerpo["imagen"] == "no_guardada"
        assert cuerpo["aviso"] == (
            "El comentario quedó guardado, pero el pantallazo no se pudo "
            "subir. Lo que escribiste no se perdió.")

    def test_el_acuse_del_ancla_roto_tampoco_dice_nada_del_fallo(
            self, monkeypatch):
        """El ancla que no se pudo confirmar no se le cuenta a la persona:
        no es asunto suyo y no hay nada que pueda hacer. Lo que cambia está
        en la fila."""
        _fila, acuse = fila_con_store_que_levanta(monkeypatch, Forbidden())
        assert acuse == {
            "feedback_id": acuse["feedback_id"], "guardado": True,
            "duplicado": False, "imagen": "sin_imagen", "aviso": None}

    def test_el_comentario_se_guarda_igual_con_la_consulta_rota(
            self, monkeypatch):
        fila, _acuse = fila_con_store_que_levanta(
            monkeypatch, ServiceUnavailable())
        assert fila["comentario"] == opinion_de_mencion()["comentario"]
        assert fila["ancla_id"] is None


class TestNuestrosMensajesSiguenIntactos:
    """El otro lado de la regla, y pesa lo mismo.

    **Endurecer esto reduciendo TODO a códigos pierde diagnóstico sin ganar
    seguridad.** Los mensajes que escribimos nosotros ya son seguros —no
    hay nada que contener en un texto que redactamos acá— y son los que
    dicen qué pasó con una precisión que ningún código tiene: cuál
    respuesta, en qué celda, en qué carácter.
    """

    def _fila(self, banco, cuerpo) -> dict:
        cliente, destino, _almacen, _estado = banco
        r = cliente(AUTOR).post("/api/feedback", json=cuerpo)
        assert r.status_code == 200, r.text
        return destino.filas[0]

    def test_la_respuesta_que_no_esta_en_la_celda_se_guarda_TAL_CUAL(
            self, banco):
        fila = self._fila(banco, opinion_de_mencion(
            response_id="r-de-otra-celda"))
        assert fila["ancla_fallo"] == (
            "la respuesta 'r-de-otra-celda' no está en la celda "
            "mutual/gemini")

    def test_el_offset_que_no_es_de_ninguna_mencion_se_guarda_TAL_CUAL(
            self, banco):
        fila = self._fila(banco, opinion_de_mencion(
            pos_char=POS_CHAR_DE_LA_MENCION + 1))
        assert fila["ancla_fallo"] == (
            f"en {RESPUESTA_CON_MENCION!r} no hay ninguna mención de mutual "
            f"en el carácter {POS_CHAR_DE_LA_MENCION + 1}")

    def test_la_pantalla_sin_menciones_se_guarda_TAL_CUAL(self, banco):
        fila = self._fila(banco, opinion_de_mencion(ruta="#/marca/mutual"))
        assert fila["ancla_fallo"] == (
            "señaló una mención desde marca, y las menciones solo se ven en "
            "la celda de una marca en una superficie")

    def test_el_store_sin_run_id_se_guarda_TAL_CUAL(self):
        servicio = feedback.ServicioDeFeedback(
            PanelStoreEstatico(DATOS, run_id=None), destino=DestinoFalso())
        ctx = feedback.Contexto(
            vista="celda", brand_id="mutual", plataforma="gemini",
            reconocida=True)
        op = feedback.leer_opinion(opinion_de_mencion())
        assert servicio._ancla(op, ctx) == (
            None, "el store no declara `run_id`")

    def test_sin_almacen_configurado_el_motivo_sigue_siendo_el_NUESTRO(self):
        """El caso de local. No hay excepción que clasificar —no se llegó a
        intentar— y el motivo es una frase nuestra, no un `otro`.

        El servicio se arma acá y no con `banco` a propósito: el proxy del
        banco se decide al montar la app, y apagarle el almacén después
        hace que LEVANTE en vez de no haber almacén. Son dos caminos
        distintos y este test habla del segundo.
        """
        servicio = feedback.ServicioDeFeedback(
            PanelStoreEstatico(DATOS), destino=DestinoFalso(), almacen=None)
        assert servicio._subir_imagen("f" * 32, PNG) == (
            None, len(PNG), "no hay almacén de imágenes configurado")

    @pytest.mark.parametrize("cuerpo", [
        {"response_id": "r-de-otra-celda"},
        {"pos_char": POS_CHAR_DE_LA_MENCION + 1},
        {"ruta": "#/marca/mutual"},
    ], ids=["otra-celda", "otro-offset", "otra-pantalla"])
    def test_un_mensaje_NUESTRO_no_lleva_motivo_ni_tipo_pegado(
            self, banco, cuerpo):
        """La marca que distingue una frase nuestra de un fallo clasificado.

        Si alguien «endurece» esto prefijándoles un código, la columna deja
        de ser prosa para un humano y los tres casos se vuelven uno solo.
        """
        fila = self._fila(banco, opinion_de_mencion(**cuerpo))
        texto = fila["ancla_fallo"]
        assert feedback.SEPARADOR_DEL_MOTIVO not in texto, texto
        assert not texto.endswith("]"), texto
        assert not any(texto.startswith(m) for m in feedback.MOTIVOS), texto


class TestLaDistincionDeAnclaFalloSeLeeSOLA:
    """«No era sobre una mención» contra «era y no pude confirmar cuál».

    Es la razón por la que la columna existe, y el back-office las va a
    dibujar como dos cosas distintas. Tiene que poder distinguirlas con
    `ancla_fallo` y nada más: si hubiera que cruzar con `ancla_id`, un
    `GROUP BY ancla_fallo` las aplanaría sin que nadie se entere.
    """

    def test_no_era_sobre_una_mencion_es_NULO(self, banco):
        cliente, destino, _a, _e = banco
        cliente(AUTOR).post("/api/feedback", json=opinion())
        assert destino.filas[0]["ancla_fallo"] is None

    @pytest.mark.parametrize("cuerpo", [
        {"response_id": "r-de-otra-celda"},
        {"pos_char": POS_CHAR_DE_LA_MENCION + 1},
        {"response_id": RESPUESTA_SIN_MENCIONES},
        {"ruta": "#/marca/mutual"},
    ], ids=["otra-celda", "otro-offset", "sin-menciones", "otra-pantalla"])
    def test_era_sobre_una_mencion_y_no_se_pudo_confirmar_NO_es_nulo(
            self, banco, cuerpo):
        cliente, destino, _a, _e = banco
        r = cliente(AUTOR).post("/api/feedback",
                                json=opinion_de_mencion(**cuerpo))
        assert r.status_code == 200, r.text
        assert destino.filas[0]["ancla_fallo"]

    def test_con_la_consulta_rota_tampoco_es_nulo(self, monkeypatch):
        """El caso nuevo: la excepción ajena. Clasificarla no puede
        convertirla en un nulo, que es el valor de «no venía al caso»."""
        fila, _acuse = fila_con_store_que_levanta(monkeypatch, Forbidden())
        assert fila["ancla_fallo"] is not None and fila["ancla_fallo"] != ""
