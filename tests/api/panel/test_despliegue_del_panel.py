"""la mitad FIJAR: la configuración de despliegue versionada.

`despliegue/service.panel.yaml` es el estado completo del servicio de Cloud Run del
panel de producto. Lo que se comprueba acá es que diga, explícitamente, las
cosas que se fijan en el despliegue: las tres variables de la medición, el ingress, el
techo de instancias y la cuenta de servicio.

**Por qué un test sobre un archivo de configuración.** Porque este archivo
no se ejecuta en la suite: se aplica a mano, una vez, y de ahí en adelante
nadie vuelve a leerlo hasta el día en que algo anda mal. Una variable que se
borra en un merge, un `serviceAccountName` que se cae al reindentar o un
`ingress` que alguien saca «para probar» no rompen nada visible — dejan el
panel desplegado con otra configuración de la que el repo declara, que es
exactamente el modo de falla que fijar la medición vino a cerrar.

**Lo que este archivo exige de los tres valores.** Solo `MATCHER_VERSION`
tiene que ser igual a la constante de `store.py` (2026-10-10): los tests de
lectura viva leen la constante, no este YAML, y con los dos desacoplados
vigilaban un pin que producción ya no usaba. `RUN_ID` y `ESCENARIO_PESOS`
siguen desacoplados a propósito: pinear el panel a una corrida estable
mientras scoring avanza es un uso legítimo. El hueco de un valor mal
escrito lo cierra además la pantalla: `test_medicion_en_pantalla.py`.
Fijar impide, mostrar detecta.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[3]
CONFIG = RAIZ / "despliegue/service.panel.yaml"

PROYECTO = "mi-proyecto"
REGION = "southamerica-west1"
CUENTA = f"panel-sa@{PROYECTO}.iam.gserviceaccount.com"
# Las tres variables de la medición. El orden no importa; la presencia sí.
VARIABLES = ("RUN_ID", "MATCHER_VERSION", "ESCENARIO_PESOS")


@pytest.fixture(scope="module")
def servicio() -> dict:
    assert CONFIG.is_file(), (
        f"no existe {CONFIG.name}: sin configuración de despliegue "
        "versionada, lo que el servicio tenga puesto no está escrito en "
        "ninguna parte y un `--set-env-vars` a mano sobrevive para siempre")
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def contenedor(servicio: dict) -> dict:
    cs = servicio["spec"]["template"]["spec"]["containers"]
    assert len(cs) == 1, f"se esperaba un solo contenedor: {cs}"
    return cs[0]


@pytest.fixture(scope="module")
def entorno(contenedor: dict) -> dict[str, dict]:
    return {e["name"]: e for e in contenedor.get("env", [])}


# ── Las tres variables de la medición ─────────────────────────────────────


class TestLasTresVariablesVanExplicitas:
    @pytest.mark.parametrize("var", VARIABLES)
    def test_esta_declarada(self, entorno: dict, var: str) -> None:
        assert var in entorno, (
            f"{var} no está en la configuración de despliegue. Sin ella el "
            "servicio hereda el default de la constante de `store.py`: el "
            "despliegue no dice en ninguna parte qué está midiendo, y el día "
            "que la constante se mueva cambia de medición sin que nadie lo "
            f"haya decidido. Declaradas hoy: {sorted(entorno)}")

    @pytest.mark.parametrize("var", VARIABLES)
    def test_trae_un_valor_literal_y_no_vacio(self, entorno: dict, var: str) -> None:
        """Un `value: ""` o un `valueFrom` dejan la variable presente en el
        YAML y ausente —o indeterminada— en el servicio. En el caso de
        `RUN_ID` es peor que ausente: `__main__` usa `or`, así que una cadena
        vacía cae en la constante igual, pero el archivo dice que está
        fijada."""
        e = entorno[var]
        assert "valueFrom" not in e, (
            f"{var} sale de una referencia: lo que mide el panel tiene que "
            f"poder leerse en este archivo, no en otro sitio. {e}")
        assert isinstance(e.get("value"), str) and e["value"].strip(), (
            f"{var} está declarada sin valor utilizable: {e}")

    def test_los_nombres_son_los_que_el_panel_LEE(self) -> None:
        """El cruce que detecta un rename. Si alguien renombra la variable en
        `pin.pin_del_entorno`, este archivo sigue declarando la vieja: el
        despliegue queda con una variable que nadie lee y con la medición
        saliendo del default, sin que nada se ponga rojo."""
        fuente = (RAIZ / "segunlaia" / "api" / "panel" / "pin.py").read_text(
            encoding="utf-8")
        for var in VARIABLES:
            assert f'env.get("{var}"' in fuente, (
                f"`despliegue/service.panel.yaml` fija {var}, pero el panel ya no lee "
                "esa variable de entorno")


def test_el_pin_del_matcher_es_el_de_la_constante(entorno: dict) -> None:
    """El YAML y `store.MATCHER_VERSION` dicen el mismo matcher. Si divergen,
    los tests de lectura viva vigilan un pin distinto del que sirve el
    panel."""
    from segunlaia.api.panel.store import MATCHER_VERSION

    assert entorno["MATCHER_VERSION"]["value"] == MATCHER_VERSION, (
        f"`despliegue/service.panel.yaml` fija {entorno['MATCHER_VERSION']['value']!r} "
        f"y la constante de `store.py` dice {MATCHER_VERSION!r}")


# ── Los otros tres parámetros del despliegue ──────────────────────────────


def test_el_ingress_es_solo_el_balanceador(servicio: dict) -> None:
    """Sin esto el servicio queda alcanzable directo desde Internet por su
    URL de `run.app`, saltándose el balanceador y lo que haya delante."""
    anots = servicio["metadata"].get("annotations", {})
    assert anots.get("run.googleapis.com/ingress") == (
        "internal-and-cloud-load-balancing"), anots


def test_el_techo_de_instancias_es_uno(servicio: dict) -> None:
    """Es un piloto. El techo acota el gasto —cada instancia consulta
    BigQuery— y hace que un pico se note como lentitud y no como factura."""
    anots = servicio["spec"]["template"]["metadata"].get("annotations", {})
    assert anots.get("autoscaling.knative.dev/maxScale") in ("1", 1), anots


def test_corre_con_su_propia_cuenta_de_servicio(servicio: dict) -> None:
    """El default de Compute Engine es editor del proyecto: un panel de
    lectura corriendo con eso puede escribir cualquier tabla."""
    assert servicio["spec"]["template"]["spec"].get(
        "serviceAccountName") == CUENTA


def test_la_region_esta_declarada(servicio: dict) -> None:
    assert servicio["metadata"].get("labels", {}).get(
        "cloud.googleapis.com/location") == REGION


# ── Que sea el servicio que se cree que es ────────────────────────────────


def test_la_imagen_es_la_del_PANEL_DE_PRODUCTO(contenedor: dict) -> None:
    """Conviven imágenes que se parecen: el job harvester (`Dockerfile` de la
    raíz), el back-office y este. Desplegar una creyendo que es otra arranca
    igual y sirve la pantalla equivocada bajo el dominio correcto."""
    img = contenedor["image"]
    assert img.startswith(
        f"{REGION}-docker.pkg.dev/{PROYECTO}/segunlaia/panel:"), img
    assert "/avance" not in img, (
        f"esta configuración apunta a una imagen retirada (avance): {img}")


#: El tag que el YAML lleva en lugar de uno real: la imagen la pone el build
#: de `main` (`scripts/vista_previa.py`). Lleva `<` y `>` para que un
#: `services replace` a mano de este archivo lo rechace la API.
PLACEHOLDER = "<LO-PONE-EL-PIPELINE>"


def test_la_imagen_la_pone_el_pipeline_y_el_replace_a_mano_falla(
    contenedor: dict,
) -> None:
    """Un tag real aquí habilita el `replace` a mano, que se salta la vista
    previa y la promoción. Mutante: `…/panel:f26dc45`."""
    tag = contenedor["image"].rsplit(":", 1)[1]
    assert tag == PLACEHOLDER, contenedor["image"]
    assert set(tag) & set("<>"), tag


def test_el_tag_de_la_imagen_es_el_que_construye_el_cloudbuild() -> None:
    """`despliegue/cloudbuild.panel.yaml` publica en ese repositorio de Artifact
    Registry. Si los dos dejaran de coincidir, el `replace` desplegaría una
    imagen que ese build nunca produjo."""
    build = yaml.safe_load(
        (RAIZ / "despliegue/cloudbuild.panel.yaml").read_text(encoding="utf-8"))
    servicio = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    img = servicio["spec"]["template"]["spec"]["containers"][0]["image"]
    construida = build["images"][0].split("$")[0]
    assert img.startswith(construida), (
        f"la imagen del despliegue ({img}) no sale del build del panel "
        f"({build['images'][0]})")


def test_el_puerto_es_el_que_expone_la_imagen(contenedor: dict) -> None:
    dockerfile = (RAIZ / "despliegue/Dockerfile.panel").read_text(encoding="utf-8")
    assert "ENV PORT=8080" in dockerfile, (
        "cambió el puerto de la imagen y este test ya no sabe contra qué "
        "comparar")
    assert contenedor["ports"][0]["containerPort"] == 8080, contenedor["ports"]


def test_el_yaml_no_declara_trafico(servicio: dict) -> None:
    """El `traffic` es del pipeline (reparto vivo fijado por nombre) y de la
    promoción del equipo. Un `latestRevision: true` aquí, aplicado por el build,
    pondría la vista previa en producción."""
    assert "traffic" not in servicio["spec"], servicio["spec"].get("traffic")


def test_el_piso_es_del_servicio_y_la_revision_no_tiene(servicio: dict) -> None:
    """El mínimo del servicio se reparte por tráfico: la revisión con el
    100 % recibe la instancia y la vista previa (0 %) ninguna. Un mínimo en
    la revisión enciende toda revisión con tag. Mutante: `minScale: '1'` en
    el template."""
    assert servicio["metadata"]["annotations"][
        "run.googleapis.com/minScale"] == "1"
    assert servicio["spec"]["template"]["metadata"]["annotations"][
        "autoscaling.knative.dev/minScale"] == "0"


def test_la_bandera_sin_auth_no_esta_en_el_despliegue(entorno: dict) -> None:
    """`PANEL_PRODUCTO_DEV_NO_AUTH` desactiva la validación del token. El
    arranque la rechaza en un runtime administrado y el bind queda en
    loopback, así que ni siquiera llegaría a servir — pero este archivo es
    donde se escribe el entorno del servicio, y es donde hay que no
    escribirla."""
    assert "PANEL_PRODUCTO_DEV_NO_AUTH" not in entorno, entorno
