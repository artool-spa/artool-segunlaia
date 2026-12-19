"""Arranque del panel de producto.

    python -m segunlaia.api.panel

Lee `PORT` (Cloud Run). El login es **Firebase Auth** del proyecto
`mi-proyecto` (ver `segunlaia/api/firebase.py`) y no hay nada que
configurar para que funcione. Al probarlo a mano, **abre
`http://localhost:PUERTO`, no `127.0.0.1`**: para Firebase son orígenes
distintos y el autorizado es `localhost`.

Para mirar el panel en un navegador local sin pasar por el login existe
`PANEL_PRODUCTO_DEV_NO_AUTH=1`. **Desactiva la validación, no la
exigencia**: el header `Authorization: Bearer <lo que sea>` se sigue
exigiendo igual que en producción —el 401 lo pone `make_require_user`
antes de llamar a verificador alguno— y lo que la bandera cambia es QUIÉN
valida ese token. Un `curl` sin header devuelve 401 con bandera y sin
ella, así que no prueba nada sobre la bandera.

**No es un interruptor suelto**: el verificador y el bind se deciden
juntos en `verificador_y_host`, y esa bandera encendida en un despliegue
aborta el arranque o deja el servicio inalcanzable. Ver el docstring de
esa función.

El nombre de la variable dice `PANEL_PRODUCTO` a propósito: la bandera de un
servicio no debe poder encender la de otro.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from segunlaia import entorno as _entorno
from segunlaia.api.auth import correo_local, valores_del_modo_local
from segunlaia.api.firebase import PROVEEDOR_EXIGIDO
from segunlaia.api.panel import cache as cache_mod
from segunlaia.api.panel import pin as pin_mod
from segunlaia.api.panel.pin import TOKEN_NULL  # noqa: F401 — se importa desde aquí
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel import store as store_mod
from segunlaia.api.panel.vistas import DIMENSION_CONFIABILIDAD
from segunlaia.api.panel.store import (
    CONFIANZA_UMBRAL,
    DIMENSION,
    BigQueryPanelStore,
)

# Señales de que el proceso corre en un runtime ADMINISTRADO de Google.
# Cloud Run las inyecta siempre; no dependen de cómo se haya configurado el
# servicio, así que no se pueden "olvidar" ni apagar desde un `--set-env-vars`.
_SENALES_DE_DESPLIEGUE = (
    "K_SERVICE", "K_REVISION", "K_CONFIGURATION",   # Cloud Run (servicio)
    "CLOUD_RUN_JOB", "CLOUD_RUN_EXECUTION",         # Cloud Run (job)
    "GAE_ENV", "GAE_SERVICE",                       # App Engine
    "FUNCTION_TARGET", "K_FUNCTION",                # Cloud Functions
)

# El modo local es SIEMPRE loopback. La constante existe para que el host y
# el verificador no se puedan separar en dos sitios del código: se deciden
# juntos, en una función, y hay un test que exige que sigan juntos.
_LOOPBACK = "127.0.0.1"

BANDERA_LOCAL = "PANEL_PRODUCTO_DEV_NO_AUTH"


def entorno_administrado(env) -> str | None:
    """La primera señal de runtime administrado que aparezca, o None."""
    return next((k for k in _SENALES_DE_DESPLIEGUE if env.get(k)), None)


def verificador_y_host(env) -> tuple:
    """Decide auth y bind JUNTOS. Es lo que hace la guarda estructural.

    `PANEL_PRODUCTO_DEV_NO_AUTH=1` **desactiva la validación, no la
    exigencia**, para poder mirar el panel de producto en un navegador
    local sin pasar por el login. Hace dos cosas y sólo dos: ata el bind a
    loopback e inyecta `_verificador_local`, que acepta CUALQUIER token.
    Lo que **no** toca es `make_require_user` (`segunlaia/api/auth.py:99`),
    que sigue exigiendo el header igual que en producción: sin
    `Authorization: Bearer <lo que sea>` la respuesta es 401 también en
    modo local, porque ese 401 sale antes de llamar a verificador alguno.
    Por eso la forma correcta de comprobar que la bandera está encendida es
    el contraste —401 sin header, 200 con un `Bearer` basura—, no un `curl`
    pelado. Si eso llegara encendido a un despliegue, el panel entero —el
    ranking de marcas de clientes reales y el drill-down hasta la respuesta
    cruda— quedaría abierto a cualquiera que mande un `Bearer` cualquiera.

    Por eso hay **dos barreras, independientes a propósito**:

    1. **Se levanta** si detecta un runtime administrado de Google. Esas
       variables las inyecta la plataforma, no la configuración del
       servicio, así que no se pueden apagar desde el `--set-env-vars`.

    2. **El modo local es loopback y punto.** Aunque la detección fallara
       —una plataforma nueva, un nombre de variable que Google cambie— un
       despliegue con la bandera encendida queda **inalcanzable**, no
       abierto: el contenedor no escucha en la interfaz por la que entra el
       tráfico, así que el health check falla y el servicio nunca sirve.

    La segunda es la que importa. La primera depende de conocer los nombres
    que usa Google; la segunda no depende de saber nada. Falla cerrado en
    vez de abierto.

    El antecedente no es hipotético: en la POC 1.1 una ruta no pasaba por el
    auth-gate que la app sí tenía, y un informe con nombres de clientes
    reales quedó accesible con solo la URL.

    **Esto no toca la auth real.** Sin la bandera devuelve `None`, que es lo
    que hace a `create_panel_app` usar el verificador de Firebase. Eso ya se
    cumplió una vez: el login pasó de Google Identity Services a Firebase y
    este modo local no cambió ni una línea, porque lo único que inyecta es un
    verificador propio en el camino que ya existe.
    """
    if env.get(BANDERA_LOCAL) != "1":
        return None, "0.0.0.0"

    señal = entorno_administrado(env)
    if señal:
        raise SystemExit(
            f"{BANDERA_LOCAL}=1 en un runtime administrado (detectado por "
            f"`{señal}`). Esa bandera desactiva la validación del token "
            "del panel de producto —no la exigencia del header—: encendida "
            "en un despliegue deja el ranking de marcas de clientes y las "
            "respuestas crudas accesibles a cualquiera que mande un `Bearer` "
            "cualquiera. Se aborta el arranque a propósito — saque la "
            "variable del servicio."
        )

    print("=" * 72)
    # Este cartel es el único de los cinco lugares que alguien lee EN EL
    # MOMENTO de formarse el diagnóstico, así que nombra la distinción
    # entera: decir «auth desactivada» a secas es lo que manda a probar con
    # un `curl` pelado, ver un 401 y concluir que la guarda se rompió.
    print(f"  PANEL DE PRODUCTO EN MODO LOCAL: VALIDACIÓN DESACTIVADA ({BANDERA_LOCAL}=1)")
    print("  Se acepta CUALQUIER token, pero el header `Authorization: Bearer`")
    print("  SIGUE SIENDO OBLIGATORIO: sin él la respuesta es 401 igual que en")
    print("  producción, así que un `curl` sin header no prueba esta bandera.")
    print(f"  Solo {_LOOPBACK}. Un despliegue con esto encendido no arranca.")
    print("=" * 72)
    return _verificador_local, _LOOPBACK


def _verificador_local(_token: str) -> dict:
    """Los claims que el modo local pone en lugar de los de Firebase.

    Declara `firebase.sign_in_provider` desde ese cambio. **Hoy no hace falta
    para que el modo local funcione**, y conviene decirlo con todas las
    letras: la exigencia del proveedor vive dentro de
    `make_firebase_token_verifier` (`segunlaia/api/firebase.py`), y este
    verificador no la envuelve — la SUSTITUYE, igual que sustituye la firma,
    el `audience` y el emisor. Nada de lo que se devuelva acá pasa por esa
    comprobación.

    Se declara igual, y por una razón: este dict es una fixture del token
    real, y una fixture que miente es una trampa con fecha. El día en que la
    regla del proveedor se mueva a `make_require_user`, o en que una vista
    empiece a leer el claim, un modo local que no lo trae se rompe en la
    máquina de alguien con un síntoma que no se parece a su causa. Cuesta una
    línea ahora.

    **No toca ninguna de las dos barreras** de `verificador_y_host`: el aborto
    en un runtime administrado y el bind a loopback se siguen decidiendo allá
    arriba, juntos, y sin mirar este valor.
    """
    return {
        "email": correo_local(),
        "email_verified": True,
        "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO},
    }

# Firebase trata `localhost` y `127.0.0.1` como ORÍGENES DISTINTOS, y los
# dominios autorizados del proyecto traen `localhost` pero no la IP. El
# servidor local ata a `127.0.0.1` —está bien, `localhost` resuelve ahí— pero
# el navegador TIENE que abrirse en `http://localhost:PUERTO`. Con la IP el
# login falla con `auth/unauthorized-domain` y el mensaje no dice que el
# problema sea la URL de la barra.
_NOTA_LOCALHOST = (
    "  Para probar el login REAL abre http://localhost:{puerto} — con "
    "127.0.0.1\n  Firebase responde auth/unauthorized-domain: para él son "
    "orígenes distintos\n  y el autorizado es `localhost`."
)


def avisar_de_localhost(env, puerto: int) -> None:
    """Imprime la nota de `localhost` cuando se corre a mano en una máquina.

    Se calla en un runtime administrado —ahí nadie abre un navegador contra
    este proceso— y se calla en el modo sin auth, que ya imprime su propio
    cartel y donde no hay login de Firebase que pueda fallar.
    """
    if entorno_administrado(env):
        return
    # `flush` porque el orden importa: uvicorn escribe su banner por stderr,
    # que no se bufferea, y esto va por stdout, que SÍ se bufferea cuando la
    # salida no es una terminal. Sin el flush, el aviso aparece DESPUÉS del
    # «Uvicorn running on…» en cuanto alguien redirige el log a un archivo —y
    # un aviso que existe para leerse antes de abrir el navegador no puede
    # depender de cómo se lanzó el proceso. Medido: pasa.
    print(_NOTA_LOCALHOST.format(puerto=puerto), flush=True)



def _supresiones_del_entorno(env) -> str | None:
    """`SUPRESIONES_VERSION` del entorno (ver `pin.supresiones_del_entorno`)."""
    return pin_mod.supresiones_del_entorno(env)


def _firestore_del_entorno(env):
    """El cliente de Firestore del proyecto, uno para C16 y C23, o `None` si
    no se puede crear (cada consumidor dice qué hace sin él)."""
    try:
        return _entorno.firestore_de_datos(env)
    except Exception:  # noqa: BLE001 - lo informa quien lo usa
        return None


def lista_del_entorno(cliente):
    """La lista editable de rubros publicados (`publicados.py`) sobre el
    cliente de Firestore del proyecto, o `None` sin cliente: los stores usan
    `CATEGORIAS_LISTADAS`."""
    if cliente is None:
        return None
    from segunlaia.api.panel import publicados, vocabulario

    return publicados.ListaPublicada(
        publicados.leer_de_firestore(cliente),
        semilla=lambda: store_mod.CATEGORIAS_LISTADAS,
        nombre=vocabulario.nombre_de_categoria)


def lectura_local_tolerante(env) -> bool:
    """Modo local (`PANEL_PRODUCTO_DEV_NO_AUTH=1`) fuera de un runtime
    administrado: una lectura de Firestore que falla se toma como «nada
    guardado» en vez de responder 500.

    Es el caso de un proyecto propio recién creado, que tiene BigQuery pero no
    una base de Firestore: el cliente se crea con las credenciales locales y
    la lectura falla. Las fuentes citadas y la zona cualitativa salen de
    BigQuery; lo que vive en Firestore (los sitios oficiales y las decisiones
    de moderación) queda vacío. Desplegado, la lectura fallida sigue fallando
    cerrado: este criterio mira la señal del runtime además de la bandera.
    """
    return env.get(BANDERA_LOCAL) == "1" and entorno_administrado(env) is None


def _vacio_si_falla(leer, vacio, que: str):
    """`leer` que, si lanza, avisa una vez y devuelve `vacio`."""
    avisado = []

    def tolerante(*a):
        try:
            return leer(*a)
        except Exception as e:  # noqa: BLE001 - solo en el modo local
            if not avisado:
                avisado.append(True)
                print(f"AVISO: modo local sin Firestore legible ({type(e).__name__}); "
                      f"{que} quedan vacías.", file=sys.stderr)
            return vacio
    return tolerante


def _oficiales_del_entorno(env, cliente=None):
    """La copia en memoria de los sitios y cuentas oficiales (C16).

    Si no se puede crear el cliente de Firestore (p. ej. un entorno local sin
    credenciales) devuelve `None`: la ficha de la marca sigue entera y solo la
    sección de fuentes dice que no está disponible. En el modo local
    (`lectura_local_tolerante`), sin Firestore la copia queda vacía: la sección
    de fuentes se sirve desde BigQuery sin marcar sitios oficiales.
    """
    from segunlaia.api.panel import origenes

    tolerante = lectura_local_tolerante(env)
    try:
        if cliente is None:
            cliente = _entorno.firestore_de_datos(env)
        cargar = origenes.cargar_de_firestore(cliente)
        if tolerante:
            cargar = _vacio_si_falla(cargar, [], "las fuentes oficiales")
        return origenes.OficialesEnCache(cargar)
    except Exception as e:  # noqa: BLE001 - degradar, no caerse al arrancar
        if tolerante:
            print("AVISO: modo local sin Firestore; las fuentes se muestran sin sitios oficiales.")
            return origenes.OficialesEnCache(lambda: [])
        print(f"AVISO: sin acceso a Firestore; la sección de fuentes no estará disponible ({type(e).__name__}).")
        return None


def fotos_del_entorno(env, bq_cliente):
    """Las fotos de las fichas de lugar de AI Mode (`fotos_lugares.py`), o
    `None` sin `PLACES_API_KEY`: el modo local y los tests nunca llaman a
    Google Places."""
    from segunlaia.api.panel import fotos_lugares

    return fotos_lugares.del_entorno(env, bq_cliente, _entorno.proyecto(env),
                                     _entorno.dataset(env))


def decisiones_del_entorno(cliente, local: bool, env=None):
    """Las decisiones del administrador sobre la zona cualitativa (C23), con
    su caché por documento, sobre el cliente de Firestore del proyecto.

    Sin cliente, el panel desplegado arranca con un lector que siempre falla:
    la zona cualitativa no se sirve (falla cerrado: un ítem oculto no aparece
    por una falla). Solo en el modo local (`local`) se sigue sin decisiones, y
    solo ahí, fuera de un runtime administrado (`lectura_local_tolerante`), una
    lectura que falla cuenta como «sin decisiones».
    """
    from segunlaia.api.panel import decisiones_cualitativa as dec

    if cliente is not None:
        leer = dec.leer_de_firestore(cliente)
        if local and lectura_local_tolerante(os.environ if env is None else env):
            leer = _vacio_si_falla(leer, None, "las decisiones de moderación")
        return dec.DecisionesEnCache(leer)
    print("AVISO: sin acceso a Firestore; la zona cualitativa no estará disponible.",
          file=sys.stderr)
    return None if local else dec.sin_acceso("sin cliente de Firestore")


_DE_LA_BASE = object()


def store_de_recomendacion(cli, base: BigQueryPanelStore, lista=None,
                           categorias_listadas=_DE_LA_BASE):
    """El store de la dimensión de recomendación, con el MISMO pin que la
    Visibilidad, o `None` mientras su fórmula no esté fijada
    (`FORMULA_VERSION_RECOMENDACION`): la ficha dice «sin datos» y el panel
    arranca igual. Sin `categorias_listadas`, las de `base`. `_stores` las
    pasa explícitas: con `lista`, leerlas de `base` leería Firestore al
    arrancar."""
    try:
        store_mod.formula_version_de(
            store_mod.DIMENSION_RECOMENDACION, base.escenario_pesos,
            base.confianza_umbral)
    except store_mod.PinSinFormula:
        return None
    if categorias_listadas is _DE_LA_BASE:
        categorias_listadas = base.categorias_listadas
    return BigQueryPanelStore(
        cli,
        run_id=base.run_id,
        matcher_version=base.matcher_version,
        escenario_pesos=base.escenario_pesos,
        dimension=store_mod.DIMENSION_RECOMENDACION,
        confianza_umbral=base.confianza_umbral,
        supresiones_version=base.supresiones_version,
        categorias_listadas=categorias_listadas,
        lista=lista,
    )


def logos_del_bucket_del_entorno(env, cliente=None):
    """El lector de los logos del bucket del back-office, o `None` sin bucket.

    Sin `BUCKET_DE_LOGOS` el panel usa solo los logos del repositorio. Si no se
    puede crear el cliente de Storage, arranca igual sin ellos (el logo es
    decoración): el aviso queda en el log. Con bucket, lista una vez al
    arrancar (el panel renueva el listado cada 120 s).
    """
    from segunlaia.api.panel.logos_bucket import LogosDelBucket

    bucket = (env.get("BUCKET_DE_LOGOS") or "").strip()
    if not bucket:
        return None
    try:
        if cliente is None:
            from google.cloud import storage

            cliente = lambda: storage.Client(  # noqa: E731
                project=_entorno.proyecto(env))
        lector = LogosDelBucket(cliente(), bucket)
        lector.cantidad()          # calienta el listado
        # Los bytes se bajan aparte, sin retrasar el arranque: una instancia
        # nueva con la caché vacía tardaba ≈ 1 s por logo en la primera visita.
        lector.precalentar_en_segundo_plano()
        return lector
    except Exception as e:  # noqa: BLE001 - los logos no tumban el arranque
        print(f"AVISO: sin acceso al bucket de logos; el panel usa solo los "
              f"del repositorio ({type(e).__name__}).", file=sys.stderr)
        return None


def catalogo_de_logos(env, cliente=None) -> CatalogoLogos:
    """El catálogo de logos: los del bucket del back-office primero, después
    los del repositorio y por último el monograma."""
    return CatalogoLogos.desde_yaml(
        env.get("BRAND_LOGOS", "data/brand_logos.yaml"),
        raiz_archivos=env.get("LOGOS_DIR", "assets/logos"),
        bucket=logos_del_bucket_del_entorno(env, cliente=cliente),
    )


class _ResolutorLocal:
    """Los roles del modo local: la cuenta local entra al panel; ninguna otra."""

    def roles_de(self, correo: str) -> frozenset:
        from segunlaia.api.roles import ROL_PANEL

        return frozenset({ROL_PANEL}) if correo == correo_local() else frozenset()


def resolutor_de_roles(env, token_verifier=None):
    """Quién de fuera de @ejemplo.org entra al panel: el resolutor de
    `segunlaia_roles` (`segunlaia/api/roles.py`).

    **Con la auth real se construye siempre, o el panel no arranca.**
    `make_resolutor_de_roles` exige proyecto (`ROLES_GCP_PROJECT`,
    `GCP_PROJECT` o `GOOGLE_CLOUD_PROJECT`) y credenciales, y lanza al
    construir si falta alguno. Un panel que arrancara sin resolutor dejaría
    afuera a todas las cuentas dadas de alta con cara de «no tienes
    acceso»: el error se trasladaría del despliegue a la persona.

    **En el modo local (`token_verifier` inyectado) no se consulta
    Firestore.** La identidad local es `local@<dominio>` (`ejemplo.org` si no hay
    `DOMINIO_PERMITIDO`) y el modo local
    tiene que poder correr sin credenciales: se le da el rol del panel a
    esa única cuenta, que es la que `_verificador_local` fabrica.
    """
    if token_verifier is not None:
        return _ResolutorLocal()
    from segunlaia.api.roles import make_resolutor_de_roles

    return make_resolutor_de_roles(env=env)


def _stores(cli, pin, categorias_listadas, lista=None):
    """Los tres stores del panel (Visibilidad, Confiabilidad, Recomendación),
    con el mismo pin, las mismas `categorias_listadas` y su caché. Con
    `lista` (la lista editable de producción, `publicados.py`), la MISMA para
    las tres: una publicación no puede verse en una sola dimensión.

    **Los defaults salen de `store.py`, no se repiten acá.** Eran una
    cuarta copia de la selección —`"alias-v2"` escrito en esta línea— y
    sobrevivieron a la migración sin que ningún test los mirara: el panel
    arrancó pidiéndole a la tabla nueva una huella con el matcher viejo.
    Lo destapó `SeleccionVacia` en el primer arranque, que es exactamente
    para lo que está."""
    store = BigQueryPanelStore(
        cli,
        run_id=pin.run_id,
        matcher_version=pin.matcher_version,
        escenario_pesos=pin.escenario_pesos,
        dimension=os.environ.get("DIMENSION", DIMENSION),
        confianza_umbral=os.environ.get("CONFIANZA_UMBRAL", CONFIANZA_UMBRAL),
        supresiones_version=pin.supresiones_version,
        extractor_version=pin.extractor_version,
        categorias_listadas=categorias_listadas,
        lista=lista,
    )
    # La Confiabilidad se sirve con el MISMO pin que la Visibilidad: otra
    # instancia del store, otra dimensión (y, por ella, otra fórmula).
    store_conf = BigQueryPanelStore(
        cli,
        run_id=store.run_id,
        matcher_version=store.matcher_version,
        escenario_pesos=store.escenario_pesos,
        dimension=DIMENSION_CONFIABILIDAD,
        confianza_umbral=store.confianza_umbral,
        supresiones_version=store.supresiones_version,
        categorias_listadas=categorias_listadas,
        lista=lista,
    )
    store_rec = store_de_recomendacion(cli, store, lista=lista,
                                       categorias_listadas=categorias_listadas)
    # Lo que leen la portada y la ficha se guarda en memoria unos minutos
    # (`cache.py`): las cifras son las mismas, solo cambia cuándo se consultan.
    segundos = cache_mod.segundos_del_entorno(os.environ)
    return tuple(
        cache_mod.PanelStoreEnCache(x, segundos=segundos) if x is not None else None
        for x in (store, store_conf, store_rec))


def construir(token_verifier=None):
    """El panel entero: una aplicación para el sitio público y otra para los
    hosts con login, elegidas por el `Host` (ver `por_host.py`).

    * Sitio público (`PORTADA_PUBLICA_HOSTS`): solo `CATEGORIAS_LISTADAS`,
      sin grupos.
    * Hosts con login: todas las categorías y los grupos.

    Cada una con sus propios stores y su propia caché; lo que no depende de
    las categorías (logos, jerarquía, roles, oficiales, decisiones, medios,
    fotos) se comparte."""
    from google.cloud import bigquery

    from segunlaia.api.panel import portada as portada_mod
    from segunlaia.api.panel.por_host import PanelPorHost

    cli = bigquery.Client(project=_entorno.proyecto())
    pin = pin_mod.pin_del_entorno(os.environ)
    firestore_cli = _firestore_del_entorno(os.environ)
    # Qué rubros publica el sitio público: la lista editable de producción
    # (`publicados.py`), solo para sus stores. Los hosts con login sirven
    # todas las categorías y no la leen.
    lista = lista_del_entorno(firestore_cli)
    publicos = _stores(cli, pin, store_mod.CATEGORIAS_LISTADAS, lista=lista)
    internos = _stores(cli, pin, None)
    logos = catalogo_de_logos(os.environ)
    origenes = [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]
    # La jerarquía de grupos sale de la config de marcas. Si el YAML tiene un
    # ciclo o una madre que no existe, falla AL ARRANCAR y no en la primera
    # ficha de un grupo.
    jerarquia = Jerarquia.desde_yaml(
        Path(os.environ.get("BRANDS_ALPHA", "data/brands.alpha.yaml")),
        Path(os.environ.get("CATEGORIES_ALPHA", "data/categories.alpha.yaml")),
    )
    # Una sola lista de hosts públicos para las dos aplicaciones y para el
    # despachador: si discreparan, un host podría caer en la aplicación que
    # no le corresponde. Mal escrita, el servicio no arranca.
    hosts_publicos = portada_mod.hosts_publicos()
    comunes = dict(
        resolutor=resolutor_de_roles(os.environ, token_verifier),
        jerarquia=jerarquia,
        oficiales=_oficiales_del_entorno(os.environ, cliente=firestore_cli),
        decisiones_cualitativa=decisiones_del_entorno(
            firestore_cli, local=token_verifier is not None),
        logos=logos,
        logos_dir=os.environ.get("LOGOS_DIR", "assets/logos"),
        token_verifier=token_verifier,
        cors_origins=origenes or None,
        # En modo local (verificador inyectado) nunca se llama a Places,
        # aunque la llave esté en el entorno: cada foto se cobra.
        fotos=(None if token_verifier is not None
               else fotos_del_entorno(os.environ, cli)),
        hosts_portada_publica=hosts_publicos,
    )

    def app_con(stores, **extra):
        store, store_conf, store_rec = stores
        return create_panel_app(store, store_confiabilidad=store_conf,
                                store_recomendacion=store_rec,
                                **comunes, **extra)

    # Panel interno de una medición (detrás del back-office): `PREFIJO_BASE`
    # y `MODO_INTERNO`, solo para la aplicación de los hosts con login. Mal
    # escritas, el servicio no arranca (`app.interno_del_entorno`).
    from segunlaia.api.panel import candidatos as candidatos_mod
    from segunlaia.api.panel.app import interno_del_entorno

    # Los candidatos a publicar (editables por Administración) son solo de la
    # aplicación interna; sin cliente de Firestore, la constante del código.
    return PanelPorHost(
        publica=app_con(publicos),
        interna=app_con(internos, solo_hosts_internos=True,
                        candidatos=candidatos_mod.del_entorno(firestore_cli),
                        **interno_del_entorno(os.environ)),
        hosts_publicos=hosts_publicos)


def _verificador_sin_cuentas(_token: str) -> dict:
    """El verificador del panel de un paquete de datos: no acepta ningún
    token. Nadie entra con una cuenta; todo se lee como anónimo.

    Es lo contrario de `_verificador_local`, que identifica a cualquiera como
    `local@<dominio>`: con el dominio de la organización configurado, esa identidad es
    `es_de_la_organizacion` y vería lo privado. Un paquete no trae nada privado, pero
    quien lo levanta tampoco debe poder pedirlo. Lo que se lee sin sesión
    son las rutas de `RUTAS_ABIERTAS`; el resto (opinar, `/auth/puerta`)
    contesta 401."""
    raise ValueError("el panel de un paquete de datos no admite cuentas")


def construir_desde_paquete(carpeta, env=None):
    """El panel de un paquete de datos (`docs/PAQUETE_DE_DATOS.md`), sin
    BigQuery, Firestore ni Storage.

    - Los tres almacenes salen de la carpeta (`paquete/carga.py`), que se
      valida entera antes de leerla; los rubros listados son los del
      manifiesto.
    - Las fuentes oficiales salen de `comunes/oficiales.json`.
    - `decisiones_cualitativa=None` **porque las decisiones ya vienen
      aplicadas**: la zona cualitativa del paquete se calculó con ellas y el
      panel la sirve tal cual (`cualitativa_precalculada`). No es el «modo
      local sin decisiones» de `decisiones_del_entorno`.
    - `fotos=None`, sin medios ni logos del bucket, `con_respuestas=False`.
    - No lee la jerarquía de marcas del repositorio (`BRANDS_ALPHA`): todo
      lo que el panel público muestra sale del paquete.
    - Los rubros se nombran como el manifiesto (`rubros[].nombre`); el YAML
      del repositorio solo para lo que el manifiesto no nombre.
    - Todo host es público y nadie entra con una cuenta
      (`_verificador_sin_cuentas`): quien lo levanta lee como anónimo.

    No se enciende en un runtime administrado (Cloud Run y compañía), igual
    que `PANEL_PRODUCTO_DEV_NO_AUTH`: es para mirar un paquete en una
    máquina. `construir()` no cambia."""
    env = os.environ if env is None else env
    señal = entorno_administrado(env)
    if señal:
        raise SystemExit(
            f"El panel de un paquete de datos no arranca en un runtime "
            f"administrado (detectado por `{señal}`): es para levantarlo en "
            "una máquina, sin cuentas y con todos los hosts públicos.")
    from segunlaia.api.panel import origenes
    from segunlaia.api.panel.paquete.carga import cargar_paquete

    paquete = cargar_paquete(carpeta)
    oficiales = origenes.OficialesEnCache(
        lambda: [dict(d) for d in paquete.oficiales])
    return create_panel_app(
        paquete.visibilidad,
        store_confiabilidad=paquete.confiabilidad,
        store_recomendacion=paquete.recomendacion,
        token_verifier=_verificador_sin_cuentas,
        resolutor=None,
        # Sin la jerarquía del repositorio: lo que el panel público toma de
        # ella sale del paquete (nombres de las filas, grupos de
        # `grupos.json`, redirecciones), y un paquete de otra medición no
        # puede verse distinto según el YAML de quien lo levanta.
        jerarquia=Jerarquia(),
        oficiales=oficiales,
        decisiones_cualitativa=None,
        fotos=None,
        logos=CatalogoLogos.desde_yaml(
            env.get("BRAND_LOGOS", "data/brand_logos.yaml"),
            raiz_archivos=env.get("LOGOS_DIR", "assets/logos")),
        logos_dir=env.get("LOGOS_DIR", "assets/logos"),
        portada_publica=True,
        con_respuestas=False,
        nombres_de_categoria=paquete.nombres_de_rubro,
    )


def main() -> None:
    import uvicorn

    _entorno.prohibir_proyecto_publico(os.environ, interno=_entorno.modo_interno())
    verificador, host = verificador_y_host(os.environ)
    puerto = int(os.environ.get("PORT", "8080"))
    if verificador is None:
        avisar_de_localhost(os.environ, puerto)
    else:
        # Modo local (loopback, sin credenciales): valores neutros para el
        # dominio, el admin y el contacto. El camino real los exige.
        valores_del_modo_local(os.environ)
    uvicorn.run(construir(token_verifier=verificador), host=host, port=puerto)


if __name__ == "__main__":
    main()
