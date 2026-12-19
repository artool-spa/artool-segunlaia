"""Tests de `scripts/delta_servicio_panel.py` — el delta repo ↔ máquina.

Los tests que más importan de este archivo son los de las cuatro reglas, y
cada uno amarra una forma distinta de que este control se apague solo:

* `test_lo_desconocido_cae_en_la_lista_1_aunque_parezca_de_la_plataforma`
  (regla 1) — el día que alguien reemplace la lista nominal por un patrón
  `run.googleapis.com/*`, se pone rojo.
* `test_un_ignorado_que_dejo_de_valer_lo_esperado_vuelve_a_la_lista_1`
  (regla 2) — un ignorado que dejó de ser inocente no se nota desde afuera:
  sigue en la lista, con el mismo nombre.
* `test_un_campo_que_export_empieza_a_descartar_es_un_hallazgo` (regla 3) —
  es el único camino por el que esto se apaga desde fuera del repo.
* `test_una_diferencia_de_escritura_no_es_una_diferencia_y_se_dice`
  (regla 4) — un normalizador callado pierde la diferencia real.

Y uno que no es de las reglas pero es del mismo tipo:
`test_sin_poder_mirar_no_imprime_listas_vacias`. Dos listas vacías se leen
igual que «todo en orden».
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
SCRIPTS = RAIZ / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import delta_servicio_panel as delta  # noqa: E402


# ── Material de prueba ────────────────────────────────────────────────────


def _yaml_minimo() -> dict:
    """Un `despliegue/service.panel.yaml` con lo justo para que el comparador funcione."""
    return {
        "metadata": {
            "name": "segunlaia-panel",
            "labels": {"cloud.googleapis.com/location": "southamerica-west1"},
            "annotations": {
                "run.googleapis.com/ingress": "internal-and-cloud-load-balancing",
            },
        },
        "spec": {"template": {"spec": {"containers": [
            {"image": "panel:<LO-PONE-EL-PIPELINE>",
             "ports": [{"name": "http1", "containerPort": 8080}]}]}}},
    }


def _maquina_minima() -> dict:
    """Lo mismo, más lo que la plataforma agrega: las 8 filas de la lista 2."""
    doc = _yaml_minimo()
    doc["metadata"]["namespace"] = "000000000000"
    doc["metadata"]["annotations"].update({
        "run.googleapis.com/ingress-status": "internal-and-cloud-load-balancing",
        "run.googleapis.com/urls": '["https://segunlaia-panel-x.run.app"]',
    })
    plantilla = doc["spec"]["template"]
    plantilla["metadata"] = {
        "labels": {"run.googleapis.com/startupProbeType": "Default"}}
    plantilla["spec"]["containers"][0]["startupProbe"] = {
        "failureThreshold": 1, "periodSeconds": 240, "timeoutSeconds": 240,
        "tcpSocket": {"port": 8080}}
    return doc


def _comparar(repo: dict, maquina: dict, entero: dict | None = None):
    """El entero por defecto es la máquina más los 19 campos que export quita."""
    if entero is None:
        entero = dict(maquina)
        entero["status"] = {
            "url": "https://x", "address": {"url": "https://x"},
            "latestCreatedRevisionName": "r1", "latestReadyRevisionName": "r1",
            "observedGeneration": 1,
            "conditions": [{"type": "Ready", "status": "True",
                            "lastTransitionTime": "2026-10-06T00:00:00Z"}],
            "traffic": [{"latestRevision": True, "percent": 100,
                         "revisionName": "r1"}]}
        meta = dict(entero["metadata"])
        meta["annotations"] = dict(meta["annotations"])
        meta["annotations"].update({
            "run.googleapis.com/operation-id": "op",
            "serving.knative.dev/creator": "alguien@ejemplo.org",
            "serving.knative.dev/lastModifier": "alguien@ejemplo.org"})
        meta.update({"creationTimestamp": "2026-10-01T00:00:00Z",
                     "generation": 4, "resourceVersion": "1",
                     "selfLink": "/x", "uid": "u"})
        entero["metadata"] = meta
    return delta.comparar(repo, maquina, entero)


def _rutas(filas) -> list[str]:
    return [f[0] for f in filas]


# ── Aplanado ──────────────────────────────────────────────────────────────


def test_las_hojas_llevan_su_ruta_entera() -> None:
    assert dict(delta.hojas(
        {"a": {"b": [{"c": 1}, {"c": 2}]}})) == {"a.b[0].c": 1, "a.b[1].c": 2}


def test_una_lista_vacia_es_una_hoja() -> None:
    """El campo existe y está vacío. Si no fuera hoja, desaparecería del
    aplanado y la máquina podría tener una lista vacía que el YAML no declara
    sin que este comparador lo viera."""
    assert dict(delta.hojas({"a": []})) == {"a": []}


def test_sin_indice_borra_la_posicion_y_no_el_campo() -> None:
    assert delta.sin_indice("c[0].env[12].name") == "c[].env[].name"


# ── Regla 1 · nada se filtra por patrón ───────────────────────────────────


def test_lo_desconocido_cae_en_la_lista_1_aunque_parezca_de_la_plataforma() -> None:
    """El campo nuevo se llama `run.googleapis.com/loQueSea` y NO está en la
    lista nominal, así que se reporta. Un filtro por prefijo lo escondería —y
    ese es exactamente el campo que nadie decidió ignorar."""
    maquina = _maquina_minima()
    maquina["metadata"]["annotations"][
        "run.googleapis.com/launch-stage"] = "BETA"
    inf = _comparar(_yaml_minimo(), maquina)
    assert ("metadata.annotations.run.googleapis.com/launch-stage"
            in _rutas(inf.lista_1))


def test_la_lista_2_es_nominal_y_no_un_prefijo() -> None:
    """Las ocho filas fijadas se nombran una por una, con ruta completa."""
    assert len(delta.LISTA_2) == 8
    for fila in delta.LISTA_2:
        assert "*" not in fila.ruta and not fila.ruta.endswith(".")
        assert fila.motivo, f"`{fila.ruta}` se ignora sin decir por qué"
        assert (fila.literal is not None or fila.referencia is not None
                or fila.libre), (
            f"`{fila.ruta}` no dice qué valor espera: un ignorado sin valor "
            "esperado es un cheque en blanco")


# ── Regla 2 · un ignorado que dejó de ser inocente ────────────────────────


def test_las_filas_de_la_lista_2_se_reportan_aunque_todas_coincidan() -> None:
    inf = _comparar(_yaml_minimo(), _maquina_minima())
    assert len(inf.lista_2) == 8
    assert {e for _, e, _ in inf.lista_2} <= {"coincide", "no se fija"}
    assert not inf.ignorado_que_dejo_de_serlo


def test_un_ignorado_que_dejo_de_valer_lo_esperado_vuelve_a_la_lista_1() -> None:
    """`ingress-status` es inocente PORQUE espeja el `ingress` declarado.

    Acá la máquina dice `all` y el YAML declara `internal-and-cloud-load-
    balancing`: el servicio está aceptando tráfico por donde no corresponde.
    Si se quedara entre los ignorados, el reporte lo taparía con su propio
    nombre.
    """
    maquina = _maquina_minima()
    maquina["metadata"]["annotations"]["run.googleapis.com/ingress-status"] = "all"
    inf = _comparar(_yaml_minimo(), maquina)
    ruta = "metadata.annotations.run.googleapis.com/ingress-status"
    assert ruta in _rutas(inf.lista_1)
    assert ("NO COINCIDE", ) == tuple(
        e for r, e, _ in inf.lista_2 if r == ruta)
    assert inf.ignorado_que_dejo_de_serlo


def test_la_referencia_se_resuelve_contra_el_yaml_de_esa_corrida() -> None:
    """Si el YAML cambia su `ingress`, el esperado cambia con él.

    Escrito como literal, esta fila reportaría un hallazgo falso el día que
    alguien cambie el `ingress` — y un hallazgo falso es la forma rápida de
    que alguien apague la lista.
    """
    repo = _yaml_minimo()
    maquina = _maquina_minima()
    repo["metadata"]["annotations"]["run.googleapis.com/ingress"] = "all"
    maquina["metadata"]["annotations"]["run.googleapis.com/ingress"] = "all"
    maquina["metadata"]["annotations"]["run.googleapis.com/ingress-status"] = "all"
    inf = _comparar(repo, maquina)
    assert not inf.ignorado_que_dejo_de_serlo
    assert "metadata.annotations.run.googleapis.com/ingress-status" not in _rutas(
        inf.lista_1)


def test_el_puerto_de_la_sonda_espeja_el_containerport_declarado() -> None:
    repo = _yaml_minimo()
    maquina = _maquina_minima()
    repo["spec"]["template"]["spec"]["containers"][0]["ports"][0][
        "containerPort"] = 9090
    maquina["spec"]["template"]["spec"]["containers"][0]["ports"][0][
        "containerPort"] = 9090
    # La máquina se quedó con la sonda apuntando al puerto viejo.
    inf = _comparar(repo, maquina)
    ruta = "spec.template.spec.containers[0].startupProbe.tcpSocket.port"
    assert ruta in _rutas(inf.lista_1)
    assert inf.ignorado_que_dejo_de_serlo


def test_una_referencia_que_no_se_puede_resolver_no_pasa_por_inocente() -> None:
    """Sin el campo al que apunta no hay contra qué comprobar.

    Darla por buena sería el caso que más fácil pasa: la fila sigue en la
    lista 2, con su nombre de siempre, sin que nadie haya comprobado nada.
    """
    repo = _yaml_minimo()
    del repo["metadata"]["annotations"]["run.googleapis.com/ingress"]
    inf = _comparar(repo, _maquina_minima())
    ruta = "metadata.annotations.run.googleapis.com/ingress-status"
    assert ruta in _rutas(inf.lista_1)
    assert ("SIN COMPROBAR", ) == tuple(
        e for r, e, _ in inf.lista_2 if r == ruta)
    assert inf.ignorado_que_dejo_de_serlo


def test_una_fila_fijada_que_no_aparece_se_dice() -> None:
    """Una fila que ya no corresponde a nada es cómo se pudre la lista."""
    maquina = _maquina_minima()
    del maquina["spec"]["template"]["spec"]["containers"][0]["startupProbe"]
    inf = _comparar(_yaml_minimo(), maquina)
    estados = {r: e for r, e, _ in inf.lista_2}
    assert estados[
        "spec.template.spec.containers[].startupProbe.failureThreshold"
    ] == "no apareció"


# ── Regla 3 · el filtro de `--format=export` ──────────────────────────────


def test_el_filtro_fijado_es_el_que_se_midio() -> None:
    assert len(delta.DESCARTADO_POR_EXPORT) == 19
    assert all("[0]" not in r for r in delta.DESCARTADO_POR_EXPORT), (
        "el conjunto va por NOMBRE DE CAMPO: fijado por índice reporta un "
        "hallazgo falso cada vez que el servicio tenga una condición más")


def test_sin_cambios_en_el_filtro_no_hay_hallazgo() -> None:
    inf = _comparar(_yaml_minimo(), _maquina_minima())
    assert inf.hallazgos_del_filtro == []
    assert inf.notas_del_filtro == []


def test_un_campo_que_export_empieza_a_descartar_es_un_hallazgo() -> None:
    """El único camino por el que esto se apaga desde fuera del repo.

    Un gcloud nuevo deja de exportar un campo: ese campo deja de compararse
    y el control se achica sin que nadie lo decida.
    """
    maquina = _maquina_minima()
    inf_base = _comparar(_yaml_minimo(), maquina)
    entero = dict(maquina)
    entero["spec"] = yaml.safe_load(yaml.safe_dump(maquina["spec"]))
    entero["spec"]["template"]["spec"]["serviceAccountName"] = "x@y.iam"
    inf = _comparar(_yaml_minimo(), maquina, entero)
    assert inf_base.hallazgos_del_filtro == []
    assert any("serviceAccountName" in h for h in inf.hallazgos_del_filtro)


def test_un_campo_que_export_dejo_de_descartar_tambien_es_un_hallazgo() -> None:
    """El conjunto fijado se quedó viejo: hay que actualizarlo a mano."""
    maquina = _maquina_minima()
    maquina["metadata"]["uid"] = "u"          # ahora export SÍ lo trae
    entero = dict(maquina)
    inf = _comparar(_yaml_minimo(), maquina, entero)
    assert any("metadata.uid" in h and "YA NO descarta" in h
               for h in inf.hallazgos_del_filtro)


def test_un_campo_fijado_ausente_de_los_dos_lados_es_nota_y_no_hallazgo() -> None:
    """`operation-id` solo existe mientras hay una operación en curso.

    Tratar su ausencia como hallazgo pondría el reporte en rojo por el estado
    normal del servicio: un rojo por una razón legítima, el que se aprende a
    ignorar.
    """
    maquina = _maquina_minima()
    # El documento entero NO trae `operation-id` (no hay operación en curso),
    # así que no se puede observar si `export` lo descartaría o no.
    entero = dict(maquina)
    entero["metadata"] = dict(maquina["metadata"])
    entero["metadata"]["uid"] = "u"
    inf = _comparar(_yaml_minimo(), maquina, entero)
    assert any("operation-id" in n for n in inf.notas_del_filtro)
    assert not any("operation-id" in h for h in inf.hallazgos_del_filtro)


# ── Regla 4 · las unidades, normalizadas y dichas ─────────────────────────


@pytest.mark.parametrize("escrito,esperado", [
    ("1000m", 1), ("1", 1), ("500m", 0.5), ("2", 2)])
def test_el_cpu_se_normaliza(escrito: str, esperado: float) -> None:
    assert float(delta.normalizar_cpu(escrito)) == esperado


@pytest.mark.parametrize("escrito,esperado", [
    ("512Mi", 536870912), ("1Gi", 1073741824), ("1000", 1000), ("1M", 1000000)])
def test_la_memoria_se_normaliza(escrito: str, esperado: int) -> None:
    assert int(delta.normalizar_memoria(escrito)) == esperado


def test_un_campo_sin_normalizador_no_dice_que_lo_normalizo() -> None:
    valor, etiqueta = delta.normalizar("spec.template.spec.timeoutSeconds", 300)
    assert valor == 300 and etiqueta is None


def test_una_diferencia_de_escritura_no_es_una_diferencia_y_se_dice() -> None:
    """El panel escribe `1000m` y `segunlaia-api` escribe `1`: es el mismo CPU.

    No es hallazgo —sería un rojo permanente por una razón legítima— pero la
    equivalencia se IMPRIME: un normalizador callado es cómo se pierde la
    diferencia de verdad el día que la haya.
    """
    repo, maquina = _yaml_minimo(), _maquina_minima()
    for doc, escrito in ((repo, "1"), (maquina, "1000m")):
        doc["spec"]["template"]["spec"]["containers"][0]["resources"] = {
            "limits": {"cpu": escrito}}
    inf = _comparar(repo, maquina)
    assert inf.diferencias == []
    assert any("≡" in n and "cpu" in n for n in inf.normalizaciones), (
        "la equivalencia no se dijo: eso es un normalizador callado")


def test_una_diferencia_real_de_cpu_si_se_reporta() -> None:
    """Y la normalización no se come la diferencia que sí existe."""
    repo, maquina = _yaml_minimo(), _maquina_minima()
    for doc, escrito in ((repo, "1"), (maquina, "2000m")):
        doc["spec"]["template"]["spec"]["containers"][0]["resources"] = {
            "limits": {"cpu": escrito}}
    inf = _comparar(repo, maquina)
    assert _rutas(inf.diferencias) == [
        "spec.template.spec.containers[0].resources.limits.cpu"]


# ── La tercera sección, y el secreto que no se imprime ────────────────────


def test_un_valor_declarado_y_aplicado_distinto_se_reporta() -> None:
    """La sección que se agregó a las dos listas pedidas.

    Es el estado de hoy: el YAML declara `maxScale: '3'` y la máquina sigue
    en 50 hasta que alguien corra el `replace`. Con solo las dos listas el
    campo no aparece en ninguna —el YAML ya lo nombra— y el reporte se leería
    como «ya está».
    """
    repo, maquina = _yaml_minimo(), _maquina_minima()
    repo["metadata"]["annotations"]["run.googleapis.com/maxScale"] = "3"
    maquina["metadata"]["annotations"]["run.googleapis.com/maxScale"] = "50"
    inf = _comparar(repo, maquina)
    ruta = "metadata.annotations.run.googleapis.com/maxScale"
    assert ruta not in _rutas(inf.lista_1)
    assert (ruta, "'3'", "'50'") in inf.diferencias


def test_lo_declarado_y_ausente_en_la_maquina_tambien_se_reporta() -> None:
    repo = _yaml_minimo()
    repo["spec"]["template"]["spec"]["timeoutSeconds"] = 300
    inf = _comparar(repo, _maquina_minima())
    assert ("spec.template.spec.timeoutSeconds", "300") in inf.no_aplicados


def test_el_nombre_de_un_env_no_declarado_se_reporta_y_su_valor_no() -> None:
    """Una variable puesta a mano en la consola puede ser una credencial.

    El CAMPO se reporta igual —no se filtra nada— pero el valor no se copia a
    un reporte que se pega en un correo.
    """
    maquina = _maquina_minima()
    maquina["spec"]["template"]["spec"]["containers"][0]["env"] = [
        {"name": "TOKEN_DE_ALGO", "value": "sk-no-deberia-salir-impreso"}]
    inf = _comparar(_yaml_minimo(), maquina)
    texto = delta.render(inf)
    assert "spec.template.spec.containers[0].env[0].name" in texto
    assert "spec.template.spec.containers[0].env[0].value" in texto
    assert "TOKEN_DE_ALGO" in texto
    assert "sk-no-deberia-salir-impreso" not in texto


# ── El reporte: las dos listas van SIEMPRE ────────────────────────────────


def test_las_dos_listas_se_imprimen_aunque_esten_vacias() -> None:
    """Una sección que desaparece cuando está vacía se lee como que no se miró."""
    texto = delta.render(delta.Informe())
    assert "LISTA 1 · LA MÁQUINA LO APLICA Y EL YAML NO LO DECLARA" in texto
    assert "LISTA 2 · GENERADOS POR LA PLATAFORMA" in texto
    assert texto.count("(vacía)") >= 2


def test_el_reporte_lista_nombres_y_no_totales() -> None:
    """El total no es reproducible: depende de cómo se aplane.

    Dos personas midieron 38 y 19 sobre el mismo servicio sin que ninguna
    estuviera equivocada. El conjunto de nombres es el artefacto.
    """
    maquina = _maquina_minima()
    maquina["metadata"]["annotations"]["run.googleapis.com/launch-stage"] = "BETA"
    maquina["spec"]["template"]["spec"]["timeoutSeconds"] = 300
    texto = delta.render(_comparar(_yaml_minimo(), maquina))
    assert "metadata.annotations.run.googleapis.com/launch-stage" in texto
    assert "spec.template.spec.timeoutSeconds" in texto
    for cuenta in ("2 campos", "2 entradas", "total: 2", "(2)"):
        assert cuenta not in texto, f"el reporte está contando: {cuenta!r}"


# ── Sin poder mirar: ni verde ni rojo ─────────────────────────────────────


def test_sin_poder_mirar_no_imprime_listas_vacias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys,
) -> None:
    """Dos listas vacías se leen igual que «todo en orden»."""
    archivo = tmp_path / "service.panel.yaml"
    archivo.write_text(yaml.safe_dump(_yaml_minimo()), encoding="utf-8")

    def caido(*_a, **_k):
        raise delta.NoPudoMirar("no hay credenciales de Google Cloud (ADC)")

    monkeypatch.setattr(delta, "leer_maquina", caido)
    rc = delta.main(["--yaml", str(archivo)])
    salida = capsys.readouterr()
    assert rc == 2
    assert "LISTA 1" not in salida.out
    assert "no hay credenciales" in salida.err


def test_sin_el_yaml_tampoco_compara(tmp_path: Path, capsys) -> None:
    rc = delta.main(["--yaml", str(tmp_path / "no-existe.yaml")])
    assert rc == 2 and "LISTA 1" not in capsys.readouterr().out


def test_un_yaml_sin_nombre_de_servicio_no_adivina(
    tmp_path: Path, capsys,
) -> None:
    archivo = tmp_path / "service.panel.yaml"
    archivo.write_text(yaml.safe_dump({"spec": {}}), encoding="utf-8")
    rc = delta.main(["--yaml", str(archivo)])
    assert rc == 2
    assert "no se sabe contra qué servicio" in capsys.readouterr().err


class _Salida:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def test_gcloud_que_devuelve_vacio_no_es_un_servicio_sin_campos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cero hojas se leen igual que «no hay nada que reportar».

    Un `describe` que sale con 0 y no imprime nada aplanado da cero campos,
    y cero campos recorren todo el comparador sin disparar nada: dos listas
    vacías y un veredicto «sin hallazgos».
    """
    monkeypatch.setattr(delta.subprocess, "run",
                        lambda *a, **k: _Salida(0, "   \n"))
    with pytest.raises(delta.NoPudoMirar, match="vac"):
        delta._gcloud("s", "r", "p", "export")


def test_gcloud_que_falla_dice_que_comando_fallo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        delta.subprocess, "run",
        lambda *a, **k: _Salida(1, "", "ERROR: (gcloud) no active account"))
    with pytest.raises(delta.NoPudoMirar) as e:
        delta._gcloud("segunlaia-panel", "southamerica-west1", "p", "export")
    assert "segunlaia-panel" in str(e.value)
    assert "no active account" in str(e.value)


def test_sin_gcloud_en_el_path_se_dice_y_no_se_compara(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_esta(*_a, **_k):
        raise FileNotFoundError("gcloud")

    monkeypatch.setattr(delta.subprocess, "run", no_esta)
    with pytest.raises(delta.NoPudoMirar, match="PATH"):
        delta._gcloud("s", "r", "p", "export")


# ── El estado de hoy, medido ──────────────────────────────────────────────


def test_el_estado_medido_el_2026_10_06_da_los_cuatro_campos() -> None:
    """La salida contra el servicio de verdad, fijada.

    Medido el 2026-10-06 con gcloud 579.0.0. Eran CINCO campos; `maxScale`
    salió de la lista al declararlo en `despliegue/service.panel.yaml` y pasó a la
    sección de valores distintos, porque la máquina sigue en 50 hasta que
    alguien corra el `replace`. Esa transición es la prueba de que el
    comparador mide lo que dice medir.
    """
    repo = yaml.safe_load((delta.RAIZ / delta.CONFIG).read_text(encoding="utf-8"))
    maquina = yaml.safe_load(yaml.safe_dump(repo))
    maquina["metadata"]["namespace"] = "000000000000"
    maquina["metadata"]["annotations"].update({
        "run.googleapis.com/ingress-status": "internal-and-cloud-load-balancing",
        "run.googleapis.com/urls": '["https://segunlaia-panel-x.run.app"]',
        "run.googleapis.com/maxScale": "50",
    })
    plantilla = maquina["spec"]["template"]
    plantilla["metadata"]["labels"] = {
        "run.googleapis.com/startupProbeType": "Default"}
    plantilla["spec"]["containerConcurrency"] = 80
    plantilla["spec"]["timeoutSeconds"] = 300
    contenedor = plantilla["spec"]["containers"][0]
    contenedor["resources"] = {"limits": {"cpu": "1000m", "memory": "512Mi"}}
    contenedor["startupProbe"] = {
        "failureThreshold": 1, "periodSeconds": 240, "timeoutSeconds": 240,
        "tcpSocket": {"port": 8080}}

    inf = _comparar(repo, maquina)
    assert _rutas(inf.lista_1) == [
        "spec.template.spec.containerConcurrency",
        "spec.template.spec.containers[0].resources.limits.cpu",
        "spec.template.spec.containers[0].resources.limits.memory",
        "spec.template.spec.timeoutSeconds",
    ]
    assert _rutas(inf.diferencias) == [
        "metadata.annotations.run.googleapis.com/maxScale"]
    assert not inf.ignorado_que_dejo_de_serlo
    assert inf.hallazgos_del_filtro == []


# ── Lo que es del pipeline: imagen y tráfico ─────────────────────────────


def _maquina_desplegada_por_el_pipeline() -> dict:
    """Lo que deja el build de `main` más una promoción del equipo."""
    maquina = _maquina_minima()
    plantilla = maquina["spec"]["template"]
    plantilla["metadata"]["name"] = "segunlaia-panel-abc1234"
    plantilla["spec"]["containers"][0]["image"] = "panel:abc1234"
    maquina["spec"]["traffic"] = [
        {"revisionName": "segunlaia-panel-0000aaa", "percent": 100},
        {"revisionName": "segunlaia-panel-abc1234", "percent": 0,
         "tag": "vista-previa"}]
    return maquina


def test_imagen_y_trafico_del_pipeline_no_son_diferencias_ni_lista_1() -> None:
    """El YAML no los declara a propósito: compararlos daría un rojo
    permanente por una razón legítima. Mutante: quitar `spec.traffic[].tag`
    de `DEL_PIPELINE` (la tag cae en la lista 1)."""
    inf = _comparar(_yaml_minimo(), _maquina_desplegada_por_el_pipeline())
    pipeline = _rutas(inf.del_pipeline)
    assert "spec.template.spec.containers[0].image" in pipeline
    assert "spec.template.metadata.name" in pipeline
    assert "spec.traffic[1].tag" in pipeline
    todas = _rutas(inf.lista_1) + _rutas(inf.diferencias) + _rutas(inf.no_aplicados)
    assert not [r for r in todas if "traffic" in r or r.endswith(".image")
                or r == "spec.template.metadata.name"], todas
    assert not inf.yaml_invade_al_pipeline and not inf.hallazgos_del_filtro


def test_el_reporte_muestra_lo_del_pipeline_con_su_valor() -> None:
    """No se compara, pero no se esconde."""
    texto = delta.render(
        _comparar(_yaml_minimo(), _maquina_desplegada_por_el_pipeline()))
    assert "DEL PIPELINE" in texto
    assert "'panel:abc1234'" in texto and "'vista-previa'" in texto


@pytest.mark.parametrize("invasion", ["trafico", "imagen"])
def test_el_yaml_que_declara_algo_del_pipeline_es_hallazgo(invasion: str) -> None:
    """Un `traffic` de vuelta en el YAML, o un tag real en lugar del
    placeholder, habilita el `replace` a mano. Mutante: no revisar el lado
    del YAML."""
    repo = _yaml_minimo()
    if invasion == "trafico":
        repo["spec"]["traffic"] = [{"percent": 100, "latestRevision": True}]
    else:
        repo["spec"]["template"]["spec"]["containers"][0]["image"] = "panel:f26dc45"
    inf = _comparar(repo, _maquina_desplegada_por_el_pipeline())
    assert inf.yaml_invade_al_pipeline
    assert "HALLAZGO: el YAML declara un campo que es del pipeline" in delta.render(inf)
