#!/usr/bin/env python
"""Export del set de evaluación para etiquetado humano (D56).

    python -m scripts.polaridad_export_oro --n 120
    python -m scripts.polaridad_export_oro --verificar <csv devuelto>

Formato acordado con backoffice (2026-10-03). Tres decisiones que no son de
estilo y por eso están escritas acá:

**1. `texto_lectura` avisa cuando es una ventana, con el NÚMERO.**
Una ventana recortada que no avisa que es una ventana es indistinguible de un
texto completo: se lee coherente, se etiqueta, y lo que quedó afuera era lo
que daba vuelta el sentido. El aviso va arriba Y abajo, y dice cuántos
caracteres faltan — no puntos suspensivos, que no dicen si falta una línea o
diez páginas. Medido sobre 1.4: **solo 19 de 990 respuestas (1,9 %) pasan los
8.000 caracteres**, así que el 98,1 % se lee entera y el recorte es la
excepción.

**2. `respuesta_completa` va SIEMPRE, también donde no hubo recorte.**
Si apareciera solo cuando hace falta, la persona tendría que *detectar* cuándo
hace falta — que es exactamente lo que no puede hacer desde adentro de la
ventana.

**3. El export NO lleva los veredictos de los jueces.**
Si la etiqueta del modelo se ve antes de poner la propia, el oro deja de ser
independiente y lo que se mida después es acuerdo inducido, no exactitud.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import pathlib
import random
import re
import sys

from scripts import _destino
from segunlaia.scoring import polaridad as P

# Del entorno (`BQ_PROJECT`/`BQ_DATASET`), sin valor por omisión: ver `scripts/_destino.py`.
PROJECT, DATASET = _destino.destino()
RAIZ = pathlib.Path(__file__).resolve().parents[1]
SEMILLA = 20260919
CORTE_LECTURA = 8000
RADIO_VENTANA = 1500

#: Procedencia del delimitador, medida sobre `raw_responses` ENTERO
#: (47.327 respuestas con `answer_text` no nulo, sin filtrar por corrida).
#:
#: Existe porque el día que haya que cambiarlo nadie tiene que elegir de
#: memoria: `»«` le parecía razonable a todo el mundo hasta que se contó.
#: **La unidad importa y por eso van las dos**: `»«` aparece en 885
#: RESPUESTAS y 2.591 VECES. Un delimitador que ya existe en el texto no da
#: error — marca menciones falsas en silencio.
DELIMITADORES_MEDIDOS: tuple[tuple[str, str, int, int, str], ...] = (
    ("⟦ ⟧", "corchete blanco", 0, 0, "ELEGIDO"),
    ("❰ ❱", "corchete pesado", 0, 0, "también servía; se prefirió ⟦⟧ por legibilidad"),
    ("⟨ ⟩", "ángulo matemático", 0, 0, "también servía; se confunde con < > al copiar"),
    ("‹ ›", "angulares simples", 2, 2, "descartado: aparece en el corpus"),
    ("» «", "comillas angulares", 885, 2591, "DESCARTADO: 885 respuestas, 2.591 veces"),
)


def marcar_uno(texto: str, pos_char: int, mencion: str) -> str:
    """Inserta `⟦…⟧` alrededor de UNA aparición, verificando el offset.

    Misma garantía que C10 y mismo motivo que en `polaridad.marcar()`: si
    `pos_char` no apunta a `mencion`, la marca caería sobre caracteres
    equivocados y la persona etiquetaría otro span. Falla ruidosamente.
    """
    i = pos_char - 1
    if i < 0 or texto[i:i + len(mencion)] != mencion:
        raise ValueError(
            f"pos_char={pos_char} no apunta a {mencion!r} "
            f"(encontrado {texto[i:i + len(mencion)]!r})")
    return texto[:i] + P.MARCA_INICIO + mencion + P.MARCA_FIN + texto[i + len(mencion):]


def texto_para_leer(texto: str, pos_char: int, mencion: str) -> tuple[str, bool]:
    """`(texto_lectura, truncado)`.

    Entero si mide ≤ 8.000 caracteres. Si no, la ventana con el aviso arriba y
    abajo **y el número de caracteres que faltan de cada lado**.
    """
    marcado = marcar_uno(texto, pos_char, mencion)
    if len(texto) <= CORTE_LECTURA:
        return marcado, False
    i = pos_char - 1
    desde = max(0, i - RADIO_VENTANA)
    hasta = min(len(marcado), i + len(mencion) + 2 + RADIO_VENTANA)
    faltan_antes = desde
    faltan_despues = len(texto) - (hasta - 2 if hasta > desde else hasta)
    partes = []
    if faltan_antes > 0:
        partes.append(f"…[faltan {faltan_antes:,} caracteres antes]…\n\n"
                      .replace(",", "."))
    partes.append(marcado[desde:hasta])
    if faltan_despues > 0:
        partes.append(f"\n\n…[faltan {faltan_despues:,} caracteres después]…"
                      .replace(",", "."))
    return "".join(partes), True


#: El reparto de las 180. Cada tercio responde
#: una pregunta distinta y por eso no son intercambiables:
#:
#:   40  sospechas de `no_es_la_marca`   -> PRECISIÓN: de lo que el juez marcó,
#:                                          cuánto es realmente falso positivo
#:   20  NO marcadas, familia de riesgo  -> RECALL: lo que el juez deja pasar,
#:                                          que es lo que entra al índice sin
#:                                          que nadie lo vea
#:  120  polaridad                       -> estratificadas por lo que dijo el
#:                                          CONSENSO, no por la regla
#:
#: **Las 60 de polaridad de la propuesta de 120 subieron a 120**: con 180
#: filas no hace falta sacrificar la banda de confianza de la polaridad para
#: financiar las otras dos preguntas.
REPARTO_180 = {"precision_nem": 40, "recall_nem": 20, "polaridad": 120}


def pesos_de(poblacion, tomadas) -> dict:
    """Cuántas menciones del corpus representa cada fila de cada estrato.

    Es el **inverso de la probabilidad de muestreo**: si de 137 apariciones
    con sospecha en categoría propia se muestrearon 20, cada una de esas 20
    representa 6,85. Así, `Σ(peso)` dentro de un estrato reconstruye su
    población, y una tasa ponderada devuelve la del corpus donde una cruda
    devolvería la de la muestra — que está sesgada a propósito.

    Función aparte y no un `dict` suelto adentro de `main` **para que la
    pueda mutar un test**: con el cálculo embebido, los tests solo podían
    mirar el CSV ya escrito y una mutación del cálculo no los movía. Es el
    mismo hueco que tuvo `fila_de` y se tapa igual.
    """
    return {e: poblacion[e] / tomadas[e] for e in tomadas if tomadas[e]}


def estrato_de(x) -> str:
    """El estrato de una aparición. **Los estratos son una PARTICIÓN**, en el
    mismo orden de prioridad con que se muestrea.

    Tienen que ser disjuntos o los pesos mienten: una mención no sospechosa,
    de la familia de riesgo y con consenso `positivo` cae en el pozo de recall
    **y** en el de polaridad, y si se la cuenta en los dos, las poblaciones
    suman más que el universo y cada peso queda inflado. Se la asigna al
    primero que la tomaría.
    """
    if x["sospecha"]:
        return "precision_propia" if x["propia"] else "precision_ajena"
    if x["riesgo"]:
        return "recall"
    return f"polaridad_{x['polaridad']}"


def armar_180(casos, clasif, comunes, reparto=None, semilla=SEMILLA):
    """La muestra de 180, en tres tercios que responden preguntas distintas.

    Devuelve `(elegidas, poblacion)`. `poblacion` es cuántas apariciones del
    corpus hay en cada estrato, y es lo que convierte la muestra en una tasa:
    sin ella, promediar las 40 de precisión da la tasa de una muestra que
    sobre-representa la categoría propia 20 veces a propósito.

    `clasif` entra como DATO y no se recalcula acá: el reparto depende de lo
    que los tres jueces dijeron, y recalcularlo sería medir contra otra cosa
    que la que se va a publicar.
    """
    reparto = reparto or REPARTO_180
    rng = random.Random(semilla)
    todas = []
    for c in casos:
        hs = P.encabezados(c.answer_text)
        for m in c.menciones:
            a = P.ancla_id(c.run_id, c.response_id, m.brand_id, m.pos_char)
            if a not in clasif:
                continue
            sosp, pol, propia = clasif[a]
            x = {"caso": c, "men": m, "ancla": a, "sospecha": sosp,
                 "polaridad": pol, "propia": propia,
                 "riesgo": familia_de_riesgo(c.answer_text, m.pos_char,
                                             m.mencion, comunes),
                 "estrato": P.corte(c.answer_text, m.pos_char, hs)}
            x["estrato_muestra"] = estrato_de(x)
            todas.append(x)

    poblacion = collections.Counter(x["estrato_muestra"] for x in todas)
    rng.shuffle(todas)
    usadas, elegidas = set(), []

    def tomar(estrato, cupo):
        n = 0
        for x in todas:
            if n >= cupo:
                break
            if x["estrato_muestra"] != estrato or x["ancla"] in usadas:
                continue
            usadas.add(x["ancla"]); x["motivo_muestra"] = estrato
            elegidas.append(x); n += 1
        return n

    cupo = reparto["precision_nem"]
    n = tomar("precision_propia", cupo // 2)
    tomar("precision_ajena", cupo - n)
    tomar("recall", reparto["recall_nem"])
    clases = ["positivo", "neutral", "negativo", "mixto", "pendiente"]
    por_clase = reparto["polaridad"] // len(clases)
    for cl in clases:
        tomar(f"polaridad_{cl}", por_clase)
    return elegidas, poblacion


#: Qué es cada columna. **Un CSV no tiene descripciones de columna**, así que
#: van en la segunda pestaña: es el equivalente de la descripción de columna
#: en BigQuery y responde al mismo argumento (C9/C11) — la advertencia viaja
#: con el dato o no viaja.
DICCIONARIO: tuple[tuple[str, str], ...] = (
    ("ancla_id", "Clave de la fila. Es sha256(run_id|response_id|brand_id|"
                 "pos_char), o sea la suma de verificación de esas cuatro "
                 "columnas: si alguna se edita, las etiquetas ya no se pueden "
                 "devolver a su mención. NO EDITAR."),
    ("marca", "La marca que el matcher dice haber encontrado."),
    ("aparece_como", "La forma literal que encontró, marcada con ⟦…⟧ en los "
                     "dos textos."),
    ("categoria", "Categoría de la PREGUNTA, no de la marca."),
    ("superficie", "Qué modelo generó la respuesta."),
    ("reactivo_id", "Qué pregunta se le hizo."),
    ("texto_lectura", "La respuesta entera si mide ≤ 8.000 caracteres. Si no, "
                      "una VENTANA, y entonces avisa arriba y abajo cuántos "
                      "caracteres faltan. Si no hay aviso, no falta nada."),
    ("truncado", "sí = texto_lectura es una ventana. Filtrable."),
    ("polaridad", "LO QUE LLENA LA PERSONA. positivo · neutral · negativo · "
                  "mixto · — (si no es ninguna)."),
    ("no_es_la_marca", "LO QUE LLENA LA PERSONA. Una «x» si la aparición no "
                       "nombra a esta marca sino otra cosa que comparte el "
                       "nombre. Es una pregunta APARTE de la polaridad: se "
                       "pueden contestar las dos."),
    ("comentario", "LO QUE LLENA LA PERSONA. Texto libre."),
    ("respuesta_completa", "La respuesta entera SIEMPRE, también cuando "
                           "texto_lectura no está truncado. Para no tener "
                           "que adivinar cuándo hace falta."),
    ("menciones_que_representa",
     "CUÁNTAS menciones del corpus representa esta fila. La muestra NO es "
     "uniforme: sobre-representa a propósito los estratos chicos e "
     "informativos (la categoría propia 20 veces, por ejemplo). PROMEDIAR SIN "
     "ESTA COLUMNA DA UN NÚMERO QUE NO ES EL DEL CORPUS. Toda tasa se calcula "
     "ponderando por ella; la suma de la columna dentro de un estrato da la "
     "población de ese estrato."),
    ("motivo_muestra", "Para qué pregunta se eligió esta fila. NO es el "
                       "veredicto del juez: el export no los trae."),
    ("senal_riesgo", "Por qué esta fila es candidata a falso positivo del "
                     "matcher, cuando lo es."),
    ("run_id", "Trazabilidad. NO EDITAR."),
    ("response_id", "Trazabilidad. NO EDITAR."),
    ("brand_id", "Trazabilidad. NO EDITAR."),
    ("pos_char", "Dónde arranca la aparición en el texto. NO EDITAR: si se "
                 "corrompe, la etiqueta no se puede reinsertar y no da error."),
    ("matcher_version", "Versión de alias con la que se encontró."),
    ("estrato_regla", "Lo que dijo la regla determinista. NO es la respuesta "
                      "correcta: tiene errores conocidos."),
)


# ==========================================================================
# La pestaña de instrucciones
# ==========================================================================
#
# **Sin esto, las 180 no miden lo que creemos.** El juez clasifica con
# definiciones precisas que están en su prompt. Si la persona etiqueta con su
# criterio y el juez con el suyo, el desacuerdo que midamos mezcla «el juez se
# equivoca» con «usan definiciones distintas» — y el defecto no se vería:
# produciría una exactitud perfectamente calculada sobre una comparación que
# no es la que creemos estar haciendo.
#
# **Las definiciones se EXTRAEN del prompt, no se reescriben de memoria.** Si
# las dos redacciones divergen, el oro mide una definición que el juez no usó.

_DEF = re.compile(r"'(?P<clase>\w+)':(?P<texto>.*?)(?=  - '|\n\nReglas|\n\nADEMAS)",
                  re.S)


def definiciones_del_prompt() -> dict:
    """`{clase: definición}` **tal como están en el prompt del juez**."""
    t = P.INSTRUCCION_POL
    out = {}
    for m in _DEF.finditer(t):
        if m.group("clase") in P.POLARIDADES_JUEZ:
            out[m.group("clase")] = " ".join(m.group("texto").split())
    faltan = set(P.POLARIDADES_JUEZ) - set(out)
    if faltan:
        raise ValueError(
            f"no se pudo extraer del prompt la definición de {sorted(faltan)}. "
            f"Si el prompt cambió de forma, esto falla ruidoso en vez de "
            f"escribir una instrucción que el juez no usa.")
    return out


#: Lo que hay que decir ADEMÁS de las definiciones. No sale del prompt porque
#: el prompt no lo necesita: son instrucciones para una persona.
PARA_LA_PERSONA: tuple[tuple[str, str], ...] = (
    ("Cuál es la tarea",
     "Para cada fila, leer la respuesta COMPLETA y decir cómo trata a la "
     "marca en todo el texto. Lo marcado con ⟦…⟧ es solo su primera "
     "aparición: sirve para ubicarla, no es lo único que cuenta."),
    ("Si el texto viene cortado",
     "Cuando la columna `truncado` dice «sí», lo que ves es una VENTANA y el "
     "aviso te dice cuántos caracteres faltan de cada lado. La respuesta "
     "entera está en `respuesta_completa`, siempre, también cuando no está "
     "cortada."),
    ("Usar «—» es una respuesta válida",
     "Si el caso no es ninguna de las cuatro, pon «—». NO es un hueco ni un "
     "«no sé»: es un dato. Forzar una de las cuatro mete en el set una "
     "etiqueta que después no se distingue de una convencida."),
    ("Cuando dudes, escribe en `comentario`",
     "No fuerces. Una duda anotada es donde se descubre la clase que falta; "
     "una duda forzada se pierde para siempre. Pon «—» y cuenta qué te hizo "
     "dudar."),
    ("No mires solo la sección",
     "Una marca que aparece dentro de un bloque de «evitar» puede estar ahí "
     "como referencia, como ejemplo o como víctima. Clasifica por lo que el "
     "texto dice de ELLA, no por dónde cae."),
    ("Una etiqueta por marca y respuesta",
     "La marca puede aparecer varias veces y con nombres distintos: se mira "
     "todo lo que la respuesta dice de ella. Si la misma marca de la misma "
     "respuesta aparece en dos filas, las dos llevan la misma etiqueta."),
    ("Todas las apariciones pesan igual",
     "El orden no importa: ninguna aparición pesa más que otra. Nombrarla "
     "al pasar en una enumeración («hay 7 isapres: A, B, C…»), en un título "
     "o como fuente citada no es valorarla. Es «mixto» solo si la respuesta "
     "la valora con fuerza en los dos sentidos; una reserva menor no basta."),
    ("`no_es_la_marca` es OTRA pregunta",
     "Marca «x» cuando NINGUNA aparición nombre a esa marca sino otra cosa "
     "que comparte el nombre: una palabra común del idioma, un topónimo, o una "
     "entidad distinta que contiene el nombre adentro — «Banco Ripley» cuando "
     "la marca es Ripley la multitienda, «Grupo Copesa» cuando es La Tercera. "
     "Se puede marcar «x» Y poner una polaridad: son preguntas "
     "independientes."),
    ("Lo que NO hay que hacer",
     "No editar ninguna columna fuera de `polaridad`, `no_es_la_marca` y "
     "`comentario`. No ordenar ni filtrar la planilla: las etiquetas se "
     "reinsertan por posición y texto, y un reordenamiento las desalinea sin "
     "que nada dé error."),
)


def escribir_instrucciones(base: pathlib.Path) -> pathlib.Path:
    """La tercera pestaña: cómo clasificar, en lenguaje humano."""
    ruta = base.with_name(base.name + "-instrucciones.csv")
    defs = definiciones_del_prompt()
    with open(ruta, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["QUE PONER EN `polaridad`", "cuándo"])
        for clase in P.POLARIDADES_JUEZ:
            w.writerow([clase, defs[clase]])
        w.writerow(["—", "cuando no es ninguna de las cuatro. Es una "
                         "respuesta válida, no un hueco."])
        w.writerow([])
        w.writerow(["COMO TRABAJAR", ""])
        for titulo, texto in PARA_LA_PERSONA:
            w.writerow([titulo, texto])
        w.writerow([])
        w.writerow(["de dónde salen estas definiciones",
                    "se extraen del prompt del juez "
                    "(`segunlaia/scoring/polaridad.py::INSTRUCCION_POL`), no "
                    "se reescriben. Si las dos redacciones divergieran, el "
                    "set mediría una definición que el juez no usó."])
    return ruta


def escribir_procedencia(base: pathlib.Path, pesos=None, poblacion=None,
                         tomadas=None) -> pathlib.Path:
    """La procedencia del delimitador, como segunda pestaña del mismo Sheet.

    Va en su propio archivo y no como filas de comentario arriba del CSV:
    filas de comentario dentro del mismo archivo se ordenan junto con los
    datos la primera vez que alguien hace un `sort`, y ahí dejan de ser una
    nota para pasar a ser una fila de datos corrupta.
    """
    ruta = base.with_name(base.name + "-procedencia.csv")
    with open(ruta, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["delimitador", "nombre", "respuestas_que_lo_contienen",
                    "ocurrencias_totales", "decision"])
        for d, nom, resp, occ, dec in DELIMITADORES_MEDIDOS:
            w.writerow([d, nom, resp, occ, dec])
        w.writerow([])
        w.writerow(["medido sobre", "raw_responses entero: 47.327 respuestas "
                    "con answer_text no nulo, sin filtrar por corrida"])
        w.writerow(["por que importa", "un delimitador que ya existe en el "
                    "texto NO da error: marca menciones falsas en silencio"])
        w.writerow(["corte de lectura", f"{CORTE_LECTURA} caracteres · en 1.4 "
                    f"solo 19 de 990 respuestas (1,9 %) lo pasan"])
        if pesos:
            w.writerow([])
            w.writerow(["ESTRATO", "poblacion_en_el_corpus", "filas_en_la_muestra",
                        "menciones_que_representa", "suma_de_la_columna"])
            for e in sorted(pesos):
                w.writerow([e, poblacion[e], tomadas[e], round(pesos[e], 2),
                            round(pesos[e] * tomadas[e], 1)])
            w.writerow(["TOTAL", sum(poblacion.values()), sum(tomadas.values()),
                        "", sum(poblacion.values())])
            w.writerow([])
            w.writerow(["COMO SACAR UNA TASA",
                        "ponderando por menciones_que_representa. Ejemplo: "
                        "SUMA(menciones_que_representa de las filas que "
                        "cumplen) / SUMA(menciones_que_representa del "
                        "estrato). Un promedio simple NO da el numero del "
                        "corpus."])
        w.writerow([])
        w.writerow(["DICCIONARIO DE COLUMNAS", ""])
        for col, desc in DICCIONARIO:
            w.writerow([col, desc])
    return ruta


def fila_de(caso, mencion, estrato: str, ancla: str) -> dict:
    """Una fila del export.

    Función aparte y no un dict armado adentro del bucle **para que la pueda
    mutar un test**: la primera versión vivía embebida y los tests solo podían
    mirar el CSV ya escrito en disco, así que una mutación del generador no
    los movía — probaban el artefacto, no el código.
    """
    lectura, trunc = texto_para_leer(caso.answer_text, mencion.pos_char,
                                     mencion.mencion)
    return {
        "ancla_id": ancla,
        "marca": mencion.marca_nombre,
        "aparece_como": mencion.mencion,
        "categoria": caso.categoria,
        "superficie": caso.platform,
        "reactivo_id": caso.reactivo_id,
        "texto_lectura": lectura,
        "truncado": "sí" if trunc else "no",
        "polaridad": "",
        "no_es_la_marca": "",
        "comentario": "",
        # **Siempre**, también sin recorte: si apareciera solo cuando hace
        # falta, la persona tendría que DETECTAR cuándo hace falta.
        "respuesta_completa": marcar_uno(caso.answer_text, mencion.pos_char,
                                         mencion.mencion),
        "run_id": caso.run_id, "response_id": caso.response_id,
        "brand_id": mencion.brand_id, "pos_char": mencion.pos_char,
        "matcher_version": caso.matcher_version, "estrato_regla": estrato,
    }


# ==========================================================================
# Familia de riesgo — para las filas de RECALL
# ==========================================================================
#
# Las filas de recall son apariciones que los jueces **NO** marcaron y que aun
# así podrían ser falsos positivos del matcher. Son la única forma de saber
# **qué entra al índice sin que nadie lo vea**: un set armado con «revisa lo
# que el modelo marcó» mide precisión y nunca recall, por construcción.
#
# La familia está caracterizada por C12 y por las 60 sospechas ya medidas:
# palabra común (`lider`→«Líder»), topónimo, y nombre contenido en otra
# entidad (`utfsm`→«Clínica Santa María», `uc`, `consorcio`, `red`).

#: Tokens que, pegados a la aparición, indican que el nombre está CONTENIDO en
#: una entidad más larga. Medidos sobre las 60 sospechas: «Banco Ripley»,
#: «Clínica Santa María», «Grupo Copesa», «Radio Cooperativa».
PREFIJOS_DE_ENTIDAD: tuple[str, ...] = (
    "banco", "clinica", "clínica", "grupo", "radio", "universidad", "casas",
    "hospital", "seguros", "corredora", "isapre", "fundacion", "fundación",
    "parque", "mall", "centro", "colegio", "diario", "revista", "canal",
    "compania", "compañía", "empresa", "holding", "sociedad", "inmobiliaria",
)


def _tokens_alrededor(texto: str, pos_char: int, mencion: str):
    i = pos_char - 1
    antes = texto[max(0, i - 30):i].strip().split()
    despues = texto[i + len(mencion):i + len(mencion) + 30].strip().split()
    return (antes[-1] if antes else ""), (despues[0] if despues else "")


def familia_de_riesgo(texto: str, pos_char: int, mencion: str,
                      comunes: set[str]) -> str | None:
    """Por qué esta aparición es candidata a falso positivo, o `None`.

    Devuelve el MOTIVO y no un booleano: al revisar la tanda hace falta poder
    separar «la regla eligió mal» de «el juez dejó pasar», y con un booleano
    las dos se ven iguales.
    """
    prev, sig = _tokens_alrededor(texto, pos_char, mencion)
    limpio = lambda t: t.strip("«»\"'*_:,.;()[]").lower()
    if limpio(prev) in PREFIJOS_DE_ENTIDAD:
        return f"contenida en «{prev} {mencion}»"
    if sig and sig[:1].isupper() and len(mencion.split()) == 1:
        return f"posible entidad más larga «{mencion} {sig}»"
    if len(mencion.split()) == 1 and mencion.lower() in comunes:
        return "palabra común del idioma"
    return None


# ==========================================================================
# Las dos pestañas: lo que ve quien etiqueta y lo que no
# ==========================================================================
#
# **El veredicto se filtraba por `motivo_muestra`.** La muestra se estratificó
# por lo que dijo el consenso —buena decisión de muestreo— y eso hizo que el
# nombre del estrato (`polaridad_negativo`) **fuera** la etiqueta, escrita al
# lado de la casilla que ella tiene que llenar.
#
# No lo vio nadie porque los dos verificamos que no existiera una columna
# llamada «veredicto», que es la FORMA. La propiedad era otra: **nada de lo
# que ella ve puede permitir inferir la respuesta.**
#
# Van en PESTAÑAS distintas y no en columnas ocultas: una columna oculta se
# desoculta con un clic y nadie se entera.

#: Lo que ve quien etiqueta. `ancla_id` va para poder reinsertar; el resto es la
#: evidencia y las tres casillas que llena.
COLUMNAS_VISIBLES: tuple[str, ...] = (
    "ancla_id", "marca", "aparece_como", "categoria", "superficie",
    "reactivo_id", "texto_lectura", "truncado", "respuesta_completa",
    "polaridad", "no_es_la_marca", "comentario",
)

#: Lo que NO ve. Todo esto correlaciona con la etiqueta por construcción.
COLUMNAS_OCULTAS: tuple[str, ...] = (
    "motivo_muestra", "estrato_regla", "senal_riesgo",
    "menciones_que_representa", "run_id", "response_id", "brand_id",
    "pos_char", "matcher_version",
)

#: Las columnas cuyo contenido ES la evidencia que hay que leer. Quedan fuera
#: del chequeo de fuga: que el texto «prediga» la polaridad no es una fuga,
#: es la tarea.
COLUMNAS_DE_EVIDENCIA: tuple[str, ...] = ("texto_lectura", "respuesta_completa")

#: Semilla de la mezcla de filas. **Declarada y fija** para que el orden sea
#: reproducible. Es distinta de `SEMILLA` a propósito: mezclar con la misma
#: que eligió la muestra haría que el orden dependiera de la selección.
SEMILLA_ORDEN = 20261005


#: Hasta cuántos valores distintos puede tener una columna y seguir siendo un
#: CÓDIGO USABLE por una persona que etiqueta 180 casos. Por encima de esto,
#: los grupos son casi todos de una fila y la predictibilidad da ~100 % por
#: artefacto —`ancla_id` tiene 180 valores y «determina» la etiqueta sin
#: informar nada—, así que la métrica deja de significar.
#:
#: Medido sobre las 180: las columnas que SÍ filtraban (`motivo_muestra` y
#: `menciones_que_representa`) tienen **8 valores y 100 %**; las visibles de
#: baja cardinalidad van de 0 % a 11 %. La banda separa sin ambigüedad.
CARDINALIDAD_DE_CODIGO = 30

#: Techo de predictibilidad tolerado dentro de esa banda. `categoria` —la más
#: alta de las limpias— da 11 %.
FUGA_MAXIMA = 0.50


def mezclar(filas: list[dict]) -> list[dict]:
    """Devuelve las filas en orden mezclado, con semilla fija y declarada.

    Función aparte **para que la pueda mutar un test**: con el `shuffle`
    embebido en `main`, el único test que lo cubría leía el CSV ya escrito y
    una mutación del generador no lo movía. Es la tercera vez que este
    archivo tiene ese hueco —`fila_de` y `pesos_de` fueron las otras dos— y se
    tapa igual.
    """
    out = list(filas)
    random.Random(SEMILLA_ORDEN).shuffle(out)
    return out


def predictibilidad(filas, columna: str, etiqueta: str = "_etiqueta") -> float:
    """Qué fracción de las filas tiene su etiqueta DETERMINADA por `columna`.

    Una fila está determinada si todas las que comparten su valor de
    `columna` comparten también la etiqueta. Es la medida que generaliza:
    **ataja una columna que nadie previó**, mientras que una lista de nombres
    prohibidos solo ataja las que alguien pensó.
    """
    grupos = collections.defaultdict(list)
    for f in filas:
        grupos[f.get(columna)].append(f.get(etiqueta))
    determinadas = sum(len(v) for v in grupos.values() if len(set(v)) == 1)
    return determinadas / len(filas) if filas else 0.0


COLUMNAS_CLAVE = ("run_id", "response_id", "brand_id", "pos_char", "ancla_id")
COLUMNAS_EDITABLES = ("polaridad", "no_es_la_marca", "comentario")
POLARIDADES_HOJA = ("positivo", "neutral", "negativo", "mixto", "—")


def main(argv=None) -> int:
    from scripts.polaridad_piloto import traer
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--reserva-nem", type=int, default=0)
    ap.add_argument("--reactivos", nargs="+", default=["1.4"])
    ap.add_argument("--salida", default="entregables/polaridad-oro-para-etiquetar")
    ap.add_argument("--verificar", default=None,
                    help="CSV devuelto: revalida ancla_id contra la clave")
    args = ap.parse_args(argv)

    if args.verificar:
        return verificar(pathlib.Path(args.verificar))

    clasif = clasificacion(args.reactivos)
    comunes = palabras_comunes()
    print(f"anclas con veredicto de los jueces de produccion: {len(clasif)} · "
          f"formas que el corpus usa como palabra comun: {len(comunes)}")

    casos = traer(args.reactivos)
    elegidas, poblacion = armar_180(casos, clasif, comunes)
    tomadas = collections.Counter(x["motivo_muestra"] for x in elegidas)
    pesos = pesos_de(poblacion, tomadas)
    print(f"corpus {len(casos)} respuestas · elegidas {len(elegidas)} menciones")
    print("  por motivo:", dict(collections.Counter(
        x["motivo_muestra"] for x in elegidas)))
    print("  por superficie:", dict(collections.Counter(
        x["caso"].platform for x in elegidas)))

    filas = []
    for x in elegidas:
        fila = fila_de(x["caso"], x["men"], x["estrato"], x["ancla"])
        # Por qué esta fila está en la muestra. **No es el veredicto del
        # juez**: no dice qué contestó, solo para qué pregunta se la eligió.
        # Sin esto, al analizar la tanda no se puede separar la precisión del
        # recall, que son las dos mitades que la muestra viene a medir.
        fila["motivo_muestra"] = x["motivo_muestra"]
        fila["senal_riesgo"] = x["riesgo"] or ""
        # **El predicado viaja pegado a la cifra, no en el readme.** Una
        # advertencia en la documentación se pierde en cuanto alguien filtra,
        # ordena o copia a otra pestaña — que es justo lo que hace quien va a
        # sacar una tasa.
        fila["menciones_que_representa"] = round(pesos[x["motivo_muestra"]], 2)
        filas.append(fila)
    truncadas = sum(1 for f in filas if f["truncado"] == "sí")

    # **Mezclar el orden.** Agrupadas por estrato, veinte casos seguidos del
    # mismo tipo le enseñan el patrón aunque la columna no esté. Semilla fija
    # y declarada, distinta de la que eligió la muestra.
    filas = mezclar(filas)

    base = RAIZ / args.salida
    base.parent.mkdir(exist_ok=True)
    cols = list(filas[0])
    faltan = set(cols) - set(COLUMNAS_VISIBLES) - set(COLUMNAS_OCULTAS)
    assert not faltan, (
        f"columnas sin clasificar: {sorted(faltan)}. Toda columna nueva tiene "
        f"que declararse visible u oculta ANTES de salir en el archivo.")
    with open(f"{base}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(COLUMNAS_VISIBLES),
                           extrasaction="ignore")
        w.writeheader(); w.writerows(filas)
    oculto = base.with_name(base.name + "-trazabilidad")
    with open(f"{oculto}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ancla_id"] + [
            c for c in COLUMNAS_OCULTAS], extrasaction="ignore")
        w.writeheader(); w.writerows(filas)
    with open(f"{base}.jsonl", "w") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    proc = escribir_procedencia(base, pesos, poblacion, tomadas)
    instr = escribir_instrucciones(base)

    # **Σ(peso) por estrato tiene que dar la población del estrato.** Si no
    # da, el muestreo y el peso no están diciendo lo mismo, y la tasa
    # ponderada sería tan falsa como la cruda pero más difícil de dudar.
    print("\n  ESTRATOS — población · muestreadas · menciones_que_representa:")
    for e in sorted(poblacion):
        suma = sum(f["menciones_que_representa"] for f in filas
                   if f["motivo_muestra"] == e)
        marca = "" if e in tomadas else "   (no muestreado)"
        if e in tomadas:
            assert abs(suma - poblacion[e]) < 0.5, (
                f"{e}: Σ(peso)={suma} != población={poblacion[e]}")
        print(f"    {e:24s} {poblacion[e]:6d} · {tomadas.get(e, 0):3d} · "
              f"{pesos.get(e, 0):8.2f}{marca}")
    print(f"    {'TOTAL':24s} {sum(poblacion.values()):6d} · {len(filas):3d}")

    anclas = {f["ancla_id"] for f in filas}
    assert len(anclas) == len(filas), "ancla_id repetido: la clave no es única"
    print(f"\n  -> {base.relative_to(RAIZ)}.csv   "
          f"({len(COLUMNAS_VISIBLES)} columnas) <- LO QUE VE QUIEN ETIQUETA")
    print(f"  -> {oculto.relative_to(RAIZ)}.csv   "
          f"({len(COLUMNAS_OCULTAS)+1} columnas) <- PESTAÑA APARTE, no oculta")
    print(f"  -> {base.relative_to(RAIZ)}.jsonl")
    print(f"  -> {proc.relative_to(RAIZ)}   (pestaña: procedencia)")
    print(f"  -> {instr.relative_to(RAIZ)}   (pestaña: INSTRUCCIONES)")
    print(f"  {len(anclas)} ancla_id únicos · {truncadas} filas truncadas "
          f"({truncadas/len(filas)*100:.1f} %) · sin veredictos de jueces")
    print(f"  editables: {COLUMNAS_EDITABLES} · "
          f"polaridad de la lista {POLARIDADES_HOJA}")
    print(f"  PROTEGER en el Sheet: {COLUMNAS_CLAVE}")
    return 0


def clasificacion(reactivos) -> dict:
    """`{ancla_id: (sospecha_nem, polaridad_consenso, categoria_propia)}`.

    Sale de `polaridad_consenso_vigente`, que ya viene filtrada a los jueces
    de producción: el reparto tiene que depender de lo que esos tres dijeron
    y no de una mezcla con los experimentos.

    **`categoria_propia` es la categoría de la MARCA contra la de la
    PREGUNTA.** Solo las sospechas donde coinciden mueven un puntaje — el
    resto las ataja el filtro de categoría — y por eso la muestra las
    sobre-representa a propósito.

    «La categoría de la marca» son TODAS sus categorías puntuables
   , no solo la principal; «Grupos o Holdings» no es categoría
    propia de nadie.
    """
    from google.cloud import bigquery
    from segunlaia import config
    from segunlaia.scoring import categorias as CAT
    marcas, cats = CAT.cargar_universo(config.DATA_DIR)
    por_id = {c.category_id: c for c in cats}
    propias = {b.brand_id: CAT.categorias_puntuables(b, por_id)
               for b in marcas}
    c = bigquery.Client(project=PROJECT)
    sql = f"""
    -- **`polaridad_juez` y NO `polaridad`.** El docstring de `armar_180` lo
    -- dice: el reparto depende de LO QUE LOS TRES JUECES DIJERON, y
    -- recalcularlo sería medir contra otra cosa que la que se va a publicar.
    -- `polaridad` paso a ser la EFECTIVA —la humana si existe—, asi que
    -- seguir leyendola haria que el estrato de una aparicion ya decidida
    -- saliera de la etiqueta humana: estratificar por la respuesta.
    -- Hoy las dos columnas coinciden en las 16.117 filas porque todavia no
    -- hay decisiones; el dia que las haya, esto cambiaba de significado sin
    -- romper nada.
    SELECT ancla_id, brand_id, categoria, polaridad_juez AS polaridad,
           sospecha_no_es_la_marca
    FROM `{PROJECT}.{DATASET}.polaridad_consenso_vigente`
    WHERE run_id='alpha-v1-20260919' AND reactivo_id IN UNNEST(@re)
    """
    job = c.query(sql, job_config=bigquery.QueryJobConfig(query_parameters=[
        bigquery.ArrayQueryParameter("re", "STRING", list(reactivos))]))
    return {r["ancla_id"]: (bool(r["sospecha_no_es_la_marca"]), r["polaridad"],
                            r["categoria"] in propias.get(r["brand_id"], ()))
            for r in job.result()}


def palabras_comunes(minimo: int = 50, fraccion: float = 0.20) -> set[str]:
    """Formas de marca de UNA palabra que el corpus usa como palabra común.

    El predicado es «aparece >= `minimo` veces EN MINÚSCULA en el original Y
    eso es >= `fraccion` de sus usos». La primera versión bajaba a minúscula
    el texto *antes* de contar y daba 332 de 417: convertía «¿es palabra
    común?» en «¿aparece alguna vez?». Con el predicado correcto son 11.
    """
    from google.cloud import bigquery
    from segunlaia.config import DATA_DIR, load_alpha_brands
    formas = sorted({a.lower()
                     for b in load_alpha_brands(DATA_DIR / "brands.alpha.yaml")
                     for a in [b.name] + list(b.aliases)
                     if len(a.split()) == 1 and len(a) >= 3})
    c = bigquery.Client(project=PROJECT)
    sql = f"""
    SELECT forma,
      SUM(ARRAY_LENGTH(SPLIT(answer_text, CONCAT(' ', forma, ' ')))-1) AS minus,
      SUM(ARRAY_LENGTH(SPLIT(LOWER(answer_text), CONCAT(' ', forma, ' ')))-1) AS tot
    FROM `{PROJECT}.{DATASET}.raw_responses`, UNNEST(@formas) forma
    WHERE answer_text IS NOT NULL
    GROUP BY forma
    HAVING minus >= @minimo AND SAFE_DIVIDE(minus, tot) >= @fraccion
    """
    job = c.query(sql, job_config=bigquery.QueryJobConfig(query_parameters=[
        bigquery.ArrayQueryParameter("formas", "STRING", formas),
        bigquery.ScalarQueryParameter("minimo", "INT64", minimo),
        bigquery.ScalarQueryParameter("fraccion", "FLOAT64", fraccion)]))
    return {r["forma"] for r in job.result()}


def anclas_sospechosas() -> set[str]:
    """Las sospechas que SIGUEN SIN RESOLVER.

    **`sospecha_no_es_la_marca` es un hecho de los jueces y no cambia.** Una
    sospecha que una persona ya RECHAZÓ —dijo que sí es la marca— sigue en
    TRUE; lo que cambia es `estado_revision`. Filtrar solo por la primera
    devuelve para siempre las ya descartadas, que es el mismo defecto que
    backoffice acaba de arreglar en la cola de desacuerdos: una fila resuelta
    que vuelve a la cola, para siempre.

    Hoy `polaridad_revision` está en 0 filas, así que el filtro no descarta
    nada todavía. **Eso es exactamente lo que lo hacía fácil de no ver:** un
    cambio de semántica no rompe nada —no hay compilador que proteste, ni
    test que falle, ni fila rara—, solo hay un resultado que dejó de
    significar lo que significaba y sigue siendo plausible.
    """
    from google.cloud import bigquery
    c = bigquery.Client(project=PROJECT)
    sql = f"""
    SELECT ancla_id FROM `{PROJECT}.{DATASET}.polaridad_consenso_vigente`
    WHERE run_id='alpha-v1-20260919' AND sospecha_no_es_la_marca
      AND estado_revision = 'sospecha'
    """
    return {r["ancla_id"] for r in c.query(sql).result()}


def verificar(ruta: pathlib.Path, original: pathlib.Path | None = None) -> int:
    """Revalida un CSV devuelto contra el original, fila por fila.

    **Por qué cambió la guarda.** Antes recalculaba
    `ancla_id = sha256(run_id|response_id|brand_id|pos_char)` desde las
    columnas de la propia fila. Esas cuatro se fueron a la pestaña de
    trazabilidad al tapar la fuga del veredicto, así que desde la vista de
    quien etiqueta ya no se puede recalcular — y si ordena la planilla o pega una
    sola columna, **una etiqueta queda en la fila equivocada y el `ancla_id`
    sigue intacto**: la clave no se tocó, se movió el contenido alrededor.

    Ahora compara **`marca` y `texto_lectura` contra el original**, por
    `ancla_id`. Las dos viven en su pestaña, ninguna es editable, y dos filas
    distintas no comparten el texto. Un desalineo las separa.

    El mensaje dice **cuál fila y qué difiere**: si esto se cae después de
    tres horas de trabajo, la diferencia entre «no se puede importar» y «la
    fila 47 tiene el texto de otra» es si se recupera o se rehace.
    """
    original = original or (RAIZ / "entregables/polaridad-oro-para-etiquetar.csv")
    with open(original, newline="") as f:
        orig = {x["ancla_id"]: x for x in csv.DictReader(f)}
    problemas, vacias, total = [], 0, 0
    with open(ruta, newline="") as f:
        for n, fila in enumerate(csv.DictReader(f), start=2):  # 1 = encabezado
            total += 1
            a = fila.get("ancla_id", "")
            o = orig.get(a)
            if o is None:
                problemas.append(f"fila {n}: ancla_id {a[:12]}… no está en el "
                                 f"original — ¿se agregó o se editó la clave?")
                continue
            for col in ("marca", "texto_lectura"):
                if fila.get(col) != o[col]:
                    problemas.append(
                        f"fila {n} (ancla {a[:12]}…): «{col}» no coincide.\n"
                        f"      esperado: {o[col][:70]!r}\n"
                        f"      llegó:    {(fila.get(col) or '')[:70]!r}")
                    break
            if not (fila.get("polaridad") or "").strip():
                vacias += 1
    print(f"{total} filas · desalineadas {len(problemas)} · sin etiquetar {vacias}")
    if len(orig) != total:
        print(f"  OJO: el original tiene {len(orig)} filas y el devuelto {total}")
    for p_ in problemas[:10]:
        print("  " + p_)
    if problemas:
        print("\n  NO reinsertar: alguna fila lleva la etiqueta de otra. El "
              "`ancla_id` puede estar intacto y el contenido corrido.")
        return 1
    print("  alineación íntegra: marca y texto_lectura coinciden en las "
          f"{total} filas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
