"""El modo local del panel de producto, y por qué no puede llegar a un deploy.

`PANEL_PRODUCTO_DEV_NO_AUTH=1` **desactiva la validación, no la exigencia**:
inyecta un verificador que acepta cualquier token y ata el bind a loopback,
pero no toca `make_require_user`, que sigue exigiendo el header igual que en
producción. Sin `Authorization: Bearer <lo que sea>` la respuesta es 401
también en modo local, así que un `curl` sin header no prueba nada sobre la
bandera: el contraste —401 sin header, 200 con un `Bearer` basura— es el que
sirve, y lo fija `test_la_bandera_NO_abre_las_rutas_sin_credencial`.
Encendida en un despliegue dejaría el ranking de marcas de clientes y las
respuestas crudas accesibles a cualquiera que mande un `Bearer` cualquiera.

Por eso hay **dos barreras independientes a propósito**, y cada una tiene su
propio test: un solo test no puede distinguir si son dos barreras o una.

1. Se levanta en un runtime administrado de Google.
2. El modo local ata a loopback — falla cerrado aunque (1) no detecte nada.

El antecedente no es hipotético: en la POC 1.1 una ruta se saltó el
auth-gate y un informe con nombres de clientes reales quedó accesible con
solo la URL.
"""
from __future__ import annotations

import pytest

from segunlaia.api.firebase import PROVEEDOR_EXIGIDO, proveedor_de_entrada
from segunlaia.api.panel import __main__ as entrada


def _vh(**env):
    return entrada.verificador_y_host(env)


class TestLaBanderaLocalNoPuedeLlegarAUnDespliegue:

    def test_sin_la_bandera_la_auth_es_la_real(self):
        verificador, host = _vh()
        assert verificador is None, (
            "un verificador inyectado sustituye al de Google: sin bandera "
            "tiene que ser None para que `create_panel_app` use el real")
        assert host == "0.0.0.0"

    def test_en_local_funciona_y_ata_a_loopback(self, capsys):
        """El modo local tiene que seguir intacto: es cómo se mira el panel
        de producto sin montar OAuth."""
        verificador, host = _vh(PANEL_PRODUCTO_DEV_NO_AUTH="1")
        assert verificador is not None
        assert host == "127.0.0.1"
        assert verificador("lo-que-sea")["email"].endswith("@ejemplo.org")
        assert verificador("lo-que-sea")["email_verified"] is True
        salida = capsys.readouterr().out
        # El banner es lo que alguien lee al formarse el diagnóstico, así
        # que se le exige la distinción entera, no sólo que diga algo.
        assert "VALIDACIÓN DESACTIVADA" in salida, salida
        assert "SIGUE SIENDO OBLIGATORIO" in salida, (
            "el banner tiene que decir que el header se sigue exigiendo: "
            "«auth desactivada» a secas es la frase que produce el "
            f"diagnóstico equivocado. Salida:\n{salida}")

    def test_el_verificador_local_declara_el_PROVEEDOR_de_entrada(self):
        """Exigir el proveedor agregó un claim a lo que el verificador real exige
        (`firebase.sign_in_provider`), y este dict es la fixture del token
        real: si no lo trajera, estaría mintiendo sobre qué le llega al
        panel.

        **Hoy no hace falta para que el modo local funcione** —ver el test
        de abajo— y por eso conviene decir por qué se declara igual: una
        fixture que miente es una trampa con fecha. El día en que la regla
        del proveedor se mueva a `make_require_user`, o en que una vista
        empiece a leer el claim, un modo local que no lo trae se rompe en la
        máquina de alguien con un síntoma que no se parece a su causa.

        El valor sale de la constante y no de un literal: una copia escrita
        a mano vuelve a abrir la distancia que la constante vino a cerrar.
        """
        verificador, _host = _vh(PANEL_PRODUCTO_DEV_NO_AUTH="1")
        assert proveedor_de_entrada(verificador("lo-que-sea")) == PROVEEDOR_EXIGIDO

    def test_pero_el_modo_local_SUSTITUYE_la_regla_y_no_la_cumple(self):
        """La otra mitad de lo anterior, dicha sin eufemismo: declarar el
        claim no hace que el modo local «pase» la exigencia del proveedor.

        `_verificador_local` no envuelve a `make_firebase_token_verifier`:
        lo reemplaza entero —firma, `audience`, emisor y proveedor—, así que
        nada de lo que devuelva pasa por esa comprobación. La prueba es que
        un verificador inyectado que NO declara el claim entra igual.

        Está fijado a propósito. Si mañana alguien moviera la regla del
        proveedor a `make_require_user`, este test se pondría rojo, y esa es
        exactamente la conversación que hay que tener antes: ahí el modo
        local sí dependería del claim.
        """
        from fastapi.testclient import TestClient

        from segunlaia.api.panel.app import create_panel_app
        from segunlaia.api.panel.store import PanelStoreEstatico
        from tests.api.panel.datos_panel import DATOS

        def sin_el_claim(_token):
            return {"email": "local@ejemplo.org", "email_verified": True}

        c = TestClient(create_panel_app(
            PanelStoreEstatico(DATOS), token_verifier=sin_el_claim))
        assert c.get("/api/categorias",
                     headers={"Authorization": "Bearer local"}).status_code == 200

    @pytest.mark.parametrize("senal", [
        "K_SERVICE", "K_REVISION", "K_CONFIGURATION",
        "CLOUD_RUN_JOB", "CLOUD_RUN_EXECUTION",
        "GAE_ENV", "GAE_SERVICE", "FUNCTION_TARGET", "K_FUNCTION",
    ])
    def test_barrera_1_se_levanta_en_un_runtime_administrado(self, senal):
        """Esas variables las inyecta la plataforma, no la configuración del
        servicio: no se pueden apagar desde un `--set-env-vars`."""
        with pytest.raises(SystemExit, match="runtime administrado"):
            _vh(PANEL_PRODUCTO_DEV_NO_AUTH="1", **{senal: "panel"})

    def test_barrera_2_el_modo_local_NO_PUEDE_escuchar_hacia_afuera(self):
        """La barrera que no depende de saber nada.

        Aunque la detección de la barrera 1 fallara —una plataforma nueva,
        un nombre de variable que Google cambie—, un despliegue con la
        bandera encendida queda **inalcanzable** en vez de abierto: el
        contenedor no escucha en la interfaz por donde entra el tráfico, el
        health check falla y el servicio nunca sirve.

        Este test fija que las dos decisiones —auth y bind— se tomen JUNTAS
        y no se puedan separar en dos ramas, que es exactamente cómo una se
        queda atrás.
        """
        for env in ({}, {"PANEL_PRODUCTO_DEV_NO_AUTH": "1"},
                    {"PANEL_PRODUCTO_DEV_NO_AUTH": "0"},
                    {"PANEL_PRODUCTO_DEV_NO_AUTH": "true"}):
            verificador, host = entrada.verificador_y_host(env)
            sin_auth = verificador is not None
            assert sin_auth == (host == entrada._LOOPBACK), (
                f"con env={env} la auth y el bind se separaron: "
                f"sin_auth={sin_auth}, host={host}")
            assert sin_auth or host == "0.0.0.0", (
                f"con env={env} hay auth real pero el bind no es el de "
                f"producción: host={host}")

    def test_solo_el_valor_exacto_1_la_enciende(self):
        """`true`, `yes` o `1 ` no la encienden. Una bandera que se prende
        con cualquier cosa se prende sola."""
        for valor in ("true", "TRUE", "yes", "si", "0", "", " 1", "1 ", "01"):
            verificador, host = entrada.verificador_y_host(
                {"PANEL_PRODUCTO_DEV_NO_AUTH": valor})
            assert verificador is None, valor
            assert host == "0.0.0.0", valor

    def test_el_entorno_administrado_se_detecta_aunque_no_haya_bandera(self):
        assert entrada.entorno_administrado({}) is None
        assert entrada.entorno_administrado({"K_SERVICE": "panel"}) == "K_SERVICE"
        # Vacío no cuenta: una variable declarada sin valor no es una señal.
        assert entrada.entorno_administrado({"K_SERVICE": ""}) is None

    def test_la_bandera_nombra_a_ESTE_panel_y_no_al_otro(self):
        """En el repo conviven dos servicios con front propio. La bandera
        del panel de avance es `MAQUETA_DEV_NO_AUTH`; confundirlas es el
        riesgo real, así que la de acá tiene que nombrar al producto.

        Y la de la maqueta NO puede encender esta: un `--set-env-vars` del
        servicio equivocado no debe desactivar la auth de este panel.
        """
        assert entrada.BANDERA_LOCAL == "PANEL_PRODUCTO_DEV_NO_AUTH"
        assert "MAQUETA" not in entrada.BANDERA_LOCAL
        verificador, host = _vh(MAQUETA_DEV_NO_AUTH="1")
        assert verificador is None and host == "0.0.0.0"

    def test_el_mensaje_de_aborto_dice_qué_señal_lo_detectó_y_qué_hacer(self):
        """Un `SystemExit` sin explicación manda a alguien a leer el código
        en el peor momento: un deploy que no arranca."""
        with pytest.raises(SystemExit) as exc:
            _vh(PANEL_PRODUCTO_DEV_NO_AUTH="1", K_REVISION="panel-00007-abc")
        msg = str(exc.value)
        assert "K_REVISION" in msg, "no dice qué señal lo detectó"
        assert entrada.BANDERA_LOCAL in msg, "no dice qué variable hay que sacar"


class TestLaAppReportaSiLaAuthEstaDesactivada:
    """El front necesita saberlo: sin esto se queda esperando para siempre
    una credencial de Google que en modo local nadie va a darle.

    Es un REPORTE, no un interruptor: `create_panel_app` no lee ninguna
    variable de entorno, y quien decide sigue siendo `verificador_y_host`.
    """

    def _cfg(self, **kw):
        from fastapi.testclient import TestClient

        from segunlaia.api.panel.app import create_panel_app
        from segunlaia.api.panel.store import PanelStoreEstatico

        app = create_panel_app(PanelStoreEstatico({}), **kw)
        return TestClient(app).get("/auth/config").json()

    def test_con_el_verificador_real_dice_que_la_auth_esta_puesta(self):
        assert self._cfg()["auth_desactivada"] is False

    def test_con_un_verificador_inyectado_lo_declara(self):
        cfg = self._cfg(token_verifier=entrada._verificador_local)
        assert cfg["auth_desactivada"] is True

    def test_no_lleva_ni_un_dato_de_cliente(self):
        """Es público por necesidad —sin login no hay token, y sin token no
        se puede pedir la configuración del login— así que se revisa."""
        cfg = self._cfg()
        # Modificado (seguridad, 2026-11-24, modo público): `publico` dice si
        # ESTE host se lee sin sesión; no dice nada de cuentas de fuera.
        # Modificado (paquete de datos): `con_respuestas` dice si el panel
        # sirve respuestas completas, no nada de un cliente.
        assert set(cfg) == {"firebase", "hosted_domain", "auth_desactivada",
                            "nota_dominio", "publico", "con_respuestas"}
        assert cfg["hosted_domain"] == "ejemplo.org"
        # La configuración web de Firebase es pública por diseño —viaja en el
        # bundle de cualquier app web de Firebase— pero igual se enumera: lo
        # que se revisa es que no se cuele NADA MÁS por esta puerta.
        assert set(cfg["firebase"]) == {
            "apiKey", "authDomain", "projectId",
            "messagingSenderId", "appId"}

    def test_la_bandera_NO_abre_las_rutas_sin_credencial(self):
        """Modo local no es modo abierto: el header sigue siendo obligatorio.
        Lo que cambia es QUIÉN verifica el token, no si hay que mandarlo.

        El store lleva datos y no va vacío: una selección sin filas es un
        error declarado (`store.SeleccionVacia`, 500) y entonces el 200 de
        abajo no se podría pedir — se confundiría «la credencial abre» con
        «además hay datos», que son dos cosas.
        """
        from fastapi.testclient import TestClient

        from segunlaia.api.panel.app import create_panel_app
        from segunlaia.api.panel.store import PanelStoreEstatico
        from tests.api.panel.datos_panel import DATOS

        c = TestClient(create_panel_app(
            PanelStoreEstatico(DATOS), token_verifier=entrada._verificador_local))
        assert c.get("/api/categorias").status_code == 401
        assert c.get(
            "/api/categorias", headers={"Authorization": "Bearer local"}
        ).status_code == 200
