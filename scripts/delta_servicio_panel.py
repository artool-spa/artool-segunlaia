#!/usr/bin/env python3
"""Delta campo por campo entre `despliegue/service.panel.yaml` y el servicio que CORRE.

QUÉ PROBLEMA RESUELVE
=====================
`despliegue/service.panel.yaml` existe para declarar el ESTADO COMPLETO del servicio:
`gcloud run services replace` reemplaza, así que lo que no está en el archivo
queda fuera. Esa propiedad es una afirmación sobre el archivo, y nadie la
estaba comprobando. El 2026-10-06 se midió y no se cumplía: la máquina
aplicaba cinco campos que el archivo no nombraba —entre ellos un segundo
tope de instancias, en 50— y nada en el repo lo decía.

Compara TODAS las hojas del manifiesto con el servicio, y no es un test: es el
comparador que se corre después de cada despliegue y cuya salida va en la
evidencia que recibe el auditor.

    python -m scripts.delta_servicio_panel
    python -m scripts.delta_servicio_panel --yaml despliegue/service.panel.yaml

LAS DOS LISTAS, Y VAN SIEMPRE
=============================
1. **La máquina lo aplica y el YAML no lo declara.** Cada campo que está en
   el servicio y no en el archivo, con su valor medido. Es la lista que dice
   cuánto le falta al archivo para ser estado completo.
2. **Generados por la plataforma.** Cerrada, nominal y con el VALOR ESPERADO
   de cada fila. No es «lo que ignoramos»: es «lo que la plataforma pone, y
   esto es lo que tiene que decir».

Las dos se imprimen aunque estén vacías, y **las dos van con NOMBRES, no con
totales**. El total no es reproducible: depende de cómo se aplane
—`status.conditions` con tres entradas cuenta tres o cuenta una— y dos
personas midieron 38 y 19 sobre el mismo servicio sin que ninguna estuviera
equivocada. El conjunto de nombres es el artefacto.

LAS CUATRO REGLAS
=================
1. **Nada se filtra por patrón.** Un campo que no esté NOMINALMENTE en la
   lista 2 cae en la lista 1. No hay «todo lo que empiece con
   `run.googleapis.com/`»: esa regla, el día que la plataforma agregue un
   campo nuevo con ese prefijo, lo esconde sin que nadie lo decida. Lo
   desconocido se reporta; descartarlo es una decisión y se toma una por una,
   acá en el código, con nombre y apellido.

2. **Una fila de la lista 2 cuyo valor no coincide con el esperado VUELVE a
   la lista 1**, y es el hallazgo más importante del reporte.
   `ingress-status` es inocente *porque espeja el `ingress` declarado*; si un
   día dice otra cosa, el servicio está tomando tráfico por donde no
   corresponde y eso es justo lo que no puede quedar entre los ignorados. Un
   ignorado que dejó de ser inocente no se nota desde afuera: sigue estando
   en la lista, con el mismo nombre.

3. **El filtro de `--format=export` está fijado, y si se mueve es un
   hallazgo.** Ese filtro lo escribió Google y puede cambiar con una versión
   del CLI. Si mañana descarta un campo más, ese campo deja de compararse y
   nadie se entera: el control se apaga solo, en silencio y desde afuera. Por
   eso se mide en cada corrida —`--format=json` contra `--format=export`— y
   se contrasta con el conjunto fijado acá abajo.

4. **Las unidades se normalizan ANTES de comparar, y la normalización se
   DICE.** El panel escribe `1000m` de CPU y `segunlaia-api` escribe `1`: es
   el mismo valor. Comparar el texto daría una diferencia que no existe —un
   rojo permanente por una razón legítima, que es el rojo que la gente
   aprende a ignorar—. Pero un normalizador callado es cómo se pierde la
   diferencia de verdad el día que la haya, así que cada equivalencia
   aplicada se imprime: `cpu: 1000m ≡ 1, equivalentes`.

LO QUE SE AGREGÓ A LAS DOS LISTAS, Y POR QUÉ
============================================
Una tercera sección: **lo que el YAML declara y la máquina no aplica igual**.
No estaba pedida. Se agregó porque sin ella el reporte miente justo hoy: al
declarar `maxScale: '3'` en el archivo, el campo SALE de la lista 1 —el YAML
ya lo nombra— pero la máquina sigue en 50 hasta que alguien corra el
`replace`. Con solo las dos listas, la salida se leería como «ya está» con
una divergencia viva. Un comparador que no reporta un valor distinto no es un
comparador.

CÓDIGOS DE SALIDA
=================
  0  pudo comparar. Que la lista 1 tenga entradas NO es fallo: son campos
     sobre los que hay que decidir, y volverlos rojo sería un rojo permanente
     por una razón legítima.
  1  hallazgo: una fila de la lista 2 dejó de valer lo que tiene que valer
     (regla 2), o el filtro de `--format=export` se movió (regla 3). Las dos
     son el control apagándose solo.
  2  NO PUDO MIRAR. Sin credenciales o sin red no se imprimen dos listas
     vacías: dos listas vacías se leen igual que «todo en orden», y esa es la
     mentira exacta que este comparador vino a eliminar.
"""
from __future__ import annotations

from segunlaia.proyecto import proyecto_gcp

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterator

import yaml

RAIZ = Path(__file__).resolve().parents[1]

#: El proyecto contra el que se MIDIÓ todo lo que este archivo fija: el
#: conjunto de la regla 3 y el `metadata.namespace` de la lista 2. Correrlo
#: contra otro proyecto no está prohibido, pero esas dos cosas dejan de valer
#: y el reporte lo dice en la cabecera.
PROYECTO = proyecto_gcp()

CONFIG = "despliegue/service.panel.yaml"


# ── Regla 3 · lo que `--format=export` descarta, fijado ───────────────────

#: Medido el 2026-10-06 contra `segunlaia-panel` con gcloud 579.0.0.
#:
#: Va por NOMBRE DE CAMPO y no por índice —`status.conditions[]`, no
#: `status.conditions[0]`— porque el número de entradas cambia con el estado
#: del servicio: fijarlo por índice reportaría un hallazgo falso cada vez que
#: el servicio tenga una condición más o una menos, y un hallazgo falso es la
#: forma rápida de que alguien apague el control.
DESCARTADO_POR_EXPORT = frozenset({
    "metadata.annotations.run.googleapis.com/operation-id",
    "metadata.annotations.serving.knative.dev/creator",
    "metadata.annotations.serving.knative.dev/lastModifier",
    "metadata.creationTimestamp",
    "metadata.generation",
    "metadata.resourceVersion",
    "metadata.selfLink",
    "metadata.uid",
    "status.address.url",
    "status.conditions[].lastTransitionTime",
    "status.conditions[].status",
    "status.conditions[].type",
    "status.latestCreatedRevisionName",
    "status.latestReadyRevisionName",
    "status.observedGeneration",
    "status.traffic[].latestRevision",
    "status.traffic[].percent",
    "status.traffic[].revisionName",
    "status.url",
})


# ── La lista 2 · cerrada, nominal, y cada fila con su valor esperado ──────


@dataclass(frozen=True)
class Generado:
    """Una fila de la lista 2: un campo que pone la plataforma.

    Tiene que decir QUÉ valor espera, no solo por qué se ignora. Un ignorado
    sin valor esperado es un cheque en blanco: el día que el campo cambie de
    contenido, sigue ignorado y nadie se entera (regla 2).
    """

    ruta: str
    motivo: str
    #: El valor esperado, escrito acá. Solo para lo que no depende de nada más.
    literal: Any = None
    #: La ruta del YAML cuyo valor tiene que espejar. Se resuelve EN CADA
    #: CORRIDA contra el archivo: escrito como literal se desincroniza el día
    #: que el otro campo cambie, y entonces esta lista reporta un hallazgo
    #: falso — que es como se termina apagando.
    referencia: str | None = None
    #: El valor no se fija: lo asigna la plataforma y no hay contra qué.
    libre: bool = False


LISTA_2: tuple[Generado, ...] = (
    Generado(
        "metadata.annotations.run.googleapis.com/ingress-status",
        referencia="metadata.annotations.run.googleapis.com/ingress",
        motivo="la plataforma espeja acá el `ingress` que se le declaró. Es "
               "inocente SOLO mientras lo espeje: si dice otra cosa, el "
               "servicio está aceptando tráfico por donde no corresponde"),
    Generado(
        "metadata.annotations.run.googleapis.com/urls",
        libre=True,
        motivo="las URLs de `run.app` las asigna la plataforma al crear el "
               "servicio y no hay valor que fijar. No se mira el contenido"),
    Generado(
        "metadata.namespace",
        literal="000000000000",
        motivo="el NÚMERO DEL PROYECTO. Es literal pero es del PROYECTO y no "
               "del servicio, así que es la primera fila que miente si esto "
               f"se corre fuera de `{PROYECTO}`"),
    Generado(
        "spec.template.metadata.labels.run.googleapis.com/startupProbeType",
        literal="Default",
        motivo="la etiqueta con que Cloud Run marca que la sonda de arranque "
               "es la que sintetizó él, no una declarada"),
    Generado(
        "spec.template.spec.containers[].startupProbe.failureThreshold",
        literal=1,
        motivo="sonda de arranque sintetizada por Cloud Run. Medido contra "
               "`segunlaia-api`, que tampoco declara ninguna: da idéntico"),
    Generado(
        "spec.template.spec.containers[].startupProbe.periodSeconds",
        literal=240,
        motivo="sonda de arranque sintetizada por Cloud Run (ídem)"),
    Generado(
        "spec.template.spec.containers[].startupProbe.timeoutSeconds",
        literal=240,
        motivo="sonda de arranque sintetizada por Cloud Run (ídem)"),
    Generado(
        "spec.template.spec.containers[].startupProbe.tcpSocket.port",
        referencia="spec.template.spec.containers[].ports[].containerPort",
        motivo="la sonda sintetizada golpea el puerto que el contenedor "
               "declara. Va como REFERENCIA y no como `8080`: escrito literal "
               "se desincroniza el día que el `containerPort` cambie"),
)

POR_RUTA: dict[str, Generado] = {g.ruta: g for g in LISTA_2}


# ── Lo que es del pipeline: ni la lista 1 ni la comparación ──────────────

#: Los campos de los que es dueño el pipeline de despliegue y la promoción
#: de una revisión: la imagen, el nombre de
#: la revisión y el reparto de tráfico. El YAML no los declara (la imagen va
#: con un placeholder), así que compararlos daría una diferencia permanente
#: por una razón legítima. Van NOMINALES, como la lista 2 (regla 1), y se
#: imprimen en su propia sección con el valor de la máquina: no se esconden,
#: no se comparan.
#:
#: El placeholder de la imagen es lo único de esta lista que el YAML puede
#: declarar. Cualquier otro (p. ej. un `traffic` que vuelve al YAML) es un
#: hallazgo: el `replace` del build lo pisaría o, peor, lo aplicaría.
DEL_PIPELINE = frozenset({
    "spec.template.spec.containers[].image",
    "spec.template.metadata.name",
    "spec.traffic[].revisionName",
    "spec.traffic[].percent",
    "spec.traffic[].tag",
    "spec.traffic[].latestRevision",
})

#: El único campo de `DEL_PIPELINE` que el YAML declara, y con qué.
DECLARABLE_EN_EL_YAML = "spec.template.spec.containers[].image"
PLACEHOLDER_DE_IMAGEN = "<LO-PONE-EL-PIPELINE>"


# ── Regla 4 · normalizadores, y ninguno es callado ────────────────────────

_UNIDADES_DE_MEMORIA = {
    "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4, "P": 1000**5,
    "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4, "Pi": 1024**5,
}


def normalizar_cpu(valor: Any) -> Fraction:
    """`1000m` → 1. Cloud Run acepta las dos escrituras del mismo valor."""
    texto = str(valor).strip()
    if texto.endswith("m"):
        return Fraction(texto[:-1]) / 1000
    return Fraction(texto)


def normalizar_memoria(valor: Any) -> Fraction:
    """`512Mi` → 536870912 bytes."""
    texto = str(valor).strip()
    for sufijo, factor in sorted(
            _UNIDADES_DE_MEMORIA.items(), key=lambda kv: -len(kv[0])):
        if texto.endswith(sufijo):
            return Fraction(texto[:-len(sufijo)]) * factor
    return Fraction(texto)


#: Qué hoja normaliza qué, por nombre de campo (sin índices). Se lista campo
#: por campo y no por sufijo (`*.cpu`) por la misma razón que la lista 2: un
#: patrón se traga un campo futuro que nadie decidió normalizar.
NORMALIZADORES = {
    "spec.template.spec.containers[].resources.limits.cpu":
        ("cpu", normalizar_cpu),
    "spec.template.spec.containers[].resources.requests.cpu":
        ("cpu", normalizar_cpu),
    "spec.template.spec.containers[].resources.limits.memory":
        ("memoria", normalizar_memoria),
    "spec.template.spec.containers[].resources.requests.memory":
        ("memoria", normalizar_memoria),
}


def _bonito(n: Fraction) -> str:
    return str(n.numerator) if n.denominator == 1 else str(float(n))


def normalizar(ruta: str, valor: Any) -> tuple[Any, str | None]:
    """El valor comparable y, si hubo normalización, cómo se escribe.

    Devuelve `(normalizado, etiqueta)`. La etiqueta es `None` cuando no se
    tocó nada: así quien imprime no puede decir «normalicé» sin haberlo
    hecho, ni hacerlo sin decirlo.
    """
    entrada = NORMALIZADORES.get(sin_indice(ruta))
    if entrada is None:
        return valor, None
    nombre, funcion = entrada
    try:
        normalizado = funcion(valor)
    except (ValueError, ZeroDivisionError, ArithmeticError):
        # No se pudo normalizar: se compara el texto crudo y se DICE, para
        # que una unidad nueva no pase por diferencia real ni al revés.
        return valor, f"{nombre}: `{valor}` no se pudo normalizar, se compara el texto crudo"
    return normalizado, f"{nombre}: `{valor}` ≡ {_bonito(normalizado)}"


# ── Aplanado ──────────────────────────────────────────────────────────────


def hojas(nodo: Any, prefijo: str = "") -> Iterator[tuple[str, Any]]:
    """Cada hoja del documento, con su ruta completa."""
    if isinstance(nodo, dict):
        for clave, valor in nodo.items():
            yield from hojas(valor, f"{prefijo}.{clave}" if prefijo else str(clave))
    elif isinstance(nodo, list):
        if not nodo:                      # una lista vacía ES una hoja: el
            yield prefijo, []             # campo existe y está vacío
        for i, valor in enumerate(nodo):
            yield from hojas(valor, f"{prefijo}[{i}]")
    else:
        yield prefijo, nodo


def sin_indice(ruta: str) -> str:
    """`containers[0].env[2].name` → `containers[].env[].name`."""
    return re.sub(r"\[\d+\]", "[]", ruta)


# ── El lado de la máquina ─────────────────────────────────────────────────


class NoPudoMirar(RuntimeError):
    """No se pudo leer el servicio. Ni verde ni rojo: no se miró, y se dice."""


def _gcloud(servicio: str, region: str, proyecto: str, formato: str) -> str:
    orden = ("gcloud", "run", "services", "describe", servicio,
             "--region", region, "--project", proyecto, "--format", formato)
    try:
        salida = subprocess.run(orden, capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        raise NoPudoMirar(
            "no está `gcloud` en el PATH, así que no hay cómo preguntarle a "
            "la máquina qué tiene aplicado") from None
    except subprocess.TimeoutExpired:
        raise NoPudoMirar(
            f"`gcloud run services describe {servicio}` no respondió en 120 s "
            "(¿sin red?)") from None
    if salida.returncode != 0:
        raise NoPudoMirar(
            f"`gcloud run services describe {servicio} --region {region} "
            f"--project {proyecto} --format {formato}` falló "
            f"({salida.returncode}). ¿Sin credenciales, o la cuenta no tiene "
            f"`run.services.get`?\n    {salida.stderr.strip().splitlines()[-1] if salida.stderr.strip() else '(sin stderr)'}")
    if not salida.stdout.strip():
        raise NoPudoMirar(
            f"`gcloud … --format {formato}` devolvió vacío. Un documento "
            "vacío aplanado da cero hojas, y cero hojas se leen igual que "
            "«no hay nada que reportar»")
    return salida.stdout


def leer_maquina(servicio: str, region: str, proyecto: str) -> tuple[dict, dict]:
    """El servicio como lo devuelve `--format=export` y como viene entero.

    Las dos lecturas hacen falta: la de `export` es contra la que se compara
    el YAML, y la entera es la única forma de medir QUÉ se dejó afuera
    `export` (regla 3).
    """
    exportado = yaml.safe_load(_gcloud(servicio, region, proyecto, "export"))
    entero = json.loads(_gcloud(servicio, region, proyecto, "json"))
    if not isinstance(exportado, dict) or not isinstance(entero, dict):
        raise NoPudoMirar(
            "`gcloud` devolvió algo que no es un documento de servicio")
    return exportado, entero


# ── La comparación ────────────────────────────────────────────────────────


#: Marca de «no se pudo resolver el valor esperado». No es `None`, que es un
#: valor legítimo: confundirlos haría pasar por inocente justo la fila que no
#: se pudo comprobar.
_SIN_RESOLVER = object()


@dataclass
class Informe:
    servicio: str = ""
    region: str = ""
    proyecto: str = ""
    #: (ruta, valor_mostrable, nota) — la máquina lo aplica, el YAML no.
    lista_1: list[tuple[str, str, str]] = field(default_factory=list)
    #: (ruta, estado, detalle) — la lista 2, entera, siempre.
    lista_2: list[tuple[str, str, str]] = field(default_factory=list)
    #: Declarado en los dos, con valor distinto.
    diferencias: list[tuple[str, str, str]] = field(default_factory=list)
    #: Declarado en el YAML y ausente en la máquina.
    no_aplicados: list[tuple[str, str]] = field(default_factory=list)
    normalizaciones: list[str] = field(default_factory=list)
    hallazgos_del_filtro: list[str] = field(default_factory=list)
    notas_del_filtro: list[str] = field(default_factory=list)
    #: True si alguna fila de la lista 2 dejó de valer lo esperado.
    ignorado_que_dejo_de_serlo: bool = False
    #: (ruta, valor de la máquina) — lo que pone el pipeline; no se compara.
    del_pipeline: list[tuple[str, str]] = field(default_factory=list)
    #: El YAML declara un campo del pipeline (salvo el placeholder).
    yaml_invade_al_pipeline: list[str] = field(default_factory=list)


#: Las hojas cuyo VALOR no se imprime cuando el repo no las declara: una
#: variable de entorno puesta a mano en la consola puede ser una credencial, y
#: la salida de este script se pega en la evidencia. El CAMPO se reporta
#: igual, con su nombre — no se filtra nada (regla 1), solo no se copia el
#: valor a un correo.
RUTAS_DE_VALOR_SENSIBLE = frozenset({
    "spec.template.spec.containers[].env[].value",
})


def _mostrable(ruta: str, valor: Any, declarado_en_el_repo: bool) -> tuple[str, str]:
    if sin_indice(ruta) in RUTAS_DE_VALOR_SENSIBLE and not declarado_en_el_repo:
        return ("(valor no impreso)",
                "es un `env` que el repo no declara: el nombre basta para "
                "actuar y el valor podría ser una credencial")
    normalizado, etiqueta = normalizar(ruta, valor)
    if etiqueta and normalizado != valor:
        return f"{valor!r}", etiqueta
    return f"{valor!r}", ""


def comparar(repo: dict, exportado: dict, entero: dict) -> Informe:
    """Las dos listas, la tercera sección y los hallazgos del filtro."""
    inf = Informe()
    maquina = dict(hojas(exportado))
    declarado = dict(hojas(repo))

    # ── Regla 3: ¿se movió lo que `--format=export` descarta? ──
    descartados = ({sin_indice(k) for k, _ in hojas(entero)}
                   - {sin_indice(k) for k in maquina})
    presentes_en_export = {sin_indice(k) for k in maquina}
    for nuevo in sorted(descartados - DESCARTADO_POR_EXPORT):
        inf.hallazgos_del_filtro.append(
            f"`--format=export` descarta `{nuevo}`, que no estaba en el "
            "conjunto fijado. Ese campo DEJÓ DE COMPARARSE y nadie lo "
            "decidió: el control se apagó un poco solo")
    for ausente in sorted(DESCARTADO_POR_EXPORT - descartados):
        if ausente in presentes_en_export:
            inf.hallazgos_del_filtro.append(
                f"`--format=export` YA NO descarta `{ausente}`: ahora sí se "
                "compara. El conjunto fijado se quedó viejo y hay que "
                "actualizarlo")
        else:
            inf.notas_del_filtro.append(
                f"`{ausente}` no se pudo observar en esta corrida: no está en "
                "el documento entero, así que nada dice sobre el filtro")

    # ── Lo del pipeline: se imprime aparte y sale de la comparación ──
    for ruta, valor in sorted(declarado.items()):
        if sin_indice(ruta) not in DEL_PIPELINE:
            continue
        if (sin_indice(ruta) == DECLARABLE_EN_EL_YAML
                and str(valor).endswith(":" + PLACEHOLDER_DE_IMAGEN)):
            continue
        inf.yaml_invade_al_pipeline.append(
            f"`{ruta}` = {valor!r} está declarado en el YAML y es del "
            "pipeline. El `replace` del build lo reemplaza; un `replace` a "
            "mano lo aplicaría (prohibido)")
    for ruta in sorted(maquina):
        if sin_indice(ruta) in DEL_PIPELINE:
            inf.del_pipeline.append((ruta, f"{maquina[ruta]!r}"))
    maquina = {k: v for k, v in maquina.items()
               if sin_indice(k) not in DEL_PIPELINE}
    declarado = {k: v for k, v in declarado.items()
                 if sin_indice(k) not in DEL_PIPELINE}
    declarado_sin_indice = {sin_indice(k) for k in declarado}

    # ── Lista 1 y lista 2 ──
    vistos_de_la_lista_2: set[str] = set()
    for ruta in sorted(set(maquina) - set(declarado)):
        valor = maquina[ruta]
        generado = POR_RUTA.get(sin_indice(ruta))
        if generado is None:
            # Regla 1: lo que no está NOMINALMENTE en la lista 2 cae acá.
            mostrable, nota = _mostrable(
                ruta, valor, sin_indice(ruta) in declarado_sin_indice)
            inf.lista_1.append((ruta, mostrable, nota))
            if nota and "≡" in nota:
                inf.normalizaciones.append(f"{ruta}  →  {nota}")
            continue
        vistos_de_la_lista_2.add(generado.ruta)
        esperado, como = _esperado(generado, declarado)
        if generado.libre:
            inf.lista_2.append((ruta, "no se fija", generado.motivo))
        elif esperado is _SIN_RESOLVER:
            # Regla 2, el caso que más fácil pasa por bueno: no se pudo
            # comprobar, así que NO se da por inocente.
            inf.lista_2.append((ruta, "SIN COMPROBAR", como))
            inf.lista_1.append((
                ruta, f"{valor!r}",
                f"vuelve a la lista 1: {como}"))
            inf.ignorado_que_dejo_de_serlo = True
        elif str(esperado) != str(valor):
            inf.lista_2.append((
                ruta, "NO COINCIDE",
                f"esperaba {esperado!r} ({como}) y la máquina dice {valor!r}"))
            inf.lista_1.append((
                ruta, f"{valor!r}",
                f"vuelve a la lista 1: dejó de ser inocente. Esperaba "
                f"{esperado!r} ({como})"))
            inf.ignorado_que_dejo_de_serlo = True
        else:
            inf.lista_2.append((ruta, "coincide", f"= {esperado!r} ({como})"))

    for generado in LISTA_2:
        if generado.ruta not in vistos_de_la_lista_2:
            inf.lista_2.append((
                generado.ruta, "no apareció",
                "la plataforma no puso este campo en esta corrida. La fila "
                "sigue fijada; si no vuelve a aparecer, sobra"))

    # ── Tercera sección: lo declarado que la máquina no aplica igual ──
    for ruta in sorted(set(declarado) & set(maquina)):
        del_repo, eti_repo = normalizar(ruta, declarado[ruta])
        de_la_maquina, eti_maquina = normalizar(ruta, maquina[ruta])
        for eti in (eti_repo, eti_maquina):
            if eti and f"{ruta}  →  {eti}" not in inf.normalizaciones:
                inf.normalizaciones.append(f"{ruta}  →  {eti}")
        if str(del_repo) != str(de_la_maquina):
            inf.diferencias.append(
                (ruta, f"{declarado[ruta]!r}", f"{maquina[ruta]!r}"))
    for ruta in sorted(set(declarado) - set(maquina)):
        inf.no_aplicados.append((ruta, f"{declarado[ruta]!r}"))
    return inf


def _esperado(generado: Generado, declarado: dict) -> tuple[Any, str]:
    """El valor que esa fila de la lista 2 tiene que tener, y de dónde sale."""
    if generado.libre:
        return None, "no se fija"
    if generado.referencia is not None:
        calzan = [v for k, v in declarado.items()
                  if sin_indice(k) == generado.referencia]
        if len(calzan) != 1:
            return _SIN_RESOLVER, (
                f"la referencia `{generado.referencia}` calza con "
                f"{len(calzan)} campos del YAML y no con uno, así que no hay "
                "contra qué comprobar este valor")
        return calzan[0], f"espeja `{generado.referencia}` del YAML"
    return generado.literal, "literal fijado en el comparador"


# ── El reporte ────────────────────────────────────────────────────────────


def _seccion(titulo: str, filas: list[str], vacio: str) -> list[str]:
    linea = ["", titulo, "=" * len(titulo)]
    return linea + (filas if filas else [f"  (vacía) {vacio}"])


def render(inf: Informe, aviso_de_proyecto: str = "") -> str:
    out = [
        "DELTA ENTRE `despliegue/service.panel.yaml` Y EL SERVICIO QUE CORRE",
        f"servicio {inf.servicio} · región {inf.region} · proyecto {inf.proyecto}",
    ]
    if aviso_de_proyecto:
        out += ["", aviso_de_proyecto]

    out += _seccion(
        "LISTA 1 · LA MÁQUINA LO APLICA Y EL YAML NO LO DECLARA",
        [f"  {r}\n      {v}" + (f"\n      {n}" if n else "")
         for r, v, n in inf.lista_1],
        "el archivo nombra todo lo que la máquina aplica")

    out += _seccion(
        "LISTA 2 · GENERADOS POR LA PLATAFORMA (cerrada y nominal)",
        [f"  [{e}] {r}\n      {d}" for r, e, d in inf.lista_2],
        "ninguna fila fijada apareció en el servicio")

    out += _seccion(
        "LO QUE EL YAML DECLARA Y LA MÁQUINA NO APLICA IGUAL",
        [f"  {r}\n      repo {a}   ·   máquina {b}"
         for r, a, b in inf.diferencias]
        + [f"  {r}\n      repo {a}   ·   máquina: ausente"
           for r, a in inf.no_aplicados],
        "todo lo declarado está aplicado con el mismo valor")

    out += _seccion(
        "DEL PIPELINE · IMAGEN Y TRÁFICO (valor de la máquina, no se compara)",
        [f"  {r}\n      {v}" for r, v in inf.del_pipeline]
        + [f"  HALLAZGO · {h}" for h in inf.yaml_invade_al_pipeline],
        "la máquina no tiene ninguno de esos campos")

    out += _seccion(
        "NORMALIZACIONES APLICADAS (regla 4: ninguna es callada)",
        [f"  {n}" for n in inf.normalizaciones],
        "ningún campo necesitó normalización en esta corrida")

    out += _seccion(
        "EL FILTRO DE `--format=export` (regla 3)",
        [f"  HALLAZGO · {h}" for h in inf.hallazgos_del_filtro]
        + [f"  nota · {n}" for n in inf.notas_del_filtro],
        f"descarta exactamente los {len(DESCARTADO_POR_EXPORT)} campos "
        "fijados, ni uno más")

    out += ["", "VEREDICTO", "========="]
    if inf.ignorado_que_dejo_de_serlo:
        out.append(
            "  HALLAZGO: una fila de la lista 2 dejó de valer lo que tiene "
            "que valer. Está arriba, repetida en la lista 1.")
    if inf.hallazgos_del_filtro:
        out.append(
            "  HALLAZGO: el filtro de `--format=export` se movió. Hay campos "
            "que cambiaron de estado sin que nadie lo decidiera.")
    if inf.yaml_invade_al_pipeline:
        out.append(
            "  HALLAZGO: el YAML declara un campo que es del pipeline "
            "(imagen o tráfico). Está arriba, en su sección.")
    if not (inf.ignorado_que_dejo_de_serlo or inf.hallazgos_del_filtro
            or inf.yaml_invade_al_pipeline):
        out.append(
            "  Sin hallazgos. Las entradas de la lista 1 no lo son: son "
            "campos sobre los que hay que DECIDIR —declararlos o aceptarlos "
            "nominalmente—, no cosas que se rompieron.")
    return "\n".join(out) + "\n"


# ── Entrada ───────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--yaml", default=str(RAIZ / CONFIG),
                   help=f"el archivo que declara el estado (default: {CONFIG})")
    p.add_argument("--proyecto", default=PROYECTO,
                   help=f"proyecto de GCP (default: {PROYECTO})")
    args = p.parse_args(argv)

    ruta = Path(args.yaml)
    if not ruta.is_file():
        print(f"NO PUDO MIRAR: no existe `{ruta}`, que es el lado del repo "
              "de esta comparación", file=sys.stderr)
        return 2
    repo = yaml.safe_load(ruta.read_text(encoding="utf-8"))

    # El servicio y la región salen del YAML y no de banderas: son parte de
    # lo que el archivo declara, y pasarlos aparte permite comparar un
    # archivo contra un servicio que no es el suyo.
    try:
        servicio = repo["metadata"]["name"]
        region = repo["metadata"]["labels"]["cloud.googleapis.com/location"]
    except (KeyError, TypeError):
        print(f"NO PUDO MIRAR: `{ruta}` no declara `metadata.name` y "
              "`metadata.labels.cloud.googleapis.com/location`, así que no "
              "se sabe contra qué servicio compararlo", file=sys.stderr)
        return 2

    try:
        exportado, entero = leer_maquina(servicio, region, args.proyecto)
    except NoPudoMirar as e:
        print(f"NO PUDO MIRAR: {e}", file=sys.stderr)
        print("No se imprimen dos listas vacías: se leerían igual que «todo "
              "en orden».", file=sys.stderr)
        return 2

    inf = comparar(repo, exportado, entero)
    inf.servicio, inf.region, inf.proyecto = servicio, region, args.proyecto
    aviso = ""
    if args.proyecto != PROYECTO:
        aviso = (f"AVISO: corriendo contra `{args.proyecto}` y no contra "
                 f"`{PROYECTO}`, que es donde se midieron el conjunto fijado "
                 "del filtro y el `metadata.namespace` de la lista 2. Esas "
                 "dos cosas pueden reportar hallazgos falsos acá.")
    print(render(inf, aviso))
    return 1 if (inf.ignorado_que_dejo_de_serlo or inf.hallazgos_del_filtro
                 or inf.yaml_invade_al_pipeline) else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
