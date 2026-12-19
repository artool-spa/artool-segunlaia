"""Oráculo de los logos del bucket contra el dato vivo (solo lectura).

Con el bucket real `mi-proyecto-recursos`:

* **Banco de Chile entrega el logo del bucket**: el YAML lo declara sin imagen
  (`archivo: null`) y el bucket manda; `para()` trae la `url` con la generación
  vigente del objeto y la ruta `/static/logos/banco-de-chile.png` devuelve
  exactamente los bytes del objeto (md5 de Cloud Storage), como `image/png`.
  Lo mismo `copec` y `quinenco`, que solo existen en el bucket.
* **El bucket cubre el repositorio**: toda marca con imagen en el repositorio
  tiene objeto con su mismo nombre (así «bucket primero» no pierde ninguno), y
  los idénticos al repositorio reutilizan la medida guardada.
* **Permiso**: `panel-sa@` figura en la política del bucket con
  `roles/storage.objectViewer`. Sin ese permiso el panel cae al repositorio y al
  monograma (y Banco de Chile se vería sin logo): este test falla a la vista
  hasta que se conceda.

Solo lectura. Sin acceso a Storage se salta; `PANEL_DIMENSION_VIVA=exigir` lo
convierte en fallo.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.logos_bucket import LogosDelBucket
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

RAIZ = Path(__file__).resolve().parents[3]
EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
BUCKET = "mi-proyecto-recursos"
PANEL_SA = "serviceAccount:panel-sa@mi-proyecto.iam.gserviceaccount.com"
SOLO_EN_EL_BUCKET = ("banco-de-chile", "copec", "quinenco")


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def vivo():
    try:
        from google.cloud import storage

        cli = storage.Client(project="mi-proyecto")
        blobs = {b.name[len("logos/"):]: b
                 for b in cli.list_blobs(BUCKET, prefix="logos/")}
    except Exception as e:
        _saltar(f"no se pudo leer el bucket de logos para el oráculo: {e!r}")
    bucket = LogosDelBucket(cli, BUCKET)
    catalogo = CatalogoLogos.desde_yaml(
        RAIZ / "data" / "brand_logos.yaml", raiz_archivos=RAIZ / "assets" / "logos",
        bucket=bucket)
    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=catalogo,
        logos_dir=RAIZ / "assets" / "logos", token_verifier=_verificador_falso,
        jerarquia=G.jerarquia())
    return cli, blobs, bucket, catalogo, TestClient(app)


@pytest.mark.parametrize("marca", SOLO_EN_EL_BUCKET)
def test_el_panel_entrega_el_logo_del_bucket_de_las_marcas_que_el_yaml_dejaba_sin_imagen(
        vivo, marca):
    _, blobs, _, catalogo, c = vivo
    blob = blobs[f"{marca}.png"]
    d = catalogo.para(marca, marca)
    assert d["archivo"] == f"{marca}.png"
    assert d["url"] == f"/static/logos/{marca}.png?v={blob.generation}"
    assert d["nivel"] == "alta" and d["provisorio"] is False
    r = c.get(d["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    md5 = base64.b64decode(blob.md5_hash).hex()
    assert hashlib.md5(r.content).hexdigest() == md5
    assert len(r.content) == blob.size


def test_el_yaml_declaraba_sin_imagen_a_las_que_ahora_salen_con_logo(vivo):
    import yaml

    _, blobs, *_ = vivo
    filas = yaml.safe_load((RAIZ / "data" / "brand_logos.yaml").read_text("utf-8"))
    filas = filas["logos"] if isinstance(filas, dict) else filas
    sin = {f["brand_id"] for f in filas
           if not f.get("archivo") or f.get("confianza") == "ninguna"}
    assert set(SOLO_EN_EL_BUCKET) <= sin
    assert {m for m in sin if f"{m}.png" in blobs} == set(SOLO_EN_EL_BUCKET)


def test_el_bucket_cubre_todos_los_logos_del_repositorio(vivo):
    _, blobs, *_ = vivo
    repo = {p.name for p in (RAIZ / "assets" / "logos").glob("*.png")}
    assert repo, "no hay logos en el repositorio"
    assert repo <= set(blobs), sorted(repo - set(blobs))


# Objetos del bucket más nuevos que el repositorio (los subió una persona por el back-office): son la
# única excepción a «el repositorio es idéntico al bucket».
DIVERGENTES_CONOCIDOS = {"banchile-inversiones.png", "empresas-copec.png"}


def test_los_logos_identicos_al_repositorio_reutilizan_la_medida_guardada(vivo):
    """Estado posterior a la carga: TODOS los archivos de `assets/logos/` —las versiones claras y las
    `{id}.oscuro.png`— son byte a byte los del bucket (salvo los divergentes conocidos), y el panel decide su
    papel con la tabla sin bajar los objetos. Rojo hasta que se ejecute la carga."""
    _, blobs, bucket, catalogo, _ = vivo
    repo = {p.name: hashlib.md5(p.read_bytes()).hexdigest()
            for p in (RAIZ / "assets" / "logos").glob("*.png")}
    identicos = [n for n, md5 in repo.items()
                 if n in blobs and base64.b64decode(blobs[n].md5_hash).hex() == md5]
    distintos = set(repo) - set(identicos)
    assert distintos <= DIVERGENTES_CONOCIDOS, (
        f"{len(distintos)} de {len(repo)} archivos del repositorio no están idénticos en el bucket: "
        f"{sorted(distintos - DIVERGENTES_CONOCIDOS)[:10]}")
    assert len(identicos) >= len(repo) - len(DIVERGENTES_CONOCIDOS)
    claros = [n for n in identicos if not n.endswith(".oscuro.png")]
    oscuros = [n for n in identicos if n.endswith(".oscuro.png")]
    assert oscuros, "el bucket no tiene ninguna versión oscura idéntica a la del repositorio"
    for nombre in claros[:40]:
        marca = nombre[:-4]
        assert catalogo.para(marca, marca)["fondo"] == catalogo._fondos.fondo(nombre)
    for nombre in oscuros[:40]:
        marca = nombre[:-len(".oscuro.png")]
        assert catalogo.para(marca, marca)["oscuro"]["fondo"] == catalogo._fondos.en_oscuro(nombre), nombre
    # y no se bajó ninguno de esos objetos para decidirlo
    assert not {n for n, _ in bucket._bytes} & set(claros[:40] + oscuros[:40])


def test_panel_sa_puede_leer_el_bucket(vivo):
    """Falla a la vista hasta que se conceda `roles/storage.objectViewer`."""
    cli, *_ = vivo
    try:
        politica = cli.bucket(BUCKET).get_iam_policy(requested_policy_version=3)
    except Exception as e:
        _saltar(f"no se pudo leer la política del bucket: {e!r}")
    con_permiso = {m for b in politica.bindings
                   if b["role"] in ("roles/storage.objectViewer",
                                    "roles/storage.objectUser",
                                    "roles/storage.admin")
                   for m in b["members"]}
    assert PANEL_SA in con_permiso, (
        "`panel-sa@` no tiene acceso de lectura al bucket de logos: sin él el "
        "panel cae a los logos del repositorio. Falta `roles/storage."
        "objectViewer` sobre el bucket.")
